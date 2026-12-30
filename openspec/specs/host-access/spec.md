# host-access Specification

## Purpose

Let operators inspect a shared server map and connect to an active server by any of its names, with project-specific overrides.

## Requirements

### Requirement: Hierarchical server map
The CLI SHALL merge `ops.map` from `~/Dropbox/etc/davo-tools.yaml` and each `.davo-tools.yaml` from filesystem root to working directory. Mappings merge recursively and lists and scalars replace earlier values. The CLI SHALL report the nearest file explicitly defining the map.

#### Scenario: Partial override
- **WHEN** a parent project replaces aliases and user and a child changes only an unrelated section
- **THEN** the parent path is shown, the new aliases replace the old list and other fields and servers are inherited
- **AND** a key starting with `./` stays relative to its defining file and `~/` refers to the home directory

### Requirement: Valid server records
The effective map MUST contain uniquely named server mappings with a required host or IP address, optional additional aliases (default empty list), boolean active flag (default true), and optional SSH user, integer port from 1 through 65535 and local key path, plus an optional profile of `proxy` or `deployer`. Primary names and additional aliases SHALL be unique across all entries including inactive ones.

#### Scenario: Conflicting aliases
- **WHEN** an inactive server's additional alias matches another server's primary name or additional alias
- **THEN** listing and connecting fail with the alias and both primary names

#### Scenario: Invalid record
- **WHEN** a server lacks an address or a field has an invalid type
- **THEN** listing and connecting fail with a configuration error and SSH never starts

### Requirement: Initialize once
`davo ops map init` SHALL create a missing map only in the shared file, creating parent directories as needed and preserving settings and comments. Project files MUST remain untouched.

#### Scenario: First run
- **WHEN** no layer defines a map
- **THEN** initialization adds one inactive server named `example` with aliases `ex` and `example-server`, address `server.example.com`, user `root`, port 22 and key `~/.ssh/id_ed25519`
- **AND** the output gives the file path and instructions for editing and activating the example

#### Scenario: Existing map
- **WHEN** any layer defines a map, even an empty one
- **THEN** initialization reports the nearest map path and exits successfully without writing

### Requirement: Inspect servers
`davo ops map list` SHALL print the map path and one row per active server sorted by primary name with Name, Aliases, Address, User, Port, Key and Profile columns. Missing values SHALL display as `-`.

#### Scenario: Include all servers
- **WHEN** the operator passes `-a` or `--all`
- **THEN** inactive servers are included and an Active column after Aliases displays yes or no

#### Scenario: No active servers
- **WHEN** every configured server is inactive
- **THEN** the default listing suggests `davo ops map list -a`

#### Scenario: Missing map
- **WHEN** listing or connecting without a map
- **THEN** the CLI suggests `davo ops map init`

#### Scenario: Unprofiled host
- **WHEN** a mapped server has no profile
- **THEN** listing displays a dash and interactive SSH remains available

### Requirement: Interactive SSH by alias
`davo ops ssh <alias>` SHALL show the map path and start the system SSH client only for an active server. It MUST preserve terminal access, host verification, authentication defaults for omitted settings and SSH exit status.

#### Scenario: Active server
- **WHEN** the operator supplies a primary name or any of its additional aliases
- **THEN** SSH receives the same address and only the configured user, port and key options

#### Scenario: Locally disabled server
- **WHEN** the project sets active to false and the operator uses any name for that server
- **THEN** the CLI reports the inactive primary name and exits nonzero without running SSH

#### Scenario: Unknown name
- **WHEN** the operator supplies an unknown name
- **THEN** the CLI names the unknown alias, suggests `davo ops map list` and exits nonzero without running SSH

### Requirement: Remember successful setup
Only after successful host preparation the CLI SHALL insert a missing profile into the nearest YAML layer defining that primary server, preserving comments, formatting, file mode and other settings. It MUST preserve an existing profile.

#### Scenario: Additional alias
- **WHEN** prepare succeeds through an alias and a nearer unrelated map exists
- **THEN** update only the primary record in the layer defining that server
