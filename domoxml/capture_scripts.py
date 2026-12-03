"""The capture scripts, verbatim, for a web build to embed.

Importing this module does not import Playwright. ``SNAPSHOT_JS`` is the DOM walker and
``RECORDER_JS`` is the canvas 2D recorder. A browser port should inject them unchanged.
"""

from __future__ import annotations

# The IR package imports the browser module, and the browser module imports the IR.
# Importing the IR first lets that cycle finish before we read the script text.
import domoxml.core.ir as _ir
from domoxml.core.render.browser import SNAPSHOT_JS
from domoxml.core.render.canvas_recorder import RECORDER_JS as RECORDER_JS

_ = _ir  # keep the IR import; it has to load before the browser module

__all__ = ["RECORDER_JS", "SNAPSHOT_JS"]
