#!/usr/bin/env python
"""Render isolated HTML capability fixtures and assert editable OOXML structure."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from domoxml import Deck, Slide
from domoxml.core.capabilities import (
    CapabilityDirection,
    CapabilityFixture,
    load_capabilities,
    validate_capability,
    validate_reverse_capability,
    validate_roundtrip_capability,
)
from domoxml.core.fidelity import (
    align_candidate_png,
    compare,
    has_libreoffice,
    has_poppler,
    render_pptx_to_pngs,
)
from domoxml.core.roundtrip import render_html_roundtrip
from domoxml.deck import Render, _notes_and_transition  # pyright: ignore[reportPrivateUsage]
from domoxml.spec import Png, Pptx, Transition, TransitionKind
from domoxml.types import HtmlPresentation

_TRANSIENT_RENDER_ERRORS = (
    "Unable to capture screenshot",
    "Target page, context or browser has been closed",
)


def _is_transient_render_error(error: Exception) -> bool:
    message = str(error)
    return any(token in message for token in _TRANSIENT_RENDER_ERRORS)


def _render_forward(fixture: CapabilityFixture) -> Render:
    notes, transition = _notes_and_transition(fixture.html)
    if fixture.transition:
        duration = fixture.transition_duration_ms / 1000 if fixture.transition_duration_ms else None
        transition = Transition(TransitionKind(fixture.transition), duration)
    deck = Deck()
    deck.add(Slide(html=fixture.html, notes=notes, transition=transition))
    return deck.render(Png(), Pptx())


def _render_reverse_html(html: HtmlPresentation) -> Render:
    return render_html_roundtrip(html)


def _validate_forward_visual(
    fixture: CapabilityFixture,
    source: Any,
    candidates: list[bytes],
    out_dir: Path | None = None,
    *,
    report_scores: bool = False,
) -> tuple[str, ...]:
    global_floor = fixture.visual.source_to_pptx_min_similarity
    regional_floor = fixture.visual.source_to_pptx_min_regional_similarity
    focused_floor = fixture.visual.source_to_pptx_min_focused_similarity
    structural_floor = fixture.visual.source_to_pptx_min_structural_similarity
    if all(
        floor is None for floor in (global_floor, regional_floor, focused_floor, structural_floor)
    ):
        return ()
    if len(source.pngs) != len(candidates):
        return (f"forward visual page count {len(candidates)} != source {len(source.pngs)}",)

    errors: list[str] = []
    for index, (reference, candidate) in enumerate(zip(source.pngs, candidates, strict=True)):
        report = compare(reference, candidate, heatmap=out_dir is not None)
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = f"{fixture.id}-slide{index}"
            (out_dir / f"{stem}-source.png").write_bytes(reference)
            (out_dir / f"{stem}-libreoffice-raw.png").write_bytes(candidate)
            (out_dir / f"{stem}-libreoffice.png").write_bytes(
                align_candidate_png(reference, candidate)
            )
            if report.diff_png is not None:
                (out_dir / f"{stem}-libreoffice-diff.png").write_bytes(report.diff_png)
        if global_floor is not None and report.similarity < global_floor:
            errors.append(
                f"forward slide {index} global similarity {report.similarity:.3f} "
                f"< expected {global_floor:.3f}"
            )
        if regional_floor is not None and report.regional_similarity < regional_floor:
            errors.append(
                f"forward slide {index} regional similarity {report.regional_similarity:.3f} "
                f"< expected {regional_floor:.3f}"
            )
        if focused_floor is not None and report.focused_similarity < focused_floor:
            errors.append(
                f"forward slide {index} focused similarity {report.focused_similarity:.3f} "
                f"< expected {focused_floor:.3f}"
            )
        if structural_floor is not None and report.structural_similarity < structural_floor:
            errors.append(
                f"forward slide {index} structural similarity "
                f"{report.structural_similarity:.3f} < expected {structural_floor:.3f}"
            )
        if report_scores:
            print(
                f"     libreoffice slide{index}: global {report.similarity:.3f}, "
                f"regional {report.regional_similarity:.3f}, "
                f"focused {report.focused_similarity:.3f}, "
                f"structural {report.structural_similarity:.3f}"
            )
    return tuple(errors)


def _validate_reverse_visual(
    fixture: CapabilityFixture,
    source_pngs: tuple[bytes, ...],
    reverse: Any,
    out_dir: Path | None = None,
    *,
    report_scores: bool = False,
) -> tuple[str, ...]:
    global_floor = fixture.visual.pptx_to_html_min_similarity
    regional_floor = fixture.visual.pptx_to_html_min_regional_similarity
    focused_floor = fixture.visual.pptx_to_html_min_focused_similarity
    structural_floor = fixture.visual.pptx_to_html_min_structural_similarity
    if all(
        floor is None for floor in (global_floor, regional_floor, focused_floor, structural_floor)
    ):
        return ()
    if len(source_pngs) != len(reverse.pngs):
        return (f"reverse visual page count {len(reverse.pngs)} != source {len(source_pngs)}",)

    indices = fixture.visual.pptx_to_html_slide_indices or tuple(range(len(source_pngs)))
    invalid = tuple(index for index in indices if index >= len(source_pngs))
    if invalid:
        return (f"reverse visual slide indices out of range: {invalid}",)

    errors: list[str] = []
    for index in indices:
        reference = source_pngs[index]
        candidate = reverse.pngs[index]
        report = compare(reference, candidate, heatmap=out_dir is not None)
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = f"{fixture.id}-slide{index}"
            (out_dir / f"{stem}-source.png").write_bytes(reference)
            (out_dir / f"{stem}-reverse-raw.png").write_bytes(candidate)
            (out_dir / f"{stem}-reverse.png").write_bytes(align_candidate_png(reference, candidate))
            if report.diff_png is not None:
                (out_dir / f"{stem}-reverse-diff.png").write_bytes(report.diff_png)
        if global_floor is not None and report.similarity < global_floor:
            errors.append(
                f"reverse slide {index} global similarity {report.similarity:.3f} "
                f"< expected {global_floor:.3f}"
            )
        if regional_floor is not None and report.regional_similarity < regional_floor:
            errors.append(
                f"reverse slide {index} regional similarity {report.regional_similarity:.3f} "
                f"< expected {regional_floor:.3f}"
            )
        if focused_floor is not None and report.focused_similarity < focused_floor:
            errors.append(
                f"reverse slide {index} focused similarity {report.focused_similarity:.3f} "
                f"< expected {focused_floor:.3f}"
            )
        if structural_floor is not None and report.structural_similarity < structural_floor:
            errors.append(
                f"reverse slide {index} structural similarity "
                f"{report.structural_similarity:.3f} < expected {structural_floor:.3f}"
            )
        if report_scores:
            print(
                f"     reverse slide{index}: global {report.similarity:.3f}, "
                f"regional {report.regional_similarity:.3f}, "
                f"focused {report.focused_similarity:.3f}, "
                f"structural {report.structural_similarity:.3f}"
            )
    return tuple(errors)


def _validate_convergence_visual(
    fixture: CapabilityFixture,
    previous: Any,
    candidate: Any,
    cycle: int,
    out_dir: Path | None = None,
    *,
    report_scores: bool = False,
) -> tuple[str, ...]:
    global_floor = fixture.roundtrip.min_convergence_similarity
    regional_floor = fixture.roundtrip.min_convergence_regional_similarity
    focused_floor = fixture.roundtrip.min_convergence_focused_similarity
    structural_floor = fixture.roundtrip.min_convergence_structural_similarity
    if all(
        floor is None for floor in (global_floor, regional_floor, focused_floor, structural_floor)
    ):
        return ()
    if not previous.pngs or not candidate.pngs:
        return ("convergence render produced no PNGs",)
    if len(previous.pngs) != len(candidate.pngs):
        return (f"convergence page count {len(candidate.pngs)} != previous {len(previous.pngs)}",)

    indices = fixture.roundtrip.slide_indices or tuple(range(len(previous.pngs)))
    invalid = tuple(index for index in indices if index >= len(previous.pngs))
    if invalid:
        return (f"convergence slide indices out of range: {invalid}",)

    errors: list[str] = []
    for index in indices:
        reference = previous.pngs[index]
        current = candidate.pngs[index]
        report = compare(reference, current, heatmap=out_dir is not None)
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = f"{fixture.id}-cycle{cycle}-slide{index}"
            (out_dir / f"{stem}-previous.png").write_bytes(reference)
            (out_dir / f"{stem}-current-raw.png").write_bytes(current)
            (out_dir / f"{stem}-current.png").write_bytes(align_candidate_png(reference, current))
            if report.diff_png is not None:
                (out_dir / f"{stem}-diff.png").write_bytes(report.diff_png)
        scores = (
            ("global", report.similarity, global_floor),
            ("regional", report.regional_similarity, regional_floor),
            ("focused", report.focused_similarity, focused_floor),
            ("structural", report.structural_similarity, structural_floor),
        )
        for name, actual, floor in scores:
            if floor is not None and actual < floor:
                errors.append(
                    f"cycle {cycle} slide {index} {name} convergence {actual:.3f} "
                    f"< expected {floor:.3f}"
                )
        if report_scores:
            print(
                f"     cycle{cycle} slide{index}: global {report.similarity:.3f}, "
                f"regional {report.regional_similarity:.3f}, "
                f"focused {report.focused_similarity:.3f}, "
                f"structural {report.structural_similarity:.3f}"
            )
    return tuple(errors)


def _validate_fixture(
    fixture: CapabilityFixture,
    out_dir: Path | None = None,
    *,
    forward_visual_available: bool,
    report_scores: bool = False,
) -> tuple[str, ...]:
    errors: list[str] = []
    source_pptx = fixture.pptx
    forward: Render | None = None
    source_pptx_pngs: tuple[bytes, ...] = fixture.reverse_render_pngs

    if fixture.direction in (CapabilityDirection.FORWARD, CapabilityDirection.BOTH):
        forward = _render_forward(fixture)
        errors.extend(f"forward: {error}" for error in validate_capability(fixture, forward))
        source_pptx = forward.pptx
        has_forward_threshold = (
            fixture.visual.source_to_pptx_min_similarity is not None
            or fixture.visual.source_to_pptx_min_regional_similarity is not None
            or fixture.visual.source_to_pptx_min_focused_similarity is not None
            or fixture.visual.source_to_pptx_min_structural_similarity is not None
        )
        if has_forward_threshold and forward_visual_available:
            if source_pptx is None:
                errors.append("forward visual: fixture produced no PPTX source")
            else:
                candidates = render_pptx_to_pngs(source_pptx)
                source_pptx_pngs = tuple(candidates)
                errors.extend(
                    f"visual: {error}"
                    for error in _validate_forward_visual(
                        fixture,
                        forward,
                        candidates,
                        out_dir,
                        report_scores=report_scores,
                    )
                )

    if fixture.direction in (CapabilityDirection.REVERSE, CapabilityDirection.BOTH):
        if source_pptx is None:
            errors.append("reverse: fixture produced no PPTX source")
            return tuple(errors)
        has_reverse_threshold = (
            fixture.visual.pptx_to_html_min_similarity is not None
            or fixture.visual.pptx_to_html_min_regional_similarity is not None
            or fixture.visual.pptx_to_html_min_focused_similarity is not None
            or fixture.visual.pptx_to_html_min_structural_similarity is not None
        )
        if has_reverse_threshold and forward_visual_available and not source_pptx_pngs:
            source_pptx_pngs = tuple(render_pptx_to_pngs(source_pptx))
        reverse = Deck.open(
            source_pptx,
            previews=source_pptx_pngs or None,
        ).to_html()
        errors.extend(
            f"reverse: {error}" for error in validate_reverse_capability(fixture, reverse)
        )
        previous_roundtrip: Render | None = None
        for cycle in range(1, fixture.roundtrip.cycles + 1):
            roundtrip = _render_reverse_html(reverse)
            errors.extend(
                f"roundtrip cycle {cycle}: {error}"
                for error in validate_roundtrip_capability(fixture, roundtrip)
            )
            if cycle == 1:
                source_pngs: tuple[bytes, ...] = forward.pngs if forward is not None else ()
                if not source_pngs and has_reverse_threshold:
                    source_pngs = source_pptx_pngs
                if source_pngs:
                    errors.extend(
                        f"visual: {error}"
                        for error in _validate_reverse_visual(
                            fixture,
                            source_pngs,
                            roundtrip,
                            out_dir,
                            report_scores=report_scores,
                        )
                    )
            elif previous_roundtrip is not None:
                errors.extend(
                    f"convergence: {error}"
                    for error in _validate_convergence_visual(
                        fixture,
                        previous_roundtrip,
                        roundtrip,
                        cycle,
                        out_dir,
                        report_scores=report_scores,
                    )
                )
            previous_roundtrip = roundtrip
            if cycle < fixture.roundtrip.cycles:
                if roundtrip.pptx is None:
                    errors.append(f"roundtrip cycle {cycle}: produced no PPTX for next cycle")
                    break
                reverse = Deck.open(
                    roundtrip.pptx,
                    previews=roundtrip.pngs or None,
                ).to_html()
                errors.extend(
                    f"reverse cycle {cycle + 1}: {error}"
                    for error in validate_reverse_capability(fixture, reverse)
                )

    return tuple(errors)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=Path("capabilities/pptx"))
    parser.add_argument("--out", type=Path, default=Path("out/capabilities"))
    parser.add_argument(
        "--require-backend",
        action="store_true",
        help="fail when LibreOffice/poppler is unavailable for forward visual checks",
    )
    args = parser.parse_args(argv)

    fixtures = load_capabilities(args.fixtures)
    if not fixtures:
        print(f"no capability fixtures found under {args.fixtures}", file=sys.stderr)
        return 1

    forward_visual_available = has_libreoffice() and has_poppler()
    if not forward_visual_available:
        message = "LibreOffice/poppler unavailable; forward capability visuals skipped"
        if args.require_backend:
            print(message, file=sys.stderr)
            return 2
        print(message, file=sys.stderr)

    failures = 0
    for fixture in fixtures:
        errors: tuple[str, ...] = ()
        for attempt in range(2):
            try:
                errors = _validate_fixture(
                    fixture,
                    args.out,
                    forward_visual_available=forward_visual_available,
                    report_scores=True,
                )
                break
            except Exception as exc:  # CLI boundary: retry transport errors; report and continue.
                if attempt == 0 and _is_transient_render_error(exc):
                    print(f"retry {fixture.id}: transient browser capture failure", file=sys.stderr)
                    continue
                errors = (f"raised {type(exc).__name__}: {exc}",)
                break
        if errors:
            failures += 1
            print(f"FAIL {fixture.id}")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"ok   {fixture.id} ({fixture.direction})")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
