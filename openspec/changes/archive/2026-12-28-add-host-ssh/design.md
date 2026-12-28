# Design

## Context

The existing loader resolves relative paths per file, then merges layers. Its nearest project path can point to a file that contains only unrelated settings. The shared CLI runner logs user errors and ignores handler return values.

## Goals / Non-Goals

Keep lookup reusable for future operations, preserve each key's path origin, and delegate the session to SSH. Editing, account provisioning and service upgrades stay outside this change.

## Decisions

- Track the nearest map declaration while loading the existing configuration layers. A second search for the nearest top-level section would also match unrelated ops settings.
- Validate after merging so a project can supply partial records. Index primary and additional names together before filtering by activity. All operations can then use the same active-server lookup.
- Insert the example at a YAML mapping boundary and validate the result before writing. Serializing the whole file with PyYAML would discard comments.
- Pass an argument vector to the system client with inherited terminal streams. Flush the displayed path first and propagate exit status explicitly at the CLI boundary.

## Risks / Trade-offs

- Project files can redirect connections. Show the effective source, validate destinations, avoid shell evaluation and keep standard host verification.
- Initialization edits a shared file. Limit changes to the missing entry and fail safely if the document cannot be extended.
