# image-comparison Specification

## Purpose

Compare pairs of images or identify related folders without changing the inputs.

## Requirements

### Requirement: Candidate selection
`davo im diff` SHALL expand files and directories in argument order, sorting directory contents and descending only with `-r/--recursive`. It MUST retain the first spelling per real path and compute both [fingerprint features](../image-fingerprint/spec.md) from one decode per accepted image in normal mode.

#### Scenario: Invalid files
- **WHEN** a directory contains unreadable images
- **THEN** the command skips them, but an invalid direct file or fewer than two accepted images causes an error without partial stdout

#### Scenario: Pair ordering
- **WHEN** three distinct images A, B and C remain after deduplication
- **THEN** the command compares AB, AC and BC in order

### Requirement: Distance and status
The command SHALL compute `l2_percent` as vector distance times `100 / sqrt(2)` and `phash_percent` as Hamming distance times `100 / 64`. Their unrounded mean determines status in ascending order, with `identical` at zero, `duplicate` below 1, `similar` below 10, `differ` below 25 and `different` otherwise.

#### Scenario: Rounding near a boundary
- **WHEN** the mean is 9.999 percent
- **THEN** the status remains `similar` even if displayed percentages round to 10.00

### Requirement: Size-only comparison
`-f/--fast` SHALL stat regular JPG, JPEG, PNG, WebP and HEIC files case-insensitively without decoding them. Unsupported direct files fail and unsupported directory entries are skipped.

#### Scenario: Equal byte counts
- **WHEN** two corrupt JPEG files have equal sizes
- **THEN** the row shows `same_size`, humanized sizes without dimensions and `—` for both metrics
- **AND** unequal sizes yield `different`

### Requirement: Pair report
The default TSV SHALL contain `left`, `right`, `l2_percent`, `phash_percent` and `status` with path, oriented dimensions and humanized size for decoded inputs. Percentages use two decimals. `-t/--table` aligns numeric columns to the right and adapts widths to values. A final `total` line counts all nonzero statuses, including hidden pairs.

#### Scenario: Visibility
- **WHEN** several pairs are all `different`
- **THEN** only the summary appears unless `-a/--all` is set
- **AND** a sole pair is always visible

### Requirement: Folder grouping
`-g/--group` SHALL link distinct immediate parent folders when unique matching images cover at least 30% of either folder. It groups connected links, retaining first folder spellings by real path. Only `identical`, `duplicate` and `similar` qualify, or `same_size` in fast mode, independently of `--all`.

#### Scenario: Asymmetric match
- **WHEN** 3 of 10 images in A match 3 of 50 in B, and B also links to C
- **THEN** both links share one group with columns `group`, `left`, `right`, `left_matches`, `right_matches`, `left_percent`, `right_percent`
- **AND** the A to B link shows `3/10`, `3/50`, `30.00`, `6.00` and the report ends with `total groups: 1`

#### Scenario: Empty groups
- **WHEN** no link qualifies
- **THEN** only `total groups: 0` is printed

### Requirement: Terminal progress
Only with terminal stderr and at least ten expanded candidates SHALL the command show successive 40-character `files` and `pairs` progress bars with percent, completed/total, elapsed time and estimated remaining time. Progress MUST stay off stdout.

#### Scenario: Duplicate and rejected files
- **WHEN** ten candidates yield four accepted images
- **THEN** the first bar counts ten, including skipped paths, and the second counts six pairs
- **AND** the first shows average byte rate and the direct path or directory-relative candidate, starting at `0 Bps` with estimated time `n/a`

#### Scenario: Progress estimates
- **WHEN** items have completed in a stage
- **THEN** remaining time uses average time per completed item times the remaining count, and the file rate includes all completed candidates with known sizes
- **AND** each stage clears its current line for updates and ends with a newline
