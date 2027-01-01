"""Lectura del texto de los reportes del bot (formato desde diciembre de 2026).

Cada fila de la planilla trae fecha, número, estado, nombre y un texto con todo
lo demás: el relato de la consulta, campos "*Sector:* Máquinas", campos
"Columna: Maquinas" (calificación automática del bot) y el recorrido. El bot
actualiza la misma fila mientras avanza la conversación.

Módulo puro: sin Sheets ni Streamlit.
"""

from __future__ import annotations

import re
import unicodedata

import pandas as pd

# Posiciones de la planilla del bot. En el formato nuevo, el estado, el nombre
# y el texto ocupan "area_interes", "nombre" y "resumen_1".
SOURCE_COLUMNS = [
    "fecha_hora",
    "wa_link",
    "tipo_contacto",
    "tipo_contacto_dup",
    "area_interes",
    "nombre",
    "resumen_1",
    "resumen_2",
    "resumen_3",
    "resumen_4",
]
TEXT_COLUMN = "resumen_1"

# Calificación automática del bot ("Columna"), normalizada
COL_NUEVOS = "nuevos"
COL_MAQUINAS = "maquinas"
COL_REPUESTOS = "repuestos"
COL_TECNICA = "tecnica"
COL_SIN_RESPUESTA = "sin respuesta"
COL_CERRADOS = "cerrados"
KNOWN_COLUMNS = {
    COL_NUEVOS,
    COL_MAQUINAS,
    COL_REPUESTOS,
    COL_TECNICA,
    COL_SIN_RESPUESTA,
    COL_CERRADOS,
}
# Área de interés según la columna, cuando el reporte no trae sector
COLUMN_AREA = {
    COL_MAQUINAS: "Máquinas",
    COL_REPUESTOS: "Repuestos",
    COL_TECNICA: "Servicio técnico",
}

SECTOR_LABORAL = "busqueda laboral"
SECTOR_NO_CORRESPONDE = "no corresponde"

# Datos del detalle en Clasificación manual: {columna del DataFrame: etiqueta}
DETAIL_FIELDS = {
    "det_titulo": "Título",
    "det_empresa": "Empresa",
    "det_maquina": "Máquina o repuesto",
    "det_marca": "Marca o modelo",
    "det_servicio": "Tipo de servicio",
    "det_pedido": "Falla o pedido",
    "det_respuestas": "Respuestas técnicas",
    "det_zona": "Zona indicada",
    "det_observaciones": "Observaciones",
}

# Campo del reporte (sin tildes, en minúsculas) -> clave de ``parse``. Con None
# se reconoce el campo (corta al anterior) pero no se usa.
_FIELDS = {
    "sector": "sector",
    "nombre y apellido": "nombre",
    "empresa": "det_empresa",
    "maquina o repuesto": "det_maquina",
    "marca o modelo": "det_marca",
    "tipo de servicio": "det_servicio",
    "falla o pedido": "det_pedido",
    "respuestas tecnicas": "det_respuestas",
    "foto o video": None,
    "zona": "det_zona",
    "observaciones": "det_observaciones",
    "columna": "columna",
    "tarea pendiente": None,
    "le hablaron": None,
    "mensajes del cliente": None,
    "titulo": "det_titulo",
    "prioridad": None,
    "producto": None,
    "cerrado": None,
    "recorrido": "recorrido",
    "telefono": None,
    "chat del usuario": None,
}
_KEYS = ("sector", "columna", "nombre", "recorrido", *DETAIL_FIELDS)

_FIELD_LINE = re.compile(r"^[^\w\n]*([^\W\d_][^\n:*]{2,30}):\*?[ \t]*(.*)$")
_MARKER = re.compile(r"^[^\w\n]*(?:Columna|Sector):", re.M | re.I)
_LABORAL = re.compile(
    r"curricul|\bcv\b|recursos humanos|\bempleo\b|(?:busqueda|consulta|propuesta) laboral"
)


def normalize(text: str) -> str:
    """Minúsculas, sin tildes ni espacios de más (para comparar)."""
    flat = unicodedata.normalize("NFD", str(text or ""))
    flat = "".join(c for c in flat if not unicodedata.combining(c))
    return " ".join(flat.lower().split())


def is_report(text: str) -> bool:
    """El texto es de un reporte con el formato nuevo."""
    return bool(_MARKER.search(str(text or "")))


def _canonical_column(value: str) -> str:
    """ "Serv. Tecnico" / "Asist. técnica" -> COL_TECNICA; el resto, normalizado."""
    flat = normalize(value)
    return COL_TECNICA if "tecnic" in flat else flat


def parse(text: str) -> dict[str, str] | None:
    """Campos del reporte, o None si no tiene el formato nuevo.

    Un campo ausente, vacío o con "-" queda en "". ``sector`` y ``columna``
    vienen normalizados para comparar; ``sector_texto`` es el sector tal como
    lo escribió el bot."""
    if not is_report(text):
        return None
    fields: dict[str, list[str]] = {k: [] for k in _KEYS}
    story: list[str] = []
    current: list[str] | None = story
    for line in str(text).splitlines():
        m = _FIELD_LINE.match(line)
        name = normalize(m.group(1)) if m else ""
        if name in _FIELDS:
            key = _FIELDS[name]
            current = fields[key] if key else None
            line = m.group(2)
        if current is not None and line.strip():
            current.append(line.strip())
    out = {k: "\n".join(v) for k, v in fields.items()}
    out = {k: "" if v == "-" else v for k, v in out.items()}
    out["relato"] = "\n".join(story)
    out["sector_texto"] = out["sector"]
    out["sector"] = normalize(out["sector"])
    out["columna"] = _canonical_column(out["columna"])
    return out


def summary(report: dict[str, str]) -> str:
    """Resumen legible: título, relato y recorrido."""
    route = f"Recorrido:\n{report['recorrido']}" if report["recorrido"] else ""
    return "\n\n".join(x for x in (report["det_titulo"], report["relato"], route) if x)


def is_job_title(title: str) -> bool:
    """El título habla de un currículum o una búsqueda laboral."""
    return bool(_LABORAL.search(normalize(title)))


def normalize_layout(raw: pd.DataFrame) -> pd.DataFrame:
    """Lleva la planilla a las posiciones de ``SOURCE_COLUMNS``.

    El formato nuevo no usa las dos columnas del tipo de contacto: si se borran
    de la planilla, lo que sigue se corre a la izquierda. El lugar del texto se
    busca por su contenido y los huecos se completan vacíos."""
    if raw.empty:
        return raw
    hits = [int(raw.iloc[:, i].map(is_report).sum()) for i in range(raw.shape[1])]
    missing = SOURCE_COLUMNS.index(TEXT_COLUMN) - hits.index(max(hits)) if any(hits) else 0
    if missing <= 0:
        return raw
    out = raw.copy()
    out.columns = range(out.shape[1])
    for i in range(missing):
        out.insert(2, f"hueco_{i}", "")
    extra = [f"extra_{i}" for i in range(out.shape[1] - len(SOURCE_COLUMNS))]
    out.columns = [*SOURCE_COLUMNS, *extra][: out.shape[1]]
    return out
