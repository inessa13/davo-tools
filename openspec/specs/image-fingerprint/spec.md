# image-fingerprint Specification

## Purpose

Produce reproducible colour and perceptual features for one image without altering the file.

## Requirements

### Requirement: Image normalization
`davo im fp IMAGE` SHALL fully decode a single readable regular file with Pillow regardless of extension, apply EXIF orientation, rotate landscape results 90 degrees counterclockwise and convert to RGB. It MUST leave the source and metadata intact.

#### Scenario: Transparent pixels
- **WHEN** a transparent pixel contains red RGB values
- **THEN** the histogram counts red independently of alpha, without cropping, resizing or colour profile conversion

#### Scenario: Invalid input
- **WHEN** the input is missing, a directory, unreadable or corrupt
- **THEN** the CLI fails with a user error and no partial stdout records

### Requirement: Histogram encoding
For each of red, green and blue in order, the fingerprint SHALL sum consecutive groups of eight intensity bins. Each of the 96 components equals `sqrt(count / pixel_count / 3)`. The binary representation MUST store `round(component * 65535 * sqrt(3))` as big-endian unsigned 16-bit integers, including zeros.

#### Scenario: Pure red
- **WHEN** a one-pixel red image is processed
- **THEN** the 192-byte result contains 65535 at red bin 31, green bin 0 and blue bin 0, with all other values zero

### Requirement: Perceptual hash and output
The command SHALL convert the oriented image to grayscale, resize to 32 by 32 with LANCZOS and apply a two-dimensional DCT. The top-left 8 by 8 coefficients form a 64-bit value in row order, most significant bit first. Each bit is one if its coefficient exceeds the median, zero otherwise. Only the median calculation excludes the DC coefficient.

#### Scenario: Machine-readable output
- **WHEN** a landscape 800 by 600 image without orientation metadata succeeds
- **THEN** stdout contains exactly three newline-terminated records in order
- **AND** `size: 600x800` precedes `fingerprint_blob: ` with 384 lowercase hex digits and `phash: ` with 16 lowercase hex digits
