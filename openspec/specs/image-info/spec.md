# image-info Specification

## Purpose

Read image dimensions, encoding and camera metadata without modifying any files.

## Requirements

### Requirement: Metadata selection
`davo im info [IMAGE ...]` SHALL inspect files in supplied order or sorted `*` order by default. It reports format, displayed dimensions, estimated JPEG quality, source DPI, orientation, mode, file size and EXIF presence.

#### Scenario: Rotated image
- **WHEN** EXIF orientation is 5 through 8
- **THEN** width and height are swapped for displayed size and orientation

#### Scenario: Unavailable image
- **WHEN** a missing, non-regular or unreadable file precedes a valid one
- **THEN** the command skips it, warns only with `-v` and continues

#### Scenario: Quality estimate
- **WHEN** the JPEG uses custom quantization tables
- **THEN** Quality shows the nearest standard Pillow match from 1 to 100 without a percent sign
- **AND** non-JPEG or unavailable tables yield `-`

### Requirement: Report formats
Each normal report SHALL follow a relative path with blank lines between files. `-t/--table` uses ASCII borders. `-c/--compact` hides paths and headers and prefixes the original input position and total. `-e/--exif` and `-E/--exif-full` MUST be mutually exclusive.

#### Scenario: Selected EXIF
- **WHEN** `-e` is supplied
- **THEN** Date prefers DateTimeOriginal then DateTime and Camera combines make and model with dashes for missing fields

#### Scenario: Full EXIF
- **WHEN** `-E` is supplied
- **THEN** readable tags follow each report in alphabetical order with escaped line breaks
- **AND** compact table mode combines summaries in one table followed by numbered EXIF blocks
