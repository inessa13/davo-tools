# Design

## Context

The first stage provisions deployer and proxy-ci separately. The initial restricted key runs /bin/false. The installer enables a fixed systemd socket client and uses administrator-owned Compose snapshots.

## Goals / Non-Goals

Recognize only the reviewed v1 program, verify active binding and retain checkout locking. Exclude activation, embedded deployment code, live operations and new CI privileges.

## Decisions

Pin the reviewed handler bytes and require a root-controlled executable path before any diagnostic invocation. Verify the restricted command for every installed key and ask the trusted program for read-only installation evidence. Accept only matching snapshot paths. Keep the existing nonblocking directory lock across checkout preparation and use it for repeated host preparation.

## Risks / Trade-offs

A future program update requires a reviewed fingerprint change. A missing, busy or unrecognized installation must fail readiness. Keep an existing restricted configuration intact and require administrator review when trust cannot be established.
