import contextlib
import os
import queue
from types import SimpleNamespace

import pytest

from davo import constants
from davo.services.s3sync import cli, conf, handlers, tasks, workers


class FakeTask:
    def __init__(self, name, action, failure=None, size=0, completed=None):
        self.name = name
        self.action = action
        self.failure = failure
        self.task_size = size
        self.completed = completed

    def __str__(self):
        return self.action

    def exec(self, worker=None):
        del worker
        if self.failure:
            raise self.failure
        if self.completed is not None:
            self.completed.append(self.name)

    def size(self):
        return self.task_size


class FakeDownloadKey:  # pylint: disable=too-few-public-methods
    def __init__(self, content, failure=None, report_progress=False):
        self.content = content
        self.failure = failure
        self.report_progress = report_progress

    def get_contents_to_filename(self, filename, cb, num_cb):
        assert num_cb == 20
        if self.report_progress:
            cb(0, len(self.content))
        with open(filename, "wb") as target:
            target.write(self.content)
        if self.failure:
            raise self.failure
        if self.report_progress:
            cb(len(self.content), len(self.content))


def _download(target, content, expected_size=None, **key_options):
    data = {
        "key": FakeDownloadKey(content, **key_options),
        "local_path": str(target),
        "size": len(content) if expected_size is None else expected_size,
    }
    return tasks.Download().init(object(), target.name, data)


def _part_files(directory):
    return [
        path
        for path in directory.iterdir()
        if path.name.endswith(".part")
    ]


@pytest.mark.parametrize(
    "action",
    ("upload", "delete_remote", "rename_remote"),
)
def test_thread_pool_records_failures_and_continues(action):
    completed = []
    pool = workers.ThreadPool(1)
    pool.add_task(
        FakeTask(
            "broken.txt",
            action,
            failure=RuntimeError("service unavailable"),
        )
    )
    pool.add_task(FakeTask("good.txt", action, size=7, completed=completed))

    pool.start([])
    pool.join()

    assert completed == ["good.txt"]
    assert len(pool.results) == 2
    failure = next(result for result in pool.results if not result.succeeded)
    success = next(result for result in pool.results if result.succeeded)
    assert failure.name == "broken.txt"
    assert failure.action == action
    assert failure.exception_type == "RuntimeError"
    assert failure.exception_text == "service unavailable"
    assert success.name == "good.txt"
    assert success.size == 7


def test_worker_emits_one_completion_callback():
    task_queue = queue.Queue()
    callback_queue = queue.Queue()
    results = []
    task_queue.put(FakeTask("good.txt", "upload", size=3))
    worker = workers._Worker(  # pylint: disable=protected-access
        index=0,
        task_queue=task_queue,
        cb_queue=callback_queue,
        result_callback=results.append,
        output=[],
    )

    worker.start()
    worker.join()

    assert callback_queue.get_nowait() == ("good.txt", 100, 3)
    with pytest.raises(queue.Empty):
        callback_queue.get_nowait()
    assert len(results) == 1


def test_on_update_exits_one_and_reports_completed_totals(
    monkeypatch,
    caplog,
):
    caplog.set_level("INFO")
    failure = workers.TaskResult(
        name="broken.txt",
        action="download",
        succeeded=False,
        exception_type="OSError",
        exception_text="connection lost",
    )
    summary = handlers.UpdateSummary(
        succeeded=2,
        failed=1,
        skipped=3,
        size=11,
        failures=(failure,),
    )
    monkeypatch.setattr(conf, "init", lambda: None)
    monkeypatch.setattr(conf, "get", lambda _key: 1)
    monkeypatch.setattr(
        handlers,
        "on_diff",
        lambda _namespace, print_details: (
            object(),
            {str(i): {} for i in range(6)},
        ),
    )
    monkeypatch.setattr(handlers, "_update", lambda *_args: summary)

    with pytest.raises(SystemExit) as exc:
        handlers.on_update(SimpleNamespace(threads=0))

    assert exc.value.code == 1
    assert "2 actions succeeded, 1 failed, 3 skipped" in caplog.text


def test_update_summary_uses_completed_task_results(tmp_path, monkeypatch):
    good = tmp_path / "good.txt"
    good.write_text("remove", encoding="utf-8")
    missing = tmp_path / "missing.txt"
    files = {
        "good.txt": {
            "state": constants.STATE_LOCAL_NEW,
            "local_path": str(good),
            "comment": [],
        },
        "missing.txt": {
            "state": constants.STATE_LOCAL_NEW,
            "local_path": str(missing),
            "comment": [],
        },
        "equal.txt": {
            "state": constants.STATE_EQUAL,
            "comment": [],
        },
    }
    disabled_actions = dict.fromkeys(
        (
            "upload",
            "download",
            "delete_remote",
            "rename_remote",
            "rename_local",
            "replace_upload",
            "replace_download",
        ),
        False,
    )
    namespace = SimpleNamespace(
        **disabled_actions,
        delete_local=True,
        quiet=True,
        limit=0,
    )

    @contextlib.contextmanager
    def output(initial_len):
        yield [""] * initial_len

    monkeypatch.setitem(conf._CONFIG, "THREAD_MAX_COUNT", 1)
    monkeypatch.setattr("davo.utils.prnt.progress_output", output)

    summary = handlers._update(  # pylint: disable=protected-access
        object(),
        files,
        namespace,
    )

    assert summary.succeeded == 1
    assert summary.failed == 1
    assert summary.skipped == 1
    assert summary.size == 0
    assert summary.failures[0].name == "missing.txt"
    assert summary.failures[0].action == "delete_local"
    assert not good.exists()


def test_download_atomically_installs_valid_file(tmp_path, monkeypatch):
    target = tmp_path / "nested" / "file.txt"
    replacements = []
    real_replace = os.replace

    def replace(source, destination):
        replacements.append((source, destination))
        real_replace(source, destination)

    monkeypatch.setattr(tasks.os, "replace", replace)

    _download(target, b"complete").handler()

    assert target.read_bytes() == b"complete"
    assert len(replacements) == 1
    source, destination = replacements[0]
    assert os.path.dirname(source) == str(target.parent)
    assert source.endswith(".part")
    assert destination == str(target)
    assert _part_files(target.parent) == []


def test_download_size_mismatch_removes_new_file_and_temp(tmp_path):
    target = tmp_path / "file.txt"

    with pytest.raises(OSError, match="downloaded size mismatch"):
        _download(target, b"partial", expected_size=20).handler()

    assert not target.exists()
    assert _part_files(tmp_path) == []


def test_failed_download_removes_new_file_and_temp(tmp_path):
    target = tmp_path / "file.txt"

    with pytest.raises(RuntimeError, match="connection lost"):
        _download(
            target,
            b"partial",
            failure=RuntimeError("connection lost"),
        ).handler()

    assert not target.exists()
    assert _part_files(tmp_path) == []


def test_failed_replace_download_preserves_target(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original")

    with pytest.raises(RuntimeError, match="connection lost"):
        _download(
            target,
            b"partial",
            failure=RuntimeError("connection lost"),
        ).handler()

    assert target.read_bytes() == b"original"
    assert _part_files(tmp_path) == []


def test_empty_download_progress_does_not_divide_by_zero(tmp_path):
    target = tmp_path / "empty.txt"
    worker = SimpleNamespace(
        cb_queue=None,
        index=0,
        output=[""],
        speed=lambda current: current,
        speed_list=[],
    )

    _download(target, b"", report_progress=True).exec(worker=worker)

    assert target.read_bytes() == b""
    assert _part_files(tmp_path) == []


def test_single_thread_pool_executes_queue():
    completed = []
    pool = workers.ThreadPool(1)
    pool.add_task(FakeTask("one.txt", "download", completed=completed))

    pool.start([])
    pool.join()

    assert completed == ["one.txt"]
    assert [result.succeeded for result in pool.results] == [True]


def test_thread_pool_rejects_non_positive_count():
    with pytest.raises(ValueError, match="thread count must be positive"):
        workers.ThreadPool(0)


@pytest.mark.parametrize("value", ("0", "-1"))
def test_update_parser_rejects_non_positive_thread_count(value):
    parser = cli.init_parser()

    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["update", "-t", value])

    assert exc.value.code == 2
