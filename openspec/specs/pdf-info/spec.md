# pdf-info Specification

## Purpose

Inspect PDF page structure, raster quality and physical size without modifying files.

## Requirements

### Requirement: Read-only reports
`davo pdf info [INPUT ...]` SHALL inspect paths in order, defaulting to sorted `*` entries. It MUST skip missing and non-PDF inputs with warnings only under `-v` and print successful reports to stdout. `-p/--pages` selects one-based pages in first-request order, defaulting to all pages.

#### Scenario: Normal output
- **WHEN** a valid document follows a missing path
- **THEN** its path and aligned report appear with Page, Type, Resolution, ImageSizePx, Quality, Orientation, PageSize and Text columns

#### Scenario: Multi-file selection
- **WHEN** two valid documents are inspected with `-p 3 1 3 -t`
- **THEN** each named ASCII table shows page 3 followed by page 1 once, with a blank line between reports

#### Scenario: Compact output
- **WHEN** `-c/--compact -t/--table` selects page 2 of a 12-page file and page 2 of a 5-page file
- **THEN** a bordered ASCII table omits paths and headers and shows `02/12` and `02/05` using the shared width and adjoining borders

### Requirement: Content and layers
The report SHALL distinguish `empty`, `text`, `vector`, `raster`, `multi-raster`, `raster+ocr` and `mixed`. Each displayed image placement counts as one layer, vector drawings together count as one, and visible and hidden text count separately. Text status is `-`, `text`, `hidden` or `mixed`.

#### Scenario: No displayed raster
- **WHEN** a page has no raster placements
- **THEN** extractable text alone yields `text`, drawings alone yield `vector`, both yield `mixed` and neither yields `empty`

#### Scenario: Partial scan
- **WHEN** a single image occupies only part of an otherwise empty page
- **THEN** the type is `raster`

#### Scenario: Repeated image
- **WHEN** the same image appears twice without other content
- **THEN** the type is `multi-raster (2)`

#### Scenario: OCR coverage
- **WHEN** one placement covers at least 90% of the visible page with only hidden text and no drawings
- **THEN** the type is `raster+ocr (2)`

#### Scenario: Other combinations
- **WHEN** a page has visible and hidden text plus one image
- **THEN** the type is `mixed (3)` and the Text column is `mixed`

### Requirement: Dominant image
The report SHALL use the largest positive-area placement for pixel dimensions and effective DPI, dividing each pixel dimension by its displayed length in inches and rounding. JPEG quality is the nearest standard Pillow quantization match from 1 to 100.

#### Scenario: Anisotropic placement
- **WHEN** a 600 by 400 pixel image spans two inches on each axis
- **THEN** the report shows `600x400 px` and `300x200 dpi`. Equal axes use a single value such as `300 dpi`

#### Scenario: Missing metrics
- **WHEN** the page has no raster placement
- **THEN** resolution, image size and quality are `-`
- **AND** non-JPEG and unreadable JPEG data also yield `-` for quality

### Requirement: Page geometry
Orientation SHALL follow the effective page rectangle after rotation, using `square` for differences below 0.01 pt and otherwise `portrait` for taller and `landscape` for wider pages. PageSize SHALL identify `a3` through `a6` in either orientation within 1 mm per side and show other sizes in millimetres by default.

#### Scenario: Points requested
- **WHEN** `--pt` is set for landscape A4 and a square custom page
- **THEN** the first remains `a4` and the second shows point dimensions and `square` orientation
