"""Public value types: size, theme, fonts, charts, animations, and output targets."""

# fontTools has no type stubs. The identity reader below is the only caller.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import base64
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from os import PathLike
from pathlib import Path
from typing import ClassVar, Literal

from domoxml.core.units import PX_PER_INCH
from domoxml.errors import ChartError, ValidationError

CSS_PX_PER_INCH: int = int(PX_PER_INCH)
"""CSS fixes the pixel at 1/96 inch. domOXML does not make this configurable."""

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_MAX_CATEGORIES = 1000
_MAX_SERIES = 50

type Direction = Literal[
    "left",
    "right",
    "up",
    "down",
    "left-up",
    "right-up",
    "left-down",
    "right-down",
    "horizontal",
    "vertical",
]

_DIRECTIONS: frozenset[str] = frozenset(
    {
        "left",
        "right",
        "up",
        "down",
        "left-up",
        "right-up",
        "left-down",
        "right-down",
        "horizontal",
        "vertical",
    }
)

# Public words to the direction tokens the slide IR and PresentationML already use.
DIRECTION_TO_IR: dict[str, str] = {
    "left": "l",
    "right": "r",
    "up": "u",
    "down": "d",
    "left-up": "lu",
    "right-up": "ru",
    "left-down": "ld",
    "right-down": "rd",
    "horizontal": "horz",
    "vertical": "vert",
}
IR_TO_DIRECTION: dict[str, str] = {value: key for key, value in DIRECTION_TO_IR.items()}


class Size(StrEnum):
    """A standard slide preset. Custom sizes come from :meth:`inches`."""

    WIDE_16_9 = "16:9"
    STANDARD_4_3 = "4:3"
    WIDE_16_10 = "16:10"

    @property
    def dimensions_in(self) -> tuple[float, float]:
        """``(width, height)`` in inches."""
        return _SIZE_INCHES[self]

    @classmethod
    def inches(cls, width: float, height: float) -> Inches:
        """A custom size. Each side must be greater than 0 and at most 56 inches."""
        if not (0 < width <= 56) or not (0 < height <= 56):
            raise ValidationError(f"slide size must be in (0, 56] inches, got {width} x {height}")
        return Inches(width_in=width, height_in=height)


_SIZE_INCHES: dict[Size, tuple[float, float]] = {
    Size.WIDE_16_9: (13.333, 7.5),
    Size.STANDARD_4_3: (10.0, 7.5),
    Size.WIDE_16_10: (10.0, 6.25),
}


@dataclass(frozen=True, slots=True)
class Inches:
    """A custom slide size in inches."""

    width_in: float
    height_in: float


@dataclass(frozen=True, slots=True)
class Palette:
    """Colour tokens compiled to ``--background``, ``--foreground``, ``--accent``, ``--muted``."""

    background: str = "#ffffff"
    foreground: str = "#0b0b0c"
    accent: str = "#4f46e5"
    muted: str = "#6b7280"


@dataclass(frozen=True, slots=True)
class FontPair:
    """Family names for headings and body text. Files are registered on the deck separately."""

    heading: str = "Inter"
    body: str = "Inter"


@dataclass(frozen=True, slots=True)
class Theme:
    """Design tokens compiled into ``:root`` variables on every slide."""

    palette: Palette = field(default_factory=Palette)
    fonts: FontPair = field(default_factory=FontPair)


@dataclass(frozen=True, slots=True)
class Meta:
    """Document metadata. Stored on the deck and written into HTML titles."""

    title: str | None = None
    author: str | None = None
    language: str | None = None


@dataclass(frozen=True, slots=True)
class FontFace:
    """One face registered for embedding. ``data`` stays inside the process."""

    family: str
    weight: int
    style: Literal["normal", "italic"]
    data: bytes


class FontRegistry:
    """Font files injected as ``@font-face`` rules. Nothing is fetched from the network.

    ``system`` allows families that are installed on the machine when a file was not
    registered. A family that resolves from neither source becomes a ``font-missing``
    diagnostic rather than a silent substitute.
    """

    def __init__(self) -> None:
        self.system: bool = True
        self._faces: list[FontFace] = []

    def add(
        self,
        source: PathLike[str] | bytes,
        *,
        family: str | None = None,
        weight: int | str = 400,
        style: Literal["normal", "italic"] = "normal",
    ) -> FontFace:
        """Register one font file. ``family`` defaults to the name stored in the file."""
        data = source if isinstance(source, bytes) else Path(source).read_bytes()
        parsed = _font_identity(data)
        resolved_family = family or (parsed[0] if parsed is not None else None)
        if not resolved_family:
            raise ValidationError("font file has no family name; pass family=")
        numeric = _weight(weight)
        if style not in ("normal", "italic"):
            raise ValidationError(f"font style must be 'normal' or 'italic', got {style!r}")
        face = FontFace(family=resolved_family, weight=numeric, style=style, data=data)
        self._faces.append(face)
        return face

    def add_dir(self, directory: PathLike[str]) -> list[FontFace]:
        """Register every font file in ``directory``. Names come from the file."""
        root = Path(directory)
        if not root.is_dir():
            raise ValidationError(f"font directory does not exist: {root}")
        added: list[FontFace] = []
        for path in sorted(root.iterdir()):
            if path.suffix.lower() not in {".ttf", ".otf", ".woff", ".woff2"}:
                continue
            identity = _font_identity(path.read_bytes())
            if identity is None:
                continue
            family, numeric, style = identity
            added.append(self.add(path, family=family, weight=numeric, style=style))
        return added

    def __iter__(self) -> Iterator[FontFace]:
        return iter(self._faces)

    def __len__(self) -> int:
        return len(self._faces)

    def faces(self) -> tuple[FontFace, ...]:
        return tuple(self._faces)

    def css(self) -> str:
        """``@font-face`` rules whose sources are ``data:`` URLs."""
        rules: list[str] = []
        for face in self._faces:
            encoded = base64.b64encode(face.data).decode("ascii")
            family = face.family.replace("\\", "").replace("'", "")
            rules.append(
                "@font-face{"
                f"font-family:'{family}';"
                f"font-weight:{face.weight};"
                f"font-style:{face.style};"
                f"src:url(data:font/ttf;base64,{encoded}) format('truetype');"
                "}"
            )
        return "".join(rules)


def _weight(value: int | str) -> int:
    if isinstance(value, str):
        named = {"normal": 400, "bold": 700}
        if value in named:
            numeric = named[value]
        elif value.isdigit():
            numeric = int(value)
        else:
            raise ValidationError(f"font weight must be a number or normal/bold, got {value!r}")
    else:
        numeric = value
    if not 1 <= numeric <= 1000:
        raise ValidationError(f"font weight must be between 1 and 1000, got {numeric}")
    return numeric


def _font_identity(data: bytes) -> tuple[str, int, Literal["normal", "italic"]] | None:
    """``(family, weight, style)`` from the name and OS/2 tables, or ``None``."""
    try:
        from io import BytesIO

        from fontTools.ttLib import TTFont
    except ImportError:  # pragma: no cover - fonttools is a required dependency
        return None
    try:
        font = TTFont(BytesIO(data), fontNumber=0, lazy=True)
    except Exception:
        return None
    try:
        name_table = font["name"]
        family = name_table.getBestFamilyName() or name_table.getDebugName(1)
        if not family:
            return None
        weight = 400
        italic: Literal["normal", "italic"] = "normal"
        if "OS/2" in font:
            os2 = font["OS/2"]
            weight = int(getattr(os2, "usWeightClass", 400) or 400)
            if int(getattr(os2, "fsSelection", 0)) & 0x01:
                italic = "italic"
        return str(family), weight, italic
    except Exception:
        return None
    finally:
        font.close()


class AssetSource:
    """A directory or an in-memory map of relative paths to bytes.

    Relative image and font URLs in a slide are rewritten to ``data:`` URLs from this
    source before capture. Paths that escape the source are rejected, and the network
    stays blocked.
    """

    def __init__(self, source: PathLike[str] | Mapping[str, bytes]) -> None:
        if isinstance(source, Mapping):
            self._files = {str(key).lstrip("/"): value for key, value in source.items()}
            self._root: Path | None = None
        else:
            root = Path(source)
            if not root.is_dir():
                raise ValidationError(f"asset directory does not exist: {root}")
            self._root = root
            self._files = {}

    def read(self, relative: str) -> bytes | None:
        """Bytes for a relative path inside the source, or ``None`` when it is not there."""
        name = relative.split("?", 1)[0].split("#", 1)[0]
        if name.startswith("/") or ".." in Path(name).parts:
            return None
        if self._root is None:
            return self._files.get(name)
        path = (self._root / name).resolve()
        try:
            path.relative_to(self._root.resolve())
        except ValueError:
            return None
        if not path.is_file():
            return None
        return path.read_bytes()


class TransitionKind(StrEnum):
    """A slide transition."""

    NONE = "none"
    FADE = "fade"
    PUSH = "push"
    WIPE = "wipe"
    COVER = "cover"
    UNCOVER = "uncover"
    SPLIT = "split"
    CUT = "cut"
    ZOOM = "zoom"
    DISSOLVE = "dissolve"
    MORPH = "morph"


@dataclass(frozen=True, slots=True)
class Transition:
    """Kind, duration in seconds, and direction of the transition into this slide."""

    kind: TransitionKind
    duration: float | None = None
    direction: Direction | None = None

    def __post_init__(self) -> None:
        if self.duration is not None and (self.duration < 0 or not math.isfinite(self.duration)):
            raise ValidationError("transition duration must be a non-negative number of seconds")
        if self.direction is not None and self.direction not in _DIRECTIONS:
            raise ValidationError(f"unknown transition direction {self.direction!r}")
        if self.kind is TransitionKind.NONE and (
            self.duration is not None or self.direction is not None
        ):
            raise ValidationError("Transition.none() takes no duration or direction")

    @classmethod
    def none(cls) -> Transition:
        return cls(TransitionKind.NONE)

    @classmethod
    def fade(cls, duration: float | None = None) -> Transition:
        return cls(TransitionKind.FADE, duration)

    @classmethod
    def push(cls, direction: Direction = "left", duration: float | None = None) -> Transition:
        return cls(TransitionKind.PUSH, duration, direction)

    @classmethod
    def wipe(cls, direction: Direction = "left", duration: float | None = None) -> Transition:
        return cls(TransitionKind.WIPE, duration, direction)

    @classmethod
    def cover(cls, direction: Direction = "left", duration: float | None = None) -> Transition:
        return cls(TransitionKind.COVER, duration, direction)

    @classmethod
    def uncover(cls, direction: Direction = "left", duration: float | None = None) -> Transition:
        return cls(TransitionKind.UNCOVER, duration, direction)

    @classmethod
    def split(
        cls, direction: Direction = "horizontal", duration: float | None = None
    ) -> Transition:
        return cls(TransitionKind.SPLIT, duration, direction)

    @classmethod
    def cut(cls, duration: float | None = None) -> Transition:
        return cls(TransitionKind.CUT, duration)

    @classmethod
    def zoom(cls, duration: float | None = None) -> Transition:
        return cls(TransitionKind.ZOOM, duration)

    @classmethod
    def dissolve(cls, duration: float | None = None) -> Transition:
        return cls(TransitionKind.DISSOLVE, duration)

    @classmethod
    def morph(cls, duration: float | None = None) -> Transition:
        return cls(TransitionKind.MORPH, duration)


class TextMerge(StrEnum):
    """How a selector's text is merged into one PowerPoint text body."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


class Trigger(StrEnum):
    """When an animation starts relative to the click sequence."""

    CLICK = "click"
    WITH_PREVIOUS = "with-previous"
    AFTER_PREVIOUS = "after-previous"


class Effect(StrEnum):
    """A built-in animation preset. These map exactly onto PowerPoint presets."""

    APPEAR = "appear"
    DISAPPEAR = "disappear"
    FADE_IN = "fade-in"
    FADE_OUT = "fade-out"
    SPIN = "spin"
    GROW = "grow"


_EFFECT_TO_IR: dict[Effect, str] = {
    Effect.APPEAR: "appear",
    Effect.DISAPPEAR: "disappear",
    Effect.FADE_IN: "fade",
    Effect.FADE_OUT: "fade-out",
    Effect.SPIN: "spin",
    Effect.GROW: "grow",
}
IR_TO_EFFECT: dict[str, Effect] = {value: key for key, value in _EFFECT_TO_IR.items()}


def effect_ir(effect: Effect) -> str:
    """The canvas-IR effect name for a preset."""
    return _EFFECT_TO_IR[effect]


@dataclass(frozen=True, slots=True)
class Animate:
    """Click order and an optional preset for one element.

    ``target`` is an element id (``logo`` or ``#logo``) or a selector that matches one
    element. When ``effect`` is omitted, the element's CSS animation is used. If the
    element also carries ``--dx-step`` / ``--dx-trigger``, this object wins.
    """

    target: str
    effect: Effect | None = None
    keyframes: str | None = None
    on: Trigger | str = Trigger.CLICK
    step: int | None = None
    delay: float | None = None
    duration: float | None = None
    easing: str | None = None

    def __post_init__(self) -> None:
        if not self.target.strip():
            raise ValidationError("Animate target must name an element")
        if not isinstance(self.on, Trigger):
            try:
                Trigger(self.on)
            except ValueError:
                raise ValidationError(f"unknown animation trigger {self.on!r}") from None
        if self.step is not None and self.step < 0:
            raise ValidationError("animation step must be >= 0")
        for name, value in (("delay", self.delay), ("duration", self.duration)):
            if value is not None and (value < 0 or not math.isfinite(value)):
                raise ValidationError(f"animation {name} must be a non-negative number of seconds")
        if self.effect is not None and self.keyframes is not None:
            raise ValidationError("pass effect or keyframes, not both")

    @property
    def trigger(self) -> Trigger:
        if isinstance(self.on, Trigger):
            return self.on
        return Trigger(self.on)


@dataclass(frozen=True, slots=True)
class Series:
    """One named line of values on a chart."""

    name: str
    values: tuple[float, ...]
    color: str | None = None

    def __post_init__(self) -> None:
        if len(self.name) > 255:
            raise ChartError("series name is longer than 255 characters", field="series")
        if self.color is not None and not _HEX.match(self.color):
            raise ChartError(f"series color must be #RRGGBB, got {self.color!r}", field="series")


@dataclass(frozen=True, slots=True)
class Chart:
    """A native chart placed on the element named by ``target``.

    The four editable kinds are ``bar``, ``column``, ``line``, and ``pie``.
    :meth:`preserved` is what :meth:`Deck.open` returns for a chart kind the API cannot
    edit yet: it keeps the source chart XML and is re-emitted unchanged while the slide
    is untouched.
    """

    target: str
    kind: str
    categories: tuple[str, ...]
    series: tuple[Series, ...]
    title: str | None = None
    legend: bool | None = None
    preserved_xml: str | None = None

    def __post_init__(self) -> None:
        if self.kind == "preserved":
            if not self.target.strip():
                raise ChartError("chart target must name an element", field="target")
            return
        _validate_chart(self)

    @classmethod
    def bar(
        cls,
        target: str,
        *,
        categories: Sequence[str],
        series: Mapping[str, Sequence[float]] | Sequence[Series],
        title: str | None = None,
        legend: bool | None = None,
    ) -> Chart:
        return _chart("bar", target, categories, series, title, legend)

    @classmethod
    def column(
        cls,
        target: str,
        *,
        categories: Sequence[str],
        series: Mapping[str, Sequence[float]] | Sequence[Series],
        title: str | None = None,
        legend: bool | None = None,
    ) -> Chart:
        return _chart("column", target, categories, series, title, legend)

    @classmethod
    def line(
        cls,
        target: str,
        *,
        categories: Sequence[str],
        series: Mapping[str, Sequence[float]] | Sequence[Series],
        title: str | None = None,
        legend: bool | None = None,
    ) -> Chart:
        return _chart("line", target, categories, series, title, legend)

    @classmethod
    def pie(
        cls,
        target: str,
        slices: Mapping[str, float],
        *,
        title: str | None = None,
    ) -> Chart:
        if not slices:
            raise ChartError("pie chart needs at least one slice", field="series")
        categories = tuple(str(name) for name in slices)
        values = tuple(_number(value, field="series") for value in slices.values())
        return cls(
            target=target,
            kind="pie",
            categories=categories,
            series=(Series(name="Series 1", values=values),),
            title=title,
            legend=True,
        )

    @classmethod
    def preserved(cls, target: str, *, source_xml: str | None = None) -> Chart:
        """An unsupported chart kept for exact re-emission. Not editable through the API."""
        return cls(
            target=target,
            kind="preserved",
            categories=(),
            series=(),
            preserved_xml=source_xml,
        )


def _chart(
    kind: str,
    target: str,
    categories: Sequence[str],
    series: Mapping[str, Sequence[float]] | Sequence[Series],
    title: str | None,
    legend: bool | None,
) -> Chart:
    built = _series(series)
    return Chart(
        target=target,
        kind=kind,
        categories=tuple(str(item) for item in categories),
        series=built,
        title=title,
        legend=legend,
    )


def _series(series: Mapping[str, Sequence[float]] | Sequence[Series]) -> tuple[Series, ...]:
    if isinstance(series, Mapping):
        return tuple(
            Series(name=str(name), values=tuple(_number(value, field="series") for value in values))
            for name, values in series.items()
        )
    return tuple(series)


def _number(value: object, *, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChartError(f"chart value must be a finite number, got {value!r}", field=field)
    number = float(value)
    if not math.isfinite(number):
        raise ChartError(f"chart value must be finite, got {value!r}", field=field)
    return number


def _validate_chart(chart: Chart) -> None:
    if chart.kind not in {"bar", "column", "line", "pie"}:
        raise ChartError(
            f"chart kind must be bar, column, line, or pie, got {chart.kind!r}", field="kind"
        )
    if not chart.target.strip():
        raise ChartError("chart target must name an element", field="target")
    if not chart.categories:
        raise ChartError("chart needs at least one category", field="categories")
    if len(chart.categories) > _MAX_CATEGORIES:
        raise ChartError(
            f"chart has {len(chart.categories)} categories; the limit is {_MAX_CATEGORIES}",
            field="categories",
        )
    for label in chart.categories:
        if len(label) > 255:
            raise ChartError("category label is longer than 255 characters", field="categories")
    if not chart.series:
        raise ChartError("chart needs at least one series", field="series")
    if len(chart.series) > _MAX_SERIES:
        raise ChartError(
            f"chart has {len(chart.series)} series; the limit is {_MAX_SERIES}", field="series"
        )
    if chart.kind == "pie" and len(chart.series) != 1:
        raise ChartError("a pie chart takes exactly one series", field="series")
    for series in chart.series:
        if len(series.values) != len(chart.categories):
            raise ChartError(
                f"series {series.name!r} has {len(series.values)} values "
                f"for {len(chart.categories)} categories",
                field="series",
            )


class Needs(Enum):
    """What a target reads from a render."""

    IR = "ir"
    PIXELS = "pixels"
    BOTH = "both"


@dataclass(frozen=True, slots=True)
class Pptx:
    """Editable PowerPoint output."""

    embed_fonts: bool = True
    notes: bool = True
    name: ClassVar[str] = "pptx"
    suffixes: ClassVar[tuple[str, ...]] = (".pptx",)
    needs: ClassVar[Needs] = Needs.IR


@dataclass(frozen=True, slots=True)
class Png:
    """One full-slide PNG per slide. ``scale`` overrides the backend device pixel ratio."""

    scale: float | None = None
    name: ClassVar[str] = "png"
    suffixes: ClassVar[tuple[str, ...]] = (".png",)
    needs: ClassVar[Needs] = Needs.PIXELS

    def __post_init__(self) -> None:
        if self.scale is not None and (self.scale <= 0 or not math.isfinite(self.scale)):
            raise ValidationError("PNG scale must be a positive number")


@dataclass(frozen=True, slots=True)
class Html:
    """Normalised HTML. Provenance attributes stay on the elements; ``sidecar`` is extra."""

    sidecar: bool = True
    mode: Literal["inline"] = "inline"
    name: ClassVar[str] = "html"
    suffixes: ClassVar[tuple[str, ...]] = (".html",)
    needs: ClassVar[Needs] = Needs.IR

    def __post_init__(self) -> None:
        if self.mode != "inline":
            raise ValidationError("Html mode 'semantic' is not available yet; use mode='inline'")


type Target = Pptx | Png | Html


def coerce_target(value: Target | str) -> Target:
    """Accept a target object or the sugar strings ``pptx``, ``png``, and ``html``."""
    if isinstance(value, (Pptx, Png, Html)):
        return value
    if value == "pptx":
        return Pptx()
    if value == "png":
        return Png()
    if value == "html":
        return Html()
    raise ValidationError(f"unknown output target {value!r}")
