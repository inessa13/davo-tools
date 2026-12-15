from datetime import datetime, timezone

import pytest
from botocore.exceptions import ClientError

from davo import cli, errors
from davo.services.s3sync import cache, utils


@pytest.fixture(name="local_cache")
def _local_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(
        utils.conf, "get",
        {"PROJECT_ROOT": str(tmp_path), "CACHE_FILE_NAME": "cache.db"}.get,
    )
    instance = cache.Cache()
    instance.init()
    monkeypatch.setattr(cache, "cache", instance)
    yield instance
    instance.close()


def _page(stub, *names, prefix="", token=None, next_token=None):
    expected = {"Bucket": "test-bucket", "Prefix": prefix}
    if token:
        expected["ContinuationToken"] = token
    page = {"IsTruncated": bool(next_token), "Contents": [
        {"Key": name, "Size": 5, "ETag": '"etag"',
         "LastModified": datetime(2026, 12, 1, tzinfo=timezone.utc)}
        for name in names
    ]}
    if next_token:
        page["NextContinuationToken"] = next_token
    stub.add_response("list_objects_v2", page, expected)


def test_scoped_refresh(local_cache, stubbed_s3):
    bucket, stub = stubbed_s3
    _page(stub, "a", "a/old", "a-other")
    utils.update_cache(bucket)
    _page(stub, "a/", "a/new", "a-other", prefix="a")
    assert utils.update_cache(bucket, prefix="a") == 1
    names = {row["name"] for row in local_cache.select()}
    assert names == {"a/new", "a-other"}
    assert local_cache.select_one("a/new") == {
        "name": "a/new", "size": 5,
        "last_modified": "2026-12-01T00:00:00.000Z", "etag": '"etag"',
    }

    _page(stub, "a/partial", prefix="a", next_token="cursor")
    stub.add_client_error(
        "list_objects_v2", "SlowDown", http_status_code=503,
        expected_params={"Bucket": bucket.name, "Prefix": "a",
                         "ContinuationToken": "cursor"},
    )
    with pytest.raises(ClientError, match="SlowDown"):
        utils.update_cache(bucket, prefix="a")
    assert local_cache.select_one("a/new")
    assert not local_cache.select_one("a/partial")

    _page(stub, prefix="a")
    assert utils.update_cache(bucket, prefix="a") == 0
    assert local_cache.select_one("a-other")
    assert not local_cache.select_one("a/new")


def test_partial_refresh_persists(local_cache, stubbed_s3):
    bucket, stub = stubbed_s3
    _page(stub, "a", prefix="a")
    utils.update_cache(bucket, prefix="a")
    local_cache.close()
    local_cache.init()
    assert local_cache.needs_full_refresh()
    _page(stub, "a")
    utils.update_cache(bucket)
    assert not local_cache.needs_full_refresh()


@pytest.mark.usefixtures("local_cache")
def test_progress_before_next_page(stubbed_s3, capsys, monkeypatch):
    monkeypatch.setattr(utils.sys.stderr, "isatty", lambda: True)
    bucket, stub = stubbed_s3
    names = [f"key-{index:04}" for index in range(1037)]
    _page(stub, *names[:1000], next_token="next")
    _page(stub, *names[1000:], token="next")

    def check_progress(params, **_kwargs):
        if "ContinuationToken" in params:
            assert "1000 objects" in capsys.readouterr().err

    bucket.client.meta.events.register(
        "before-parameter-build.s3.ListObjectsV2", check_progress,
    )
    assert utils.update_cache(bucket, show_progress=True) == 1037
    assert "1037 objects" in capsys.readouterr().err


@pytest.mark.usefixtures("local_cache")
def test_relative_path(tmp_path, monkeypatch):
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    assert utils.cache_update_prefix(None) == ""
    assert utils.cache_update_prefix(".") == "nested"
    assert utils.cache_update_prefix("../photos/") == "photos"
    assert utils.cache_update_prefix("..") == ""
    with pytest.raises(errors.UserError):
        utils.cache_update_prefix("../..")


@pytest.mark.parametrize("arguments", [[], ["photos/2026"]])
def test_cache_update_parser(arguments):
    args = cli.init_parser().parse_args(["s3", "cache-update", *arguments])
    assert args.path == (arguments[0] if arguments else None)


@pytest.mark.usefixtures("local_cache")
def test_noninteractive_refresh_is_quiet(stubbed_s3, capsys):
    bucket, stub = stubbed_s3
    _page(stub, "a")
    assert utils.update_cache(bucket, show_progress=True) == 1
    assert capsys.readouterr().err == ""
