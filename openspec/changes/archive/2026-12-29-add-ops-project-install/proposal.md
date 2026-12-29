# Proposal

## Why

Preparing Git and Docker still leaves an operator responsible for delivering privileged code and updating the CLI whenever the handler changes.

## What Changes

Implement the selfmeta add-ops-project-install contract on top of add-ops-project-preparation and proxy-deployment-readiness.
Use a server-side, pinned master snapshot. Verify an existing installation without updating it. Leave deployment and confirmed recovery separate.

## Capabilities

### New Capabilities

- `project-installation` covers first installation and verification of a prepared project.

### Modified Capabilities

None. The existing readiness and deployment requirements still apply.

## Impact

The first registered target is davo/reverse-proxy staging on the proxy profile. No new workstation credentials are needed.
