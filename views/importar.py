"""Diálogo "Importar export de Bitrix": vista previa comparada con lo que ya está
importado, importación y recuento de lo que quedó en la planilla.

Importar reemplaza los negocios de todos los meses: un export con filtros
borraría los que no trae. Por eso se muestra qué falta y se pide confirmarlo.

Se abre según ``st.session_state`` (``STATE``), así sigue abierto al recargar la
página después de importar, con el resultado y los datos nuevos detrás."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from utils import data, ui

STATE = "_bitrix_import"


def open_dialog() -> None:
    st.session_state[STATE] = {}


def _close() -> None:
    st.session_state.pop(STATE, None)


def render() -> None:
    """Muestra el diálogo si está abierto."""
    if STATE in st.session_state:
        _dialog()


def _comparison(diff: dict) -> None:
    """Recuento antes y después, en total y por etapa, y los que faltan."""
    cols = st.columns(4)
    cols[0].metric("Antes", diff["antes"])
    cols[1].metric("Después", diff["despues"], diff["despues"] - diff["antes"])
    cols[2].metric("Nuevos", diff["nuevos"])
    cols[3].metric(
        "Faltan", len(diff["faltan"]), help="Estaban importados y no están en el archivo"
    )
    st.dataframe(diff["etapas"], hide_index=True, width="stretch")
    if diff["cambian"]:
        st.caption(f"{ui.plural(diff['cambian'], 'negocios')} con otra etapa que antes.")
    if not diff["faltan"].empty:
        with st.expander(f"Ver los que faltan ({len(diff['faltan'])})"):
            st.dataframe(diff["faltan"], hide_index=True, width="stretch")


def _result(state: dict) -> None:
    """Último paso: qué quedó en la planilla."""
    check, total = state["check"], state["total"]
    if check is None:
        st.warning(
            "Los negocios se importaron, pero no se pudo volver a leer la planilla para "
            f"verificarlos: {state['error']}"
        )
    elif check["nuevos"] or check["cambian"] or len(check["faltan"]):
        st.error(
            f"La planilla no quedó igual que el archivo: tiene {check['antes']} negocios y el "
            f"archivo, {total}. Volvé a importar."
        )
    else:
        st.success(
            f"Verificado: la planilla tiene los {total} negocios del archivo, con la misma etapa.",
            icon=":material/check_circle:",
        )
    if state["history"]:
        st.warning(state["history"])
    if state["diff"]:
        _comparison(state["diff"])
    if st.button("Listo", type="primary", width="stretch", key="bitrix_import_done"):
        _close()
        st.rerun()


@st.dialog("Importar export de Bitrix", width="medium", on_dismiss=_close)
def _dialog() -> None:
    state = st.session_state[STATE]
    if "total" in state:
        _result(state)
        return
    st.markdown(
        "En Bitrix24: **CRM › Negociaciones**, pipeline *Venta de máquinas*, vista de "
        "lista **sin filtros** (incluidas las cerradas) › :material/settings: › "
        "**Exportar a CSV** con "
        "todos los campos. Subí el archivo tal cual, **sin abrirlo en Excel** (corta "
        "los teléfonos)."
    )
    up = st.file_uploader("Archivo CSV", type=["csv"], key="bitrix_export_file")
    if up is None:
        return
    try:
        deals, warns, total = data.parse_bitrix_export(up.getvalue())
    except Exception as e:
        st.error(f"No se pudo leer el archivo: {e}")
        return
    for w in warns:
        st.warning(w)
    if deals.empty:
        st.error("El archivo no tiene negocios de venta de máquinas.")
        return
    first = deals["_created"].min()
    since = f" (creados desde el {first:%d-%m-%y})" if pd.notna(first) else ""
    st.markdown(
        f"**{len(deals)} negocios de venta de máquinas** de {total} filas{since}. "
        "Los demás tipos de negociación (repuestos, mantenimiento) no se importan."
    )

    diff, confirmed = None, True
    try:
        diff = data.compare_import(deals)
    except Exception as e:
        st.warning(f"No se pudieron leer los negocios ya importados para compararlos: {e}")
        confirmed = st.checkbox("Importar sin comparar", key="bitrix_import_blind")
    if diff:
        _comparison(diff)
        missing = len(diff["faltan"])
        if missing:
            st.warning(
                f"**{'Falta' if missing == 1 else 'Faltan'} {ui.plural(missing, 'negocios')}** de los "
                "que hoy están en la app. Si se eliminaron en Bitrix, está bien. Si no, el export "
                "tenía filtros: al importarlo dejan de contarse en todos los meses."
            )
            confirmed = st.checkbox("Importar igual, sin esos negocios", key="bitrix_import_ok")

    if st.button(
        "Importar",
        icon=":material/upload:",
        type="primary",
        width="stretch",
        key="bitrix_import_run",
        disabled=not confirmed,
    ):
        try:
            with st.spinner("Guardando en Google Sheets…"):
                history_warning = data.save_stage_changes(diff)
                data.import_bitrix_export(deals)
        except Exception as e:
            data.imported_deals.clear()  # pudo escribirse una parte
            st.error(f"No se pudo guardar en Google Sheets: {e}")
            return
        st.cache_data.clear()
        check, error = None, ""
        try:
            with st.spinner("Verificando lo que se guardó…"):
                check = data.verify_import(deals)
        except Exception as e:
            error = str(e)
        st.session_state[STATE] = {
            "diff": diff,
            "check": check,
            "error": error,
            "history": history_warning,
            "total": data.importable_count(deals),
        }
        st.rerun()
