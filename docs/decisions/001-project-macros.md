# 001: Project macro discovery and cache invalidation

Status: proposed in the contribution for [issue84](https://github.com/PrefectHQ/colin/issues/84).

Discover public Jinja macros from a project's top-level `macros/*.md` files, in filename
order. Reject duplicate public names and collisions with environment globals rather
than silently changing which implementation a model calls.

Keep environment binding synchronous. Register async wrappers and instantiate each
module lazily within the active render context. Eager asynchronous module construction
would change the exported binding API and could run provider/LLM work before the document's
cache and reference context is active. Per-environment modules preserve project/document
isolation and allow macros in different files to call each other.

Treat the whole macro library as shared template source. Include filenames and contents
in templated models' source hashes, preserving existing hashes when no macros exist.
This detects additions, removals and changed conditional definitions, and respects the
existing rule that source changes invalidate `cache.policy: always`. The tradeoff is
conservative recompilation when an unused macro changes. Per-macro cache dependency
tracking would require additional manifest/discovery semantics and could miss new globals.

Follow literal refs in called public macros for graph ordering. Dynamic refs retain
the existing explicit `depends_on` mechanism. Macro files produce no standalone outputs;
no new provider, configuration setting or manifest field is introduced.
