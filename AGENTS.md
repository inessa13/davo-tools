# AGENTS.md — davo-tools

Instructions for coding agents working in this repository.

## How to build context (shared policies)

**Shared policies, conventions, and agent playbooks live in the git submodule at `docs/shared`.** They are the canonical source for cross-project rules. Do **not** paraphrase or copy long policy text into this file; read the linked documents when you need that context.

1. Open the index in the submodule: [`docs/shared/AGENTS.md`](docs/shared/AGENTS.md) — it lists the canonical documents (agent policy, workflow, Python style, architecture, playbooks, and so on).
2. Follow the table there and pull in only what is relevant to the current task (trust order, execution rules, style, playbooks).
3. If `docs/shared` is missing, run from the repo root: `git submodule update --init --recursive`.

Treat implementation in this repo (`pyproject.toml`, `davo/`, `tests/`, CI) as the source of truth for behaviour; shared markdown is secondary per [`docs/shared/docs/conventions/agent-policy.md`](docs/shared/docs/conventions/agent-policy.md).

## Requirements and changes

Use OpenSpec exclusively for **all project requirements**, including fixes and compatibility constraints. This project rule takes precedence over shared guidance on specification format and location.

1. Run OpenSpec from the repository root. Read the [current specifications](openspec/specs/README.md) and check active work with `openspec list`.
2. Propose each change under `openspec/changes/<name>/` using the [English spec-driven configuration](openspec/config.yaml). Write each requirement with `SHALL` or `MUST` and at least one `WHEN`/`THEN` scenario in `specs/<capability>/spec.md` within that change. Commit the proposal, deltas, design and tasks before implementation.
3. Apply the change, keep the deltas and task list current, run the project checks and validate with `openspec validate <name> --strict`.
4. Sync the completed change into `openspec/specs/`, update the catalog when capabilities change, archive the change and run `openspec validate --all --strict`.

## Project overlay (davo-tools–specific)

| Item | Location / note |
| --- | --- |
| Roadmap (read first for planned work) | [`docs/roadmap.md`](docs/roadmap.md); lifecycle in [`docs/shared/docs/conventions/roadmap-process.md`](docs/shared/docs/conventions/roadmap-process.md) |
| Requirements | [OpenSpec capability catalog](openspec/specs/README.md) |
| File-output safety | [`docs/file-safety.md`](docs/file-safety.md) |
| Package | `davo` (declared in [`pyproject.toml`](pyproject.toml) → `[project]` / `[tool.setuptools.packages.find]`) |
| CLI entry | `davo.cli:main` → `[project.scripts]` `davo` in [`pyproject.toml`](pyproject.toml) |
| Other console scripts | `cit`, `davo-photo`, `davo-s3sync` — see `[project.scripts]` in [`pyproject.toml`](pyproject.toml) |
| Tests | `tests/` — **`make venv`** (prefers **uv**, else `python3.12 -m venv`) installs **`.[test,lint]`**, then **`make test`**. Pytest: `pyproject.toml` → `[tool.pytest.ini_options]`. |
| Lint | **`make lint`** — `ruff check`, `isort --check-only`, `pylint davo`. Settings in `pyproject.toml`. |
| Dependencies | [`pyproject.toml`](pyproject.toml) → `[project.dependencies]`; optional **`[project.optional-dependencies]`** groups **`test`**, **`lint`** |

When changing behaviour or public CLI, align with existing patterns under `davo/services/` and `davo/utils/`.
