# Proposal

## Why

The proxy preparation change intentionally leaves CI disabled. Once the reverse-proxy installer provides a reviewed switch, repeated diagnostics must recognize that installation and preserve its access controls.

## What Changes

Verify the reviewed protocol, SSH restriction, root-owned service, deployment binding and live installation. Coordinate repeated preparation with deployment and keep disabled keys safe on unprepared hosts.

## Capabilities

### New Capabilities

- `proxy-deployment-readiness` covers the handoff between host preparation and the installed reverse-proxy switch.

## Impact

This extends proxy diagnostics on top of add-ops-project-preparation. The project installer retains sole responsibility for enabling deployment.
