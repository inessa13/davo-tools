# image-merge Specification

## Purpose

Join image sequences into one file, optionally aligning adjacent overlapping frames.

## Requirements

### Requirement: Ordered layout
`davo im merge` MUST receive at least two readable regular files and one direction. `-V/--vertical` stacks top to bottom and `-H/--horizontal` places left to right. Plain layout SHALL sum lengths and centre each unscaled frame across the maximum cross-axis width or height.

#### Scenario: Different widths
- **WHEN** a 100 by 40 frame precedes a 60 by 20 frame vertically
- **THEN** the result is 100 by 60 and the second image starts at (20, 40)

### Requirement: Encoding and safety
The command SHALL preserve inputs and reject existing outputs, paths resolving to sources and unsupported explicit extensions. `-o` selects the encoder by extension. Automatic output uses the first stem plus `_merged` and the first extension when present and formats agree, falling back to `.jpg` otherwise.

#### Scenario: Mixed formats
- **WHEN** a PNG and a JPEG are combined without `-o`
- **THEN** the JPEG result flattens transparency onto white

#### Scenario: Transparent canvas
- **WHEN** the output supports alpha
- **THEN** free areas remain transparent unless `--debug-fill` supplies an opaque magenta background, also available for JPEG

### Requirement: Sequential alignment
`-S/--smart` SHALL use OpenCV grayscale probes from the leading 16 pixels of each next frame. Uniform scale ranges from 0.90 to 1.10 in 0.01 steps with 0.002 refinement. Cross-axis displacement is limited to 10% of the larger cross dimension and at most 256 pixels.

#### Scenario: Reliable registration
- **WHEN** at least three probes score 0.90 or higher and agree within two pixels of the median on both axes with valid forward overlap
- **THEN** the next frame is scaled with LANCZOS and composited over the previous one without rotation or perspective correction
- **AND** translations accumulate and the bounding box includes negative offsets without clipping

#### Scenario: Missing alignment
- **WHEN** OpenCV is unavailable or any adjacent pair fails registration
- **THEN** the command fails before writing output
