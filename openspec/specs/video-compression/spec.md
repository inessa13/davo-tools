# video-compression Specification

## Purpose

Create H.264 copies of selected videos while retaining source files by default.

## Requirements

### Requirement: Video selection
`davo vid compress` SHALL process files and sorted directory entries in argument order, defaulting to the current directory and descending with `-r/--recursive`. It deduplicates absolute paths, skips stems ending in `_compressed` and accepts 3GP, AVI, FLV, M2TS, M4V, MKV, MOV, MP4, MPEG, MPG, MTS, OGV, TS, WebM and WMV case-insensitively.

#### Scenario: Overlapping selection
- **WHEN** a folder, one of its videos and a missing path are passed together
- **THEN** the video is selected once and the missing path produces a warning

### Requirement: Encoder settings
The command SHALL invoke ffmpeg from PATH with `libx264`, `--crf` defaulting to 23 and audio stream copy. `-H/--height` accepts 144 through 2160 and rounds odd limits down to even. The scale filter limits height to the smaller of the input and the requested cap and computes an even proportional width.

#### Scenario: Default encoding
- **WHEN** `movie.mov` is selected without options
- **THEN** the command runs `ffmpeg -i movie.mov -vcodec libx264 -crf 23 -acodec copy movie_compressed.mov`

#### Scenario: Preview
- **WHEN** `-0/--dry-run -H 721` is used
- **THEN** the command shows the planned ffmpeg invocation with a 720 pixel cap without launching it, creating output directories or marking inputs

### Requirement: Output safety
The command SHALL write `<stem>_compressed<extension>` beside the input or mirror the original name below `davo_vid_compress/` with `-D/--separate-dir`. `--mp4` changes the final extension. Existing outputs are skipped unless `-W/--rewrite` enables noninteractive overwrite.

#### Scenario: Mirrored paths
- **WHEN** `-D --mp4` selects `clips/a.mov` and `clips/a.mkv` in order
- **THEN** only the first claims `davo_vid_compress/clips/a.mp4` even with rewrite
- **AND** the mirror excludes its own tree, sources outside the working directory and destinations resolving outside the mirror

#### Scenario: Marking sources
- **WHEN** `-R/--rename-processed` is supplied
- **THEN** already marked sources and occupied or conflicting marker paths are refused before encoding
- **AND** after successful output the original becomes `<stem>_processed<original-extension>`

### Requirement: Independent results
The command SHALL continue after individual compression failures and report each success with source path, original and resulting sizes and percentage reduction. Growth yields negative reduction.

#### Scenario: Partial success
- **WHEN** two files succeed and a third fails
- **THEN** a total uses the summed sizes of the two successes only and the failed source is preserved
- **AND** fewer than two successes produce no aggregate
