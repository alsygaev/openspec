# Line Count Specification

## Purpose

Give readers a reproducible line count for a text document, including a final line without a terminator.

## Requirements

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
