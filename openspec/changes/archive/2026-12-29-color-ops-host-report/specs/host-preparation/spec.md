# Spec Delta

## ADDED Requirements

### Requirement: Terminal formatting for host reports
`davo ops host check` and `prepare` SHALL style each diagnostic phase only when standard output is a terminal and `NO_COLOR` is absent. Styling MUST preserve the report text, column alignment and exit status.

#### Scenario: Interactive report
- **WHEN** the report goes to a terminal with `NO_COLOR` unset
- **THEN** show bold section headings and colour each bracketed status and its numeric summary count green for OK, red for FAIL, yellow for WARN and cyan for SKIP
- **AND** show `Server is ready.` in green or `Server is not ready.` in red
- **AND** leave descriptions, recommendation text, connection details and deployment values plain

#### Scenario: Plain output
- **WHEN** standard output goes to a file or pipe, or `NO_COLOR` is set even to an empty value
- **THEN** print the entire report without ANSI escape sequences
