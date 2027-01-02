"""Métricas de consultas y negocios compartidas por las páginas (funciones puras).

Una sola definición de cada KPI: las usan Reporte de consultas y Negocios
Bitrix24, así el mismo indicador da el mismo número en todas las páginas.

* Consultas: ``class_counts``, ``pct_sin_interes`` y ``bot_trends``.
* Negocios: ``canonicalize_deals``, ``deal_stats``, ``lost_reasons`` y
  ``deal_trends``.
* Cartera (negocios de todos los meses): ``open_deals``, ``aging_table``,
  ``owner_table``, ``slowest``, ``sold_in_progress`` y ``closed_between``.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from . import cache, campaigns, geo, trends
from .branding import BITRIX_STAGE_ORDER, _plain, canonical_motivo, canonical_source

# Clasificaciones que cuentan como falta de interés real
SIN_INTERES_REAL = ["SIN RESPUESTAS", "SIN INTERES"]


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------
def class_counts(df: pd.DataFrame) -> pd.DataFrame:
    counts = df["Clasificacion interna"].astype(str).value_counts().reset_index()
    counts.columns = ["Clasificación", "Cantidad"]
    counts["%"] = (counts["Cantidad"] / counts["Cantidad"].sum() * 100).round(1)
    return counts


def pct_sin_interes(d: pd.DataFrame | None):
    if d is None or d.empty:
        return None
    return d["Clasificacion interna"].astype(str).isin(SIN_INTERES_REAL).mean() * 100


def bot_trends(history: list[tuple[str, pd.DataFrame | None]]) -> dict[str, list]:
    """Mini líneas de los KPI: un valor por mes (los últimos 6, el último es
    el actual). Un mes sin reportes queda vacío."""
    dfs = [d for _, d in history]
    sin = pct_sin_interes
    return {
        "_months": [m for m, _ in history],
        "total": [len(d) if d is not None else None for d in dfs],
        "zona": trends.leader_trend(
            [d["Zona"] if d is not None else None for d in dfs], geo.NON_PROVINCE_ZONES
        ),
        "area": trends.leader_trend(
            [d["Area"] if d is not None else None for d in dfs], {cache.AREA_NO_IDENTIFICADA}
        ),
        "sin": [round(sin(d), 1) if sin(d) is not None else None for d in dfs],
    }


# ---------------------------------------------------------------------------
# Negocios
# ---------------------------------------------------------------------------
def canonicalize_deals(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Unifica fuentes ("Email" → "Correo") y motivos de baja (sin la
    explicación entre paréntesis)."""
    if df is None or df.empty:
        return df
    df = df.copy()
    src = df["Fuente"] if "Fuente" in df else pd.Series("", index=df.index)
    df["Fuente"] = src.map(canonical_source)
    if "Motivo de baja" in df:
        df["Motivo de baja"] = df["Motivo de baja"].map(canonical_motivo)
    origin = df["Origen"] if "Origen" in df else pd.Series("", index=df.index)
    df["Origen"] = origin.fillna("").astype(str)
    df["Red"] = df["Origen"].map(campaigns.ad_network)
    df["Campaña"] = campaigns.unify_spelling(df["Origen"].map(campaigns.campaign_name))
    return df


def _stage_masks(b: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """(ganados, perdidos) según la etapa actual."""
    etapas = b["Etapa"].astype(str).str.strip().str.lower()
    return etapas.str.startswith("cerrado ganado"), etapas.str.startswith("cerrado perdido")


def lost_reasons(b: pd.DataFrame) -> pd.Series:
    """Motivos cargados en los negocios perdidos. Uno reabierto puede conservar
    el motivo en Bitrix, pero ya no es una baja."""
    motivos = b.loc[_stage_masks(b)[1], "Motivo de baja"].astype(str).str.strip()
    return motivos[motivos != ""]


def deal_stats(b: pd.DataFrame | None, end: date | None = None) -> dict:
    """Valores de los KPI de un conjunto de negocios (vacío → ceros/None).

    ``end``: fin del período. La vida sólo cuenta los negocios que se cerraron
    hasta ese día; las cantidades van siempre por la etapa actual."""
    if b is None or b.empty:
        return {
            "n": 0,
            "en_curso": 0,
            "cerrados": 0,
            "ganados": 0,
            "vida": None,
            "n_vida": 0,
            "fuente": pd.Series(dtype=str),
            "zona": pd.Series(dtype=str),
            "motivo": pd.Series(dtype=str),
        }
    ganado, perdido = _stage_masks(b)
    cerrado = ganado | perdido
    en_periodo = cerrado if end is None else cerrado & (b["_mov_dt"] <= pd.Timestamp(end))
    vidas = (b.loc[en_periodo, "_mov_dt"] - b.loc[en_periodo, "_cre_dt"]).dt.days.dropna()
    vidas = vidas[vidas >= 0]
    return {
        "n": len(b),
        "en_curso": int((~cerrado).sum()),
        "cerrados": int(cerrado.sum()),
        "ganados": int(ganado.sum()),
        "vida": float(vidas.mean()) if not vidas.empty else None,
        "n_vida": len(vidas),
        "fuente": b.get("Fuente", pd.Series(dtype=str)),
        "zona": b["Zona"],
        "motivo": b.loc[perdido, "Motivo de baja"]
        if "Motivo de baja" in b
        else pd.Series(dtype=str),
    }


def deal_trends(monthly: list[dict] | None, months: list[str] | None = None) -> dict[str, list]:
    """Mini líneas de los KPI (un valor por mes, el último es el actual)."""
    if not monthly:
        return {}
    out = {k: [m[k] for m in monthly] for k in ("n", "en_curso", "cerrados", "ganados")}
    out["_months"] = list(months or [])
    out["vida"] = [round(m["vida"], 1) if m["vida"] is not None else None for m in monthly]
    out["fuente"] = trends.leader_trend([m["fuente"] for m in monthly])
    out["zona"] = trends.leader_trend([m["zona"] for m in monthly], geo.NON_PROVINCE_ZONES)
    out["motivo"] = trends.leader_trend([m["motivo"] for m in monthly])
    return out


# ---------------------------------------------------------------------------
# Cartera: negocios de todos los meses, según la última importación
# ---------------------------------------------------------------------------
# Días en la etapa actual: (nombre del tramo, hasta cuántos días)
AGE_BUCKETS = [
    ("0 a 7 días", 7),
    ("8 a 15 días", 15),
    ("16 a 30 días", 30),
    ("Más de 30 días", float("inf")),
]
AGE_NAMES = [name for name, _ in AGE_BUCKETS]
NO_OWNER = "Sin responsable"


def with_dates(deals: pd.DataFrame) -> pd.DataFrame:
    """Suma ``_cre_dt`` y ``_mov_dt`` (sin movimiento: la creación)."""
    df = deals.copy()
    for col, source in (("_cre_dt", "Fecha creacion"), ("_mov_dt", "Fecha movimiento")):
        df[col] = pd.to_datetime(df[source], format="%d-%m-%y", errors="coerce")
    df["_mov_dt"] = df["_mov_dt"].fillna(df["_cre_dt"])
    return df


def _stage_starts(deals: pd.DataFrame, *prefixes: str) -> pd.Series:
    return deals["Etapa"].map(_plain).str.startswith(prefixes).astype(bool)


def _age_name(days: float) -> str:
    return next(name for name, top in AGE_BUCKETS if days <= top)


def open_deals(deals: pd.DataFrame, cutoff: date) -> pd.DataFrame:
    """Negocios sin vender ni cerrar, del más demorado al más nuevo, con
    ``Días`` en la etapa actual hasta ``cutoff`` y su ``Tramo``. Los que no
    tienen ninguna fecha quedan afuera: no se sabe cuánto llevan."""
    d = with_dates(deals)
    d = d[~_stage_starts(d, "cerrado", "ganado en desarrollo") & d["_mov_dt"].notna()].copy()
    d["Días"] = (pd.Timestamp(cutoff) - d["_mov_dt"]).dt.days.clip(lower=0).astype(int)
    d["Tramo"] = d["Días"].map(_age_name).astype(object)
    owner = d["Responsable"] if "Responsable" in d else pd.Series("", index=d.index)
    d["Responsable"] = owner.fillna("").astype(str).str.strip().replace("", NO_OWNER)
    return d.sort_values("Días", ascending=False, kind="stable").reset_index(drop=True)


def sold_in_progress(deals: pd.DataFrame) -> int:
    """Negocios en "Ganado en Desarrollo": ya vendidos, sin terminar."""
    return int(_stage_starts(deals, "ganado en desarrollo").sum())


def stage_sorted(stages) -> list[str]:
    """Etapas en el orden del pipeline; las desconocidas, al final."""
    known = [s for s in BITRIX_STAGE_ORDER if s in set(stages)]
    return known + sorted(set(stages) - set(known))


def aging_table(open_: pd.DataFrame) -> pd.DataFrame:
    """[Etapa | tramos de ``AGE_NAMES`` | Total], en el orden del pipeline."""
    t = pd.crosstab(open_["Etapa"], open_["Tramo"])
    t = t.reindex(index=stage_sorted(open_["Etapa"]), columns=AGE_NAMES, fill_value=0)
    t["Total"] = t.sum(axis=1)
    return t.rename_axis(index="Etapa", columns=None).reset_index()


def owner_table(open_: pd.DataFrame) -> pd.DataFrame:
    """[Responsable | tramos de ``AGE_NAMES`` | Total], del que más tiene al
    que menos."""
    t = pd.crosstab(open_["Responsable"], open_["Tramo"]).reindex(columns=AGE_NAMES, fill_value=0)
    t["Total"] = t.sum(axis=1)
    t = t.sort_values("Total", ascending=False, kind="stable")
    return t.rename_axis(index="Responsable", columns=None).reset_index()


def slowest(open_: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """Los ``n`` negocios que más llevan en su etapa."""
    cols = ["Nombre negocio", "Etapa", "Días", "Responsable", "Tipo maquinaria"]
    names = {"Nombre negocio": "Negocio", "Tipo maquinaria": "Tipo de máquina"}
    return open_[cols].head(n).rename(columns=names)


def closed_between(deals: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Negocios que llegaron a su etapa de cierre entre ``start`` y ``end``, sin
    importar cuándo se crearon."""
    d = with_dates(deals)
    day = d["_mov_dt"].between(pd.Timestamp(start), pd.Timestamp(end))
    return d[_stage_starts(d, "cerrado") & day].reset_index(drop=True)
