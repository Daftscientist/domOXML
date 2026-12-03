"""A deck of HTML slides and the render pipeline that turns it into PPTX, PNG, and HTML."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Literal, Self

from domoxml.core.chart_author import ChartSpec, SeriesSpec, chart_part_xml
from domoxml.core.chart_svg import chart_to_svg
from domoxml.core.fonts import FontFace as EmbedFace
from domoxml.core.fonts import resolve_faces
from domoxml.core.html import serialize_canvas
from domoxml.core.ir.extract import extract_slide
from domoxml.core.ir.model import Animation, PictureFill, PreservedNode, SlideIR, SlideTransition
from domoxml.core.render.browser import RenderedNode, RenderedSlide
from domoxml.core.render.page import compose_page
from domoxml.core.units import EMU_PER_INCH, pixels
from domoxml.diagnostics import (
    Diagnostic,
    Level,
    OutputKind,
    Report,
    diagnostic_from_warning,
)
from domoxml.errors import (
    CaptureError,
    ChartError,
    ConversionError,
    EmitError,
    InvalidPackageError,
    SlideSelectionError,
    ValidationError,
)
from domoxml.presentation import pptx_to_html
from domoxml.renderer import AsyncRenderer, Renderer, png_scale, shared_renderer
from domoxml.slides.pptx import build_pptx
from domoxml.spec import (
    DIRECTION_TO_IR,
    IR_TO_DIRECTION,
    Animate,
    AssetSource,
    Chart,
    Effect,
    FontRegistry,
    Html,
    Inches,
    Meta,
    Needs,
    Png,
    Pptx,
    Series,
    Size,
    Target,
    TextMerge,
    Theme,
    Transition,
    TransitionKind,
    coerce_target,
    effect_ir,
)
from domoxml.types import (
    ConversionWarning,
    CoverageItem,
    CoverageReport,
    CustomSize,
    HtmlAsset,
    HtmlPresentation,
    SlideSize,
)
from domoxml.types import Theme as LegacyTheme

type SlideKey = int | str
type SlideSelector = Sequence[SlideKey] | slice | None
type LevelSpec = Level | str | bool

_MAX_ASSET_BYTES = 32 * 1024 * 1024
_MAX_ASSET_TOTAL = 256 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Timings:
    """Seconds spent in each stage of a render."""

    capture_s: float = 0.0
    extract_s: float = 0.0
    emit_s: float = 0.0


@dataclass(slots=True)
class Slide:
    """One slide. ``html`` is a fragment or a full document of ordinary HTML and CSS.

    Notes, transitions, charts, click order, and raster fallbacks are fields here, not
    attributes in the HTML.
    """

    html: str
    id: str | None = None
    css: str | None = None
    size: Size | Inches | SlideSize | CustomSize | None = None
    notes: str | None = None
    transition: Transition | None = None
    rasterize: bool = False
    charts: tuple[Chart, ...] = ()
    animations: tuple[Animate, ...] = ()
    text_boxes: dict[str, TextMerge] = field(default_factory=lambda: dict[str, TextMerge]())
    _origin: Literal["html", "pptx"] = field(default="html", repr=False)
    _dirty: bool = field(default=True, repr=False)
    _ir: SlideIR | None = field(default=None, repr=False)
    _html_baseline: str | None = field(default=None, repr=False)

    def __setattr__(self, name: str, value: object) -> None:
        structural = {"html", "css", "size", "charts", "animations", "rasterize", "text_boxes"}
        if name in structural and getattr(self, "_origin", "html") == "pptx":
            baseline = getattr(self, "_html_baseline", None)
            if not (name == "html" and value == baseline):
                object.__setattr__(self, "_dirty", True)
        object.__setattr__(self, name, value)

    @property
    def origin(self) -> Literal["html", "pptx"]:
        """Where the slide came from."""
        return self._origin

    @property
    def dirty(self) -> bool:
        """True when the slide must be captured again. Notes and transitions do not set this."""
        return self._dirty

    def stored_ir(self) -> SlideIR | None:
        """The IR kept for an untouched PPTX slide, if this slide has one."""
        return self._ir


class SlideList(list[Slide]):
    """The deck's slides, in order, with move, insert, and remove by index or id."""

    def move(self, key: SlideKey, *, to: int) -> None:
        slide = _pop(self, key)
        self.insert(to, slide)

    def insert(self, index: int, slide: Slide | str) -> None:  # type: ignore[override]
        super().insert(index, slide if isinstance(slide, Slide) else Slide(html=slide))

    def remove(self, key: SlideKey) -> None:  # type: ignore[override]
        _pop(self, key)


def _pop(slides: list[Slide], key: SlideKey) -> Slide:
    if isinstance(key, int):
        try:
            return slides.pop(key)
        except IndexError as exc:
            raise SlideSelectionError(f"slide indices out of range: [{key}]", slides=[key]) from exc
    for index, slide in enumerate(slides):
        if slide.id == key:
            return slides.pop(index)
    raise SlideSelectionError(f"unknown slide id {key!r}", slides=[key])


class Deck:
    """Slides, theme, and fonts, rendered together.

    A string is accepted wherever a :class:`Slide` is, so ``Deck("<h1>Hi</h1>")`` works.
    ``save`` picks the format from the file suffix.
    """

    def __init__(
        self,
        *slides: Slide | str,
        theme: Theme | LegacyTheme | None = None,
        size: Size | Inches | SlideSize | CustomSize = Size.WIDE_16_9,
        css: str | None = None,
        fonts: FontRegistry | None = None,
        assets: AssetSource | Path | None = None,
        meta: Meta | None = None,
    ) -> None:
        self.theme: Theme | LegacyTheme = theme or Theme()
        self.size: Size | Inches | SlideSize | CustomSize = size
        self.css = css
        self.fonts = fonts if fonts is not None else FontRegistry()
        if isinstance(assets, AssetSource) or assets is None:
            self.assets = assets
        else:
            self.assets = AssetSource(assets)
        self.meta = meta or Meta()
        self.slides = SlideList()
        self._stored_html: HtmlPresentation | None = None
        self._html_key: tuple[object, ...] | None = None
        self._stored_faces: list[EmbedFace] = []
        for slide in slides:
            self.add(slide)

    def add(self, slide: Slide | str, /, **options: object) -> Slide:
        """Append a slide and return it."""
        made = _slide_from(slide, options)
        self._assign_id(made)
        self.slides.append(made)
        return made

    def __iadd__(self, slide: Slide | str) -> Self:
        self.add(slide)
        return self

    def __getitem__(self, key: SlideKey | slice) -> Slide | list[Slide]:
        if isinstance(key, slice):
            return list(self.slides)[key]
        if isinstance(key, int):
            try:
                return self.slides[key]
            except IndexError as exc:
                raise SlideSelectionError(
                    f"slide indices out of range: [{key}]", slides=[key]
                ) from exc
        for slide in self.slides:
            if slide.id == key:
                return slide
        raise SlideSelectionError(f"unknown slide id {key!r}", slides=[key])

    def __len__(self) -> int:
        return len(self.slides)

    def __iter__(self) -> Iterator[Slide]:
        return iter(self.slides)

    @classmethod
    def open(
        cls,
        source: Path | str | bytes | IO[bytes],
        *,
        previews: Sequence[bytes] | None = None,
    ) -> Deck:
        """Read a PPTX into a deck without launching a browser.

        Slides you do not edit keep their IR and are re-emitted from it. ``previews`` is
        one full-slide PNG per source slide, used when a source object has no native form.
        """
        data = _bytes(source)
        from domoxml.slides.read import read_pptx_result

        try:
            result = read_pptx_result(data, fallback_pngs=previews)
        except ValueError as exc:
            raise InvalidPackageError(str(exc)) from exc
        html = pptx_to_html(data, fallback_pngs=previews)
        if not result.slides:
            return cls()
        width_in = result.slides[0].width / EMU_PER_INCH
        height_in = result.slides[0].height / EMU_PER_INCH
        deck = cls(size=_match_size(width_in, height_in))
        deck._stored_html = html
        deck._stored_faces = [
            EmbedFace(
                family=face.family,
                bold=face.slot in {"bold", "boldItalic"},
                italic=face.slot in {"italic", "boldItalic"},
                data=face.data,
            )
            for face in result.embedded_fonts
        ]
        for index, (slide_ir, fragment) in enumerate(zip(result.slides, html.slides, strict=True)):
            slide = Slide(
                html=fragment.html,
                id=f"slide-{index + 1}",
                notes=slide_ir.notes,
                transition=_transition_from_ir(slide_ir.transition),
                charts=tuple(_charts_from_ir(slide_ir)),
                animations=tuple(_animations_from_ir(slide_ir)),
            )
            object.__setattr__(slide, "_origin", "pptx")
            object.__setattr__(slide, "_dirty", False)
            object.__setattr__(slide, "_ir", slide_ir)
            object.__setattr__(slide, "_html_baseline", fragment.html)
            deck.slides.append(slide)
        deck._html_key = deck.html_cache_key()
        return deck

    @classmethod
    def from_html(
        cls,
        source: Path | str | HtmlPresentation,
        *,
        max_asset_bytes: int = _MAX_ASSET_BYTES,
        max_asset_total: int = _MAX_ASSET_TOTAL,
    ) -> Deck:
        """Read a bundle written by :meth:`to_html` or :meth:`HtmlPresentation.save`.

        A directory bundle rejects a symlink that resolves outside the bundle. Each
        asset must be at most ``max_asset_bytes`` (default 32 MiB) and the assets
        together at most ``max_asset_total`` (default 256 MiB).
        """
        bundle = (
            source
            if isinstance(source, HtmlPresentation)
            else _read_html_dir(
                Path(source),
                max_asset_bytes=max_asset_bytes,
                max_asset_total=max_asset_total,
            )
        )
        _limit_assets(bundle.assets, max_file=max_asset_bytes, max_total=max_asset_total)
        from domoxml.core.roundtrip import inline_assets

        bundle = inline_assets(bundle)
        if not bundle.slides:
            return cls()
        first = bundle.slides[0]
        deck = cls(
            size=Size.inches(first.width_px / 96, first.height_px / 96),
            css=bundle.css or None,
        )
        for index, fragment in enumerate(bundle.slides):
            notes, transition = _notes_and_transition(fragment.html)
            slide = Slide(
                html=fragment.html,
                id=f"slide-{index + 1}",
                size=Size.inches(fragment.width_px / 96, fragment.height_px / 96),
                notes=notes,
                transition=transition,
            )
            deck.slides.append(slide)
        deck._stored_html = bundle
        deck._html_key = deck.html_cache_key()
        return deck

    def html_cache_key(self) -> tuple[object, ...]:
        """Identity of the slides whose normalised HTML can be reused without rebuilding."""
        rows: list[tuple[object, ...]] = []
        for slide in self.slides:
            transition = slide.transition
            spec = None
            if transition is not None:
                spec = (transition.kind.value, transition.duration, transition.direction)
            rows.append((slide.id, slide.notes, spec, slide.dirty))
        return tuple(rows)

    def to_html(self) -> HtmlPresentation:
        """Normalised HTML. Uses the stored IR when the deck is still the opened one."""
        if (
            self._stored_html is not None
            and self._html_key == self.html_cache_key()
            and all(not slide.dirty for slide in self.slides)
        ):
            return self._stored_html
        return self.render(Html()).html or HtmlPresentation(slides=(), css="")

    def render(
        self,
        *targets: Target | str,
        slides: SlideSelector = None,
        renderer: Renderer | None = None,
        strict: LevelSpec = False,
        on_diagnostic: Callable[[Diagnostic], None] | None = None,
    ) -> Render:
        """Render once. One-off calls reuse the process-wide browser."""
        selected = _select(self, slides)
        chosen_targets = tuple(coerce_target(target) for target in targets) or (Pptx(),)
        if _can_skip_browser(selected, chosen_targets):
            return _emit_stored(self, selected, chosen_targets, strict, on_diagnostic)
        own, chosen = _renderer_for(self, targets, renderer)
        try:
            if own:
                chosen.__enter__()
            result = chosen.render(
                self,
                *chosen_targets,
                slides=slides,
                strict=strict,
                on_diagnostic=on_diagnostic,
            )
        finally:
            if own:
                chosen.close()
        assert isinstance(result, Render)
        return result

    async def arender(
        self,
        *targets: Target | str,
        slides: SlideSelector = None,
        renderer: AsyncRenderer | Renderer | None = None,
        strict: LevelSpec = False,
        on_diagnostic: Callable[[Diagnostic], None] | None = None,
    ) -> Render:
        """:meth:`render` for a running event loop."""
        if isinstance(renderer, Renderer):
            result = renderer.render(
                self,
                *targets,
                slides=slides,
                strict=strict,
                on_diagnostic=on_diagnostic,
            )
            assert isinstance(result, Render)
            return result
        if renderer is None:
            async with AsyncRenderer() as opened:
                return await self.arender_with(
                    opened,
                    *targets,
                    slides=slides,
                    strict=strict,
                    on_diagnostic=on_diagnostic,
                )
        return await self.arender_with(
            renderer,
            *targets,
            slides=slides,
            strict=strict,
            on_diagnostic=on_diagnostic,
        )

    def stream(
        self,
        *targets: Target | str,
        slides: SlideSelector = None,
        renderer: Renderer | None = None,
    ) -> Iterator[SlideRender]:
        own, chosen = _renderer_for(self, targets, renderer)
        try:
            if own:
                chosen.__enter__()
            yield from chosen.stream(self, *targets, slides=slides)  # type: ignore[misc]
        finally:
            if own:
                chosen.close()

    async def astream(
        self,
        *targets: Target | str,
        slides: SlideSelector = None,
        renderer: AsyncRenderer | None = None,
    ) -> AsyncIterator[SlideRender]:
        if renderer is None:
            async with AsyncRenderer() as opened:
                async for shot in self.astream_with(opened, *targets, slides=slides):
                    yield shot
            return
        async for shot in self.astream_with(renderer, *targets, slides=slides):
            yield shot

    def save(
        self,
        path: Path | str,
        *targets: Target | str,
        slides: SlideSelector = None,
        renderer: Renderer | None = None,
        strict: LevelSpec = False,
        on_diagnostic: Callable[[Diagnostic], None] | None = None,
    ) -> Render:
        """Render once and write. The suffix selects the format when no targets are passed."""
        destination = Path(path)
        chosen = tuple(targets) if targets else _targets_for(destination)
        result = self.render(
            *chosen,
            slides=slides,
            renderer=renderer,
            strict=strict,
            on_diagnostic=on_diagnostic,
        )
        _write_result(destination, result, chosen)
        return result

    async def arender_with(
        self,
        renderer: AsyncRenderer,
        *targets: Target | str,
        slides: SlideSelector = None,
        strict: LevelSpec = False,
        on_diagnostic: Callable[[Diagnostic], None] | None = None,
    ) -> Render:
        started = time.perf_counter()
        chosen_targets = tuple(coerce_target(target) for target in targets) or (Pptx(),)
        selected = _select(self, slides)
        if not selected:
            report = Report()
            return Render(
                pptx=None,
                pngs=(),
                html=None,
                report=report,
                diagnostics=(),
                timings=Timings(),
                warnings=(),
                irs=(),
                faces=[],
            )
        renderer.require_open()
        scale = png_scale(chosen_targets, renderer.backend)
        need_pixels = any(target.needs is Needs.PIXELS for target in chosen_targets) or any(
            slide.rasterize for slide in selected
        )
        capture_started = time.perf_counter()
        rendered_slots: list[object] = [None] * len(selected)
        jobs = [
            index
            for index, slide in enumerate(selected)
            if need_pixels or slide.dirty or slide.stored_ir() is None
        ]

        async def capture(index: int) -> tuple[int, object]:
            from domoxml.snapshot import PageSpec

            slide = selected[index]
            async with renderer.limit():
                try:
                    page = PageSpec(
                        html=_compose(self, slide),
                        width=pixels(slide.size or self.size)[0],
                        height=pixels(slide.size or self.size)[1],
                        capture_png=need_pixels,
                        scale=scale,
                    )
                    snapshot = await renderer.backend.capture(page)
                except Exception as exc:
                    raise CaptureError(str(exc), slide=slide.id) from exc
            return index, snapshot

        if jobs:
            import asyncio

            pairs = await asyncio.gather(*(capture(index) for index in jobs))
            for index, shot in pairs:
                rendered_slots[index] = shot
        capture_s = time.perf_counter() - capture_started
        extract_started = time.perf_counter()
        irs: list[SlideIR] = []
        coverage_rows: list[tuple[str, SlideIR, tuple[CoverageItem, ...]]] = []
        warnings: list[ConversionWarning] = []
        diagnostics: list[Diagnostic] = []
        pngs: list[bytes] = []
        captured_fonts: dict[str, bytes] = {}
        for index, slide in enumerate(selected):
            diagnostics.extend(_legacy_attribute_diagnostics(slide))
            shot = rendered_slots[index]
            if shot is None and slide.stored_ir() is not None:
                irs.append(_overlay_fields(slide))
                continue
            if shot is None:
                continue
            from domoxml.snapshot import Snapshot

            if not isinstance(shot, Snapshot):
                raise CaptureError("backend capture did not return a Snapshot", slide=slide.id)
            for code, level_name, message in shot.notices:
                diagnostics.append(
                    Diagnostic(
                        code,
                        Level[level_name],
                        message,
                        slide=slide.id,
                        output=OutputKind.RASTERISED,
                    )
                )
            rendered = _stamp_charts(shot.to_rendered(), slide.charts)
            captured_fonts.update(shot.resources)
            extracted = extract_slide(rendered)
            updated = _apply_fields(slide, extracted.slide, rendered.png)
            irs.append(updated)
            coverage_rows.append((slide.id or f"slide-{index + 1}", updated, extracted.coverage))
            warnings.extend(extracted.warnings)
            for warning in extracted.warnings:
                diagnostics.append(diagnostic_from_warning(warning, slide=slide.id))
            for chart in slide.charts:
                if chart.kind != "preserved" and not _element_present(slide.html, chart.target):
                    diagnostics.append(
                        Diagnostic(
                            "chart-target-missing",
                            Level.WARNING,
                            f"chart target {chart.target!r} does not match an element",
                            slide=slide.id,
                            element=chart.target,
                            output=OutputKind.DROPPED,
                        )
                    )
            png = getattr(shot, "png", None)
            if need_pixels and isinstance(png, bytes):
                pngs.append(png)
        # Slides served from IR still belong in the report, with the coverage stored on open.
        if self._stored_html is not None:
            for slide in selected:
                stored = slide.stored_ir()
                if stored is not None and all(row[0] != slide.id for row in coverage_rows):
                    coverage_rows.append((slide.id or "slide", stored, ()))
        extract_s = time.perf_counter() - extract_started
        emit_started = time.perf_counter()
        report = Report.from_slides(
            [(slide_id, ir, coverage) for slide_id, ir, coverage in coverage_rows]
        )
        want_pptx = any(isinstance(target, Pptx) for target in chosen_targets)
        want_html = any(isinstance(target, Html) for target in chosen_targets)
        pptx_options = next((target for target in chosen_targets if isinstance(target, Pptx)), None)
        faces: list[EmbedFace] = []
        font_warnings: list[ConversionWarning] = []
        if want_pptx or want_html:
            if all(not slide.dirty and slide.stored_ir() is not None for slide in selected):
                faces = list(self._stored_faces)
            else:
                extra = [
                    (face.family, face.weight >= 600, face.style == "italic", face.data)
                    for face in self.fonts.faces()
                ]
                faces, font_warnings = resolve_faces(
                    irs,
                    captured_fonts=captured_fonts,
                    extra_faces=extra,
                    allow_system=self.fonts.system,
                )
                warnings.extend(font_warnings)
                for warning in font_warnings:
                    diagnostics.append(diagnostic_from_warning(warning, slide=None))
        pptx_bytes: bytes | None = None
        html: HtmlPresentation | None = None
        if want_html:
            html = serialize_canvas(irs, warnings=tuple(warnings))
        if want_pptx:
            emitted = _prepare_pptx(irs, pptx_options)
            if emitted:
                pptx_bytes = build_pptx(
                    emitted, faces=faces if pptx_options is None or pptx_options.embed_fonts else []
                )
        emit_s = time.perf_counter() - emit_started
        for diagnostic in diagnostics:
            if on_diagnostic is not None:
                on_diagnostic(diagnostic)
        _enforce_strict(diagnostics, strict)
        _ = started
        return Render(
            pptx=pptx_bytes,
            pngs=tuple(pngs) if any(isinstance(target, Png) for target in chosen_targets) else (),
            html=html,
            report=report,
            diagnostics=tuple(diagnostics),
            timings=Timings(capture_s=capture_s, extract_s=extract_s, emit_s=emit_s),
            warnings=tuple(warnings),
            irs=tuple(irs),
            faces=faces,
        )

    async def astream_with(
        self,
        renderer: AsyncRenderer,
        *targets: Target | str,
        slides: SlideSelector = None,
    ) -> AsyncIterator[SlideRender]:
        result = await self.arender_with(renderer, *targets, slides=slides)
        selected = _select(self, slides)
        for index, slide in enumerate(selected):
            png = result.pngs[index] if index < len(result.pngs) else None
            yield SlideRender(slide=slide, index=index, png=png, diagnostics=result.diagnostics)

    def embedded_faces(self) -> list[EmbedFace]:
        """Font faces recovered with :meth:`open`, used when a slide is re-emitted."""
        return list(self._stored_faces)

    def _assign_id(self, slide: Slide) -> None:
        if slide.id is None:
            slide.id = f"slide-{len(self.slides) + 1}"
        if any(existing.id == slide.id for existing in self.slides):
            raise ValidationError(f"duplicate slide id {slide.id!r}")


@dataclass(frozen=True, slots=True)
class SlideRender:
    """One slide finished during :meth:`Deck.stream`."""

    slide: Slide
    index: int
    png: bytes | None
    diagnostics: tuple[Diagnostic, ...]


@dataclass(frozen=True, slots=True)
class Render:
    """Everything a render produced. IR-based targets can be emitted again without a browser."""

    pptx: bytes | None
    pngs: tuple[bytes, ...]
    html: HtmlPresentation | None
    report: Report
    diagnostics: tuple[Diagnostic, ...]
    timings: Timings
    warnings: tuple[ConversionWarning, ...]
    irs: tuple[SlideIR, ...]
    faces: list[EmbedFace]

    @property
    def coverage(self) -> CoverageReport:
        return self.report.coverage

    def emit(self, target: Target | str) -> bytes | HtmlPresentation | tuple[bytes, ...]:
        """Emit an IR-based target again. PNG is returned only when this render captured it."""
        chosen = coerce_target(target)
        if isinstance(chosen, Png):
            if not self.pngs:
                raise EmitError("PNG was not captured; pass Png() to render")
            return self.pngs
        if isinstance(chosen, Html):
            return self.html if self.html is not None else serialize_canvas(list(self.irs))
        if not self.irs:
            raise EmitError("PPTX render produced no output")
        return build_pptx(list(self.irs), faces=self.faces if chosen.embed_fonts else [])

    def save(self, directory: Path | str) -> list[Path]:
        """Write ``deck.pptx``, ``slide-NN.png``, and ``html/`` for this render."""
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        if self.pptx is not None:
            path = root / "deck.pptx"
            path.write_bytes(self.pptx)
            written.append(path)
        for index, png in enumerate(self.pngs, start=1):
            path = root / f"slide-{index:02d}.png"
            path.write_bytes(png)
            written.append(path)
        if self.html is not None:
            html_dir = root / "html"
            self.html.save(html_dir)
            written.append(html_dir)
        return written


def _slide_from(slide: Slide | str, options: dict[str, object]) -> Slide:
    if isinstance(slide, str):
        slide = Slide(html=slide)
    for name, value in options.items():
        if not hasattr(slide, name):
            raise ValidationError(f"unknown slide option {name!r}")
        setattr(slide, name, value)
    return slide


def _select(deck: Deck, slides: SlideSelector) -> list[Slide]:
    if slides is None:
        return list(deck.slides)
    if isinstance(slides, slice):
        return list(deck.slides)[slides]
    chosen: list[Slide] = []
    bad: list[SlideKey] = []
    for key in slides:
        try:
            found = deck[key]
        except SlideSelectionError:
            bad.append(key)
            continue
        if isinstance(found, Slide):
            chosen.append(found)
    if bad:
        raise SlideSelectionError(f"slide indices out of range: {bad}", slides=bad)
    return chosen


def _renderer_for(
    deck: Deck, targets: tuple[Target | str, ...], renderer: Renderer | None
) -> tuple[bool, Renderer]:
    _ = deck
    if renderer is not None:
        return (not renderer.is_open, renderer)
    coerced = tuple(coerce_target(target) for target in targets)
    scale = next(
        (target.scale for target in coerced if isinstance(target, Png) and target.scale),
        None,
    )
    if scale is not None:
        from domoxml.renderer import Chromium

        return True, Renderer(Chromium(dpr=scale))
    return False, shared_renderer()


def _compose(deck: Deck, slide: Slide) -> str:
    pieces = (deck.fonts.css(), deck.css, slide.css, _animation_css(slide))
    css_parts = [part for part in pieces if part]
    html = _apply_authoring(slide)
    if deck.assets is not None:
        html, joined = _inline_assets(html, "\n".join(css_parts), deck.assets)
        css_parts = [joined]
    width, height = pixels(slide.size or deck.size)
    return compose_page(
        html,
        css="\n".join(css_parts) or None,
        theme=deck.theme,
        width_px=width,
        height_px=height,
    )


def _apply_authoring(slide: Slide) -> str:
    html = slide.html
    for chart in slide.charts:
        if chart.kind == "preserved":
            continue
        html = _inject_chart(html, chart)
    html = _inject_text_boxes(html, slide.text_boxes)
    return html


def _inject_chart(html: str, chart: Chart) -> str:
    element_id = _element_id(chart.target)
    if element_id is None or not _element_present(html, element_id):
        return html
    spec = ChartSpec(
        kind=chart.kind,
        categories=chart.categories,
        series=tuple(
            SeriesSpec(
                name=series.name,
                values=series.values,
                color=series.color,
            )
            for series in chart.series
        ),
        title=chart.title or "",
        legend=chart.legend,
    )
    svg = chart_to_svg(chart_part_xml(spec), width_px=640, height_px=360) or ""
    pattern = re.compile(
        rf"(<(?P<tag>[A-Za-z][\w:-]*)\b(?P<attrs>[^>]*\bid=[\"']{re.escape(element_id)}[\"'][^>]*))(?P<end>/?>)"
    )
    match = pattern.search(html)
    if match is None:
        return html
    opening = f"<{match.group('tag')}{match.group('attrs')}>"
    if match.group("end") == "/>" or match.group("end") == ">":
        close = f"</{match.group('tag')}>"
        rest = html[match.end() :]
        if rest.lstrip().startswith(close):
            return html[: match.start()] + opening + svg + rest
        return html[: match.start()] + opening + svg + rest
    return html


def _chart_payload(chart: Chart) -> str:
    return json.dumps(
        {
            "type": chart.kind,
            "title": chart.title or "",
            "legend": chart.legend,
            "categories": list(chart.categories),
            "series": [
                {
                    "name": series.name,
                    "values": list(series.values),
                    **({"color": series.color} if series.color else {}),
                }
                for series in chart.series
            ],
        },
        separators=(",", ":"),
    )


def _stamp_charts(rendered: RenderedSlide, charts: Sequence[Chart]) -> RenderedSlide:
    """Attach chart specs by element id. The snapshot does not read ``data-chart``."""
    payloads: dict[str, str] = {}
    for chart in charts:
        if chart.kind == "preserved":
            continue
        element_id = _element_id(chart.target)
        if element_id is not None:
            payloads[element_id] = _chart_payload(chart)
    if not payloads:
        return rendered
    nodes: list[RenderedNode] = []
    for node in rendered.nodes:
        payload = payloads.get(node.styles.get("domoxmlElementId", ""))
        if payload is None:
            nodes.append(node)
            continue
        styles = dict(node.styles)
        styles["domoxmlChart"] = payload
        nodes.append(node.model_copy(update={"styles": styles}))
    return rendered.model_copy(update={"nodes": tuple(nodes)})


def _inject_text_boxes(html: str, boxes: Mapping[str, TextMerge]) -> str:
    for selector, mode in boxes.items():
        if mode is TextMerge.AUTO:
            continue
        class_name = "domoxml-text-body" if mode is TextMerge.ALWAYS else "domoxml-text-body-never"
        element_id = _element_id(selector)
        if element_id is None:
            continue
        html = _add_class(html, element_id, class_name)
    return html


def _add_class(html: str, element_id: str, class_name: str) -> str:
    """Add ``class_name`` to the element whose ``id`` is ``element_id``."""
    pattern = re.compile(
        rf"(<(?P<tag>[A-Za-z][\w:-]*)\b(?P<attrs>[^>]*\bid=[\"']{re.escape(element_id)}[\"'][^>]*))"
        rf"(?P<end>\s*/?>)"
    )
    match = pattern.search(html)
    if match is None:
        return html
    attrs = match.group("attrs")
    class_match = re.search(r"""\bclass=(["'])(.*?)\1""", attrs)
    if class_match is not None:
        existing = class_match.group(2).split()
        if class_name in existing:
            return html
        replacement = class_match.group(2) + " " + class_name
        attrs = attrs[: class_match.start(2)] + replacement + attrs[class_match.end(2) :]
    else:
        attrs = attrs + f' class="{class_name}"'
    return (
        html[: match.start()]
        + f"<{match.group('tag')}{attrs}{match.group('end')}"
        + html[match.end() :]
    )


_PRESET_CSS: dict[Effect, tuple[str, str]] = {
    Effect.FADE_IN: ("dx-fade-in", "from{opacity:0}to{opacity:1}"),
    Effect.FADE_OUT: ("dx-fade-out", "from{opacity:1}to{opacity:0}"),
    Effect.APPEAR: ("dx-appear", "from{opacity:0}to{opacity:1}"),
    Effect.DISAPPEAR: ("dx-disappear", "from{opacity:1}to{opacity:0}"),
    Effect.SPIN: ("dx-spin", "from{rotate:0deg}to{rotate:360deg}"),
    Effect.GROW: ("dx-grow", "from{scale:.5}to{scale:1.5}"),
}


def _resolved_steps(specs: Sequence[Animate]) -> list[int]:
    """IR click steps. An omitted step on ``click`` is the next click, not automatic."""
    steps: list[int] = []
    click_step = 0
    for spec in specs:
        if spec.step is not None:
            step = spec.step
        elif spec.trigger.value == "click":
            click_step += 1
            step = click_step
        else:
            step = click_step
        if spec.trigger.value == "click":
            click_step = max(click_step, step)
        steps.append(step)
    return steps


def _animation_css(slide: Slide) -> str:
    rules: list[str] = []
    seen: set[str] = set()
    steps = _resolved_steps(slide.animations)
    for spec, step in zip(slide.animations, steps, strict=True):
        name: str | None = None
        if spec.effect is not None:
            name, body = _PRESET_CSS[spec.effect]
            if name not in seen:
                rules.append(f"@keyframes {name}{{{body}}}")
                seen.add(name)
        elif spec.keyframes:
            name = spec.keyframes
        selector = spec.target if spec.target[:1] in "#.[" else f"#{spec.target}"
        duration = spec.duration if spec.duration is not None else 0.5
        declarations = [f"--dx-trigger:{spec.trigger.value}", f"--dx-step:{step}"]
        if name is not None:
            declarations.append(f"animation:{name} {duration}s both")
        if spec.delay is not None:
            declarations.append(f"animation-delay:{spec.delay}s")
        if spec.easing:
            declarations.append(f"animation-timing-function:{spec.easing}")
        rules.append(f"{selector}{{{';'.join(declarations)}}}")
    return "".join(rules)


def _element_id(target: str) -> str | None:
    text = target.strip()
    if text.startswith("#"):
        text = text[1:]
    if re.fullmatch(r"[A-Za-z_][\w:-]*", text):
        return text
    return None


def _element_present(html: str, target: str) -> bool:
    element_id = _element_id(target)
    if element_id is None:
        return target in html
    if re.search(rf"\bid=[\"']{re.escape(element_id)}[\"']", html):
        return True
    # HTML allows an unquoted id when the value is one token.
    return bool(re.search(rf"\bid={re.escape(element_id)}(?=[\s>/])", html))


def _inline_assets(html: str, css: str, assets: AssetSource) -> tuple[str, str]:
    def swap(url: str) -> str:
        if url.startswith(("data:", "http:", "https:", "#", "/")):
            return url
        data = assets.read(url)
        if data is None:
            return url
        mime = mimetypes.guess_type(url)[0] or "application/octet-stream"
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    def src_sub(match: re.Match[str]) -> str:
        return f"{match.group(1)}{swap(match.group(2))}{match.group(3)}"

    def url_sub(match: re.Match[str]) -> str:
        return "url(" + swap(match.group(1).strip("\"'")) + ")"

    html = re.sub(r"""(\b(?:src|href)=["'])([^"']+)(["'])""", src_sub, html)
    css = re.sub(r"""url\(([^)]+)\)""", url_sub, css)
    html = re.sub(r"""url\(([^)]+)\)""", url_sub, html)
    return html, css


def _apply_fields(slide: Slide, ir: SlideIR, png: bytes | None) -> SlideIR:
    update: dict[str, object] = {}
    if slide.notes is not None:
        update["notes"] = slide.notes
    if slide.transition is not None:
        update["transition"] = _transition_to_ir(slide.transition)
    if slide.rasterize and isinstance(png, bytes):
        update["renderer_fallback"] = PictureFill(
            data=png, ext="png", raster_role="pptx-slide-rasterized"
        )
    if slide.animations:
        update["animations"] = _merge_animations(ir, slide)
    if not update:
        return ir
    return ir.model_copy(update=update)


def _overlay_fields(slide: Slide) -> SlideIR:
    stored = slide.stored_ir()
    assert stored is not None
    return _apply_fields(slide, stored, None)


def _merge_animations(ir: SlideIR, slide: Slide) -> tuple[Animation, ...]:
    replaced = {_element_id(spec.target) or spec.target for spec in slide.animations if spec.effect}
    kept = [animation for animation in ir.animations if animation.target not in replaced]
    extra: list[Animation] = []
    steps = _resolved_steps(slide.animations)
    ordered = sorted(
        zip(slide.animations, steps, strict=True),
        key=lambda item: (
            item[1],
            {"click": 0, "with-previous": 1}.get(item[0].trigger.value, 2),
        ),
    )
    previous_duration = 0
    for spec, step in ordered:
        if spec.effect is None:
            continue
        delay_ms = 0 if spec.delay is None else round(spec.delay * 1000)
        if spec.trigger.value == "after-previous" and spec.delay is None:
            delay_ms = previous_duration
        duration_ms = 500 if spec.duration is None else max(1, round(spec.duration * 1000))
        extra.append(
            Animation(
                target=_element_id(spec.target) or spec.target,
                effect=effect_ir(spec.effect),  # type: ignore[arg-type]
                step=step,
                delay_ms=max(0, delay_ms),
                duration_ms=duration_ms,
            )
        )
        previous_duration = duration_ms
    return (*kept, *extra)


def _prepare_pptx(irs: list[SlideIR], options: Pptx | None) -> list[SlideIR]:
    if options is not None and not options.notes:
        return [slide.model_copy(update={"notes": None}) for slide in irs]
    return irs


def _transition_to_ir(transition: Transition) -> SlideTransition | None:
    if transition.kind is TransitionKind.NONE:
        return SlideTransition(type="none")
    mapped = DIRECTION_TO_IR.get(transition.direction or "", None)
    direction: str | None = mapped
    if transition.kind is TransitionKind.SPLIT:
        direction = "vert" if mapped in {"u", "d", "vert"} else "horz"
    duration = None if transition.duration is None else round(transition.duration * 1000)
    return SlideTransition(
        type=transition.kind.value,  # type: ignore[arg-type]
        duration_ms=duration,
        direction=direction,  # type: ignore[arg-type]
    )


def _transition_from_ir(transition: SlideTransition | None) -> Transition | None:
    if transition is None:
        return None
    try:
        kind = TransitionKind(transition.type)
    except ValueError:
        kind = TransitionKind.FADE
    direction = IR_TO_DIRECTION.get(transition.direction or "")
    duration = None if transition.duration_ms is None else transition.duration_ms / 1000
    if kind is TransitionKind.NONE:
        return Transition.none()
    return Transition(kind, duration, direction)  # type: ignore[arg-type]


def _charts_from_ir(ir: SlideIR) -> list[Chart]:
    charts: list[Chart] = []
    for node in ir.contents:
        if not isinstance(node, PreservedNode):
            continue
        if not any("/charts/" in part.name for part in node.payload.parts) and "c:chart" not in (
            node.payload.root_xml
        ):
            continue
        target = node.node_id or "chart"
        supported = _supported_chart(node)
        if supported is None:
            supported = Chart.preserved(target, source_xml=node.payload.root_xml)
        charts.append(supported)
    return charts


def _supported_chart(node: PreservedNode) -> Chart | None:
    part = next(
        (
            item
            for item in node.payload.parts
            if item.name.endswith(".xml") and "/charts/" in item.name
        ),
        None,
    )
    if part is None:
        return None
    try:
        xml = part.data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    kind = _chart_kind(xml)
    if kind is None:
        return None
    target = node.node_id or "chart"
    categories, series = _chart_data(xml)
    if not categories or not series:
        return Chart.preserved(target, source_xml=xml)
    try:
        if kind == "pie":
            return Chart.pie(target, dict(zip(categories, series[0][1], strict=False)))
        built = Chart(
            target=target,
            kind=kind,
            categories=tuple(categories),
            series=tuple(Series(name, tuple(values)) for name, values in series),
        )
    except ChartError:
        return Chart.preserved(target, source_xml=xml)
    return built


def _chart_kind(xml: str) -> str | None:
    if "<c:barChart" in xml and 'val="col"' in xml:
        return "column"
    if "<c:barChart" in xml:
        return "bar"
    if "<c:lineChart" in xml:
        return "line"
    if "<c:pieChart" in xml or "<c:doughnutChart" in xml:
        return "pie"
    return None


def _chart_data(xml: str) -> tuple[list[str], list[tuple[str, list[float]]]]:
    categories = re.findall(r"<c:cat>.*?<c:pt idx=\"\d+\"><c:v>(.*?)</c:v>", xml)
    if not categories:
        categories = re.findall(r"<c:cat>.*?</c:cat>", xml)
        categories = re.findall(r"<c:v>(.*?)</c:v>", " ".join(categories))
    series: list[tuple[str, list[float]]] = []
    for block in re.findall(r"<c:ser>(.*?)</c:ser>", xml, flags=re.DOTALL):
        name_match = re.search(r"<c:tx>.*?<c:v>(.*?)</c:v>", block)
        numbers = re.findall(r"<c:val>.*?<c:v>([-0-9.eE+]+)</c:v>", block)
        values = [float(value) for value in numbers]
        if not values:
            values = [
                float(value)
                for value in re.findall(r"<c:v>([-0-9.eE+]+)</c:v>", block)
                if _is_number(value)
            ]
        series.append((name_match.group(1) if name_match else f"Series {len(series) + 1}", values))
    return categories, series


def _is_number(value: str) -> bool:
    try:
        float(value)
    except ValueError:
        return False
    return True


def _animations_from_ir(ir: SlideIR) -> list[Animate]:
    from domoxml.spec import IR_TO_EFFECT, Trigger

    animations: list[Animate] = []
    for animation in ir.animations:
        effect = IR_TO_EFFECT.get(animation.effect)
        if effect is None:
            continue
        trigger = Trigger.CLICK if animation.step else Trigger.WITH_PREVIOUS
        animations.append(
            Animate(
                animation.target,
                effect,
                on=trigger,
                step=animation.step or None,
                delay=animation.delay_ms / 1000,
                duration=animation.duration_ms / 1000,
            )
        )
    return animations


def _match_size(width_in: float, height_in: float) -> Size | Inches:
    for preset in Size:
        width, height = preset.dimensions_in
        if abs(width - width_in) < 0.02 and abs(height - height_in) < 0.02:
            return preset
    return Size.inches(width_in, height_in)


def _bytes(source: Path | str | bytes | IO[bytes]) -> bytes:
    if isinstance(source, bytes):
        return source
    if isinstance(source, str | Path):
        return Path(source).read_bytes()
    return source.read()


def _notes_and_transition(html: str) -> tuple[str | None, Transition | None]:
    """Read notes and transition from the output-provenance attributes the serializer writes.

    The names are ``data-domoxml-notes`` and ``data-domoxml-transition*``. The old
    un-namespaced attributes are not applied.
    """
    notes_match = re.search(r"\bdata-domoxml-notes=\"([^\"]*)\"", html)
    notes = None
    if notes_match is not None:
        notes = notes_match.group(1).replace("&#10;", "\n").replace("&quot;", '"')
    kind_match = re.search(r"\bdata-domoxml-transition=\"([^\"]+)\"", html)
    if kind_match is None:
        return notes, None
    try:
        kind = TransitionKind(kind_match.group(1))
    except ValueError:
        return notes, Transition.fade()
    duration_match = re.search(r"\bdata-domoxml-transition-duration=\"(\d+)\"", html)
    direction_match = re.search(r"\bdata-domoxml-transition-direction=\"([^\"]+)\"", html)
    duration = int(duration_match.group(1)) / 1000 if duration_match else None
    direction = IR_TO_DIRECTION.get(direction_match.group(1), None) if direction_match else None
    if kind is TransitionKind.NONE:
        return notes, Transition.none()
    return notes, Transition(kind, duration, direction)  # type: ignore[arg-type]


_LEGACY_ATTRIBUTES: tuple[tuple[str, str, str], ...] = (
    (
        r"(?<![\w-])data-chart\s*=",
        "data-chart",
        "pass Chart(...) on the slide; data-chart is ignored",
    ),
    (
        r"(?<![\w-])data-animate(?:-[\w-]*)?\s*=",
        "data-animate",
        "use CSS @keyframes with --dx-step, or Animate(...); data-animate is ignored",
    ),
    (
        r"(?<![\w-])data-notes\s*=",
        "data-notes",
        "pass Slide(notes=...); data-notes is ignored",
    ),
    (
        r"(?<![\w-])data-transition(?:-[\w-]*)?\s*=",
        "data-transition",
        "pass Slide(transition=...); data-transition is ignored",
    ),
)


def _legacy_attribute_diagnostics(slide: Slide) -> list[Diagnostic]:
    """Warn when source HTML still uses the old un-namespaced authoring attributes."""
    found: list[Diagnostic] = []
    for pattern, name, replacement in _LEGACY_ATTRIBUTES:
        if re.search(pattern, slide.html) is None:
            continue
        found.append(
            Diagnostic(
                "legacy-attribute",
                Level.WARNING,
                f"{name} is not applied; {replacement}",
                slide=slide.id,
                element=name,
                output=OutputKind.DROPPED,
            )
        )
    return found


def _limit_assets(assets: Sequence[HtmlAsset], *, max_file: int, max_total: int) -> None:
    total = 0
    for asset in assets:
        data = getattr(asset, "data", b"")
        size = len(data) if isinstance(data, bytes | bytearray) else 0
        label = str(getattr(asset, "path", "asset"))
        if size > max_file:
            raise InvalidPackageError(f"asset {label} is {size} bytes; the limit is {max_file}")
        total += size
        if total > max_total:
            raise InvalidPackageError(f"bundle assets are {total} bytes; the limit is {max_total}")


def _read_bundle_assets(directory: Path, *, max_file: int, max_total: int) -> list[HtmlAsset]:
    root = directory.resolve()
    asset_root = directory / "assets"
    if not asset_root.is_dir():
        return []
    assets: list[HtmlAsset] = []
    total = 0
    seen: set[Path] = set()

    def add(display: Path, source: Path) -> None:
        nonlocal total
        size = source.stat().st_size
        label = str(display.relative_to(directory))
        if size > max_file:
            raise InvalidPackageError(f"asset {label} is {size} bytes; the limit is {max_file}")
        total += size
        if total > max_total:
            raise InvalidPackageError(f"bundle assets are {total} bytes; the limit is {max_total}")
        assets.append(HtmlAsset(path=label, data=source.read_bytes()))

    def walk(directory: Path) -> None:
        try:
            resolved = directory.resolve(strict=True)
        except OSError as exc:
            raise InvalidPackageError(f"asset path cannot be resolved: {directory}") from exc
        if resolved in seen:
            return
        if not resolved.is_relative_to(root):
            raise InvalidPackageError(f"asset symlink escapes the bundle: {directory}")
        seen.add(resolved)
        for child in sorted(directory.iterdir()):
            if child.is_symlink() or child.is_dir():
                try:
                    target = child.resolve(strict=True)
                except OSError as exc:
                    raise InvalidPackageError(f"asset symlink cannot be resolved: {child}") from exc
                if not target.is_relative_to(root):
                    raise InvalidPackageError(f"asset symlink escapes the bundle: {child}")
                if target.is_dir():
                    walk(child)
                    continue
                if target.is_file():
                    add(child, target)
                continue
            if child.is_file():
                add(child, child)

    walk(asset_root)
    return assets


def _read_html_dir(
    directory: Path, *, max_asset_bytes: int, max_asset_total: int
) -> HtmlPresentation:
    from domoxml.types import HtmlSlide

    slides_dir = directory / "slides"
    if not slides_dir.is_dir():
        raise InvalidPackageError(f"HTML bundle has no slides directory: {directory}")
    fragments: list[HtmlSlide] = []
    css_parts: list[str] = []
    for path in sorted(slides_dir.glob("slide-*.html")):
        text = path.read_text(encoding="utf-8")
        body = re.search(r"<body[^>]*>(.*)</body>", text, flags=re.DOTALL)
        html = body.group(1) if body else text
        style = re.search(r"<style>(.*)</style>", text, flags=re.DOTALL)
        if style and style.group(1) not in css_parts:
            css_parts.append(style.group(1))
        width, height = 1280, 720
        size_match = re.search(r"width:(\d+)px;height:(\d+)px", html)
        if size_match:
            width, height = int(size_match.group(1)), int(size_match.group(2))
        fragments.append(HtmlSlide(html=html, width_px=width, height_px=height))
    assets = _read_bundle_assets(directory, max_file=max_asset_bytes, max_total=max_asset_total)
    return HtmlPresentation(slides=tuple(fragments), css="\n".join(css_parts), assets=tuple(assets))


def _targets_for(path: Path) -> tuple[Target, ...]:
    suffix = path.suffix.lower()
    if suffix == ".pptx":
        return (Pptx(),)
    if suffix == ".png":
        return (Png(),)
    if suffix == ".html":
        return (Html(),)
    raise ValidationError(
        f"cannot tell the output format from {path.name!r}; pass Pptx(), Png(), or Html()"
    )


def _write_result(path: Path, result: Render, targets: tuple[Target | str, ...]) -> None:
    coerced = tuple(coerce_target(target) for target in targets)
    if path.suffix.lower() == ".pptx":
        if result.pptx is None:
            raise EmitError("PPTX render produced no output")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(result.pptx)
        return
    if path.suffix.lower() == ".png":
        pattern = path.name if "{" in path.name else "slide-{n:02d}.png"
        directory = path.parent
        if "{" not in path.name and path.name != pattern:
            if len(result.pngs) == 1:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(result.pngs[0])
                return
            directory = path.parent
        directory.mkdir(parents=True, exist_ok=True)
        for index, png in enumerate(result.pngs, start=1):
            (directory / pattern.format(n=index)).write_bytes(png)
        return
    if path.suffix == "":
        result.save(path)
        return
    if any(isinstance(target, Html) for target in coerced) and result.html is not None:
        result.html.save(path if path.suffix == "" else path.parent)
        return
    raise ValidationError(f"cannot write a render to {path}")


def _enforce_strict(diagnostics: Sequence[Diagnostic], strict: LevelSpec) -> None:
    if strict is False:
        return
    if strict is True:
        floor = Level.WARNING
    elif isinstance(strict, str):
        floor = Level[strict.upper()]
    else:
        floor = strict
    failed = [item for item in diagnostics if item.level >= floor]
    if failed:
        raise ConversionError(
            f"{len(failed)} diagnostic(s) at or above {floor.name.lower()}",
            diagnostics=failed,
        )


def _can_skip_browser(slides: Sequence[Slide], targets: Sequence[Target]) -> bool:
    """Stored IR can satisfy the request without Chromium."""
    if not slides:
        return True
    if any(target.needs is Needs.PIXELS for target in targets):
        return False
    if any(slide.rasterize for slide in slides):
        return False
    return all(slide.stored_ir() is not None and not slide.dirty for slide in slides)


def _emit_stored(
    deck: Deck,
    slides: Sequence[Slide],
    targets: Sequence[Target],
    strict: LevelSpec,
    on_diagnostic: Callable[[Diagnostic], None] | None,
) -> Render:
    irs = [_overlay_fields(slide) for slide in slides if slide.stored_ir() is not None]
    report = Report.from_slides(
        [
            (slide.id or f"slide-{index + 1}", stored, ())
            for index, slide in enumerate(slides)
            if (stored := slide.stored_ir()) is not None
        ]
    )
    warnings: tuple[ConversionWarning, ...] = ()
    html = None
    if any(isinstance(target, Html) for target in targets):
        html = serialize_canvas(irs, warnings=warnings)
    pptx_bytes: bytes | None = None
    if any(isinstance(target, Pptx) for target in targets) and irs:
        options = next(target for target in targets if isinstance(target, Pptx))
        emitted = _prepare_pptx(irs, options)
        faces = deck.embedded_faces() if options.embed_fonts else []
        pptx_bytes = build_pptx(emitted, faces=faces)
    diagnostics: tuple[Diagnostic, ...] = ()
    if on_diagnostic is not None:
        for diagnostic in diagnostics:
            on_diagnostic(diagnostic)
    _enforce_strict(diagnostics, strict)
    return Render(
        pptx=pptx_bytes,
        pngs=(),
        html=html if any(isinstance(target, Html) for target in targets) else None,
        report=report,
        diagnostics=diagnostics,
        timings=Timings(),
        warnings=warnings,
        irs=tuple(irs),
        faces=deck.embedded_faces(),
    )
