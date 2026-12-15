import argparse
import logging
import os
import re
import sys
import time
from urllib.parse import urlsplit

import boto3
from botocore.exceptions import ClientError, EndpointConnectionError

import davo.errors
from davo import utils

from . import cache, conf, key_normalization, storage

logger = logging.getLogger(__name__)


def file_path_info(path, project_root=None, current_root=None):
    if project_root is None:
        project_root = find_project_root() or get_cwd()
    if current_root is None:
        current_root = get_cwd()

    if not path or path == ".":
        path = current_root

    if os.path.isabs(path):
        if path == project_root:
            key = ""
            path = project_root.replace("\\", "/")
        else:
            path = path.replace("\\", "/")
            key = re.sub(
                "^{}/".format(project_root.replace("\\", "/")), "", path
            )

    elif project_root == current_root:
        key = path.replace("\\", "/")
        path = os.path.join(project_root, path).replace("\\", "/")

    else:
        if current_root.startswith(project_root):
            current_root = current_root[len(project_root) :].lstrip("\\/")
            if not path.startswith(current_root):
                path = os.path.join(current_root, path).replace("\\", "/")
            path = os.path.join(project_root, path)

        key = re.sub("^{}/".format(project_root.replace("\\", "/")), "", path)

    # TODO: fix for windows
    path = "/" + os.path.join(*path.split("/"))
    return path, key_normalization.canonical_key(key)


def file_key(path):
    return file_path_info(path)[1]


def file_path(path):
    return file_path_info(path)[0]


def iter_local_path(path, recursive=False, exclude=(), depth=None):
    yield from utils.path.iter_files(
        path,
        recursive=recursive,
        exclude=exclude,
        depth=depth,
    )


def iter_remote_path(
    bucket,
    path,
    current_root=None,
    recursive=False,
    cached=False,
    depth=None,
    include_non_nfc=False,
):
    local_path, key = file_path_info(
        path,
        project_root=conf.get("PROJECT_ROOT"),
        current_root=current_root,
    )
    if key and os.path.isdir(local_path) and key[-1] != "/":
        key += "/"

    prefixes = (key,)
    if include_non_nfc:
        prefixes = key_normalization.prefix_variants(key)
    return _iter_remote_prefixes(
        bucket,
        prefixes,
        recursive=recursive,
        cached=cached,
        depth=depth,
    )


def _iter_remote_prefixes(
    bucket,
    prefixes,
    recursive=False,
    cached=False,
    depth=None,
):
    seen = set()
    iterator = _iter_remote_cache if cached else _iter_remote
    for prefix in prefixes:
        params = {}
        if depth is not None:
            params["depth"] = depth
        if not recursive:
            params["delimiter"] = "/"
        if prefix:
            params["prefix"] = prefix.replace("\\", "/")
        for key in iterator(bucket, **params):
            if key.name in seen:
                continue
            seen.add(key.name)
            yield key


def _iter_remote_cache(bucket, prefix=None, delimiter=None, depth=None):
    for data in cache.cache.select(
        prefix=prefix, delimiter=delimiter, depth=depth
    ):
        yield storage.Key(bucket=bucket, **data)


def _iter_remote(bucket, depth=None, **params):
    for page in bucket.pages(**params):
        for key in page:
            if depth and depth < key.name.count("/"):
                continue
            yield key


def cache_update_prefix(path):
    if path is None:
        return ""
    root = conf.get("PROJECT_ROOT")
    target = os.path.abspath(path)
    if os.path.isabs(path) or os.path.commonpath((root, target)) != root:
        raise davo.errors.UserError(
            "cache path must be relative and inside project"
        )
    relative = os.path.relpath(target, root)
    return "" if relative == "." else relative.replace(os.sep, "/")


def update_cache(bucket, prefix="", show_progress=False):
    prefixes = key_normalization.prefix_variants(prefix) if prefix else ()
    interactive = show_progress and sys.stderr.isatty()
    count = 0
    last_update = float("-inf")

    def report(force=False):
        nonlocal last_update
        now = time.monotonic()
        if interactive and (force or now - last_update >= 0.2):
            print(
                f"\rUpdating S3 cache: {count} objects\033[K",
                end="", file=sys.stderr, flush=True,
            )
            last_update = now

    report(force=True)
    try:
        with cache.cache.refresh(prefixes):
            for scope in prefixes or ("",):
                for page in bucket.pages(prefix=scope):
                    for key in page:
                        if (
                            scope and key.name != scope
                            and not key.name.startswith(scope + "/")
                        ):
                            continue
                        cache.cache.update(key.name, key.record())
                        count += 1
                        report()
                    report(force=True)
    finally:
        if interactive:
            print(file=sys.stderr, flush=True)
    return count


def check_file_type(filename, types):
    if not types:
        return True

    filename = filename.lower()

    file_types = types.lower().split(",")
    if file_types[0][0] == "^":
        exclude = True
        file_types[0] = file_types[0][1:]
    else:
        exclude = False
    if exclude and filename.split(".")[-1] in file_types:
        return False
    if not exclude and filename.split(".")[-1] not in file_types:
        return False
    return True


def memoize(func):
    memo = {}

    def wrapper(*args, **kwargs):
        memo_key = ""

        if args:
            memo_key += ",".join(map(str, args))
        if kwargs:
            memo_key += ",".join(
                "{}:{}".format(k, v) for k, v in kwargs.items()
            )

        if memo_key not in memo:
            memo[memo_key] = func(*args, **kwargs)

        return memo[memo_key]

    return wrapper


@memoize
def find_project_root():
    config = davo.utils.conf.find_project_config(get_cwd(), section="s3")
    return str(config.parent) if config else None


@memoize
def get_cwd():
    return os.getcwd()


class Formatter(argparse.HelpFormatter):
    def __init__(
        self, prog, indent_increment=2, max_help_position=30, width=None
    ):
        super(Formatter, self).__init__(
            prog, indent_increment, max_help_position, width
        )

    def _format_action_invocation(self, action):
        if not action.option_strings:
            (metavar,) = self._metavar_formatter(action, action.dest)(1)
            return metavar

        parts = []
        # if the Optional doesn't take a value, format is:
        #    -s, --long
        if action.nargs == 0:
            parts.extend(action.option_strings)

        # if the Optional takes a value, format is:
        #    -s, --long ARGS
        else:
            default = action.dest.upper()
            args_string = self._format_args(action, default)
            for option_string in action.option_strings:
                parts.append(option_string)
            parts[-1] += " %s" % args_string

        return ", ".join(parts)


def connect_host(region=None):
    """Accept an AWS region name or a configured S3 endpoint."""
    endpoint = None
    if region and not re.fullmatch(r"[a-z]+(?:-[a-z0-9]+)+-\d+", region):
        endpoint = region if "://" in region else f"https://{region}"
        host = urlsplit(endpoint).hostname or ""
        match = re.fullmatch(
            r"s3(?:[.-]dualstack)?[.-]([\w-]+)\.amazonaws\.com(?:\.cn)?",
            host,
        )
        region = match.group(1) if match else None
    return boto3.client(
        "s3", region_name=region, endpoint_url=endpoint,
        aws_access_key_id=conf.get("ACCESS_KEY"),
        aws_secret_access_key=conf.get("SECRET_KEY"),
    )


def connect_bucket(name=None, regions=None):
    if name is None:
        name = conf.get("BUCKET")
        if regions is None:
            regions = conf.get("ALLOWED_REGIONS")
    if not name:
        raise davo.errors.UserError("Specify bucket or use valid root!")
    if isinstance(regions, str):
        regions = [item.strip() for item in regions.split(",") if item.strip()]

    last_error = None
    for region in regions or (None,):
        client = connect_host(region)
        try:
            info = client.head_bucket(Bucket=name)
        except (ClientError, EndpointConnectionError) as exc:
            last_error = exc
            continue
        # The SDK follows AWS region redirects, even for an explicit region.
        actual = info.get("BucketRegion")
        host = urlsplit(client.meta.endpoint_url).hostname or ""
        if (
            region and actual and actual != client.meta.region_name
            and host.endswith((".amazonaws.com", ".amazonaws.com.cn"))
        ):
            continue
        return storage.Bucket(client, name)
    if last_error is not None:
        raise davo.errors.Error(str(last_error)) from last_error
    raise davo.errors.Error("Bucket not found in the configured regions")


def output_finish(output, string):
    prefix = conf.get("THREAD_MAX_COUNT")
    total = prefix + conf.get("ENDED_OUTPUT_MAX_COUNT")
    if len(output) >= total:
        output[prefix:total] = output[prefix + 1 : total] + [string]
    else:
        output.append(string)
