import contextlib
import hashlib
import unicodedata
from types import SimpleNamespace

import pytest

from davo import cli as davo_cli
from davo import constants, errors
from davo.services.s3sync import (
    cli,
    conf,
    handlers,
    key_normalization,
    tasks,
    utils,
    workers,
)

MD5 = hashlib.md5(b"same").hexdigest()


class FakeKey:
    def __init__(self, bucket, name, content=b"same", etag=None):
        self.bucket = bucket
        self.name = name
        self.content = content
        self.size = len(content)
        self.etag = etag or hashlib.md5(content).hexdigest()
        self.last_modified = "2026-12-03T00:00:00.000Z"

    def copy(self, _bucket_name, name, **_kwargs):
        self.bucket.events.append(("copy", self.name, name))
        copied = FakeKey(
            self.bucket,
            name,
            content=self.content,
            etag=self.etag,
        )
        self.bucket.keys[name] = copied
        return copied

    def delete(self):
        self.bucket.events.append(("delete", self.name))
        self.bucket.keys.pop(self.name, None)


class FakeBucket:
    def __init__(self, *keys):
        self.keys = {key.name: key for key in keys}
        self.events = []
        for key in keys:
            key.bucket = self

    def get_key(self, name):
        return self.keys.get(name)

    def list(self):
        return list(self.keys.values())


def fake_key(name, content=b"same", etag=None):
    return FakeKey(None, name, content=content, etag=etag)


def diff_namespace(path, **options):
    values = {
        "all": False,
        "modes": constants.STATES_ALL,
        "path": str(path),
        "recursive": True,
        "depth": None,
        "file_types": None,
        "ignore_case": False,
        "no_cache": True,
        "md5": False,
        "force_upload": False,
        "force_download": False,
        "brief": True,
        "verbose": False,
    }
    values.update(options)
    return SimpleNamespace(**values)


def configure_diff(monkeypatch, local_paths, remote_keys, local_names):
    monkeypatch.setattr(conf, "init", lambda: None)
    monkeypatch.setattr(utils, "connect_bucket", SimpleNamespace)
    monkeypatch.setattr(
        utils,
        "iter_local_path",
        lambda **_kwargs: local_paths,
    )
    monkeypatch.setattr(
        utils,
        "file_key",
        lambda path: local_names.get(path, ""),
    )
    monkeypatch.setattr(
        utils,
        "iter_remote_path",
        lambda *_args, **_kwargs: iter(remote_keys),
    )


@pytest.mark.parametrize(
    "value",
    (
        "архив/йога/ёлка.txt",
        "café/nested/é.txt",
    ),
)
def test_canonical_key_normalizes_combining_paths(value):
    nfd = unicodedata.normalize("NFD", value)

    assert key_normalization.canonical_key(nfd) == value
    assert key_normalization.comparison_key(nfd) == value
    assert not key_normalization.is_nfc(nfd)


def test_file_path_info_keeps_physical_path_and_normalizes_key():
    nfd_name = unicodedata.normalize("NFD", "ёлка.txt")

    path, key = utils.file_path_info(
        nfd_name,
        project_root="/repo",
        current_root="/repo",
    )

    assert path == "/repo/{}".format(nfd_name)
    assert key == "ёлка.txt"


def test_remote_prefix_lookup_uses_nfc_and_nfd(monkeypatch):
    seen = []

    def iter_remote(_bucket, **params):
        seen.append(params["prefix"])
        return iter(())

    monkeypatch.setattr(utils, "_iter_remote", iter_remote)
    monkeypatch.setitem(
        getattr(conf, "_CONFIG"),
        "PROJECT_ROOT",
        "/repo",
    )
    nfd_path = "/repo/{}".format(unicodedata.normalize("NFD", "йога"))

    assert not list(
        utils.iter_remote_path(
            object(),
            nfd_path,
            recursive=True,
            include_non_nfc=True,
        )
    )
    assert seen == ["йога", unicodedata.normalize("NFD", "йога")]


def test_local_nfd_and_remote_nfc_compare_equal(tmp_path, monkeypatch):
    nfd_name = unicodedata.normalize("NFD", "ёлка.txt")
    local_path = tmp_path / nfd_name
    local_path.write_bytes(b"same")
    remote = SimpleNamespace(
        name="ёлка.txt",
        size=4,
        etag=MD5,
        last_modified="2026-12-03T00:00:00.000Z",
    )
    configure_diff(
        monkeypatch,
        [str(local_path)],
        [remote],
        {str(local_path): "ёлка.txt", str(tmp_path): ""},
    )

    _bucket, result = handlers.on_diff(
        diff_namespace(tmp_path),
        print_details=False,
    )

    assert result["ёлка.txt"]["state"] == constants.STATE_EQUAL
    assert result["ёлка.txt"]["local_path"] == str(local_path)


def test_new_local_file_retains_path_but_uses_nfc_upload_name(
    tmp_path, monkeypatch
):
    nfd_name = unicodedata.normalize("NFD", "йога.txt")
    local_path = tmp_path / nfd_name
    local_path.write_bytes(b"same")
    configure_diff(
        monkeypatch,
        [str(local_path)],
        [],
        {str(local_path): "йога.txt", str(tmp_path): ""},
    )

    _bucket, result = handlers.on_diff(
        diff_namespace(tmp_path),
        print_details=False,
    )

    data = result["йога.txt"]
    assert data["local_name"] == "йога.txt"
    assert data["local_path"] == str(local_path)


def test_local_normalized_collision_stops_diff(tmp_path, monkeypatch):
    nfc_path = tmp_path / "й.txt"
    nfd_path = tmp_path / unicodedata.normalize("NFD", "й.txt")
    nfc_path.write_bytes(b"one")
    nfd_path.write_bytes(b"two")
    configure_diff(
        monkeypatch,
        [str(nfc_path), str(nfd_path)],
        [],
        {
            str(nfc_path): "й.txt",
            str(nfd_path): "й.txt",
            str(tmp_path): "",
        },
    )

    with pytest.raises(errors.UserError, match="same normalized identity"):
        handlers.on_diff(diff_namespace(tmp_path), print_details=False)


def test_remote_comparison_collision_stops_diff(tmp_path, monkeypatch):
    remote_keys = [
        SimpleNamespace(
            name=name,
            size=4,
            etag=MD5,
            last_modified="2026-12-03T00:00:00.000Z",
        )
        for name in ("File.txt", "file.txt")
    ]
    configure_diff(monkeypatch, [], remote_keys, {str(tmp_path): ""})

    with pytest.raises(errors.UserError, match="same normalized identity"):
        handlers.on_diff(
            diff_namespace(tmp_path, ignore_case=True),
            print_details=False,
        )


@pytest.mark.parametrize("no_cache", (False, True))
def test_ordinary_sync_rejects_non_nfc_remote_key(
    tmp_path, monkeypatch, no_cache
):
    legacy = unicodedata.normalize("NFD", "ёлка.txt")
    remote = SimpleNamespace(
        name=legacy,
        size=4,
        etag=MD5,
        last_modified="2026-12-03T00:00:00.000Z",
    )
    seen = []
    configure_diff(monkeypatch, [], [remote], {str(tmp_path): ""})

    def iter_remote(*_args, **kwargs):
        seen.append(kwargs)
        return iter([remote])

    monkeypatch.setattr(utils, "iter_remote_path", iter_remote)
    monkeypatch.setattr(handlers.cache.cache, "init", lambda: None)
    monkeypatch.setattr(
        handlers.cache.cache, "needs_full_refresh", lambda: False
    )

    with pytest.raises(errors.UserError, match="unicode fix"):
        handlers.on_diff(
            diff_namespace(tmp_path, no_cache=no_cache),
            print_details=False,
        )

    assert seen[0]["include_non_nfc"] is True
    assert seen[0]["cached"] is not no_cache


def test_audit_classifies_all_issue_types():
    nfc = "ёлка.txt"
    nfd = unicodedata.normalize("NFD", nfc)

    assert key_normalization.audit_keys([fake_key(nfd)])[0].status == (
        key_normalization.STATUS_NON_NFC
    )
    assert key_normalization.audit_keys(
        [fake_key(nfc), fake_key(nfd)]
    )[0].status == key_normalization.STATUS_DUPLICATE
    assert key_normalization.audit_keys(
        [fake_key(nfc, b"one"), fake_key(nfd, b"different")]
    )[0].status == key_normalization.STATUS_CONFLICT
    assert key_normalization.audit_keys(
        [fake_key(nfc, etag="0" * 32), fake_key(nfd, etag="1" * 32)]
    )[0].status == key_normalization.STATUS_CONFLICT
    assert key_normalization.audit_keys(
        [fake_key(nfc, etag="{}-2".format(MD5)), fake_key(nfd)]
    )[0].status == key_normalization.STATUS_UNVERIFIABLE


def test_repair_copies_verifies_then_deletes_legacy_key():
    nfc = "путь/й.txt"
    nfd = unicodedata.normalize("NFD", nfc)
    source = fake_key(nfd)
    bucket = FakeBucket(source)
    issue = key_normalization.audit_keys([source])[0]

    outcome = key_normalization.repair_issue(bucket, "bucket", issue)

    assert outcome.resolved
    assert list(bucket.keys) == [nfc]
    assert bucket.events == [("copy", nfd, nfc), ("delete", nfd)]
    assert not key_normalization.audit_keys(bucket.keys.values())


def test_repair_retains_nfc_and_deletes_verified_duplicate():
    nfc = "й.txt"
    nfd = unicodedata.normalize("NFD", nfc)
    canonical = fake_key(nfc)
    legacy = fake_key(nfd)
    bucket = FakeBucket(canonical, legacy)
    issue = key_normalization.audit_keys(bucket.keys.values())[0]

    outcome = key_normalization.repair_issue(bucket, "bucket", issue)

    assert outcome.resolved
    assert bucket.keys[nfc] is canonical
    assert bucket.events == [("delete", nfd)]


def test_repair_creates_nfc_for_multiple_non_nfc_duplicates():
    canonical = "Å.txt"
    first = fake_key("A\u030a.txt")
    second = fake_key("\u212b.txt")
    bucket = FakeBucket(first, second)
    issue = key_normalization.audit_keys(bucket.keys.values())[0]

    outcome = key_normalization.repair_issue(bucket, "bucket", issue)

    assert outcome.resolved
    assert list(bucket.keys) == [canonical]
    assert bucket.events[0][0] == "copy"
    assert {event[1] for event in bucket.events[1:]} == {
        first.name,
        second.name,
    }


def test_repair_never_overwrites_target_that_appears_after_audit():
    nfc = "é.txt"
    nfd = unicodedata.normalize("NFD", nfc)
    source = fake_key(nfd)
    bucket = FakeBucket(source)
    issue = key_normalization.audit_keys(bucket.keys.values())[0]
    existing = fake_key(nfc, content=b"other")
    existing.bucket = bucket
    bucket.keys[nfc] = existing

    outcome = key_normalization.repair_issue(bucket, "bucket", issue)

    assert not outcome.resolved
    assert bucket.keys[nfc] is existing
    assert bucket.keys[nfd] is source
    assert not bucket.events


def test_repair_keeps_source_when_copied_target_fails_verification():
    nfc = "é.txt"
    nfd = unicodedata.normalize("NFD", nfc)
    source = fake_key(nfd)
    bucket = FakeBucket(source)
    issue = key_normalization.audit_keys(bucket.keys.values())[0]

    def bad_copy(_bucket_name, name, **_kwargs):
        bucket.events.append(("copy", source.name, name))
        target = fake_key(name, content=b"different")
        target.bucket = bucket
        bucket.keys[name] = target
        return target

    source.copy = bad_copy

    outcome = key_normalization.repair_issue(bucket, "bucket", issue)

    assert not outcome.resolved
    assert outcome.changed
    assert nfd in bucket.keys
    assert not any(event[0] == "delete" for event in bucket.events)


@pytest.mark.parametrize(
    "keys",
    (
        lambda: [
            fake_key("é.txt", b"one"),
            fake_key(unicodedata.normalize("NFD", "é.txt"), b"two"),
        ],
        lambda: [
            fake_key("é.txt", etag="{}-2".format(MD5)),
            fake_key(unicodedata.normalize("NFD", "é.txt")),
        ],
    ),
)
def test_repair_preserves_conflicts_and_unverifiable_groups(keys):
    source_keys = keys()
    bucket = FakeBucket(*source_keys)
    issue = key_normalization.audit_keys(bucket.keys.values())[0]

    outcome = key_normalization.repair_issue(bucket, "bucket", issue)

    assert not outcome.resolved
    assert not bucket.events
    assert set(bucket.keys) == {key.name for key in source_keys}


def test_unicode_cli_is_wired_for_standalone_and_main_parser(tmp_path):
    standalone = cli.init_parser().parse_args(
        ["unicode", "check", str(tmp_path)]
    )
    integrated = davo_cli.init_parser().parse_args(
        ["s3", "unicode", "fix", str(tmp_path)]
    )

    assert standalone.func is handlers.on_unicode_check
    assert standalone.path == str(tmp_path)
    assert integrated.func is handlers.on_unicode_fix
    assert integrated.path == str(tmp_path)


def test_unicode_check_uses_live_recursive_scan_and_fails_on_issue(
    monkeypatch,
):
    legacy = fake_key(unicodedata.normalize("NFD", "ё.txt"))
    kwargs = []
    monkeypatch.setattr(conf, "init", lambda: None)
    monkeypatch.setattr(utils, "connect_bucket", object)

    def iter_remote(*_args, **options):
        kwargs.append(options)
        return iter([legacy])

    monkeypatch.setattr(utils, "iter_remote_path", iter_remote)

    with pytest.raises(SystemExit) as exc:
        handlers.on_unicode_check(SimpleNamespace(path="nested"))

    assert exc.value.code == 1
    assert kwargs == [
        {
            "recursive": True,
            "cached": False,
            "include_non_nfc": True,
        }
    ]


def test_unicode_fix_invalidates_cache_after_mutation(monkeypatch):
    nfd = unicodedata.normalize("NFD", "ё.txt")
    source = fake_key(nfd)
    bucket = FakeBucket(source)
    invalidated = []
    monkeypatch.setattr(conf, "init", lambda: None)
    monkeypatch.setattr(conf, "get", lambda key, default=None: "bucket")
    monkeypatch.setattr(utils, "connect_bucket", lambda: bucket)
    monkeypatch.setattr(
        utils,
        "iter_remote_path",
        lambda *_args, **_kwargs: iter(list(bucket.keys.values())),
    )
    monkeypatch.setattr(
        handlers,
        "_invalidate_cache",
        lambda: invalidated.append(True),
    )

    handlers.on_unicode_fix(SimpleNamespace(path="."))
    handlers.on_unicode_fix(SimpleNamespace(path="."))

    assert invalidated == [True]
    assert list(bucket.keys) == ["ё.txt"]


def test_upload_task_receives_nfc_name_from_update(monkeypatch):
    queued = []

    class Pool:
        def __init__(self, _count):
            self.results = []

        def add_task(self, task):
            queued.append(task)
            self.results.append(
                workers.TaskResult(
                    name=task.name,
                    action=str(task),
                    succeeded=True,
                    size=task.size(),
                )
            )

        def start(self, _output):
            pass

        def join(self):
            pass

    @contextlib.contextmanager
    def output(**_kwargs):
        yield []

    monkeypatch.setattr(workers, "ThreadPool", Pool)
    monkeypatch.setattr("davo.utils.prnt.progress_output", output)
    monkeypatch.setattr(conf, "get", lambda _key: 1)
    files = {
        "й.txt": {
            "state": constants.STATE_LOCAL_NEW,
            "local_name": "й.txt",
            "local_path": "/tmp/и\u0306.txt",
            "local_size": 1,
            "comment": [],
        }
    }
    namespace = SimpleNamespace(
        upload=True,
        delete_local=False,
        quiet=True,
        download=False,
        delete_remote=False,
        rename_remote=False,
        rename_local=False,
        replace_upload=False,
        replace_download=False,
        limit=0,
    )

    handlers._update(object(), files, namespace)  # pylint: disable=protected-access

    assert isinstance(queued[0], tasks.Upload)
    assert queued[0].name == "й.txt"
    assert unicodedata.is_normalized("NFC", queued[0].name)


def test_rename_local_uses_exact_source_and_nfc_destination(
    tmp_path, monkeypatch
):
    nfd_name = unicodedata.normalize("NFD", "й.txt")
    source = tmp_path / nfd_name
    source.write_bytes(b"same")
    monkeypatch.setattr(
        conf,
        "get",
        lambda key: str(tmp_path) if key == "PROJECT_ROOT" else None,
    )
    remote = SimpleNamespace(name=unicodedata.normalize("NFD", "ё.txt"))
    task = tasks.RenameLocal().init(
        object(),
        remote.name,
        {"key": remote, "local_path": str(source)},
    )

    task.handler()

    assert not source.exists()
    assert (tmp_path / "ё.txt").read_bytes() == b"same"
