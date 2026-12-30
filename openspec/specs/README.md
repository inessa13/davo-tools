# OpenSpec capability catalog

These specifications describe current behaviour. Follow the [project workflow](../../AGENTS.md#requirements-and-changes) for all requirement changes.

| Area | Capability | Purpose |
| --- | --- | --- |
| PDF | [pdf-inputs](pdf-inputs/spec.md) | Give PDF commands consistent path handling and protect source files when writing results. |
| PDF | [pdf-extraction](pdf-extraction/spec.md) | Extract embedded images or render selected PDF pages as numbered image files. |
| PDF | [pdf-compression](pdf-compression/spec.md) | Reduce PDF size in batches with a choice between raster output and searchable text. |
| PDF | [pdf-info](pdf-info/spec.md) | Inspect PDF page structure, raster quality and physical size without modifying files. |
| PDF | [pdf-composition](pdf-composition/spec.md) | Combine PDF, raster, text and browser-rendered documents in a single ordered PDF. |
| Images | [image-fingerprint](image-fingerprint/spec.md) | Produce reproducible colour and perceptual features for one image without altering the file. |
| Images | [image-comparison](image-comparison/spec.md) | Compare pairs of images or identify related folders without changing the inputs. |
| Images | [image-info](image-info/spec.md) | Read image dimensions, encoding and camera metadata without modifying any files. |
| Images | [image-merge](image-merge/spec.md) | Join image sequences into one file, optionally aligning adjacent overlapping frames. |
| Images | [image-conversion](image-conversion/spec.md) | Write image copies, resized images or re-encoded files while protecting batch inputs. |
| Video | [video-info](video-info/spec.md) | Inspect video and audio containers and their tracks without changing source files. |
| Video | [video-compression](video-compression/spec.md) | Create H.264 copies of selected videos while retaining source files by default. |
| Finance | [bank-statements](bank-statements/spec.md) | Convert text-based bank PDFs into reconciled CSV files compatible with the existing importers. |
| Finance | [fns-receipts](fns-receipts/spec.md) | Export receipts from FNS JSON with reliable per-format detection of earlier exports. |
| S3 | [s3-storage](s3-storage/spec.md) | Access S3 objects consistently across supported Python versions and keep the local comparison cache accurate. |
| S3 | [s3-update](s3-update/spec.md) | Apply selected synchronization actions, report actual completion and protect local downloads from partial writes. |
| S3 | [s3-unicode](s3-unicode/spec.md) | Match canonically equivalent filenames across filesystems and safely repair legacy S3 keys. |
| Shared behaviour | [configuration](configuration/spec.md) | Share user defaults across projects and resolve each command's settings and working root consistently. |
| Shared behaviour | [python-runtime](python-runtime/spec.md) | Keep installation, console entry points and optional dependencies usable on supported Python versions. |
| Shared behaviour | [cit-terminal-output](cit-terminal-output/spec.md) | Show progress and ordered repository results for both Git wrapper entry points. |
| SSH | [host-access](host-access/spec.md) | Let operators inspect a shared server map and connect to an active server by any of its names, with project-specific overrides. |
| SSH | [host-preparation](host-preparation/spec.md) | Prepare a rootless deployer or a system Docker proxy with restricted CI access and separate Git credentials. |
| Operations | [project-preparation](project-preparation/spec.md) | Prepare a verified checkout, preserve local data and report application readiness separately. |
| Operations | [proxy-deployment-readiness](proxy-deployment-readiness/spec.md) | Verify restricted Caddy deployment access and its active checkout before confirming readiness. |
| Operations | [project-installation](project-installation/spec.md) | Install a prepared project from trusted master and verify the active revision without updating an existing service. |

## Source correspondence

The source documents below are preserved in Git at `3b3642b`.
The [host-access specification](host-access/spec.md) comes from the archived [add-host-ssh change](../changes/archive/2026-12-28-add-host-ssh/proposal.md).

| Source document | Current specification |
| --- | --- |
| `20260512-bug-replace-upload-cache.md` | [s3-storage](s3-storage/spec.md) |
| `20260725-feature-pdf-extract-images.md` | [pdf-extraction](pdf-extraction/spec.md) |
| `20260801-feature-pdf-compress-images.md` | [pdf-compression](pdf-compression/spec.md) |
| `20260801-feature-pdf-info.md` | [pdf-info](pdf-info/spec.md) |
| `20260807-feature-pdf-positional-inputs.md` | [pdf-inputs](pdf-inputs/spec.md) |
| `20260808-feature-im-histogram.md` | [image-fingerprint](image-fingerprint/spec.md) |
| `20260809-feature-im-diff.md` | [image-comparison](image-comparison/spec.md) |
| `20260821-feature-pdf-form.md` | [pdf-composition](pdf-composition/spec.md) |
| `20260822-feature-im-info.md` | [image-info](image-info/spec.md) |
| `20260822-feature-im-merge.md` | [image-merge](image-merge/spec.md) |
| `20260823-feature-clips-compress.md` | [video-compression](video-compression/spec.md) |
| `20260823-feature-clips-info.md` | [video-info](video-info/spec.md) |
| `20260902-feature-pdf-html-input.md` | [pdf-composition](pdf-composition/spec.md) |
| `20260902-feature-pdf-txt-input.md` | [pdf-composition](pdf-composition/spec.md) |
| `20260906-feature-fns-extract-output-type.md` | [fns-receipts](fns-receipts/spec.md) |
| `20260915-feature-im-convert-separate-dir.md` | [image-conversion](image-conversion/spec.md) |
| `20260915-feature-im-convert-write-contract.md` | [image-conversion](image-conversion/spec.md) |
| `20261030-bug-empty-pa-operations.md` | [bank-statements](bank-statements/spec.md) |
| `20261030-bug-russian-ozon-credit-statements.md` | [bank-statements](bank-statements/spec.md) |
| `20261102-feature-revolut-pdf-csv.md` | [bank-statements](bank-statements/spec.md) |
| `20261202-feature-hierarchical-davo-config.md` | [configuration](configuration/spec.md) |
| `20261203-bug-s3-unicode-normalization.md` | [s3-unicode](s3-unicode/spec.md) |
| `20261203-bug-s3-update-failures.md` | [s3-update](s3-update/spec.md) |
| `20261214-feature-pdf2csv.md` | [bank-statements](bank-statements/spec.md) |
| `20261215-feature-python312.md` | [python-runtime](python-runtime/spec.md), [s3-storage](s3-storage/spec.md), [s3-update](s3-update/spec.md), [s3-unicode](s3-unicode/spec.md) |
| `20261227-bug-cit-terminal-output.md` | [cit-terminal-output](cit-terminal-output/spec.md) |
