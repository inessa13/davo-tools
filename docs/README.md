# Documentation (`docs/`)

Entry point for human-written docs in davo-tools. **Trust:** implementation wins on conflict; see root [`AGENTS.md`](../AGENTS.md) and [`docs/shared/docs/conventions/agent-policy.md`](shared/docs/conventions/agent-policy.md).

| Path | Role |
| --- | --- |
| [`releases.md`](releases.md) | Version preparation and tag recovery. |
| [`roadmap.md`](roadmap.md) | Priority and sequencing (Now / Next / Later / Ideas); [process](shared/docs/conventions/roadmap-process.md). |
| [OpenSpec](../openspec/specs/README.md) | All project requirements and scenarios. Follow the [change workflow](../AGENTS.md#requirements-and-changes). |
| [`shared/`](shared/) | Git submodule — **shared policies and conventions**; use for agent context and global rules. |
| [`context/`](context/README.md) | Current module behavior and entry points. |

**Tests / lint** (from repository root, not under `docs/`): **`make venv`** installs **`.[test,lint]`** (uv when available, else venv + pip), then **`make test`** or **`make lint`**. Config: [`pyproject.toml`](../pyproject.toml). Details: root [`README.md`](../README.md).
