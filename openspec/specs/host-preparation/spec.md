# host-preparation Specification

## Purpose

Check and prepare an Ubuntu host for noninteractive deployment over a restricted SSH key with rootless Docker.

## Requirements

### Requirement: Select a host
`davo ops host check <alias>` and `prepare <alias>` SHALL resolve active primary or additional names through the existing map and honour SSH user, identity and port. Both accept a service path (default `/opt/www`) and a public key file, mandatory for preparation. Only prepare accepts `--force`.

#### Scenario: Invalid input or connection
- **WHEN** arguments, configuration, public key or SSH connection are invalid
- **THEN** exit 2 without provisioning the server

### Requirement: Read-only readiness report
Check SHALL run every accessible probe, grouping OK, FAIL, WARN and explained SKIP results with counts, readiness, remedies and available CI settings. Only confirmed mandatory checks permit exit 0. Failures and indeterminate readiness MUST return 1.

#### Scenario: Check as deployer
- **WHEN** passwordless administrative access is unavailable
- **THEN** inspect accessible tools, account, keys, user services and directory, explain unavailable checks and exit 1 without changing configuration

#### Scenario: Key identity
- **WHEN** a public key is supplied
- **THEN** verify its fingerprint in addition to checking key presence and restrictions regardless of comments

### Requirement: Guard existing state
Prepare MUST run the same diagnostics before mutation and require supported Ubuntu LTS with systemd and root or passwordless sudo. It MUST refuse active system Docker, privileged deployer, unsafe paths, symlinks and nonempty foreign directories even with force.

#### Scenario: Existing deployment state
- **WHEN** deployer, partial rootless setup, user uv or the service directory exists
- **THEN** stop unless forced, while ordinary system dependencies alone allow preparation

#### Scenario: Safe retry
- **WHEN** forced on a safe host
- **THEN** allow transfer of an empty foreign directory and preserve existing keys, working uv, service data, containers and volumes without duplicating a key

### Requirement: Prepare and verify deployment tools
Prepare SHALL create a Bash deployer with a home, locked password, no sudo or system Docker access and a restricted CI key without PTY or forwarding. It SHALL create a writable deployer:deployer directory with mode 0750, install Git, curl, flock and dependencies, prevent system Docker startup, install Docker Engine, Compose and Buildx from Docker's repository and provision user uv and rootless Docker for noninteractive SSH.

#### Scenario: New host
- **WHEN** setup finishes
- **THEN** repeat the full diagnostics including subordinate UID/GID ranges, linger, enabled and running user service, rootless engine and context, Compose with wait timeout, Buildx, uv, account and directory checks
- **AND** succeed only on confirmed readiness

#### Scenario: Interrupted setup
- **WHEN** a provisioning step fails
- **THEN** exit nonzero with the stage, cause and guidance for resuming with force

### Requirement: CI handoff
Reports SHALL print available deployment host, deployer, path, user Docker socket and SSH host key acquired over trusted SSH as plain and base64 known_hosts. The CLI MUST never create or print private keys or modify application data, network policy or pipeline secrets.

#### Scenario: Alternate port
- **WHEN** the server uses a nonstandard SSH port
- **THEN** both forms contain the same bracketed address and port
