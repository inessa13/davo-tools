"""Validate Git objects as data and publish only a proven PR merge tag."""

import argparse
import ast
import re
import subprocess
import tomllib


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def read(commit, name):
    if not git("ls-tree", commit, "--", name).startswith(
        ("100644 ", "100755 ")
    ):
        raise ValueError(f"{commit[:7]}: missing or nonregular {name}")
    return subprocess.check_output(
        ["git", "show", f"{commit}:{name}"]
    ).decode()


def runtime_version(text):
    tree = ast.parse(text)
    writes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name)
        and node.id == "__version__"
        and not isinstance(node.ctx, ast.Load)
    ]
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(writes) == 1
            and node.targets == writes
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    raise ValueError(
        "Expected one literal __version__ assignment in davo/version.py"
    )


def version_at(commit):
    project = tomllib.loads(read(commit, "pyproject.toml"))["project"]
    lock = tomllib.loads(read(commit, "uv.lock"))
    versions = [
        pkg["version"]
        for pkg in lock["package"]
        if pkg["name"] == "davo-tools" and pkg["source"] == {"editable": "."}
    ]
    version = project["version"]
    if (
        project["name"] != "davo-tools"
        or not isinstance(version, str)
        or not re.fullmatch(
            r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version
        )
        or versions != [version]
        or runtime_version(read(commit, "davo/version.py")) != version
    ):
        raise ValueError(
            f"{commit[:7]}: inconsistent or invalid davo-tools version"
        )
    return version


def transition(base, merge):
    previous, version = version_at(base), version_at(merge)
    major, minor, patch = map(int, previous.split("."))
    allowed = (f"{major}.{minor}.{patch + 1}", f"{major}.{minor + 1}.0")
    if version not in allowed:
        raise ValueError(
            f"Expected {allowed[0]} or {allowed[1]} after {previous}"
            f", found {version}"
        )
    return f"v{version}"


def remote_tag(tag):
    ref = f"refs/tags/{tag}"
    peeled = f"{ref}^{{}}"
    refs = {}
    for line in git("ls-remote", "origin", ref, peeled).splitlines():
        sha, name = line.split()
        if (
            name not in (ref, peeled)
            or name in refs
            or not re.fullmatch("[0-9a-f]{40}", sha)
        ):
            raise ValueError("Unexpected remote tag response")
        refs[name] = sha
    if refs and ref not in refs:
        raise ValueError("Missing tag ref")
    return refs.get(peeled, refs.get(ref))


def publish(tag, merge):
    target = remote_tag(tag)
    if target is None:
        # Reconcile concurrent writes and lost responses by reading back.
        subprocess.run(
            ["git", "push", "origin", f"{merge}:refs/tags/{tag}"], check=False
        )
        target = remote_tag(tag)
    if target != merge:
        raise ValueError(
            f"Expected {tag} on {merge}, found {target}."
            " Inspect the original merge before retrying."
        )
    print(f"{tag} points to {merge}")


def run(action, base, head, merge):
    if git("show", "-s", "--format=%P", merge).split() != [base, head]:
        raise ValueError(
            "Expected a two-parent PR merge with the recorded base and head"
        )
    tag = transition(base, merge)
    if action == "check":
        if git(
            "ls-remote", "--exit-code", "origin", "refs/heads/master"
        ).split() != [base, "refs/heads/master"]:
            raise ValueError("Stale master. Update the PR and rerun checks.")
        if remote_tag(tag) is not None:
            raise ValueError(f"{tag} already exists")
        print(f"Verified {tag} for {base} and {head}")
    elif action == "tag":
        git("fetch", "--no-tags", "origin", "refs/heads/master")
        if (
            merge
            not in git("rev-list", "--first-parent", "FETCH_HEAD").splitlines()
        ):
            raise ValueError("Merge is outside master first-parent history")
        publish(tag, merge)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "tag"))
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("merge")
    args = parser.parse_args()
    try:
        run(args.action, args.base, args.head, args.merge)
    except (
        ValueError,
        KeyError,
        SyntaxError,
        TypeError,
        subprocess.CalledProcessError,
    ) as error:
        parser.exit(1, f"Release version: {error}\n")
