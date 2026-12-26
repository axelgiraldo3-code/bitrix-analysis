"""Pruebas de las funciones puras del dashboard: períodos, KPIs y gráficos."""

import json
from datetime import date

import pandas as pd
import pytest

from utils import charts, kpis, periods


# --- períodos -----------------------------------------------------------------
@pytest.mark.parametrize(
    "ym, delta, expected",
    [
        ("2026-10", -1, "2026-09"),
        ("2026-01", -1, "2025-12"),
        ("2026-12", 1, "2027-01"),
    ],
)
def test_shift_months(ym, delta, expected):
    assert periods.shift_months(ym, delta) == expected


@pytest.mark.parametrize(
    "start, end, kind, expected",
    [
        (date(2026, 10, 1), date(2026, 10, 31), "Mes", (date(2026, 9, 1), date(2026, 9, 30))),
        (date(2026, 1, 1), date(2026, 3, 31), "Trimestre", (date(2025, 10, 1), date(2025, 12, 31))),
        (date(2026, 7, 1), date(2026, 9, 30), "Trimestre", (date(2026, 4, 1), date(2026, 6, 30))),
        (date(2026, 1, 1), date(2026, 12, 31), "Año", (date(2025, 1, 1), date(2025, 12, 31))),
        (
            date(2026, 10, 5),
            date(2026, 10, 14),
            "Rango personalizado",
            (date(2026, 9, 25), date(2026, 10, 4)),
        ),
    ],
)
def test_previous_period(start, end, kind, expected):
    assert periods.previous_period(start, end, kind) == expected


def test_month_labels():
    assert periods.month_label("2026-10") == "oct-26"
    assert periods.month_label("2026-09", full=True) == "Septiembre 2026"


def test_period_object():
    q4 = periods.Period("Trimestre", date(2026, 10, 1), date(2026, 12, 31))
    assert q4.months == ["2026-10", "2026-11", "2026-12"]
    assert q4.months_to_date(date(2026, 11, 17)) == ["2026-10", "2026-11"]
    assert q4.cutoff(date(2026, 11, 17)) == date(2026, 11, 17)
    assert q4.previous == periods.Period("Trimestre", date(2026, 7, 1), date(2026, 9, 30))
    assert (q4.label(), q4.noun, q4.slug) == ("T4 2026", "trimestre", "2026-T4")
    assert q4.phrase == "el cuarto trimestre de 2026"
    oct_ = periods.Period("Mes", date(2026, 10, 1), date(2026, 10, 31))
    assert (oct_.label(), oct_.label(short=True), oct_.slug) == (
        "Octubre 2026",
        "oct-26",
        "2026-10",
    )
    assert oct_.is_month and oct_.year_month == "2026-10"
    rng = periods.Period("Rango personalizado", date(2026, 9, 28), date(2026, 10, 3))
    assert rng.months == ["2026-09", "2026-10"] and rng.noun == "período"
    future = periods.Period("Año", date(2030, 1, 1), date(2030, 12, 31))
    assert future.months_to_date(date(2026, 11, 17)) == []


def test_weekday_counts_between():
    from utils.trends import weekday_counts_between

    dts = pd.Series(
        pd.to_datetime(
            ["2026-09-28 10:00", "2026-10-05 09:00", "2026-10-06 11:00", "2026-11-02 08:00"]
        )
    )
    # Lunes 28-09 al sábado 10-10: dos lunes y un martes con consultas; el 02-11 queda afuera
    totals, n_days = weekday_counts_between(dts, date(2026, 9, 28), date(2026, 10, 10))
    assert totals == [2, 1, 0, 0, 0, 0, 0]
    assert n_days == [2, 2, 2, 2, 2, 2, 1]
    # En curso: los días se cuentan hasta hoy
    _, n_days = weekday_counts_between(
        dts, date(2026, 9, 28), date(2026, 10, 10), today=date(2026, 9, 30)
    )
    assert n_days == [1, 1, 1, 0, 0, 0, 0]


# --- KPIs ---------------------------------------------------------------------
def test_delta_positive_indicator():
    kw = kpis.delta_kwargs(10, 7, kpis.UP_GOOD, vs="vs. sep-26")
    assert kw == {"delta": "+3", "delta_color": "normal", "delta_description": "vs. sep-26"}


def test_delta_negative_indicator_is_inverse():
    kw = kpis.delta_kwargs(27.5, 30.1, kpis.DOWN_GOOD, unit=" p.p.", decimals=1)
    assert kw["delta"] == "-2,6 p.p." and kw["delta_color"] == "inverse"


def test_delta_zero_and_missing_previous():
    assert kpis.delta_kwargs(5, 5, kpis.UP_GOOD)["delta"] == 0
    kw = kpis.delta_kwargs(5, None, kpis.UP_GOOD)
    assert kw["delta"] is None and kw["delta_description"] == kpis.NO_PREVIOUS


def test_category_kpi_reports_previous_leader():
    top, kw = kpis.category_kwargs(
        pd.Series(["Córdoba"] * 3 + ["Salta"]),
        pd.Series(["Salta"] * 2 + ["Córdoba"]),
        kpis.UP_GOOD,
        "consultas",
    )
    assert top == "Córdoba"
    assert kw["delta"] == "+2"
    assert kw["delta_description"] == "3 consultas · antes Salta"


def test_category_kpi_excludes_non_provinces():
    top, _ = kpis.category_kwargs(
        pd.Series(["Extranjero"] * 5 + ["Salta"]),
        None,
        kpis.UP_GOOD,
        "consultas",
        exclude={"Extranjero"},
    )
    assert top == "Salta"


# --- gráficos -------------------------------------------------------------------
def test_charts_are_json_and_have_svg_export():
    opts = [
        charts.donut(["A", "B"], [1, 2], ["#01498E", "#ffe5a0"], "f"),
        charts.hbar(["A", "B"], [3, 1], "#01498E", "f"),
        charts.stacked_bars(["x", "y"], [("A", [1, 0], "#01498E")], "f"),
    ]
    for opt in opts:
        json.dumps(opt)  # st.echarts_chart sólo acepta opciones JSON
        # El ícono de ECharts no se ve: descarga ``ui.echart`` a EXPORT_SIZE
        assert opt["toolbox"]["show"] is False
        assert charts.export_name(opt) == "f"
        assert "dataZoom" not in opt
    assert charts.export_name(charts.sparkline(["a", "b"], [1, 2], "#01498E")) is None
    w, h = charts.EXPORT_SIZE
    assert w / h == 4 / 3


def test_svg_safe_fonts_without_quotes():
    opts = [
        charts.stacked_bars(["x", "y"], [("A", [1, 2], "#01498E")], "f", y_name="N"),
        charts.heatmap(["0h"], ["Lun"], [(0, 0, 1)], "f"),
        charts.funnel(["A", "B"], [3, 1], ["#01498E", "#11734B"], "f"),
        charts.donut(["A", "B"], [1, 2], ["#01498E", "#11734B"], "f"),
    ]
    for opt in opts:
        safe = charts.svg_safe_fonts(opt)
        assert '"' not in charts.FONT
        assert safe["textStyle"]["fontFamily"] == charts.FONT
        assert safe["textStyle"]["color"] == opt["textStyle"]["color"]  # conserva el resto
        for key in ("xAxis", "yAxis"):
            if key in safe:
                assert safe[key]["axisLabel"]["fontFamily"] == charts.FONT
                assert safe[key]["nameTextStyle"]["fontFamily"] == charts.FONT
        for key in ("legend", "visualMap"):
            if key in safe:
                assert safe[key]["textStyle"]["fontFamily"] == charts.FONT
        json.dumps(safe)
    assert charts.svg_safe_fonts(opts[2])["series"][0]["label"]["fontFamily"] == charts.FONT
    assert "fontFamily" not in opts[0]["xAxis"]["axisLabel"]  # no modifica el original


def test_donut_labels_without_border():
    opt = charts.donut(["A", "B"], [1, 2], ["#01498E", "#ffe5a0"], "f")
    assert [d["label"]["textBorderWidth"] for d in opt["series"][0]["data"]] == [0, 0]


def test_labels_readable_on_their_color():
    from utils.branding import BITRIX_STAGE_COLORS, CLASSIFICATION_COLORS

    palette = [*CLASSIFICATION_COLORS.values(), *BITRIX_STAGE_COLORS.values()]
    for color in ["#ffe5a0", "#ee00ff", *palette]:
        assert charts.contrast_ratio(charts.label_color(color), color) >= 4.5


def test_stacked_bars_hide_zero_labels():
    opt = charts.stacked_bars(["x", "y"], [("A", [2, 0], "#01498E")], "f")
    data = opt["series"][0]["data"]
    assert data[0]["label"] == {"formatter": "100,0 %"} and data[1]["label"] == {"show": False}


def test_stacked_bars_no_white_border_and_hide_thin_labels():
    opt = charts.stacked_bars(["x"], [("A", [60], "#01498E"), ("B", [1], "#B10202")], "f")
    assert all("borderColor" not in s["itemStyle"] for s in opt["series"])
    assert opt["series"][1]["data"][0]["label"] == {"show": False}  # 1 de 61: muy fino
    assert opt["series"][0]["data"][0]["label"] == {"formatter": "98,4 %"}


def test_hbar_orders_largest_on_top():
    opt = charts.hbar(["Grande", "Chico"], [9, 1], "#01498E", "f")
    assert opt["yAxis"]["data"] == ["Chico", "Grande"]  # ECharts dibuja de abajo hacia arriba


def test_hbar_percent_over_given_total():
    labels = lambda opt: [d["label"]["formatter"] for d in opt["series"][0]["data"]]  # noqa: E731
    assert labels(charts.hbar(["A", "B"], [3, 1], "#01498E", "f")) == ["25,0 %", "75,0 %"]
    assert labels(charts.hbar(["A", "B"], [3, 1], "#01498E", "f", total=10)) == ["10,0 %", "30,0 %"]


def test_timeseries_missing_value_is_a_gap():
    opt = charts.timeseries(["a", "b", "c"], [("N", [1, None, 0], "#01498E")], "f")
    assert opt["series"][0]["data"] == [1.0, "-", 0.0]
    json.dumps(opt)


# --- página Dashboard ---------------------------------------------------------
def test_dashboard_monthly_totals():
    from views.dashboard import monthly_totals

    dic = periods.Period("Mes", date(2026, 12, 1), date(2026, 12, 31))
    bot = {"trend": {"total": [None, None, None, 5, 6, 7]}}
    deals = {"trend": {"n": [0, 1, 2, 3, 0, 5]}, "unread": {"2026-11"}}
    months, n_bot, n_deals = monthly_totals(bot, deals, dic, ["2026-12", "2026-11", "2026-10"])
    assert months[0] == "2026-07" and months[-1] == "2026-12"
    assert n_bot == [None, None, None, 5, 6, 7]
    assert n_deals == [0, 1, 2, 3, None, 5]  # noviembre no se pudo leer: hueco, no 0

    t1 = periods.Period("Trimestre", date(2026, 1, 1), date(2026, 3, 31))
    bot = {"df": pd.DataFrame({"_dt": pd.to_datetime(["2026-02-03", "2026-03-04", "2026-03-05"])})}
    deals = {"df": pd.DataFrame({"_cre_dt": pd.to_datetime(["2026-01-10"])}), "unread": set()}
    assert monthly_totals(bot, deals, t1, ["2026-03", "2026-02"]) == (
        ["2026-01", "2026-02", "2026-03"],
        [None, 1, 2],
        [1, 0, 0],
    )
    assert monthly_totals(None, None, t1, []) == (t1.months, [None] * 3, [None] * 3)


# --- cuota de Google Sheets y caché por antigüedad ----------------------------
def _quota_error():
    import gspread

    class _Resp:
        status_code = 429
        text = "Quota exceeded"

        def json(self):
            return {
                "error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}
            }

    return gspread.exceptions.APIError(_Resp())


def test_is_quota_error():
    from utils import sheets

    assert sheets.is_quota_error(_quota_error())
    assert not sheets.is_quota_error(ValueError("429"))


def test_read_months_batch_splits_past_and_current(monkeypatch):
    from utils import sheets

    now = date.today()
    current = f"{now.year:04d}-{now.month:02d}"
    calls = {}
    monkeypatch.setattr(
        sheets,
        "_read_batch_past",
        lambda yms, kind: calls.setdefault("past", yms) and {y: y for y in yms},
    )
    monkeypatch.setattr(
        sheets,
        "_read_batch_current",
        lambda yms, kind: calls.setdefault("current", yms) and {y: y for y in yms},
    )
    out = sheets.read_months_batch(("2020-01", current), "Bitrix")
    assert calls == {"past": ("2020-01",), "current": (current,)}
    assert list(out) == ["2020-01", current]


def test_bitrix_period_quota_is_a_warning(monkeypatch):
    from utils import data, sheets

    def boom(*a, **kw):
        raise _quota_error()

    monkeypatch.setattr(sheets, "read_months_batch", boom)
    monkeypatch.setattr(data.st, "session_state", {})
    df, sources, warns = data.load_bitrix_period(("2026-01", "2026-02", "2026-03"))
    assert df.empty and set(sources.values()) == {"error"}
    assert warns == [data.SHEETS_QUOTA_WARNING]
