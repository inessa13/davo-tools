# Documentation (`docs/`)

Entry point for human-written docs in davo-tools. **Trust:** implementation wins on conflict; see root [`AGENTS.md`](../AGENTS.md) and [`docs/shared/docs/conventions/agent-policy.md`](shared/docs/conventions/agent-policy.md).

| Path | Role |
| --- | --- |
| [`releases.md`](releases.md) | Version preparation and tag recovery. |
| [`roadmap.md`](roadmap.md) | Priority and sequencing (Now / Next / Later / Ideas); [process](shared/docs/conventions/roadmap-process.md). |
| [`openspec/specs/`](../openspec/specs/README.md) | Current requirements and scenarios by capability. |
| [`openspec/changes/`](../openspec/changes/) | Change proposals, requirement deltas, design decisions and implementation tasks. |
| [`shared/`](shared/) | Git submodule — **shared policies and conventions**; use for agent context and global rules. |
| [`context/`](context/README.md) | How existing modules work, their entry points and how they fit together. |

Follow the [shared documentation layout](shared/docs/conventions/docs-layout.md) for general project documentation. For requirements, change proposals, implementation design and tasks, the [OpenSpec workflow](../AGENTS.md#requirements-and-changes) takes precedence.

**Tests / lint** (from repository root, not under `docs/`): **`make venv`** installs **`.[test,lint]`** (uv when available, else venv + pip), then **`make test`** or **`make lint`**. Config: [`pyproject.toml`](../pyproject.toml). Details: root [`README.md`](../README.md).
