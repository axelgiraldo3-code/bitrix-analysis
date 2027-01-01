"""Cola de cambios de clasificación pendientes de sincronizar a Sheets.

- Fuente de verdad en la sesión: st.session_state["pending_changes"]
  (dict {"Numero|MM-YY": {"Numero", "Fecha", "Nombre", "Clasificacion interna",
  "ts"}}). La clave lleva el mes: el mismo contacto puede consultar en varios y
  cada mes se clasifica por separado.
- Red de seguridad en disco: data/pending_changes.json. Se escribe en cada
  add/remove/clear para poder recuperar la cola si el proceso muere antes
  de que el usuario haga "Sincronizar".

En Streamlit Cloud el disco es efímero pero dura mientras el container vive
(horas típicamente). En local sobrevive reinicios de la app.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from .periods import now_ar

PENDING_FILE = Path("data") / "pending_changes.json"
_STATE_KEY = "pending_changes"
_LOADED_KEY = "_pending_loaded_from_disk"
_RECOVERED_KEY = "_pending_recovered"


def _key(numero: str, fecha: str) -> str:
    """Clave de un contacto en el mes de ``fecha`` ("DD-MM-YY")."""
    return f"{str(numero).strip()}|{str(fecha or '').strip()[3:]}"


# ---------------------------------------------------------------------------
# Persistencia en disco
# ---------------------------------------------------------------------------
def _read_disk() -> dict[str, dict]:
    if not PENDING_FILE.exists():
        return {}
    try:
        with PENDING_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        out = {}
        for k, v in data.items():
            if not isinstance(v, dict) or "Clasificacion interna" not in v:
                continue  # entrada malformada
            # Una cola de una versión anterior trae sólo el número como clave
            numero = str(v.get("Numero") or k)
            out[_key(numero, v.get("Fecha", ""))] = {**v, "Numero": numero}
        return out
    except (json.JSONDecodeError, OSError):
        return {}


def _write_disk(pending: dict[str, dict]) -> None:
    try:
        PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = PENDING_FILE.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(pending, f, ensure_ascii=False, indent=2)
        os.replace(tmp, PENDING_FILE)
    except OSError:
        # Si no se puede escribir a disco, seguimos con session_state solamente.
        pass


# ---------------------------------------------------------------------------
# API pública (opera sobre session_state y espeja a disco)
# ---------------------------------------------------------------------------
def get() -> dict[str, dict]:
    """Devuelve el dict de cambios pendientes (referencia viva)."""
    if _STATE_KEY not in st.session_state:
        st.session_state[_STATE_KEY] = {}
    return st.session_state[_STATE_KEY]


def load_from_disk_once() -> int:
    """Levanta la cola del disco a session_state una sola vez por sesión.

    Devuelve cuántos cambios se recuperaron de una sesión anterior, mientras
    no se decida qué hacer con ellos (``keep_recovered`` o ``clear``)."""
    if not st.session_state.get(_LOADED_KEY):
        st.session_state[_LOADED_KEY] = True
        disk = _read_disk()
        # Fusionar con lo que ya haya en session_state (normalmente vacío)
        current = get()
        for k, v in disk.items():
            current.setdefault(k, v)
        st.session_state[_RECOVERED_KEY] = len(disk)
    return st.session_state.get(_RECOVERED_KEY, 0)


def keep_recovered() -> None:
    """Los cambios recuperados siguen en la cola, sin volver a avisar."""
    st.session_state[_RECOVERED_KEY] = 0


def add(numero: str, payload: dict) -> None:
    """Agrega o reemplaza el cambio pendiente del contacto en el mes de
    ``payload["Fecha"]``."""
    p = get()
    p[_key(numero, payload.get("Fecha", ""))] = {
        **payload,
        "Numero": str(numero),
        "ts": now_ar().isoformat(timespec="seconds"),
    }
    _write_disk(p)


def has(numero: str, fecha: str) -> bool:
    """El contacto tiene un cambio en cola en el mes de ``fecha``."""
    return _key(numero, fecha) in get()


def remove(numero: str, fecha: str) -> None:
    """Quita el cambio del contacto en el mes de ``fecha``."""
    p = get()
    p.pop(_key(numero, fecha), None)
    _write_disk(p)


def clear() -> None:
    """Vacía toda la cola."""
    st.session_state[_STATE_KEY] = {}
    keep_recovered()
    _write_disk({})


def count() -> int:
    return len(get())


def apply_to_df(df: pd.DataFrame) -> pd.DataFrame:
    """Overlay: superpone las clasificaciones pendientes sobre un DataFrame
    con columnas 'Numero', 'Fecha' y 'Clasificacion interna', para que la UI
    refleje los cambios en cola aunque todavía no estén en Sheets. Sólo para
    mostrar: nunca antes de sincronizar el mes."""
    p = get()
    if not p or df.empty:
        return df
    out = df.copy()
    queued = [p.get(_key(n, f)) for n, f in zip(out["Numero"], out["Fecha"])]
    out["Clasificacion interna"] = [
        q["Clasificacion interna"] if q else c for q, c in zip(queued, out["Clasificacion interna"])
    ]
    return out


def as_dataframe() -> pd.DataFrame:
    """Vista tabular de la cola para mostrar 'ver pendientes'."""
    p = get()
    if not p:
        return pd.DataFrame(columns=["Numero", "Nombre", "Fecha", "Clasificacion interna", "ts"])
    rows = []
    for v in p.values():
        rows.append(
            {
                "Numero": v["Numero"],
                "Nombre": v.get("Nombre", ""),
                "Fecha": v.get("Fecha", ""),
                "Clasificacion interna": v.get("Clasificacion interna", ""),
                "ts": v.get("ts", ""),
            }
        )
    return pd.DataFrame(rows).sort_values("ts", ascending=False)
