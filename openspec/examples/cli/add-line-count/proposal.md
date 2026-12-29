# Count lines in text documents

## Why

Readers currently count lines manually. They need a stable result when documents mix line endings or omit the last terminator.

## What Changes

- Count logical lines in UTF-8 input.
- Return the result to calling scripts through standard output.

## Non-goals

Binary formats, word counts and modifications to the input document are outside this change.

## Capabilities

### New Capabilities

- `line-count` — Count lines with a consistent rule for empty and unterminated inputs.

## Impact

Scripts gain a new command. Existing invocations keep their current behavior. No external service is involved.

## Acceptance

The same input always yields the same count. Invalid text never produces a misleading count.
