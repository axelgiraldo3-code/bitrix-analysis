"""Carga y procesamiento de datos compartido por las páginas.

Lectura con caché de reportes del bot, negocios de Bitrix (pestañas que
escribe la importación del export) e índice de teléfonos, importación del
export y armado del mes procesado (reglas automáticas, clasificaciones
persistidas y cola de pendientes).
"""

from __future__ import annotations

import time
from datetime import date

import pandas as pd
import streamlit as st

from . import bitrix, cache, metrics, pending, periods, repuestos, sheets, trends
from .machinery import classify_machinery
from .phone_ar import locality_of, province_of, significant_ar

# Los negocios de Bitrix llegan por el export CSV que se importa a mano (la
# API quedó fuera del plan). Pasados estos días desde la última importación,
# el panel lateral la marca como desactualizada.
BITRIX_IMPORT_STALE_DAYS = 7
BITRIX_MEMO_TTL_SEC = 600
SHEETS_QUOTA_WARNING = (
    "Google Sheets limitó las lecturas por un momento (cuota por minuto). "
    "Algunos meses no se cargaron: reintentá en un minuto."
)
_SESSION_MEMOS = ("_bitrix_memo", "_phone_index_memo", "_sales_failed_at")
SALES_RETRY_SEC = 60


# -----------------------------------------------------------------------------
# Lectura
# -----------------------------------------------------------------------------
@st.cache_data(ttl=600, show_spinner="Descargando reportes del bot…")
def load_bot() -> pd.DataFrame:
    return cache.clean_source(sheets.read_source_bot_reports())


def _bitrix_snapshot_from_sheets(year_month: str) -> pd.DataFrame:
    """Reconstruye el DataFrame Bitrix desde la pestaña YYYY-MM_Bitrix."""
    return _prepare_snapshot(sheets.read_month_dataframe(year_month, "Bitrix"))


def _prepare_snapshot(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    df["_phone_sig"] = df["Telefono"].map(significant_ar)
    # El tipo se recalcula siempre: el snapshot puede haberse guardado con
    # una versión anterior del clasificador.
    df["Tipo maquinaria"] = df["Nombre negocio"].map(classify_machinery)
    return df


def _read_warning(e: Exception) -> str:
    if sheets.is_quota_error(e):
        return SHEETS_QUOTA_WARNING
    return f"No se pudieron leer los negocios de Bitrix: {e}"


def load_bitrix_month(year_month: str) -> tuple[pd.DataFrame, str, str]:
    """(df, origen, aviso) para un mes, desde su pestaña ``YYYY-MM_Bitrix``
    (la escribe la importación del export). origen ∈ {'snapshot','error'}.
    El resultado se memoiza en la sesión (10 min)."""
    memo = st.session_state.setdefault("_bitrix_memo", {})
    hit = memo.get(year_month)
    if hit and time.time() - hit["t"] < BITRIX_MEMO_TTL_SEC:
        return hit["v"]
    try:
        df = _bitrix_snapshot_from_sheets(year_month)
    except Exception as e:
        # No se memoiza: el próximo intento relee
        return pd.DataFrame(columns=bitrix.DEAL_COLUMNS_OUT), "error", _read_warning(e)
    if df.empty:
        df = pd.DataFrame(columns=bitrix.DEAL_COLUMNS_OUT)
    result = (df, "snapshot", "")
    memo[year_month] = {"t": time.time(), "v": result}
    return result


def _prefetch_snapshots(year_months: tuple[str, ...]) -> str:
    """Lee en un solo pedido los snapshots de los meses que no están en la
    memoria de la sesión y los deja ahí, para que ``load_bitrix_month`` no
    lea mes por mes (~3 lecturas de Sheets cada uno). Devuelve el aviso si no
    se pudieron leer ("" si no hubo problemas)."""
    memo = st.session_state.setdefault("_bitrix_memo", {})
    now = time.time()
    missing = tuple(
        ym for ym in year_months if not (ym in memo and now - memo[ym]["t"] < BITRIX_MEMO_TTL_SEC)
    )
    if len(missing) < 2:
        return ""
    try:
        tabs = sheets.read_months_batch(missing, "Bitrix")
    except Exception as e:
        return _read_warning(e)
    for ym, df in tabs.items():
        df = (
            _prepare_snapshot(df) if not df.empty else pd.DataFrame(columns=bitrix.DEAL_COLUMNS_OUT)
        )
        memo[ym] = {"t": now, "v": (df, "snapshot", "")}
    return ""


def load_bitrix_period(
    year_months: tuple[str, ...],
) -> tuple[pd.DataFrame, dict[str, str], list[str]]:
    """Agrega varios meses de Bitrix y deduplica por 'ID negocio' quedándose
    con la copia del mes más reciente. Los snapshots se leen en lote; si
    la lectura falla, esos meses quedan como error con un único aviso (sin
    caerse)."""
    frames, sources, warns = [], {}, []
    failed = _prefetch_snapshots(year_months)
    if failed:
        return (
            pd.DataFrame(columns=bitrix.DEAL_COLUMNS_OUT),
            {ym: "error" for ym in year_months},
            [failed],
        )
    for ym in year_months:
        df, src, warn = load_bitrix_month(ym)
        sources[ym] = src
        if warn and warn not in warns:
            warns.append(warn)
        if not df.empty:
            frames.append(df)
    if not frames:
        return pd.DataFrame(columns=bitrix.DEAL_COLUMNS_OUT), sources, warns
    out = pd.concat(frames, ignore_index=True)
    out = out.drop_duplicates(subset="ID negocio", keep="last")
    return out, sources, warns


def load_phone_index() -> tuple[pd.DataFrame, str]:
    """Índice de teléfonos de todos los negocios de venta (pestaña
    _bitrix_telefonos, la escribe la importación del export) y aviso. Se
    memoiza en la sesión (10 min) sólo si se pudo leer: sin el índice no se
    reconocen los contactos que ya tienen negocio."""
    memo = st.session_state.get("_phone_index_memo")
    if memo and time.time() - memo["t"] < BITRIX_MEMO_TTL_SEC:
        return memo["v"]
    try:
        df, _ts = sheets.read_phone_index()
    except Exception as e:
        empty = pd.DataFrame(columns=sheets.PHONE_INDEX_HEADERS)
        return empty, f"No se pudo leer el índice de teléfonos: {e}"
    st.session_state["_phone_index_memo"] = {"t": time.time(), "v": (df, "")}
    return df, ""


# -----------------------------------------------------------------------------
# Importación del export de Bitrix
# -----------------------------------------------------------------------------
def parse_bitrix_export(raw: bytes) -> tuple[pd.DataFrame, list[str], int]:
    """(negocios de venta de máquinas, avisos, filas del archivo). Sin
    escribir nada: es la vista previa antes de importar. ValueError si el
    archivo no es un export de negociaciones."""
    raw_df = bitrix.read_export(raw)
    return bitrix.normalize_export(raw_df), bitrix.export_warnings(raw_df), len(raw_df)


@st.cache_data(ttl=300, show_spinner="Leyendo los negocios ya importados…")
def imported_deals() -> pd.DataFrame:
    return sheets.read_all_bitrix()


def importable_count(deals: pd.DataFrame) -> int:
    return len(bitrix.importable(deals))


def compare_import(deals: pd.DataFrame) -> dict:
    """Antes de importar: lo que hay en la planilla contra el archivo."""
    return bitrix.compare_deals(imported_deals(), bitrix.importable(deals))


def verify_import(deals: pd.DataFrame) -> dict:
    """Después de importar: relee la planilla (sin caché) y la compara con el
    archivo. Si quedó bien, no hay diferencias."""
    return bitrix.compare_deals(sheets.read_all_bitrix(), bitrix.importable(deals))


def save_stage_changes(diff: dict | None) -> str:
    """Suma al historial los cambios de etapa de ``compare_import``. Va antes de
    importar: después, la planilla ya tiene las etapas nuevas y la diferencia se
    pierde. Devuelve un aviso si no se pudo; no frena la importación."""
    if not diff:
        return ""
    try:
        sheets.append_stage_changes(diff["cambios"])
    except Exception as e:
        return f"No se pudo guardar el historial de cambios de etapa: {e}"
    return ""


def import_bitrix_export(deals: pd.DataFrame) -> list[str]:
    """Escribe en Sheets lo que antes traía la API: una pestaña
    ``YYYY-MM_Bitrix`` por cada mes con actividad (negocios creados o movidos
    ese mes, con su estado actual), el índice de teléfonos y la fecha de
    importación. Todos los meses se regeneran en cada importación. Devuelve
    los meses escritos."""
    tabs = {
        ym: bitrix.month_activity(deals, ym).drop(columns=["_phone_sig"])
        for ym in bitrix.activity_months(deals)
    }
    written = sheets.write_bitrix_months(tabs)
    sheets.write_phone_index(bitrix.phone_index(deals))
    sheets.set_last_bitrix_import()
    forget_session_data()
    return written


def forget_session_data() -> None:
    """Olvida los negocios y el índice memoizados en la sesión (después de
    importar o con "Limpiar caché")."""
    for k in (*_SESSION_MEMOS, "_synced_months"):
        st.session_state.pop(k, None)


@st.cache_data(ttl=600, show_spinner=False)
def process_month(
    month_bot: pd.DataFrame, lookup: pd.DataFrame, ignored: frozenset[str]
) -> pd.DataFrame:
    """Ignorados → unificación por número/mes → reglas automáticas → nombres."""
    df = cache.filter_ignored(month_bot, set(ignored))
    df = cache.unify_recent(df)
    df = cache.apply_auto_rules(df, set(lookup["_phone_sig"]) - {""})
    df = cache.overwrite_names_from_bitrix(df, lookup)
    return df


def apply_persisted(
    df: pd.DataFrame, year_month: str, sheet_df: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Superpone las clasificaciones guardadas en la hoja del mes. La cola de
    cambios pendientes va después (``pending.apply_to_df``), cuando el mes ya
    se sincronizó. ``sheet_df``: pestaña del mes ya leída (lectura en lote de
    varios meses)."""
    try:
        persisted = sheets.load_persisted_classifications(year_month, sheet_df)
    except Exception as e:
        st.warning(f"No se pudo leer la hoja del mes {year_month}: {e}")
        persisted = {}
    out = df.copy()
    if persisted:
        mapped = out["Numero"].astype(str).map(persisted)
        out["Clasificacion interna"] = mapped.fillna(out["Clasificacion interna"])
    return out


def sync_month_if_changed(year_month: str, month_df: pd.DataFrame, ignored: set[str]) -> None:
    """Persiste el mes sólo si cambiaron (número, clasificación, nombre)
    desde la última sincronización de esta sesión."""
    if month_df.empty:
        return
    key = str(
        hash(
            tuple(
                month_df[["Numero", "Clasificacion interna", "Nombre"]]
                .astype(str)
                .itertuples(index=False)
            )
        )
    )
    synced = st.session_state.setdefault("_synced_months", {})
    if synced.get(year_month) == key:
        return
    try:
        sheets.sync_month_bot(year_month, month_df, ignored_keys=ignored)
        synced[year_month] = key
    except Exception as e:
        st.warning(f"No se pudo sincronizar el mes {year_month}: {e}")


# -----------------------------------------------------------------------------
# Contexto mensual de consultas
# -----------------------------------------------------------------------------
def load_ignored() -> set[str] | None:
    """Números a excluir; ``None`` si no se pudieron leer."""
    try:
        return sheets.load_ignored_phones()
    except Exception as e:
        st.warning(f"No se pudo leer la lista de números ignorados: {e}")
        return None


def lookups(selected_month: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(teléfono → nombre, teléfono → negocio) con los negocios del mes primero
    (más actuales) y después el índice de todos los negocios de venta."""
    bitrix_df, _src, bitrix_warn = load_bitrix_month(selected_month)
    if bitrix_warn:
        st.warning(bitrix_warn)
    phone_index, index_warn = load_phone_index()
    if index_warn:
        st.warning(index_warn)

    lookup = pd.concat(
        [
            bitrix_df.reindex(columns=["_phone_sig", "Cliente"]),
            phone_index.reindex(columns=["_phone_sig", "Cliente"]),
        ],
        ignore_index=True,
    ).fillna("")
    lookup = lookup[lookup["_phone_sig"] != ""].drop_duplicates("_phone_sig", keep="first")

    month_deals = (
        bitrix_df[bitrix_df["_phone_sig"].astype(str) != ""]
        .groupby("_phone_sig")["Nombre negocio"]
        .agg(lambda t: " | ".join(dict.fromkeys(x for x in t if x)))
        .reset_index()
        .rename(columns={"Nombre negocio": "Negocio"})
        if not bitrix_df.empty
        else pd.DataFrame(columns=["_phone_sig", "Negocio"])
    )
    deal_lookup = pd.concat(
        [month_deals, phone_index.reindex(columns=["_phone_sig", "Negocio"])],
        ignore_index=True,
    ).fillna("")
    deal_lookup = deal_lookup[deal_lookup["Negocio"].astype(str).str.strip() != ""]
    return lookup.reset_index(drop=True), deal_lookup


def month_data(
    bot_raw: pd.DataFrame,
    year_month: str,
    lookup: pd.DataFrame,
    deal_lookup: pd.DataFrame,
    ignored: set[str] | None,
    *,
    persist: bool = True,
) -> pd.DataFrame:
    """Reportes del mes procesados: ignorados, unificación, reglas automáticas,
    nombres de Bitrix, clasificaciones guardadas y pendientes, área y negocio.

    ``persist`` sincroniza el mes con Sheets (sólo el mes que se está viendo;
    el mes anterior, usado para comparar KPIs, sólo se lee). Sin la lista de
    ignorados no se sincroniza: se guardarían los números de prueba. La cola se
    superpone al final, así no se escribe hasta presionar "Sincronizar"."""
    month_bot = cache.filter_by_year_month(bot_raw, year_month)
    df = process_month(month_bot, lookup, frozenset(ignored or ()))
    df = apply_persisted(df, year_month)
    if persist and ignored is not None:
        sync_month_if_changed(year_month, df, ignored)
    df = pending.apply_to_df(df)
    df["Area"] = df["Area de interes"].map(cache.area_bucket)
    return cache.attach_deal_names(df, deal_lookup)


def current_month(bot_raw: pd.DataFrame, year_month: str) -> pd.DataFrame:
    lookup, deal_lookup = lookups(year_month)
    return month_data(bot_raw, year_month, lookup, deal_lookup, load_ignored())


def month_with_previous(
    bot_raw: pd.DataFrame, year_month: str
) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """(mes procesado, mes anterior procesado o None si no tiene reportes).
    El mes anterior se usa sólo para comparar KPIs: se lee, no se sincroniza."""
    lookup, deal_lookup = lookups(year_month)
    ignored = load_ignored()
    current = month_data(bot_raw, year_month, lookup, deal_lookup, ignored)
    prev_ym = periods.shift_months(year_month, -1)
    if cache.filter_by_year_month(bot_raw, prev_ym).empty:
        return current, None
    return current, month_data(bot_raw, prev_ym, lookup, deal_lookup, ignored, persist=False)


TREND_MONTHS = 6


def bot_history(
    bot_raw: pd.DataFrame,
    year_month: str,
    current: pd.DataFrame,
    prev: pd.DataFrame | None,
    n: int = TREND_MONTHS,
) -> list[tuple[str, pd.DataFrame | None]]:
    """[(mes, consultas procesadas o None si no hay reportes), ...] de los
    últimos ``n`` meses hasta ``year_month`` (el más viejo primero).

    El mes actual y el anterior ya vienen procesados; los demás se procesan
    acá con sus clasificaciones guardadas, leídas en un solo pedido a
    Sheets. Sólo se leen, no se sincronizan."""
    months = [periods.shift_months(year_month, -i) for i in range(n - 1, -1, -1)]
    known = {year_month: current, periods.shift_months(year_month, -1): prev}
    out = read_months(bot_raw, months, year_month, known=known)
    return [(m, out[m]) for m in months]


def read_months(
    bot_raw: pd.DataFrame,
    months: list[str],
    anchor: str,
    known: dict[str, pd.DataFrame | None] | None = None,
) -> dict[str, pd.DataFrame | None]:
    """{mes: consultas procesadas o None si no tiene reportes} para ``months``.

    Los de ``known`` ya vienen procesados; el resto se procesa acá con sus
    clasificaciones guardadas, leídas en un solo pedido a Sheets (``anchor``:
    mes de los negocios para los nombres de Bitrix). Sólo se leen, no se
    sincronizan."""
    out = dict(known or {})
    todo = [m for m in months if m not in out and not cache.filter_by_year_month(bot_raw, m).empty]
    if todo:
        lookup, deal_lookup = lookups(anchor)
        ignored = load_ignored()
        try:
            tabs = sheets.read_months_batch(tuple(todo), "Bot")
        except Exception as e:
            st.warning(f"No se pudieron leer las clasificaciones de meses anteriores: {e}")
            tabs = {}
        for m in todo:
            month_bot = cache.filter_by_year_month(bot_raw, m)
            df = process_month(month_bot, lookup, frozenset(ignored or ()))
            df = apply_persisted(df, m, tabs.get(m, pd.DataFrame(columns=sheets.BOT_HEADERS)))
            df = pending.apply_to_df(df)
            df["Area"] = df["Area de interes"].map(cache.area_bucket)
            out[m] = cache.attach_deal_names(df, deal_lookup)
    return {m: out.get(m) for m in months}


def _clip(frames: list[pd.DataFrame | None], start, end) -> pd.DataFrame | None:
    """Une los meses y deja sólo las consultas entre ``start`` y ``end``
    (inclusive; recorta los meses de borde de un rango personalizado).
    ``None`` si ningún mes tiene reportes."""
    frames = [f for f in frames if f is not None]
    if not frames:
        return None
    df = pd.concat(frames, ignore_index=True)
    day = pd.to_datetime(df["_dt"], errors="coerce").dt.date
    return df[(day >= start) & (day <= end)].reset_index(drop=True)


def period_data(bot_raw: pd.DataFrame, period: periods.Period) -> pd.DataFrame:
    """Consultas del período (sin el anterior). En "Mes" es ``current_month``."""
    if period.is_month:
        return current_month(bot_raw, period.year_month)
    by_month = read_months(bot_raw, period.months, period.last_month)
    df = _clip([by_month[m] for m in period.months], period.start, period.end)
    return df if df is not None else pd.DataFrame(columns=[*bot_raw.columns, "Area", "Negocio"])


def period_with_previous(
    bot_raw: pd.DataFrame, period: periods.Period
) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """(consultas del período, del período anterior o None si no tiene
    reportes). En "Mes" es ``month_with_previous`` (el mes visto se
    sincroniza); en los demás períodos todos los meses se leen en un solo
    pedido y no se sincronizan."""
    if period.is_month:
        return month_with_previous(bot_raw, period.year_month)
    prev = period.previous
    months = list(dict.fromkeys(prev.months + period.months))
    by_month = read_months(bot_raw, months, period.last_month)
    current = _clip([by_month[m] for m in period.months], period.start, period.end)
    previous = _clip([by_month[m] for m in prev.months], prev.start, prev.end)
    if current is None:  # las páginas muestran "Sin datos" con el df vacío
        current = pd.DataFrame(columns=[*bot_raw.columns, "Area", "Negocio"])
    if previous is not None and previous.empty:
        previous = None
    return current, previous


# -----------------------------------------------------------------------------
# Negocios de un período
# -----------------------------------------------------------------------------
def deals_created_between(start, end) -> tuple[pd.DataFrame, dict[str, str], list[str]]:
    """Negocios creados dentro de [start, end] (con su etapa actual), a partir
    de los meses de Bitrix que cubren el período."""
    months = tuple(periods.year_months_spanning(start, end))
    df, sources, warns = load_bitrix_period(months)
    b = df.copy()
    if b.empty:
        return b, sources, warns
    b["_mov_dt"] = pd.to_datetime(b["Fecha movimiento"], format="%d-%m-%y", errors="coerce")
    b["_cre_dt"] = pd.to_datetime(b["Fecha creacion"], format="%d-%m-%y", errors="coerce")
    in_created = (b["_cre_dt"] >= pd.Timestamp(start)) & (b["_cre_dt"] <= pd.Timestamp(end))
    b = b[in_created].sort_values("_mov_dt", ascending=False).copy()
    b["Zona"] = b["Telefono"].map(province_of)
    b["Localidad"] = b["Telefono"].map(locality_of)
    if "Etapa anterior" not in b.columns:
        b["Etapa anterior"] = ""
    return b, sources, warns


def deals_with_previous(kind: str, start, end, p_start, p_end):
    """(negocios del período, del período anterior o None, KPIs por mes para
    la tendencia o None, sus meses o None, orígenes de lectura, avisos).

    En "Mes" se leen los últimos 6 meses de una vez: el anterior y la
    tendencia salen de ahí. En los demás períodos no hay mini línea (la
    evolución se ve en la tarjeta "Mes a mes")."""
    b, sources, warns = deals_created_between(start, end)
    if kind != "Mes":
        prev_b, prev_sources, prev_warns = deals_created_between(p_start, p_end)
        prev_ok = any(src != "error" for src in prev_sources.values())
        return (
            metrics.canonicalize_deals(b),
            metrics.canonicalize_deals(prev_b) if prev_ok else None,
            None,
            None,
            sources,
            warns + prev_warns,
        )

    ym = f"{start.year:04d}-{start.month:02d}"
    months = [periods.shift_months(ym, -i) for i in range(TREND_MONTHS - 1, -1, -1)]
    h_start = periods.month_bounds(months[0])[0]
    hist, h_sources, h_warns = deals_created_between(h_start, end)
    hist = metrics.canonicalize_deals(hist)
    by_m = {
        m: (hist[hist["_cre_dt"].map(trends.month_key) == m] if not hist.empty else hist)
        for m in months
    }
    # Un mes sin lectura posible no tiene datos (no "0 negocios")
    monthly = [
        metrics.deal_stats(by_m[m], periods.month_bounds(m)[1])
        if h_sources.get(m) != "error"
        else None
        for m in months
    ]
    prev_ym = months[-2]
    prev_b = by_m[prev_ym] if h_sources.get(prev_ym) != "error" else None
    trend = [m if m is not None else metrics.deal_stats(None) for m in monthly]
    return (
        metrics.canonicalize_deals(b),
        prev_b,
        trend,
        months,
        {**h_sources, **sources},
        warns + [w for w in h_warns if w not in warns],
    )


# -----------------------------------------------------------------------------
# Cartera: negocios de todos los meses
# -----------------------------------------------------------------------------
def portfolio() -> tuple[pd.DataFrame | None, str]:
    """(todos los negocios importados, uno por ID, con fechas y nombres
    unificados; aviso). ``None`` si no se pudieron leer."""
    try:
        df = imported_deals()
    except Exception as e:
        return None, _read_warning(e)
    return metrics.with_dates(metrics.canonicalize_deals(_prepare_snapshot(df))), ""


def import_date() -> date | None:
    """Día de la última importación de Bitrix: hasta ahí llegan las etapas."""
    try:
        ts = sheets.get_last_bitrix_import()
    except Exception:
        return None
    return ts.date() if ts else None


# -----------------------------------------------------------------------------
# Meses del filtro
# -----------------------------------------------------------------------------
def _sales_months() -> list[str]:
    """Meses con ventas de repuestos; vacío si no se pueden leer. Un error no
    frena a las demás páginas, y no se vuelve a probar en cada interacción."""
    failed_at = st.session_state.get("_sales_failed_at", 0)
    if time.time() - failed_at < SALES_RETRY_SEC:
        return []
    try:
        return repuestos.sale_months(sheets.read_parts_sales()[0])
    except Exception:
        st.session_state["_sales_failed_at"] = time.time()
        return []


def filter_months(months_bot: list[str]) -> tuple[list[str], str]:
    """(meses del filtro, mes inicial), iguales para todas las páginas: los que
    tienen consultas o ventas y el actual, del más nuevo al más viejo. El
    inicial es el último con consultas."""
    current = periods.now_ar().strftime("%Y-%m")
    months = sorted({*months_bot, *_sales_months(), current}, reverse=True)
    return months, months_bot[0] if months_bot else current
