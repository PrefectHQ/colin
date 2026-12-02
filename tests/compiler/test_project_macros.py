"""Public rendering and incremental-build behavior for project macro libraries."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from jinja2 import TemplateRuntimeError

from colin.api.project import ProjectConfig
from colin.compiler.engine import CompileEngine
from colin.compiler.renderer import TemplateRenderer
from colin.providers.file import FileProvider
from colin.providers.llm import LLMProvider
from colin.providers.manager import ProviderManager
from colin.providers.storage.file import FileStorage


@pytest.fixture
def project(tmp_path: Path) -> ProjectConfig:
    (tmp_path / "models").mkdir()
    (tmp_path / "macros").mkdir()
    return ProjectConfig(
        name="macro-test",
        project_root=tmp_path,
        model_path=tmp_path / "models",
        output_path=tmp_path / "output",
        manifest_path=tmp_path / ".colin" / "manifest.json",
    )


@pytest.fixture
def renderer() -> TemplateRenderer:
    providers = ProviderManager()
    providers.register(LLMProvider())
    providers.register(FileProvider())
    return TemplateRenderer(providers)


async def test_macro_available_without_import(
    project: ProjectConfig, renderer: TemplateRenderer
) -> None:
    (project.project_root / "macros" / "greet.md").write_text(
        "{% macro greet(name, suffix='!') %}Hello {{ name }}{{ suffix }}{% endmacro %}"
    )
    result = await renderer.render("{{ greet(name='Ada') }}", config=project)
    assert result.content == "Hello Ada!"


async def test_macros_can_call_other_files(
    project: ProjectConfig, renderer: TemplateRenderer
) -> None:
    (project.project_root / "macros" / "a.md").write_text(
        "{% macro greeting() %}{{ person() }}{% endmacro %}"
    )
    (project.project_root / "macros" / "z.md").write_text("{% macro person() %}Ada{% endmacro %}")
    result = await renderer.render("{{ greeting() }} / {{ person() }}", config=project)
    assert result.content == "Ada / Ada"


async def test_macro_uses_async_provider_and_tracks_ref(
    project: ProjectConfig, renderer: TemplateRenderer
) -> None:
    evidence = project.project_root / "evidence.txt"
    evidence.write_text("verified source")
    (project.project_root / "macros" / "source.md").write_text(
        "{% macro source(path) %}{{ colin.file.get(path).content }}{% endmacro %}"
    )
    result = await renderer.render("{{ source(" + repr(str(evidence)) + ") }}", config=project)
    assert result.content == "verified source"
    assert any(
        ref.provider == "file" and ref.args.get("path") == str(evidence) for ref in result.refs
    )


async def test_standalone_rendering_has_no_project_macros(renderer: TemplateRenderer) -> None:
    result = await renderer.render("{{ greeting is defined }}")
    assert result.content == "False"


async def test_missing_macro_directory(project: ProjectConfig, renderer: TemplateRenderer) -> None:
    (project.project_root / "macros").rmdir()
    result = await renderer.render("plain template", config=project)
    assert result.content == "plain template"


async def test_only_public_top_level_markdown_macros_exported(
    project: ProjectConfig, renderer: TemplateRenderer
) -> None:
    directory = project.project_root / "macros"
    (directory / "ignored.txt").write_text("{% macro ignored() %}no{% endmacro %}")
    (directory / "nested").mkdir()
    (directory / "nested" / "hidden.md").write_text("{% macro hidden() %}no{% endmacro %}")
    (directory / "public.md").write_text(
        "{% macro _helper() %}yes{% endmacro %}{% macro public() %}{{ _helper() }}{% endmacro %}"
    )
    result = await renderer.render(
        "{{ public() }} {{ ignored is defined }} {{ hidden is defined }} {{ _helper is defined }}",
        config=project,
    )
    assert result.content == "yes False False False"


async def test_macro_scope_does_not_leak_between_projects(
    project: ProjectConfig, renderer: TemplateRenderer, tmp_path: Path
) -> None:
    (project.project_root / "macros" / "greet.md").write_text(
        "{% macro greeting() %}one{% endmacro %}"
    )
    assert (await renderer.render("{{ greeting() }}", config=project)).content == "one"
    other = project.model_copy(update={"project_root": tmp_path / "other"})
    assert (await renderer.render("{{ greeting is defined }}", config=other)).content == "False"


@pytest.mark.parametrize("name", ["ref", "output", "colin", "vars", "range"])
async def test_macro_cannot_replace_template_globals(
    project: ProjectConfig, renderer: TemplateRenderer, name: str
) -> None:
    (project.project_root / "macros" / "bad.md").write_text(
        "{% macro " + name + "() %}collision{% endmacro %}"
    )
    with pytest.raises(TemplateRuntimeError, match="shadows a template global"):
        await renderer.render("plain", config=project)


@pytest.mark.parametrize("same_file", [False, True])
async def test_duplicate_macro_names_are_an_error(
    project: ProjectConfig, renderer: TemplateRenderer, same_file: bool
) -> None:
    definition = "{% macro duplicate() %}ambiguous{% endmacro %}"
    if same_file:
        (project.project_root / "macros" / "a.md").write_text(definition * 2)
    else:
        for filename in ["a.md", "b.md"]:
            (project.project_root / "macros" / filename).write_text(definition)
    with pytest.raises(TemplateRuntimeError, match="Duplicate project macro: duplicate"):
        await renderer.render("plain", config=project)


@pytest.mark.parametrize("policy", ["auto", "always"])
async def test_macro_edit_invalidates_cached_models(project: ProjectConfig, policy: str) -> None:
    macro = project.project_root / "macros" / "greet.md"
    macro.write_text("{% macro greeting() %}before{% endmacro %}")
    (project.model_path / "greet.md").write_text(
        "---\ncolin:\n  cache:\n    policy: " + policy + "\n---\n{{ greeting() }}"
    )
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    first = await engine.compile_all()
    macro.write_text("{% macro greeting() %}after{% endmacro %}")
    second = await engine.compile_all()
    assert first[0].output.strip() == "before"
    assert second[0].output.strip() == "after"
    assert first[0].source_hash != second[0].source_hash
    assert (project.output_path / "greet.md").read_text().strip() == "after"


async def test_adding_and_removing_macro_file_invalidates_cache(project: ProjectConfig) -> None:
    (project.model_path / "greet.md").write_text(
        "{{ greeting() if greeting is defined else 'missing' }}"
    )
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    assert (await engine.compile_all())[0].output == "missing"
    macro = project.project_root / "macros" / "greet.md"
    macro.write_text("{% macro greeting() %}present{% endmacro %}")
    assert (await engine.compile_all())[0].output == "present"
    macro.unlink()
    assert (await engine.compile_all())[0].output == "missing"


async def test_static_refs_inside_called_macro_order_upstream_first(project: ProjectConfig) -> None:
    (project.project_root / "macros" / "source.md").write_text(
        "{% macro source() %}{{ ref('z-base.md').content }}{% endmacro %}"
    )
    (project.model_path / "z-base.md").write_text("upstream content")
    (project.model_path / "a-consumer.md").write_text("{{ source() }}")
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    result = await engine.compile_all()
    consumer = next(doc for doc in result if doc.uri == "project://a-consumer.md")
    assert consumer.output == "upstream content"
    assert any(ref.provider == "project" for ref in consumer.refs)


async def test_private_helpers_keep_file_scope_and_reference_order(project: ProjectConfig) -> None:
    directory = project.project_root / "macros"
    for filename, name, reference in [
        ("a.md", "first", "y-base.md"),
        ("b.md", "second", "z-base.md"),
    ]:
        (directory / filename).write_text(
            "{% macro _source() %}{{ ref('" + reference + "').content }}{% endmacro %}"
            "{% macro " + name + "() %}{{ _source() }}{% endmacro %}"
        )
    (project.model_path / "y-base.md").write_text("one")
    (project.model_path / "z-base.md").write_text("two")
    (project.model_path / "a-consumer.md").write_text("{{ first() }} {{ second() }}")
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    result = await engine.compile_all()
    consumer = next(doc for doc in result if doc.uri == "project://a-consumer.md")
    assert consumer.output == "one two"


async def test_macro_llm_block_uses_calling_document_context(
    project: ProjectConfig, renderer: TemplateRenderer, mock_agent: MagicMock
) -> None:
    (project.project_root / "macros" / "summary.md").write_text(
        "{% macro summary() %}{% llm %}Summarize synthetic content{% endllm %}{% endmacro %}"
    )
    result = await renderer.render("{{ summary() }}", config=project)
    assert "[TEST LLM RESPONSE]" in result.content
    assert len(result.llm_calls) == 1


async def test_macro_edits_leave_template_disabled_source_hash_unchanged(
    project: ProjectConfig,
) -> None:
    macro = project.project_root / "macros" / "greet.md"
    macro.write_text("{% macro greet() %}one{% endmacro %}")
    (project.model_path / "plain.md").write_text(
        "---\ncolin:\n  template: false\n---\n{{ greet() }}"
    )
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    first = await engine.compile_all()
    original_hash = first[0].source_hash
    macro.write_text("{% macro greet() %}two{% endmacro %}")
    second = await engine.compile_all()
    assert second == []
    assert first[0].output == "{{ greet() }}"
    metadata = engine.manifest.get_document("project://plain.md")
    assert metadata is not None
    assert metadata.source_hash == original_hash
    assert (project.output_path / "plain.md").read_text() == "{{ greet() }}"


async def test_macro_library_is_not_a_model_when_model_path_is_project_root(
    project: ProjectConfig,
) -> None:
    project = project.model_copy(update={"model_path": project.project_root})
    (project.project_root / "macros" / "greet.md").write_text(
        "{% macro greeting() %}hello{% endmacro %}"
    )
    (project.project_root / "main.md").write_text("{{ greeting() }}")
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    result = await engine.compile_all()
    assert [doc.uri for doc in result] == ["project://main.md"]
    assert result[0].output == "hello"
    assert not (project.output_path / "macros").exists()


async def test_model_local_macro_keeps_its_reference_scope(project: ProjectConfig) -> None:
    (project.project_root / "macros" / "greet.md").write_text(
        "{% macro greeting() %}{{ ref('missing.md').content }}{% endmacro %}"
    )
    (project.model_path / "main.md").write_text(
        "{% macro greeting() %}local{% endmacro %}{{ greeting() }}"
    )
    engine = CompileEngine(project, FileStorage(base_path=project.build_path / "compiled"))
    result = await engine.compile_all()
    assert result[0].output == "local"
