# pdf-inputs Specification

## Purpose

Give PDF commands consistent path handling and protect source files when writing results.

## Requirements

### Requirement: Positional source paths
Nested `davo pdf` commands SHALL accept paths relative to the working directory or absolute paths directly. `rotate`, `delete`, `split`, `clean`, `extract` and `scale` require one input. `merge` and `form` require one or more ordered inputs. `info` and `compress` allow zero or more inputs with their own discovery rules.

#### Scenario: Page selection
- **WHEN** a user runs `davo pdf extract scan.pdf -p 1 3`
- **THEN** the parser treats `scan.pdf` as the source and consumes the following list of integers as page numbers

#### Scenario: Dash-prefixed path
- **WHEN** the caller passes `-- -scan.pdf` to `info`
- **THEN** the parser treats `-scan.pdf` as a path

#### Scenario: Invalid arguments
- **WHEN** a caller omits a required source or supplies `-i`, `--inf` or `--root` to a nested PDF command
- **THEN** argument parsing fails

### Requirement: Legacy file commands
`davo file pdf-merge`, `pdf-rotate` and `pdf-delete` SHALL retain the optional positional root and `-i/--inf` interface.

#### Scenario: Relative legacy paths
- **WHEN** the caller supplies a root and relative input and output names
- **THEN** the operation resolves both names against that root

### Requirement: Output protection
PDF writers SHALL derive automatic names when `-o/--out` is omitted, check all computed targets against inputs and refuse existing targets unless both automatic naming and `-W/--rewrite` apply.

#### Scenario: Conflicting paths
- **WHEN** an explicit target exists or a computed target identifies an input even through another path
- **THEN** the operation refuses the write even with `-W`

#### Scenario: Multiple targets
- **WHEN** a later split or extraction target already exists without rewrite permission
- **THEN** the operation refuses the set before writing its first file

#### Scenario: Automatic replacement
- **WHEN** a derived output already exists and `-W` is set
- **THEN** the operation warns before replacing it

### Requirement: Source markers
With `-R/--rename-processed`, PDF writers SHALL plan one `<stem>_processed<extension>` rename per unique source before writing and perform the renames only after successful output.

#### Scenario: Unsafe marker
- **WHEN** an input is already marked, a marker exists or a marker conflicts with an output
- **THEN** the operation refuses the plan and preserves the sources

#### Scenario: Repeated source
- **WHEN** the same source contributes twice to a successful form operation
- **THEN** both contributions appear and the source is renamed once
