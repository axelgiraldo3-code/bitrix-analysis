"""Procesamiento y deduplicación de reportes del bot."""

from __future__ import annotations

import re
from datetime import datetime

import pandas as pd

from . import bot_report
from .phone_ar import (
    format_ar,
    is_foreign,
    locality_of,
    only_digits,
    province_of,
    significant_ar,
)

DERIVADO_BITRIX = "DERIVADO A BITRIX"
DERIVADO_TECNICA = "DERIVADO A TÉCNICA"
DERIVADO_RRHH = "DERIVADO A RRHH"
SIN_RESPUESTAS = "SIN RESPUESTAS"
SIN_INTERES = "SIN INTERES"
SIN_CLASIFICAR = "SIN CLASIFICAR"

# Agrupación del "Área de interés" del bot en las 4 áreas del reporte.
AREA_MAQUINAS = "Máquinas"
AREA_REPUESTOS = "Repuestos"
AREA_TECNICA = "Servicio Técnico"
AREA_NO_IDENTIFICADA = "No identificado"
AREA_BUCKETS = [AREA_MAQUINAS, AREA_REPUESTOS, AREA_TECNICA, AREA_NO_IDENTIFICADA]

_AREA_PATTERNS = [
    (re.compile(r"repuest", re.I), AREA_REPUESTOS),
    (re.compile(r"t[eé]cnic|servicio|asistencia|reparaci|mantenim", re.I), AREA_TECNICA),
    (re.compile(r"m[aá]quin|maquinaria|venta|compra|cotiz", re.I), AREA_MAQUINAS),
]


def area_bucket(area: str | None) -> str:
    """Lleva el texto libre de 'Área de interés' a Máquinas / Repuestos /
    Servicio Técnico / No identificado (vacío o sin coincidencia)."""
    text = str(area or "").strip()
    if not text:
        return AREA_NO_IDENTIFICADA
    for rx, bucket in _AREA_PATTERNS:
        if rx.search(text):
            return bucket
    return AREA_NO_IDENTIFICADA


_DT_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
)
_ISO_DATE = re.compile(r"\d{4}-")


def _parse_dt(value) -> datetime | None:
    """Fecha y hora del reporte; ``None`` si falta o no se entiende."""
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        dt = pd.to_datetime(text, errors="coerce", dayfirst=not _ISO_DATE.match(text))
    except (ValueError, OverflowError):
        return None
    return None if pd.isna(dt) else dt.to_pydatetime().replace(tzinfo=None)


def _wa_link_to_digits(link: str) -> str:
    if not link:
        return ""
    return only_digits(link)


SUMMARY_COLUMNS = ["resumen_1", "resumen_2", "resumen_3", "resumen_4"]
# Datos que sólo traen los reportes con el formato nuevo
_REPORT_COLUMNS = ["_sector", "_columna", *bot_report.DETAIL_FIELDS]


def _report_area(report: dict[str, str], estado: str) -> str:
    """Área de interés: el sector; si falta, la columna del bot y, por último,
    el estado de la planilla."""
    estado = "" if bot_report.normalize(estado) in ("-", "no calificado") else estado
    return report["sector_texto"] or bot_report.COLUMN_AREA.get(report["columna"], "") or estado


def clean_source(raw: pd.DataFrame) -> pd.DataFrame:
    """Convierte el DataFrame crudo del libro fuente al formato procesado.

    Salida (columnas):
        Fecha, Numero, Nombre, Area de interes, Resumen general,
        Clasificacion interna, Tipo de contacto, Zona, Localidad, _dt (datetime),
        _phone_sig y, de los reportes con el formato nuevo (``bot_report``),
        _sector, _columna y los datos del detalle (``DETAIL_FIELDS``). En los
        anteriores quedan vacías.
    """
    if raw.empty:
        return pd.DataFrame(
            columns=[
                "Fecha",
                "Numero",
                "Nombre",
                "Area de interes",
                "Resumen general",
                "Clasificacion interna",
                "Tipo de contacto",
                "Zona",
                "Localidad",
                "_dt",
                "_phone_sig",
                *_REPORT_COLUMNS,
            ]
        )

    raw = bot_report.normalize_layout(raw)
    # Una fila sin fecha queda en NaT: no entra en ningún mes, pero no frena al resto
    dt = pd.Series(pd.to_datetime([_parse_dt(v) for v in raw["fecha_hora"]]), index=raw.index)
    digits = raw["wa_link"].map(_wa_link_to_digits)

    def texts(col: str) -> list[str]:
        return raw[col].fillna("").astype(str).str.strip().tolist()

    # Formato anterior: los resúmenes de los agentes unidos, omitiendo los vacíos
    resumenes = zip(*(texts(c) for c in SUMMARY_COLUMNS if c in raw.columns))
    resumen = ["\n".join(x for x in row if x) for row in resumenes]
    nombre = ["" if n == "-" else n for n in texts("nombre")]
    area = texts("area_interes")
    extra = {c: [""] * len(raw) for c in _REPORT_COLUMNS}

    # Formato nuevo: los datos salen del texto del reporte
    for i, text in enumerate(raw[bot_report.TEXT_COLUMN]):
        report = bot_report.parse(text)
        if report is None:
            continue
        area[i] = _report_area(report, area[i])
        nombre[i] = report["nombre"] or nombre[i]
        resumen[i] = bot_report.summary(report)
        extra["_sector"][i], extra["_columna"][i] = report["sector"], report["columna"]
        for c in bot_report.DETAIL_FIELDS:
            extra[c][i] = report[c]

    return pd.DataFrame(
        {
            "Fecha": dt.dt.strftime("%d-%m-%y").fillna(""),
            "Numero": digits.map(format_ar),
            "Nombre": nombre,
            "Area de interes": area,
            "Resumen general": resumen,
            "Clasificacion interna": "",
            "Tipo de contacto": texts("tipo_contacto"),
            "Zona": digits.map(province_of),
            "Localidad": digits.map(locality_of),
            "_dt": dt,
            "_phone_sig": digits.map(significant_ar),
            **extra,
        },
        index=raw.index,
    )


def filter_ignored(df: pd.DataFrame, ignored_keys: set[str]) -> pd.DataFrame:
    """Elimina del DataFrame los reportes cuyo teléfono esté en la lista negra.

    ``ignored_keys`` es el set de claves normalizadas devuelto por
    ``sheets.load_ignored_phones()``: para números argentinos son los últimos
    10 dígitos; para extranjeros, todos los dígitos.
    """
    if df.empty or not ignored_keys:
        return df

    def _key_for(row) -> str:
        sig = str(row.get("_phone_sig", "") or "")
        if sig:
            return sig
        return only_digits(str(row.get("Numero", "") or ""))

    keep_mask = df.apply(lambda r: _key_for(r) not in ignored_keys, axis=1)
    return df[keep_mask].reset_index(drop=True)


def unify_recent(df: pd.DataFrame) -> pd.DataFrame:
    """Unifica reportes del mismo número dentro del mismo mes calendario.

    Todos los reportes del mismo número (_phone_sig o, en los extranjeros, que
    no lo tienen, todos los dígitos) y el mismo (año, mes) de _dt se colapsan
    sobre la fila más reciente (por _dt), concatenando los resúmenes previos.
    Filas sin teléfono o sin fecha se dejan tal cual.
    """
    if df.empty:
        return df

    df = df.copy().sort_values("_dt", na_position="first").reset_index(drop=True)
    keep_idx: list[int] = []
    absorbed_by: dict[int, list[int]] = {}

    def _ym(dt):
        return f"{dt.year}-{dt.month}" if pd.notna(dt) else ""

    df["_ym"] = [_ym(d) for d in df["_dt"]]
    df["_key"] = [str(s) or only_digits(n) for s, n in zip(df["_phone_sig"], df["Numero"])]

    # Filas sin teléfono o sin fecha: no se tocan (imposible agruparlas).
    no_key_mask = (df["_key"] == "") | (df["_ym"] == "")
    keep_idx.extend(df.index[no_key_mask].tolist())

    keyed = df[~no_key_mask]
    for (_phone, _ym_val), group in keyed.groupby(["_key", "_ym"], sort=False):
        indices = group.sort_values("_dt").index.tolist()
        master = indices[-1]  # el más reciente del mes
        keep_idx.append(master)
        if len(indices) > 1:
            absorbed_by[master] = indices[:-1]

    # Combinar resúmenes de los absorbidos hacia el master
    for master, prev_ids in absorbed_by.items():
        parts = []
        for pid in prev_ids:
            r = str(df.at[pid, "Resumen general"]).strip()
            if r:
                parts.append(r)
        prev_join = "\n---\n".join(parts)
        if prev_join:
            existing = str(df.at[master, "Resumen general"]).strip()
            df.at[master, "Resumen general"] = (
                f"{existing}\n---\n[previos]\n{prev_join}" if existing else prev_join
            )
        # Nombre: si el master no tiene y algún previo sí, usar el más reciente con nombre
        if not str(df.at[master, "Nombre"]).strip():
            for pid in reversed(prev_ids):
                n = str(df.at[pid, "Nombre"]).strip()
                if n:
                    df.at[master, "Nombre"] = n
                    break
        # Formato nuevo: sector, área y detalle que falten, del previo más reciente
        if "_columna" in df.columns and df.at[master, "_columna"]:
            for col in ("_sector", "Area de interes", *bot_report.DETAIL_FIELDS):
                if not df.at[master, col]:
                    found = (df.at[pid, col] for pid in reversed(prev_ids) if df.at[pid, col])
                    df.at[master, col] = next(found, "")

    result = df.loc[sorted(set(keep_idx))].drop(columns=["_ym", "_key"]).reset_index(drop=True)
    return result


def _bot_classes(df: pd.DataFrame) -> pd.Series:
    """Clasificación según el sector y la columna del bot ("" si no alcanza
    para decidir). Un reporte cerrado o sin respuesta que sí tiene sector queda
    sin decidir: la persona llegó a decir qué necesitaba. VENTA DE REPUESTOS
    tampoco se decide acá: es una venta concretada y se pone a mano."""
    sector, column = df["_sector"], df["_columna"]
    out = pd.Series("", index=df.index, dtype=object)
    closed = (sector == "") & (column == bot_report.COL_CERRADOS)
    out[(sector == "") & (column == bot_report.COL_SIN_RESPUESTA)] = SIN_RESPUESTAS
    out[closed] = SIN_INTERES
    job = closed & df["det_titulo"].map(bot_report.is_job_title).astype(bool)
    out[job | (sector == bot_report.SECTOR_LABORAL)] = DERIVADO_RRHH
    out[column == bot_report.COL_TECNICA] = DERIVADO_TECNICA
    return out


def apply_auto_rules(df: pd.DataFrame, bitrix_phone_sig: set[str]) -> pd.DataFrame:
    """Aplica las reglas automáticas de clasificación descriptas en los requisitos.

    ``_clase_bot`` guarda la clasificación que salió del sector o la columna del
    bot ("" si salió de otra regla). Esa no se persiste: el bot actualiza el
    reporte mientras avanza la conversación y se recalcula en cada carga."""
    if df.empty:
        return df
    out = df.copy()
    for c in _REPORT_COLUMNS:
        if c not in out.columns:
            out[c] = ""

    # 1) Números extranjeros -> SIN INTERES
    foreign_mask = out["Numero"].map(is_foreign) & (out["_phone_sig"] == "")
    out.loc[foreign_mask & (out["Clasificacion interna"] == ""), "Clasificacion interna"] = (
        SIN_INTERES
    )

    # 2) Sector y columna del bot, sin pisar lo anterior
    bot_class = _bot_classes(out)
    from_bot = (bot_class != "") & (out["Clasificacion interna"] == "")
    out.loc[from_bot, "Clasificacion interna"] = bot_class[from_bot]

    # 3) Coincidencia con Bitrix -> DERIVADO A BITRIX
    if bitrix_phone_sig:
        in_bitrix = out["_phone_sig"].isin(bitrix_phone_sig) & (out["_phone_sig"] != "")
        out.loc[in_bitrix, "Clasificacion interna"] = DERIVADO_BITRIX
        from_bot &= ~in_bitrix

    # 4) Columna "Serv. Tecnico" (o, antes, tipo de contacto SI_RESUMEN_G2)
    # -> DERIVADO A TÉCNICA. Corre DESPUÉS de Bitrix para pisarlo: un contacto
    # puede tener negocio en otro pipeline que no seguimos, pero si el bot lo
    # derivó a técnica, la clasificación correcta es DERIVADO A TÉCNICA.
    technical = out["_columna"] == bot_report.COL_TECNICA
    g2 = out["Tipo de contacto"].astype(str).str.upper() == "SI_RESUMEN_G2"
    out.loc[technical | g2, "Clasificacion interna"] = DERIVADO_TECNICA
    from_bot = (from_bot | technical) & ~g2
    out["_clase_bot"] = out["Clasificacion interna"].where(from_bot, "")

    # 5) Resto sin clasificación -> SIN CLASIFICAR
    empty = out["Clasificacion interna"].astype(str).str.strip() == ""
    out.loc[empty, "Clasificacion interna"] = SIN_CLASIFICAR
    return out


def overwrite_names_from_bitrix(df: pd.DataFrame, bitrix_df: pd.DataFrame) -> pd.DataFrame:
    """Reemplaza el Nombre por el que figura en Bitrix cuando el teléfono coincide.

    ``bitrix_df`` necesita las columnas ``_phone_sig`` y ``Cliente`` (sirve
    tanto el df de deals del mes como el índice de teléfonos de todos los deals).
    """
    if df.empty or bitrix_df.empty or "_phone_sig" not in bitrix_df.columns:
        return df
    lookup = (
        bitrix_df[bitrix_df["_phone_sig"] != ""]
        .drop_duplicates(subset=["_phone_sig"], keep="first")
        .set_index("_phone_sig")["Cliente"]
        .to_dict()
    )
    out = df.copy()

    def _pick(row):
        sig = row["_phone_sig"]
        if sig and sig in lookup and lookup[sig]:
            return lookup[sig]
        return row["Nombre"]

    out["Nombre"] = out.apply(_pick, axis=1)
    return out


def filter_by_year_month(df: pd.DataFrame, year_month: str) -> pd.DataFrame:
    """year_month = 'YYYY-MM'."""
    if df.empty or "_dt" not in df.columns:
        return df
    year, month = year_month.split("-")
    year, month = int(year), int(month)
    mask = df["_dt"].map(lambda d: pd.notna(d) and d.year == year and d.month == month)
    return df[mask].reset_index(drop=True)


def available_year_months(df: pd.DataFrame) -> list[str]:
    if df.empty or "_dt" not in df.columns:
        return []
    ym = df["_dt"].dropna().map(lambda d: f"{d.year:04d}-{d.month:02d}")
    return sorted(set(ym.tolist()), reverse=True)


def attach_deal_names(df: pd.DataFrame, lookup: pd.DataFrame) -> pd.DataFrame:
    """Agrega la columna 'Negocio' (nombre del/los negocio(s) de Bitrix del
    contacto) cruzando por teléfono. Vacía si el contacto no tiene negocio."""
    out = df.copy()
    if out.empty:
        out["Negocio"] = pd.Series(dtype=str)
        return out
    if lookup.empty or "Negocio" not in lookup.columns:
        out["Negocio"] = ""
        return out
    m = (
        lookup[lookup["_phone_sig"].astype(str) != ""]
        .drop_duplicates("_phone_sig")
        .set_index("_phone_sig")["Negocio"]
    )
    out["Negocio"] = out["_phone_sig"].astype(str).map(m).fillna("")
    return out
