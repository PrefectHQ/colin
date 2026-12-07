"""The real CLI accepts repeatable selectors in quiet and progress modes."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def simple_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "colin.toml").write_text('[project]\nname="cli-selection"\n')
    models = tmp_path / "models"
    models.mkdir()
    (models / "chosen.md").write_text("chosen")
    (models / "second.md").write_text("second")
    (models / "other.md").write_text("other")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("additive", [False, True])
def test_select_flags_publish_union_and_control_cleanup(
    simple_selection: Path,
    cli: Callable[..., None],
    quiet: bool,
    additive: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli("run", "--quiet")
    capsys.readouterr()
    args = ["run", "-s", "chosen.md", "--select", "second.md", "--no-banner"]
    if quiet:
        args.append("--quiet")
    if additive:
        args.append("--no-clean")
    cli(*args)
    output = simple_selection / "output"
    assert (output / "chosen.md").exists()
    assert (output / "second.md").exists()
    assert (output / "other.md").exists() is additive
    assert (simple_selection / ".colin" / "compiled" / "other.md").exists()
    assert "other.md" not in capsys.readouterr().out
    manifest = json.loads((simple_selection / ".colin" / "manifest.json").read_text())
    assert "project://other.md" in manifest["documents"]


def test_ephemeral_selection_preserves_persistent_state(
    simple_selection: Path,
    cli: Callable[..., None],
) -> None:
    cli("run", "--quiet")
    path = simple_selection / ".colin" / "manifest.json"
    before = path.read_bytes()
    cli("run", "-s", "chosen.md", "--quiet", "--ephemeral")
    assert path.read_bytes() == before
    assert (simple_selection / "output" / "other.md").exists()
