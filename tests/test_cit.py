import sys
from subprocess import CompletedProcess

import pytest
import yaml

from davo import cli
from davo.services import git_tools


@pytest.fixture(params=[("cit",), ("davo", "cit")], ids=["cit", "davo-cit"])
def invoke_cit(request, tmp_path, monkeypatch, mocker):
    entry = request.param
    main = git_tools.main if entry == ("cit",) else cli.main
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(cli.logging.config, "dictConfig")

    def invoke(*arguments):
        monkeypatch.setattr(sys, "argv", [*entry, *arguments])
        return main()

    return invoke


@pytest.fixture
def git_run(mocker):
    return mocker.patch.object(
        git_tools.subprocess, "run", return_value=CompletedProcess([], 0)
    )


@pytest.fixture
def config(tmp_path):
    config_path = tmp_path / "cit.yml"
    projects = [
        {"name": "primary", "path": "main repo", "default": True,
         "tags": ["first"]},
        {"name": "secondary", "path": "child", "default": False,
         "tags": ["second"]},
        {"name": "other", "path": "other", "default": False,
         "tags": ["third"]},
    ]
    for project in projects:
        (tmp_path / project["path"]).mkdir()
    config_path.write_text(yaml.safe_dump({"projects": projects}))
    return config_path


@pytest.mark.parametrize(
    "arguments",
    [
        ["br", "-d", "merged_branch"],
        ["commit", "-m", "some message with spaces"],
        ["commit", "-m", "", "--", "$(echo literal);*"],
        ["-c", "color.ui=false", "log", "--", "path with spaces"],
        ["-C", "child", "status"],
        ["branch", "-a"],
        ["--all", "status"],
        ["-A"],
        ["--help"],
        ["-h"],
        ["status", "--cit-all", "--cit-help"],
        ["--cit-wo", "status"],
        ["--", "init"],
    ],
)
def test_cit_forwards_arguments(invoke_cit, config, git_run, arguments):
    invoke_cit(*arguments)

    git_run.assert_called_once_with(
        ["git", "-C", str(config.parent / "main repo"), *arguments],
        check=False,
    )


def test_cit_default_command(invoke_cit, config, git_run):
    invoke_cit()

    git_run.assert_called_once_with(
        ["git", "-C", str(config.parent / "main repo"), "st"], check=False
    )


def test_cit_all_runs_every_repo_after_repeated_failures(
    invoke_cit, config, git_run, caplog
):
    git_run.side_effect = [CompletedProcess([], 1)] * 2 + [
        CompletedProcess([], 0)
    ]

    assert invoke_cit("--cit-verbose", "--cit-all", "add", "-A") is None

    assert [call.args[0] for call in git_run.call_args_list] == [
        ["git", "-C", str(config.parent / repo), "add", "-A"]
        for repo in ("main repo", "child", "other")
    ]
    assert "Repeating errors" in caplog.text


def test_cit_tag_and_work_dir(invoke_cit, config, git_run):
    workspace = config.parent / "other workspace"
    workspace.mkdir()
    invoke_cit(
        "--cit-work-dir", str(workspace), "--cit-tag", "first",
        "--cit-tag=second", "status",
    )

    assert [call.args[0] for call in git_run.call_args_list] == [
        ["git", "-C", str(workspace / repo), "status"]
        for repo in ("main repo", "child")
    ]


@pytest.mark.parametrize(
    "selectors",
    [
        ["--cit-all", "--cit-search"],
        ["--cit-all", "--cit-tag", "first"],
        ["--cit-search", "--cit-tag", "first"],
    ],
)
def test_cit_rejects_conflicting_selectors(
    invoke_cit, config, git_run, caplog, selectors
):
    invoke_cit(*selectors, "status")

    git_run.assert_not_called()
    message = "Cannot use --cit-all/--cit-search/--cit-tag together"
    assert message in caplog.text


def test_cit_wrapper_help(invoke_cit, git_run, capsys):
    with pytest.raises(SystemExit) as exc:
        invoke_cit("--cit-help")

    assert exc.value.code == 0
    output = capsys.readouterr().out
    for option in (
        "verbose", "search", "all", "tag", "work-dir", "exclude-dir", "help"
    ):
        assert f"--cit-{option}" in output
    git_run.assert_not_called()


@pytest.mark.parametrize("excluded", [(), ("child", "another")])
def test_cit_init(invoke_cit, tmp_path, git_run, excluded):
    projects = {"child", "another", "included"}
    for project in projects:
        (tmp_path / project / ".git").mkdir(parents=True)
    (tmp_path / "not a repo").mkdir()
    options = [
        token for path in excluded for token in ("--cit-exclude-dir", path)
    ]

    invoke_cit(*options, "init")

    git_run.assert_not_called()
    conf = yaml.safe_load((tmp_path / "cit.yml").read_text())
    assert conf["root"] == str(tmp_path)
    defaults = {
        project["path"]: project["default"] for project in conf["projects"]
    }
    assert defaults == {path: path not in excluded for path in projects}


def test_cit_init_as_git_argument(invoke_cit, config, git_run):
    original = config.read_bytes()
    command = ["commit", "-m", "init"]
    invoke_cit(*command)

    expected = ["git", "-C", str(config.parent / "main repo"), *command]
    git_run.assert_called_once_with(expected, check=False)
    assert config.read_bytes() == original
