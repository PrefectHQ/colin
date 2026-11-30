"""Copy published compilation outputs to the system clipboard."""

from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

import pyperclip

from colin.models import Manifest


def copy_outputs(manifest: Manifest, output_dir: Path) -> int:
    """Copy all published outputs, including cached files, as one XML document."""
    paths: set[str] = set()
    for doc in manifest.documents.values():
        if doc.is_published and doc.output_path is not None:
            paths.add(doc.output_path)
        for path, meta in doc.file_outputs.items():
            if meta.publish if meta.publish is not None else doc.is_published:
                paths.add(path)

    if not paths:
        raise ValueError("No published outputs to copy.")

    root = Element("documents")
    root.text = "\n"
    for path in sorted(paths):
        document = SubElement(root, "document", path=path)
        document.text = (output_dir / path).read_text(encoding="utf-8")
        document.tail = "\n"

    try:
        pyperclip.copy(tostring(root, encoding="unicode"))
    except (pyperclip.PyperclipException, OSError) as exc:
        raise ValueError(
            "Could not copy outputs to the clipboard. Ensure a system clipboard is available "
            "(on Linux, install xclip or xsel). Compiled files remain in the output directory."
        ) from exc

    return len(paths)
