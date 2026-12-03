---
status: implemented
type: bug
slug: s3-unicode-normalization
date: 2026-12-03
---

# S3 Unicode normalization

**Roadmap:** [Now](../roadmap.md#now)

## Summary

S3 synchronization treats canonically equivalent macOS NFD and Linux/Windows
NFC paths as one file. NFC is the canonical form for new S3 keys and new local
download targets. Existing non-NFC S3 keys must be audited and repaired before
ordinary `diff` or `update` can process their prefix.

## Synchronization contract

- Local filesystem paths remain exact for filesystem I/O, while their S3 keys
  and comparison identities are normalized to NFC.
- Existing remote object names remain exact for replace and delete operations.
- New uploads and remote renames use NFC keys. New downloads use NFC paths.
- `--ignore-case` applies its existing lowercase comparison after NFC
  normalization and does not change the spelling used for I/O.
- NFC/NFD variants of a Unicode prefix are queried so legacy keys cannot be
  silently missed. If any selected remote key is not NFC, ordinary sync stops
  and points to the Unicode repair command.
- Multiple exact local or remote names with one comparison identity are an
  error. No action is scheduled for an ambiguous identity.
- The SQLite cache continues to store exact remote names and needs no schema
  migration.

## Audit and repair command

Both CLI entry points provide:

```text
davo s3 unicode check [PATH]
davo s3 unicode fix [PATH]
```

`PATH` defaults to the current directory relative to the S3 project root. Both
modes recursively inspect live S3 data under NFC and NFD variants of that
prefix and do not trust the local cache.

Objects are grouped by NFC key and classified as:

- `non-nfc`: one legacy key without an NFC peer;
- `duplicate`: equal size and equal single-part MD5 ETag;
- `conflict`: different sizes or comparable ETags;
- `unverifiable`: absent, multipart, or otherwise non-MD5 ETag.

`check` is read-only. `fix` applies safe groups without another confirmation:

- copy a lone legacy key to the NFC name, verify the destination, then delete
  the source;
- retain an existing NFC duplicate and delete verified non-NFC duplicates;
- when only equivalent non-NFC duplicates exist, copy a deterministic source
  to NFC, verify it, then delete the old names;
- never modify conflict or unverifiable groups.

The fixer never overwrites an NFC target. A failed copy or verification keeps
all source objects. Any successful mutation invalidates the full local S3
cache so the next normal sync refreshes it. Repeated fixes are idempotent.

`check` exits with status 1 when it finds issues. `fix` exits with status 1
when conflicts, unverifiable groups, or operation failures remain.

## Documentation and compatibility

Document the NFC policy, audit workflow, and ETag-only limitation in README.
Do not add YAML settings, migrate away from boto2, or include the separate
Windows path-normalization roadmap item.

## Verification

- Cover Cyrillic `й` and `ё`, combining accents, nested Unicode paths, prefix
  variants, and normalized comparison collisions.
- Prove that local NFD and remote NFC compare equal and that all new write
  targets use NFC while exact physical paths remain usable.
- Prove ordinary cached and live sync reject legacy remote keys.
- Cover every audit classification and parser wiring for `davo s3` and
  `davo-s3sync`.
- With fake bucket/key objects, verify copy-before-delete ordering, destination
  validation, conflict preservation, cache invalidation, and idempotency.
- Run focused tests, `make test`, and `make lint`; distinguish existing
  repository baseline failures from regressions.

## Suggested implementation order

1. Add NFC key/prefix helpers, comparison boundaries, collision checks, and
   focused diff tests.
2. Add live audit/fix grouping and repair operations with parser and cache
   tests.
3. Update README, close the spec, and run full verification gates.
