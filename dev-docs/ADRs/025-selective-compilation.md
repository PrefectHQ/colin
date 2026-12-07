# ADR 025: Selective compilation

## Status

Proposed with [issue 66](https://github.com/PrefectHQ/colin/issues/66). Builds on accepted ADR 018 and implemented issue 62.

## Decision

Select source filenames with repeatable `-s` / `--select`. Traverse static project refs and explicit `depends_on` edges to form the smallest known upstream graph. Discover metadata normally, but topologically compile only that graph. Dynamic refs need explicit dependency hints; richer selectors and root-only forced rebuilds remain future work.

Preserve unrelated document metadata, artifacts and provider-cache entries, including during `--no-cache`. Forced partial runs use an empty working provider cache and merge refreshed entries back afterward. Full runs retain their current pruning behavior. Publish only public files in the selected graph, including explicitly published file-block outputs from private helpers.

Keep the API additive by default. Explicit `clean_output=True` removes old generated outputs only after successful compilation, using this exact project's ownership manifests, safe path boundaries and nested ownership precedence. The CLI chooses this for normal selective runs; no-clean/custom-output/ephemeral runs are additive. Invalid selections and compile failures preserve the previous publication.

## Consequences

No manifest migration or dependency is required. Partial runs may retain unused cache/metadata until a later full run. Metadata discovery still covers the project, so malformed frontmatter can fail discovery even outside the graph. Normal `colin update` remains a full-project operation. Cleanup does not recursively remove unowned directories or other projects' files.
