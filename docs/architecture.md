# Compiler architecture

`CompileEngine` discovers models, builds a dependency graph, orders compilation and
uses the manifest to reuse current artifacts. `TemplateRenderer` handles Jinja,
providers, deferred blocks, sections and reference tracking. Format renderers then
produce the document artifacts; output targets publish public results.

Project macros live in `src/colin/compiler/project_macros.py`. Top-level
`macros/*.md` files supply public functions to each model's Jinja environment.
`bind_context_to_environment()` binds the existing provider/context globals first,
then registers async wrappers. Each wrapper lazily instantiates its Jinja module
inside the active render context, so provider calls and LLM cache/reference tracking
use the calling document. Modules are reused within one environment and never shared
between documents or projects. The synchronous environment-binding API is preserved.

Macro library contents and filenames form part of a templated model's source hash.
The engine therefore invalidates artifacts when shared source changes, even for
always-cached models. Without macros, hashes retain their previous form; template-disabled
documents retain source-only hashes. The dependency graph also follows literal refs
inside called public macros; dynamic references still need explicit ordering hints.

See [the macro decision](decisions/001-project-macros.md) and
[user-facing examples](projects/templating.mdx#project-macros).
