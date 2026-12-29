# Proposal

## Why

The v1 handler verifies the routes owned by its revision. The fixed count printed by davo-tools 1.14.0 misreports installations with a different route set.

## What Changes

Report successful HTTPS verification without a count in 1.14.1. The proxy release and EC2 acceptance can proceed with 1.14.0.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `project-installation` defines the successful installation message.

## Impact

Only the CLI report changes. Repository trust, handler registration, protocol v1 and readiness checks stay unchanged.
