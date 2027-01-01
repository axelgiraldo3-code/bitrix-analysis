"""Reportes del bot con el formato nuevo: lectura del texto, limpieza, reglas
automáticas y guardado. Todos los datos son inventados."""

import pandas as pd
import pytest

from utils import bot_report, cache, sheets

_PHONE = "5493510000001"


def report(sector="Máquinas", columna="Maquinas", titulo="Consulta por torno", **fields) -> str:
    """Texto de un reporte. ``sector=None``: sin el bloque con asteriscos."""
    f = {"nombre": "Ana Prueba", "maquina": "Torno paralelo", "zona": "-", **fields}
    block = (
        f"""Ana consultó por un torno. Pidió precio.

*Sector:* {sector}
*Nombre y apellido:* {f["nombre"]}
*Empresa:* -
*Máquina o repuesto:* {f["maquina"]}
*Respuestas técnicas:* Distancia: 1500 mm; uso: taller
*Foto o video:* No
*Zona:* {f["zona"]}
*Observaciones:* -

"""
        if sector is not None
        else ""
    )
    return f"""{block}Columna: {columna}
Tarea pendiente: No
Mensajes del cliente: 9, el último el 29/12/2026 16:13
Título: {titulo}
Prioridad: Media
Producto: Anuncio de tornos 🔧 Contanos: armamos tu proyecto

Recorrido:
29/12/2026 16:10 · Escribió por primera vez y entró en Nuevos.
29/12/2026 16:28 · El asistente lo pasó de Nuevos a {columna}.

📞 *Teléfono:* +{_PHONE}
🔗 *Chat del usuario:* https://wa.me/{_PHONE}
"""


def source(*rows) -> pd.DataFrame:
    """Planilla del bot con (fecha, número, estado, nombre, texto) por fila."""
    data = [[d, n, "", "", e, nom, t, "", "", ""] for d, n, e, nom, t in rows]
    return pd.DataFrame(data, columns=bot_report.SOURCE_COLUMNS)


def one(text: str, estado: str = "", nombre: str = "Perfil", phone: str = _PHONE) -> pd.DataFrame:
    return source(("2026-12-29 16:10", phone, estado, nombre, text))


def classify(raw: pd.DataFrame, bitrix: set[str] | None = None) -> pd.DataFrame:
    return cache.apply_auto_rules(cache.unify_recent(cache.clean_source(raw)), bitrix or set())


# --- Lectura del texto ----------------------------------------------------------
def test_parse():
    r = bot_report.parse(report())
    assert r["sector"] == "maquinas" and r["sector_texto"] == "Máquinas"
    assert r["columna"] == bot_report.COL_MAQUINAS
    assert r["nombre"] == "Ana Prueba" and r["det_maquina"] == "Torno paralelo"
    assert r["det_respuestas"] == "Distancia: 1500 mm; uso: taller"
    assert r["det_empresa"] == r["det_zona"] == r["det_servicio"] == ""
    assert r["relato"] == "Ana consultó por un torno. Pidió precio."
    assert len(r["recorrido"].splitlines()) == 2


def test_parse_without_asterisks_accents_or_case():
    r = bot_report.parse("SECTOR: Repuestos\nMaquina o Repuesto: Turcite\ncolumna: REPUESTOS")
    assert r["sector"] == "repuestos" and r["columna"] == bot_report.COL_REPUESTOS
    assert r["det_maquina"] == "Turcite"


@pytest.mark.parametrize("value", ["Serv. Tecnico", "Asist. tecnica", "Asistencia técnica"])
def test_technical_column_names(value):
    assert bot_report.parse(f"Columna: {value}")["columna"] == bot_report.COL_TECNICA


@pytest.mark.parametrize("text", ["", "-", None, "Busca un torno. Marca: Travis"])
def test_other_texts_are_not_reports(text):
    assert bot_report.parse(text) is None


def test_summary_has_no_contact_data():
    s = bot_report.summary(bot_report.parse(report()))
    assert s.startswith("Consulta por torno\n\nAna consultó") and "Recorrido:" in s
    assert "wa.me" not in s and _PHONE not in s and "Producto" not in s


# --- Planilla ---------------------------------------------------------------------
def test_layout_with_and_without_the_old_columns():
    old = ["2026-10-01 10:00:00", f"https://wa.me/{_PHONE}", "SI", "SI", "Repuestos", "Luis", "R"]
    raw = pd.concat(
        [pd.DataFrame([[*old, "", "", ""]], columns=bot_report.SOURCE_COLUMNS), one(report())],
        ignore_index=True,
    )
    short = raw.drop(columns=["tipo_contacto", "tipo_contacto_dup"])
    short.columns = bot_report.SOURCE_COLUMNS[: short.shape[1]]
    full, moved = cache.clean_source(raw), cache.clean_source(short)
    cols = [c for c in full.columns if c != "Tipo de contacto"]
    pd.testing.assert_frame_equal(full[cols], moved[cols])
    assert full["Area de interes"].tolist() == ["Repuestos", "Máquinas"]
    assert full["Nombre"].tolist() == ["Luis", "Ana Prueba"]


def test_previous_formats_are_untouched():
    raw = one("Busca un torno", estado="Repuestos", nombre="Luis")
    row = cache.clean_source(raw).iloc[0]
    assert (row["Area de interes"], row["Nombre"]) == ("Repuestos", "Luis")
    assert row["Resumen general"] == "Busca un torno"
    assert row["_columna"] == row["_sector"] == row["det_maquina"] == ""


@pytest.mark.parametrize(
    "sector, columna, estado, area",
    [
        ("Máquinas", "Cerrados", "No calificado", "Máquinas"),
        ("-", "Repuestos", "", "Repuestos"),
        (None, "Serv. Tecnico", "", "Servicio técnico"),
        ("-", "Nuevos", "Repuestos", "Repuestos"),
        ("-", "Cerrados", "No calificado", ""),
    ],
)
def test_area(sector, columna, estado, area):
    df = cache.clean_source(one(report(sector, columna), estado=estado))
    assert df.iloc[0]["Area de interes"] == area


def test_name_falls_back_to_the_sheet():
    assert cache.clean_source(one(report(nombre="-"))).iloc[0]["Nombre"] == "Perfil"


# --- Reglas automáticas -------------------------------------------------------------
@pytest.mark.parametrize(
    "sector, columna, titulo, expected",
    [
        ("Repuestos", "Repuestos", "Turcite", cache.SIN_CLASIFICAR),
        ("-", "Sin respuesta", "Consulta sin iniciar", cache.SIN_RESPUESTAS),
        ("Máquinas", "Sin respuesta", "Consulta por torno", cache.SIN_CLASIFICAR),
        ("-", "Cerrados", "Proveedor ofrece servicios", cache.SIN_INTERES),
        (None, "Cerrados", "Saludo", cache.SIN_INTERES),
        ("Máquinas", "Cerrados", "Consulta por torno", cache.SIN_CLASIFICAR),
        ("-", "Cerrados", "Consulta para presentar currículum", cache.DERIVADO_RRHH),
        ("-", "Cerrados", "CV de Ana Prueba", cache.DERIVADO_RRHH),
        ("Búsqueda laboral", "Cerrados", "Consulta", cache.DERIVADO_RRHH),
        (None, "Serv. Tecnico", "", cache.DERIVADO_TECNICA),
        ("Máquinas", "Maquinas", "Consulta por torno", cache.SIN_CLASIFICAR),
        ("-", "Nuevos", "Consulta pendiente", cache.SIN_CLASIFICAR),
    ],
)
def test_bot_rules(sector, columna, titulo, expected):
    row = classify(one(report(sector, columna, titulo))).iloc[0]
    assert row["Clasificacion interna"] == expected
    assert row["_clase_bot"] == ("" if expected == cache.SIN_CLASIFICAR else expected)


def test_bot_rules_priority():
    sig = {"3510000001"}
    closed = classify(one(report("-", "Cerrados")), sig).iloc[0]
    assert (closed["Clasificacion interna"], closed["_clase_bot"]) == (cache.DERIVADO_BITRIX, "")
    technical = classify(one(report("-", "Serv. Tecnico")), sig).iloc[0]
    assert technical["Clasificacion interna"] == cache.DERIVADO_TECNICA
    foreign = classify(one(report("-", "Sin respuesta"), phone="34600000001")).iloc[0]
    assert (foreign["Clasificacion interna"], foreign["_clase_bot"]) == (cache.SIN_INTERES, "")


def test_unify_keeps_data_the_last_report_lacks():
    raw = source(
        ("2026-12-10 10:00", _PHONE, "", "", report("Máquinas", "Maquinas", zona="Rosario")),
        ("2026-12-20 10:00", _PHONE, "", "", report(None, "Cerrados", "")),
    )
    df = classify(raw)
    assert len(df) == 1
    row = df.iloc[0]
    assert (row["_sector"], row["_columna"]) == ("maquinas", bot_report.COL_CERRADOS)
    assert row["Area de interes"] == "Máquinas" and row["det_zona"] == "Rosario"
    assert row["Clasificacion interna"] == cache.SIN_CLASIFICAR  # dijo qué necesitaba
    assert "[previos]" in row["Resumen general"]


# --- Guardado -------------------------------------------------------------------------
@pytest.fixture
def saved(monkeypatch):
    """Filas que ``sheets`` mandaría a la planilla, que empieza vacía."""
    out: list[list[str]] = []
    empty = pd.DataFrame(columns=sheets.BOT_HEADERS)
    monkeypatch.setattr(sheets, "_read_month_fresh", lambda ym, kind: (None, empty))
    monkeypatch.setattr(
        sheets,
        "_apply_row_changes",
        lambda ym, ws, updates, appends, drops=(): out.extend([*updates.values(), *appends]),
    )
    return out


def test_bot_class_is_not_saved(saved):
    """El contacto puede contestar después: lo que dice el bot se recalcula."""
    sheets.sync_month_bot("2026-12", classify(one(report("-", "Sin respuesta"))))
    assert [r[-1] for r in saved] == [""]


def test_other_automatic_classes_are_saved(saved):
    sheets.sync_month_bot("2026-12", classify(one(report("-", "Cerrados")), {"3510000001"}))
    assert [r[-1] for r in saved] == [cache.DERIVADO_BITRIX]


def test_manual_class_is_saved_even_if_it_matches_the_bot(saved):
    row = classify(one(report("-", "Sin respuesta"))).iloc[0].to_dict()
    sheets.batch_upsert_bot_rows("2026-12", [row])
    assert [r[-1] for r in saved] == [cache.SIN_RESPUESTAS]
