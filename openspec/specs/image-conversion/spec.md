# image-conversion Specification

## Purpose

Write image copies, resized images or re-encoded files while protecting batch inputs.

## Requirements

### Requirement: Selection and naming
`davo im convert` SHALL write by default, accept files and directories in order and scan the current directory if omitted. It sorts each directory, descends with `-r/--recursive` and deduplicates by real path and file identity. Automatic output is `<stem>_converted<extension>` beside the source. `-P/--replace-pattern` selects a custom name.

#### Scenario: Default execution
- **WHEN** the user runs `davo im convert a.jpg`
- **THEN** the command creates `a_converted.jpg` and keeps `a.jpg` without requiring a commit flag

#### Scenario: Batch numbering
- **WHEN** a pattern uses `[CCC]` across multiple input directories
- **THEN** one sequence starts at 1 and an existing target still consumes its number

#### Scenario: Mirror layout
- **WHEN** `-D/--separate-dir` processes `photos/a.jpg`
- **THEN** the default target is `davo_im_convert/photos/a.jpg` and a custom pattern changes the name in that mirrored directory
- **AND** the scan excludes the output tree and skips paths outside the working directory with a warning

### Requirement: Write protection
A selected input or previously claimed output MUST never be replaced. `-W/--rewrite` SHALL allow replacing only existing automatic targets, including mirrored targets. `-0/--dry-run` checks and reports the plan without creating directories, writing files or renaming sources.

#### Scenario: Custom target
- **WHEN** an explicit pattern yields an existing path with `-W`
- **THEN** the command skips that path, even if the pattern resembles the default

#### Scenario: Source marking
- **WHEN** `-R/--rename-processed` is requested
- **THEN** already marked sources and conflicting or existing marker paths are skipped
- **AND** only a successful write permits renaming the source to `<stem>_processed<extension>`

### Requirement: Image processing
The command SHALL copy unchanged files directly and retain original modification time and available EXIF when re-encoding to supported formats. `-t/--thumbnail`, `-w/--width` and `-H/--height` are mutually exclusive and preserve proportions without upscaling. `--skip-no-exif` excludes sources lacking EXIF.

#### Scenario: Format selection
- **WHEN** `-f/--format .WEBP` is combined with a pattern or mirrored output
- **THEN** the case-insensitive encoder selection replaces the final extension
- **AND** `-q/--quality` from 0 to 100 requests re-encoding even without a format change, with JPEG and WebP supporting quality control

#### Scenario: JPEG conversion
- **WHEN** a transparent image is re-encoded with `--drop-alpha`
- **THEN** the encoder receives RGB pixels

#### Scenario: Reporting
- **WHEN** files are written successfully
- **THEN** the command reports total original and resulting sizes and percentage reduction, with per-file reduction under `-v`
- **AND** dry runs omit size totals
