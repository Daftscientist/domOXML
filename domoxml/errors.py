"""The domOXML exception tree.

Every failure the library raises is a :class:`DomoxmlError`. Several also subclass the
builtin the caller already catches (``ValueError``, ``IndexError``, ``RuntimeError``), so
existing handlers keep working.
"""

from __future__ import annotations

from collections.abc import Sequence


class DomoxmlError(Exception):
    """Base for every exception the library raises."""


class ValidationError(DomoxmlError, ValueError):
    """A size, transition, animation, or other option is not usable."""


class ChartError(ValidationError):
    """A chart spec is invalid. ``field`` names the part that is wrong."""

    def __init__(self, message: str, *, field: str) -> None:
        super().__init__(message)
        self.field = field


class SlideSelectionError(DomoxmlError, IndexError):
    """An index or slide id is not in the deck. ``slides`` lists the bad keys."""

    def __init__(self, message: str, *, slides: Sequence[int | str]) -> None:
        super().__init__(message)
        self.slides = tuple(slides)


class BackendError(DomoxmlError):
    """A browser or snapshot engine failed."""


class BackendUnavailableError(BackendError):
    """Chromium or another engine is not installed. ``hint`` says how to fix it."""

    def __init__(self, message: str, *, hint: str) -> None:
        super().__init__(message)
        self.hint = hint


class CaptureError(BackendError):
    """A page crashed or timed out. ``slide`` is the slide id when one is known."""

    def __init__(self, message: str, *, slide: str | None = None) -> None:
        super().__init__(message)
        self.slide = slide


class RendererClosedError(BackendError, RuntimeError):
    """A :class:`~domoxml.renderer.Renderer` was used after it was closed."""


class ReadError(DomoxmlError):
    """A presentation package could not be read."""


class InvalidPackageError(ReadError, ValueError):
    """The bytes are not a PPTX, or the package has no slide size."""


class EmitError(DomoxmlError):
    """An output adapter could not write its format."""


class ConversionError(DomoxmlError):
    """Strict mode or :meth:`Report.require` failed. ``diagnostics`` explains why."""

    def __init__(self, message: str, *, diagnostics: Sequence[object] = ()) -> None:
        super().__init__(message)
        self.diagnostics = tuple(diagnostics)


class DomoxmlDeprecationWarning(DeprecationWarning):
    """Reserved for a removed name. The current API has no compatibility aliases."""
