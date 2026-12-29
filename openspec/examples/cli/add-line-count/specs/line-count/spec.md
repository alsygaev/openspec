# Spec Delta

## Purpose

Give readers a reproducible line count for a text document, including a final line without a terminator.

## ADDED Requirements

### Requirement: Count logical lines
The system SHALL count each LF as one line end and count a nonempty trailing fragment once. A CR immediately before LF belongs to the same terminator.

#### Scenario: Mixed line endings
- **WHEN** a reader submits A followed by CRLF, B followed by LF and the final character C
- **THEN** the count is 3

#### Scenario: Empty document
- **WHEN** a reader submits zero bytes
- **THEN** the count is 0

#### Scenario: Final terminator
- **WHEN** a reader submits A followed by a single LF
- **THEN** the count is 1

### Requirement: Report the command result
The command SHALL read standard input as UTF-8 and separate the numeric result from input diagnostics.

#### Scenario: Valid input
- **WHEN** a script sends one line of valid UTF-8 without a terminator
- **THEN** standard output contains 1 followed by LF and the exit status is 0
- **AND** standard error is empty

#### Scenario: Invalid encoding
- **WHEN** a script supplies a single byte with hexadecimal value FF
- **THEN** the exit status is 2 and standard error identifies invalid UTF-8
- **AND** standard output is empty
