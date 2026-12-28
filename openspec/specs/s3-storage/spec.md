# s3-storage Specification

## Purpose

Access S3 objects consistently across supported Python versions and keep the local comparison cache accurate.

## Requirements

### Requirement: Connection and listing
The S3 commands SHALL use boto3 with configured credentials, AWS region names or endpoint hosts and support bucket listing, signed GET URLs and paginated object listing. A bare endpoint host defaults to HTTPS. Explicit region restrictions MUST apply to the bucket's reported region.

#### Scenario: Region mismatch
- **WHEN** the bucket reports a region outside the configured list
- **THEN** connection fails instead of silently following the redirect

#### Scenario: Nested objects
- **WHEN** a listing spans several pages
- **THEN** recursive mode traverses pages without a delimiter, shallow mode requests `/` as delimiter, and directory markers ending in `/` are omitted

### Requirement: Cache compatibility
The SQLite `s3keys` table SHALL retain the exact remote `name`, byte `size`, UTC `last_modified` in `YYYY-MM-DDTHH:MM:SS.000Z` form, quoted `etag` and path `level`. Cached comparisons MUST refresh an empty or incomplete cache. `--no-cache` uses live data.

#### Scenario: Legacy row
- **WHEN** a conditional delete needs the ETag of an older row with a null value
- **THEN** the command retrieves current object metadata before attempting deletion and fails if the source disappeared

### Requirement: Transactional refresh
`davo s3 cache-update` SHALL refresh the whole bucket by default. An optional path relative to the working directory selects an object and its subtree inside the project root. Each refresh MUST replace its scope transactionally across all pages, reporting object counts on interactive stderr.

#### Scenario: Scoped refresh
- **WHEN** the prefix is `a`
- **THEN** stale `a` and `a/old` rows disappear, `a-other` is retained and a previously incomplete cache remains incomplete across restarts

#### Scenario: Failed pagination
- **WHEN** a later listing request fails after rows have been inserted
- **THEN** the transaction rolls back and prior entries remain available

### Requirement: Upload cache consistency
New uploads MUST send `IfNoneMatch` with `*`. `--replace-upload` SHALL write to the exact existing key. Both paths report byte progress and, with caching enabled, MUST fetch fresh remote metadata, compare its size and ETag to the upload and flush the verified record.

#### Scenario: Replacement succeeds
- **WHEN** a newer local file replaces an object whose cached metadata is stale or missing
- **THEN** the cache updates or inserts the exact name, remote size, UTC modification time and quoted ETag returned by HEAD

#### Scenario: Verification fails
- **WHEN** HEAD cannot find the uploaded object or returns a different size or ETag
- **THEN** the action fails without recording unverified metadata

### Requirement: Verified remote rename
The command SHALL copy metadata and ACL grants, condition the copy on the source ETag and absence of the target, verify destination size and copy ETag and update the enabled cache before deleting the source with `IfMatch`. Successful deletion removes its cached row.

#### Scenario: Unsafe copy
- **WHEN** the target exists, copying fails or verification fails
- **THEN** the command retains the source

#### Scenario: Owner-only ACL
- **WHEN** a same-bucket copy with only the owner's full-control grant receives `AccessControlListNotSupported`
- **THEN** the command retries with `bucket-owner-full-control` while preserving both copy conditions
