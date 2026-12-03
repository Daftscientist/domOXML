"""Entrance animations: p:timing, the IR and CSS, both directions."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from domoxml.core.html import serialize_canvas
from domoxml.core.ir import extract_slide
from domoxml.core.ir.model import Animation, Box, Rgba, ShapeNode, SlideIR, SolidFill
from domoxml.core.render import BrowserSession, compose_page
from domoxml.presentation import pptx_to_html
from domoxml.slides.pptx import build_pptx
from domoxml.slides.read import read_pptx_result
from domoxml.types import Theme

_UNIT = 9525


def _box(node_id: str, x: int) -> ShapeNode:
    return ShapeNode(
        node_id=node_id,
        box=Box(x=x * _UNIT, y=100 * _UNIT, width=100 * _UNIT, height=80 * _UNIT),
        geom="rect",
        fill=SolidFill(color=Rgba(r=0, g=100, b=200)),
    )


def _slide(*animations: Animation) -> SlideIR:
    return SlideIR(
        width=1280 * _UNIT,
        height=720 * _UNIT,
        contents=(_box("a", 100), _box("b", 300), _box("c", 500)),
        animations=animations,
    )


_PLAN = (
    Animation(target="a", effect="fade", step=0, duration_ms=400),
    Animation(target="b", effect="appear", step=1),
    Animation(target="c", effect="fade", step=1, delay_ms=300, duration_ms=800),
)


def test_effects_become_click_steps_in_the_slides_timing_and_read_back() -> None:
    deck = build_pptx([_slide(*_PLAN)], faces=[])

    with zipfile.ZipFile(io.BytesIO(deck)) as package:
        xml = package.read("ppt/slides/slide1.xml").decode()
    back = read_pptx_result(deck).slides[0].animations

    assert 'presetClass="entr"' in xml and 'nodeType="clickEffect"' in xml
    assert xml.count('delay="indefinite"') == 1  # one click step
    assert [(a.effect, a.step, a.delay_ms, a.duration_ms) for a in back] == [
        ("fade", 0, 0, 400),
        ("appear", 1, 0, 1),
        ("fade", 1, 300, 800),
    ]


def test_animations_ride_on_the_html_elements_and_survive_a_pptx_round_trip() -> None:
    html = serialize_canvas([_slide(*_PLAN)]).slides[0].html

    assert "data-animate" not in html
    assert "@keyframes dx-fade-in{from{opacity:0}to{opacity:1}}" in html
    assert "@keyframes dx-appear{from{opacity:0}to{opacity:1}}" in html
    assert "dx-fade-in 400ms;" in html or "dx-fade-in 400ms}" in html
    assert "--dx-step:0" in html
    assert "dx-fade-in 800ms 300ms;" in html or "dx-fade-in 800ms 300ms}" in html
    assert "--dx-step:1" in html


def test_a_real_decks_fades_become_ir_animations_instead_of_preserved_timing() -> None:
    path = Path("/home/leo/officecli-reference/OfficeCLI/examples/Cat-Secret-Life.pptx")
    if not path.exists():
        pytest.skip("local corpus deck is not available")

    result = read_pptx_result(path.read_bytes())

    animated = [s for s in result.slides if s.animations]
    assert animated and all(a.effect == "fade" for s in animated for a in s.animations)
    assert not any("p:timing" in w.message for w in result.warnings)
    html = pptx_to_html(path.read_bytes())
    fragment = html.slides[2].html
    assert "data-animate" not in fragment
    assert fragment.count("dx-fade-in") == len(animated[0].animations) + 1


def test_timing_with_other_effects_stays_preserved_source() -> None:
    deck = build_pptx([_slide(*_PLAN)], faces=[])
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(deck)) as zin, zipfile.ZipFile(patched, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace(b'presetClass="entr"', b'presetClass="emph"', 1)
            zout.writestr(item, data)

    result = read_pptx_result(patched.getvalue())

    assert result.slides[0].animations == ()
    assert any("p:timing" in w.message for w in result.warnings)


@pytest.mark.integration
async def test_data_animate_on_html_elements_becomes_pptx_timing() -> None:
    html = (
        "<style>@keyframes dx-fade-in{from{opacity:0}to{opacity:1}}"
        "@keyframes dx-appear{from{opacity:0}to{opacity:1}}"
        "#fade{animation:dx-fade-in 700ms both;--dx-step:1}"
        "#appear{animation:dx-appear 500ms both;--dx-step:0}</style>"
        "<div id='fade' style='position:absolute;left:100px;top:100px;width:200px;height:100px;"
        "background:#08f'></div>"
        "<div id='appear' style='position:absolute;left:400px;top:100px;width:200px;"
        "height:100px;background:#c20'></div>"
    )
    page = compose_page(html, css=None, theme=Theme(), width_px=1280, height_px=720)
    async with BrowserSession() as session:
        rendered = await session.render(page, width=1280, height=720)

    slide = extract_slide(rendered).slide

    assert [(a.effect, a.step, a.duration_ms) for a in slide.animations] == [
        ("fade", 1, 700),
        ("appear", 0, 500),
    ]
    back = read_pptx_result(build_pptx([slide], faces=[])).slides[0].animations
    # PowerPoint plays by step, so the start-of-slide effect comes first.
    assert [(a.effect, a.step) for a in back] == [("appear", 0), ("fade", 1)]


def test_a_gap_in_click_steps_closes_up_instead_of_skipping_a_click() -> None:
    plan = (Animation(target="a", step=1), Animation(target="b", step=3))
    deck = build_pptx([_slide(*plan)], faces=[])

    back = read_pptx_result(deck).slides[0].animations

    assert [a.step for a in back] == [1, 2]


def _with_timing(xml_edit: tuple[bytes, bytes]) -> bytes:
    deck = build_pptx([_slide(*_PLAN)], faces=[])
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(deck)) as zin, zipfile.ZipFile(patched, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace(*xml_edit, 1)
            zout.writestr(item, data)
    return patched.getvalue()


def test_timing_with_a_second_sequence_or_paragraph_targets_stays_preserved_source() -> None:
    second = _with_timing(
        (
            b"</p:seq></p:childTnLst>",
            b'</p:seq><p:seq concurrent="1" nextAc="seek"><p:cTn id="99" dur="indefinite"'
            b' nodeType="interactiveSeq"><p:childTnLst/></p:cTn></p:seq></p:childTnLst>',
        )
    )
    paragraph = _with_timing(
        (
            b'<p:spTgt spid="2"/>',
            b'<p:spTgt spid="2"><p:txEl><p:pRg st="0" end="0"/></p:txEl></p:spTgt>',
        )
    )

    for deck in (second, paragraph):
        result = read_pptx_result(deck)
        assert result.slides[0].animations == ()
        assert any("p:timing" in w.message for w in result.warnings)


def test_exit_effects_hide_the_shape_and_read_back_as_exits() -> None:
    plan = (
        Animation(target="a", effect="disappear", step=1),
        Animation(target="b", effect="fade-out", step=1, delay_ms=200, duration_ms=600),
        Animation(target="c", effect="fade", step=0),
    )

    deck = build_pptx([_slide(*plan)], faces=[])

    with zipfile.ZipFile(io.BytesIO(deck)) as package:
        xml = package.read("ppt/slides/slide1.xml").decode()
    back = read_pptx_result(deck).slides[0].animations
    assert xml.count('presetClass="exit"') == 2 and 'val="hidden"' in xml
    assert 'transition="out" filter="fade"' in xml
    assert [(a.effect, a.step, a.delay_ms, a.duration_ms) for a in back] == [
        ("fade", 0, 0, 500),
        ("disappear", 1, 0, 1),
        ("fade-out", 1, 200, 600),
    ]
    html = serialize_canvas([_slide(*plan)]).slides[0].html
    assert "dx-fade-out" in html and "dx-disappear" in html
    assert "data-animate" not in html


def test_a_shape_with_an_entrance_and_an_exit_keeps_both_through_html_and_pptx() -> None:
    plan = (
        Animation(target="a", effect="appear", step=1),
        Animation(target="a", effect="fade-out", step=2, delay_ms=100, duration_ms=300),
    )
    html = serialize_canvas([_slide(*plan)]).slides[0].html

    assert "dx-appear 500ms,dx-fade-out 300ms 100ms" in html
    assert "--dx-step:1,2" in html
    assert "data-animate" not in html
    back = read_pptx_result(build_pptx([_slide(*plan)], faces=[])).slides[0].animations
    assert [(a.target, a.effect, a.step, a.delay_ms, a.duration_ms) for a in back] == [
        ("a", "appear", 1, 0, 1),
        ("a", "fade-out", 2, 100, 300),
    ]


@pytest.mark.integration
async def test_space_separated_data_animate_lists_become_several_effects_on_one_shape() -> None:
    html = (
        "<style>@keyframes dx-appear{from{opacity:0}to{opacity:1}}"
        "@keyframes dx-fade-out{from{opacity:1}to{opacity:0}}"
        "#box{animation:dx-appear 1ms both,dx-fade-out 400ms both;--dx-step:1,2}</style>"
        "<div id='box' style='position:absolute;left:100px;top:100px;"
        "width:200px;height:100px;background:#08f'></div>"
    )
    page = compose_page(html, css=None, theme=Theme(), width_px=1280, height_px=720)
    async with BrowserSession() as session:
        rendered = await session.render(page, width=1280, height=720)

    slide = extract_slide(rendered).slide

    assert [(a.effect, a.step, a.duration_ms) for a in slide.animations] == [
        ("appear", 1, 1),
        ("fade-out", 2, 400),
    ]


def test_the_slides_effect_order_survives_effects_interleaved_across_shapes() -> None:
    plan = (
        Animation(target="a", effect="appear", step=1),
        Animation(target="b", effect="appear", step=1),
        Animation(target="a", effect="fade-out", step=1),
    )
    html = serialize_canvas([_slide(*plan)]).slides[0].html

    assert "--dx-order:0,2" in html and "--dx-order:1" in html
    assert "data-animate" not in html


@pytest.mark.integration
async def test_extraction_restores_the_slide_wide_effect_order() -> None:
    html = (
        "<style>@keyframes dx-appear{from{opacity:0}to{opacity:1}}"
        "@keyframes dx-fade-out{from{opacity:1}to{opacity:0}}"
        "#a{animation:dx-appear 1ms both,dx-fade-out 1ms both;--dx-step:1,1;--dx-order:0,2}"
        "#b{animation:dx-appear 1ms both;--dx-step:1;--dx-order:1}</style>"
        "<div id='a' style='position:absolute;left:100px;top:100px;width:200px;height:100px;"
        "background:#08f'></div>"
        "<div id='b' style='position:absolute;left:400px;top:100px;width:200px;height:100px;"
        "background:#c20'></div>"
    )
    page = compose_page(html, css=None, theme=Theme(), width_px=1280, height_px=720)
    async with BrowserSession() as session:
        rendered = await session.render(page, width=1280, height=720)

    slide = extract_slide(rendered).slide

    assert [a.effect for a in slide.animations] == ["appear", "appear", "fade-out"]
    targets = [a.target for a in slide.animations]
    assert targets[0] == targets[2] != targets[1]


def test_spin_and_grow_emphasis_round_trip_with_their_amounts() -> None:
    plan = (
        Animation(target="a", effect="spin", step=1, amount=180, duration_ms=1500),
        Animation(target="b", effect="grow", step=2, amount=125, duration_ms=800),
        Animation(target="c", effect="spin", step=3),
    )

    deck = build_pptx([_slide(*plan)], faces=[])

    with zipfile.ZipFile(io.BytesIO(deck)) as package:
        xml = package.read("ppt/slides/slide1.xml").decode()
    back = read_pptx_result(deck).slides[0].animations
    assert xml.count('presetClass="emph"') == 3
    assert 'animRot by="10800000"' in xml and 'by x="125000" y="125000"' in xml
    assert [(a.effect, a.amount, a.duration_ms) for a in back] == [
        ("spin", 180, 1500),
        ("grow", 125, 800),
        ("spin", 360, 500),
    ]
    html = serialize_canvas([_slide(*plan)]).slides[0].html
    assert "dx-spin" in html and "--dx-amount:180" in html
    assert "data-animate" not in html


def test_an_emphasis_effect_the_ir_does_not_model_stays_preserved_source() -> None:
    deck = build_pptx([_slide(Animation(target="a", effect="grow", step=1, amount=125))], faces=[])
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(deck)) as zin, zipfile.ZipFile(patched, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace(b'y="125000"', b'y="90000"', 1)  # a non-uniform scale
            zout.writestr(item, data)

    result = read_pptx_result(patched.getvalue())

    assert result.slides[0].animations == ()
    assert any("p:timing" in w.message for w in result.warnings)


def test_a_repeating_or_reversing_emphasis_stays_preserved_source() -> None:
    deck = build_pptx([_slide(Animation(target="a", effect="spin", step=1))], faces=[])
    patched = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(deck)) as zin, zipfile.ZipFile(patched, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace(
                    b'dur="500" fill="hold"/>', b'dur="500" fill="hold" autoRev="1"/>', 1
                )
            zout.writestr(item, data)

    result = read_pptx_result(patched.getvalue())

    assert result.slides[0].animations == ()
    assert any("p:timing" in w.message for w in result.warnings)


def test_a_fractional_amount_survives_the_html_round_trip() -> None:
    from domoxml.css_motion import _amount_at  # pyright: ignore[reportPrivateUsage]

    html = (
        serialize_canvas([_slide(Animation(target="a", effect="spin", amount=0.5))]).slides[0].html
    )
    assert "--dx-amount:0.5" in html
    assert _amount_at(["0.5", "90"], 0) == 0.5 and _amount_at(["0.5", "90"], 1) == 90
    assert _amount_at([], 0) == 0 and _amount_at(["x"], 0) == 0
