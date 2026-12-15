---
status: implemented
type: bug
slug: s3-update-failures
date: 2026-12-03
---

# S3 update failure handling

**Roadmap:** [Now](../roadmap.md#now)

## Summary

`s3 update` must report every scheduled operation by its completed outcome.
One failed operation must not stop independent work, but any failure must make
the command exit with status 1. Downloads must not expose partial files as
valid local objects.

## Worker and update results

- The thread pool records one result for every completed task: success or
  failure with the object name, action, exception type, and exception text.
- A task failure does not stop the remaining queued operations.
- Scheduling a task does not count it as succeeded. Final totals report
  succeeded, failed, and skipped actions, and transfer size/speed use only
  successfully completed upload and download actions.
- Task completion is reported once; `_Task.exec` and the worker must not both
  emit the same completion callback.
- `s3 update` exits with status 1 after all work completes when any scheduled
  operation failed. It does not retry failed work automatically.
- A configured thread count must be positive. `-t 1` executes work with one
  worker rather than leaving the queue unconsumed.

## Atomic downloads

- Download into a temporary file in the target directory, validate its final
  size against S3 metadata, and atomically install it with `os.replace` only
  after validation succeeds.
- Remove the temporary file after every failed download.
- A failed new download leaves no target. A failed `--replace-download` keeps
  the existing target unchanged.
- Progress callbacks accept a zero total size, including empty S3 objects,
  without division by zero.

## Compatibility and documentation

- Keep all existing CLI flags and confirmation behaviour.
- Document atomic downloads and the non-zero exit status for partial update
  failures in README.

## Verification

- Prove a failed task is recorded with its object and action while later tasks
  still complete, and that failed tasks are excluded from succeeded totals.
- Prove `on_update` returns exit status 1 with accurate succeeded, failed, and
  skipped totals after a partial failure.
- Cover successful atomic download, size mismatch, cleanup after a failed new
  download, preservation after a failed replacement, and empty objects.
- Cover `-t 1` and rejection of non-positive thread counts without hanging.
- Exercise upload, delete, and rename failures with fake tasks without AWS.
- Run focused tests, `make test`, and `make lint`; distinguish existing
  repository baseline failures from regressions.

## Suggested implementation order

1. Add task result capture, correct worker-count handling, and update summaries.
2. Make downloads atomic and zero-size progress safe.
3. Update README, close the spec, and run full verification gates.
