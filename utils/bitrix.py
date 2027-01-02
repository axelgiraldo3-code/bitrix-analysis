"""Negocios de Bitrix24 desde el export CSV del CRM.

La API REST quedó fuera del plan de Bitrix24 que paga Cotear: los negocios se
exportan a mano (CRM › Negociaciones, vista de lista, "Exportar a CSV" con
todos los campos) y se importan desde la app. Este módulo es puro (sin red):
lee el archivo, filtra el pipeline de venta de máquinas y arma la actividad
de cada mes y el índice de teléfonos con las mismas columnas que antes
devolvía la API.
"""

from __future__ import annotations

import io
import re
import unicodedata

import pandas as pd

from .branding import BITRIX_STAGE_ORDER
from .machinery import classify_machinery
from .phone_ar import format_ar, significant_ar

# Normalización de nombres de etapa del export (sin tildes, con
# capitalización inconsistente o con sufijos como ", motivo?") a los nombres
# canónicos de branding.py (BITRIX_STAGE_ORDER / BITRIX_STAGE_COLORS).
STAGE_NAME_NORMALIZE = {
    "Cotizado aguardando devolucion": "Cotizado aguardando devolución",
    "En negociacion": "En negociación",
    "En Negociacion": "En negociación",
    "Ganado en desarrollo": "Ganado en Desarrollo",
    "Cerrado Perdido, motivo?": "Cerrado Perdido",
}

# Fuentes que el export deja con el código interno de Bitrix (fuentes
# estándar sin etiqueta propia en el portal). Las personalizadas sin
# etiqueta ("UC_…") quedan con el código.
SOURCE_DEFAULT_LABELS = {
    "CALL": "Llamada",
    "EMAIL": "Email",
    "WEB": "Sitio Web",
    "ADVERTISING": "Publicidad",
    "PARTNER": "Referido",
    "RECOMMENDATION": "Recomendación",
    "TRADE_SHOW": "Feria / Exposición",
    "WEBFORM": "Formulario web",
    "CALLBACK": "Callback",
    "RSS": "RRSS",
    "OTHER": "Otro",
    "UC_MOB_APP": "App móvil",
    "STORE": "Tienda",
    "SELF": "Propio",
}

# Pipeline y tipo de negociación de "Venta de máquinas" (comparados sin
# tildes ni mayúsculas). Los negocios de repuestos o mantenimiento cargados en
# el mismo pipeline quedan afuera, igual que con la API (TYPE_ID = SALE).
SALES_PIPELINE = "pipeline venta de maquinas"
SALES_TYPES = {"ventas de maquinas", "venta de maquinas", "sale", "sales"}

# Columnas del export
COL_ID = "ID"
COL_PIPELINE = "Pipeline"
COL_TYPE = "Tipo"
COL_TITLE = "Nombre de la negociación"
COL_STAGE = "Etapa"
COL_PREV_STAGE = "Etapa anterior"
COL_CREATED = "Creado"
COL_MOVED = "Fecha de cambio de la etapa"
COL_CONTACT = "Contacto"
COL_CONTACT_ID = "Contacto: ID"
COL_FIRST_NAME = "Contacto: Nombre"
COL_LAST_NAME = "Contacto: Apellido"
COL_COMPANY = "Compañía"
COL_SOURCE = "Origen"
COL_REASON = "Motivo de baja"
COL_ORIGIN = "Contacto: Información de origen"
COL_OWNER = "Responsable"
# Títulos con los que puede venir el responsable (comparados con ``_key``)
OWNER_TITLES = {"responsable", "persona responsable"}

# Teléfono del contacto: trabajo > móvil > resto, y el e-mail si no hay
# teléfono (mismo criterio que con la API).
PHONE_COLUMNS = [
    "Contacto: Teléfono del trabajo",
    "Contacto: Móvil",
    "Contacto: Otro número de teléfono",
    "Contacto: Teléfono de casa",
    "Contacto: Teléfono para SMS Marketing",
    "Contacto: Fax",
    "Contacto: Número del localizador",
]
EMAIL_COLUMNS = [
    "Contacto: E-mail del trabajo",
    "Contacto: E-mail de la Casa",
    "Contacto: Otro e-mail",
]

# Sin estas columnas el archivo no es un export de negociaciones
REQUIRED_COLUMNS = [COL_ID, COL_TITLE, COL_STAGE, COL_CREATED]
# Sin estas se importa igual, con un aviso (export sin todos los campos)
EXPECTED_COLUMNS = [
    COL_TYPE,
    COL_PREV_STAGE,
    COL_MOVED,
    COL_CONTACT,
    COL_SOURCE,
    COL_REASON,
    COL_ORIGIN,
    COL_OWNER,
    PHONE_COLUMNS[0],
    PHONE_COLUMNS[1],
]

DEAL_COLUMNS_OUT = [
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
    "_phone_sig",
]

PHONE_INDEX_COLUMNS = ["_phone_sig", "Cliente", "Telefono", "Negocio"]

# Teléfono convertido a notación científica al abrir el CSV en Excel
_EXCEL_NUMBER = re.compile(r"^\+?\d[.,]\d+E\+?\d+$", re.IGNORECASE)


def _key(text: str) -> str:
    """Texto comparable: sin tildes, minúsculas y espacios simples."""
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.lower().split())


def _decode(raw: bytes) -> str:
    """Bitrix exporta en UTF-8 (a veces con BOM); si no decodifica, Windows-1252."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def read_export(raw: bytes) -> pd.DataFrame:
    """CSV del export de negociaciones → DataFrame de texto con las columnas
    tal cual (``;`` como separador, comillas, saltos de línea dentro de los
    campos y ``;`` final en cada línea). ValueError si no es un export de
    negociaciones."""
    text = _decode(raw)
    first = text.split("\n", 1)[0]
    sep = ";" if first.count(";") >= first.count(",") else ","
    df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed:")]]
    if COL_OWNER not in df.columns:
        owner = next((c for c in df.columns if _key(c) in OWNER_TITLES), None)
        df = df.rename(columns={owner: COL_OWNER}) if owner else df
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            "El archivo no parece un export de negociaciones de Bitrix24 "
            f"(faltan las columnas: {', '.join(missing)})."
        )
    return df


def export_warnings(raw_df: pd.DataFrame) -> list[str]:
    """Avisos sobre el archivo: columnas que faltan (export sin todos los
    campos) o teléfonos dañados por Excel."""
    warns = []
    missing = [c for c in EXPECTED_COLUMNS if c not in raw_df.columns]
    if missing:
        warns.append(
            "Faltan columnas (exportá con todos los campos, incluidos los del "
            f"contacto): {', '.join(missing)}."
        )
    phones = [raw_df[c] for c in PHONE_COLUMNS if c in raw_df.columns]
    if phones and pd.concat(phones).astype(str).str.strip().str.match(_EXCEL_NUMBER).any():
        warns.append(
            "Hay teléfonos en notación científica (el archivo se abrió y guardó en "
            "Excel, que corta los dígitos). Exportá de nuevo y subilo sin abrirlo."
        )
    return warns


def _first_value(cell: str) -> str:
    """Primer valor de una celda con varios separados por coma."""
    return str(cell or "").split(",")[0].strip()


def _pick_contact_value(row: pd.Series, columns: list[str]) -> str:
    for c in columns:
        v = _first_value(row.get(c, ""))
        if v:
            return v
    return ""


def _parse_date(series: pd.Series) -> pd.Series:
    """'01/12/2026 15:27:29' o '01/12/2026' → Timestamp del día (hora del portal)."""
    return pd.to_datetime(
        series.astype(str).str.strip().str.slice(0, 10), format="%d/%m/%Y", errors="coerce"
    )


def _stage(name: str) -> str:
    name = str(name or "").strip()
    return STAGE_NAME_NORMALIZE.get(name, name)


def normalize_export(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Negocios de venta de máquinas con las columnas de ``DEAL_COLUMNS_OUT``
    (``Nuevo`` vacío: depende del mes) más ``_created`` y ``_moved``
    (Timestamp). Ordenados del más nuevo al más viejo."""
    df = raw_df.copy()

    def col(name: str) -> pd.Series:
        if name in df.columns:
            return df[name].fillna("").astype(str).str.strip()
        return pd.Series("", index=df.index, dtype=str)

    pipeline = col(COL_PIPELINE).map(_key)
    mask = (pipeline == "") | (pipeline == SALES_PIPELINE)
    if COL_TYPE in df.columns:
        mask &= col(COL_TYPE).map(_key).isin(SALES_TYPES)
    df = df[mask & (col(COL_ID) != "")]
    if df.empty:
        return pd.DataFrame(columns=[*DEAL_COLUMNS_OUT, "_created", "_moved"])

    created = _parse_date(col(COL_CREATED))
    moved = _parse_date(col(COL_MOVED)).fillna(created)
    contact = col(COL_CONTACT)
    full_name = (col(COL_FIRST_NAME) + " " + col(COL_LAST_NAME)).str.strip()
    phones = [format_ar(_pick_contact_value(r, PHONE_COLUMNS)) for _, r in df.iterrows()]
    emails = [_pick_contact_value(r, EMAIL_COLUMNS) for _, r in df.iterrows()]

    out = pd.DataFrame(
        {
            "ID negocio": col(COL_ID),
            "Fecha creacion": created.dt.strftime("%d-%m-%y").fillna(""),
            "Fecha movimiento": moved.dt.strftime("%d-%m-%y").fillna(""),
            "Nuevo": "",
            "Nombre negocio": col(COL_TITLE),
            "Etapa": col(COL_STAGE).map(_stage),
            "Etapa anterior": col(COL_PREV_STAGE).map(_stage),
            "Cliente": contact.where(contact != "", full_name),
            "Compania": col(COL_COMPANY),
            "Telefono": [p or e for p, e in zip(phones, emails)],
            "Fuente": col(COL_SOURCE).map(lambda s: SOURCE_DEFAULT_LABELS.get(s, s)),
            "Motivo de baja": col(COL_REASON),
            "Origen": col(COL_ORIGIN),
            "Responsable": col(COL_OWNER),
            "_created": created,
            "_moved": moved,
        },
        index=df.index,
    )
    out["Tipo maquinaria"] = out["Nombre negocio"].map(classify_machinery)
    out["_phone_sig"] = [significant_ar(p) for p in phones]  # el e-mail no cruza con el bot
    out["_id_num"] = pd.to_numeric(out["ID negocio"], errors="coerce")
    out = out.sort_values(["_created", "_id_num"], ascending=False, na_position="last")
    return out[[*DEAL_COLUMNS_OUT, "_created", "_moved"]].reset_index(drop=True)


def _ym(ts: pd.Series) -> pd.Series:
    return ts.dt.strftime("%Y-%m").fillna("")


def activity_months(deals: pd.DataFrame) -> list[str]:
    """Meses (YYYY-MM) en los que algún negocio se creó o cambió de etapa."""
    if deals.empty:
        return []
    months = set(_ym(deals["_created"])) | set(_ym(deals["_moved"]))
    return sorted(m for m in months if m)


def importable(deals: pd.DataFrame) -> pd.DataFrame:
    """Negocios que llegan a alguna pestaña del mes, sin repetir el ID. Uno sin
    fecha de creación ni de movimiento no entra en ninguna."""
    dated = deals[deals["_created"].notna() | deals["_moved"].notna()]
    return dated.drop_duplicates("ID negocio")


MISSING_COLUMNS = ["ID negocio", "Nombre negocio", "Cliente", "Etapa", "Fecha creacion"]
# Cambios de etapa entre dos importaciones (el export no trae el historial)
CHANGE_COLUMNS = ["ID negocio", "Etapa previa", "Etapa nueva", "Fecha del cambio"]


def stage_changes(before: pd.DataFrame, after: pd.DataFrame) -> pd.DataFrame:
    """[``CHANGE_COLUMNS``] de los negocios que están en ambas importaciones con
    otra etapa. Si ``after`` es un export más viejo, sus etapas no son un avance:
    los que se movieron antes que en ``before`` no cuentan."""
    cols = ["ID negocio", "Etapa", "Fecha movimiento"]
    m = before.reindex(columns=cols).merge(
        after.reindex(columns=cols), on="ID negocio", suffixes=("_a", "_d")
    )
    was, now = (
        pd.to_datetime(m[f"Fecha movimiento_{s}"], format="%d-%m-%y", errors="coerce") for s in "ad"
    )
    m = m[(m["Etapa_a"] != m["Etapa_d"]) & ~(now < was)]
    out = m[["ID negocio", "Etapa_a", "Etapa_d", "Fecha movimiento_d"]]
    return out.set_axis(CHANGE_COLUMNS, axis=1).reset_index(drop=True)


def compare_deals(before: pd.DataFrame, after: pd.DataFrame) -> dict:
    """Recuento de negocios (un ID por fila) entre dos importaciones.

    ``antes`` y ``despues``: cantidades; ``nuevos``: sólo en ``after``;
    ``cambian``: en ambas, con otra etapa; ``faltan``: los que estaban en
    ``before`` y no en ``after``; ``cambios``: detalle para el historial
    (``stage_changes``); ``etapas``: [Etapa | Antes | Después |
    Diferencia] en el orden del pipeline, con total."""
    old = before.set_index("ID negocio")["Etapa"]
    new = after.set_index("ID negocio")["Etapa"]
    both = old.index.intersection(new.index)
    counts = pd.DataFrame({"Antes": old.value_counts(), "Después": new.value_counts()})
    counts = counts.fillna(0).astype(int)
    order = [e for e in BITRIX_STAGE_ORDER if e in counts.index]
    counts = counts.reindex(order + sorted(set(counts.index) - set(order)))
    counts.loc["Total"] = [len(old), len(new)]
    counts["Diferencia"] = counts["Después"] - counts["Antes"]
    missing = before[~before["ID negocio"].isin(new.index)]
    return {
        "antes": len(old),
        "despues": len(new),
        "nuevos": len(new.index.difference(old.index)),
        "cambian": int((old[both] != new[both]).sum()),
        "cambios": stage_changes(before, after),
        "faltan": missing[MISSING_COLUMNS].reset_index(drop=True),
        "etapas": counts.rename_axis("Etapa").reset_index(),
    }


def month_activity(deals: pd.DataFrame, year_month: str) -> pd.DataFrame:
    """Negocios creados o movidos (último cambio de etapa) dentro del mes, con
    ``Nuevo`` = "Sí" en los creados ese mes. Mismo criterio que la API."""
    if deals.empty:
        return pd.DataFrame(columns=DEAL_COLUMNS_OUT)
    created_in = _ym(deals["_created"]) == year_month
    moved_in = _ym(deals["_moved"]) == year_month
    out = deals[created_in | moved_in].copy()
    out["Nuevo"] = created_in[created_in | moved_in].map({True: "Sí", False: ""})
    return out[DEAL_COLUMNS_OUT].reset_index(drop=True)


def phone_index(deals: pd.DataFrame) -> pd.DataFrame:
    """Teléfono, cliente y negocio(s) de todos los negocios de venta, sin
    importar cuándo se crearon o movieron (cruce con el bot). Si un teléfono
    tiene varios negocios, se listan del más nuevo al más viejo separados por
    " | "; el cliente es el del negocio más nuevo."""
    if deals.empty:
        return pd.DataFrame(columns=PHONE_INDEX_COLUMNS)
    d = deals[deals["_phone_sig"].astype(str) != ""]  # ya vienen del más nuevo al más viejo
    if d.empty:
        return pd.DataFrame(columns=PHONE_INDEX_COLUMNS)
    out = d.groupby("_phone_sig", sort=False).agg(
        Cliente=("Cliente", "first"),
        Telefono=("Telefono", "first"),
        Negocio=("Nombre negocio", lambda t: " | ".join(dict.fromkeys(x for x in t if x))),
    )
    return out.reset_index()[PHONE_INDEX_COLUMNS]
