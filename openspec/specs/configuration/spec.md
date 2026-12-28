# configuration Specification

## Purpose

Share user defaults across projects and resolve each command's settings and working root consistently.

## Requirements

### Requirement: Layer discovery
The loader SHALL use the optional shared file at `~/Dropbox/etc/davo-tools.yaml` as the lowest-priority layer, followed by every `.davo-tools.yaml` from filesystem root to the starting directory, including ancestors above repository boundaries. A file start path selects its parent.

#### Scenario: Invalid ancestor
- **WHEN** a discovered file is unreadable, invalid YAML or a non-null document without a top-level mapping
- **THEN** loading fails with the offending path even when a closer file supplies the same settings

#### Scenario: Empty document
- **WHEN** a layer decodes to null
- **THEN** it contributes an empty mapping

### Requirement: Merge and provenance
Mappings SHALL merge recursively. Nearer lists and scalars replace earlier values. Each `./` path MUST resolve relative to the defining file before merging. The loader returns effective settings, user path and nearest project path by default. A source filter restricts the reported path without removing layers from the merge.

#### Scenario: Partial override
- **WHEN** an ancestor supplies a relative path and a child overrides only an ignore list
- **THEN** the inherited path remains anchored to the ancestor and the child's list replaces the complete parent list

### Requirement: Command roots
Section lookup SHALL select the nearest project file explicitly declaring that section, even for empty or invalid values. User defaults never establish a local root. Commands MUST retain section validation.

#### Scenario: Independent sources
- **WHEN** a child defines `compare` beneath a project defining `s3`
- **THEN** `file compare` uses the child and S3 uses the parent for its project root, local config path and local display

#### Scenario: Invalid section
- **WHEN** the nearest `fns` declaration has the wrong type
- **THEN** FNS identifies that source and reports the error without falling back to an older section

### Requirement: Local writes
FNS SHALL read merged settings and display the nearest `fns` source. `fns-config init-map --local` updates that source or creates the section in the current directory when no project declares it. `davo s3 init` always targets the current directory.

#### Scenario: Inherited configuration
- **WHEN** the parent declares both `s3` and `fns` and the current directory has only unrelated settings
- **THEN** local FNS initialization updates the parent and S3 initialization updates the current file
