import pytest
from boto.resultset import ResultSet
from boto.s3.key import Key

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


def _page(*names, truncated=False):
    page = ResultSet()
    page.is_truncated = truncated
    for name in names:
        key = Key(name=name)
        key.size = 5
        page.append(key)
    return page


def test_scoped_refresh(local_cache, mocker):
    bucket = mocker.Mock()
    bucket.get_all_keys.return_value = _page("a", "a/old", "a-other")
    utils.update_cache(bucket)
    bucket.get_all_keys.return_value = _page("a/new", "a-other")
    assert utils.update_cache(bucket, prefix="a") == 1
    names = {row["name"] for row in local_cache.select()}
    assert names == {"a/new", "a-other"}

    bucket.get_all_keys.side_effect = OSError("offline")
    with pytest.raises(OSError, match="offline"):
        utils.update_cache(bucket, prefix="a")
    assert local_cache.select_one("a/new")

    bucket.get_all_keys.side_effect = None
    bucket.get_all_keys.return_value = _page()
    assert utils.update_cache(bucket, prefix="a") == 0
    assert local_cache.select_one("a-other")
    assert not local_cache.select_one("a/new")


def test_partial_refresh_persists(local_cache, mocker):
    bucket = mocker.Mock()
    bucket.get_all_keys.return_value = _page("a")
    utils.update_cache(bucket, prefix="a")
    local_cache.close()
    local_cache.init()
    assert local_cache.needs_full_refresh()
    utils.update_cache(bucket)
    assert not local_cache.needs_full_refresh()


@pytest.mark.usefixtures("local_cache")
def test_progress_before_next_page(mocker, capsys, monkeypatch):
    monkeypatch.setattr(utils.sys.stderr, "isatty", lambda: True)
    bucket = mocker.Mock()
    names = [f"key-{index:04}" for index in range(1037)]

    def listing(prefix, marker):
        assert prefix == ""
        if not marker:
            return _page(*names[:1000], truncated=True)
        assert marker == names[999]
        assert "1000 objects" in capsys.readouterr().err
        return _page(*names[1000:])

    bucket.get_all_keys.side_effect = listing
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
def test_noninteractive_refresh_is_quiet(mocker, capsys):
    bucket = mocker.Mock()
    bucket.get_all_keys.return_value = _page("a")
    assert utils.update_cache(bucket, show_progress=True) == 1
    assert capsys.readouterr().err == ""
