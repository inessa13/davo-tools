# Proposal

## Why

Long host reports make it easy to miss a failed or skipped check. Operators need to spot those results quickly while retaining clean text for logs and deployment settings.

## What Changes

- Highlight status labels, summary counts and readiness in terminal reports for both host commands.
- Use bold headings and keep descriptions aligned. Preserve plain output for redirection and `NO_COLOR`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `host-preparation` gains terminal formatting rules for every diagnostic phase.

## Impact

The local host report, tests and operator documentation change. Photo and S3 progress displays defer terminal initialization to keep host output clean through process exit. Remote diagnostics, provisioning, exit codes and dependencies stay the same.
