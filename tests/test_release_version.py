"""Exercise the read-only check and immutable tags with local Git remotes."""

import os
import subprocess
from pathlib import Path

import pytest
from scripts import release_version as release


def write_version(version):
    Path("pyproject.toml").write_text(
        f'[project]\nname = "davo-tools"\nversion = "{version}"\n'
    )
    Path("uv.lock").write_text(
        f'[[package]]\nname = "davo-tools"\nversion = "{version}"\n'
        'source = { editable = "." }\n'
    )
    Path("davo/version.py").write_text(f'__version__ = "{version}"\n')


def commit():
    release.git("add", ".")
    release.git("commit", "--allow-empty", "-m", "Test")
    return release.git("rev-parse", "HEAD")


@pytest.fixture
def base(tmp_path, monkeypatch):
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.org")
    monkeypatch.chdir(tmp_path)
    release.git("init", "--bare", "remote")
    Path("work/davo").mkdir(parents=True)
    monkeypatch.chdir("work")
    release.git("init", "-b", "master")
    release.git("remote", "add", "origin", "../remote")
    write_version("1.7.1")
    sha = commit()
    release.git("push", "origin", "master")
    return sha


@pytest.mark.parametrize(
    "version",
    [
        "1.7.0",
        "1.7.1",
        "1.7.3",
        "1.9.0",
        "1.8.1",
        "2.0.0",
        "1.7.2rc1",
        "1.07.2",
        "1.7",
        "1.7.2+dev",
    ],
)
def test_bad_transition(base, version):
    write_version(version)
    with pytest.raises(ValueError):
        release.transition(base, commit())


@pytest.mark.parametrize(
    "file", ["pyproject.toml", "davo/version.py", "uv.lock"]
)
def test_metadata(base, file):
    path = Path(file)
    text = path.read_text()
    for content in (text * 2, text.replace("1.7.1", "1.7.2"), None):
        if content:
            path.write_text(content)
        else:
            path.unlink()
        with pytest.raises(ValueError):
            release.version_at(commit())


def test_no_execution(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code = "open('executed', 'w')"
    assert release.runtime_version(f'__version__ = "1.7.1"\n{code}') == "1.7.1"
    with pytest.raises(ValueError):
        release.runtime_version(f"__version__ = {code}")
    assert not os.path.exists("executed")


@pytest.mark.parametrize("version", ["1.7.2", "1.8.0"])
def test_merge_and_retry(base, version):
    git = release.git
    git("switch", "-c", "topic")
    write_version(version)
    head = commit()
    git("switch", "master")
    git("merge", "--no-ff", "--no-edit", "topic")
    merge = git("rev-parse", "HEAD")
    tag = f"v{version}"
    release.run("check", base, head, merge)
    for invalid in (
        (base, head, head),
        (base, base, merge),
        (head, base, merge),
    ):
        with pytest.raises(ValueError):
            release.run("tag", *invalid)
    with pytest.raises(ValueError, match="history"):
        release.run("tag", base, head, merge)
    assert release.remote_tag(tag) is None
    git("tag", tag, base)
    git("push", "origin", tag)
    with pytest.raises(ValueError, match="already exists"):
        release.run("check", base, head, merge)
    commit()
    git("push", "origin", "master")
    with pytest.raises(ValueError, match="Stale"):
        release.run("check", base, head, merge)
    with pytest.raises(ValueError, match="Expected"):
        release.run("tag", base, head, merge)
    assert release.remote_tag(tag) == base
    # Remove only this fixture's deliberate conflict.
    git("push", "origin", "--delete", tag)
    git("tag", "-d", tag)
    for _ in range(2):
        release.run("tag", base, head, merge)
    assert release.remote_tag(tag) == merge
    assert release.remote_tag("v1.7.1") is None
    git("tag", "-am", "Release", "annotated", merge)
    git("push", "origin", "annotated")
    release.publish("annotated", merge)
    git("remote", "remove", "origin")
    with pytest.raises(subprocess.CalledProcessError):
        release.remote_tag(tag)


@pytest.mark.parametrize("target", ["merge", "other", None])
def test_uncertain_create(monkeypatch, target):
    responses = iter([None, target])
    monkeypatch.setattr(release, "remote_tag", lambda _: next(responses))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: 1)
    if target == "merge":
        release.publish("v1.7.2", "merge")
    else:
        with pytest.raises(ValueError):
            release.publish("v1.7.2", "merge")
