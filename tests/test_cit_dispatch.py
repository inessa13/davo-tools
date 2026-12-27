import os
import shlex
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pexpect
import pytest
import yaml


@pytest.fixture(name="entry", params=["cit", "davo"])
def fixture_entry(request):
    scripts = Path(sys.executable).parent
    if request.param == "cit":
        return [str(scripts / "cit")]
    return [str(scripts / "davo"), "cit"]


@pytest.fixture(name="workspace")
def fixture_workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    root = tmp_path / "workspace"
    root.mkdir()

    def select_repos(count):
        repos = [root / f"repo-{index}" for index in range(count)]
        for repo in repos:
            repo.mkdir()
        (root / "cit.yml").write_text(yaml.safe_dump({
            "projects": [
                {"name": repo.name, "path": repo.name, "default": True}
                for repo in repos
            ],
        }))
        return root, repos

    return select_repos


@pytest.fixture(name="fake_git")
def fixture_fake_git(tmp_path, monkeypatch):
    executable = tmp_path / "git"
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    def install(body):
        executable.write_text(f"#!{sys.executable}\n" + textwrap.dedent('''
            import os
            import signal
            import subprocess
            import sys
            import time
            from pathlib import Path

            repo = Path(sys.argv[2])
            (repo / "started").touch()

            def wait_for(path):
                deadline = time.monotonic() + 10
                while not path.exists():
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"never saw {path}")
                    time.sleep(0.01)
        ''') + textwrap.dedent(body))
        executable.chmod(0o755)

    return install


def run(entry, root, *command):
    return subprocess.run(
        [*entry, *command], cwd=root, capture_output=True, text=True,
        check=False, timeout=15,
    )


def git(repo, *command):
    return subprocess.check_output(["git", "-C", repo, *command], text=True)


def init_git(repo):
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com",
        "commit", "-q", "--allow-empty", "-m", "root")


def log_real_git(tmp_path, monkeypatch):
    git_path = shutil.which("git")
    log = tmp_path / "launches"
    wrapper = tmp_path / "git"
    wrapper.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$2" >> {shlex.quote(str(log))}\n'
        f'exec {shlex.quote(git_path)} "$@"\n'
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return log


@pytest.mark.parametrize("command, diagnostic", [
    (["unknown-alias"], "is not a git command"),
    (["branch", "--unknown-flag"], "unknown option"),
    (["--unknown-flag", "status"], "unknown option"),
    (["log", "--unknown-flag"], "unrecognized argument"),
    (["diff", "--unknown-flag"], "invalid option"),
    (["commit", "-m"], "requires a value"),
    (["branch", "-d"], "branch name required"),
    (["-C"], "no directory given"),
])
def test_real_git_rejects_invocation_once(
    entry, workspace, tmp_path, monkeypatch, *, command, diagnostic
):
    root, repos = workspace(3)
    for repo in repos:
        init_git(repo)
    git(repos[1], "config", "alias.unknown-alias", "status")
    log = log_real_git(tmp_path, monkeypatch)

    result = run(entry, root, *command)

    assert result.returncode == 1
    assert diagnostic in result.stderr and diagnostic not in result.stdout
    assert log.read_text().splitlines() == [str(repos[0])]


def test_real_git_global_alias_missing_branches_and_success(
    entry, workspace, tmp_path, monkeypatch
):
    root, repos = workspace(3)
    for repo in repos:
        init_git(repo)
    git(repos[0], "config", "--global", "alias.br", "branch")
    git(repos[0], "config", "alias.local-status", "status --short")
    git(repos[-1], "branch", "develop")
    log = log_real_git(tmp_path, monkeypatch)

    result = run(entry, root, "br", "-d", "develop")

    assert result.returncode == 1
    assert result.stderr.count("branch 'develop' not found") == 2
    assert "Deleted branch develop" in result.stdout
    assert set(log.read_text().splitlines()) == set(map(str, repos))
    assert run(entry, root, "status", "--short").returncode == 0
    result = run(entry, root, "local-status")
    assert result.returncode == 1
    assert "[repo-0]" in result.stdout
    assert "is not a git command" in result.stderr


def test_default_gate_worker_bound_and_ordered_streams(
    entry, workspace, fake_git
):
    root, _ = workspace(7)
    fake_git('''
        index = int(repo.name.split("-")[1])
        if index == 0:
            time.sleep(0.1)
            assert not (repo.parent / "repo-1/started").exists()
            (repo / "done").touch()
        else:
            assert (repo.parent / "repo-0/done").exists()
        if 1 <= index <= 4:
            for peer in range(1, 5):
                wait_for(repo.parent / f"repo-{peer}/started")
            assert not (repo.parent / "repo-5/started").exists()
            (repo / "bounded").touch()
            for peer in range(1, 5):
                wait_for(repo.parent / f"repo-{peer}/bounded")
        if index == 1:
            wait_for(repo.parent / "repo-4/done")
        print(f"stdout-{index}")
        print(f"stderr-{index}", file=sys.stderr)
        (repo / "done").touch()
        if index in (1, 4):
            print("usage: git command", file=sys.stderr)
            sys.exit(129)
    ''')

    result = run(entry, root, "command")

    assert result.returncode == 1
    assert result.stdout.splitlines()[1:] == [
        line for index in range(7) for line in
        (f"[repo-{index}]", f"stdout-{index}")
    ]
    assert result.stderr.count("usage: git command") == 2
    assert result.stderr.replace("usage: git command\n", "").splitlines() == [
        line for index in range(7) for line in
        (f"[repo-{index}]", f"stderr-{index}")
    ]


def test_stops_launches_after_later_error(entry, workspace, fake_git):
    root, repos = workspace(5)
    (root / ".davo-tools.yaml").write_text("cit: {workers: 2}")
    fake_git('''
        if repo.name == "repo-1":
            wait_for(repo.parent / "repo-2/started")
            print("error: unknown option `bad'", file=sys.stderr)
            sys.exit(129)
        if repo.name == "repo-2":
            time.sleep(0.4)
            print("already running")
    ''')

    result = run(entry, root, "command")

    assert result.returncode == 1
    assert "already running" in result.stdout
    assert not (repos[3] / "started").exists()
    assert not (repos[4] / "started").exists()


def test_terminal_prints_ready_blocks_in_order(
    entry, workspace, fake_git, monkeypatch, tmp_path
):
    root, repos = workspace(4)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    fake_git('''
        if repo.name in ("repo-1", "repo-3"):
            wait_for(repo / "release")
        print(f"out-{repo.name}")
        print(f"err-{repo.name}", file=sys.stderr)
    ''')

    with pexpect.spawn(entry[0], [*entry[1:], "command"], cwd=root,
                       encoding="utf-8", timeout=10) as child:
        child.expect_exact(">\x1b[94mgit command\x1b[0m")
        child.expect_exact("0/4")
        child.expect_exact("\r\x1b[2K[\x1b[93mrepo-0\x1b[0m]")
        child.expect_exact("out-repo-0\r\nerr-repo-0\r\n")
        child.expect_exact("1/4")
        child.expect_exact("2/4")
        assert "repo-2" not in str(child.before)
        capture, = tmp_path.glob("cit-*")
        assert not list(capture.glob("0.*"))
        assert (capture / "2.out").exists()

        (repos[1] / "release").touch()
        for index in (1, 2):
            child.expect_exact(f"[\x1b[93mrepo-{index}\x1b[0m]")
            child.expect_exact(f"out-repo-{index}\r\nerr-repo-{index}\r\n")
        child.expect_exact("3/4")
        (repos[3] / "release").touch()
        child.expect_exact("out-repo-3\r\nerr-repo-3\r\n")
        child.expect_exact("4/4\r\x1b[2K")
        child.expect(pexpect.EOF)
        assert "repo-" not in str(child.before)
        child.close()
        assert child.exitstatus == 0


def test_real_git_terminal_colors(entry, workspace, monkeypatch):
    root, repos = workspace(1)
    init_git(repos[0])
    git(repos[0], "config", "color.branch.current", "red")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    command = ["branch", "--list", "main"]
    for args, expected in (
        (command, "* \x1b[31mmain\x1b[m"),
        (["-c", "color.ui=false", *command], "* main"),
        ([*command, "--no-color"], "* main"),
    ):
        with pexpect.spawn(entry[0], [*entry[1:], *args], cwd=root,
                           encoding="utf-8", timeout=10) as child:
            child.expect(pexpect.EOF)
            assert expected in str(child.before)
            child.close()
            assert child.exitstatus == 0

    redirected = run(entry, root, *command)
    assert "[repo-0]\n* main\n" in redirected.stdout
    assert "\x1b" not in redirected.stdout + redirected.stderr


def test_terminal_progress_and_cancellation_after_fan_out(
    entry, workspace, fake_git
):
    root, repos = workspace(6)
    (root / ".davo-tools.yaml").write_text("cit: {workers: 3}")
    fake_git('''
        if repo.name in ("repo-1", "repo-3"):
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            helper = subprocess.Popen([sys.executable, "-c",
                                       "import time; time.sleep(60)"])
            (repo / "pids").write_text(f"{os.getpid()} {helper.pid}")
            time.sleep(60)
        if repo.name == "repo-2":
            wait_for(repo.parent / "repo-1/pids")
            wait_for(repo.parent / "repo-3/pids")
            print("finished", file=sys.stderr)
            sys.exit(1)
        if repo.name == "repo-4":
            time.sleep(60)
    ''')

    with pexpect.spawn(entry[0], [*entry[1:], "command"], cwd=root,
                       encoding="utf-8", timeout=10) as child:
        child.expect_exact("0/6")
        assert "repo-0" not in str(child.before)
        child.expect_exact("[\x1b[93mrepo-0\x1b[0m]")
        child.expect_exact("2/6")
        assert "finished" not in str(child.before)
        child.sendcontrol("c")
        child.expect(pexpect.EOF)
        remaining = str(child.before)
        assert "repo-0" not in remaining
        assert remaining.count("[\x1b[93mrepo-2\x1b[0m]") == 1
        assert remaining.count("finished") == 1
        assert "repo-4" not in remaining
        child.close()
        assert child.exitstatus == 130
    assert not (repos[5] / "started").exists()
    for repo in (repos[1], repos[3]):
        for pid in (repo / "pids").read_text().split():
            with pytest.raises(ProcessLookupError):
                os.kill(int(pid), 0)


@pytest.mark.parametrize("workers", [1, 4])
def test_cancel_first_command(entry, workspace, fake_git, workers):
    root, repos = workspace(3)
    (root / ".davo-tools.yaml").write_text(f"cit: {{workers: {workers}}}")
    fake_git('''
        time.sleep(60)
    ''')
    with subprocess.Popen(
        [*entry, "command"], cwd=root, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as command:
        try:
            deadline = time.monotonic() + 10
            while not (repos[0] / "started").exists():
                assert time.monotonic() < deadline
                time.sleep(0.01)
            command.send_signal(signal.SIGINT)
            stdout, stderr = command.communicate(timeout=5)
        finally:
            if command.poll() is None:
                command.kill()
    assert command.returncode == 130
    assert b"[repo-0]" not in stdout
    assert b"\x1b" not in stdout + stderr
    assert all(not (repo / "started").exists() for repo in repos[1:])


@pytest.mark.parametrize("interrupt", [False, True])
def test_serial_terminal_and_layered_settings(
    entry, workspace, fake_git, tmp_path, interrupt
):
    root, repos = workspace(2)
    user_config = tmp_path / "home/Dropbox/etc/davo-tools.yaml"
    user_config.parent.mkdir(parents=True)
    user_config.write_text("cit: {workers: 4}")
    (tmp_path / ".davo-tools.yaml").write_text("cit: {workers: 3}")
    (root / ".davo-tools.yaml").write_text("cit: {workers: 1}")
    fake_git('''
        streams = sys.stdin, sys.stdout, sys.stderr
        assert all(stream.isatty() for stream in streams)
        if repo.name == "repo-0":
            os.close(os.open("/dev/tty", os.O_RDWR))
            print("Prompt: ", end="", file=sys.stderr, flush=True)
            answer = input()
            assert answer == "yes"
            assert not (repo.parent / "repo-1/started").exists()
        print(f"done {repo.name}")
    ''')

    with pexpect.spawn(entry[0], [*entry[1:], "command"], cwd=root,
                       encoding="utf-8", timeout=10) as child:
        child.expect_exact("0/2")
        child.expect_exact("[\x1b[93mrepo-0\x1b[0m]")
        child.expect_exact("Prompt: ")
        if interrupt:
            child.sendcontrol("c")
        else:
            child.sendline("yes")
            child.expect_exact("done repo-0")
            child.expect_exact("1/2")
            child.expect_exact("done repo-1")
        child.expect(pexpect.EOF)
        child.close()
        assert child.exitstatus == (130 if interrupt else 0)
    assert (repos[1] / "started").exists() is not interrupt


@pytest.mark.parametrize("redirect", ["1", "2"])
def test_progress_is_omitted_when_one_stream_is_redirected(
    entry, workspace, fake_git, redirect
):
    root, _ = workspace(1)
    fake_git('''
        print("on stdout")
        print("on stderr", file=sys.stderr)
    ''')
    command = f"exec {shlex.join([*entry, 'command'])} {redirect}>redirected"
    with pexpect.spawn("/bin/sh", ["-c", command], cwd=root,
                       encoding="utf-8", timeout=10) as child:
        child.expect(pexpect.EOF)
        live = str(child.before)
        child.close()
        assert child.exitstatus == 0
    redirected = (root / "redirected").read_text()
    assert "\x1b" not in redirected
    assert "[\x1b[93mrepo-0\x1b[0m]" in live
    assert "\x1b[2K" not in redirected + live
    assert "1/1" not in redirected + live
    assert ("on stdout" in redirected) == (redirect == "1")
    assert ("on stderr" in redirected) == (redirect == "2")
    assert ("on stdout" in live) == (redirect == "2")
    assert ("on stderr" in live) == (redirect == "1")
