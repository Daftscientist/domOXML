"""Sync and async renderers.

:class:`Renderer` runs the async core on a background event loop, so ``deck.save`` works
in a script, a notebook, and inside a loop that is already running. One-off calls share
one process-wide renderer, started on first use and closed at exit, so a second save
does not launch a second Chromium.
"""

from __future__ import annotations

import asyncio
import atexit
import threading
from collections.abc import AsyncIterator, Iterator
from types import TracebackType
from typing import Protocol, Self

from domoxml.core.render.browser import BrowserSession
from domoxml.errors import BackendUnavailableError, RendererClosedError
from domoxml.snapshot import Capabilities, PageSpec, Snapshot
from domoxml.spec import Png, Target

# Filled in by deck to avoid an import cycle. The type is the public Deck.
type _Deck = object


class Chromium:
    """Headless Chromium via Playwright. ``dpr`` is the device pixel ratio of the snapshot."""

    name = "chromium"
    schema_version = 1

    def __init__(
        self,
        *,
        dpr: float = 2.0,
        headless: bool = True,
        executable_path: str | None = None,
    ) -> None:
        if dpr <= 0:
            from domoxml.errors import ValidationError

            raise ValidationError("device pixel ratio must be positive")
        self.dpr = dpr
        self.headless = headless
        self.executable_path = executable_path
        self._session: BrowserSession | None = None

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
        """Launch Chromium. Playwright is imported here, not at module import."""
        self._session = BrowserSession(
            scale=self.dpr,
            headless=self.headless,
            executable_path=self.executable_path,
        )
        try:
            await self._session.__aenter__()
        except (ImportError, ModuleNotFoundError) as exc:
            self._session = None
            raise BackendUnavailableError(
                "Playwright is not installed",
                hint="Run: playwright install chromium",
            ) from exc
        except BaseException as exc:
            self._session = None
            text = str(exc)
            if "Executable doesn't exist" in text or "playwright" in type(exc).__module__:
                raise BackendUnavailableError(
                    text, hint="Run: playwright install chromium"
                ) from exc
            raise

    async def stop(self) -> None:
        if self._session is not None:
            await self._session.__aexit__(None, None, None)
            self._session = None

    async def capture(self, page: PageSpec) -> Snapshot:
        """Capture one page. This is the only browser seam."""
        from domoxml.core.ir.extract import plan_backdrop_layers, plan_isolated_rasters
        from domoxml.snapshot import downgrade_plan

        if self._session is None:
            raise RendererClosedError("Renderer is closed")
        if page.schema_version != 1:
            from domoxml.errors import ValidationError

            raise ValidationError(f"page schema {page.schema_version} is not supported")
        _, _, take_png, notices = downgrade_plan(
            frozenset(),
            frozenset(),
            capabilities=self.capabilities,
            want_png=page.capture_png,
        )
        collected = list(notices)

        def raster_planner(rendered: object) -> frozenset[int]:
            planned = plan_isolated_rasters(rendered)  # type: ignore[arg-type]
            kept, _, _, diags = downgrade_plan(
                planned, frozenset(), capabilities=self.capabilities, want_png=False
            )
            collected.extend(diags)
            return kept

        def backdrop_planner(rendered: object) -> frozenset[int]:
            planned = plan_backdrop_layers(rendered)  # type: ignore[arg-type]
            _, kept, _, diags = downgrade_plan(
                frozenset(), planned, capabilities=self.capabilities, want_png=False
            )
            collected.extend(diags)
            return kept

        previous = getattr(self._session, "scale", self.dpr)
        if page.scale is not None and hasattr(self._session, "scale"):
            self._session.scale = page.scale
        try:
            rendered = await self._session.render(
                page.html,
                width=page.width,
                height=page.height,
                capture_png=take_png,
                raster_planner=raster_planner,  # type: ignore[arg-type]
                backdrop_planner=backdrop_planner,  # type: ignore[arg-type]
            )
        finally:
            if hasattr(self._session, "scale"):
                self._session.scale = previous
        seen: set[str] = set()
        unique: list[tuple[str, str, str]] = []
        for item in collected:
            if item.message in seen:
                continue
            seen.add(item.message)
            unique.append((item.code, item.level.name, item.message))
        return Snapshot.from_rendered(rendered).model_copy(update={"notices": tuple(unique)})


class Margen:
    """A future JS-free snapshot engine. Starting it reports that it is not available yet."""

    name = "margen"
    schema_version = 1

    def __init__(self, *, binary: str = "margen_snapshot", dpr: float = 1.0) -> None:
        self.binary = binary
        self.dpr = dpr

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(
            js=False,
            canvas_recording=False,
            isolated_raster=False,
            backdrop_blur=False,
            full_slide_png=False,
        )

    async def start(self) -> None:
        raise BackendUnavailableError(
            f"margen snapshot ({self.binary}) is not available",
            hint="Use Chromium() until a margen backend is installed.",
        )

    async def stop(self) -> None:
        return None

    async def capture(self, page: PageSpec) -> Snapshot:
        _ = page
        raise BackendUnavailableError(
            f"margen snapshot ({self.binary}) is not available",
            hint="Use Chromium() until a margen backend is installed.",
        )


class Backend(Protocol):
    """A snapshot engine. ``capture`` is the only call that reads a page."""

    @property
    def capabilities(self) -> Capabilities: ...

    @property
    def dpr(self) -> float: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def capture(self, page: PageSpec) -> Snapshot: ...


class _Session:
    """The live browser a renderer holds. Tests replace :class:`BrowserSession`."""

    def __init__(self, backend: Backend) -> None:
        self.backend = backend
        self.browser: BrowserSession | None = None

    async def start(self) -> None:
        await self.backend.start()
        self.browser = getattr(self.backend, "_session", None)

    async def stop(self) -> None:
        await self.backend.stop()
        self.browser = None

    @property
    def scale(self) -> float:
        return self.backend.dpr


class AsyncRenderer:
    """An open browser. Use it as an async context manager and render many decks on it."""

    def __init__(self, backend: Backend | None = None, *, concurrency: int = 4) -> None:
        if concurrency < 1:
            from domoxml.errors import ValidationError

            raise ValidationError("renderer concurrency must be at least 1")
        self.backend: Backend = backend if backend is not None else Chromium()
        self.concurrency = concurrency
        self._gate = asyncio.Semaphore(concurrency)
        self._session = _Session(self.backend)
        self._open = False

    def limit(self) -> asyncio.Semaphore:
        """How many captures may run at once. ``concurrency`` is the permit count."""
        return self._gate

    async def __aenter__(self) -> Self:
        await self._session.start()
        self._open = True
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        self._open = False
        await self._session.stop()

    def require_open(self) -> BrowserSession:
        if not self._open or self._session.browser is None:
            raise RendererClosedError("Renderer is closed")
        return self._session.browser

    async def render(self, deck: _Deck, *targets: Target | str, **options: object) -> object:
        from domoxml.deck import Deck

        if not isinstance(deck, Deck):
            raise TypeError("render expects a Deck")
        self.require_open()
        return await deck.arender_with(self, *targets, **options)  # pyright: ignore[reportArgumentType]

    async def stream(
        self, deck: _Deck, *targets: Target | str, **options: object
    ) -> AsyncIterator[object]:
        from domoxml.deck import Deck

        if not isinstance(deck, Deck):
            raise TypeError("stream expects a Deck")
        self.require_open()
        async for shot in deck.astream_with(self, *targets, **options):  # pyright: ignore[reportArgumentType]
            yield shot


class Renderer:
    """Synchronous facade over :class:`AsyncRenderer`.

    Constructing a renderer does not launch a browser. Entering it, or passing it to
    :meth:`Deck.save`, does. A renderer you pass in that is not already open is closed
    when that call returns. One you entered yourself stays open.
    """

    def __init__(self, backend: Backend | None = None, *, concurrency: int = 4) -> None:
        self._async = AsyncRenderer(backend, concurrency=concurrency)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._open = False

    @property
    def backend(self) -> Backend:
        return self._async.backend

    @property
    def is_open(self) -> bool:
        return self._open

    def __enter__(self) -> Self:
        if self._open:
            return self
        self._loop = asyncio.new_event_loop()
        ready = threading.Event()
        failed: list[BaseException] = []

        def run() -> None:
            assert self._loop is not None
            asyncio.set_event_loop(self._loop)
            try:
                self._loop.run_until_complete(self._async.__aenter__())
            except BaseException as exc:  # reported to the caller below
                failed.append(exc)
                ready.set()
                return
            ready.set()
            self._loop.run_forever()

        self._thread = threading.Thread(target=run, name="domoxml-renderer", daemon=True)
        self._thread.start()
        ready.wait()
        if failed:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            self._loop.close()
            self._loop = None
            self._thread = None
            raise failed[0]
        self._open = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if not self._open or self._loop is None:
            self._open = False
            return
        future = asyncio.run_coroutine_threadsafe(self._async.aclose(), self._loop)
        future.result()
        self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._loop.close()
        self._loop = None
        self._thread = None
        self._open = False

    def render(self, deck: _Deck, *targets: Target | str, **options: object) -> object:
        if not self._open or self._loop is None:
            raise RendererClosedError("Renderer is closed")
        future = asyncio.run_coroutine_threadsafe(
            self._async.render(deck, *targets, **options), self._loop
        )
        return future.result()

    def stream(self, deck: _Deck, *targets: Target | str, **options: object) -> Iterator[object]:
        """Yield each slide as it finishes. The sync facade collects on the background loop."""
        if not self._open or self._loop is None:
            raise RendererClosedError("Renderer is closed")

        async def collect() -> list[object]:
            shots: list[object] = []
            async for shot in self._async.stream(deck, *targets, **options):
                shots.append(shot)
            return shots

        future = asyncio.run_coroutine_threadsafe(collect(), self._loop)
        yield from future.result()


_shared: Renderer | None = None
_shared_lock = threading.Lock()
_shared_registered = False


def shared_renderer() -> Renderer:
    """The process-wide renderer used by one-off :meth:`Deck.save` calls."""
    global _shared, _shared_registered
    with _shared_lock:
        if not _shared_registered:
            atexit.register(_close_shared)
            _shared_registered = True
        if _shared is None or not _shared.is_open:
            _shared = Renderer()
            _shared.__enter__()
        return _shared


def reset_shared_renderer() -> None:
    """Close the process-wide renderer. Tests use this so one case cannot leak into the next."""
    global _shared
    with _shared_lock:
        if _shared is not None:
            _shared.close()
            _shared = None


def _close_shared() -> None:
    reset_shared_renderer()


def png_scale(targets: tuple[Target, ...], backend: Backend) -> float:
    """The device pixel ratio for this render: an explicit PNG scale, else the backend's."""
    for target in targets:
        if isinstance(target, Png) and target.scale is not None:
            return target.scale
    return backend.dpr
