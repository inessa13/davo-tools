# pdf-composition Specification

## Purpose

Combine PDF, raster, text and browser-rendered documents in a single ordered PDF.

## Requirements

### Requirement: Ordered composition
`davo pdf merge` and `davo pdf form` SHALL accept PDF, JPG, JPEG, PNG, BMP, TXT, HTML and HTM extensions case-insensitively in input order. They follow the [PDF output rules](../pdf-inputs/spec.md) with suffixes on the first input stem of `_merged.pdf` and `_formed.pdf` respectively.

#### Scenario: Mixed merge
- **WHEN** PDF, image, TXT and HTML sources are interleaved
- **THEN** merge inserts original PDF pages and converted images directly and places generated text and browser pages on portrait A4 sheets at their input positions

#### Scenario: Failed sources
- **WHEN** merge encounters missing or unsupported inputs, undecodable text or failed HTML rendering
- **THEN** it skips those inputs, warns only in verbose mode and fails without saving if nothing was added

#### Scenario: Strict form
- **WHEN** a source fails validation, text decoding or HTML rendering
- **THEN** form fails before creating the result document

#### Scenario: Successful form
- **WHEN** form saves a document assembled from HTML and text with `-R`
- **THEN** it marks the original HTML and text files as processed and reports page information for the saved PDF

### Requirement: Sheet layout
Form MUST require one of `-4`, `-5`, `-6` or `-s WIDTH HEIGHT` for A4, A5, A6 or positive centimetre dimensions. It SHALL centre fitted content, preserve aspect ratio and choose orientation per source page. `--force-portrait` and `--force-landscape` are mutually exclusive.

#### Scenario: Forced portrait
- **WHEN** a landscape PDF is placed on a forced portrait sheet
- **THEN** the content retains its direction and vector placement, with no enlargement of the uncropped page

#### Scenario: Debug margins
- **WHEN** `--debug-fill` is supplied
- **THEN** magenta is drawn behind content, including transparent areas

### Requirement: Cropping
Form SHALL accept `--crop TOP RIGHT BOTTOM LEFT` before fitting. Values MUST be finite and nonnegative with `%` relative to the corresponding axis or `px` for source image pixels. Unitless zero is allowed. Both remaining dimensions must be positive.

#### Scenario: Mixed units
- **WHEN** a JPEG is cropped with `5% 20px 5% 20px`
- **THEN** the cropped area may enlarge in the layout while image encoding avoids upsampling

#### Scenario: Invalid crop
- **WHEN** pixel crop is applied to a PDF or browser page, or cropping removes an entire dimension
- **THEN** form refuses the document

### Requirement: Raster resolution
Form SHALL cap raster detail at placed size using `-d/--dpi` from 72 through 800 (default 300) or `-H`, `-Q`, `-M`, `-l`, `-L` for 400, 300, 200, 150, 96. JPEG quality `-q/--quality` defaults to 80 and accepts 0 through 100.

#### Scenario: Missing physical resolution
- **WHEN** an image has no usable DPI
- **THEN** its pixel aspect ratio determines the fit without adding pixels

#### Scenario: Resolution limits
- **WHEN** a DPI-tagged image is smaller than the sheet
- **THEN** uncropped layout respects physical size, avoids adding pixels and preserves PNG alpha
- **AND** embedded images above the target can be downsampled before saving without rasterizing PDF text

### Requirement: Selectable text
TXT input SHALL decode as UTF-8 with optional BOM, then Windows-1251. The renderer MUST normalize newlines, expand tabs to four spaces, preserve blank lines, wrap words and split overlong runs. It uses 10 pt Courier, 1 cm margins, Unicode fallback and `?` for unsupported characters.

#### Scenario: Paginated text
- **WHEN** a TXT source spans several sheets in form
- **THEN** selectable text flows onto sheets of the requested size and orientation independently of cropping, DPI and JPEG quality

### Requirement: Browser input
HTML SHALL print through local Chrome or Chromium using a file URI, local resources and a temporary PDF without print headers or footers. Browser text, CSS layout and vector content remain PDF content. Form applies PDF layout and percentage crop.

#### Scenario: Unresponsive browser
- **WHEN** the browser times out or its output never stabilizes as a readable PDF
- **THEN** rendering fails, the timed-out process group is stopped and browser diagnostics are reserved for verbose mode
