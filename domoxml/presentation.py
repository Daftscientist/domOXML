"""PPTX bytes to normalised HTML. Rendering lives on :class:`domoxml.deck.Deck`."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from domoxml.core.html import serialize_canvas
from domoxml.slides import read_pptx_result
from domoxml.types import HtmlPresentation


def pptx_to_html(
    source: bytes | Path, *, fallback_pngs: Sequence[bytes] | None = None
) -> HtmlPresentation:
    """Read PPTX bytes or a path into deterministic per-slide HTML/CSS."""
    pptx = source.read_bytes() if isinstance(source, Path) else source
    result = read_pptx_result(pptx, fallback_pngs=fallback_pngs)
    return serialize_canvas(
        list(result.slides),
        warnings=result.warnings,
        preserved=result.preserved,
        embedded_fonts=result.embedded_fonts,
        coverage=result.coverage,
    )
