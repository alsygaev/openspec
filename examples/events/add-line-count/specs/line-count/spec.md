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

### Requirement: Deliver one visible result
The system SHALL expose exactly one line count per request identifier for accepted UTF-8 documents, including after redelivery.

#### Scenario: First delivery
- **WHEN** the worker receives a new request for a one-line document
- **THEN** the reader receives a result containing that request identifier and a count of 1

#### Scenario: Lost acknowledgment
- **GIVEN** the line count is already visible for the request
- **WHEN** the same request is delivered again after an acknowledgment is lost
- **THEN** the reader still sees exactly one result with the original count
