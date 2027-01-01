"""COTEAR · Informe de Actividad Comercial (dashboard Streamlit).

Ejecutar localmente:
    streamlit run app.py

Estructura: este archivo arma la página (estilos, datos comunes, barra
lateral y navegación); cada página está en ``views/``.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from utils import cache, data, pending, periods, sheets, ui
from views import analisis, ayuda, clasificacion, dashboard, negocios, reporte, repuestos

st.set_page_config(
    page_title="COTEAR · Informe de Actividad Comercial",
    # Ícono propio (fondo azul Cotear): el de Material se pierde en pestañas oscuras
    page_icon=str(Path(__file__).parent / "assets" / "favicon.png"),
    layout="wide",
    initial_sidebar_state="expanded",
)
ui.inject_css()


# --- Recuperación de cola pendiente desde disco (una vez por sesión) ---------
_recovered = pending.load_from_disk_once()
if _recovered:
    with st.container(border=True):
        st.warning(
            f"Se encontraron **{_recovered} cambios sin sincronizar** "
            "de una sesión anterior. Revisá y decidí qué hacer."
        )
        st.dataframe(pending.as_dataframe(), hide_index=True, width="stretch")
        rc1, rc2, _ = st.columns([1, 1, 4])
        rc1.button(
            "Mantener en cola",
            type="primary",
            key="pending_recover_keep",
            on_click=pending.keep_recovered,
        )
        rc2.button("Descartar todo", key="pending_recover_discard", on_click=pending.clear)


# --- Navegación (antes de cargar datos: la Ayuda no los necesita) ----------
page = st.navigation(
    [
        st.Page(
            dashboard.render,
            title="Dashboard",
            icon=":material/space_dashboard:",
            url_path="dashboard",
            default=True,
        ),
        st.Page(
            reporte.render,
            title="Reporte de consultas",
            icon=":material/insights:",
            url_path="reporte",
        ),
        st.Page(
            negocios.render,
            title="Negocios Bitrix24",
            icon=":material/handshake:",
            url_path="negocios",
        ),
        st.Page(
            repuestos.render,
            title="Ventas de repuestos",
            icon=":material/sell:",
            url_path="repuestos",
        ),
        st.Page(
            clasificacion.render,
            title="Clasificación manual",
            icon=":material/fact_check:",
            url_path="clasificacion",
        ),
        st.Page(
            analisis.render,
            title="Análisis preliminar",
            icon=":material/science:",
            url_path="analisis",
        ),
        st.Page(ayuda.render, title="Ayuda", icon=":material/help:", url_path="ayuda"),
    ]
)
# La Ayuda abre aunque no se puedan leer los datos (sin filtros ni panel de datos)
if page.url_path == "ayuda":
    page.run()
    st.stop()


# --- Reportes del bot (comunes al resto de las páginas) ---------------------
# Ventas de repuestos no depende del bot: abre aunque no se pueda leer
_needs_bot = page.url_path != "repuestos"
try:
    _bot_raw = data.load_bot()
except Exception as e:
    if _needs_bot:
        st.error(f"No se pudieron leer los reportes del bot: {e}")
        st.stop()
    _bot_raw = None

_months_bot = cache.available_year_months(_bot_raw) if _bot_raw is not None else []
if not _months_bot and _needs_bot:
    st.info("No hay reportes del bot todavía.")
    st.stop()
st.session_state["_bot_raw"] = _bot_raw
st.session_state["_months_bot"] = _months_bot
st.session_state["_months"], st.session_state["_month_default"] = data.filter_months(_months_bot)

st.sidebar.markdown("### Filtros")
page.run()


# --- Barra lateral: datos y cambios pendientes ------------------------------
def _sync_pending() -> None:
    by_month: dict[str, list[dict]] = defaultdict(list)
    for v in pending.get().values():
        row = {
            "Fecha": v.get("Fecha", ""),
            "Numero": v["Numero"],
            "Nombre": v.get("Nombre", ""),
            "Clasificacion interna": v.get("Clasificacion interna", ""),
        }
        try:
            d = datetime.strptime(str(row["Fecha"]), "%d-%m-%y")
            ym = f"{d.year:04d}-{d.month:02d}"
        except ValueError:
            ym = st.session_state.get("mes", st.session_state["_month_default"])
        by_month[ym].append(row)
    try:
        for ym, rs in by_month.items():
            sheets.batch_upsert_bot_rows(ym, rs, key_col="Numero")
        n = pending.count()
        pending.clear()
        st.session_state.pop("_synced_months", None)
        st.toast(f"Sincronizados {n} cambios.", icon=":material/check_circle:")
        st.rerun()
    except Exception as e:
        st.sidebar.error(f"Error al sincronizar (la cola queda intacta): {e}")


@st.dialog("Importar export de Bitrix", width="medium")
def bitrix_import_dialog() -> None:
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
    st.dataframe(
        deals["Etapa"].value_counts().rename_axis("Etapa").reset_index(name="Negocios"),
        hide_index=True,
        width="stretch",
    )
    if st.button("Importar", icon=":material/upload:", type="primary", width="stretch"):
        try:
            with st.spinner("Guardando en Google Sheets…"):
                written = data.import_bitrix_export(deals)
        except Exception as e:
            st.error(f"No se pudo guardar en Google Sheets: {e}")
            return
        st.cache_data.clear()
        st.toast(
            f"Bitrix importado: {len(deals)} negocios en {len(written)} meses.",
            icon=":material/check_circle:",
        )
        st.rerun()


with st.sidebar:
    st.divider()
    st.markdown("### Cambios pendientes")
    _pending_count = pending.count()
    if _pending_count == 0:
        st.caption("Sin cambios en cola.")
    else:
        st.badge(f"{_pending_count} pendientes", color="blue")
        with st.expander("Ver pendientes"):
            st.dataframe(pending.as_dataframe(), hide_index=True, width="stretch")
        sync_col, disc_col = st.columns(2)
        if sync_col.button(
            "Sincronizar",
            icon=":material/upload:",
            type="primary",
            key="pending_sync",
            width="stretch",
        ):
            _sync_pending()
        if disc_col.button("Descartar", key="pending_discard", width="stretch"):
            pending.clear()
            st.rerun()

    st.markdown("### Datos")
    try:
        last_import, import_unknown = sheets.get_last_bitrix_import(), ""
    except Exception as e:
        quota = sheets.is_quota_error(e)
        last_import = None
        import_unknown = "cuota de Google Sheets" if quota else "Google Sheets no responde"
    if import_unknown:
        st.caption(
            ":material/hourglass_empty: Bitrix: estado no disponible "
            f"({import_unknown}, reintentá en un minuto)"
        )
    elif last_import:
        # Las importaciones anteriores se guardaron con la hora del servidor (UTC)
        age_days = max((periods.now_ar() - last_import).days, 0)
        if age_days < data.BITRIX_IMPORT_STALE_DAYS:
            icon, state = ":material/check_circle:", "al día"
        else:
            icon, state = ":material/schedule:", "desactualizado"
        st.caption(
            f"{icon} Bitrix: {state} (importado "
            f"{last_import.strftime('%d-%m-%y %H:%M')}, hace {age_days} d)"
        )
    else:
        st.caption(":material/cloud_off: Bitrix: sin importar")
    if st.button(
        "Importar export de Bitrix",
        icon=":material/upload_file:",
        type="primary",
        width="stretch",
        help="Sube el CSV de negociaciones exportado de Bitrix24: actualiza los "
        "negocios de todos los meses y el índice de teléfonos.",
    ):
        bitrix_import_dialog()
    if st.button("Limpiar caché", width="stretch"):
        st.cache_data.clear()
        data.forget_session_data()
        st.rerun()
