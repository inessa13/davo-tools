---
status: implemented
type: feature
slug: hierarchical-davo-config
date: 2026-12-02
---

# Hierarchical `.davo-tools.yaml` configuration

**Roadmap:** [Now](../roadmap.md#now)

## Summary

`davo` loads every `.davo-tools.yaml` from the filesystem root through the
current directory. Project layers are merged from highest to nearest, after
which the user configuration supplies the lowest-priority defaults. Each
command uses the nearest project file that explicitly declares its block as
the command's working root.

The CLI and YAML schema do not change.

## Configuration discovery and merge

- Project discovery walks through every ancestor of the start path, including
  ancestors above a Git repository, and returns files in root-to-nearest order.
- `find_project_config(start=None, section=None)` keeps returning the nearest
  project file by default. With `section`, it returns the nearest file whose
  top-level mapping explicitly contains that key.
- An explicitly declared section is its source even when its value is empty or
  has the wrong type. Existing section validation reports an invalid type.
- Every discovered project file must contain valid YAML with a top-level
  mapping. An invalid layer fails the entire load with its path in the error.
- `load_davo_config` merges the user mapping and all project mappings. Mappings
  merge recursively; lists and scalar values replace prior values.
- Values beginning with `./` are resolved relative to the configuration file
  that defines that value, before layers are merged.
- The return contract remains `(config, user_path, project_path)`, where
  `project_path` is the nearest project file regardless of its sections.

The user configuration remains the lowest-priority layer. It contributes
values only and is never a local project root.

## Command roots and writes

- `file compare` uses the nearest project file declaring `compare` as its
  working root.
- S3 configuration uses the nearest project file declaring `s3` for
  `PROJECT_ROOT`, `LOCAL_CONFIG`, local configuration display, and project-root
  lookup.
- FNS configuration reading and display use the merged `fns` block while
  identifying the nearest project file declaring `fns` as its local source.
- `fns-config init-map --local` updates that nearest `fns` source. If no project
  file declares `fns`, it creates or updates `.davo-tools.yaml` in the current
  directory and adds the block there.
- `davo s3 init` continues to create or update `.davo-tools.yaml` in the current
  directory, independent of an inherited S3 source.
- A nearer project file containing only an unrelated block does not change the
  root selected for `compare`, `s3`, or `fns`.

## Documentation

The README configuration example shows an upper-level `s3` block inherited by
a nested directory with its own `compare` block, including the command-specific
root behaviour.

## Verification

- Merge three project levels and confirm nearest project values override upper
  project values, while user values have final priority.
- Resolve relative paths against the individual files that define them.
- Select different source files for `s3`, `compare`, and `fns`, including when a
  nearer file contains an unrelated block.
- Merge one section across levels while selecting its nearest declaring file as
  the working root.
- Reject invalid YAML or a non-mapping at every discovered project level.
- Cover `s3 config --local`, `fns-config init-map --local`, and `file compare`.
- Run `make test` and `make lint`.

## Suggested implementation order

1. Add hierarchical discovery, per-section source selection, layered merge,
   and focused configuration tests.
2. Move compare, S3, and FNS roots and local operations to section-aware
   discovery; add command-level regressions.
3. Update the README and run the full test and lint gates.
