# ADR 024: Read-only SQLite provider

## Status

Proposed with the SQLite implementation for [issue 115](https://github.com/PrefectHQ/colin/issues/115).

## Context

Templates need database query results and schema information. A SQLite file can supply useful agent context without adding database-driver dependencies or defining connection behavior for several unrelated engines at once.

## Decision

Expose a configured `sqlite` namespace with `query()` and `schema()` resources. PostgreSQL/MySQL support remains future work. Every query uses a new read-only connection and a SQLite authorizer, so writes, attachments and PRAGMAs cannot escape a statement-prefix check. Run queries in worker threads and close all handles per query.

Return JSON columns and row arrays, which preserve duplicate column labels. Accept named parameter values. Raise on results exceeding a configurable row limit, BLOBs without explicit conversion, or non-JSON numeric values. The row limit is not an execution deadline.

Reuse Resource/Ref content hashes and configuration hashes. Query calls are ephemeral by default; `ref()` or `watch=True` opts into re-executing the query for invalidation. Schema information uses the same query path. Keep filename resolution consistent with file reads: relative paths use the process working directory.

## Consequences

The implementation needs no production dependency, connection pool or new manifest format. Tracking can execute a query on each compilation, so authors should use bounded queries and deterministic ordering. Other SQL engines can later have explicit connection and permission policies without pretending SQLite behavior applies to them.
