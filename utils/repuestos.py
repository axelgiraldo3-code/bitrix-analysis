"""Ventas de repuestos cargadas a mano (funciones puras, sin red).

Una fila por producto; las de una misma venta comparten ``ID venta``. Los
importes son en dólares, con IVA incluido, y el facturado es el total de la
fila (no el precio unitario).

* Carga: ``validate`` y ``sale_rows`` (del formulario a las filas a guardar).
* Lectura: ``parse_rows`` (de la planilla a la tabla de trabajo).
* Análisis: ``in_period``, ``stats``, ``by_product``, ``by_channel``,
  ``by_month`` y ``with_previous_query`` (cruce con el bot).
* Salida: ``fmt_usd`` y ``csv_table``.

Guardar y leer la planilla está en ``utils/sheets.py``.
"""

from __future__ import annotations

import math
import re
import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from .branding import PARTS_CHANNELS
from .campaigns import unify_spelling
from .phone_ar import format_ar, only_digits, significant_ar
from .trends import month_key

HEADERS = [
    "ID item",
    "ID venta",
    "Fecha",
    "Canal",
    "Cliente",
    "Telefono",
    "Producto",
    "Cantidad",
    "Facturado USD",
    "Creado",
    "Modificado",
    "E-mail",
]
# Cabecera de antes de sumar el e-mail: se acepta y se completa al guardar
OLD_HEADERS = HEADERS[:-1]
NUMBER_COLUMNS = ("Cantidad", "Facturado USD")
NO_PRODUCT = "(sin producto)"
NO_ID = "fila-"  # ID venta de una fila agregada a mano en la planilla sin ID
CSV_COLUMNS = ["Fecha", "Canal", "Cliente", "Producto", "Facturado"]

# Hora de Argentina (America/Argentina/Cordoba, sin horario de verano): el
# servidor está en UTC y después de las 21 h propondría el día siguiente.
TZ_AR = timezone(timedelta(hours=-3))
# Día 0 de los números de serie de Google Sheets
_SHEETS_EPOCH = date(1899, 12, 30)
_EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")
_DATE_FORMATS = ("%d-%m-%y", "%d-%m-%Y", "%d/%m/%y", "%d/%m/%Y")


def now_ar() -> datetime:
    """Fecha y hora de Argentina, sin zona (como el resto de la app)."""
    return datetime.now(TZ_AR).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Valores sueltos
# ---------------------------------------------------------------------------
def text(value) -> str:
    """Texto sin espacios de más. Un número entero queda sin decimales
    (un teléfono escrito a mano en la planilla llega como número)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def number(value) -> float | None:
    """Número de una celda o del formulario; ``None`` si no se entiende.
    Acepta el texto como lo escribe Sheets en español ("US$ 1.234,50")."""
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, str):
        v = float(value)
        return v if math.isfinite(v) else None
    s = re.sub(r"(?i)us\$|usd|u\$s|\$|\s", "", value)
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else None


def parse_date(value) -> date | None:
    """Fecha de una celda: "DD-MM-YY" o, si se corrigió a mano en la planilla,
    con barras, con el año completo o como número de serie."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Fuera de 1982–2119 no es una fecha de venta, sino otro número
        return _SHEETS_EPOCH + timedelta(days=int(value)) if 30000 <= value <= 80000 else None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text(value), fmt).date()
        except ValueError:
            continue
    return None


def fmt_usd(value: float, decimals: int = 0) -> str:
    """'US$ 12.345' / '-US$ 120': el signo va primero, porque de ahí sale el
    color de la variación de los KPI."""
    v = round(float(value), decimals)
    s = f"{abs(v):,.{decimals}f}".translate(str.maketrans(",.", ".,"))
    return f"{'-' if v < 0 else ''}US$ {s}"


# ---------------------------------------------------------------------------
# Carga: del formulario a las filas
# ---------------------------------------------------------------------------
# Una venta del formulario es un dict:
#   {"id": str, "fecha": date, "canal": str, "cliente": str, "telefono": str,
#    "email": str, "items": [{"id": str, "producto", "cantidad", "facturado"}]}
def sale_items(sale: dict) -> list[dict]:
    """Productos de la venta, sin los renglones que quedaron en blanco."""
    return [i for i in sale.get("items", []) if text(i.get("producto")) or i.get("facturado")]


def validate(sale: dict, today: date) -> list[str]:
    """Errores para mostrar en el formulario (lista vacía: se puede guardar)."""
    errors = []
    day = sale.get("fecha")
    if not isinstance(day, date):
        errors.append("Falta la fecha.")
    elif day > today:
        errors.append("La fecha no puede ser futura.")
    if sale.get("canal") not in PARTS_CHANNELS:
        errors.append("Falta el canal.")
    if not text(sale.get("cliente")):
        errors.append("Falta el cliente.")
    if text(sale.get("telefono")) and not only_digits(sale["telefono"]):
        errors.append("El teléfono no tiene números.")
    if text(sale.get("email")) and not _EMAIL.fullmatch(text(sale["email"])):
        errors.append("El e-mail no es válido.")
    items = sale_items(sale)
    if not items:
        errors.append("Cargá al menos un producto.")
    for n, item in enumerate(items, start=1):
        name = text(item.get("producto"))
        where = f'"{name}"' if name else f"Producto {n}"
        if not name:
            errors.append(f"{where}: falta el nombre.")
        qty = number(item.get("cantidad"))
        if qty is None or qty < 1 or not qty.is_integer():
            errors.append(f"{where}: la cantidad tiene que ser un entero de 1 o más.")
        amount = number(item.get("facturado"))
        if amount is None or round(amount, 2) <= 0:
            errors.append(f"{where}: el facturado tiene que ser mayor que 0.")
    return errors


def new_id() -> str:
    return uuid.uuid4().hex


def sale_rows(sale: dict, now: datetime, previous: pd.DataFrame | None = None) -> list[dict]:
    """Filas a guardar de una venta ya validada, con sus ID.

    El formulario genera los ID al abrirse (``new_id``) y los conserva hasta que
    se confirma el guardado: reintentar con los mismos ID no duplica.
    ``previous``: filas actuales de la venta que se edita, para conservar la
    fecha de creación."""
    editing = previous is not None and not previous.empty
    created = dict(zip(previous["ID item"], previous["Creado"])) if editing else {}
    stamp = now.isoformat(timespec="seconds")
    rows = []
    for item in sale_items(sale):
        rows.append(
            {
                "ID item": item["id"],
                "ID venta": sale["id"],
                "Fecha": sale["fecha"].strftime("%d-%m-%y"),
                "Canal": sale["canal"],
                "Cliente": text(sale["cliente"]),
                "Telefono": format_ar(text(sale.get("telefono"))),
                "Producto": text(item["producto"]),
                "Cantidad": int(number(item["cantidad"])),
                "Facturado USD": round(number(item["facturado"]), 2),
                "Creado": created.get(item["id"]) or stamp,
                "Modificado": stamp,
                "E-mail": text(sale.get("email")).lower(),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Lectura: de la planilla a la tabla
# ---------------------------------------------------------------------------
_EXTRA_COLUMNS = ["_dt", "_phone_sig", "_producto"]


def empty_sales() -> pd.DataFrame:
    return pd.DataFrame(columns=[*HEADERS, *_EXTRA_COLUMNS]).astype(
        {"Cantidad": float, "Facturado USD": float, "_dt": "datetime64[ns]"}
    )


def _rows_note(rows: list[int], what: str) -> str:
    where = ", ".join(map(str, rows[:10])) + ("…" if len(rows) > 10 else "")
    return f"Ventas de repuestos: {what} en la planilla (fila {where}). Corregilo ahí."


def parse_rows(values: Sequence[Sequence]) -> tuple[pd.DataFrame, list[str]]:
    """(ventas, avisos) a partir de las celdas de la pestaña, cabecera incluida.

    Suma ``_dt`` (fecha), ``_phone_sig`` (cruce con el bot) y ``_producto``
    (nombre unificado para agrupar). Lo que no se entiende no se descarta en
    silencio: se avisa con el número de fila."""
    out, bad_date, bad_number = [], [], []
    for n, raw in enumerate(values[1:], start=2):
        row = dict(zip(HEADERS, [*raw, *[""] * len(HEADERS)]))
        if not any(text(v) for v in row.values()):
            continue
        day, qty, amount = (
            parse_date(row["Fecha"]),
            number(row["Cantidad"]) if text(row["Cantidad"]) else 1.0,
            number(row["Facturado USD"]),
        )
        if day is None:
            bad_date.append(n)
        if qty is None or amount is None:
            bad_number.append(n)
        clean = {h: text(row[h]) for h in HEADERS}
        # Una fila agregada a mano sin ID cuenta como una venta propia
        clean["ID venta"] = clean["ID venta"] or f"{NO_ID}{n}"
        clean["Fecha"] = day.strftime("%d-%m-%y") if day else clean["Fecha"]
        clean["Cantidad"] = qty if qty is not None else 0.0
        clean["Facturado USD"] = amount if amount is not None else 0.0
        clean["_dt"] = pd.Timestamp(day) if day else pd.NaT
        clean["_phone_sig"] = significant_ar(clean["Telefono"])
        out.append(clean)
    warns = []
    if bad_date:
        warns.append(_rows_note(bad_date, "hay fechas que no se entienden y no se cuentan"))
    if bad_number:
        warns.append(_rows_note(bad_number, "hay importes o cantidades que no son números"))
    if not out:
        return empty_sales(), warns
    df = pd.DataFrame(out)
    df["_dt"] = pd.to_datetime(df["_dt"])
    df["_producto"] = unify_spelling(df["Producto"]).replace("", NO_PRODUCT)
    return df[[*HEADERS, *_EXTRA_COLUMNS]], warns


# ---------------------------------------------------------------------------
# Análisis
# ---------------------------------------------------------------------------
def in_period(df: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Filas con fecha entre ``start`` y ``end``, ambas inclusive."""
    return df[df["_dt"].between(pd.Timestamp(start), pd.Timestamp(end))]


def by_product(df: pd.DataFrame, value: str = "Facturado USD") -> pd.Series:
    """Total por producto, de mayor a menor. ``value``: "Facturado USD" o
    "Cantidad" (unidades)."""
    return df.groupby("_producto")[value].sum().sort_values(ascending=False, kind="stable")


def by_channel(df: pd.DataFrame) -> pd.Series:
    """Facturación por canal, de mayor a menor."""
    return df.groupby("Canal")["Facturado USD"].sum().sort_values(ascending=False, kind="stable")


def _months(df: pd.DataFrame) -> pd.Series:
    """'YYYY-MM' de cada fila, como texto aunque la tabla esté vacía."""
    return pd.Series([month_key(d) for d in df["_dt"]], index=df.index, dtype=object)


def by_month(df: pd.DataFrame, months: Sequence[str]) -> list[float]:
    """Facturación de cada 'YYYY-MM' de ``months``."""
    totals = df.groupby(_months(df))["Facturado USD"].sum()
    return [round(float(totals.get(m, 0.0)), 2) for m in months]


def sale_months(df: pd.DataFrame) -> list[str]:
    """Meses con ventas, del más nuevo al más viejo."""
    return sorted(set(_months(df).dropna()), reverse=True)


def suggestions(values: pd.Series) -> list[str]:
    """Nombres ya cargados para el formulario, del más usado al menos usado y
    sin repetir los que sólo difieren en tildes o mayúsculas."""
    return [v for v in unify_spelling(values).value_counts().index if v]


def stats(df: pd.DataFrame) -> dict:
    """KPI de un conjunto de filas. ``ventas`` cuenta ventas, no filas; sin
    ventas, ``ticket`` y ``producto`` quedan en ``None``."""
    total = round(float(df["Facturado USD"].sum()), 2)
    n = int(df["ID venta"].nunique())
    top = by_product(df)
    return {
        "facturacion": total,
        "ventas": n,
        "ticket": total / n if n else None,
        "producto": str(top.index[0]) if n else None,
        "producto_total": round(float(top.iloc[0]), 2) if n else 0.0,
    }


def with_previous_query(df: pd.DataFrame, bot: pd.DataFrame) -> pd.Series:
    """Por fila: si hubo una consulta al bot desde el mismo teléfono en la
    fecha de la venta o antes. No reclasifica la consulta."""
    queries = bot[bot["_phone_sig"].astype(str) != ""]
    first = pd.to_datetime(queries["_dt"], errors="coerce").groupby(queries["_phone_sig"]).min()
    # reindex y no map: con todos los teléfonos sin consulta, map falla con fechas
    query = pd.Series(pd.DatetimeIndex(first.reindex(df["_phone_sig"])), index=df.index)
    return query.dt.normalize() <= df["_dt"]


# ---------------------------------------------------------------------------
# Salida
# ---------------------------------------------------------------------------
def csv_table(df: pd.DataFrame) -> pd.DataFrame:
    """Tabla del CSV: una fila por producto, por fecha, con ``CSV_COLUMNS``."""
    out = df.sort_values("_dt", kind="stable").rename(columns={"Facturado USD": "Facturado"})
    return out[CSV_COLUMNS].reset_index(drop=True)
