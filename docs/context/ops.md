# Server operations

The `ops` group in [the CLI](../../davo/cli.py) delegates to
[the server service](../../davo/services/ops.py). Its CLI handler converts
user errors into a nonzero exit status.

The [configuration loader](../../davo/utils/conf.py) resolves relative paths
before merging. The service tracks the closest file declaring `ops.map`.
Initialization uses the shared file only, checks that inserting the example
preserves existing YAML values, then replaces the file atomically.

`load_server_map()` checks all names before listing active servers.
`ServerMap.resolve()` checks activity for both primary and additional names.
Project files can change the destination or disable an inherited server.
See [usage](../../README.md#server-operations) and
[command tests](../../tests/services/test_ops.py).

`command_ssh()` prints and flushes the source path before replacing the
process with the system SSH client. It passes arguments directly and leaves
standard streams and host verification under SSH control.
