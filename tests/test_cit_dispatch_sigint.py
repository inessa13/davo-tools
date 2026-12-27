import signal
from unittest.mock import Mock, call

from davo.services import cit_dispatch


def test_sigint_during_launch_does_not_emit_canceled_job(monkeypatch):
    projects = [(f"repo-{index}", ".") for index in range(5)]
    statuses = iter((0, None, 1, -signal.SIGINT))
    launched = []
    emitted = []
    progress = Mock(enabled=True)
    cancel = Mock()

    def launch(job, *_):
        launched.append(job.name)
        job.process = Mock()
        job.process.poll.return_value = next(statuses)
        if job.name == "repo-3":
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(cit_dispatch, "_launch", launch)
    monkeypatch.setattr(cit_dispatch, "_Progress", Mock(return_value=progress))
    monkeypatch.setattr(cit_dispatch, "_cancel", cancel)
    monkeypatch.setattr(
        "davo.services.cit_dispatch._Job.invocation_error", lambda _: False
    )
    monkeypatch.setattr(
        "davo.services.cit_dispatch._Job.emit",
        lambda job: emitted.append(job.name),
    )

    assert cit_dispatch.dispatch(projects, ["status"], workers=3) == 130
    assert emitted == ["repo-0", "repo-2"]
    assert cancel.call_count == 1
    canceled = [job.name for job in cancel.call_args.args[0]]
    assert canceled == ["repo-1", "repo-3"]
    assert launched == ["repo-0", "repo-1", "repo-2", "repo-3"]
    assert progress.show.call_args_list == [call(0), call(1), call(2)]
