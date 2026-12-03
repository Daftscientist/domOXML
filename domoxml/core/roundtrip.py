"""Shared helpers for compiling reverse HTML back into a presentation."""

from __future__ import annotations

import base64
import mimetypes

from domoxml.deck import Deck, Render
from domoxml.spec import Png, Pptx
from domoxml.types import HtmlPresentation


def inline_assets(html: HtmlPresentation) -> HtmlPresentation:
    """Replace reverse-output asset paths with data URLs for an in-memory browser render."""
    css = html.css
    slides: list[str] = [slide.html for slide in html.slides]
    for asset in html.assets:
        mime = mimetypes.guess_type(asset.path)[0] or "application/octet-stream"
        encoded = base64.b64encode(asset.data).decode("ascii")
        data_url: str = f"data:{mime};base64,{encoded}"
        references: tuple[str, str] = (f"../{asset.path}", asset.path)
        for reference in references:
            css = css.replace(reference, data_url)
            slides = [source.replace(reference, data_url) for source in slides]
    return html.model_copy(
        update={
            "css": css,
            "slides": tuple(
                slide.model_copy(update={"html": source})
                for slide, source in zip(html.slides, slides, strict=True)
            ),
            "assets": (),
        }
    )


def render_html_roundtrip(html: HtmlPresentation) -> Render:
    """Compile every reverse HTML slide back to browser PNG and editable PPTX outputs."""
    return Deck.from_html(html).render(Png(), Pptx())
