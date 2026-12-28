# pdf-compression Specification

## Purpose

Reduce PDF size in batches with a choice between raster output and searchable text.

## Requirements

### Requirement: Batch selection
`davo pdf compress` SHALL accept files and directories, default to the current directory and expand each directory in sorted order for case-insensitive PDF extensions. `-r/--recursive` includes descendants. The command MUST resolve and deduplicate real paths before writing and protect every selected source using the [PDF output rules](../pdf-inputs/spec.md).

#### Scenario: Overlapping inputs
- **WHEN** a directory and an explicit path select the same PDF
- **THEN** the first spelling determines its position and the file is processed once

#### Scenario: Per-file failure
- **WHEN** a file is missing, has the wrong extension or fails compression
- **THEN** the command reports failure for that input and continues with later files

### Requirement: Destinations and reporting
The default output SHALL be `<stem>_compressed_<dpi>dpi.pdf`. `-D/--separate-dir` mirrors working-directory paths under `davo_pdf_compress/` with original names. `-o` requires one explicit file and excludes `-D`.

#### Scenario: Recursive mirror
- **WHEN** the scan includes the output tree or a source outside the working directory in separate-directory mode
- **THEN** the tree is excluded and outside sources are skipped with a warning

#### Scenario: Successful save
- **WHEN** a file is compressed
- **THEN** the command reports original and resulting sizes and the resulting size as a percentage of the original, even above 100%

### Requirement: Page rendering
The CLI SHALL rebuild pages as full-page JPEGs at the original page dimensions by default. `-d/--dpi` accepts 72, 96, 150, 200, 300 (default) and 400. `-q/--quality` accepts 0 through 100 and defaults to 80. `-g/--grayscale` requests grayscale rendering.

#### Scenario: Default compression
- **WHEN** a PDF contains selectable text and vector drawings
- **THEN** the output renders them into the page image and does not guarantee searchable text

#### Scenario: Obsolete switch
- **WHEN** the user supplies `--rebuild`
- **THEN** the CLI rejects the switch

### Requirement: Searchable output
`-k/--keep-text` SHALL preserve visible text and hidden OCR across the batch, copy text pages without images and subset supported fonts. Pages without text still use full-page rendering.

#### Scenario: Separable background
- **WHEN** a scan has hidden OCR and its background can be isolated without changing text
- **THEN** the output places a single compressed background behind the original text

#### Scenario: Unsafe separation
- **WHEN** a text and image page has annotations, widgets, layers, shading, overlapping later paint over visible text or failed separation checks
- **THEN** the operation keeps the page structure and rewrites embedded images with the selected quality, target DPI and grayscale setting
