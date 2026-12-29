# Design

## Context

SSH currently runs the entire input as a Python program. The parser sees f-strings before any probe runs. The report renderer already counts warnings separately from mandatory failures.

## Goals / Non-Goals

Keep one authenticated SSH connection, the current JSON report shape and the separation of check and prepare payloads. Leave the local interpreter range and Ubuntu allowlist unchanged.

## Decisions

- Run a fixed version check before parsing stdin. Return a System failure for old interpreters through the normal report path. A second SSH connection could check a different host or identity.
- On compatible hosts include the interpreter in each System section. Read release fields as data from /etc/os-release when the standard helper is absent. Never source the file in a shell.
- Use explicit subprocess pipes and text decoding available in 3.6. Where native credential arguments are unavailable, use the absolute path to setpriv with explicit UID, GID and supplementary groups. Avoid Python callbacks between fork and exec. Keep Docker socket addresses separate from CLI options.

## Risks / Trade-offs

- A missing privilege helper must fail the command without running deployer tools as root. Exercise both privilege paths on older interpreters.
- A missing or unsupported release must block preparation while leaving independent probes available.
