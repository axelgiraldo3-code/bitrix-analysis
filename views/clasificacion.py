"""Página "Clasificación manual": revisar y reclasificar los reportes del mes."""

from __future__ import annotations

import zlib

import pandas as pd
import streamlit as st

from utils import bot_report, cache, data, pending, periods, ui
from utils.branding import CLASSIFICATION_OPTIONS
from utils.styling import style_bot_table
from views.common import month_filter


def _cell(text: str) -> str:
    """Texto para una celda de la tabla Markdown: un "|" o un salto de línea en
    un nombre de WhatsApp la desarma."""
    return " ".join(str(text).split()).replace("|", "\\|") or "—"


def _table_key(month_df: pd.DataFrame) -> str:
    """Depende de las filas: la selección se guarda por posición y, con otras
    filas, quedaría elegido otro contacto."""
    rows = "|".join(month_df["Fecha"] + month_df["Numero"])
    return f"picker_{zlib.crc32(rows.encode())}"


@st.fragment
def _body(month_df: pd.DataFrame) -> None:
    """Fragmento: seleccionar filas o cambiar el desplegable no re-ejecuta la
    página completa."""
    picker_cols = ["Fecha", "Nombre", "Numero", "Area de interes", "Clasificacion interna"]
    picker_df = month_df[picker_cols].copy()
    picker_df["Nombre"] = picker_df["Nombre"].replace("", "(sin nombre)")

    with ui.card("picker", "Reportes del mes", "Seleccioná un contacto para clasificar"):
        event = st.dataframe(
            style_bot_table(picker_df),
            hide_index=True,
            width="stretch",
            height=min(38 * (len(picker_df) + 1) + 3, 420),
            on_select="rerun",
            selection_mode="single-row",
            key=_table_key(month_df),
        )
    sel_rows = event.selection.rows if event.selection else []
    sel_rows = [i for i in sel_rows if i < len(month_df)]
    if not sel_rows:
        st.info("Elegí una fila de la tabla para ver el detalle.", icon=":material/touch_app:")
        return

    row = month_df.iloc[sel_rows[0]]
    current_class = row["Clasificacion interna"] or cache.SIN_CLASIFICAR
    try:
        default_idx = CLASSIFICATION_OPTIONS.index(current_class)
    except ValueError:
        default_idx = CLASSIFICATION_OPTIONS.index(cache.SIN_CLASIFICAR)

    with ui.card("detalle", "Detalle de la consulta"):
        tbl_col, cls_col, btn_col = st.columns([6, 3, 1.4], vertical_alignment="bottom")
        with tbl_col:
            st.markdown(
                f"""
| Número | Nombre | Fecha | Área de interés |
|---|---|---|---|
| **{row["Numero"]}** | {_cell(row["Nombre"])} | {row["Fecha"]} | {_cell(row["Area de interes"])} |
"""
            )
        with cls_col:
            new_class = st.selectbox(
                "Clasificación interna",
                CLASSIFICATION_OPTIONS,
                index=default_idx,
                # Con la clasificación en la key, al quitar el cambio de la cola
                # o descartarlo el desplegable vuelve a la anterior
                key=f"class_select_{row['Numero']}_{row['Fecha']}_{current_class}",
            )
        with btn_col:
            if st.button(
                "Guardar",
                icon=":material/save:",
                key=f"save_{row['Numero']}",
                type="primary",
                help="Guardar clasificación",
            ):
                pending.add(
                    str(row["Numero"]),
                    {
                        "Fecha": row["Fecha"],
                        "Nombre": row["Nombre"],
                        "Clasificacion interna": new_class,
                    },
                )
                st.toast(f"En cola: {row['Numero']} → {new_class}", icon=":material/inbox:")
                st.rerun(scope="app")

        if pending.has(row["Numero"], row["Fecha"]):
            if st.button("Quitar de la cola", key=f"unqueue_{row['Numero']}"):
                pending.remove(row["Numero"], row["Fecha"])
                st.rerun(scope="app")

        details = [(label, row[col]) for col, label in bot_report.DETAIL_FIELDS.items() if row[col]]
        if details:
            st.markdown("**Datos del reporte**")
            # st.table y no st.dataframe: los textos largos bajan de renglón
            st.table(pd.DataFrame(details, columns=["Dato", "Valor"]).set_index("Dato"))

        st.markdown("**Resumen de la consulta**")
        st.text_area(
            "Resumen",
            value=row["Resumen general"],
            height=220,
            label_visibility="collapsed",
            disabled=True,
        )


def render() -> None:
    month = month_filter(st.session_state["_months"])
    ui.page_header(
        "Clasificación manual", f"Reportes del bot · {periods.month_label(month, full=True)}"
    )
    month_df = data.current_month(st.session_state["_bot_raw"], month)
    if month_df.empty:
        st.info("Sin reportes en el mes seleccionado.")
        return
    _body(month_df.copy())
