# Tasks

## 1. Host diagnostics

- [x] 1.1 Gate the remote payload, report Python in System and document the thresholds. Test both commands, exit codes and summary counts.
- [x] 1.2 Support Python 3.6 APIs, release discovery and safe deployer execution. Test Ubuntu guards, administrative and restricted probes, and Docker context handling.

## 2. Release checks

- [x] 2.1 Bump all three package version fields to 1.11.1 and verify the lock, build and distribution metadata.
- [x] 2.2 Exercise both payloads on Python 3.5, 3.6, 3.8, 3.9 and 3.10+, check for tracebacks and run make test, make lint and strict OpenSpec validation.

## Workflow follow-up

- Sync and archive the change, then validate all specifications.
- Merge the checked PR into master and verify the release tag.
