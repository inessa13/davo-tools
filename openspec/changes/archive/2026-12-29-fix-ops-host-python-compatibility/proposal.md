# Proposal

## Why

The remote script uses syntax that Python 3.5 cannot parse and library APIs missing from Python 3.6–3.9. Operators lose the host report when they need it to assess an older server.

## What Changes

- Show the system Python version in both host commands. Fail below 3.6, warn below 3.9 and recommend an upgrade.
- Continue available diagnostics on older Ubuntu releases while retaining all preparation guards and deployer privilege limits.
- Keep missing interpreters distinct from failed checks. Leave system Python and local installation requirements unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `host-preparation` covers remote interpreter compatibility and report status.

## Impact

Update the SSH launcher, remote probes, rootless setup, tests and operator documentation. Release as 1.11.1 without new package dependencies.
