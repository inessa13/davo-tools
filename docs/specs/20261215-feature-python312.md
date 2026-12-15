---
status: implemented
type: feature
slug: python312
date: 2026-12-15
---

# Python 3.12 and S3 compatibility

Use Python 3.12 by default for installation and development. Support and test
both Python 3.11 and 3.12. Build wheels from the davo package tree. All four console scripts must start on both versions.

Use boto3 for S3 on both interpreters. Preserve configured credentials, region
names and endpoint hosts, bucket listing, recursive and delimited listing,
progress reporting, uploads, downloads and signed URLs. Preserve the SQLite
cache layout, quoted ETags and UTC timestamps used by existing comparisons.
A failed or partial refresh must roll back. Keep new uploads from overwriting
objects and keep downloads atomic. Copy metadata and ACLs on rename. Keep the
source if copying fails or the copy cannot be verified. Unicode repair must
continue checking size and single-part MD5 ETags before removing legacy keys.

Exercise the real boto3 request and pagination interfaces using stubbed S3
responses. Verify both interpreters, lint, the full extra and all CLI entry
points.
