# pdf-extraction Specification

## Purpose

Extract embedded images or render selected PDF pages as numbered image files.

## Requirements

### Requirement: Extraction modes
`davo pdf extract INPUT` SHALL check that the file exists and has a PDF extension, open it with PyMuPDF and process all pages by default. `-p/--pages` selects valid one-based pages in request order, ignoring repeated page numbers.

#### Scenario: Embedded images
- **WHEN** a page references the same embedded image twice and another page contains only text
- **THEN** default extraction emits that image once for the first page and nothing for the text page

#### Scenario: Empty selection result
- **WHEN** no selected page has an embedded image and whole-page mode is off
- **THEN** extraction returns failure without writing files and warns in verbose mode

#### Scenario: Whole pages
- **WHEN** `-w/--whole-page` is set
- **THEN** each selected page produces one 300 DPI image including text and graphics

### Requirement: Numbered image output
The command SHALL use `<input-stem>_extracted` as the default prefix, or strip a trailing JPG, JPEG or PNG extension from `-o`. `-t/--type` accepts `jpg` (default) and `png`. A single counter starts at one and uses at least three digits across all pages. The [PDF output rules](../pdf-inputs/spec.md) apply to every target.

#### Scenario: Default output
- **WHEN** the first embedded image comes from page 4 of `scan.pdf`
- **THEN** its output is `scan_extracted_001.jpg`

#### Scenario: Explicit prefix
- **WHEN** two images on one page and one on the next are extracted with `-o out.jpg -t png`
- **THEN** the files are `out_001.png`, `out_002.png` and `out_003.png` in extraction order

#### Scenario: Format conversion
- **WHEN** an image with alpha needs conversion to JPEG
- **THEN** transparent areas are composited onto white

#### Scenario: Write error
- **WHEN** a handled write error interrupts the sequence
- **THEN** the operation attempts to remove completed new outputs, leaves pre-existing paths in place and skips source renaming
