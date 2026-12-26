# Versioned PRs to master

For a manual PR, start with current master. Advance the patch for fixes or maintenance alone. Advance the minor and reset the patch for features, breaking changes, mixed or uncertain changes. For example, from 1.7.1 choose 1.7.2 or 1.8.0. Set the same stable version in the project table of `pyproject.toml`, the literal `__version__` assignment in `davo/version.py` and the local editable davo-tools package in `uv.lock`. Keep dependency changes separate from the bump.

Run `uv lock --check`, `make test`, `uv build` and `uv tool run twine check --strict dist/*.tar.gz dist/*.whl`. Check the proposed merge with both Python jobs, package validation and **Check release version**. Refresh the PR if master moved. Use a merge commit. The setup PR based on a206946 keeps 1.7.1 unchanged and untagged.

After merge the closed PR workflow verifies both parents and master ancestry and creates the lightweight tag on that merge. If the tag is missing, inspect the original run, restore access if needed and rerun the original job. An existing lightweight or annotated tag resolving to the same commit is safe. If the target differs, stop and investigate with a maintainer. Never move the tag or substitute the latest master. No package upload, GitHub Release or deployment occurs.
