"""Página "Negocios": negocios de venta de máquinas creados en el período."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from utils import charts, data, geo, informe, kpis, metrics, periods, trends, ui
from utils.branding import (
    BITRIX_STAGE_COLORS,
    BITRIX_STAGE_ORDER,
    COTEAR_BLUE,
    COTEAR_GRAY,
    NETWORK_COLORS,
    motivo_color,
    source_color,
)
from utils.styling import style_bitrix_table
from views.common import period_filter, period_vs, zones_card

TYPE_PIE = ":material/donut_large:"
TYPE_BAR = ":material/align_horizontal_left:"
MODE_TOTAL = "Total"
MODE_STAGES = "Etapas"
MODE_NETWORK = "Por red"
MODE_STAGE = "Por etapa"
TYPE_LINE = ":material/show_chart:"
TYPE_COLS = ":material/bar_chart:"
TYPE_STACKED = ":material/stacked_bar_chart:"
# Tipos de máquina que se dibujan por separado; el resto va en "Otros"
TOP_MACHINES = 6
# Altura común de las tarjetas "tipo de máquina" y "motivos de baja"
CHART_H = 500
# Altura común de "mes a mes" y "fuente principal"
EVOL_H = 340
# Altura común de "por fuente" y "por provincia"
BOTTOM_H = 380
STAGES_H = 260
# Cartera abierta: antigüedad y responsables
OPEN_H = 320
# Días en la etapa actual, de lo reciente a lo demorado
AGE_COLORS = dict(zip(metrics.AGE_NAMES, ["#9DB9D6", "#4F80B5", COTEAR_BLUE, "#B10202"]))
SLOWEST = 15


# ---------------------------------------------------------------------------
# KPIs
# ---------------------------------------------------------------------------
def _kpis(cur: dict, prev: dict | None, vs: str, trend: dict[str, list]) -> None:
    def d(key, polarity, **kw):
        return kpis.delta_kwargs(cur[key], prev[key] if prev else None, polarity, vs=vs, **kw)

    fuente, fuente_kw = kpis.category_kwargs(
        cur["fuente"], prev["fuente"] if prev else None, kpis.UP_GOOD, "negocios"
    )
    zona, zona_kw = kpis.category_kwargs(
        cur["zona"],
        prev["zona"] if prev else None,
        kpis.UP_GOOD,
        "negocios",
        exclude=geo.NON_PROVINCE_ZONES,
    )
    motivo, motivo_kw = kpis.category_kwargs(
        cur["motivo"], prev["motivo"] if prev else None, kpis.DOWN_GOOD, "casos"
    )
    vida_txt = f"{charts.fmt_dec(cur['vida'])} días" if cur["vida"] is not None else "—"
    months = trend.get("_months")

    def t(key):
        return {"trend": trend.get(key), "months": months}

    r1 = ui.kpi_row("volumen")
    ui.kpi(r1[0], "Negocios del período", cur["n"], d("n", kpis.UP_GOOD), **t("n"))
    ui.kpi(
        r1[1],
        "En curso",
        cur["en_curso"],
        d("en_curso", kpis.NEUTRAL),
        help="Negocios del período que todavía no están cerrados",
        **t("en_curso"),
    )
    ui.kpi(r1[2], "Fuente destacada", fuente, fuente_kw, **t("fuente"))
    ui.kpi(r1[3], "Provincia con más negocios", zona, zona_kw, **t("zona"))
    r2 = ui.kpi_row("resultado")
    ui.kpi(
        r2[0], "Negocios cerrados", cur["cerrados"], d("cerrados", kpis.UP_GOOD), **t("cerrados")
    )
    ui.kpi(r2[1], "Ganados", cur["ganados"], d("ganados", kpis.UP_GOOD), **t("ganados"))
    ui.kpi(r2[2], "Motivo de baja más frecuente", motivo, motivo_kw, **t("motivo"))
    ui.kpi(
        r2[3],
        "Vida de negocio",
        vida_txt,
        d("vida", kpis.NEUTRAL, unit=" días", decimals=1),
        **t("vida"),
        help=(
            f"Días promedio entre la creación y el cierre (último movimiento) de "
            f"los {cur['n_vida']} negocios creados y cerrados dentro del período, "
            "ganados y perdidos."
        )
        if cur["vida"] is not None
        else "Ningún negocio se creó y se cerró dentro del período",
    )


# ---------------------------------------------------------------------------
# Tarjetas
# ---------------------------------------------------------------------------
@st.fragment
def _evolucion_card(b: pd.DataFrame, months: list[str], label: str) -> None:
    """Negocios creados y cerrados en cada mes del período (cerrados: de los
    negocios creados ese mes, como en los KPI)."""
    created = trends.by_month(b["_cre_dt"], months)
    etapas = b["Etapa"].astype(str).str.strip().str.lower()
    closed_mask = etapas.str.startswith("cerrado")
    closed = trends.by_month(b.loc[closed_mask, "_cre_dt"], months)
    cats = [periods.month_label(m) for m in months]
    table_df = pd.DataFrame({"Mes": cats, "Negocios del período": created, "Cerrados": closed})

    def controls():
        st.segmented_control(
            "Tipo",
            [TYPE_LINE, TYPE_COLS],
            default=TYPE_LINE,
            required=True,
            key="tipo_evolucion",
            label_visibility="collapsed",
            persist_state="session",
        )

    def chart():
        kind = "bar" if st.session_state.get("tipo_evolucion", TYPE_LINE) == TYPE_COLS else "line"
        series = [("Negocios del período", created, COTEAR_BLUE), ("Cerrados", closed, COTEAR_GRAY)]
        ui.echart(
            charts.timeseries(
                cats, series, f"evolucion_negocios_{label}", kind=kind, y_name="Negocios", width=620
            ),
            height=EVOL_H,
        )

    def table():
        st.dataframe(table_df, hide_index=True, width="stretch")

    ui.chart_card("evolucion", "Mes a mes", chart, table, controls=controls)


@st.fragment
def _fuente_mes_card(b: pd.DataFrame, months: list[str], label: str) -> None:
    """La fuente con más negocios creados en cada mes, en su color."""
    leaders = trends.leader_by_month(b["_cre_dt"], b["Fuente"], months)
    cats = [periods.month_label(m) for m in months]
    colors = {name: source_color(name) for name, _, _ in leaders}
    table_df = pd.DataFrame(
        {
            "Mes": cats,
            "Fuente principal": [n for n, _, _ in leaders],
            "Negocios": [v for _, v, _ in leaders],
            "Negocios del mes": [t for _, _, t in leaders],
            "%": [round(v / t * 100, 1) if t else None for _, v, t in leaders],
        }
    )

    def chart():
        ui.echart(
            charts.leader_bars(
                cats, leaders, colors, f"fuente_principal_{label}", y_name="Negocios", width=440
            ),
            height=EVOL_H,
        )

    def table():
        st.dataframe(
            table_df,
            hide_index=True,
            width="stretch",
            column_config={"%": st.column_config.NumberColumn(format="%.1f %%")},
        )

    ui.chart_card("fuente_mes", "Fuente principal", chart, table)


@st.fragment
def _maquina_card(b: pd.DataFrame, label: str) -> None:
    pivot = b.groupby(["Tipo maquinaria", "Etapa"]).size().unstack(fill_value=0)
    ordered = [c for c in BITRIX_STAGE_ORDER if c in pivot.columns] + [
        c for c in pivot.columns if c not in BITRIX_STAGE_ORDER
    ]
    pivot = pivot[ordered]
    total = pivot.sum(axis=1).sort_values(ascending=False)
    pivot = pivot.loc[total.index]
    # El gráfico muestra los principales y agrupa el resto; la tabla, todos
    chart_pivot = trends.top_with_others(pivot, TOP_MACHINES)

    def mode() -> str:
        return st.session_state.get("maquina_modo", MODE_STAGES)

    def controls():
        st.segmented_control(
            "Mostrar",
            [MODE_TOTAL, MODE_STAGES],
            default=MODE_STAGES,
            required=True,
            key="maquina_modo",
            label_visibility="collapsed",
            persist_state="session",
            help="Total: barras sólidas por tipo de máquina. Etapas: segmentadas por "
            "etapa actual, con el % dentro de cada tipo.",
        )

    def chart():
        if mode() == MODE_TOTAL:
            # Barras sólidas: negocios por tipo de máquina (para el informe)
            opt = charts.stacked_bars(
                chart_pivot.index.tolist(),
                [("Negocios", chart_pivot.sum(axis=1).tolist(), COTEAR_BLUE)],
                f"demanda_productos_{label}",
                y_name="Negocios",
                rotate=90,
                width=600,
                label_width=130,
            )
            opt.pop("legend", None)
            opt["grid"]["bottom"] = 8
            ui.echart(opt, height=CHART_H)
            return
        series = [
            (e, chart_pivot[e].tolist(), BITRIX_STAGE_COLORS.get(e, "#BDC3C7"))
            for e in chart_pivot.columns
        ]
        ui.echart(
            charts.stacked_bars(
                chart_pivot.index.tolist(),
                series,
                f"actividad_{label}",
                y_name="Negocios",
                rotate=90,
                width=600,
                label_width=130,
            ),
            height=CHART_H,
        )

    def table():
        if mode() == MODE_TOTAL:
            t = total.rename("Cantidad").rename_axis("Tipo maquinaria").reset_index()
            t["%"] = (t["Cantidad"] / (t["Cantidad"].sum() or 1) * 100).round(1)
            st.dataframe(
                t,
                hide_index=True,
                width="stretch",
                column_config={"%": st.column_config.NumberColumn(format="%.1f %%")},
            )
            return
        t = pivot.copy()
        t["Total"] = t.sum(axis=1)
        st.dataframe(t.reset_index(), hide_index=True, width="stretch")

    ui.chart_card("maquina_etapa", "Por máquina y etapa", chart, table, controls=controls)


def _etapas_card(b: pd.DataFrame, label: str) -> None:
    """Etapa actual de los negocios del período, en el orden del pipeline."""
    t = informe.stage_table(b)

    def chart():
        names = t["Etapa"].tolist()
        colors = [BITRIX_STAGE_COLORS.get(e, "#BDC3C7") for e in names]
        opt = charts.hbar(names, t["Cantidad"].tolist(), colors, f"etapas_{label}", label_width=200)
        ui.echart(opt, height=STAGES_H)

    def table():
        st.dataframe(
            t,
            hide_index=True,
            width="stretch",
            column_config={"%": st.column_config.NumberColumn(format="%.1f %%")},
        )

    ui.chart_card("etapas", "Etapas del pipeline", chart, table)


def _aging_card(key: str, title: str, t: pd.DataFrame, filename: str, width: int) -> None:
    """Negocios abiertos por etapa o responsable (la primera columna de ``t``),
    partidos por los días que llevan en la etapa."""

    def chart():
        series = [(name, t[name].tolist(), color) for name, color in AGE_COLORS.items()]
        opt = charts.stacked_bars(
            t.iloc[:, 0].tolist(),
            series,
            filename,
            y_name="Negocios",
            width=width,
            label_width=150,
            horizontal=True,
        )
        ui.echart(opt, height=OPEN_H)

    def table():
        st.dataframe(t, hide_index=True, width="stretch")

    ui.chart_card(key, title, chart, table)


def _cartera() -> None:
    """Negocios abiertos de todos los meses, según la última importación."""
    deals, warn = data.portfolio()
    if warn:
        st.warning(warn)
    if deals is None or deals.empty:
        return
    cutoff = data.import_date() or periods.now_ar().date()
    open_ = metrics.open_deals(deals, cutoff)
    ui.section("Cartera abierta")
    sold = metrics.sold_in_progress(deals)
    st.caption(
        f"{ui.plural(len(open_), 'negocios')} sin cerrar de todos los meses al "
        f"{cutoff:%d-%m-%y}: no depende del período elegido. No incluye los que están en "
        f"Ganado en Desarrollo ({sold}), que ya se vendieron. Los días se cuentan desde el "
        "último cambio de etapa."
    )
    if open_.empty:
        return
    c1, c2 = st.columns(2)
    with c1:
        _aging_card(
            "cartera_etapa",
            "Antigüedad por etapa",
            metrics.aging_table(open_),
            f"cartera_antiguedad_{cutoff:%d-%m-%y}",
            600,
        )
    with c2:
        if (open_["Responsable"] == metrics.NO_OWNER).all():
            with ui.card("cartera_responsable", "Por responsable"):
                st.info(
                    "Ningún negocio trae el responsable: importá un export de Bitrix con "
                    "esa columna."
                )
        else:
            _aging_card(
                "cartera_responsable",
                "Por responsable",
                metrics.owner_table(open_),
                f"cartera_responsable_{cutoff:%d-%m-%y}",
                600,
            )
    with ui.card("cartera_demorados", "Los más demorados"):
        slow = metrics.slowest(open_, SLOWEST)
        st.dataframe(style_bitrix_table(slow), hide_index=True, width="stretch")


@st.fragment
def _motivos_card(b: pd.DataFrame, label: str) -> None:
    motivos = metrics.lost_reasons(b).value_counts().reset_index()
    motivos.columns = ["Motivo", "Cantidad"]
    motivos["%"] = (
        (motivos["Cantidad"] / motivos["Cantidad"].sum() * 100).round(1)
        if not motivos.empty
        else []
    )

    def controls():
        st.segmented_control(
            "Tipo",
            [TYPE_PIE, TYPE_BAR],
            default=TYPE_PIE,
            required=True,
            key="tipo_motivos",
            label_visibility="collapsed",
            persist_state="session",
        )

    def chart():
        if motivos.empty:
            st.info("No hay negocios perdidos con motivo cargado en el período.")
            return
        names = motivos["Motivo"].tolist()
        values = motivos["Cantidad"].tolist()
        colors = [motivo_color(n) for n in names]
        if st.session_state.get("tipo_motivos", TYPE_PIE) == TYPE_BAR:
            opt = charts.hbar(names, values, colors, f"motivos_baja_{label}", label_width=140)
        else:
            opt = charts.donut(
                names,
                values,
                colors,
                f"motivos_baja_{label}",
                width=400,
                height=CHART_H,
                label_width=130,
            )
        ui.echart(opt, height=CHART_H)

    def table():
        st.dataframe(
            motivos,
            hide_index=True,
            width="stretch",
            column_config={"%": st.column_config.NumberColumn(format="%.1f %%")},
        )

    ui.chart_card("motivos", "Motivos de baja", chart, table, controls=controls)


@st.fragment
def _fuentes_card(b: pd.DataFrame, label: str) -> None:
    counts = b["Fuente"].value_counts()
    names = counts.index.tolist()  # sólo las fuentes con negocios, de mayor a menor
    values = [int(v) for v in counts.values]
    total = sum(values) or 1
    table_df = pd.DataFrame(
        {"Fuente": names, "Cantidad": values, "%": [round(v / total * 100, 1) for v in values]}
    )
    # Segmentado: las mismas fuentes partidas por la etapa actual del negocio
    pivot = (
        b.groupby(["Fuente", "Etapa"])
        .size()
        .unstack(fill_value=0)
        .reindex(index=names, fill_value=0)
    )
    pivot = pivot[
        [c for c in BITRIX_STAGE_ORDER if c in pivot.columns]
        + [c for c in pivot.columns if c not in BITRIX_STAGE_ORDER]
    ]

    def segmented() -> bool:
        return st.session_state.get("tipo_fuentes", TYPE_BAR) == TYPE_STACKED

    def controls():
        st.segmented_control(
            "Tipo",
            [TYPE_BAR, TYPE_STACKED],
            default=TYPE_BAR,
            required=True,
            key="tipo_fuentes",
            label_visibility="collapsed",
            persist_state="session",
            help="Barras sólidas: negocios por fuente. Segmentadas: etapa actual de los negocios.",
        )

    def chart():
        if segmented():
            series = [
                (e, pivot[e].tolist(), BITRIX_STAGE_COLORS.get(e, "#BDC3C7")) for e in pivot.columns
            ]
            opt = charts.stacked_bars(
                names,
                series,
                f"fuentes_etapa_{label}",
                y_name="Negocios",
                width=480,
                label_width=150,
                horizontal=True,
            )
        else:
            opt = charts.hbar(
                names,
                values,
                [source_color(n) for n in names],
                f"negocios_por_fuente_{label}",
                label_width=170,
            )
        ui.echart(opt, height=BOTTOM_H)

    def table():
        if segmented():
            t = pivot.copy()
            t["Total"] = t.sum(axis=1)
            st.dataframe(t.reset_index(), hide_index=True, width="stretch")
        else:
            st.dataframe(
                table_df,
                hide_index=True,
                width="stretch",
                column_config={"%": st.column_config.NumberColumn(format="%.1f %%")},
            )

    ui.chart_card("fuentes", "Por fuente", chart, table, controls=controls)


@st.fragment
def _campanas_card(b: pd.DataFrame, label: str) -> None:
    """Negocios de clientes que llegaron por un anuncio, por campaña ("Información
    de origen" del contacto), de mayor a menor."""
    ads = b[b["Campaña"] != ""]
    counts = ads["Campaña"].value_counts()
    names = counts.index.tolist()
    values = [int(v) for v in counts.values]
    total = sum(values) or 1

    def breakdown(col: str, order: list[str]) -> pd.DataFrame:
        pivot = ads.groupby(["Campaña", col]).size().unstack(fill_value=0)
        pivot = pivot.reindex(index=names, fill_value=0)
        return pivot[
            [c for c in order if c in pivot.columns] + [c for c in pivot.columns if c not in order]
        ]

    by_stage = breakdown("Etapa", BITRIX_STAGE_ORDER)
    by_network = breakdown("Red", list(NETWORK_COLORS))

    def mode() -> str:
        return st.session_state.get("campanas_mode", MODE_TOTAL)

    def controls():
        st.segmented_control(
            "Mostrar",
            [MODE_TOTAL, MODE_NETWORK, MODE_STAGE],
            default=MODE_TOTAL,
            required=True,
            key="campanas_mode",
            label_visibility="collapsed",
            persist_state="session",
            help="Total: negocios por campaña. Por red: Facebook o Instagram. "
            "Por etapa: etapa actual de los negocios.",
        )

    def pivot_for_mode() -> tuple[pd.DataFrame, dict[str, str]]:
        if mode() == MODE_NETWORK:
            return by_network, NETWORK_COLORS
        return by_stage, BITRIX_STAGE_COLORS

    def chart():
        if not names:
            st.info(
                "No hay negocios de clientes que llegaron por anuncios en el período. "
                "Ningún negocio trae la Información de origen del contacto: "
                "importá un export de Bitrix con todos los campos."
                if (b["Origen"] == "").all()
                else "No hay negocios de clientes que llegaron por anuncios en el período."
            )
            return
        if mode() == MODE_TOTAL:
            opt = charts.hbar(
                names, values, COTEAR_BLUE, f"negocios_por_campana_{label}", label_width=170
            )
        else:
            pivot, colors = pivot_for_mode()
            series = [(c, pivot[c].tolist(), colors.get(c, "#BDC3C7")) for c in pivot.columns]
            opt = charts.stacked_bars(
                names,
                series,
                f"campanas_{'red' if mode() == MODE_NETWORK else 'etapa'}_{label}",
                y_name="Negocios",
                width=900,
                label_width=170,
                horizontal=True,
            )
        ui.echart(opt, height=BOTTOM_H)

    def table():
        if mode() == MODE_TOTAL:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Campaña": names,
                        "Cantidad": values,
                        "%": [round(v / total * 100, 1) for v in values],
                    }
                ),
                hide_index=True,
                width="stretch",
                column_config={"%": st.column_config.NumberColumn(format="%.1f %%")},
            )
            return
        t = pivot_for_mode()[0].copy()
        t["Total"] = t.sum(axis=1)
        st.dataframe(t.reset_index(), hide_index=True, width="stretch")

    ui.chart_card("campanas", "Por campaña", chart, table, controls=controls)


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------
def render() -> None:
    period = period_filter(st.session_state["_months"])
    if period is None:
        ui.page_header("Negocios Bitrix24")
        st.info("Elegí un rango válido en la barra lateral.")
        return
    kind, start, end = period.kind, period.start, period.end
    p_start, p_end = period.previous.start, period.previous.end
    label = periods.range_label(start, end)
    prev_short = period.previous.label(short=True)

    ui.page_header(
        "Negocios Bitrix24",
        f"Negocios de venta de máquinas creados en el período · {period_vs(period)}",
    )

    with st.spinner("Cargando negocios de Bitrix…"):
        b, prev_b, monthly, trend_months, sources, warns = data.deals_with_previous(
            kind, start, end, p_start, p_end
        )
    for w in warns:
        st.warning(w)

    if all(sources.get(m) == "error" for m in period.months):
        return  # sin lectura no es "0 negocios": queda sólo el aviso
    if b.empty:
        st.info("No hay negocios de Bitrix creados en este período.")
        _cartera()
        return

    _kpis(
        metrics.deal_stats(b, end),
        metrics.deal_stats(prev_b, p_end) if prev_b is not None else None,
        f"vs. {prev_short}",
        metrics.deal_trends(monthly, trend_months),
    )

    # Los meses que todavía no empezaron no se dibujan (quedarían en 0)
    today = periods.now_ar().date()
    period_months = periods.year_months_spanning(start, min(end, today))
    if len(period_months) > 1:
        ui.section("Evolución del período")
        e1, e2 = st.columns([7, 5])
        with e1:
            _evolucion_card(b, period_months, label)
        with e2:
            _fuente_mes_card(b, period_months, label)

    ui.section("Estado del pipeline")
    c1, c2 = st.columns([7, 5])
    with c1:
        _maquina_card(b, label)
    with c2:
        _motivos_card(b, label)
    _etapas_card(b, label)

    ui.section("Distribución de negocios")
    c3, c4 = st.columns(2)
    with c3:
        _fuentes_card(b, label)
    with c4:
        zones_card(
            "zonas_negocios",
            "Por provincia",
            b["Zona"],
            "negocios",
            f"provincias_negocios_{label}",
            localities=b["Localidad"],
            toggle=True,
            height=BOTTOM_H,
        )
    _campanas_card(b, label)
    _cartera()

    listing_cols = [
        "Fecha movimiento",
        "Fecha creacion",
        "Nombre negocio",
        "Tipo maquinaria",
        "Cliente",
        "Compania",
        "Etapa",
        "Etapa anterior",
        "Responsable",
        "Fuente",
        "Campaña",
        "Motivo de baja",
        "Telefono",
        "Zona",
        "Localidad",
    ]
    listing = b[[c for c in listing_cols if c in b.columns]]
    ui.raw_data(
        "negocios",
        f"Lista de negocios del período ({len(listing)})",
        style_bitrix_table(listing),
        listing,
        f"actividad_comercial_negocios_{label}.csv",
        column_config={"Tipo maquinaria": {"hidden": True}},
    )
