from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from botocore.stub import ANY

from davo import errors
from davo.services.s3sync import storage, tasks, utils

_ETAG = '"0123456789abcdef0123456789abcdef"'
_MODIFIED = datetime(2026, 12, 10, tzinfo=timezone.utc)


@pytest.mark.parametrize("replace", [True, False])
def test_upload_records_remote_metadata(stubbed_s3, tmp_path, replace):
    bucket, stub = stubbed_s3
    bucket.local_cache = Mock()
    path = tmp_path / "plain.txt"
    path.write_bytes(b"hello")
    params = {
        "Bucket": bucket.name,
        "Key": path.name,
        "Body": ANY,
        "ContentLength": 5,
        "ContentType": "text/plain",
    }
    if not replace:
        params["IfNoneMatch"] = "*"
    stub.add_response("put_object", {"ETag": _ETAG}, params)
    stub.add_response(
        "head_object",
        {"ContentLength": 5, "ETag": _ETAG, "LastModified": _MODIFIED},
        {"Bucket": bucket.name, "Key": path.name},
    )
    callback = Mock()

    def read_upload(params, **_kwargs):
        assert params["Body"].read() == b"hello"

    bucket.client.meta.events.register(
        "before-parameter-build.s3.PutObject",
        read_upload,
    )
    bucket.upload(path.name, path, callback, 10, replace=replace)
    callback.assert_called_with(5, 5)
    bucket.local_cache.update.assert_called_once_with(
        path.name,
        {
            "name": path.name,
            "size": 5,
            "etag": _ETAG,
            "last_modified": "2026-12-10T00:00:00.000Z",
        },
    )


def test_download_object(stubbed_s3, tmp_path):
    bucket, stub = stubbed_s3
    key = storage.Key(bucket, "file", 5, "", _ETAG)
    body = BytesIO(b"hello")
    stub.add_response(
        "get_object",
        {"Body": StreamingBody(body, 5)},
        {"Bucket": bucket.name, "Key": key.name},
    )
    path = tmp_path / "file"
    callback = Mock()
    key.get_contents_to_filename(path, callback, 20)
    assert path.read_bytes() == b"hello"
    assert body.closed
    callback.assert_called_with(5, 5)


@pytest.mark.parametrize("failure", [None, "copy", "verify"])
def test_rename_deletes_only_after_verified_copy(stubbed_s3, failure):
    bucket, stub = stubbed_s3
    source = storage.Key(bucket, "old", 4, "", _ETAG)
    lookup = {"Bucket": bucket.name, "Key": "old"}
    owner = {"ID": "owner"}
    grants = [
        {
            "Grantee": {"Type": "CanonicalUser", **owner},
            "Permission": "FULL_CONTROL",
        }
    ]
    stub.add_response(
        "get_object_acl", {"Owner": owner, "Grants": grants}, lookup
    )
    copy_params = {
        "Bucket": bucket.name,
        "Key": "new",
        "CopySource": lookup,
        "CopySourceIfMatch": _ETAG,
        "IfNoneMatch": "*",
        "GrantFullControl": 'id="owner"',
    }
    if failure == "copy":
        stub.add_client_error(
            "copy_object", "AccessDenied", expected_params=copy_params
        )
    else:
        stub.add_response(
            "copy_object", {"CopyObjectResult": {"ETag": _ETAG}}, copy_params
        )
        stub.add_response(
            "head_object",
            {
                "ContentLength": 3 if failure else 4,
                "ETag": _ETAG,
                "LastModified": _MODIFIED,
            },
            {"Bucket": bucket.name, "Key": "new"},
        )
    action = tasks.RenameRemote().init(
        bucket,
        "old",
        {
            "key": source,
            "local_name": "new",
        },
    )
    if failure:
        with pytest.raises((ClientError, OSError)):
            action.handler()
    else:
        stub.add_response("delete_object", {}, {**lookup, "IfMatch": _ETAG})
        action.handler()
        assert action.data["comment"] == ["renamed"]


@pytest.mark.parametrize(
    ("value", "endpoint"),
    [
        ("eu-central-1", "https://s3.eu-central-1.amazonaws.com"),
        (
            "s3-eu-central-1.amazonaws.com",
            "https://s3-eu-central-1.amazonaws.com",
        ),
        ("https://storage.example.org", "https://storage.example.org"),
    ],
)
def test_configured_endpoint(value, endpoint, monkeypatch):
    monkeypatch.setattr(utils.conf, "get", lambda _key: "test")
    client = utils.connect_host(value)
    assert client.meta.endpoint_url == endpoint
    if "amazonaws" in endpoint:
        assert client.meta.region_name == "eu-central-1"


def test_delete_from_legacy_cache_fetches_missing_etag(stubbed_s3):
    bucket, stub = stubbed_s3
    key = storage.Key(bucket, "old", 4, "", None)
    params = {"Bucket": bucket.name, "Key": key.name}
    stub.add_response(
        "head_object",
        {"ContentLength": 4, "ETag": _ETAG, "LastModified": _MODIFIED},
        params,
    )
    stub.add_response("delete_object", {}, {**params, "IfMatch": _ETAG})
    key.delete()


def test_explicit_regions_reject_redirect_outside_list(
    stubbed_s3, monkeypatch
):
    bucket, stub = stubbed_s3
    stub.add_response(
        "head_bucket",
        {"BucketRegion": "ap-south-1"},
        {"Bucket": bucket.name},
    )
    monkeypatch.setattr(utils, "connect_host", lambda _region: bucket.client)
    with pytest.raises(errors.Error, match="configured regions"):
        utils.connect_bucket(bucket.name, regions="us-east-1")
