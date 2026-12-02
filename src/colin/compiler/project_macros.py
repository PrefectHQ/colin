"""Project-scoped Jinja macros shared by model templates."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from inspect import isawaitable
from pathlib import Path
from typing import Any, cast

from jinja2 import Environment, TemplateRuntimeError, nodes
from jinja2.runtime import Macro


def read_macro_sources(project_root: Path) -> dict[str, str]:
    """Read top-level Markdown macro files in deterministic filename order."""
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((project_root / "macros").glob("*.md"))
        if path.is_file()
    }


@dataclass
class ProjectMacro:
    filename: str
    node: nodes.Macro
    local_macros: dict[str, nodes.Macro]


def macro_definitions(env: Environment, sources: dict[str, str]) -> dict[str, ProjectMacro]:
    """Find exported definitions, rejecting ambiguous global names."""
    definitions: dict[str, ProjectMacro] = {}
    for filename, source in sources.items():
        ast = env.parse(source, name=f"macros/{filename}")
        local_macros: dict[str, nodes.Macro] = {}
        for node in ast.body:
            if isinstance(node, nodes.Macro):
                if not node.name.startswith("_") and node.name in local_macros:
                    raise TemplateRuntimeError(f"Duplicate project macro: {node.name}")
                local_macros[node.name] = node
        for name, node in local_macros.items():
            if not name.startswith("_"):
                if node.name in definitions:
                    raise TemplateRuntimeError(f"Duplicate project macro: {node.name}")
                definitions[name] = ProjectMacro(filename, node, local_macros)
    return definitions


def bind_project_macros(env: Environment, project_root: Path) -> None:
    """Register lazy async macros without changing the synchronous binding API."""
    sources = read_macro_sources(project_root)
    definitions = macro_definitions(env, sources)
    modules: dict[str, dict[str, Macro]] = {}

    def bind_macro(filename: str, name: str) -> Callable[..., Awaitable[str]]:
        async def invoke(*args: Any, **kwargs: Any) -> str:
            if filename not in modules:
                module = await env.from_string(sources[filename]).make_module_async()
                modules[filename] = {
                    key: value for key, value in vars(module).items() if isinstance(value, Macro)
                }
            result = modules[filename][name](*args, **kwargs)
            # Jinja annotates Macro.__call__ as str, but async environments
            # return an awaitable. Narrow at runtime rather than ignoring types.
            if isawaitable(result):
                return cast(str, await result)
            return result

        return invoke

    for name in definitions:
        if name in env.globals:
            raise TemplateRuntimeError(f"Project macro shadows a template global: {name}")
    for name, definition in definitions.items():
        env.globals[name] = bind_macro(definition.filename, name)
