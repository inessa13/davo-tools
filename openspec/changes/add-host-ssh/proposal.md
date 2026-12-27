# Proposal

## Why

Connecting to a server currently requires remembering its address and which local SSH key to use. A single alias shared across machines makes repeat connections easier and gives future maintenance commands a common way to select a host.

## What Changes

- Add `davo ops ssh <alias>` to open an interactive session using a server's primary name or any additional alias.
- Add `davo ops map list` with `-a` / `--all` to include inactive servers.
- Add `davo ops map init` to seed an inactive example in the shared configuration only when the hierarchy has no map. Users edit the YAML manually.
- Store the map under `ops.map` in `~/Dropbox/etc/davo-tools.yaml` with hierarchical project overrides. Private keys stay on each machine.
- Defer creating deployer accounts and updating Docker or Compose to separate changes.

## Capabilities

### New Capabilities

- `host-access` covers initializing and inspecting the server map, resolving unique aliases, and connecting to active servers.

### Modified Capabilities

None.

## Impact

Register the group in `davo/cli.py`, add a service under `davo/services/`, and reuse the existing configuration merge and path resolution. Cover the commands in tests, the README and the example configuration. Use existing PyYAML and the system SSH client.
