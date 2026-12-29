# Line counting

## Context

The target is a single executable called from scripts. Standard output is consumed as a number.

## Architecture

Topology: `single` One process reads the input and returns the count.

- `cli` The public boundary is the new command and its three observable outputs.

## Goals / Non-Goals

Preserve the interpretation of LF across platforms. Leave text normalization to the caller.

## Decisions

Decode incrementally and emit only after valid end of input. Reading the entire document would tie memory use to document size.

## Risks / Trade-offs

Late decoding errors could leave a partial count. Buffer the number until validation completes. The new command can be withdrawn independently of existing commands.

## Verification

| Capability | Requirement | Scenario | Case | Profile | Task | Check |
|---|---|---|---|---|---|---|
| line-count | Count logical lines | Mixed line endings | normal | core | 1.1 | Count the mixed fixture and compare with 3 |
| line-count | Count logical lines | Empty document | edge | core | 1.1 | Submit zero bytes and compare with 0 |
| line-count | Count logical lines | Final terminator | edge | core | 1.1 | Submit one terminated line and compare with 1 |
| line-count | Report the command result | Valid input | normal | cli | 2.1 | Capture both streams and status, require one numeric line, no diagnostic and status 0 |
| line-count | Report the command result | Invalid encoding | error | cli | 2.1 | Send FF and require status 2, empty output and a UTF-8 error |
