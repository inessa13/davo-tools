# Design

## Context

Both commands pass structured results to the same local renderer. Preparation can produce two phases with different readiness results.

## Goals / Non-Goals

Keep the existing text usable in scripts. Leave the SSH payload, remote checks, readiness calculation and the separate `cit` command untouched.

## Decisions

- Follow the ANSI convention in `cit` locally. Its private helper lacks the host command's environment override. Check for the presence of `NO_COLOR` so an empty value also disables bold and colour.
- Use bright cyan for SKIP and colour just the digits in the summary. Bold section titles separately so copied values and recommendation lines stay plain.
- Measure the unstyled label for the eight-column field. Padding the decorated string would count invisible bytes as columns.
- Load `reprint` only when a progress display opens. Importing it during CLI startup registers a terminal reset at process exit, which otherwise leaks ANSI into host reports even with `NO_COLOR`. Exercise the CLI through process exit in a pseudo-terminal.

## Risks / Trade-offs

A missing reset could affect subsequent output. Reset each styled fragment and compare the complete report with plain output after removing ANSI codes.
