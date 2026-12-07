"""Selective compilation keeps unrelated build state and publishes only its graph."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from colin.api.compile import compile_project
from colin.exceptions import CyclicDependencyError, MultipleCompilationErrors
from colin.models import CacheEntry


@pytest.fixture
def selection_project(tmp_path: Path) -> Path:
    (tmp_path / "colin.toml").write_text('[project]\nname="selection"\n')
    models = tmp_path / "models"
    models.mkdir()
    (models / "_private.md").write_text("private")
    (models / "common.md").write_text("shared")
    (models / "selected.md").write_text(
        '{{ ref("common.md").content }} {{ ref("_private.md").content }}'
    )
    (models / "unrelated").mkdir()
    (models / "unrelated" / "other.md").write_text("unrelated")
    return tmp_path


def _manifest(project: Path) -> dict:
    return json.loads((project / ".colin" / "manifest.json").read_text())


async def test_compiles_and_publishes_only_selected_dependency_graph(
    selection_project: Path,
) -> None:
    project = selection_project
    (project / "models" / "unrelated" / "other.md").write_text("{{ 1 / 0 }}")
    result = await compile_project(project, select=["selected.md"])
    assert {doc.uri for doc in result.compiled} == {
        "project://selected.md",
        "project://common.md",
        "project://_private.md",
    }
    assert (project / "output" / "selected.md").read_text() == "shared private"
    assert (project / "output" / "common.md").exists()
    assert not (project / "output" / "_private.md").exists()
    assert not (project / "output" / "unrelated" / "other.md").exists()
    assert not (await compile_project(project, select=["selected.md"])).compiled


async def test_partial_run_keeps_unrelated_metadata_artifact_and_provider_cache(
    selection_project: Path,
) -> None:
    project = selection_project
    await compile_project(project)
    manifest_path = project / ".colin" / "manifest.json"
    before = _manifest(project)
    before["cache"]["unrelated-key"] = CacheEntry(
        cache_key="unrelated-key", output='"keep"'
    ).model_dump(mode="json")
    manifest_path.write_text(json.dumps(before))
    cached = project / ".colin" / "compiled" / "unrelated" / "other.md"
    artifact = (cached.read_bytes(), cached.stat().st_mtime_ns)
    # Even a removed source outside the selected graph is left for a later full run.
    (project / "models" / "unrelated" / "other.md").unlink()
    await compile_project(project, select=["selected.md"])
    after = _manifest(project)
    assert (
        after["documents"]["project://unrelated/other.md"]
        == before["documents"]["project://unrelated/other.md"]
    )
    assert after["cache"]["unrelated-key"] == before["cache"]["unrelated-key"]
    assert (cached.read_bytes(), cached.stat().st_mtime_ns) == artifact
    assert (project / "output" / "unrelated" / "other.md").exists()


@pytest.mark.parametrize("clean", [False, True])
async def test_cleaning_controls_only_published_files_not_build_cache(
    selection_project: Path, clean: bool
) -> None:
    project = selection_project
    await compile_project(project)
    await compile_project(project, select=["selected.md"], clean_output=clean)
    assert (project / "output" / "unrelated" / "other.md").exists() is not clean
    assert (project / ".colin" / "compiled" / "unrelated" / "other.md").exists()
    assert "project://unrelated/other.md" in _manifest(project)["documents"]
    ownership = json.loads((project / "output" / ".colin-manifest.json").read_text())
    assert ("unrelated/other.md" in ownership["files"]) is not clean


async def test_cleanup_respects_other_project_ownership_and_outside_paths(
    selection_project: Path,
) -> None:
    project = selection_project
    await compile_project(project)
    output = project / "output"
    foreign = output / "foreign"
    foreign.mkdir()
    (foreign / "keep.md").write_text("other project's file")
    (foreign / ".colin-manifest.json").write_text(
        json.dumps({"project_config": "/other/colin.toml", "files": {"keep.md": "hash"}})
    )
    outside = project / "outside.txt"
    outside.write_text("never delete")
    manifest_path = output / ".colin-manifest.json"
    ownership = json.loads(manifest_path.read_text())
    ownership["files"]["../outside.txt"] = "hash"
    ownership["files"]["foreign/keep.md"] = "old parent ownership"
    manifest_path.write_text(json.dumps(ownership))
    await compile_project(project, select=["common.md"], clean_output=True)
    assert outside.read_text() == "never delete"
    assert (foreign / "keep.md").read_text() == "other project's file"
    assert (foreign / ".colin-manifest.json").exists()


@pytest.mark.parametrize("selector", ["missing.md", "../outside.md", "/absolute.md", "*.md"])
async def test_invalid_selection_preserves_previous_publication(
    selection_project: Path, selector: str
) -> None:
    project = selection_project
    await compile_project(project)
    before = (project / ".colin" / "manifest.json").read_bytes()
    with pytest.raises(ValueError, match="Unknown selected model"):
        await compile_project(project, select=[selector], clean_output=True)
    assert (project / ".colin" / "manifest.json").read_bytes() == before
    assert (project / "output" / "selected.md").exists()
    assert (project / "output" / "unrelated" / "other.md").exists()


async def test_failed_compilation_does_not_clean_old_outputs(selection_project: Path) -> None:
    project = selection_project
    await compile_project(project)
    (project / "models" / "selected.md").write_text("{{ 1 / 0 }}")
    with pytest.raises(MultipleCompilationErrors):
        await compile_project(project, select=["selected.md"], clean_output=True)
    assert (project / "output" / "unrelated" / "other.md").exists()
    assert (project / "output" / "selected.md").read_text() == "shared private"


async def test_explicit_depends_on_and_output_name_refs_are_included(
    selection_project: Path,
) -> None:
    project = selection_project
    models = project / "models"
    (models / "json-source.md").write_text(
        '---\ncolin:\n  output:\n    format: json\n---\n{"x": 1}'
    )
    (models / "selected.md").write_text(
        '---\ncolin:\n  depends_on: [common.md]\n---\n{{ ref("json-source.json").content }}'
    )
    result = await compile_project(project, select=["project://selected.md", "common.md"])
    assert result.selected_uris == {
        "project://selected.md",
        "project://json-source.md",
        "project://common.md",
    }
    assert (project / "output" / "json-source.json").exists()


async def test_unrelated_cycle_is_not_compiled_but_selected_cycle_fails(
    selection_project: Path,
) -> None:
    project = selection_project
    (project / "models" / "cycle.md").write_text('{{ ref("cycle.md").content }}')
    await compile_project(project, select=["selected.md"])
    with pytest.raises(CyclicDependencyError):
        await compile_project(project, select=["cycle.md"])


async def test_forced_selection_refreshes_its_llm_calls_and_keeps_unrelated_state(
    selection_project: Path, mock_agent: MagicMock
) -> None:
    project = selection_project
    (project / "colin.toml").write_text(
        '[project]\nname="selection"\n[[providers.llm]]\nmodel="test-model"\n'
    )
    (project / "models" / "selected.md").write_text(
        '{{ colin.llm.extract("selected", "summary") }}'
    )
    (project / "models" / "unrelated" / "other.md").write_text(
        '{{ colin.llm.extract("unrelated", "summary") }}'
    )
    await compile_project(project)
    before = _manifest(project)
    mock_agent.return_value.run.reset_mock()
    await compile_project(project, select=["selected.md"], force=True)
    assert mock_agent.return_value.run.call_count == 1
    after = _manifest(project)
    assert (
        after["documents"]["project://unrelated/other.md"]
        == before["documents"]["project://unrelated/other.md"]
    )
    assert set(before["cache"]) <= set(after["cache"])


async def test_selected_file_outputs_are_published_and_unselected_ones_only_leave_output(
    selection_project: Path,
) -> None:
    project = selection_project
    (project / "models" / "_private.md").write_text(
        'private{% file "public-helper.txt" publish=true %}helper{% endfile %}'
    )
    (project / "models" / "unrelated" / "other.md").write_text(
        '{% file "assets/other.txt" %}other{% endfile %}'
    )
    await compile_project(project)
    await compile_project(project, select=["selected.md"], clean_output=True)
    assert (project / "output" / "public-helper.txt").read_text() == "helper"
    assert not (project / "output" / "_private.md").exists()
    assert not (project / "output" / "assets" / "other.txt").exists()
    assert (project / ".colin" / "compiled" / "assets" / "other.txt").exists()
