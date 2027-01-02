"""Google Sheets I/O via gspread.

Convenciones:
- Libro FUENTE: reportes crudos del bot (una sola pestaña, sin cabecera).
- Libro DESTINO: persistencia con pestañas por mes: 'YYYY-MM_Bot' y 'YYYY-MM_Bitrix'.
  Excepción: las ventas de repuestos van en una sola pestaña ('Repuestos_Ventas')
  y el historial de cambios de etapa, en '_bitrix_cambios'.
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TypeVar

import gspread
import pandas as pd
import streamlit as st
from google.auth.exceptions import TransportError
from google.oauth2.service_account import Credentials
from gspread.utils import ValueRenderOption

from . import bitrix, repuestos
from .bot_report import SOURCE_COLUMNS
from .periods import now_ar

T = TypeVar("T")

SIN_CLASIFICAR = "SIN CLASIFICAR"

# Snapshot local de lecturas caras a Sheets. Se usa como fallback cuando la
# API falla.
_CACHE_DIR = Path("data") / "cache"
_BOT_SNAPSHOT = _CACHE_DIR / "bot_reports.json"

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


# ---------------------------------------------------------------------------
# Wrapper de reintentos: cubre errores transitorios de Sheets (500/503/429)
# ---------------------------------------------------------------------------
def _transient(e: Exception) -> bool:
    """Vale la pena repetir el pedido: corte de red, cuota o falla de Google. No
    lo es un permiso, una pestaña que no existe o un error de programación."""
    if isinstance(e, gspread.exceptions.APIError):
        status = getattr(getattr(e, "response", None), "status_code", None)
        return status is None or status in (408, 429) or status >= 500
    return isinstance(e, (OSError, TransportError)) and not isinstance(e, PermissionError)


def _with_retry(
    fn: Callable[[], T],
    retries: int = 3,
    base_delay: float = 0.5,
    when: Callable[[Exception], bool] = _transient,
) -> T:
    """Ejecuta ``fn`` y lo repite si falla por un error que cumple ``when``.

    Repetir una lectura o escribir de nuevo las mismas celdas no tiene riesgo.
    Agregar o borrar filas sí (Sheets pudo aplicarlo aunque se cortara la
    respuesta): esos pedidos van con ``when=is_quota_error``."""
    for i in range(retries):
        try:
            return fn()
        except Exception as e:
            if i == retries - 1 or not when(e):
                raise
            time.sleep(base_delay * (2**i))
    raise AssertionError("retries tiene que ser 1 o más")


# Cabeceras canónicas de las pestañas de destino.
# Bot: sólo lo esencial para persistencia y realimentación. El resto
# (área de interés, resumen, tipo de contacto) se reprocesa cada vez desde el
# libro fuente y no se guarda porque cambia / no aporta valor histórico.
BOT_HEADERS = [
    "Fecha",
    "Numero",
    "Nombre",
    "Clasificacion interna",
]
BITRIX_HEADERS = [
    "ID negocio",
    "Fecha creacion",
    "Fecha movimiento",
    "Nuevo",
    "Nombre negocio",
    "Tipo maquinaria",
    "Etapa",
    "Etapa anterior",
    "Cliente",
    "Compania",
    "Telefono",
    "Fuente",
    "Motivo de baja",
    "Origen",
    "Responsable",
]


# ---------------------------------------------------------------------------
# Autenticación
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def get_client() -> gspread.Client:
    info = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    return gspread.authorize(creds)


def _source_cfg() -> dict:
    """Lee [google_sheets.source] o hace fallback a [google_sheets] plano."""
    gs = st.secrets["google_sheets"]
    if "source" in gs:
        return dict(gs["source"])
    return {
        "spreadsheet_id": gs.get("spreadsheet_id"),
        "worksheet_name": gs.get("worksheet_name", ""),
    }


def _dest_cfg() -> dict:
    gs = st.secrets["google_sheets"]
    if "dest" in gs:
        return dict(gs["dest"])
    return {"spreadsheet_id": gs.get("dest_spreadsheet_id")}


# ---------------------------------------------------------------------------
# Lectura libro fuente (bot)
# ---------------------------------------------------------------------------
def _bot_snapshot_read() -> tuple[pd.DataFrame | None, datetime | None]:
    """Lee el snapshot local de reportes del bot. Devuelve (df, ts) o (None, None)."""
    if not _BOT_SNAPSHOT.exists():
        return None, None
    try:
        with _BOT_SNAPSHOT.open("r", encoding="utf-8") as f:
            payload = json.load(f)
        ts = datetime.fromisoformat(payload["ts"])
        df = pd.DataFrame(payload["rows"], columns=payload["cols"])
        return df, ts
    except (json.JSONDecodeError, OSError, KeyError, ValueError):
        return None, None


def _bot_snapshot_write(df: pd.DataFrame) -> None:
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        payload = {
            "ts": now_ar().isoformat(timespec="seconds"),
            "cols": list(df.columns),
            "rows": df.values.tolist(),
        }
        tmp = _BOT_SNAPSHOT.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, _BOT_SNAPSHOT)
    except OSError:
        pass


def read_source_bot_reports() -> pd.DataFrame:
    """Lee la pestaña fuente completa (sin cabecera) y devuelve un DataFrame crudo.

    Si la API falla después de los reintentos, usa la copia local de la última
    lectura, con un aviso. Nunca antes: "Limpiar caché" tiene que traer lo que
    hay en la planilla."""

    def _fetch() -> pd.DataFrame:
        cfg = _source_cfg()
        sh = get_client().open_by_key(cfg["spreadsheet_id"])
        ws_name = cfg.get("worksheet_name") or ""
        ws = sh.worksheet(ws_name) if ws_name else sh.sheet1
        rows = ws.get_all_values()
        if not rows:
            return pd.DataFrame()
        max_cols = max(len(r) for r in rows)
        max_cols = max(max_cols, 10)
        padded = [r + [""] * (max_cols - len(r)) for r in rows]
        cols = SOURCE_COLUMNS + [f"extra_{i}" for i in range(max_cols - 10)]
        return pd.DataFrame(padded, columns=cols[:max_cols])

    try:
        df = _with_retry(_fetch)
        if not df.empty:
            _bot_snapshot_write(df)
        return df
    except Exception as e:
        snap_df, snap_ts = _bot_snapshot_read()
        if snap_df is not None and snap_ts is not None:
            st.warning(
                f"API de Google Sheets no responde ({e}). "
                f"Usando snapshot local del {snap_ts.strftime('%d-%m-%y %H:%M')}."
            )
            return snap_df
        raise


# ---------------------------------------------------------------------------
# Libro destino: pestañas mensuales
# ---------------------------------------------------------------------------
def _open_dest() -> gspread.Spreadsheet:
    cfg = _dest_cfg()
    return get_client().open_by_key(cfg["spreadsheet_id"])


def _tab_values(title: str) -> list[list[str]] | None:
    """Celdas de una pestaña auxiliar, con reintentos; ``None`` si no existe."""

    def read():
        try:
            return _open_dest().worksheet(title).get_all_values()
        except gspread.WorksheetNotFound:
            return None

    return _with_retry(read)


def _month_tab_name(year_month: str, kind: str) -> str:
    assert kind in ("Bot", "Bitrix"), kind
    return f"{year_month}_{kind}"


def _headers_for(kind: str) -> list[str]:
    return BOT_HEADERS if kind == "Bot" else BITRIX_HEADERS


def _ensure_worksheet(
    sh: gspread.Spreadsheet, title: str, headers: list[str], check_headers: bool = True
) -> gspread.Worksheet:
    try:
        ws = sh.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=title, rows=200, cols=max(len(headers), 10))
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
        return ws
    if check_headers and ws.row_values(1) != headers:
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
    return ws


def _values_to_df(values: list[list[str]], headers: list[str]) -> pd.DataFrame:
    if not values or len(values) == 1:
        return pd.DataFrame(columns=headers)
    hdr, *rows = values
    width = len(hdr)
    # Recortadas a la cabecera: puede haber una nota suelta a la derecha
    rows = [(r + [""] * (width - len(r)))[:width] for r in rows]
    df = pd.DataFrame(rows, columns=hdr)
    for col in headers:
        if col not in df.columns:
            df[col] = ""
    return df[headers]


def _read_month_fresh(year_month: str, kind: str) -> tuple[gspread.Worksheet | None, pd.DataFrame]:
    """Lectura SIN caché (para escribir sobre datos actuales). Devuelve (ws, df);
    ws es None si la pestaña no existe."""
    headers = _headers_for(kind)
    sh = _open_dest()
    try:
        ws = sh.worksheet(_month_tab_name(year_month, kind))
    except gspread.WorksheetNotFound:
        return None, pd.DataFrame(columns=headers)
    return ws, _values_to_df(ws.get_all_values(), headers)


# Caché de lectura de pestañas mensuales (60 lecturas/min por usuario en
# Google Sheets). El mes en curso cambia seguido: 2 min. Los meses ya
# terminados casi no cambian: 6 h. Toda escritura desde la app invalida
# ambas (``_invalidate_month_cache``); sólo una edición a mano en la planilla
# puede tardar hasta 6 h en verse (o "Limpiar caché").
MONTH_TTL_CURRENT_SEC = 120
MONTH_TTL_PAST_SEC = 6 * 3600


def _is_past_month(year_month: str) -> bool:
    return year_month < now_ar().strftime("%Y-%m")


def is_quota_error(e: Exception) -> bool:
    """Google Sheets rechazó el pedido por superar la cuota (HTTP 429)."""
    return isinstance(e, gspread.exceptions.APIError) and (
        getattr(getattr(e, "response", None), "status_code", None) == 429 or "429" in str(e)
    )


@st.cache_data(ttl=MONTH_TTL_CURRENT_SEC, show_spinner=False)
def _read_month_current(year_month: str, kind: str) -> pd.DataFrame:
    return _with_retry(lambda: _read_month_fresh(year_month, kind))[1]


@st.cache_data(ttl=MONTH_TTL_PAST_SEC, show_spinner=False)
def _read_month_past(year_month: str, kind: str) -> pd.DataFrame:
    return _with_retry(lambda: _read_month_fresh(year_month, kind))[1]


def read_month_dataframe(year_month: str, kind: str) -> pd.DataFrame:
    """Lee una pestaña mensual del libro destino, con caché según la
    antigüedad del mes. Sólo para MOSTRAR datos; antes de escribir se usa
    _read_month_fresh()."""
    if _is_past_month(year_month):
        return _read_month_past(year_month, kind)
    return _read_month_current(year_month, kind)


def _invalidate_month_cache() -> None:
    for fn in (_read_month_current, _read_month_past, _read_batch_current, _read_batch_past):
        try:
            fn.clear()
        except Exception:
            pass


def write_month_dataframe(year_month: str, kind: str, df: pd.DataFrame) -> None:
    """Sobrescribe la pestaña mensual completa (sólo la prueba de
    ``verify_setup.py``). Primero cambia el tamaño y después escribe: si se
    corta en el medio se pierden filas, así que no sirve para las
    clasificaciones."""
    headers = _headers_for(kind)
    ws = _ensure_worksheet(
        _open_dest(), _month_tab_name(year_month, kind), headers, check_headers=False
    )
    out = df.copy()
    for col in headers:
        if col not in out.columns:
            out[col] = ""
    out = out[headers].fillna("").astype(str)
    ws.resize(rows=max(len(out) + 1, 2), cols=len(headers))
    # RAW: no interpreta el '+' de los números como inicio de fórmula
    ws.update(range_name="A1", values=[headers] + out.values.tolist(), value_input_option="RAW")
    _invalidate_month_cache()


_BITRIX_TAB = re.compile(r"^(\d{4}-\d{2})_Bitrix$")


def write_bitrix_months(tabs: dict[str, pd.DataFrame]) -> list[str]:
    """Reescribe las pestañas ``YYYY-MM_Bitrix`` de ``tabs`` en 3 pedidos (lista
    de pestañas, tamaños y valores), no ~3 por mes: una importación escribe
    todos los meses de una vez sin pasar la cuota de Sheets. Las pestañas
    Bitrix que ya existían y no están en ``tabs`` quedan sólo con la cabecera
    (ningún negocio tuvo actividad ese mes). Devuelve los meses escritos."""
    sh = _open_dest()
    existing = {ws.title: ws for ws in _with_retry(sh.worksheets)}
    tabs = dict(tabs)
    for title in existing:
        m = _BITRIX_TAB.match(title)
        if m and m.group(1) not in tabs:
            tabs[m.group(1)] = pd.DataFrame(columns=BITRIX_HEADERS)
    requests, data = [], []
    for ym in sorted(tabs):
        title = _month_tab_name(ym, "Bitrix")
        out = tabs[ym].reindex(columns=BITRIX_HEADERS).fillna("").astype(str)
        # El tamaño exacto también borra las filas que sobraban de antes
        grid = {"rowCount": max(len(out) + 1, 2), "columnCount": len(BITRIX_HEADERS)}
        if title in existing:
            requests.append(
                {
                    "updateSheetProperties": {
                        "properties": {"sheetId": existing[title].id, "gridProperties": grid},
                        "fields": "gridProperties(rowCount,columnCount)",
                    }
                }
            )
        else:
            requests.append({"addSheet": {"properties": {"title": title, "gridProperties": grid}}})
        data.append({"range": f"'{title}'!A1", "values": [BITRIX_HEADERS] + out.values.tolist()})
    if not data:
        return []
    sh.batch_update({"requests": requests})
    # RAW: no interpreta el '+' de los números como inicio de fórmula
    sh.values_batch_update({"valueInputOption": "RAW", "data": data})
    _invalidate_month_cache()
    return sorted(tabs)


def read_all_bitrix() -> pd.DataFrame:
    """Negocios de todas las pestañas ``YYYY-MM_Bitrix``, uno por ID y sin caché:
    lo que dejó la última importación."""
    titles = [ws.title for ws in _with_retry(lambda: _open_dest().worksheets())]
    months = sorted(m.group(1) for t in titles if (m := _BITRIX_TAB.match(t)))
    frames = [df for df in _read_batch(tuple(months), "Bitrix").values() if not df.empty]
    if not frames:
        return pd.DataFrame(columns=BITRIX_HEADERS)
    df = pd.concat(frames, ignore_index=True)
    df = df[df["ID negocio"].astype(str).str.strip() != ""]
    return df.drop_duplicates("ID negocio", keep="last").reset_index(drop=True)


def _col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _apply_row_changes(
    year_month: str,
    ws: gspread.Worksheet | None,
    updates: dict[int, list[str]],
    appends: list[list[str]],
    drops: Sequence[int] = (),
) -> None:
    """Escribe sólo las filas que cambiaron (1 pedido), elimina ``drops`` (1) y
    agrega las nuevas (1). ``updates`` = {indice_0_en_datos: fila} y ``drops``
    son posiciones de la misma lectura."""
    if not updates and not appends and not drops:
        return
    headers = BOT_HEADERS
    if ws is None:
        ws = _ensure_worksheet(
            _open_dest(), _month_tab_name(year_month, "Bot"), headers, check_headers=False
        )
    last = _col_letter(len(headers))
    try:
        if updates:
            data = [
                {"range": f"A{i + 2}:{last}{i + 2}", "values": [row]}
                for i, row in sorted(updates.items())
            ]
            _with_retry(lambda: ws.batch_update(data, value_input_option="RAW"))
        # Un corte al borrar o agregar no se repite a ciegas: la próxima
        # sincronización lee la planilla de nuevo y completa lo que falte
        if drops:
            # De abajo hacia arriba: borrar una fila corre las siguientes
            spans = [
                {"sheetId": ws.id, "dimension": "ROWS", "startIndex": i + 1, "endIndex": i + 2}
                for i in sorted(drops, reverse=True)
            ]
            body = {"requests": [{"deleteDimension": {"range": s}} for s in spans]}
            _with_retry(lambda: ws.spreadsheet.batch_update(body), when=is_quota_error)
        if appends:
            _with_retry(
                lambda: ws.append_rows(appends, value_input_option="RAW", table_range="A1"),
                when=is_quota_error,
            )
    finally:
        _invalidate_month_cache()


def _persistable(classification: str) -> str:
    """SIN CLASIFICAR es un placeholder: no se guarda, así las reglas
    automáticas pueden reclasificar el contacto en corridas futuras."""
    c = str(classification or "").strip()
    return "" if c == SIN_CLASIFICAR else c


def batch_upsert_bot_rows(year_month: str, rows: list[dict], key_col: str = "Numero") -> None:
    """Aplica una lista de upserts sobre la pestaña Bot del mes: lectura fresca
    + escritura sólo de las filas afectadas. Usado por el flush de la cola."""
    if not rows:
        return
    ws, df = _with_retry(lambda: _read_month_fresh(year_month, "Bot"))
    idx_by_key = {str(v).strip(): i for i, v in enumerate(df[key_col].astype(str))}
    updates: dict[int, list[str]] = {}
    appends: list[list[str]] = []
    for r in rows:
        key = str(r.get(key_col, "")).strip()
        if not key:
            continue
        r = {**r, "Clasificacion interna": _persistable(r.get("Clasificacion interna", ""))}
        if key in idx_by_key:
            i = idx_by_key[key]
            current = df.iloc[i].astype(str).to_dict()
            merged = {**current, **{k: str(v) for k, v in r.items() if k in BOT_HEADERS}}
            updates[i] = [merged[h] for h in BOT_HEADERS]
        else:
            appends.append([str(r.get(h, "")) for h in BOT_HEADERS])
    _apply_row_changes(year_month, ws, updates, appends)


def read_months_batch(year_months: tuple[str, ...], kind: str) -> dict[str, pd.DataFrame]:
    """Varias pestañas mensuales en un solo pedido: 1 lectura de la lista de
    pestañas + 1 lectura de valores, en lugar de ~3 lecturas por mes. Los
    meses terminados y el mes en curso se cachean aparte, con el mismo TTL
    que ``read_month_dataframe``. Los meses sin pestaña vuelven vacíos."""
    past = tuple(ym for ym in year_months if _is_past_month(ym))
    current = tuple(ym for ym in year_months if not _is_past_month(ym))
    out: dict[str, pd.DataFrame] = {}
    if past:
        out.update(_read_batch_past(past, kind))
    if current:
        out.update(_read_batch_current(current, kind))
    return {ym: out[ym] for ym in year_months}


@st.cache_data(ttl=MONTH_TTL_CURRENT_SEC, show_spinner=False)
def _read_batch_current(year_months: tuple[str, ...], kind: str) -> dict[str, pd.DataFrame]:
    return _read_batch(year_months, kind)


@st.cache_data(ttl=MONTH_TTL_PAST_SEC, show_spinner=False)
def _read_batch_past(year_months: tuple[str, ...], kind: str) -> dict[str, pd.DataFrame]:
    return _read_batch(year_months, kind)


def _read_batch(year_months: tuple[str, ...], kind: str) -> dict[str, pd.DataFrame]:
    headers = _headers_for(kind)
    out = {ym: pd.DataFrame(columns=headers) for ym in year_months}
    if not year_months:
        return out
    sh = _open_dest()
    titles = {ws.title for ws in _with_retry(sh.worksheets)}
    wanted = [ym for ym in year_months if _month_tab_name(ym, kind) in titles]
    if not wanted:
        return out
    ranges = [f"'{_month_tab_name(ym, kind)}'" for ym in wanted]
    resp = _with_retry(lambda: sh.values_batch_get(ranges))
    for ym, vr in zip(wanted, resp.get("valueRanges", [])):
        out[ym] = _values_to_df(vr.get("values", []), headers)
    return out


def load_persisted_classifications(
    year_month: str, df: pd.DataFrame | None = None
) -> dict[str, str]:
    """Devuelve {Numero: Clasificacion interna} de la pestaña mensual,
    ignorando vacíos y el placeholder SIN CLASIFICAR (filas viejas).
    ``df``: pestaña ya leída (ej. con ``read_months_batch``)."""
    if df is None:
        df = read_month_dataframe(year_month, "Bot")
    if df.empty:
        return {}
    out = {}
    for _, r in df.iterrows():
        num = str(r.get("Numero", "")).strip()
        cls = _persistable(r.get("Clasificacion interna", ""))
        if num and cls:
            out[num] = cls
    return out


def sync_month_bot(year_month: str, df: pd.DataFrame, ignored_keys: set[str] | None = None) -> None:
    """Persiste el mes (clasificaciones automáticas incluidas) con un merge
    contra la hoja leída en fresco:

    - Una clasificación ya guardada gana sobre la calculada (es la manual o
      una automática previa). SIN CLASIFICAR no cuenta como guardada.
    - La que salió del sector o la columna del bot (``_clase_bot``) no se
      guarda: cambia mientras avanza la conversación. Confirmada a mano sí, por
      la cola de pendientes.
    - El nombre nuevo gana si no está vacío.
    - Las filas que ya no aparecen se conservan, salvo que su número esté en
      `_ignorados`: se eliminan todas las de ese número.
    - Sólo se tocan las filas que cambiaron, nunca la pestaña completa.
    """
    ignored_keys = ignored_keys or set()
    ws, persisted = _with_retry(lambda: _read_month_fresh(year_month, "Bot"))
    persisted = persisted.astype(str)
    idx_by_num = {str(n).strip(): i for i, n in enumerate(persisted["Numero"]) if str(n).strip()}

    updates: dict[int, list[str]] = {}
    appends: list[list[str]] = []
    for _, r in df.iterrows():
        num = str(r.get("Numero", "")).strip()
        if not num:
            continue
        new_cls = _persistable(r.get("Clasificacion interna", ""))
        if new_cls == r.get("_clase_bot", ""):
            new_cls = ""
        if num in idx_by_num:
            i = idx_by_num[num]
            old = persisted.iloc[i].to_dict()
            row = {
                "Fecha": str(r.get("Fecha", "")) or old.get("Fecha", ""),
                "Numero": num,
                "Nombre": str(r.get("Nombre", "")).strip() or old.get("Nombre", ""),
                "Clasificacion interna": _persistable(old.get("Clasificacion interna", ""))
                or new_cls,
            }
            values = [row[h] for h in BOT_HEADERS]
            if values != [old.get(h, "") for h in BOT_HEADERS]:
                updates[i] = values
        else:
            appends.append(
                [str(r.get("Fecha", "")), num, str(r.get("Nombre", "")).strip(), new_cls]
            )

    drops = [i for i, n in enumerate(persisted["Numero"]) if _ignore_key(n) in ignored_keys]
    _apply_row_changes(year_month, ws, updates, appends, drops)


_IGNORED_TAB = "_ignorados"
_IGNORED_HEADERS = ["Numero", "Motivo", "Fecha alta"]


def _ignore_key(raw: str) -> str:
    """Clave de matching para un número ignorado.

    Argentino → últimos 10 dígitos (mismo criterio que `_phone_sig`).
    No argentino → todos los dígitos, para poder ignorar cualquier prueba
    con número extranjero también.
    """
    from .phone_ar import only_digits, significant_ar

    sig = significant_ar(raw)
    if sig:
        return sig
    return only_digits(raw)


@st.cache_data(ttl=300, show_spinner=False)
def load_ignored_phones() -> set[str]:
    """Devuelve el set de claves de teléfonos a ignorar.

    Lee la pestaña `_ignorados` del libro destino (columna `Numero`).
    Si la pestaña no existe, se crea vacía y se devuelve un set vacío.
    Cacheado 5 min para no golpear Sheets en cada rerun.
    """
    values = _tab_values(_IGNORED_TAB)
    if values is None:
        _ensure_worksheet(_open_dest(), _IGNORED_TAB, _IGNORED_HEADERS)
        return set()
    if len(values) < 2:
        return set()
    hdr, *rows = values
    try:
        idx_num = hdr.index("Numero")
    except ValueError:
        idx_num = 0
    keys: set[str] = set()
    for r in rows:
        if idx_num < len(r):
            key = _ignore_key(r[idx_num])
            if key:
                keys.add(key)
    return keys


_META_TAB = "_meta"
_META_HEADERS = ["clave", "valor"]


@st.cache_data(ttl=60, show_spinner=False)
def _meta_values() -> dict[str, str]:
    """Toda la pestaña _meta en una lectura (cacheada 60 s): las fechas de
    sincronización de varios meses no hacen una lectura cada una."""
    values = _tab_values(_META_TAB) or []
    return {row[0]: row[1] for row in values[1:] if len(row) >= 2 and row[0]}


def _get_meta(key: str) -> str:
    """Lee una clave arbitraria de la pestaña _meta."""
    return _meta_values().get(key, "")


def _set_meta(key: str, value: str) -> None:
    sh = _open_dest()
    ws = _ensure_worksheet(sh, _META_TAB, _META_HEADERS)
    values = ws.get_all_values()
    for i, row in enumerate(values[1:], start=2):
        if len(row) >= 1 and row[0] == key:
            ws.update(range_name=f"A{i}:B{i}", values=[[key, value]], value_input_option="RAW")
            break
    else:
        ws.append_row([key, value], value_input_option="RAW")
    try:
        _meta_values.clear()
    except Exception:
        pass


_BITRIX_IMPORT_META = "bitrix_import"


def get_last_bitrix_import() -> datetime | None:
    """Fecha de la última importación del export de Bitrix (None si nunca se
    importó). Sale de ``_meta``, leída una vez cada 60 s."""
    raw = _get_meta(_BITRIX_IMPORT_META)
    try:
        return datetime.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def set_last_bitrix_import(ts: datetime | None = None) -> None:
    ts = ts or now_ar()
    _set_meta(_BITRIX_IMPORT_META, ts.isoformat(timespec="seconds"))


# ---------------------------------------------------------------------------
# Índice de teléfonos de todos los deals de venta (pestaña _bitrix_telefonos)
# ---------------------------------------------------------------------------
_PHONE_INDEX_TAB = "_bitrix_telefonos"
PHONE_INDEX_HEADERS = ["_phone_sig", "Cliente", "Telefono", "Negocio"]
_PHONE_INDEX_META = "bitrix_phone_index"


@st.cache_data(ttl=600, show_spinner=False)
def read_phone_index() -> tuple[pd.DataFrame, datetime | None]:
    """(df, fecha del último refresco) del índice guardado en el libro destino."""
    values = _tab_values(_PHONE_INDEX_TAB)
    if values is None:
        return pd.DataFrame(columns=PHONE_INDEX_HEADERS), None
    df = _values_to_df(values, PHONE_INDEX_HEADERS)
    raw = _get_meta(_PHONE_INDEX_META)
    try:
        ts = datetime.fromisoformat(raw) if raw else None
    except ValueError:
        ts = None
    return df, ts


def write_phone_index(df: pd.DataFrame) -> None:
    sh = _open_dest()
    ws = _ensure_worksheet(sh, _PHONE_INDEX_TAB, PHONE_INDEX_HEADERS, check_headers=False)
    out = df.reindex(columns=PHONE_INDEX_HEADERS).fillna("").astype(str)
    ws.resize(rows=max(len(out) + 1, 2), cols=len(PHONE_INDEX_HEADERS))
    ws.update(
        range_name="A1",
        values=[PHONE_INDEX_HEADERS] + out.values.tolist(),
        value_input_option="RAW",
    )
    _set_meta(_PHONE_INDEX_META, now_ar().isoformat(timespec="seconds"))
    read_phone_index.clear()


# ---------------------------------------------------------------------------
# Historial de cambios de etapa (pestaña _bitrix_cambios)
# ---------------------------------------------------------------------------
_CHANGES_TAB = "_bitrix_cambios"
CHANGES_HEADERS = [*bitrix.CHANGE_COLUMNS, "Importado"]


def append_stage_changes(changes: pd.DataFrame) -> int:
    """Agrega al historial los cambios que todavía no están y devuelve cuántos.

    El mismo cambio (negocio, etapa nueva y fecha) no se repite: reintentar una
    importación o volver a subir el archivo no duplica."""
    if changes.empty:
        return 0
    ws = _ensure_worksheet(_open_dest(), _CHANGES_TAB, CHANGES_HEADERS)
    key = ["ID negocio", "Etapa nueva", "Fecha del cambio"]
    saved = _values_to_df(_with_retry(ws.get_all_values), CHANGES_HEADERS)
    known = set(saved[key].itertuples(index=False, name=None))
    out = changes[bitrix.CHANGE_COLUMNS].fillna("").astype(str)
    out = out[[k not in known for k in out[key].itertuples(index=False, name=None)]]
    if out.empty:
        return 0
    stamp = now_ar().isoformat(timespec="seconds")
    rows = [[*row, stamp] for row in out.values.tolist()]
    _with_retry(
        lambda: ws.append_rows(rows, value_input_option="RAW", table_range="A1"),
        when=is_quota_error,
    )
    return len(rows)


# ---------------------------------------------------------------------------
# Ventas de repuestos (pestaña Repuestos_Ventas)
# ---------------------------------------------------------------------------
# Son importes: no se pueden perder ni duplicar. Por eso no usan la cola de
# pendientes (el disco de Streamlit Cloud es temporal), ni ``_with_retry`` al
# escribir (si Sheets guardó pero se cortó la respuesta, repetir duplica), ni
# ``_ensure_worksheet`` (pisa una cabecera distinta).
PARTS_TAB = "Repuestos_Ventas"
_PARTS_CHECK_DELAY_SEC = 1.0
_PARTS_LOCK = threading.Lock()


class PartsError(Exception):
    """Problema al leer o guardar ventas de repuestos, con un mensaje para
    mostrar tal cual."""


def _parts_old_header(values: list[list]) -> bool:
    """La pestaña es de antes de sumar el e-mail y esa columna está libre."""
    n = len(repuestos.OLD_HEADERS)
    return [repuestos.text(v) for v in values[0][:n]] == repuestos.OLD_HEADERS and not any(
        repuestos.text(v) for row in values for v in row[n : n + 1]
    )


def _parts_header_ok(values: list[list]) -> bool:
    header = [repuestos.text(v) for v in values[0][: len(repuestos.HEADERS)]]
    return header == repuestos.HEADERS or _parts_old_header(values)


def _parts_fetch() -> tuple[gspread.Spreadsheet, gspread.Worksheet | None, list[list]]:
    """Lectura sin caché: (libro, pestaña o None si no existe, celdas). Los
    números vienen como números: como texto, Sheets en español devuelve
    "1.234,50"."""
    sh = _open_dest()
    try:
        ws = sh.worksheet(PARTS_TAB)
    except gspread.WorksheetNotFound:
        return sh, None, []
    values = ws.get_all_values(value_render_option=ValueRenderOption.unformatted)
    if not any(repuestos.text(v) for row in values for v in row):
        return sh, ws, []
    if not _parts_header_ok(values):
        raise PartsError(
            f'La cabecera de la pestaña "{PARTS_TAB}" no es la esperada. Para no pisar datos, '
            "no se lee ni se guarda nada hasta corregirla: tiene que decir "
            + " | ".join(repuestos.HEADERS)
        )
    return sh, ws, values


@st.cache_data(ttl=600, show_spinner=False)
def read_parts_sales() -> tuple[pd.DataFrame, list[str]]:
    """(ventas de repuestos, avisos). Sin la pestaña devuelve la tabla vacía:
    se crea recién al guardar la primera venta."""
    try:
        return repuestos.parse_rows(_parts_fetch()[2])
    except PartsError:
        raise
    except Exception:  # corte pasajero: leer de nuevo no tiene riesgo
        return repuestos.parse_rows(_with_retry(_parts_fetch)[2])


def _parts_cells(row: dict) -> dict:
    """Fila en el formato de la API: los textos como texto (un teléfono con
    "+" o un producto con "=" no se leen como fórmula) y los números como
    números."""
    cells = []
    for h in repuestos.HEADERS:
        if h in repuestos.NUMBER_COLUMNS:
            pattern = "#,##0.00" if h == "Facturado USD" else "0"
            value = {"numberValue": row[h]}
            fmt = {"type": "NUMBER", "pattern": pattern}
        else:
            value, fmt = {"stringValue": row[h]}, {"type": "TEXT"}
        cells.append({"userEnteredValue": value, "userEnteredFormat": {"numberFormat": fmt}})
    return {"values": cells}


_PARTS_FIELDS = "userEnteredValue,userEnteredFormat.numberFormat"


def _parts_same(current: list, row: dict) -> bool:
    """La fila de la planilla ya tiene los valores de ``row``, sin mirar la hora
    en que se guardó (un doble clic no es un cambio)."""
    for h, v in zip(repuestos.HEADERS, [*current, *[""] * len(repuestos.HEADERS)]):
        if h in ("Creado", "Modificado"):
            continue
        same = (
            repuestos.number(v) == float(row[h])
            if h in repuestos.NUMBER_COLUMNS
            else repuestos.text(v) == row[h]
        )
        if not same:
            return False
    return True


def _parts_requests(
    ws: gspread.Worksheet | None,
    values: list[list],
    sale_id: str,
    rows: list[dict],
    must_exist: bool,
) -> list[dict]:
    """Pedidos para que la venta ``sale_id`` quede exactamente como ``rows``
    (vacío: eliminarla). Las filas se ubican por ID, nunca por posición. Lista
    vacía si la planilla ya está así, lo que hace seguro repetir un guardado."""
    current: dict[str, int] = {}
    for i, raw in enumerate(values[1:], start=1):
        row = dict(zip(repuestos.HEADERS, raw))
        if repuestos.text(row.get("ID venta")) != sale_id:
            continue
        item = repuestos.text(row.get("ID item"))
        if not item or item in current:
            raise PartsError(
                f'La pestaña "{PARTS_TAB}" tiene filas de esta venta con el ID vacío o '
                f"repetido (fila {i + 1}). Corregilo en la planilla antes de modificarla."
            )
        current[item] = i
    if must_exist and not current:
        raise PartsError("La venta ya no está en la planilla. Recargá la página.")

    requests: list[dict] = []
    sheet_id = ws.id if ws else None
    if sheet_id is None and rows:
        # Pestaña, cabecera y venta en un mismo pedido: se crea todo o nada
        sheet_id = random.randint(1, 2**31 - 1)
        grid = {"rowCount": 200, "columnCount": len(repuestos.HEADERS), "frozenRowCount": 1}
        props = {"sheetId": sheet_id, "title": PARTS_TAB, "gridProperties": grid}
        requests.append({"addSheet": {"properties": props}})
    if not values and rows:
        requests += _parts_header_requests(ws, sheet_id)
    changes, new = [], []
    for row in rows:
        i = current.pop(row["ID item"], None)
        if i is None:
            new.append(_parts_cells(row))
        elif not _parts_same(values[i], row):
            changes.append(_parts_update(sheet_id, i, _parts_cells(row)))
    if new:
        changes.append({"appendCells": {"sheetId": sheet_id, "rows": new, "fields": _PARTS_FIELDS}})
    if changes and values and _parts_old_header(values):
        requests += _parts_header_requests(ws, sheet_id)
    requests += changes
    # Al final y de abajo hacia arriba: borrar una fila corre las de abajo
    for i in sorted(current.values(), reverse=True):
        span = {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": i, "endIndex": i + 1}
        requests.append({"deleteDimension": {"range": span}})
    return requests


def _parts_header_requests(ws: gspread.Worksheet | None, sheet_id: int) -> list[dict]:
    """Cabecera completa, con lugar para todas las columnas si la pestaña se
    creó con menos."""
    header = [{"userEnteredValue": {"stringValue": h}} for h in repuestos.HEADERS]
    requests = [_parts_update(sheet_id, 0, {"values": header})]
    missing = len(repuestos.HEADERS) - ws.col_count if ws else 0
    if missing > 0:
        grow = {"sheetId": sheet_id, "dimension": "COLUMNS", "length": missing}
        requests.insert(0, {"appendDimension": grow})
    return requests


def _parts_update(sheet_id: int, row_index: int, row: dict) -> dict:
    start = {"sheetId": sheet_id, "rowIndex": row_index, "columnIndex": 0}
    return {"updateCells": {"start": start, "rows": [row], "fields": _PARTS_FIELDS}}


def _rejected(e: Exception) -> bool:
    """Google contestó que no (cuota, permisos, pedido inválido): seguro que no
    se guardó. Un corte de red o un error 5xx, en cambio, no lo asegura."""
    status = getattr(getattr(e, "response", None), "status_code", None)
    return is_quota_error(e) or (status is not None and 400 <= status < 500 and status != 408)


def _parts_write(sale_id: str, rows: list[dict], must_exist: bool) -> None:
    """Lee en fresco y aplica todos los cambios en un único pedido (Sheets lo
    aplica entero o nada).

    Si el pedido falla no se repite: se relee la planilla y, si los cambios
    están, el guardado salió bien aunque se haya cortado la respuesta. Si no
    están, se informa el error; volver a guardar las mismas filas es seguro."""
    with _PARTS_LOCK:
        sh, ws, values = _parts_fetch()
        requests = _parts_requests(ws, values, sale_id, rows, must_exist)
        if not requests:
            return
        try:
            sh.batch_update({"requests": requests})
        except Exception as e:
            if _rejected(e):
                raise
            time.sleep(_PARTS_CHECK_DELAY_SEC)
            try:
                _, ws, values = _parts_fetch()
                pending = _parts_requests(ws, values, sale_id, rows, False)
            except Exception as check:
                raise PartsError(
                    "Se cortó la conexión con Google Sheets y no se pudo confirmar si el cambio "
                    "se guardó. Volvé a intentar en un minuto: si ya estaba guardado, no se "
                    "duplica."
                ) from check
            if pending:
                raise e
        finally:
            read_parts_sales.clear()


def save_parts_sale(rows: list[dict], *, editing: bool = False) -> None:
    """Guarda una venta (``repuestos.sale_rows``), nueva o editada. Ante un
    error, reintentar con los MISMOS ID: evitan que se duplique."""
    if not rows or len({r["ID venta"] for r in rows}) != 1:
        raise ValueError("Se guarda una venta por vez, con al menos un producto.")
    _parts_write(rows[0]["ID venta"], rows, must_exist=editing)


def delete_parts_sale(sale_id: str) -> None:
    """Elimina todas las filas de una venta. Si ya no está, no hace nada."""
    if not sale_id:
        raise ValueError("Falta el ID de la venta.")
    _parts_write(sale_id, [], must_exist=False)
