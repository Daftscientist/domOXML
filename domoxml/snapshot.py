"""The capture seam between a browser and the rest of domOXML.

``Backend.capture(PageSpec)`` returns a :class:`Snapshot`. Both the snapshot and the
slide IR are JSON documents with a ``schema_version``, so a page can capture in
JavaScript and hand the result to Python running under Pyodide. Nothing in this module
imports Playwright.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from domoxml.core.ir.model import SlideIR
from domoxml.core.render.browser import (
    RenderedBackdrop,
    RenderedNode,
    RenderedRaster,
    RenderedSlide,
)
from domoxml.diagnostics import Diagnostic, Level, OutputKind
from domoxml.errors import ValidationError

SNAPSHOT_SCHEMA_VERSION: int = 1
"""The snapshot contract this package reads and writes."""

IR_SCHEMA_VERSION: int = 1
"""The slide-IR JSON contract. Bytes are base64, matching the IR models."""


class Capabilities:
    """What a snapshot backend can do.

    A missing capability is a planner downgrade plus a ``backend-capability`` diagnostic,
    not a crash. ``full_slide_png`` is the page screenshot. ``isolated_raster`` is a
    per-element fallback. ``backdrop_blur`` is the filter and backdrop-filter pass.
    """

    __slots__ = (
        "backdrop_blur",
        "canvas_recording",
        "full_slide_png",
        "isolated_raster",
        "js",
    )

    def __init__(
        self,
        *,
        js: bool,
        canvas_recording: bool,
        isolated_raster: bool,
        backdrop_blur: bool,
        full_slide_png: bool,
    ) -> None:
        self.js = js
        self.canvas_recording = canvas_recording
        self.isolated_raster = isolated_raster
        self.backdrop_blur = backdrop_blur
        self.full_slide_png = full_slide_png


class PageSpec(BaseModel):
    """One page a backend should capture. JSON in, so a host page can build it."""

    model_config = ConfigDict(frozen=True)

    html: str
    width: int
    height: int
    capture_png: bool = False
    scale: float | None = None
    schema_version: int = SNAPSHOT_SCHEMA_VERSION


class Snapshot(BaseModel):
    """A versioned capture. ``model_dump(mode='json')`` is the wire form."""

    model_config = ConfigDict(frozen=True, ser_json_bytes="base64", val_json_bytes="base64")

    schema_version: int = SNAPSHOT_SCHEMA_VERSION
    width: int
    height: int
    scale: float = 1.0
    nodes: tuple[RenderedNode, ...] = ()
    png: bytes | None = None
    resources: dict[str, bytes] = Field(default_factory=dict)
    rasters: dict[int, RenderedRaster] = Field(default_factory=dict[int, RenderedRaster])
    backdrops: dict[int, RenderedBackdrop] = Field(default_factory=dict[int, RenderedBackdrop])
    # Plain records so the snapshot stays a JSON document. The deck turns them into Diagnostic.
    notices: tuple[tuple[str, str, str], ...] = ()

    def to_rendered(self) -> RenderedSlide:
        """The extractor's input. The schema version is not part of that model."""
        if self.schema_version != SNAPSHOT_SCHEMA_VERSION:
            raise ValidationError(
                f"snapshot schema {self.schema_version} is not supported "
                f"(this build reads {SNAPSHOT_SCHEMA_VERSION})"
            )
        return RenderedSlide(
            png=self.png,
            width=self.width,
            height=self.height,
            scale=self.scale,
            nodes=self.nodes,
            resources=self.resources,
            rasters=self.rasters,
            backdrops=self.backdrops,
        )

    @classmethod
    def from_rendered(cls, rendered: RenderedSlide) -> Snapshot:
        return cls(
            schema_version=SNAPSHOT_SCHEMA_VERSION,
            width=rendered.width,
            height=rendered.height,
            scale=rendered.scale,
            nodes=rendered.nodes,
            png=rendered.png,
            resources=rendered.resources,
            rasters=rendered.rasters,
            backdrops=rendered.backdrops,
        )


def dump_slide_ir(slide: SlideIR) -> dict[str, Any]:
    """JSON-ready slide IR, wrapped with :data:`IR_SCHEMA_VERSION`."""
    return {"schema_version": IR_SCHEMA_VERSION, "slide": slide.model_dump(mode="json")}


def load_slide_ir(payload: dict[str, Any]) -> SlideIR:
    """Read a document produced by :func:`dump_slide_ir`."""
    version = payload.get("schema_version")
    if version != IR_SCHEMA_VERSION:
        raise ValidationError(
            f"slide IR schema {version!r} is not supported (this build reads {IR_SCHEMA_VERSION})"
        )
    slide = payload.get("slide")
    if not isinstance(slide, dict):
        raise ValidationError("slide IR JSON is missing the 'slide' object")
    return SlideIR.model_validate(slide)


def downgrade_plan(
    rasters: frozenset[int],
    backdrops: frozenset[int],
    *,
    capabilities: Capabilities,
    want_png: bool,
) -> tuple[frozenset[int], frozenset[int], bool, tuple[Diagnostic, ...]]:
    """Drop capture work the backend cannot do, and say so.

    The returned PNG flag is false when a full-slide screenshot was asked for and the
    backend has no ``full_slide_png``. Raster and backdrop sets are empty when those
    capabilities are off, even if the planner asked for them.
    """
    notices: list[Diagnostic] = []
    take_png = want_png
    if want_png and not capabilities.full_slide_png:
        take_png = False
        notices.append(
            _capability(
                "full-slide PNG",
                "this backend cannot take a full-slide PNG; the screenshot was skipped",
            )
        )
    kept_rasters: frozenset[int] = rasters
    if rasters and not capabilities.isolated_raster:
        kept_rasters = frozenset()
        notices.append(
            _capability(
                "isolated raster",
                "this backend cannot capture isolated element rasters; fallbacks were skipped",
            )
        )
    kept_backdrops: frozenset[int] = backdrops
    if backdrops and not capabilities.backdrop_blur:
        kept_backdrops = frozenset()
        notices.append(
            _capability(
                "backdrop blur",
                "this backend cannot capture filter or backdrop blur; those layers were skipped",
            )
        )
    if not capabilities.js:
        notices.append(
            _capability(
                "javascript",
                "this backend does not run JavaScript; canvas and script-drawn content stay blank",
            )
        )
    return kept_rasters, kept_backdrops, take_png, tuple(notices)


def _capability(name: str, message: str) -> Diagnostic:
    return Diagnostic(
        "backend-capability",
        Level.WARNING,
        message,
        element=name,
        output=OutputKind.RASTERISED if name != "javascript" else OutputKind.DROPPED,
    )
