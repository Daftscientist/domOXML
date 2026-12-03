"""Diagnostics, output kinds, and the coverage report shown after a render.

Every report row and every diagnostic carries an :class:`OutputKind`. ``native`` in the
coverage model is one bucket; the kind says whether that native item is text, a shape, a
table, a chart, a source picture, or SVG that became vector shapes. Raster fallbacks and
dropped visuals have their own kinds.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from enum import IntEnum, StrEnum

from domoxml.core.ir.model import (
    GroupNode,
    MediaNode,
    Node,
    PictureFill,
    PreservedNode,
    ShapeNode,
    SlideIR,
    SolidFill,
    TableNode,
)
from domoxml.errors import ConversionError
from domoxml.types import (
    ConversionWarning,
    CoverageItem,
    CoverageReport,
    Editability,
    Representation,
    SourceRetention,
)

_TEXT_TAGS = frozenset(
    {
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "span",
        "li",
        "a",
        "em",
        "strong",
        "b",
        "i",
        "u",
        "small",
        "label",
        "blockquote",
        "pre",
        "code",
        "figcaption",
        "cite",
        "dt",
        "dd",
        "abbr",
        "time",
    }
)
_RASTER = frozenset({Representation.RASTERIZED, Representation.ELEMENT_LAYER})


class OutputKind(StrEnum):
    """What one source visual became.

    The values are stable. ``report.items.where(output="native-chart")`` and
    ``item.output is OutputKind.NATIVE_CHART`` are the same test.
    """

    NATIVE_TEXT = "native-text"
    NATIVE_SHAPE = "native-shape"
    NATIVE_TABLE = "native-table"
    NATIVE_CHART = "native-chart"
    NATIVE_PICTURE = "native-picture"
    SVG_VECTOR = "svg-vector"
    RASTERISED = "rasterised"
    DROPPED = "dropped"


class Level(IntEnum):
    """How serious a diagnostic is. Higher values are more severe."""

    INFO = 10
    WARNING = 20
    ERROR = 30


# Stable codes a test or CI job can assert on. The message text can change; the code does not.
DIAGNOSTIC_CODES: tuple[str, ...] = (
    "font-missing",
    "font-unembeddable",
    "effect-approx",
    "effect-unmapped",
    "transition-unmapped",
    "chart-target-missing",
    "rasterized",
    "conversion",
    "backend-capability",
    "legacy-attribute",
)


def _code_for(message: str) -> str:
    """Pick a stable code from a converter warning message."""
    lowered = message.lower()
    if lowered.startswith("effect-approx:") or "cubic-bezier" in lowered:
        return "effect-approx"
    if lowered.startswith("effect-unmapped:"):
        return "effect-unmapped"
    if lowered.startswith("transition-unmapped:"):
        return "transition-unmapped"
    if lowered.startswith("font ") and "could not be converted" in lowered:
        return "font-unembeddable"
    if lowered.startswith("font "):
        return "font-missing"
    if lowered.startswith("rasterised") or lowered.startswith("rasterized"):
        return "rasterized"
    if lowered.startswith("dropped"):
        return "conversion"
    return "conversion"


class Diagnostic:
    """One non-fatal issue. ``output`` is the kind of visual the issue is about."""

    __slots__ = ("code", "element", "level", "message", "output", "slide")

    def __init__(
        self,
        code: str,
        level: Level,
        message: str,
        slide: str | None = None,
        element: str | None = None,
        output: OutputKind | None = None,
    ) -> None:
        self.code = code
        self.level = level
        self.message = message
        self.slide = slide
        self.element = element
        if output is None:
            output = output_for_diagnostic(code, message, element)
        self.output = output

    def __repr__(self) -> str:
        return (
            f"Diagnostic({self.code!r}, {self.level.name}, {self.message!r}, "
            f"slide={self.slide!r}, element={self.element!r}, output={self.output.value!r})"
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Diagnostic):
            return NotImplemented
        return (
            self.code,
            self.level,
            self.message,
            self.slide,
            self.element,
            self.output,
        ) == (
            other.code,
            other.level,
            other.message,
            other.slide,
            other.element,
            other.output,
        )


def diagnostic_from_warning(warning: ConversionWarning, *, slide: str | None) -> Diagnostic:
    """Wrap a converter warning as a diagnostic."""
    element = warning.element or None
    code = _code_for(warning.message)
    return Diagnostic(
        code,
        Level.WARNING,
        warning.message,
        slide=slide,
        element=element,
        output=output_for_diagnostic(code, warning.message, element),
    )


def output_for_diagnostic(code: str, message: str, element: str | None) -> OutputKind:
    """The output kind a diagnostic describes."""
    lowered = message.lower()
    if code == "chart-target-missing" or lowered.startswith("dropped"):
        return OutputKind.DROPPED
    if code in {"effect-unmapped", "transition-unmapped"}:
        return OutputKind.DROPPED
    if code == "rasterized" or "rasterised" in lowered or "rasterized" in lowered:
        return OutputKind.RASTERISED
    if "chart" in lowered:
        return OutputKind.NATIVE_CHART
    if "svg" in lowered or (element is not None and "<svg" in element.lower()):
        return OutputKind.SVG_VECTOR
    if code.startswith("font"):
        return OutputKind.NATIVE_TEXT
    if element:
        return classify_output(
            CoverageItem(
                element=element,
                representation=Representation.NATIVE,
                editability=Editability.SEMANTIC,
            )
        )
    return OutputKind.NATIVE_SHAPE


class ReportItem:
    """One source visual in a report, including the explicit output kind."""

    __slots__ = (
        "editability",
        "element",
        "output",
        "output_count",
        "raster_area_emu2",
        "reason",
        "representation",
        "slide",
        "source_retention",
    )

    def __init__(
        self,
        element: str,
        output: OutputKind,
        representation: Representation,
        editability: Editability,
        source_retention: SourceRetention = SourceRetention.NOT_REQUIRED,
        output_count: int = 1,
        raster_area_emu2: int = 0,
        reason: str = "",
        slide: str | None = None,
    ) -> None:
        self.element = element
        self.output = output
        self.representation = representation
        self.editability = editability
        self.source_retention = source_retention
        self.output_count = output_count
        self.raster_area_emu2 = raster_area_emu2
        self.reason = reason
        self.slide = slide

    @classmethod
    def from_coverage(
        cls, item: CoverageItem, *, slide: str | None, node: Node | None = None
    ) -> ReportItem:
        return cls(
            element=item.element,
            output=classify_output(item, node),
            representation=item.representation,
            editability=item.editability,
            source_retention=item.source_retention,
            output_count=item.output_count,
            raster_area_emu2=item.raster_area_emu2,
            reason=item.reason,
            slide=slide,
        )


class ReportItems(tuple[ReportItem, ...]):
    """The rows of a report. ``where`` filters them."""

    def where(self, **filters: object) -> list[ReportItem]:
        return [item for item in self if _matches(item, filters)]


class Report:
    """Coverage for one render, or for a single slide inside :attr:`by_slide`.

    Ratios match :class:`~domoxml.types.CoverageReport`. ``items`` are the same rows
    with an :class:`OutputKind` on each one.
    """

    def __init__(
        self,
        items: Sequence[ReportItem] = (),
        *,
        coverage: CoverageReport | None = None,
        by_slide: Mapping[str, Report] | None = None,
    ) -> None:
        self.items = ReportItems(items)
        self._coverage = coverage if coverage is not None else _coverage_from_items(self.items)
        self.by_slide: Mapping[str, Report] = dict(by_slide or {})

    @classmethod
    def from_slides(cls, slides: Sequence[tuple[str, SlideIR, tuple[CoverageItem, ...]]]) -> Report:
        """Build a deck report from per-slide ``(id, ir, coverage)`` triples."""
        rows: list[ReportItem] = []
        by_slide: dict[str, Report] = {}
        flat: list[CoverageItem] = []
        for slide_id, ir, coverage in slides:
            paired = _pair(coverage, ir)
            slide_rows = [
                ReportItem.from_coverage(item, slide=slide_id, node=node) for item, node in paired
            ]
            rows.extend(slide_rows)
            flat.extend(coverage)
            by_slide[slide_id] = Report(slide_rows, coverage=CoverageReport(items=tuple(coverage)))
        return cls(rows, coverage=CoverageReport(items=tuple(flat)), by_slide=by_slide)

    @property
    def coverage(self) -> CoverageReport:
        """The underlying coverage model capability checks read."""
        return self._coverage

    @property
    def native_ratio(self) -> float:
        return self._coverage.native_ratio

    @property
    def editable_ratio(self) -> float:
        return self._coverage.editable_ratio

    @property
    def layered_ratio(self) -> float:
        return self._coverage.layered_ratio

    @property
    def raster_area_emu2(self) -> int:
        return self._coverage.raster_area_emu2

    def where(self, **filters: object) -> list[ReportItem]:
        """Rows whose attributes match every ``name=value`` filter."""
        return self.items.where(**filters)

    def count_output(self, kind: OutputKind | str) -> int:
        """How many rows have this output kind."""
        wanted = kind if isinstance(kind, OutputKind) else OutputKind(kind)
        return sum(item.output is wanted for item in self.items)

    def require(self, *, native: float = 0.0, editable: float = 0.0) -> None:
        """Raise :class:`ConversionError` when a ratio is below the requested floor."""
        short: list[str] = []
        if self.native_ratio < native:
            short.append(f"native ratio {self.native_ratio:.3f} < {native:.3f}")
        if self.editable_ratio < editable:
            short.append(f"editable ratio {self.editable_ratio:.3f} < {editable:.3f}")
        if short:
            raise ConversionError("; ".join(short), diagnostics=())

    def __str__(self) -> str:
        lines = [f"{'element':<28} {'output':<16} {'representation':<14}"]
        shown = self.items
        if not shown and self.by_slide:
            for report in self.by_slide.values():
                shown = ReportItems((*shown, *report.items))
        for item in shown:
            lines.append(
                f"{item.element[:28]:<28} {item.output.value:<16} {item.representation.value:<14}"
            )
        if len(lines) == 1:
            lines.append("(empty)")
        return "\n".join(lines)


def classify_output(item: CoverageItem, node: Node | None = None) -> OutputKind:
    """Kind for one coverage row: an explicit stamp, else the node, else the label."""
    stamped = item.output_kind.strip()
    if stamped:
        try:
            return OutputKind(stamped)
        except ValueError:
            pass
    if (
        item.representation is Representation.FAILED
        or item.output_count == 0
        or item.reason.lower().startswith("dropped")
    ):
        return OutputKind.DROPPED
    if item.representation in _RASTER:
        return OutputKind.RASTERISED
    reason = item.reason.lower()
    if "chart" in reason or stamped == "native-chart":
        return OutputKind.NATIVE_CHART
    if node is not None:
        from_node = _from_node(node, _tag(item.element))
        if from_node is not None:
            return from_node
    return _from_label(item)


def _from_label(item: CoverageItem) -> OutputKind:
    tag = _tag(item.element)
    reason = item.reason.lower()
    if "svg" in reason or tag in {"svg", "path"}:
        return OutputKind.SVG_VECTOR
    if tag == "table" or tag == "tbl":
        return OutputKind.NATIVE_TABLE
    if tag in {"img", "image", "pic", "picture"}:
        return OutputKind.NATIVE_PICTURE
    if tag == "graphicframe" and "table" in reason:
        return OutputKind.NATIVE_TABLE
    if tag in _TEXT_TAGS:
        return OutputKind.NATIVE_TEXT
    if item.representation is Representation.LAYERED and item.editability in {
        Editability.LAYERS,
        Editability.NONE,
    }:
        return OutputKind.RASTERISED
    if "background" in item.element:
        return OutputKind.NATIVE_SHAPE
    return OutputKind.NATIVE_SHAPE


def _from_node(node: Node, tag: str) -> OutputKind | None:
    if isinstance(node, TableNode):
        return OutputKind.NATIVE_TABLE
    if isinstance(node, PreservedNode):
        if _is_chart(node):
            return OutputKind.NATIVE_CHART
        if node.fallback is not None:
            return OutputKind.RASTERISED
        return OutputKind.DROPPED
    if isinstance(node, MediaNode):
        return OutputKind.NATIVE_PICTURE
    if isinstance(node, GroupNode):
        return OutputKind.NATIVE_SHAPE
    if isinstance(node, ShapeNode):
        role = node.provenance.role if node.provenance is not None else ""
        if (role or "").startswith("svg") or tag in {"svg", "path"}:
            return OutputKind.SVG_VECTOR
        if isinstance(node.fill, PictureFill):
            if node.fill.raster_role:
                return OutputKind.RASTERISED
            if node.fill.svg_data:
                return OutputKind.SVG_VECTOR
            return OutputKind.NATIVE_PICTURE
        if _has_text(node) and (tag in _TEXT_TAGS or not _opaque(node)):
            return OutputKind.NATIVE_TEXT
        return OutputKind.NATIVE_SHAPE
    return None


def _is_chart(node: PreservedNode) -> bool:
    if "chart" in node.payload.kind.lower():
        return True
    if any("/charts/" in part.name for part in node.payload.parts):
        return True
    xml = node.payload.root_xml
    return "c:chart" in xml or '/chart"' in xml or "/chart'" in xml


def _has_text(node: ShapeNode) -> bool:
    text = node.text
    if text is None:
        return False
    return any(run.text.strip() for paragraph in text.paragraphs for run in paragraph.runs)


def _opaque(node: ShapeNode) -> bool:
    fill = node.fill
    if fill is None:
        return False
    if isinstance(fill, SolidFill):
        return fill.color.a > 0.05
    return True


_TAG = re.compile(r"^(?:<([a-zA-Z0-9-]+)|[^:]*:([A-Za-z]+))")


def _tag(element: str) -> str:
    match = _TAG.match(element.strip())
    if match is None:
        return ""
    return (match.group(1) or match.group(2) or "").lower()


_HASH = re.compile(r"#([^ \"“”]+)")


def _pair(coverage: Sequence[CoverageItem], ir: SlideIR) -> list[tuple[CoverageItem, Node | None]]:
    """Match coverage rows to canvas nodes when the label carries an id."""
    by_id: dict[str, Node] = {}

    def walk(node: Node) -> None:
        if node.node_id:
            by_id[node.node_id] = node
        source = node.provenance.source_id if node.provenance is not None else None
        if source:
            by_id.setdefault(source, node)
            by_id.setdefault(f"pptx-{source}", node)
        if isinstance(node, GroupNode):
            for child in node.children:
                walk(child)

    for node in ir.contents:
        walk(node)
    paired: list[tuple[CoverageItem, Node | None]] = []
    for item in coverage:
        found = _HASH.search(item.element)
        node = by_id.get(found.group(1)) if found is not None else None
        paired.append((item, node))
    return paired


def _coverage_from_items(items: Sequence[ReportItem]) -> CoverageReport:
    return CoverageReport(
        items=tuple(
            CoverageItem(
                element=item.element,
                representation=item.representation,
                editability=item.editability,
                source_retention=item.source_retention,
                output_count=item.output_count,
                raster_area_emu2=item.raster_area_emu2,
                reason=item.reason,
                output_kind=item.output.value,
            )
            for item in items
        )
    )


def _matches(item: ReportItem, filters: Mapping[str, object]) -> bool:
    for name, expected in filters.items():
        actual = getattr(item, name)
        if isinstance(actual, StrEnum | Representation | Editability | SourceRetention):
            if actual != expected and str(actual) != str(expected) and actual.value != expected:
                return False
            continue
        if actual != expected and str(actual) != str(expected):
            return False
    return True
