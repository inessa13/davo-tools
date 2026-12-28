# cit-terminal-output Specification

## Purpose

Show progress and ordered repository results for both Git wrapper entry points.

## Requirements

### Requirement: Command and colours
`cit` and `davo cit` SHALL print the Git command before progress starts. The wrapper colours the command blue and repository names yellow only on terminal streams. Git controls its own colours.

#### Scenario: Captured terminal output
- **WHEN** parallel Git stdout is destined for a terminal
- **THEN** the child receives `GIT_PAGER_IN_USE=true` and Git's explicit colour settings remain effective

#### Scenario: Redirection
- **WHEN** either stdout or stderr is redirected
- **THEN** progress is disabled, the redirected stream receives no wrapper escape sequences and Git stdout and stderr remain separate

### Requirement: Ordered completion
The dispatcher SHALL print each contiguous sequence of ready repository blocks in selection order and release captured files immediately after emission. When both streams are terminals it MUST clear the progress line before printing and redraw it below the output.

#### Scenario: Slow middle repository
- **WHEN** the first and third jobs finish while the second is running
- **THEN** the first prints immediately and progress counts two completions
- **AND** when the second finishes, the second and third print in that order

### Requirement: Interactive and interrupted runs
Serial interactive Git SHALL receive live pseudo-terminal input and output with progress paused. Normal exit status MUST be zero on success and one on Git or dispatch failure. Ctrl+C cancels unfinished work and returns 130.

#### Scenario: Cancellation gap
- **WHEN** a later repository completed before an earlier cancelled job
- **THEN** the dispatcher skips cancelled jobs, prints remaining completed results once and clears progress without rolling back Git changes
