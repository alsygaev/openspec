# Count lines in text documents

## Why

Readers currently count lines manually. They need a stable result when documents mix line endings or omit the last terminator.

## What Changes

- Count logical lines in UTF-8 input.
- Publish one result per document request even when delivery repeats.

## Non-goals

Binary formats, word counts and modifications to the input document are outside this change.

## Capabilities

### New Capabilities

- `line-count` — Count lines with a consistent rule for empty and unterminated inputs.

## Impact

The producer provides a stable request identifier, the worker computes a count and readers receive a result. The request contract must be available before producers enable the new event.

## Acceptance

The same input always yields the same count. A duplicate delivery never creates a second visible result.
