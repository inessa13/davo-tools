# Spec Delta

## MODIFIED Requirements

### Requirement: Valid server records
The effective map MUST contain uniquely named server mappings with a required host or IP address, optional additional aliases (default empty list), boolean active flag (default true), and optional SSH user, integer port from 1 through 65535 and local key path, plus an optional profile of `proxy` or `deployer`. Primary names and additional aliases SHALL be unique across all entries including inactive ones.

#### Scenario: Conflicting aliases
- **WHEN** an inactive server's additional alias matches another server's primary name or additional alias
- **THEN** listing and connecting fail with the alias and both primary names

#### Scenario: Invalid record
- **WHEN** a server lacks an address or a field has an invalid type
- **THEN** listing and connecting fail with a configuration error and SSH never starts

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

## ADDED Requirements

### Requirement: Remember successful setup
Only after successful host preparation the CLI SHALL insert a missing profile into the nearest YAML layer defining that primary server, preserving comments, formatting, file mode and other settings. It MUST preserve an existing profile.

#### Scenario: Additional alias
- **WHEN** prepare succeeds through an alias and a nearer unrelated map exists
- **THEN** update only the primary record in the layer defining that server
