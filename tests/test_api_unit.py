"""The public API: output kinds, the error tree, the snapshot seam, and a warm renderer."""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
from types import TracebackType
from typing import Self

import pytest

from domoxml import (
    RECORDER_JS,
    SNAPSHOT_JS,
    Animate,
    Chart,
    ChartError,
    Deck,
    Diagnostic,
    DomoxmlError,
    Effect,
    InvalidPackageError,
    OutputKind,
    Pptx,
    Report,
    Slide,
    SlideSelectionError,
    TextMerge,
    dump_slide_ir,
    load_slide_ir,
)
from domoxml.core.ir.model import Box, Rgba, ShapeNode, SlideIR, SolidFill
from domoxml.core.render.browser import RenderedSlide
from domoxml.diagnostics import classify_output
from domoxml.renderer import Renderer
from domoxml.slides.pptx import build_pptx
from domoxml.snapshot import SNAPSHOT_SCHEMA_VERSION, Capabilities, Snapshot, downgrade_plan
from domoxml.types import CoverageItem, Editability, Representation, SourceRetention


def _native(element: str, *, kind: str = "") -> CoverageItem:
    return CoverageItem(
        element=element,
        representation=Representation.NATIVE,
        editability=Editability.SEMANTIC,
        output_kind=kind,
    )


def test_output_kinds_separate_native_charts_from_other_native_items() -> None:
    rows = (
        _native("<h1> “Title”"),
        _native("<div>"),
        _native("<table>", kind="native-table"),
        _native("<div>#revenue", kind="native-chart"),
        _native("<img>"),
        CoverageItem(
            element="<svg>",
            representation=Representation.DECOMPOSED,
            editability=Editability.COMPONENTS,
            output_count=2,
            reason="SVG drawn as editable shapes",
            output_kind="svg-vector",
        ),
        CoverageItem(
            element="<canvas>",
            representation=Representation.RASTERIZED,
            editability=Editability.NONE,
            raster_area_emu2=10,
            reason="no native mapping",
        ),
        CoverageItem(
            element="<iframe>",
            representation=Representation.FAILED,
            editability=Editability.NONE,
            source_retention=SourceRetention.LOST,
            output_count=0,
            reason="dropped",
        ),
    )
    kinds = [classify_output(item) for item in rows]
    assert kinds == [
        OutputKind.NATIVE_TEXT,
        OutputKind.NATIVE_SHAPE,
        OutputKind.NATIVE_TABLE,
        OutputKind.NATIVE_CHART,
        OutputKind.NATIVE_PICTURE,
        OutputKind.SVG_VECTOR,
        OutputKind.RASTERISED,
        OutputKind.DROPPED,
    ]
    report = Report.from_slides([("pricing", SlideIR(width=1, height=1, contents=()), rows)])
    charts = report.where(output="native-chart")
    assert [item.output for item in charts] == [OutputKind.NATIVE_CHART]
    assert report.count_output(OutputKind.NATIVE_TEXT) == 1
    assert "native-chart" in str(report)
    diagnostic = Diagnostic("backend-capability", 20, "skipped", output=OutputKind.RASTERISED)  # type: ignore[arg-type]
    assert diagnostic.output is OutputKind.RASTERISED


def test_error_tree_keeps_the_builtin_bases() -> None:
    chart = ChartError("too many series", field="series")
    assert isinstance(chart, DomoxmlError)
    assert isinstance(chart, ValueError)
    assert chart.field == "series"
    missing = SlideSelectionError("missing", slides=["nope"])
    assert isinstance(missing, IndexError)
    assert missing.slides == ("nope",)
    with pytest.raises(ChartError) as raised:
        Chart.column("revenue", categories=["Q"], series={"A": [1], "B": [1, 2]})
    assert raised.value.field == "series"
    with pytest.raises(InvalidPackageError):
        Deck.open(b"not a pptx")


def test_snapshot_and_slide_ir_round_trip_as_json() -> None:
    slide = SlideIR(
        width=100,
        height=50,
        contents=(
            ShapeNode(
                box=Box(x=0, y=0, width=10, height=10),
                fill=SolidFill(color=Rgba(r=1, g=2, b=3)),
            ),
        ),
    )
    payload = dump_slide_ir(slide)
    encoded = json.dumps(payload)
    assert json.loads(encoded)["schema_version"] == 1
    assert load_slide_ir(json.loads(encoded)).width == 100

    shot = Snapshot(width=8, height=4, scale=2.0, png=b"\x89PNG")
    wire = json.dumps(shot.model_dump(mode="json"))
    restored = Snapshot.model_validate_json(wire)
    assert restored.schema_version == SNAPSHOT_SCHEMA_VERSION
    assert restored.to_rendered().png == b"\x89PNG"
    assert restored.to_rendered().width == 8


def test_planner_downgrades_missing_backend_capabilities() -> None:
    capabilities = Capabilities(
        js=False,
        canvas_recording=False,
        isolated_raster=False,
        backdrop_blur=False,
        full_slide_png=False,
    )
    rasters, backdrops, take_png, diagnostics = downgrade_plan(
        frozenset({3}),
        frozenset({4}),
        capabilities=capabilities,
        want_png=True,
    )
    assert rasters == frozenset()
    assert backdrops == frozenset()
    assert take_png is False
    assert diagnostics
    assert {item.code for item in diagnostics} == {"backend-capability"}
    assert any(item.output is OutputKind.RASTERISED for item in diagnostics)
    assert any(item.output is OutputKind.DROPPED for item in diagnostics)


def test_capture_scripts_are_public_and_verbatim() -> None:
    assert "getBoundingClientRect" in SNAPSHOT_JS
    assert "CanvasRenderingContext2D" in RECORDER_JS
    assert "data-domoxml-node-id" in SNAPSHOT_JS
    for authoring in (
        "data-chart",
        "data-animate",
        "data-notes",
        "data-transition",
        "data-domoxml-text-body",
        "data-domoxml-slide-fallback",
    ):
        assert authoring not in SNAPSHOT_JS


def test_open_round_trip_reuses_the_ir_and_does_not_launch_a_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Boom:
        def __init__(self, **kwargs: object) -> None:
            raise AssertionError(f"browser started: {kwargs}")

    monkeypatch.setattr("domoxml.renderer.BrowserSession", _Boom)
    slide = SlideIR(
        width=12_192_000,
        height=6_858_000,
        contents=(
            ShapeNode(
                box=Box(x=0, y=0, width=100, height=100),
                fill=SolidFill(color=Rgba(r=10, g=20, b=30)),
            ),
        ),
        notes="Original",
    )
    deck = Deck.open(build_pptx([slide], faces=[]))
    opened = deck[0]
    assert isinstance(opened, Slide)
    assert opened.origin == "pptx"
    assert opened.dirty is False
    opened.notes = (opened.notes or "") + "\nFollow up"
    result = deck.render(Pptx())
    assert result.pptx is not None
    from domoxml.slides.read import read_pptx_result

    assert read_pptx_result(result.pptx).slides[0].notes == "Original\nFollow up"


def test_an_open_renderer_is_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    starts: list[int] = []

    class _Fake:
        def __init__(self, **kwargs: object) -> None:
            _ = kwargs
            starts.append(1)

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            tb: TracebackType | None,
        ) -> None:
            return None

        async def render(self, html: str, **kwargs: object) -> RenderedSlide:
            _ = html
            return RenderedSlide(
                png=b"\x89PNG",
                width=int(kwargs["width"]),  # type: ignore[arg-type]
                height=int(kwargs["height"]),  # type: ignore[arg-type]
                nodes=(),
            )

    monkeypatch.setattr("domoxml.renderer.BrowserSession", _Fake)
    deck = Deck(Slide("<p>a</p>"))
    with Renderer() as renderer:
        deck.render(Pptx(), renderer=renderer)
        deck.render(Pptx(), renderer=renderer)
    assert starts == [1]


def test_named_font_weights_are_not_parsed_as_integers() -> None:
    from domoxml.spec import _weight

    assert _weight("bold") == 700
    assert _weight("normal") == 400
    assert _weight("450") == 450


def test_text_box_override_writes_a_class_not_an_attribute() -> None:
    from domoxml.deck import _inject_text_boxes

    html = _inject_text_boxes('<div id="box">Hi</div>', {"#box": TextMerge.ALWAYS})
    assert 'class="domoxml-text-body"' in html
    assert "data-domoxml-text-body" not in html
    assert "\\" not in html


def test_a_default_click_animation_waits_for_a_click() -> None:
    from domoxml.deck import _merge_animations

    slide = Slide(
        "<p id='title'></p>",
        animations=(Animate("title", Effect.FADE_IN), Animate("next", Effect.FADE_IN)),
    )
    animations = _merge_animations(SlideIR(width=1, height=1, contents=()), slide)
    assert [animation.step for animation in animations] == [1, 2]


def test_infinite_animations_are_not_finished() -> None:
    from domoxml.core.render.browser import FINISH_ANIMATIONS_JS

    assert "Number.isFinite(end)" in FINISH_ANIMATIONS_JS
    assert "animation.pause()" in FINISH_ANIMATIONS_JS


def test_opening_html_inlines_bundle_assets() -> None:
    from domoxml.types import HtmlAsset, HtmlPresentation, HtmlSlide

    bundle = HtmlPresentation(
        slides=(HtmlSlide(html='<img src="../assets/logo.png">', width_px=1280, height_px=720),),
        css="",
        assets=(HtmlAsset(path="assets/logo.png", data=b"png-bytes"),),
    )
    deck = Deck.from_html(bundle)
    slide = deck[0]
    assert isinstance(slide, Slide)
    assert "../assets/logo.png" not in slide.html
    assert "base64" in slide.html


def test_cached_html_follows_slide_removal_and_note_edits() -> None:
    slide = SlideIR(
        width=12_192_000,
        height=6_858_000,
        contents=(
            ShapeNode(
                box=Box(x=0, y=0, width=100, height=100),
                fill=SolidFill(color=Rgba(r=10, g=20, b=30)),
            ),
        ),
        notes="Keep",
    )
    deck = Deck.open(build_pptx([slide, slide], faces=[]))
    assert len(deck.to_html().slides) == 2
    deck.slides.remove(1)
    assert len(deck.to_html().slides) == 1
    opened = deck[0]
    assert isinstance(opened, Slide)
    opened.notes = "Rewritten"
    assert "Rewritten" in deck.to_html().slides[0].html


def test_captured_web_fonts_are_passed_to_font_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    def resolve(slides: object, **kwargs: object) -> tuple[list[object], list[object]]:
        _ = slides
        seen["captured_fonts"] = kwargs.get("captured_fonts")
        return [], []

    class _Fake:
        def __init__(self, **kwargs: object) -> None:
            _ = kwargs

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            tb: TracebackType | None,
        ) -> None:
            return None

        async def render(self, html: str, **kwargs: object) -> RenderedSlide:
            _ = html, kwargs
            return RenderedSlide(
                width=1280,
                height=720,
                nodes=(),
                resources={"https://fonts.example/face.ttf": b"font-bytes"},
            )

    monkeypatch.setattr("domoxml.renderer.BrowserSession", _Fake)
    monkeypatch.setattr("domoxml.deck.resolve_faces", resolve)
    deck = Deck(Slide("<p>Hi</p>"))
    with Renderer() as renderer:
        deck.render(Pptx(), renderer=renderer)
    captured = seen["captured_fonts"]
    assert isinstance(captured, dict)
    assert b"font-bytes" in captured.values()


def test_snapshot_round_trips_a_raster_and_a_backdrop_and_rejects_a_bad_schema() -> None:
    from domoxml.core.render.browser import RenderedBackdrop, RenderedRaster
    from domoxml.errors import ValidationError

    raster = RenderedRaster(png=b"\x89PNG-raster", x=1, y=2, width=3, height=4)
    backdrop = RenderedBackdrop(blurred=raster, sharp=b"\x89PNG-sharp")
    shot = Snapshot(
        width=10,
        height=8,
        rasters={1: raster},
        backdrops={2: backdrop},
    )
    wire = shot.model_dump(mode="json")
    restored = Snapshot.model_validate(wire)
    assert restored.rasters[1].png == b"\x89PNG-raster"
    assert restored.backdrops[2].blurred.png == b"\x89PNG-raster"
    assert restored.backdrops[2].sharp == b"\x89PNG-sharp"
    wire["schema_version"] = 99
    rejected = Snapshot.model_validate(wire)
    with pytest.raises(ValidationError, match="schema"):
        rejected.to_rendered()


def test_missing_playwright_is_a_backend_unavailable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import sys

    from domoxml.errors import BackendUnavailableError
    from domoxml.renderer import Chromium

    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.async_api", None)

    async def start() -> None:
        await Chromium().start()

    with pytest.raises(BackendUnavailableError, match="Playwright is not installed") as raised:
        asyncio.run(start())
    assert raised.value.hint == "Run: playwright install chromium"


def test_legacy_authoring_attributes_warn_and_are_not_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Fake:
        def __init__(self, **kwargs: object) -> None:
            _ = kwargs

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            tb: TracebackType | None,
        ) -> None:
            return None

        async def render(self, html: str, **kwargs: object) -> RenderedSlide:
            _ = html, kwargs
            return RenderedSlide(width=1280, height=720, nodes=())

    monkeypatch.setattr("domoxml.renderer.BrowserSession", _Fake)
    deck = Deck(
        Slide(
            "<div id=chart data-notes='secret' data-chart='{}' data-animate='fade'></div>",
        )
    )
    with Renderer() as renderer:
        result = deck.render(Pptx(), renderer=renderer)
    notes = [item for item in result.diagnostics if item.code == "legacy-attribute"]
    assert {item.element for item in notes} == {"data-notes", "data-chart", "data-animate"}
    assert any("Slide(notes=" in item.message for item in notes)
    assert any("Chart(" in item.message for item in notes)
    assert any("Animate(" in item.message for item in notes)
    assert result.irs[0].notes is None

    quiet = Deck(Slide("<div data-domoxml-notes='kept' data-domoxml-transition='fade'></div>"))
    with Renderer() as renderer:
        again = quiet.render(Pptx(), renderer=renderer)
    assert not any(item.code == "legacy-attribute" for item in again.diagnostics)


def test_unquoted_element_ids_count_as_present() -> None:
    from domoxml.deck import _element_present

    assert _element_present("<div id=revenue>", "#revenue")
    assert _element_present('<div id="revenue">', "revenue")
    assert not _element_present("<div id=other>", "#revenue")


def test_renderer_concurrency_limits_overlapping_captures() -> None:
    import asyncio

    from domoxml.renderer import AsyncRenderer
    from domoxml.snapshot import Capabilities

    current = 0
    peak = 0

    class _Slow:
        dpr = 1.0

        def __init__(self) -> None:
            self._session = object()

        @property
        def capabilities(self) -> Capabilities:
            return Capabilities(
                js=True,
                canvas_recording=True,
                isolated_raster=True,
                backdrop_blur=True,
                full_slide_png=True,
            )

        async def start(self) -> None:
            return None

        async def stop(self) -> None:
            return None

        async def capture(self, page: object) -> Snapshot:
            nonlocal current, peak
            _ = page
            current += 1
            peak = max(peak, current)
            await asyncio.sleep(0.05)
            current -= 1
            return Snapshot(width=8, height=4)

    async def run() -> int:
        renderer = AsyncRenderer(_Slow(), concurrency=1)
        async with renderer:
            deck = Deck(Slide("<p>a</p>"), Slide("<p>b</p>"), Slide("<p>c</p>"))
            await deck.arender_with(renderer, Pptx())
        return peak

    assert asyncio.run(run()) == 1


def test_shared_renderer_registers_atexit_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import domoxml.renderer as renderer_module

    registered: list[object] = []
    monkeypatch.setattr(renderer_module.atexit, "register", registered.append)

    class _Quiet:
        def __init__(self) -> None:
            self.is_open = False

        def __enter__(self) -> _Quiet:
            self.is_open = True
            return self

        def close(self) -> None:
            self.is_open = False

    monkeypatch.setattr(renderer_module, "Renderer", _Quiet)
    renderer_module._shared = None
    renderer_module._shared_registered = False
    renderer_module.shared_renderer()
    renderer_module.reset_shared_renderer()
    renderer_module.shared_renderer()
    renderer_module.reset_shared_renderer()
    assert len(registered) == 1


def test_from_html_rejects_an_escaping_symlink_and_an_oversized_asset(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    bundle = root / "deck"
    (bundle / "slides").mkdir(parents=True)
    (bundle / "slides" / "slide-01.html").write_text(
        "<div class='domoxml-slide' style='width:1280px;height:720px'></div>",
        encoding="utf-8",
    )
    assets = bundle / "assets"
    assets.mkdir()
    outside = root / "secret.bin"
    outside.write_bytes(b"secret")
    (assets / "secret.bin").symlink_to(outside)
    with pytest.raises(InvalidPackageError, match="escapes"):
        Deck.from_html(bundle)

    (assets / "secret.bin").unlink()
    (assets / "big.bin").write_bytes(b"x" * 64)
    with pytest.raises(InvalidPackageError, match="limit"):
        Deck.from_html(bundle, max_asset_bytes=32)
