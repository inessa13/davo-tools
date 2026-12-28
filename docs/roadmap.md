# Roadmap

Single index of **order and priority** for davo-tools. Process: [`docs/shared/docs/conventions/roadmap-process.md`](shared/docs/conventions/roadmap-process.md) (submodule). **Closed work is removed** from this file — history is in git.

## Now

_(none)_

## Next

- [utils/path] Add missing filters support in `iter_file_options` (`davo/utils/path.py:155`)
- [photo/recover] Tune `epsilon` for `cv2.approxPolyDP` (`davo/services/photo/recover.py:156`)
- [photo/cv3] Add dedicated noisy high-contrast receipt/check pipeline (`davo/services/photo/cv3/pipelines.py:285`)
- [photo/replace-classes] Add `[date:<class>]` replacement class support (`davo/services/photo/replace_classes.py:551`)

## Later

- [s3sync] Windows-safe path normalization in `file_path_info` (`davo/services/s3sync/utils.py:52`)
- [utils/path] Windows-safe root handling in `find_config_root` (`davo/utils/path.py:508`)

## Ideas

Ideas are unranked. When an idea is ready, follow the [OpenSpec workflow](../AGENTS.md#requirements-and-changes) and link its proposal from **Now**, **Next** or **Later**.

_(none)_
