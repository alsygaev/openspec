# Line counting

## Context

A producer and a worker are deployed independently. The input contract allows repeated delivery. A result is observable by its request identifier.

## Architecture

Topology: `distributed` The producer and worker have independent release and failure boundaries.

- `events` Requests may arrive more than once.
- `storage` The result must remain available across worker restarts.

## Goals / Non-Goals

Preserve the interpretation of LF across platforms. Leave text normalization to the caller.

## Decisions

Use a durable result keyed by request identifier with conditional creation, then acknowledge the request. Keeping identifiers only in memory would lose them on restart. The reader observes the committed result. Deploy readers and the worker before enabling the producer.

## Risks / Trade-offs

A crash after commit can cause redelivery. Reuse the committed result and acknowledge without a second write. During rollback, pause new requests, drain accepted requests and preserve existing results. Retain the identifier for the full input replay window.

## Verification

| Capability | Requirement | Scenario | Case | Profile | Task | Check |
|---|---|---|---|---|---|---|
| line-count | Count logical lines | Mixed line endings | normal | core | 1.1 | Count the mixed fixture and compare with 3 |
| line-count | Count logical lines | Empty document | edge | core | 1.1 | Submit zero bytes and compare with 0 |
| line-count | Count logical lines | Final terminator | edge | core | 1.1 | Submit one terminated line and compare with 1 |
| line-count | Deliver one visible result | First delivery | normal | events | 2.1 | Correlate a new request with one result carrying count 1 |
| line-count | Deliver one visible result | Lost acknowledgment | error | events | 2.2 | Replay after lost acknowledgment and count visible results |
| line-count | Deliver one visible result | Lost acknowledgment | error | storage | 2.2 | Restart the worker after commit and verify a single unchanged stored result |
