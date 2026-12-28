# python-runtime Specification

## Purpose

Keep installation, console entry points and optional dependencies usable on supported Python versions.

## Requirements

### Requirement: Supported interpreters
The project SHALL require Python `>=3.11,<3.13`, default to 3.12 for development and installation and run its test suite on both 3.11 and 3.12.

#### Scenario: Default setup
- **WHEN** the repository environment is created using `make venv` with defaults
- **THEN** it uses Python 3.12 and installs the editable project with test and lint dependencies

### Requirement: Distribution
The wheel SHALL package `davo` and its subpackages and expose `davo`, `cit`, `davo-photo` and `davo-s3sync` on both interpreters. Core dependencies MUST support [S3 storage](../s3-storage/spec.md) through boto3.

#### Scenario: Optional PDF support
- **WHEN** the user installs the `bank-pdf` or `full` extra
- **THEN** PyMuPDF is available to the statement converters
