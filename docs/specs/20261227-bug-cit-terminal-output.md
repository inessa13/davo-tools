---
status: implemented
type: bug
slug: cit-terminal-output
date: 2026-12-27
---

# Incremental terminal output for cit

Both `cit` and `davo cit` print the command before progress starts. In a
terminal the command is blue and repository names are yellow. Let Git choose
its own colors when captured output is destined for a terminal. Respect Git's
color settings and keep redirected streams free of wrapper escape sequences.

Print each completed repository as soon as all preceding results have been
printed. Release its captured files immediately. Keep stdout and stderr
separate. When both are terminals, clear the progress line before printing
and redraw it below the results. Count completed jobs even when they are
waiting for an earlier repository.

Verify both entry points with a slow middle repository, real Git color
options, redirection and interactive serial execution. On Ctrl+C, print
remaining completed results once, skipping cancelled jobs, and exit with 130.
