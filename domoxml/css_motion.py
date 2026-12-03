"""Map CSS animations and the ``--dx-*`` click convention onto the canvas animation IR.

``@keyframes`` rules whose motion is an entrance, exit, fade, spin, or grow become that
preset. Anything else is left static and reported. A CSS ``transition`` has no start and
end until a class changes, so it is mapped only when ``--dx-step``, ``--dx-trigger``, or
an :class:`~domoxml.spec.Animate` opts the element in.
"""

from __future__ import annotations

import re

from domoxml.core.ir.model import Animation
from domoxml.core.render.browser import RenderedNode

_PRESET_NAMES: dict[str, str] = {
    "fade": "fade",
    "fade-in": "fade",
    "dx-fade-in": "fade",
    "appear": "appear",
    "dx-appear": "appear",
    "fade-out": "fade-out",
    "dx-fade-out": "fade-out",
    "disappear": "disappear",
    "dx-disappear": "disappear",
    "spin": "spin",
    "dx-spin": "spin",
    "grow": "grow",
    "dx-grow": "grow",
}


def css_time_ms(value: str, default: int) -> int:
    """A CSS time (``600ms``, ``0.6s``) in milliseconds."""
    text = value.strip().lower()
    try:
        if text.endswith("ms"):
            return max(0, round(float(text[:-2])))
        if text.endswith("s"):
            return max(0, round(float(text[:-1]) * 1000))
    except ValueError:
        return default
    return default


def animations_from_css(
    node: RenderedNode, *, target: str, order: int
) -> tuple[tuple[tuple[float, Animation], ...], tuple[tuple[str, str], ...]]:
    """Animations declared in CSS on ``node``, plus ``(code, message)`` diagnostics.

    Each animation is paired with its ``--dx-order`` sort key (document order when omitted)
    so effects interleaved across elements keep the sequence the stylesheet recorded.
    """
    styles = node.styles
    step_values = _list(styles.get("domoxmlDxStep", ""))
    amount_values = _list(styles.get("domoxmlDxAmount", ""))
    order_values = _list(styles.get("domoxmlDxOrder", ""))
    trigger = styles.get("domoxmlDxTrigger", "").strip() or "click"
    names = _list(styles.get("domoxmlCssAnimationName", ""))
    diagnostics: list[tuple[str, str]] = []
    found: list[tuple[float, Animation]] = []
    if names:
        durations = _list(styles.get("domoxmlCssAnimationDuration", ""))
        delays = _list(styles.get("domoxmlCssAnimationDelay", ""))
        easings = _list(styles.get("domoxmlCssAnimationTiming", ""))
        for index, name in enumerate(names):
            effect = _effect_for(name, styles.get("domoxmlKeyframes", ""))
            easing = easings[index] if index < len(easings) else easings[-1] if easings else ""
            if "cubic-bezier" in easing:
                diagnostics.append(
                    (
                        "effect-approx",
                        f"cubic-bezier on '{name}' is not a PowerPoint easing; using the preset",
                    )
                )
            if effect is None:
                diagnostics.append(
                    (
                        "effect-unmapped",
                        f"@keyframes {name!r} is not a fade, spin, or grow; left static",
                    )
                )
                continue
            found.append(
                (
                    _order_at(order_values, index, order + index),
                    Animation(
                        target=target,
                        effect=effect,  # type: ignore[arg-type]
                        amount=_amount_at(amount_values, index),
                        step=_step_at(step_values, index),
                        delay_ms=css_time_ms(_at(delays, index, "0s"), 0),
                        duration_ms=max(1, css_time_ms(_at(durations, index, "0.5s"), 500)),
                    ),
                )
            )
    elif styles.get("domoxmlCssTransitionProperty") and (
        step_values or trigger not in ("", "click")
    ):
        prop = styles["domoxmlCssTransitionProperty"]
        if "opacity" in prop and "transform" not in prop:
            diagnostics.append(("effect-approx", "CSS transition of opacity mapped to a fade"))
            found.append(
                (
                    float(order),
                    Animation(
                        target=target,
                        effect="fade",
                        step=_step_at(step_values, 0),
                        delay_ms=css_time_ms(styles.get("domoxmlCssTransitionDelay", "0s"), 0),
                        duration_ms=max(
                            1,
                            css_time_ms(styles.get("domoxmlCssTransitionDuration", "0.5s"), 500),
                        ),
                    ),
                )
            )
        else:
            diagnostics.append(
                (
                    "transition-unmapped",
                    f"CSS transition '{prop}' has no start and end state to record",
                )
            )
    elif styles.get("domoxmlCssTransitionProperty") and not names:
        diagnostics.append(
            (
                "transition-unmapped",
                "CSS transition is not sequenced; set --dx-step or Animate(...) to record it",
            )
        )
    if trigger not in {"click", "with-previous", "after-previous", ""}:
        diagnostics.append(("effect-unmapped", f"unknown --dx-trigger {trigger!r}"))
    return tuple(found), tuple(diagnostics)


def _list(value: str) -> list[str]:
    if not value or value == "none":
        return []
    return [part.strip() for part in value.split(",") if part.strip() and part.strip() != "none"]


def _at(values: list[str], index: int, default: str) -> str:
    if not values:
        return default
    return values[index] if index < len(values) else values[-1]


def _step_at(values: list[str], index: int) -> int:
    try:
        return max(0, int(float(_at(values, index, "0"))))
    except ValueError:
        return 0


def _amount_at(values: list[str], index: int) -> float:
    try:
        return max(-100_000.0, min(100_000.0, float(_at(values, index, "0"))))
    except ValueError:
        return 0.0


def _order_at(values: list[str], index: int, default: int) -> float:
    if index >= len(values):
        return float(default)
    try:
        return float(values[index])
    except ValueError:
        return float(default)


def _effect_for(name: str, keyframes: str) -> str | None:
    preset = _PRESET_NAMES.get(name.strip())
    if preset is not None:
        return preset
    return _classify_keyframes(keyframes)


_OPACITY = re.compile(r"opacity:\s*([0-9.]+)")
_ROTATE = re.compile(r"rotate\(([^)]+)\)")
_SCALE = re.compile(r"scale\(([^)]+)\)")


def _classify_keyframes(text: str) -> str | None:
    """A single preset when the keyframe text is only opacity, rotation, or scale."""
    if not text:
        return None
    opacities = [float(value) for value in _OPACITY.findall(text)]
    if opacities and not _ROTATE.search(text) and not _SCALE.search(text):
        if opacities[0] < opacities[-1]:
            return "fade"
        if opacities[0] > opacities[-1]:
            return "fade-out"
    if _ROTATE.search(text) and not _SCALE.search(text):
        return "spin"
    if _SCALE.search(text) and not _ROTATE.search(text):
        return "grow"
    return None
