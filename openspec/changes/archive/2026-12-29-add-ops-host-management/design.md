# Design

## Context

The existing map resolves aliases and project overrides. Interactive SSH replaces the process. Host management needs noninteractive results and separate exit codes.

## Goals / Non-Goals

Share diagnostics across all phases and preserve service data on retries. Leave application checkout, networking, migration, secrets and release to operators.

## Decisions

- Use the system SSH client with strict host verification and send standard-library Python on stdin. Keep data separate from shell syntax. Return structured check results and format reports locally.
- Validate public keys with OpenSSH and compare SHA256 fingerprints. Retrieve the public host key over the authenticated connection.
- Check privileges, user, paths and system Docker before setup. Run user tools as deployer. Mask system Docker units before package installation and use the official rootless setup tool, systemd user manager and persistent Docker context.
- Run diagnostics again after changes. A failed step identifies the recovery point. Document and exercise the end-to-end workflow on a disposable host.

## Risks / Trade-offs

Remote Python 3 and OpenSSH are prerequisites. Repository availability, systemd and kernel namespace support can affect provisioning. Refuse uncertain destructive changes and report unconfirmed checks. No rollback removes existing data.
