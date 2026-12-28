# s3-unicode Specification

## Purpose

Match canonically equivalent filenames across filesystems and safely repair legacy S3 keys.

## Requirements

### Requirement: Canonical identities
Synchronization SHALL use NFC for comparison and new object, rename and download destinations. `--ignore-case` lowercases only the NFC comparison identity. Local reads and operations on existing remote keys MUST use exact physical names. Both NFC and NFD prefix forms are queried and repeated identical results deduplicated.

#### Scenario: Equivalent spelling
- **WHEN** a decomposed local accent corresponds to an NFC remote key
- **THEN** the paths compare as one file and any replacement reads the original local spelling

#### Scenario: Ambiguity
- **WHEN** different local names or different remote names share a comparison identity
- **THEN** the diff fails before scheduling actions

#### Scenario: Legacy remote key
- **WHEN** ordinary cached or live diff or update encounters a selected non-NFC key
- **THEN** the command stops and directs the user to `davo s3 unicode fix`

### Requirement: Live audit
`davo s3` and `davo-s3sync` SHALL offer `unicode check [PATH]` and `unicode fix [PATH]`. Both recursively inspect live objects under the selected project-relative prefix, defaulting to the working directory. Read-only check MUST exit 1 if any issue is found.

#### Scenario: Classification
- **WHEN** non-NFC names are grouped by NFC key
- **THEN** one legacy name alone is `non-nfc`, different sizes are `conflict`, and equal sizes with missing, multipart or non-MD5 ETags are `unverifiable`
- **AND** with equal sizes and comparable single-part MD5 ETags, equal values mean `duplicate` and unequal values mean `conflict`

### Requirement: Verified repair
Fix SHALL recheck eligible groups and operate without further prompts. It MUST preserve conflicts and unverifiable groups, never overwrite an NFC target and delete legacy keys only after confirming equal sizes and single-part MD5 ETags for every member against the NFC object.

#### Scenario: Existing canonical copy
- **WHEN** a verified duplicate group contains the NFC key
- **THEN** fix keeps it and removes only verified legacy copies

#### Scenario: No canonical copy
- **WHEN** one or more verified legacy keys exist without an NFC peer
- **THEN** fix copies the lexicographically first key to NFC and verifies the destination before deletion
- **AND** a target appearing concurrently, failed copy, missing MD5 or failed verification preserves the sources

### Requirement: Repair outcome
Any successful mutation SHALL invalidate the entire local S3 cache even when another operation fails. Fix MUST exit 1 for unresolved groups or failed operations.

#### Scenario: Repeated fix
- **WHEN** all issues were successfully repaired on the prior run
- **THEN** the next run finds no issues and makes no further changes
