# Proposal

## Why

CI needs a dedicated, restricted SSH identity and reproducible rootless container tools. Operators need to see missing prerequisites and unsafe existing state before making changes.

## What Changes

- Add read-only host diagnostics and guarded Ubuntu LTS preparation to the existing server map workflow.
- Report verified deployment settings, recovery steps and project-specific follow-up work.

## Capabilities

### New Capabilities

- `host-preparation` covers deployment host readiness, safe provisioning and CI handoff.

### Modified Capabilities

None. Interactive SSH and map management retain their current contracts.

## Impact

Version 1.11.0 adds CLI handlers, remote operations, tests and operator documentation. Preparation changes packages, systemd units, a service directory and a deployer account. Project checkout, data migration, network policy, secrets and live cutover remain separate.
