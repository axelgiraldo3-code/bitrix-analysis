"""Página "Análisis preliminar": pruebas de gráficos que cruzan el bot con
Bitrix antes de pasarlos al reporte. Hoy: embudo consultas → ganados e
informe del período descargable (Markdown con las tablas y los gráficos
enlazados)."""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import streamlit as st

from utils import charts, data, funnel, informe, periods, sheets, ui
from utils.branding import COTEAR_GRAY
from utils.styling import style_bitrix_table
from views.common import period_filter


def _deals_for(period: periods.Period) -> tuple[pd.DataFrame, list[str]]:
    """Negocios con actividad en el período y en el mes siguiente (una
    consulta de fin de período puede generar el negocio a principios del
    otro). Sólo los meses que ya empezaron."""
    months = period.months_to_date() or [period.year_month]
    nxt = periods.shift_months(months[-1], 1)
    if nxt <= periods.now_ar().strftime("%Y-%m"):
        months.append(nxt)
    deals, _sources, warns = data.load_bitrix_period(tuple(months))
    return deals, warns


def _embudo_card(counts: list[int], period: periods.Period) -> None:
    stages = funnel.stages(period.noun)
    first = counts[0] or 1
    table_df = pd.DataFrame(
        {
            "Etapa": stages,
            "Cantidad": counts,
            "% de las consultas": [round(c / first * 100, 1) for c in counts],
            "% de la etapa anterior": [None]
            + [round(c / p * 100, 1) if p else None for p, c in zip(counts, counts[1:])],
        }
    )

    # Mientras sea la única tarjeta de la sección, gráfico y tabla van lado a
    # lado (sin Gráfico ⇄ Datos) para que el embudo no ocupe todo el ancho.
    with ui.card("embudo", "Embudo de consultas"):
        c_chart, c_table = st.columns([3, 2], vertical_alignment="center")
        with c_chart:
            ui.echart(
                charts.funnel(stages, counts, funnel.COLORS, f"embudo_{period.slug}"), height=420
            )
        with c_table:
            st.dataframe(
                table_df,
                hide_index=True,
                width="stretch",
                column_config={
                    "% de las consultas": st.column_config.NumberColumn(format="%.1f %%"),
                    "% de la etapa anterior": st.column_config.NumberColumn(format="%.1f %%"),
                },
            )


def _previous_deals(period: periods.Period) -> pd.DataFrame | None:
    """Negocios creados en el período anterior; ``None`` si no hay o no se
    pudieron leer (el informe muestra "—", no 0)."""
    prev = period.previous
    deals, sources, _warns = data.deals_created_between(prev.start, prev.end)
    return None if deals.empty or "error" in sources.values() else deals


def _parts_sales() -> pd.DataFrame | None:
    """Ventas de repuestos; sin lectura, el informe sale sin esa sección."""
    try:
        return sheets.read_parts_sales()[0]
    except Exception as e:
        st.warning(f"No se pudieron leer las ventas de repuestos: {e}")
        return None


def _informe_card(period: periods.Period, build: Callable[[], bytes]) -> None:
    """Borrador del reporte de actividad del período para completar a mano."""
    with ui.card("informe", "Reporte de actividad"):
        st.markdown(
            f"Borrador del reporte de **{period.label()}** con las tablas ya armadas: "
            "variaciones contra el período anterior, calidad de las consultas, embudo, "
            "fuentes y campañas, cierres y motivos de baja, etapas, demanda de "
            "productos y ventas de repuestos. Debajo del título detalla el período "
            "trabajado. Los gráficos se enlazan con el nombre que les pone la app al "
            "descargarlos (con este mismo período elegido): guardalos en una carpeta img "
            "junto a la nota. Las conclusiones quedan marcadas para revisar y completar."
        )
        st.download_button(
            "Descargar informe (.md)",
            data=build,
            file_name=informe.file_name(period),
            mime="text/markdown",
            icon=":material/download:",
            on_click="ignore",
            key="dl_informe",
        )


def render() -> None:
    bot_raw = st.session_state["_bot_raw"]
    period = period_filter(st.session_state["_months"])
    if period is None:
        ui.page_header("Análisis preliminar")
        st.info("Elegí un rango válido en la barra lateral.")
        return
    ui.page_header("Análisis preliminar", f"Gráficos en prueba · {period.label()}")

    df, prev_df = data.period_with_previous(bot_raw, period)
    if df.empty:
        st.info(f"Sin datos en el {period.noun} seleccionado.")
        return
    deals, warns = _deals_for(period)
    for w in warns:
        st.warning(w)

    matched = funnel.match_deals(df, deals)
    counts = funnel.funnel_counts(df, matched)
    portfolio, portfolio_warn = data.portfolio()
    if portfolio_warn and portfolio_warn not in warns:
        st.warning(portfolio_warn)
    if portfolio is not None and portfolio.empty:
        portfolio = None  # Bitrix sin importar
    origins = funnel.deal_origin(matched, portfolio) if portfolio is not None else None

    ui.section("De la consulta a la venta")
    _embudo_card(counts, period)
    after = "en el siguiente" if period.is_month else "en el mes siguiente"
    st.markdown(
        f"<div style='color:{COTEAR_GRAY};font-size:.82rem;margin-top:.4rem'>"
        "Las consultas derivadas se cruzan por teléfono con los negocios que tuvieron "
        f"actividad en el {period.noun} o {after}; si hay varios, cuenta el más avanzado. "
        "<b>Cotizadas</b>: el negocio llegó a <i>Cotizado aguardando devolución</i> o más "
        "(un perdido cuenta si se perdió después de cotizar). "
        "<b>Ganadas</b>: <i>Ganado en Desarrollo</i> o <i>Cerrado Ganado</i>.</div>",
        unsafe_allow_html=True,
    )
    if origins is not None and len(origins):
        n = origins.value_counts()
        st.markdown(
            f"De las {len(origins)} derivadas: **{n.get(funnel.DEAL_NEW, 0)}** con negocio "
            f"nuevo, **{n.get(funnel.DEAL_PREVIOUS, 0)}** de contactos que ya tenían uno y "
            f"**{n.get(funnel.DEAL_MISSING, 0)}** sin negocio con ese teléfono."
        )

    ui.section(f"Informe del {period.noun}")
    _informe_card(
        period,
        informe.md_builder(
            df,
            deals,
            period,
            counts,
            prev_bot=prev_df,
            prev_deals=_previous_deals(period),
            portfolio=portfolio,
            cutoff=data.import_date(),
            origins=origins,
            parts=_parts_sales(),
        ),
    )

    cols = ["Fecha", "Nombre", "Numero", "Negocio Bitrix", "Etapa Bitrix"]
    if origins is not None:
        matched["Origen del negocio"] = origins
        cols.append("Origen del negocio")
    listing = matched[cols].rename(columns={"Negocio Bitrix": "Negocio", "Etapa Bitrix": "Etapa"})
    ui.raw_data(
        "embudo",
        f"Consultas derivadas y su negocio ({len(listing)})",
        style_bitrix_table(listing),
        listing,
        f"embudo_consultas_{period.slug}.csv",
    )
