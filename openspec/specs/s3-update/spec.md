# s3-update Specification

## Purpose

Apply selected synchronization actions, report actual completion and protect local downloads from partial writes.

## Requirements

### Requirement: Action selection
`davo s3 update` SHALL use the diff and configured confirmations to schedule uploads, downloads, renames, replacements or deletions. `--quiet` skips unconfirmed choices. A positive `--limit` caps scheduled actions. Thread counts MUST be positive.

#### Scenario: Destructive choices
- **WHEN** quiet mode finds a newer local file with only `--upload` enabled
- **THEN** the existing object is untouched without `--replace-upload`
- **AND** similarly `--download` does not authorize `--replace-download`, and deletion requires its own `--delete-local` or `--delete-remote` choice

#### Scenario: Single worker
- **WHEN** `-t 1` is supplied
- **THEN** one worker consumes the queue, while zero and negative explicit counts are rejected

### Requirement: Completed outcomes
Each scheduled action SHALL produce one result with object name, action and success or failure. Failed results include exception type and message. Workers MUST finish independent queued actions without rescheduling failures or duplicating completion notifications.

#### Scenario: Partial failure
- **WHEN** one upload fails while another upload and a rename succeed
- **THEN** the final report counts two successes, one failure and any unscheduled differences as skipped
- **AND** only bytes from completed successful transfers contribute to average speed and the command exits with status 1 after completion

### Requirement: Atomic downloads
The downloader SHALL stream into a temporary `.part` file in the destination directory, compare the completed byte count to remote metadata and install it atomically with `os.replace` only on a match. It MUST remove temporary files on failure.

#### Scenario: Interrupted transfer
- **WHEN** a new download fails or its length is wrong
- **THEN** no partial target remains

#### Scenario: Failed replacement
- **WHEN** a `--replace-download` transfer fails
- **THEN** the original local file remains unchanged

#### Scenario: Empty object
- **WHEN** the expected and actual byte counts are zero
- **THEN** progress handles zero safely and the empty file is installed
