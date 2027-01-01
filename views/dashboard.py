"""Página "Dashboard" (inicio): los KPI y gráficos principales de consultas y
negocios del período en una sola pantalla, sin selectores ni notas.

No calcula nada propio: usa las mismas funciones que Reporte de consultas y
Negocios Bitrix24, así los números coinciden con los de esas páginas."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from utils import cache, charts, data, informe, kpis, metrics, periods, trends, ui
from utils.branding import (
    BITRIX_STAGE_COLORS,
    CLASSIFICATION_COLORS,
    COTEAR_BLUE,
    source_color,
)
from views.common import period_filter, period_vs

# Con esta altura entra todo sin desplazarse en 1920 × 940
CHART_H = 220
# Barras de "Máquinas más pedidas" y "Fuentes de los negocios"
TOP_BARS = 6
# Con menos meses, "Consultas y negocios" va en columnas: una línea no dice nada
MIN_LINE_MONTHS = 3
NO_VALUE = "—"


# ---------------------------------------------------------------------------
# Carga
# ---------------------------------------------------------------------------
def _load_bot(bot_raw: pd.DataFrame, period: periods.Period) -> dict | None:
    """Consultas del período y del anterior, con la historia de 6 meses en
    "Mes". ``None`` si no se pudieron leer."""
    try:
        df, prev = data.period_with_previous(bot_raw, period)
        history = data.bot_history(bot_raw, period.year_month, df, prev) if period.is_month else []
    except Exception as e:
        st.warning(f"No se pudieron cargar las consultas: {e}")
        return None
    return {"df": df, "prev": prev, "trend": metrics.bot_trends(history) if history else {}}


def _load_deals(period: periods.Period) -> dict | None:
    """Negocios creados en el período, con los KPI del anterior y de los
    últimos 6 meses en "Mes". ``None`` si no se pudieron leer."""
    prev = period.previous
    try:
        b, prev_b, monthly, months, sources, warns = data.deals_with_previous(
            period.kind, period.start, period.end, prev.start, prev.end
        )
    except Exception as e:
        st.warning(f"No se pudieron cargar los negocios: {e}")
        return None
    for w in warns:
        st.warning(w)
    if all(sources.get(m) == "error" for m in period.months):
        return None
    stats = metrics.deal_stats(b, period.end)
    prev_stats = metrics.deal_stats(prev_b, prev.end) if prev_b is not None else None
    trend = metrics.deal_trends(monthly, months)
    # Ningún negocio en todo lo leído: falta importar Bitrix, no son "0 negocios"
    if not (stats["n"] or (prev_stats or {}).get("n") or any(trend.get("n", []))):
        return None
    return {
        "df": b,
        "stats": stats,
        "prev": prev_stats,
        "trend": trend,
        "unread": {m for m, src in sources.items() if src == "error"},
    }


# ---------------------------------------------------------------------------
# KPIs
# ---------------------------------------------------------------------------
def _delta(current, previous, polarity: str, **kw) -> dict:
    """Variación sin descripción: contra qué se compara está en el encabezado."""
    return {**kpis.delta_kwargs(current, previous, polarity, **kw), "delta_description": None}


def _kpis(bot: dict | None, deals: dict | None) -> None:
    cols = ui.kpi_row("dash", 6)

    df, prev = (bot["df"], bot["prev"]) if bot else (None, None)
    trend = bot["trend"] if bot else {}
    n = len(df) if df is not None else None
    sin = metrics.pct_sin_interes(df)
    ui.kpi(
        cols[0],
        "Consultas",
        n if n is not None else NO_VALUE,
        _delta(n, len(prev) if prev is not None else None, kpis.UP_GOOD),
        trend=trend.get("total"),
        months=trend.get("_months"),
    )
    ui.kpi(
        cols[1],
        "Sin interés real",
        charts.pct_label(sin) if sin is not None else NO_VALUE,
        _delta(sin, metrics.pct_sin_interes(prev), kpis.DOWN_GOOD, unit=" p.p.", decimals=1),
        trend=trend.get("sin"),
        months=trend.get("_months"),
        unit=" %",
    )

    stats = deals["stats"] if deals else {}
    prev_stats = (deals["prev"] if deals else None) or {}
    trend = deals["trend"] if deals else {}
    for col, label, key, polarity in (
        (cols[2], "Negocios", "n", kpis.UP_GOOD),
        (cols[3], "En curso", "en_curso", kpis.NEUTRAL),
        (cols[4], "Cerrados", "cerrados", kpis.UP_GOOD),
        (cols[5], "Ganados", "ganados", kpis.UP_GOOD),
    ):
        ui.kpi(
            col,
            label,
            stats.get(key, NO_VALUE),
            _delta(stats.get(key), prev_stats.get(key), polarity),
            trend=trend.get(key),
            months=trend.get("_months"),
        )


# ---------------------------------------------------------------------------
# Gráficos (opción de ECharts, o None si no hay datos)
# ---------------------------------------------------------------------------
def monthly_totals(
    bot: dict | None, deals: dict | None, period: periods.Period, months_bot: list[str]
) -> tuple[list[str], list, list]:
    """(meses, consultas, negocios) de "Consultas y negocios": los últimos 6
    en "Mes" y los ya empezados del período en los demás. Un mes sin reportes
    del bot o que no se pudo leer queda en ``None`` (hueco), no en 0."""
    if period.is_month:
        months = [
            periods.shift_months(period.year_month, -i)
            for i in range(data.TREND_MONTHS - 1, -1, -1)
        ]
        n_bot = bot["trend"].get("total") if bot else None
        n_deals = deals["trend"].get("n") if deals else None
    else:
        months = period.months_to_date()
        n_bot = trends.by_month(bot["df"]["_dt"], months) if bot else None
        n_deals = None
        if deals:
            b = deals["df"]
            n_deals = trends.by_month(b["_cre_dt"], months) if not b.empty else [0] * len(months)
    unread = deals["unread"] if deals else set()
    return (
        months,
        [v if m in months_bot else None for m, v in zip(months, n_bot or [None] * len(months))],
        [None if m in unread else v for m, v in zip(months, n_deals or [None] * len(months))],
    )


def _evolucion(months: list[str], n_bot: list, n_deals: list) -> dict | None:
    if not any(n_bot) and not any(n_deals):
        return None
    opt = charts.timeseries(
        [periods.month_label(m) for m in months],
        [("Consultas", n_bot, COTEAR_BLUE), ("Negocios", n_deals, charts.series_color(1))],
        "",
        kind="line" if len(months) >= MIN_LINE_MONTHS else "bar",
        width=400,
    )
    opt["grid"]["top"] = 20  # sin nombre de eje, alcanza para la etiqueta más alta
    return opt


def _calidad(df: pd.DataFrame) -> dict:
    counts = metrics.class_counts(df)
    names = counts["Clasificación"].tolist()
    return charts.donut(
        names,
        counts["Cantidad"].tolist(),
        [CLASSIFICATION_COLORS.get(c, "#BDC3C7") for c in names],
        "",
        width=400,
        height=CHART_H,
    )


def _areas(df: pd.DataFrame) -> dict:
    totals = df["Area"].value_counts().reindex(cache.AREA_BUCKETS, fill_value=0)
    opt = charts.stacked_bars(
        cache.AREA_BUCKETS,
        [("Consultas", totals.tolist(), COTEAR_BLUE)],
        "",
        width=400,
        label_width=80,
    )
    opt.pop("legend")
    opt["grid"].update(top=12, bottom=4)
    return opt


def _bars(names: list[str], values: list[int], colors, total: int) -> dict:
    opt = charts.hbar(names, values, colors, "", total=total)
    opt["grid"].update(top=4, bottom=4)
    return opt


def _etapas(b: pd.DataFrame) -> dict:
    t = informe.stage_table(b)
    names = t["Etapa"].tolist()
    colors = [BITRIX_STAGE_COLORS.get(e, "#BDC3C7") for e in names]
    return _bars(names, t["Cantidad"].tolist(), colors, len(b))


def _principales(values: pd.Series, color) -> dict:
    """Las categorías con más negocios; el % es sobre todos, no sobre las que
    se dibujan, para que coincida con la página Negocios."""
    top = values.value_counts().head(TOP_BARS)
    names = top.index.tolist()
    return _bars(names, [int(v) for v in top], [color(n) for n in names], len(values))


def _card(col, key: str, title: str, option: dict | None) -> None:
    with col, ui.card(f"dash_{key}", title):
        if option is None:
            st.markdown(
                f"<div class='ct-empty' style='height:{CHART_H}px'>Sin datos</div>",
                unsafe_allow_html=True,
            )
            return
        option.pop("toolbox", None)  # sin nombre de archivo no hay ícono de descarga
        ui.echart(option, height=CHART_H, alt=title)


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------
def render() -> None:
    months_bot = st.session_state["_months_bot"]
    period = period_filter(st.session_state["_months"])
    if period is None:
        ui.compact_header("Dashboard")
        st.info("Elegí un rango válido en la barra lateral.")
        return
    ui.compact_header("Dashboard", period_vs(period))

    with st.spinner("Cargando consultas y negocios…"):
        bot = _load_bot(st.session_state["_bot_raw"], period)
        deals = _load_deals(period)
    _kpis(bot, deals)

    df = bot["df"] if bot and not bot["df"].empty else None
    b = deals["df"] if deals and not deals["df"].empty else None
    cols = st.container(key="dash_grid").columns(6)
    _card(
        cols[0],
        "evolucion",
        "Consultas y negocios",
        _evolucion(*monthly_totals(bot, deals, period, months_bot)),
    )
    _card(cols[1], "calidad", "Calidad de las consultas", _calidad(df) if df is not None else None)
    _card(cols[2], "area", "Área de interés", _areas(df) if df is not None else None)
    _card(cols[3], "etapas", "Etapas del pipeline", _etapas(b) if b is not None else None)
    _card(
        cols[4],
        "maquinas",
        "Máquinas más pedidas",
        _principales(b["Tipo maquinaria"], lambda _: COTEAR_BLUE) if b is not None else None,
    )
    _card(
        cols[5],
        "fuentes",
        "Fuentes de los negocios",
        _principales(b["Fuente"], source_color) if b is not None else None,
    )
