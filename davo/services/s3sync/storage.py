from __future__ import annotations

import mimetypes
import os
from contextlib import closing
from dataclasses import dataclass
from datetime import timezone
from typing import TYPE_CHECKING, Any

from botocore.exceptions import ClientError
from s3transfer.utils import ReadFileChunk

if TYPE_CHECKING:
    from .cache import Cache


def _timestamp(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _progress_callback(size, callback, intervals):
    transferred = 0
    step = max(1, size // max(1, intervals - 1))
    reported = 0
    callback(0, size)

    def advance(bytes_transferred):
        nonlocal transferred, reported
        transferred += bytes_transferred
        reported = min(reported, transferred)
        if (
            intervals < 0 or transferred == size
            or transferred - reported >= step
        ):
            callback(transferred, size)
            reported = transferred

    return advance


@dataclass
class Bucket:
    client: Any
    name: str
    local_cache: Cache | None = None

    def pages(self, prefix="", delimiter=None):
        params = {"Bucket": self.name, "Prefix": prefix}
        if delimiter:
            params["Delimiter"] = delimiter
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(**params):
            yield [
                Key(
                    self,
                    row["Key"],
                    row["Size"],
                    _timestamp(row["LastModified"]),
                    row["ETag"],
                )
                for row in page.get("Contents", ())
                if not row["Key"].endswith("/")
            ]

    def get_key(self, name):
        try:
            info = self.client.head_object(Bucket=self.name, Key=name)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {
                "404",
                "NoSuchKey",
                "NotFound",
            }:
                return None
            raise
        return Key(
            self,
            name,
            info["ContentLength"],
            _timestamp(info["LastModified"]),
            info["ETag"],
        )

    def upload(self, name, path, callback, intervals, replace):
        conditions = {} if replace else {"IfNoneMatch": "*"}
        content_type = mimetypes.guess_type(path)[0]
        with open(path, "rb") as source:
            size = os.fstat(source.fileno()).st_size
            progress = _progress_callback(size, callback, intervals)
            body = ReadFileChunk(source, size, size, callbacks=[progress])
            result = self.client.put_object(
                Bucket=self.name,
                Key=name,
                Body=body,
                ContentLength=size,
                ContentType=content_type or "application/octet-stream",
                **conditions,
            )
        if self.local_cache is not None:
            self.verify_object(name, size, result["ETag"]).save_to_cache()

    def verify_object(self, name, size, etag):
        key = self.get_key(name)
        if key is None or key.size != size or key.etag != etag:
            raise OSError(f"S3 object could not be verified: {name}")
        return key


def _grant_headers(grants):
    permissions = {
        "FULL_CONTROL": "GrantFullControl",
        "READ": "GrantRead",
        "READ_ACP": "GrantReadACP",
        "WRITE_ACP": "GrantWriteACP",
    }
    recipients = {
        "CanonicalUser": ("id", "ID"),
        "Group": ("uri", "URI"),
        "AmazonCustomerByEmail": ("emailAddress", "EmailAddress"),
    }
    headers = {}
    for grant in grants:
        grantee = grant["Grantee"]
        label, field = recipients[grantee["Type"]]
        header = permissions[grant["Permission"]]
        headers.setdefault(header, []).append(f'{label}="{grantee[field]}"')
    return {header: ", ".join(values) for header, values in headers.items()}


@dataclass
class Key:
    bucket: Bucket
    name: str
    size: int
    last_modified: str
    etag: str | None

    def record(self):
        return {
            "name": self.name,
            "size": self.size,
            "last_modified": self.last_modified,
            "etag": self.etag,
        }

    def save_to_cache(self):
        store = self.bucket.local_cache
        if store is not None:
            store.update(self.name, self.record())
            store.flush()

    def _source_etag(self):
        # Older upload cache entries can have a NULL ETag.
        if self.etag is None:
            current = self.bucket.get_key(self.name)
            if current is None:
                raise FileNotFoundError(self.name)
            self.etag = current.etag
        return self.etag

    def delete(self):
        self.bucket.client.delete_object(
            Bucket=self.bucket.name,
            Key=self.name,
            IfMatch=self._source_etag(),
        )
        store = self.bucket.local_cache
        if store is not None:
            store.delete(self.name)
            store.flush()

    def copy(self, bucket_name, name):
        client = self.bucket.client
        source = {"Bucket": self.bucket.name, "Key": self.name}
        acl = client.get_object_acl(**source)
        grants = _grant_headers(acl["Grants"])
        params = {
            "Bucket": bucket_name,
            "Key": name,
            "CopySource": source,
            "CopySourceIfMatch": self._source_etag(),
            "IfNoneMatch": "*",
        }
        try:
            result = client.copy_object(**params, **grants)
        except ClientError as exc:
            # A bucket with ownership enforcement only accepts owner-full ACL.
            owner = {"GrantFullControl": f'id="{acl["Owner"]["ID"]}"'}
            if (
                exc.response["Error"]["Code"]
                != "AccessControlListNotSupported"
                or grants != owner
                or bucket_name != self.bucket.name
            ):
                raise
            result = client.copy_object(
                **params,
                ACL="bucket-owner-full-control",
            )
        return result["CopyObjectResult"]["ETag"]

    def get_contents_to_filename(self, filename, cb, num_cb):
        result = self.bucket.client.get_object(
            Bucket=self.bucket.name,
            Key=self.name,
        )
        progress = _progress_callback(self.size, cb, num_cb)
        with closing(result["Body"]) as body, open(filename, "wb") as target:
            while chunk := body.read(1024 * 1024):
                target.write(chunk)
                progress(len(chunk))

    def url(self, ttl=3600):
        return self.bucket.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket.name, "Key": self.name},
            ExpiresIn=ttl,
        )
