"""Pruebas del informe mensual descargable (tablas y Markdown)."""

import re
from datetime import date

import pandas as pd
import pytest

from utils import informe, periods

SEP = periods.Period("Mes", date(2026, 9, 1), date(2026, 9, 30))


@pytest.fixture
def bot():
    return pd.DataFrame(
        {
            "Clasificacion interna": ["DERIVADO A BITRIX"] * 3
            + ["SIN RESPUESTAS"] * 5
            + ["SIN INTERES"] * 2
        }
    )


@pytest.fixture
def deals():
    return pd.DataFrame(
        {
            "Fuente": ["Redes sociales", "RRSS", "Sitio Web", "", "Email"],
            "Telefono": ["5491155891098", "5493416868753", "5491155891098", "", "5493516868753"],
            "Nombre negocio": ["Torno paralelo", "Torno CNC", "Torno", "Láser", "Fresadora"],
            "Tipo maquinaria": [
                "Torno convencional",
                "Torno CNC",
                "Torno convencional",
                "Cortadora de chapa láser",
                "Fresadora convencional",
            ],
            "Etapa": [
                "Cerrado Perdido",
                "Cerrado Perdido",
                "Cotizado aguardando devolución",
                "Pendiente de cotizar",
                "Cerrado Perdido",
            ],
            "Motivo de baja": [
                "Sin repuestas (no contesta)",
                "Sin respuesta inicial",
                "",
                "",
                "Precio alto",
            ],
            "Fecha creacion": ["05-09-26", "20-09-26", "01-09-26", "30-08-26", "12-09-26"],
        }
    )


def _sep(deals):
    return informe.period_deals(deals, SEP.start, SEP.end)


def test_period_deals_keeps_only_created_in_period(deals):
    d = _sep(deals)
    assert len(d) == 4  # el de agosto queda afuera
    assert d["_perdido"].sum() == 3
    assert d["Fuente"].tolist() == ["RRSS", "RRSS", "Sitio Web", "Correo"]
    assert d["Zona"].iloc[0] == "Buenos Aires"
    assert informe.period_deals(deals, date(2026, 7, 1), date(2026, 7, 31)).empty
    q3 = informe.period_deals(deals, date(2026, 7, 1), date(2026, 9, 30))
    assert len(q3) == 5


def test_source_table(deals):
    t = informe.source_table(_sep(deals))
    assert t.columns.tolist() == ["Fuente", "Cantidad", "%"]
    assert t.iloc[0].tolist() == ["RRSS", 2, 50.0]
    assert t["Cantidad"].sum() == 4


def test_motivos_and_no_response(deals):
    t = informe.motivos_table(_sep(deals))
    assert t["Cantidad"].sum() == 3
    assert t["Motivo de baja"].map(informe.is_no_response).sum() == 2


def test_efficiency_and_stage_order(deals):
    d = _sep(deals)
    eff = informe.efficiency_table(d).set_index("Fuente")
    assert eff.loc["RRSS", "Perdidos"] == 2 and pd.isna(eff.loc["RRSS", "Tasa de pérdida"])
    many = informe.efficiency_table(pd.concat([d] * 5)).set_index("Fuente")
    assert many.loc["RRSS", "Tasa de pérdida"] == 100.0
    stages = informe.stage_table(d)["Etapa"].tolist()
    assert stages == ["Cotizado aguardando devolución", "Cerrado Perdido"]


def test_zone_table_keeps_unknown_apart_from_others():
    zones = (
        ["Buenos Aires"] * 18 + ["Santa Fe"] * 12 + ["La Pampa", "Salta"] + ["Sin identificar"] * 2
    )
    t, others = informe.zone_table(pd.DataFrame({"Zona": zones}))
    assert t["Provincia"].tolist() == ["Buenos Aires", "Santa Fe", "Otros", "Sin identificar"]
    assert sorted(others) == ["La Pampa", "Salta"]
    assert t["%"].iloc[-1] == pytest.approx(5.9)


def test_md_table_formats_percent_and_total():
    df = pd.DataFrame({"Fuente": ["RRSS"], "Cantidad": [3], "%": [13.2]})
    md = informe.md_table(df, pct_cols=("%",), total_row={"Fuente": "TOTAL", "Cantidad": 3})
    assert md.splitlines() == [
        "| Fuente | Cantidad | % |",
        "|---|---:|---:|",
        "| RRSS | 3 | 13,2 % |",
        "| **TOTAL** | **3** |  |",
    ]


def test_markdown_links_app_chart_names(bot, deals):
    md = informe.build(bot, deals, SEP, [10, 3, 2, 1])
    assert md.startswith("# REPORTE DE ACTIVIDAD COMERCIAL - SEPTIEMBRE 2026")
    links = re.findall(r"!\[[^\]]*\]\(img/([^)]+)\)", md)
    assert links == [
        "clasificaciones_2026-09.svg",
        "embudo_2026-09.svg",
        "negocios_por_fuente_01-09-26_a_30-09-26.svg",
        "fuentes_etapa_01-09-26_a_30-09-26.svg",
        "motivos_baja_01-09-26_a_30-09-26.svg",
        "etapas_01-09-26_a_30-09-26.svg",
        "demanda_productos_01-09-26_a_30-09-26.svg",
        "actividad_01-09-26_a_30-09-26.svg",
        "provincias_negocios_01-09-26_a_30-09-26.svg",
    ]
    assert md.count("%% Descargar de:") == len(links)
    assert "A la fecha de corte, hay **3 negocios" in md
    assert "| Clasificación | Cantidad | Porcentaje | Descripción |" in md


def test_class_table_fixed_order():
    df = pd.DataFrame(
        {
            "Clasificacion interna": ["SIN RESPUESTAS"] * 5
            + ["SIN CLASIFICAR"]
            + ["DERIVADO A RRHH", "DERIVADO A BITRIX", "VENTA DE REPUESTOS"]
            + ["DERIVADO A TÉCNICA"] * 2
        }
    )
    assert informe.class_table(df)["Clasificación"].tolist() == [
        "DERIVADO A BITRIX",
        "DERIVADO A TÉCNICA",
        "VENTA DE REPUESTOS",
        "DERIVADO A RRHH",
        "SIN RESPUESTAS",
        "SIN CLASIFICAR",
    ]


def test_build_without_deals(bot):
    md = informe.build(bot, pd.DataFrame(), SEP)
    assert "Sin negocios de Bitrix" in md
    assert re.findall(r"\(img/([^)]+)\)", md) == ["clasificaciones_2026-09.svg"]
    assert "| Negocios creados | — | — | — |" in md


def test_funnel_table():
    t = informe.funnel_table([10, 4, 2, 1])
    assert t["% de las consultas"].tolist() == [100.0, 40.0, 20.0, 10.0]
    assert t["% de la etapa anterior"].tolist()[1:] == [40.0, 50.0, 50.0]
    md = informe.md_table(t, pct_cols=("% de las consultas", "% de la etapa anterior"))
    assert "| Consultas del mes | 10 | 100,0 % | — |" in md and "|---|---:|---:|---:|" in md


def test_build_without_funnel_skips_section(bot, deals):
    md = informe.build(bot, deals, SEP)
    assert "De la consulta a la venta" not in md and "embudo_" not in md


def test_build_month_has_period_callout(bot, deals):
    md = informe.build(bot, deals, SEP, today=date(2026, 11, 17))
    assert md.splitlines()[2:4] == [
        "> [!info] Período analizado",
        "> Septiembre 2026 · 01-09-26 a 30-09-26",
    ]
    assert "durante el mes de septiembre" in md
    assert informe.file_name(SEP) == "Reporte de actividad 2026-09.md"


@pytest.mark.parametrize(
    "period, title, detail, phrase, slug",
    [
        (
            periods.Period("Trimestre", date(2026, 7, 1), date(2026, 9, 30)),
            "T3 2026",
            "Tercer trimestre de 2026 (T3) · julio a septiembre · 01-07-26 a 30-09-26",
            "durante el tercer trimestre de 2026",
            "2026-T3",
        ),
        (
            periods.Period("Semestre", date(2026, 7, 1), date(2026, 12, 31)),
            "S2 2026",
            "Segundo semestre de 2026 (S2) · julio a diciembre · 01-07-26 a 31-12-26 "
            "(en curso, datos al 17-11-26)",
            "durante el segundo semestre de 2026",
            "2026-S2",
        ),
        (
            periods.Period("Año", date(2026, 1, 1), date(2026, 12, 31)),
            "AÑO 2026",
            "Año 2026 · enero a diciembre · 01-01-26 a 31-12-26 (en curso, datos al 17-11-26)",
            "durante el año 2026",
            "2026",
        ),
        (
            periods.Period("Rango personalizado", date(2026, 9, 5), date(2026, 9, 14)),
            "05-09-26 A 14-09-26",
            "Del 05-09-26 al 14-09-26 (10 días)",
            "durante el período del 05-09-26 al 14-09-26",
            "05-09-26_a_14-09-26",
        ),
    ],
)
def test_build_other_periods(bot, deals, period, title, detail, phrase, slug):
    md = informe.build(bot, deals, period, [10, 3, 2, 1], today=date(2026, 11, 17))
    lines = md.splitlines()
    assert lines[0] == f"# REPORTE DE ACTIVIDAD COMERCIAL - {title}"
    assert lines[2:4] == ["> [!info] Período analizado", f"> {detail}"]
    assert phrase in md
    assert f"datos del {period.noun}" in md and f"| Consultas del {period.noun} | 10 |" in md
    links = re.findall(r"\(img/([^)]+)\)", md)
    assert links[:2] == [f"clasificaciones_{slug}.svg", f"embudo_{slug}.svg"]
    assert informe.file_name(period) == f"Reporte de actividad {slug}.md"


def test_stacked_bars_horizontal():
    from utils import charts

    opt = charts.stacked_bars(
        ["RRSS", "Web"], [("Perdido", [3, 1], "#f11716")], "f", horizontal=True
    )
    assert opt["yAxis"]["type"] == "category" and opt["yAxis"]["inverse"] is True
    assert opt["xAxis"]["type"] == "value"
    assert opt["yAxis"]["data"] == ["RRSS", "Web"]


# --- Textos y secciones nuevas -------------------------------------------------------
CUT = date(2026, 10, 20)


@pytest.fixture
def portfolio():
    """Negocios de todos los meses: uno viejo cerrado en septiembre, dos abiertos."""
    rows = [
        ("Plegadora", "Cerrado Ganado", "En negociación", "10-05-26", "15-09-26", "Ana"),
        ("Torno\nCNC", "Pendiente de cotizar", "", "01-07-26", "01-07-26", "Ana"),
        ("Láser", "Cotizado aguardando devolución", "Pendiente de cotizar", "10-10-26")
        + ("16-10-26", ""),
        ("Fresadora", "Ganado en Desarrollo", "En negociación", "01-08-26", "02-09-26", "Ana"),
    ]
    cols = ["Nombre negocio", "Etapa", "Etapa anterior", "Fecha creacion", "Fecha movimiento"]
    df = pd.DataFrame(rows, columns=[*cols, "Responsable"])
    return df.assign(**{"Tipo maquinaria": "Otro", "Motivo de baja": ""})


def _numbers(md: str) -> list[str]:
    return re.findall(r"^#{2,3} (\d+(?:\.\d+)?)", md, re.M)


def test_share_uses_counts_with_few_cases():
    assert informe.share(1, 2, "negocios") == "1 de 2 negocios"
    assert informe.share(3, 10, "negocios") == "el 30,0 % de los negocios"
    assert informe.share(5, 10, "consultas") == "el 50,0 % de las consultas"


@pytest.mark.parametrize(
    "now, before, text",
    [(105, 184, "-42,9 %"), (5, 2, "+3"), (0, 0, "0"), (4, None, "—"), (10, 10, "+0,0 %")],
)
def test_variation(now, before, text):
    assert informe.variation(now, before) == text


def test_rrhh_is_not_a_compatible_need():
    """Los números de noviembre de 2026: 29 de 105, sin las 3 de RRHH."""
    counts = {
        "DERIVADO A BITRIX": 21,
        "DERIVADO A TÉCNICA": 6,
        "VENTA DE REPUESTOS": 2,
        "DERIVADO A RRHH": 3,
        "SIN RESPUESTAS": 37,
        "SIN INTERES": 20,
        "NECESIDAD INCOMPATIBLE": 16,
    }
    bot = pd.DataFrame({"Clasificacion interna": [c for c, n in counts.items() for _ in range(n)]})
    md = informe.build(bot, pd.DataFrame(), SEP)
    assert "el 27,6 % de las consultas con una necesidad compatible" in md
    assert "el 54,3 % de las consultas sin interés real" in md and "RRHH: 3." in md


def test_bottleneck_is_what_is_open_not_what_was_lost(bot, deals):
    md = informe.build(bot, deals, SEP)
    callout = md.split("Acumulación\n")[1].splitlines()[0]
    assert "Pendientes de cotizar: 0 de 4" in callout and "devolución: 1 de 4" in callout


def test_indicators_against_previous(bot, deals):
    prev = periods.Period("Mes", date(2026, 8, 1), date(2026, 8, 31))
    prev_d = informe.period_deals(deals, prev.start, prev.end)
    t = informe.indicators(bot, _sep(deals), pd.concat([bot, bot]), prev_d, SEP)
    assert t.columns.tolist() == ["Indicador", "Septiembre 2026", "Agosto 2026", "Variación"]
    rows = {r[0]: r[1:] for r in t.values.tolist()}
    assert rows["Consultas"] == ["10", "20", "-50,0 %"]
    assert rows["Consultas sin interés real"] == ["70,0 %", "70,0 %", "+0,0 p.p."]
    assert rows["Negocios creados"] == ["4", "1", "+3"]
    assert rows["Ganados, de los creados"] == ["0", "0", "0"]
    alone = informe.indicators(bot, _sep(deals), None, None, SEP)
    assert set(alone["Agosto 2026"]) == {"—"} == set(alone["Variación"])


def test_zone_shift_names_the_province_that_changed():
    now = pd.DataFrame({"Zona": ["Córdoba"] * 6 + ["Buenos Aires"] * 4 + ["Extranjero"]})
    before = pd.DataFrame({"Zona": ["Córdoba"] * 6 + ["Buenos Aires"] * 9})
    text = informe.zone_shift(now, before)
    assert text.startswith("Córdoba encabeza") and "Buenos Aires (9 → 4)" in text
    assert "cambio" not in informe.zone_shift(now, None)


def test_portfolio_sections(bot, deals, portfolio):
    md = informe.build(bot, deals, SEP, portfolio=portfolio, cutoff=CUT)
    assert "Bitrix al 20-10-26" in md
    assert "se crearon: **1** (ganados: 1, perdidos: 0)" in md
    assert "a la fecha de corte: 1." in md
    # Sólo informa: ni cartera abierta ni acciones
    assert "artera" not in md and "Acciones" not in md


def test_sections_are_numbered_without_gaps(bot, deals, portfolio):
    from utils import repuestos

    parts = repuestos.empty_sales()
    full = informe.build(bot, deals, SEP, [10, 3, 2, 1], portfolio=portfolio, cutoff=CUT)
    assert [n for n in _numbers(full) if "." not in n] == list("12345")
    assert "Repuestos\n" not in full
    assert "Repuestos\n" not in informe.build(bot, deals, SEP, parts=parts)
    row = {
        "ID venta": "a",
        "Canal": "Correo",
        "_producto": "Turcite",
        "Facturado USD": 1500.0,
        "Cantidad": 1.0,
    }
    parts = pd.DataFrame([{**row, "_dt": pd.Timestamp(2026, 9, 3)}])
    md = informe.build(bot, deals, SEP, [10, 3, 2, 1], parts=parts)
    assert "| Facturación | US$ 1.500 | — |" in md
    assert [n for n in _numbers(md) if "." not in n] == list("123456")


def test_campaign_and_area_tables(bot, deals):
    d = deals.assign(Origen=["Anuncio de Instagram, campaña tornos"] * 2 + [""] * 3)
    b = bot.assign(Area=["Máquinas"] * 9 + ["Repuestos"])
    md = informe.build(b, d, SEP)
    assert "| Campaña | Cerrado Perdido | Total |" in md and "| Torno | 2 | 2 |" in md
    assert "| SIN INTERES | 1 | 1 | 0 | 0 | 2 |" in md
    assert "img/area_clasificacion_2026-09.svg" in md and "img/campanas_etapa_01-09" in md
    assert "campaña\n" not in informe.build(bot, deals, SEP)


def test_deal_origins_in_funnel(bot, deals):
    from utils import funnel

    origins = pd.Series([funnel.DEAL_NEW] * 2 + [funnel.DEAL_PREVIOUS])
    md = informe.build(bot, deals, SEP, [10, 3, 2, 1], origins=origins)
    assert "Con negocio nuevo: **2**. De contactos que ya tenían uno: **1**" in md


def _sales(rows) -> pd.DataFrame:
    """rows = [(venta, producto, canal, importe, día), ...]"""
    df = pd.DataFrame(rows, columns=["ID venta", "_producto", "Canal", "Facturado USD", "_dt"])
    return df.assign(Cantidad=1.0, _dt=pd.to_datetime(df["_dt"]))


def test_parts_charts_and_tables(bot, deals):
    rows = [(str(i), f"P{i:02d}", "Correo", 10.0, "2026-09-03") for i in range(11)]
    md = informe.build(
        bot, deals, SEP, parts=_sales([*rows, ("x", "Top", "WhatsApp", 90, "2026-09-04")])
    )
    assert "img/repuestos_productos_facturacion_2026-09.svg" in md
    assert "img/repuestos_canales_2026-09.svg" in md and "mes_a_mes" not in md
    assert "| Top | US$ 90 | 45,0 % |" in md and "| WhatsApp | US$ 90 | 45,0 % |" in md
    assert "| P08 |" in md and "| P09 |" not in md  # los 10 principales, % sobre el total


def test_monthly_charts_only_with_several_months(bot, deals):
    parts = _sales([("a", "Turcite", "Correo", 10.0, "2026-09-03")])
    q3 = periods.Period("Trimestre", date(2026, 7, 1), date(2026, 9, 30))
    md = informe.build(bot, deals, q3, parts=parts)
    assert "img/evolucion_negocios_01-07-26_a_30-09-26.svg" in md
    assert "img/repuestos_mes_a_mes_2026-T3.svg" in md
    assert "evolucion_negocios" not in informe.build(bot, deals, SEP, parts=parts)


def test_annex_has_queries_by_province(bot, deals):
    md = informe.build(bot.assign(Zona="Córdoba"), deals, SEP)
    assert "img/provincias_consultas_2026-09.svg" in md.split("## Anexo")[1]
