# fns-receipts Specification

## Purpose

Export receipts from FNS JSON with reliable per-format detection of earlier exports.

## Requirements

### Requirement: Receipt export
`davo arch fns-extract` SHALL read a UTF-8 JSON array, use configured seller names and generate HTML receipts with QR codes by default. `-t/--type pdf` prints the same HTML through the [browser renderer](../pdf-composition/spec.md) and checks for a nonempty PDF before writing to an exclusive target.

#### Scenario: Invalid entries
- **WHEN** some entries are invalid but others can be exported
- **THEN** the command reports invalid entries, exports valid missing receipts and then reports failure

#### Scenario: Duplicate input
- **WHEN** two valid entries share a fiscal identity
- **THEN** the request fails before writing

### Requirement: Resume markers
The command SHALL identify receipts by fiscal drive number, document number and fiscal sign. It stores the identity in an HTML generator comment or PDF `keywords` metadata. Only files of the selected format in the output directory participate in resume detection.

#### Scenario: Format change
- **WHEN** an HTML receipt exists and PDF is requested
- **THEN** the PDF remains eligible, later PDF runs skip it and a complete repeat reports an error

### Requirement: Safe filenames
The command SHALL reserve collision-free names in an existing output directory, defaulting to the working directory. `-A/--no-autogen` removes only the filename marker.

#### Scenario: Repeated seller
- **WHEN** several receipts share a date and seller
- **THEN** numbering avoids both existing and planned files and internal identity markers remain available without `autogen`

#### Scenario: Dry run
- **WHEN** `-0/--dry-run` selects PDF output
- **THEN** the command reports planned names without creating files or starting a browser
