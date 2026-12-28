# video-info Specification

## Purpose

Inspect video and audio containers and their tracks without changing source files.

## Requirements

### Requirement: Media selection
`davo vid info [INPUT ...]` SHALL use MediaInfo to inspect direct paths in order or sorted current-directory `*` entries when omitted. A regular readable file with at least one Video or Audio track qualifies.

#### Scenario: Audio-only file
- **WHEN** a missing path and a non-media file precede an audio file
- **THEN** the first two are skipped with warnings only under `-v`, and the audio summary shows `-` for unavailable fields

### Requirement: Summary precision
The default report SHALL include container format, duration rounded to `H:MM:SS`, codec and profile, video dimensions, FPS to one decimal, video and audio bitrates, channels and humanized file size. Bitrates use bps, kbps, Mbps or Gbps. Tracks retain MediaInfo order.

#### Scenario: Detailed view
- **WHEN** `-d/--detailed` is supplied
- **THEN** the report adds video bit depth, colour space, HDR, sample rate and audio bit depth, preserving FPS precision and millisecond duration

#### Scenario: Multiple tracks
- **WHEN** the normal report includes multiple video or multiple audio tracks
- **THEN** basic per-track blocks accompany the summary

### Requirement: Report layout
`-c/--compact` SHALL omit paths and headers and use padded input number and total. `-t/--table` uses ASCII borders and combines compact rows. `--meta` adds nonempty raw fields sorted by name with escaped line breaks after the corresponding summary.

#### Scenario: Long metadata
- **WHEN** a table contains long paths and unbroken metadata values
- **THEN** each file's details wrap across full-width rows in the same table without narrowing a wider summary
