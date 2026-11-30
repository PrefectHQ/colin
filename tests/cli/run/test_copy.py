"""Tests for copying published outputs after compilation."""

from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock
from xml.etree.ElementTree import fromstring

import pyperclip
import pytest

from colin.cli._clipboard import copy_outputs
from colin.models import DocumentMeta, FileOutputMeta, Manifest
from tests.cli.conftest import strip_ansi


@pytest.mark.parametrize("quiet", [False, True])
@pytest.mark.parametrize("ephemeral", [False, True])
def test_run_copy_includes_all_published_outputs(
    test_project: Path,
    output_dir: Path,
    mock_agent,
    cli: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    quiet: bool,
    ephemeral: bool,
) -> None:
    copied = Mock()
    monkeypatch.setattr(pyperclip, "copy", copied)
    # An unrelated file must not leak into the clipboard with --no-clean.
    (output_dir / "stale.txt").write_text("not a compilation output", encoding="utf-8")
    args = ["run", "--copy", "--output", str(output_dir), "--no-clean"]
    if quiet:
        args.append("--quiet")
    if ephemeral:
        args.append("--ephemeral")

    cli(*args)
    root = fromstring(copied.call_args.args[0])
    assert root.tag == "documents"
    documents = {doc.attrib["path"]: doc.text for doc in root}
    assert set(documents) == {"greeting.md", "summary.md", "welcome.md"}
    for path, content in documents.items():
        assert content == (output_dir / path).read_text(encoding="utf-8")


def test_run_copy_includes_cached_outputs(
    test_project: Path,
    mock_agent,
    cli: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli("run", "--quiet")
    copied = Mock()
    monkeypatch.setattr(pyperclip, "copy", copied)
    cli("run", "--copy", "--quiet")

    documents = fromstring(copied.call_args.args[0]).findall("document")
    assert {doc.attrib["path"] for doc in documents} == {
        "greeting.md", "summary.md", "welcome.md"
    }


def test_copy_respects_file_publication_and_xml_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = Manifest()
    manifest.documents["project://private.md"] = DocumentMeta(
        uri="project://private.md",
        source_hash="source",
        output_path="private.md",
        is_published=False,
        file_outputs={
            "private-file.md": FileOutputMeta(),
            'context/a&"b.md': FileOutputMeta(publish=True),
        },
    )
    manifest.documents["project://public.md"] = DocumentMeta(
        uri="project://public.md",
        source_hash="source",
        output_path="public.md",
        file_outputs={
            "private-extra.md": FileOutputMeta(publish=False),
            "inherited.md": FileOutputMeta(),
        },
    )
    (tmp_path / "context").mkdir()
    content = "é <xml> & data\n"
    for path in ['context/a&"b.md', "public.md", "inherited.md"]:
        (tmp_path / path).write_text(content, encoding="utf-8")
    copied = Mock()
    monkeypatch.setattr(pyperclip, "copy", copied)

    assert copy_outputs(manifest, tmp_path) == 3
    documents = fromstring(copied.call_args.args[0]).findall("document")
    assert [doc.attrib["path"] for doc in documents] == [
        'context/a&"b.md', "inherited.md", "public.md"
    ]
    assert all(doc.text == content for doc in documents)


def test_copy_without_published_outputs_preserves_clipboard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied = Mock()
    monkeypatch.setattr(pyperclip, "copy", copied)
    with pytest.raises(ValueError, match="No published outputs"):
        copy_outputs(Manifest(), tmp_path)
    copied.assert_not_called()


def test_run_copy_reports_unavailable_clipboard(
    test_project: Path,
    mock_agent,
    cli: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        pyperclip, "copy", Mock(side_effect=pyperclip.PyperclipException("not available"))
    )
    with pytest.raises(SystemExit) as exc:
        cli("run", "--copy", "--quiet")
    assert exc.value.code == 1
    assert "clipboard" in strip_ansi(capsys.readouterr().err)
    assert (test_project / "output" / "greeting.md").exists()


def test_run_without_copy_does_not_access_clipboard(
    test_project: Path,
    mock_agent,
    cli: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copied = Mock(side_effect=AssertionError("clipboard must not be used"))
    monkeypatch.setattr(pyperclip, "copy", copied)
    cli("run", "--quiet")
    copied.assert_not_called()


def test_failed_compilation_does_not_change_clipboard(
    test_project: Path,
    mock_agent,
    cli: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (test_project / "models" / "broken.md").write_text("{% if %}", encoding="utf-8")
    copied = Mock()
    monkeypatch.setattr(pyperclip, "copy", copied)
    with pytest.raises(SystemExit) as exc:
        cli("run", "--copy", "--quiet")
    assert exc.value.code == 1
    copied.assert_not_called()
