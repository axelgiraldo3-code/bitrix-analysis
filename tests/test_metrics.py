"""Pruebas de las métricas compartidas por las páginas y de la carga de
negocios con su período anterior (datos sintéticos, sin red)."""

from datetime import date

import pandas as pd

from utils import data, metrics


def _bot(classes, zone="Santa Fe", area="Máquinas") -> pd.DataFrame:
    return pd.DataFrame({"Clasificacion interna": classes, "Zona": zone, "Area": area})


def _deals(rows) -> pd.DataFrame:
    """rows = [(etapa, creación, movimiento, fuente, motivo), ...]"""
    df = pd.DataFrame(rows, columns=["Etapa", "_cre_dt", "_mov_dt", "Fuente", "Motivo de baja"])
    df["_cre_dt"], df["_mov_dt"] = pd.to_datetime(df["_cre_dt"]), pd.to_datetime(df["_mov_dt"])
    df["Zona"] = "Córdoba"
    return df


# --- consultas ----------------------------------------------------------------
def test_class_counts():
    t = metrics.class_counts(_bot(["SIN INTERES", "DERIVADO A BITRIX", "SIN INTERES"]))
    assert t.values.tolist() == [["SIN INTERES", 2, 66.7], ["DERIVADO A BITRIX", 1, 33.3]]


def test_pct_sin_interes():
    df = _bot(["SIN INTERES", "SIN RESPUESTAS", "SIN CLASIFICAR", "NECESIDAD INCOMPATIBLE"])
    assert metrics.pct_sin_interes(df) == 50.0
    assert metrics.pct_sin_interes(None) is None
    assert metrics.pct_sin_interes(df.iloc[:0]) is None


def test_bot_trends_month_without_reports_is_a_gap():
    history = [
        ("2026-10", _bot(["SIN INTERES", "VENTA DE REPUESTOS", "VENTA DE REPUESTOS"])),
        ("2026-11", None),
        ("2026-12", _bot(["SIN INTERES"])),
    ]
    out = metrics.bot_trends(history)
    assert out["_months"] == ["2026-10", "2026-11", "2026-12"]
    assert out["total"] == [3, None, 1]
    assert out["sin"] == [33.3, None, 100.0]
    assert out["zona"] == out["area"] == [3, None, 1]


# --- negocios -----------------------------------------------------------------
def test_deal_stats():
    s = metrics.deal_stats(
        _deals(
            [
                ("Cerrado Ganado", "2026-10-01", "2026-10-11", "RRSS", ""),
                ("Cerrado Perdido, motivo?", "2026-10-01", "2026-10-21", "RRSS", "Precio alto"),
                # Movimiento anterior a la creación: cuenta como cerrado, no en la vida
                ("Cerrado Perdido", "2026-10-09", "2026-10-01", "Correo", "Precio alto"),
                ("Ganado en Desarrollo", "2026-10-01", "2026-10-05", "Correo", ""),
                ("En negociación", "2026-10-01", "2026-10-05", "Correo", ""),
            ]
        )
    )
    assert (s["n"], s["en_curso"], s["cerrados"], s["ganados"]) == (5, 2, 3, 1)
    assert (s["vida"], s["n_vida"]) == (15.0, 2)
    assert s["motivo"].tolist() == ["Precio alto", "Precio alto"]


def test_deal_life_only_counts_closings_within_the_period():
    """Cerrados y ganados siguen contando la etapa actual; la vida, sólo lo que
    se cerró hasta el fin del período (ese día incluido)."""
    b = _deals(
        [
            ("Cerrado Ganado", "2026-10-21", "2026-10-31", "RRSS", ""),
            ("Cerrado Ganado", "2026-10-05", "2026-12-20", "RRSS", ""),
        ]
    )
    s = metrics.deal_stats(b, date(2026, 10, 31))
    assert (s["cerrados"], s["ganados"], s["vida"], s["n_vida"]) == (2, 2, 10.0, 1)


def test_deal_life_trend_uses_the_end_of_each_month(monkeypatch):
    b = _deals([("Cerrado Ganado", "2026-11-05", "2026-12-20", "Email", "")])
    monkeypatch.setattr(data, "deals_created_between", lambda s, e: (b, {}, []))
    _, _, monthly, months, _, _ = data.deals_with_previous("Mes", *DIC, *NOV)
    nov = monthly[months.index("2026-11")]
    assert (nov["cerrados"], nov["vida"]) == (1, None)


def test_lost_reasons_only_from_lost_deals():
    b = _deals(
        [
            ("Cerrado Perdido", "2026-10-01", "2026-10-02", "RRSS", "Precio alto"),
            ("Cerrado Perdido", "2026-10-01", "2026-10-02", "RRSS", " "),
            ("En negociación", "2026-10-01", "2026-10-02", "RRSS", "Precio alto"),  # reabierto
        ]
    )
    assert metrics.lost_reasons(b).tolist() == ["Precio alto"]


def test_deal_stats_empty():
    for empty in (None, pd.DataFrame()):
        s = metrics.deal_stats(empty)
        assert (s["n"], s["en_curso"], s["cerrados"], s["ganados"], s["n_vida"]) == (0,) * 5
        assert s["vida"] is None and s["fuente"].empty and s["zona"].empty and s["motivo"].empty


def test_deal_trends():
    a = metrics.deal_stats(_deals([("En negociación", "2026-10-01", "2026-10-02", "RRSS", "")]))
    b = metrics.deal_stats(_deals([("Cerrado Ganado", "2026-11-01", "2026-11-08", "RRSS", "")] * 2))
    out = metrics.deal_trends([a, b], ["2026-10", "2026-11"])
    assert out["_months"] == ["2026-10", "2026-11"]
    assert (out["n"], out["en_curso"], out["ganados"]) == ([1, 2], [1, 0], [0, 2])
    assert (out["vida"], out["fuente"], out["zona"]) == ([None, 7.0], [1, 2], [1, 2])
    assert metrics.deal_trends(None) == {}


def test_canonicalize_deals():
    raw = pd.DataFrame(
        {
            "Fuente": ["Email", None],
            "Motivo de baja": ["Sin respuesta inicial (no responde)", ""],
            "Origen": ["Anuncio de Instagram, campaña tornos CNC", None],
        }
    )
    out = metrics.canonicalize_deals(raw)
    assert out["Fuente"].tolist() == ["Correo", "Sin fuente"]
    assert out["Motivo de baja"].tolist() == ["Sin respuesta inicial", ""]
    assert out["Red"].tolist() == ["Instagram", ""]
    assert out["Campaña"].tolist() == ["Torno CNC", ""]
    assert raw["Fuente"].tolist()[0] == "Email"  # no modifica el original
    assert metrics.canonicalize_deals(None) is None


# --- carga con el período anterior --------------------------------------------
def _fake_created(monkeypatch, errors=()):
    """Un negocio por mes, creado el día 5; los meses de ``errors`` no se leen."""
    calls = []

    def created(start, end):
        calls.append((start, end))
        months = data.periods.year_months_spanning(start, end)
        ok = [m for m in months if m not in errors]
        df = _deals([("En negociación", f"{m}-05", f"{m}-06", "Email", "") for m in ok])
        sources = {m: "error" if m in errors else "snapshot" for m in months}
        return df, sources, ["cuota"] if set(months) & set(errors) else []

    monkeypatch.setattr(data, "deals_created_between", created)
    return calls


NOV, DIC = (date(2026, 11, 1), date(2026, 11, 30)), (date(2026, 12, 1), date(2026, 12, 31))


def test_deals_with_previous_month_reads_trend(monkeypatch):
    calls = _fake_created(monkeypatch)
    b, prev, monthly, months, _sources, warns = data.deals_with_previous("Mes", *DIC, *NOV)
    assert months == ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
    assert [m["n"] for m in monthly] == [1] * 6 and warns == []
    assert b["Fuente"].tolist() == ["Correo"]
    assert prev["_cre_dt"].tolist() == [pd.Timestamp("2026-11-05")]
    assert calls == [DIC, (date(2026, 7, 1), DIC[1])]  # el anterior sale de la tendencia


def test_deals_with_previous_other_periods_have_no_trend(monkeypatch):
    _fake_created(monkeypatch)
    t4, t3 = (date(2026, 10, 1), DIC[1]), (date(2026, 7, 1), date(2026, 9, 30))
    b, prev, monthly, months, _sources, _warns = data.deals_with_previous("Trimestre", *t4, *t3)
    assert (len(b), len(prev), monthly, months) == (3, 3, None, None)


def test_deals_with_previous_unreadable_month(monkeypatch):
    _fake_created(monkeypatch, errors=("2026-11",))
    b, prev, _monthly, _months, sources, warns = data.deals_with_previous("Mes", *DIC, *NOV)
    assert len(b) == 1 and prev is None  # sin lectura no es "0 negocios"
    assert sources["2026-11"] == "error" and warns == ["cuota"]


# --- cartera de todos los meses ------------------------------------------------
def _cartera(rows) -> pd.DataFrame:
    """rows = [(etapa, etapa anterior, creación, movimiento, responsable), ...]"""
    cols = ["Etapa", "Etapa anterior", "Fecha creacion", "Fecha movimiento", "Responsable"]
    df = pd.DataFrame(rows, columns=cols)
    return df.assign(**{"Nombre negocio": [f"N{i}" for i in df.index], "Tipo maquinaria": "Otro"})


def test_open_deals_ages_and_bucket_edges():
    P = "Pendiente de cotizar"
    moved = ["31-12-26", "24-12-26", "23-12-26", "16-12-26", "15-12-26", "01-12-26", "30-11-26"]
    rows = [(P, "", "01-01-26", m, "Ana") for m in moved]
    rows += [
        (P, "", "02-01-27", "", ""),  # sin movimiento, creado después del corte
        (P, "", "", "", "Ana"),  # sin fechas: no se sabe cuánto lleva
        ("Ganado en Desarrollo", P, "01-01-26", "01-02-26", "Ana"),
        ("Cerrado Perdido", P, "01-01-26", "01-02-26", "Ana"),
    ]
    o = metrics.open_deals(_cartera(rows), date(2026, 12, 31))
    assert o["Días"].tolist() == [31, 30, 16, 15, 8, 7, 0, 0]
    t = metrics.aging_table(o)
    assert t.values.tolist() == [[P, 3, 2, 2, 1, 8]]
    assert t.columns.tolist() == ["Etapa", *metrics.AGE_NAMES, "Total"]
    owners = metrics.owner_table(o)
    assert owners[["Responsable", "Total"]].values.tolist() == [["Ana", 7], ["Sin responsable", 1]]
    assert metrics.slowest(o, 2)["Negocio"].tolist() == ["N6", "N5"]
    assert metrics.sold_in_progress(_cartera(rows)) == 1


def test_open_deals_without_open_ones():
    o = metrics.open_deals(
        _cartera([("Cerrado Ganado", "", "01-01-26", "01-02-26", "")]), date(2026, 12, 31)
    )
    assert o.empty and metrics.aging_table(o).empty and metrics.owner_table(o).empty


def test_closed_between_ignores_creation_date():
    rows = [
        ("Cerrado Ganado", "", "01-03-26", "01-11-26", ""),
        ("Cerrado Perdido", "", "01-11-26", "30-11-26", ""),
        ("Cerrado Perdido", "", "01-11-26", "01-12-26", ""),
        ("En negociación", "", "01-11-26", "10-11-26", ""),
    ]
    c = metrics.closed_between(_cartera(rows), date(2026, 11, 1), date(2026, 11, 30))
    assert c["Nombre negocio"].tolist() == ["N0", "N1"]
