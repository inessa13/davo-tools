# project-installation Specification

## Purpose
Install a prepared project from an explicitly trusted repository and verify the active service.

## Requirements

### Requirement: Authorize one prepared target
The CLI SHALL resolve aliases, profile and active environment through ops.map and ops.projects and independently restrict installation to registered combinations of identity, path, environment and profile.

#### Scenario: Modified YAML
- **WHEN** the resolved tuple differs from proxy, davo/reverse-proxy, staging and /opt/reverse-proxy
- **THEN** refuse before SSH with exit 2

#### Scenario: Ready for installation
- **WHEN** administrative access, host setup, restricted accounts, clean owned checkout, SSH origin, access and deployment.target are verified
- **THEN** allow installation even if application probes for the old configuration, handler or Caddy are pending

### Requirement: Pin an isolated installer
An explicit install SHALL authorize only executable ./install.sh --revision FULL_SHA --environment staging from a private server-side copy of the registered master fetched with the existing key, pinned SSH endpoint and isolated Git settings. The CLI MUST discard the copy and suppress untrusted output.

#### Scenario: Untrusted checkout
- **WHEN** local hooks, URL rewrites or checkout files differ
- **THEN** they cannot select or supply privileged code, and unsafe paths, links or unsupported entries in the selected tree stop installation

#### Scenario: Preview or branch movement
- **WHEN** --dry-run resolves master
- **THEN** report the full SHA without running the installer or changing persistent state

#### Scenario: Concurrent master advance
- **WHEN** master advances during installation
- **THEN** continue only with the selected commit if still eligible

### Requirement: Preserve verified installations
Installation MUST coordinate with deployment, retain data and avoid recreating a verified application. A protected atomic v1 record SHALL bind project, environment, path, installer SHA and handler digest independently of the live revision.

#### Scenario: Repeat after deploy or rollback
- **WHEN** the root-controlled handler, CI restrictions, v1 check and application probes agree
- **THEN** report the installed SHA and succeed without switching, even if master has advanced

#### Scenario: Compatibility
- **WHEN** no record exists
- **THEN** only the known v0.3.0 handler may be recognized by digest alone

#### Scenario: Partial or conflicting state
- **WHEN** a lock is held, legacy Caddy is present, volumes conflict, activation fails or the journal is pending
- **THEN** fail without automatic cleanup or rollback and direct the operator to inspection, confirmed migration or recovery as applicable

#### Scenario: Uncertain result
- **WHEN** SSH is lost during mutation
- **THEN** report an unknown outcome and require verification before retrying

### Requirement: Report HTTPS route verification
The CLI SHALL report `HTTPS routes verified` only after a new installation passes verification. The report MUST omit route counts and host lists.

#### Scenario: Successful verification
- **WHEN** a new proxy installation passes verification for the routes defined by its revision
- **THEN** the verification report includes the exact success label `HTTPS routes verified`

#### Scenario: Failed verification
- **WHEN** verification of the new installation fails
- **THEN** the installation fails without reporting HTTPS route success
