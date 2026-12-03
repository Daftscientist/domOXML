"""Charts authored from the Python API: native chart parts, both directions."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from domoxml import Deck, Slide
from domoxml.core.chart_author import chart_part_xml, parse_chart_spec
from domoxml.core.ir.model import PreservedNode
from domoxml.presentation import pptx_to_html
from domoxml.slides.read import read_pptx_result
from domoxml.spec import Chart, Pptx, Series

_COLUMN = {
    "type": "column",
    "title": "Revenue",
    "categories": ["Q1", "Q2", "Q3"],
    "series": [
        {"name": "2025", "values": [12, 19, 14], "color": "#4472c4"},
        {"name": "2026", "values": [15, 21, 18]},
    ],
}


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps({"type": "radar", "categories": ["a"], "series": [{"values": [1]}]}),
        json.dumps({"type": "bar", "categories": ["a", "b"], "series": [{"values": [1]}]}),
        json.dumps({"type": "bar", "categories": ["a"], "series": [{"values": ["x"]}]}),
        json.dumps(
            {"type": "pie", "categories": ["a"], "series": [{"values": [1]}, {"values": [2]}]}
        ),
    ],
)
def test_a_malformed_spec_is_not_a_chart(raw: str) -> None:
    assert parse_chart_spec(raw) is None


def test_a_spec_becomes_a_chart_part_with_its_series_literals_and_colours() -> None:
    spec = parse_chart_spec(json.dumps(_COLUMN))
    assert spec is not None

    xml = chart_part_xml(spec).decode()

    assert "<c:barChart>" in xml and '<c:barDir val="col"/>' in xml
    assert xml.count("<c:ser>") == 2 and "4472C4" in xml
    assert "<c:v>Revenue</c:v>" not in xml and ">Revenue<" in xml
    assert "<c:v>19.0</c:v>" in xml and "<c:legend>" in xml


def _revenue_chart() -> Chart:
    return Chart.column(
        "#revenue",
        title="Revenue",
        categories=("Q1", "Q2", "Q3"),
        series=(
            Series("2025", (12, 19, 14), color="#4472c4"),
            Series("2026", (15, 21, 18)),
        ),
    )


@pytest.mark.integration
def test_a_chart_on_an_element_becomes_a_native_chart_and_reads_back_as_one() -> None:
    deck = Deck()
    deck.add(
        Slide(
            '<div id="revenue" style="position:absolute;left:40px;top:30px;'
            'width:580px;height:300px"></div>',
            charts=(_revenue_chart(),),
        )
    )
    package_bytes = deck.render(Pptx()).pptx
    assert package_bytes is not None
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as package:
        names = package.namelist()
        assert any(n.startswith("ppt/charts/chart") for n in names)
        assert "graphicFrame" in package.read("ppt/slides/slide1.xml").decode()
    back = read_pptx_result(package_bytes)
    [read] = back.slides[0].contents
    assert isinstance(read, PreservedNode) and read.fallback is not None
    html = pptx_to_html(package_bytes).slides[0].html.lower()
    assert "<svg" in html or (read.fallback is not None and read.fallback.svg_data)


@pytest.mark.integration
def test_a_turned_chart_block_is_not_placed_upright() -> None:
    deck = Deck()
    deck.add(
        Slide(
            '<div id="revenue" style="position:absolute;left:40px;top:30px;width:580px;'
            'height:300px;transform:rotate(10deg)"></div>',
            charts=(_revenue_chart(),),
        )
    )
    package_bytes = deck.render(Pptx()).pptx
    assert package_bytes is not None
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as package:
        assert not any(name.startswith("ppt/charts/chart") for name in package.namelist())


def test_the_chart_ships_an_embedded_workbook_its_series_refer_to() -> None:
    import io
    import zipfile
    from xml.etree.ElementTree import fromstring

    from domoxml.core.chart_author import chart_payload
    from domoxml.core.ir.model import Box

    spec = parse_chart_spec(json.dumps(_COLUMN))
    assert spec is not None

    payload = chart_payload(spec, Box(x=0, y=0, width=9_000_000, height=4_000_000))

    chart = next(p for p in payload.parts if p.name.endswith(".xml"))
    book = next(p for p in payload.parts if p.name.endswith(".xlsx"))
    assert chart.relationships[0].target == book.name
    xml = chart.data.decode()
    assert "<c:externalData" in xml and "Sheet1!$B$2:$B$4" in xml and "Sheet1!$C$1" in xml
    with zipfile.ZipFile(io.BytesIO(book.data)) as workbook:
        sheet = fromstring(workbook.read("xl/worksheets/sheet1.xml"))
    cells = {c.get("r"): "".join(c.itertext()) for c in sheet.iter() if c.tag.endswith("}c")}
    assert cells["B1"] == "2025" and cells["A3"] == "Q2" and cells["C4"] == "18.0"


def test_identical_specs_give_identical_workbook_bytes() -> None:
    import time

    from domoxml.core.chart_author import workbook_bytes

    spec = parse_chart_spec(json.dumps(_COLUMN))
    assert spec is not None

    first = workbook_bytes(spec)
    time.sleep(2.1)

    assert workbook_bytes(spec) == first


_ONE_SERIES = '"series":[{"values":[%s]}]'


@pytest.mark.parametrize(
    "raw",
    [
        '{"type":"bar","categories":["a"],' + _ONE_SERIES % "1e999" + "}",
        '{"type":"bar","categories":["a"],' + _ONE_SERIES % ("9" * 400) + "}",
        '{"type":"bar","categories":["a"],' + _ONE_SERIES % "NaN" + "}",
        json.dumps({"type": "bar", "categories": ["a"] * 1001, "series": [{"values": [1] * 1001}]}),
        json.dumps({"type": "bar", "categories": ["a" * 256], "series": [{"values": [1]}]}),
        json.dumps(
            {"type": "bar", "categories": ["a"], "series": [{"name": "n" * 256, "values": [1]}]}
        ),
        json.dumps({"type": "bar", "categories": ["a"], "series": [{"values": [1]}] * 51}),
    ],
)
def test_overflowing_non_finite_or_oversized_specs_are_not_charts(raw: str) -> None:
    assert parse_chart_spec(raw) is None
