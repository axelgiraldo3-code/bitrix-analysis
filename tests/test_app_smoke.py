"""Prueba de humo: cada página abre sin excepciones con datos sintéticos.

Las lecturas y escrituras de Google Sheets (bot, pestañas de Bitrix e índice
de teléfonos) se reemplazan por datos falsos en memoria (sin red ni datos
reales). No revisa el aspecto visual:
sólo detecta errores de ejecución antes de abrir la app.
"""

import json
import re
from datetime import datetime, timedelta

import pandas as pd
import pytest
from fake_book import FakeBook
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Selectbox, WidgetState
from streamlit.util import calc_hash
from test_bitrix import _csv as export_csv
from test_bot_report import report

from utils import data, pending, periods, repuestos, sheets

_NOW = datetime.now()
_YM = _NOW.strftime("%Y-%m")

_BOT_ROWS = [
    # fecha_hora, wa_link, tipo, tipo_dup, área, nombre, resúmenes
    (
        _NOW.replace(day=2, hour=10),
        "5493416868753",
        "SI_RESUMEN",
        "Máquinas",
        "Ana Pérez",
        "Busca torno CNC",
    ),
    (
        _NOW.replace(day=3, hour=15),
        "5491145678901",
        "SI_RESUMEN",
        "Repuestos",
        "-",
        "Turcite para guías",
    ),
    (
        _NOW.replace(day=4, hour=22),
        "5493514567890",
        "SI_RESUMEN_G2",
        "Servicio Técnico",
        "Luis",
        "Falla en husillo",
    ),
    (_NOW.replace(day=5, hour=8), "34612345678", "SI_RESUMEN", "", "John", "Ofrece servicios"),
    (
        _NOW.replace(day=1, hour=9) - timedelta(days=3),
        "5492614567890",
        "SI_RESUMEN",
        "Máquinas",
        "Carla",
        "Plegadora",
    ),
]

_DEALS = pd.DataFrame(
    [
        (
            "1",
            "Torno CNC Travis",
            "Pendiente de cotizar",
            "",
            "Ana Pérez",
            "+54 9 341 686-8753",
            "WhatsApp",
            "",
            "Anuncio de Instagram, campaña tornos CNC",
        ),
        (
            "2",
            "Centro de mecanizado VMC",
            "Cotizado aguardando devolución",
            "Pendiente de cotizar",
            "Pedro",
            "+54 9 11 4567-8902",
            "Sitio Web",
            "",
            "",
        ),
        (
            "3",
            "Plegadora hidráulica",
            "Cerrado Perdido",
            "Cotizado aguardando devolución",
            "Carla",
            "+54 9 261 456-7890",
            "RRSS",
            "Precio alto",
            "Anuncio de Facebook, campaña plegadoras",
        ),
        (
            "4",
            "Cortadora láser de chapa",
            "Cerrado Ganado",
            "En negociación",
            "Marta",
            "+54 9 351 111-2222",
            "Correo",
            "",
            "Anuncio de Instagram, campaña cortadora láser",
        ),
    ],
    columns=[
        "ID negocio",
        "Nombre negocio",
        "Etapa",
        "Etapa anterior",
        "Cliente",
        "Telefono",
        "Fuente",
        "Motivo de baja",
        "Origen",
    ],
)


def _bot_raw() -> pd.DataFrame:
    rows = [
        [
            dt.strftime("%Y-%m-%d %H:%M:%S"),
            f"https://wa.me/{num}",
            tipo,
            tipo,
            area,
            nombre,
            resumen,
            "",
            "",
            "",
        ]
        for dt, num, tipo, area, nombre, resumen in _BOT_ROWS
    ]
    return pd.DataFrame(
        rows,
        columns=[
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
        ],
    )


def _bitrix_month(ym: str) -> pd.DataFrame:
    df = _DEALS.copy()
    created = datetime.strptime(f"{ym}-02", "%Y-%m-%d").strftime("%d-%m-%y")
    moved = datetime.strptime(f"{ym}-10", "%Y-%m-%d").strftime("%d-%m-%y")
    df["ID negocio"] = ym + "-" + df["ID negocio"]
    df["Fecha creacion"], df["Fecha movimiento"] = created, moved
    df["Nuevo"], df["Tipo maquinaria"], df["Compania"] = "", "", ""
    df["Responsable"] = ["Asesor 1", "Asesor 1", "Asesor 2", ""]
    return df[sheets.BITRIX_HEADERS]


def _month_tab(ym: str, kind: str) -> pd.DataFrame:
    if kind == "Bitrix":
        return _bitrix_month(ym)
    return pd.DataFrame(columns=sheets.BOT_HEADERS)


@pytest.fixture
def fake_io(monkeypatch, tmp_path):
    monkeypatch.setattr(pending, "PENDING_FILE", tmp_path / "pending_changes.json")
    monkeypatch.setattr(sheets, "read_source_bot_reports", _bot_raw)
    monkeypatch.setattr(sheets, "read_month_dataframe", _month_tab)
    monkeypatch.setattr(
        sheets, "read_months_batch", lambda yms, kind: {ym: _month_tab(ym, kind) for ym in yms}
    )
    monkeypatch.setattr(sheets, "get_last_bitrix_import", lambda: datetime.now())
    monkeypatch.setattr(sheets, "read_all_bitrix", lambda: _bitrix_month(_YM))
    index = _bitrix_month(_YM)
    index["_phone_sig"] = index["Telefono"].str.replace(r"\D", "", regex=True).str[-10:]
    index["Negocio"] = index["Nombre negocio"]
    monkeypatch.setattr(
        sheets, "read_phone_index", lambda: (index[sheets.PHONE_INDEX_HEADERS], datetime.now())
    )
    monkeypatch.setattr(sheets, "load_ignored_phones", lambda: set())
    monkeypatch.setattr(sheets, "read_parts_sales", lambda: (repuestos.empty_sales(), []))
    for name in (
        "sync_month_bot",
        "write_month_dataframe",
        "write_bitrix_months",
        "set_last_bitrix_import",
        "write_phone_index",
        "append_stage_changes",
        "batch_upsert_bot_rows",
        "save_parts_sale",
        "delete_parts_sale",
    ):
        monkeypatch.setattr(sheets, name, lambda *a, **k: None)


@pytest.mark.parametrize(
    "url_path",
    ["dashboard", "reporte", "negocios", "repuestos", "clasificacion", "analisis", "ayuda"],
)
def test_page_runs(fake_io, url_path):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    at._page_hash = calc_hash(url_path)  # páginas de st.navigation con función, no archivo
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not [w.value for w in at.warning if "prueba de humo" in w.value]


def test_import_dialog_opens(fake_io):
    """El botón "Importar export de Bitrix" abre el diálogo sin errores."""
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    next(b for b in at.button if b.label == "Importar export de Bitrix").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.get("file_uploader")


@pytest.fixture
def bitrix_tabs(fake_io, monkeypatch):
    """Lo importado en la planilla, en memoria: {mes: negocios}. Empieza con el
    negocio 80, que también está en el archivo, y el 55, que no."""
    old = pd.DataFrame(
        [["80", "Láser", "Pendiente de cotizar"], ["55", "Torno", "Cerrado Ganado"]],
        columns=["ID negocio", "Nombre negocio", "Etapa"],
    )
    tabs = {"2026-09": old.reindex(columns=sheets.BITRIX_HEADERS, fill_value="")}

    def write(new):
        tabs.clear()
        tabs.update(new)
        return sorted(new)

    monkeypatch.setattr(sheets, "write_bitrix_months", write)
    monkeypatch.setattr(
        sheets,
        "read_all_bitrix",
        lambda: pd.concat(tabs.values()).drop_duplicates("ID negocio", keep="last"),
    )
    data.imported_deals.clear()
    yield tabs
    data.imported_deals.clear()


def _upload(raw: bytes) -> AppTest:
    at = AppTest.from_file("../app.py", default_timeout=30).run()
    at.button(key="bitrix_import_open").click().run()
    at.get("file_uploader")[0].set_value(("export.csv", raw, "text/csv")).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _counts(at: AppTest) -> list[str]:
    values = {m.label: m.value for m in at.metric}
    return [values[k] for k in ("Antes", "Después", "Nuevos", "Faltan")]


def test_import_compares_confirms_and_verifies(bitrix_tabs):
    at = _upload(export_csv())
    assert _counts(at) == ["2", "4", "3", "1"]
    run = at.button(key="bitrix_import_run")
    assert run.disabled and any("Falta 1 negocio" in w.value for w in at.warning)
    at.checkbox(key="bitrix_import_ok").check().run()
    at.button(key="bitrix_import_run").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("tiene los 4 negocios" in s.value for s in at.success)
    assert _counts(at) == ["2", "4", "3", "1"]  # el antes y después sigue a la vista
    at.button(key="bitrix_import_done").click().run()
    assert not at.success and not at.get("file_uploader")


def test_import_reports_what_was_not_saved(bitrix_tabs, monkeypatch):
    """Si la planilla no quedó como el archivo, lo dice."""
    monkeypatch.setattr(sheets, "write_bitrix_months", lambda new: sorted(new))
    at = _upload(export_csv())
    at.checkbox(key="bitrix_import_ok").check().run()
    at.button(key="bitrix_import_run").click().run()
    assert any("no quedó igual" in e.value for e in at.error) and not at.success


def test_import_without_previous_read_asks_to_confirm(bitrix_tabs, monkeypatch):
    def boom():
        raise ConnectionError("corte de red")

    monkeypatch.setattr(sheets, "read_all_bitrix", boom)
    at = _upload(export_csv())
    assert at.button(key="bitrix_import_run").disabled
    at.checkbox(key="bitrix_import_blind").check().run()
    at.button(key="bitrix_import_run").click().run()
    assert any("no se pudo volver a leer" in w.value for w in at.warning)


def test_import_saves_stage_history_first(bitrix_tabs, monkeypatch):
    """El historial se guarda antes de pisar las etapas y, si falla, avisa sin
    frenar la importación."""
    seen = []

    def boom(changes):
        seen.append((changes["ID negocio"].tolist(), sorted(bitrix_tabs)))
        raise ConnectionError("corte de red")

    monkeypatch.setattr(sheets, "append_stage_changes", boom)
    at = _upload(export_csv())
    at.checkbox(key="bitrix_import_ok").check().run()
    at.button(key="bitrix_import_run").click().run()
    assert seen == [(["80"], ["2026-09"])]  # la planilla todavía tenía lo anterior
    assert any("historial de cambios" in w.value for w in at.warning)
    assert any("tiene los 4 negocios" in s.value for s in at.success)


def _open(url_path: str) -> AppTest:
    at = AppTest.from_file("../app.py", default_timeout=30).run()
    at._page_hash = calc_hash(url_path)
    return at.run()


def test_open_portfolio(fake_io):
    data.imported_deals.clear()
    at = _open("negocios")
    assert not at.exception, [e.value for e in at.exception]
    assert any("2 negocios sin cerrar" in c.value for c in at.caption)
    data.imported_deals.clear()


@pytest.mark.parametrize("url_path", ["negocios", "analisis"])
def test_portfolio_read_failure_keeps_the_page(fake_io, monkeypatch, url_path):
    def boom():
        raise ConnectionError("corte de red")

    data.imported_deals.clear()
    monkeypatch.setattr(sheets, "read_all_bitrix", boom)
    at = _open(url_path)
    assert not at.exception, [e.value for e in at.exception]
    assert any("No se pudieron leer los negocios" in w.value for w in at.warning)


@pytest.mark.parametrize("url_path", ["dashboard", "reporte", "negocios", "repuestos", "analisis"])
@pytest.mark.parametrize("kind", ["Trimestre", "Año", "Rango personalizado"])
def test_page_runs_with_period(fake_io, url_path, kind):
    """Las páginas con filtro de período abren con períodos de varios meses
    (elegido en el Dashboard, la página de inicio, y conservado al cambiar)."""
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    at.session_state["periodo_tipo"] = kind
    start = _NOW.date()
    if kind == "Rango personalizado":
        start = (_NOW - timedelta(days=40)).date()
        at.session_state["periodo_desde"] = start
        at.session_state["periodo_hasta"] = _NOW.date()
    at.run()
    at._page_hash = calc_hash(url_path)
    # En AppTest la primera ejecución tras cambiar de página usa los valores
    # por defecto de los widgets; la segunda, los conservados (igual con "mes")
    at.run()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not [w.value for w in at.warning if "prueba de humo" in w.value]
    label = {
        "Trimestre": f"T{periods.current_quarter(_NOW)} {_NOW.year}",
        "Año": str(_NOW.year),
        "Rango personalizado": periods.period_label(start, _NOW.date(), kind),
    }[kind]
    pattern = rf"· {re.escape(label)}( comparado|</div>)"
    assert any(re.search(pattern, m.value) for m in at.markdown), label


def test_period_kept_between_pages(fake_io):
    """El período elegido en una página es el mismo en las demás."""
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    at._page_hash = calc_hash("reporte")
    at.session_state["periodo_tipo"] = "Semestre"
    at.run()
    sem = f"S{1 if _NOW.month <= 6 else 2} {_NOW.year}"
    for url_path in ("negocios", "repuestos", "analisis", "dashboard"):
        at._page_hash = calc_hash(url_path)
        at.run()
        at.run()  # ver test_page_runs_with_period
        assert not at.exception, [e.value for e in at.exception]
        assert at.selectbox(key="periodo_tipo").value == "Semestre"
        assert any(f"· {sem}" in m.value for m in at.markdown), url_path


@pytest.mark.parametrize(
    "url_path, key", [("reporte", "zonas_consultas"), ("negocios", "zonas_negocios")]
)
def test_province_detail(fake_io, url_path, key):
    """Con una provincia elegida (clic en el mapa) la tarjeta pasa a sus
    localidades, y "Todas las provincias" vuelve al mapa nacional."""
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    at._page_hash = calc_hash(url_path)
    at.session_state[f"prov_{key}"] = "Santa Fe"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Santa Fe" in m.value for m in at.markdown)
    back = at.button(key=f"allprov_{key}")
    back.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert f"prov_{key}" not in at.session_state


@pytest.mark.parametrize("text, shown", [(report(), True), ("Busca un torno", False)])
def test_classification_detail(fake_io, monkeypatch, text, shown):
    """Los datos del reporte aparecen en el detalle sólo con el formato nuevo."""
    raw = _bot_raw().iloc[:1].copy()
    raw["resumen_1"] = text
    monkeypatch.setattr(sheets, "read_source_bot_reports", lambda: raw)
    data.load_bot.clear()
    at = _open("clasificacion")
    _pick(at, 0)
    assert not at.exception, [e.value for e in at.exception]
    assert at.text_area[0].value
    tables = [t.value for t in at.table]
    assert bool(tables) == shown
    if shown:
        assert "Torno paralelo" in tables[0]["Valor"].tolist()
    data.load_bot.clear()


def _picker_key(at) -> str:
    return next(k for k in at.session_state._state.filtered_state if str(k).startswith("picker_"))


def _pick(at, row: int, key: str = "") -> None:
    """Elige una fila en la tabla de Clasificación manual."""
    at.session_state[key or _picker_key(at)] = {
        "selection": {"rows": [row], "columns": [], "cells": []}
    }
    at.run()


def test_classification_picker_changes_with_the_rows(fake_io, monkeypatch):
    """Otras filas (otro mes, un reporte nuevo) son otra tabla: no queda elegido
    el contacto que ocupa la misma posición."""
    at = _open("clasificacion")
    before = _picker_key(at)
    _pick(at, 99)
    assert not at.exception and not at.text_area  # fuera de rango: nada elegido
    _pick(at, 0)
    assert at.text_area
    monkeypatch.setattr(sheets, "read_source_bot_reports", lambda: _bot_raw().iloc[1:])
    data.load_bot.clear()
    at.run()
    assert not at.exception and not at.text_area and _picker_key(at) != before
    data.load_bot.clear()


def test_classification_queue_and_unqueue(fake_io, monkeypatch):
    """Quitar de la cola devuelve el desplegable a la clasificación anterior; un
    "|" en el nombre no desarma la tabla del detalle."""
    raw = _bot_raw().iloc[:1].copy()
    raw["wa_link"], raw["nombre"] = "https://wa.me/5493420000001", "Juan | Ventas"
    monkeypatch.setattr(sheets, "read_source_bot_reports", lambda: raw)
    data.load_bot.clear()
    at = _open("clasificacion")
    _pick(at, 0)
    assert any("Juan \\| Ventas" in m.value for m in at.markdown)

    def box():
        return next(s for s in at.selectbox if s.label == "Clasificación interna")

    before = box().value
    box().set_value("NECESIDAD INCOMPATIBLE").run()
    next(b for b in at.button if b.label == "Guardar").click().run()
    assert len(pending._read_disk()) == 1 and box().value == "NECESIDAD INCOMPATIBLE"
    next(b for b in at.button if b.label == "Quitar de la cola").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert len(pending._read_disk()) == 0 and box().value == before
    data.load_bot.clear()


@pytest.mark.parametrize("button, left", [("Mantener en cola", 1), ("Descartar todo", 0)])
def test_recovered_queue_notice(fake_io, button, left):
    """El aviso sigue hasta elegir, y cada botón hace lo que dice."""
    item = {"Fecha": "03-12-26", "Nombre": "Z", "Clasificacion interna": "SIN INTERES"}
    pending.PENDING_FILE.write_text(json.dumps({"123": item}), encoding="utf-8")
    at = AppTest.from_file("../app.py", default_timeout=30).run()
    at.run()
    next(b for b in at.button if b.label == button).click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert len(pending._read_disk()) == left
    assert not [b for b in at.button if b.label == button]


@pytest.mark.parametrize("url_path", ["reporte", "negocios", "clasificacion", "analisis"])
def test_pages_survive_a_network_cut(fake_io, monkeypatch, url_path):
    """Si se corta la lectura de Bitrix, la página abre con un aviso."""

    def boom(*a, **k):
        raise ConnectionError("corte de red")

    for name in ("read_month_dataframe", "read_months_batch", "get_last_bitrix_import"):
        monkeypatch.setattr(sheets, name, boom)
    at = _open(url_path)
    assert any("corte de red" in w.value for w in at.warning)
    assert not any("No hay negocios" in i.value for i in at.info)


# --- Dashboard ------------------------------------------------------------------
def _open(url_path: str | None = None, kind: str = "Mes") -> AppTest:
    """App abierta en una página (la de inicio si es None) con un período."""
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    if kind != "Mes":
        at.session_state["periodo_tipo"] = kind
        if kind == "Rango personalizado":
            at.session_state["periodo_desde"] = (_NOW - timedelta(days=40)).date()
            at.session_state["periodo_hasta"] = _NOW.date()
        at.run()
    if url_path:
        at._page_hash = calc_hash(url_path)
        at.run()
        at.run()  # ver test_page_runs_with_period
    assert not at.exception, [e.value for e in at.exception]
    return at


def _metrics(at: AppTest) -> dict[str, tuple[str, str]]:
    return {m.label: (m.value, m.delta) for m in at.metric}


def test_dashboard_is_the_home_page(fake_io):
    at = _open()
    assert any("ct-compact" in m.value and "Dashboard" in m.value for m in at.markdown)
    assert [m.label for m in at.metric] == [
        "Consultas",
        "Sin interés real",
        "Negocios",
        "En curso",
        "Cerrados",
        "Ganados",
    ]


@pytest.mark.parametrize("kind", ["Mes", "Trimestre", "Año", "Rango personalizado"])
def test_dashboard_kpis_match_other_pages(fake_io, kind):
    dash = _metrics(_open("dashboard", kind))
    bot, deals = _metrics(_open("reporte", kind)), _metrics(_open("negocios", kind))
    total = next(v for k, v in bot.items() if k.startswith("Consultas del"))
    assert dash == {
        "Consultas": total,
        "Sin interés real": bot["Sin interés real"],
        "Negocios": deals["Negocios del período"],
        "En curso": deals["En curso"],
        "Cerrados": deals["Negocios cerrados"],
        "Ganados": deals["Ganados"],
    }


def test_dashboard_without_bitrix(fake_io, monkeypatch):
    """Sin negocios importados sólo quedan sin datos los bloques de Bitrix."""
    empty = pd.DataFrame(columns=sheets.BITRIX_HEADERS)
    tab = lambda ym, kind: empty if kind == "Bitrix" else _month_tab(ym, kind)  # noqa: E731
    monkeypatch.setattr(sheets, "read_month_dataframe", tab)
    monkeypatch.setattr(
        sheets, "read_months_batch", lambda yms, kind: {ym: tab(ym, kind) for ym in yms}
    )
    at = _open()
    m = _metrics(at)
    assert m["Consultas"][0] == "4" and m["Negocios"][0] == m["Ganados"][0] == "—"
    assert sum("Sin datos" in x.value for x in at.markdown) == 3


@pytest.mark.parametrize(
    "broken, blocks", [("deals_with_previous", 3), ("period_with_previous", 2)]
)
def test_dashboard_survives_a_failed_read(fake_io, monkeypatch, broken, blocks):
    """Si falla una de las dos lecturas, la otra mitad se muestra igual."""

    def boom(*a, **k):
        raise RuntimeError("sin conexión")

    monkeypatch.setattr(data, broken, boom)
    at = _open()
    assert sum("Sin datos" in x.value for x in at.markdown) == blocks
    assert any("sin conexión" in w.value for w in at.warning)
    assert [v for v, _ in _metrics(at).values()].count("—") == (4 if blocks == 3 else 2)


# --- Ventas de repuestos ----------------------------------------------------------
def _choice_state(box: Selectbox) -> WidgetState:
    """AppTest no admite en un selectbox un valor que no esté en la lista
    (``accept_new_options``): se manda el texto, como hace el navegador."""
    ws = WidgetState()
    ws.id = box.id
    if box.value is not None:
        ws.string_value = str(box.format_func(box.value))
    return ws


@pytest.fixture
def book(monkeypatch, request):
    """Las ventas se guardan y leen de verdad, sobre un libro en memoria."""
    read, save, delete = sheets.read_parts_sales, sheets.save_parts_sale, sheets.delete_parts_sale
    request.getfixturevalue("fake_io")
    monkeypatch.setattr(sheets, "read_parts_sales", read)
    monkeypatch.setattr(sheets, "save_parts_sale", save)
    monkeypatch.setattr(sheets, "delete_parts_sale", delete)
    monkeypatch.setattr(Selectbox, "_widget_state", property(_choice_state))
    b = FakeBook()
    b.install(monkeypatch)
    yield b
    read.clear()


def _field(at: AppTest, kind: str, name: str, n: int = 0):
    return [w for w in getattr(at, kind) if (w.key or "").startswith(f"pf_{name}_")][n]


def _fill(at: AppTest, product: str, amount: float, n: int = 0) -> None:
    _field(at, "selectbox", "producto", n).set_value(product)
    _field(at, "number_input", "facturado", n).set_value(amount)


def _ok(at: AppTest) -> AppTest:
    assert not at.exception, [e.value for e in at.exception]
    return at


def _register(at: AppTest, client: str = "Taller Prueba") -> None:
    """Abre el formulario y completa todo menos los productos."""
    _ok(at.button(key="rep_registrar").click().run())
    _field(at, "selectbox", "canal").set_value("WhatsApp")
    _field(at, "selectbox", "cliente").set_value(client)


def _pick_first_row(at: AppTest) -> None:
    key = next(k for k in at.session_state._state.filtered_state if str(k).startswith("rep_tabla_"))
    at.session_state[key] = {"selection": {"rows": [0], "columns": [], "cells": []}}
    _ok(at.run())


def _names(book: FakeBook) -> list[str]:
    return [r[repuestos.HEADERS.index("Producto")] for r in book.rows[1:]]


def test_parts_register_edit_and_delete(book):
    at = _open("repuestos")
    assert any("No hay ventas de repuestos" in i.value for i in at.info)
    assert at.metric.len == 0 and book.calls == []

    _register(at)
    _field(at, "text_input", "email").set_value("Compras@Taller.com")
    _fill(at, "Turcite", 100.0)
    _ok(at.button(key="pf_add").click().run())
    _fill(at, "Husillo", 250.5, 1)
    _ok(at.run())
    assert any("US$ 350,50" in m.value for m in at.markdown)  # total a la vista
    _ok(at.button(key="pf_save").click().run())
    assert _names(book) == ["Turcite", "Husillo"] and len(book.calls) == 1
    m = _metrics(at)
    assert m["Ventas"][0] == "1" and m["Producto estrella"][0] == "Husillo"
    assert m["Facturación (USD, IVA incl.)"][0] == repuestos.fmt_usd(350.5)
    assert not [b for b in at.button if b.key == "pf_save"]  # el formulario se cerró

    _pick_first_row(at)
    _ok(at.button(key="rep_editar").click().run())
    assert _field(at, "selectbox", "cliente").value == "Taller Prueba"
    assert _field(at, "text_input", "email").value == "compras@taller.com"
    quitar = [b for b in at.button if (b.key or "").startswith("pf_quitar_")]
    _ok(quitar[0].click().run())
    _field(at, "number_input", "facturado").set_value(300.0)
    _ok(at.button(key="pf_save").click().run())
    assert _names(book) == ["Husillo"] and len(book.calls) == 2
    assert book.rows[1][repuestos.HEADERS.index("E-mail")] == "compras@taller.com"

    _pick_first_row(at)
    _ok(at.button(key="rep_eliminar").click().run())
    text = next(m.value for m in at.markdown if "Se elimina la venta" in m.value)
    assert "Taller Prueba" in text and "US$ 300,00" in text
    _ok(at.button(key="pd_cancel").click().run())
    assert _names(book) == ["Husillo"]
    _pick_first_row(at)
    _ok(at.button(key="rep_eliminar").click().run())
    _ok(at.button(key="pd_confirm").click().run())
    assert _names(book) == []


@pytest.mark.parametrize("cut", ["antes", "despues y sin red"])
def test_parts_failed_save_keeps_the_form(book, cut):
    """Con un corte al guardar, lo cargado sigue en pantalla y volver a
    apretar Guardar deja una sola venta."""
    at = _open("repuestos")
    _register(at)
    _fill(at, "Turcite", 100.0)
    book.fail = cut
    _ok(at.button(key="pf_save").click().run())
    assert len(at.error) == 1
    assert _field(at, "selectbox", "producto").value == "Turcite"
    assert _field(at, "number_input", "facturado").value == 100.0
    book.offline = False
    _ok(at.button(key="pf_save").click().run())
    assert _names(book) == ["Turcite"] and not at.error


def test_parts_invalid_form_does_not_save(book):
    at = _open("repuestos")
    _ok(at.button(key="rep_registrar").click().run())
    _ok(at.button(key="pf_save").click().run())
    assert {e.value for e in at.error} == {
        "Falta el canal.",
        "Falta el cliente.",
        "Cargá al menos un producto.",
    }
    _ok(at.button(key="pf_cancel").click().run())
    assert book.calls == [] and not at.error


def _add_sale(book: FakeBook, day: datetime, *products: str) -> None:
    items = [
        {"id": repuestos.new_id(), "producto": p, "cantidad": 1, "facturado": 100.0}
        for p in products
    ]
    sale = {"id": repuestos.new_id(), "fecha": day.date(), "canal": "Correo", "cliente": "Taller"}
    sheets.save_parts_sale(repuestos.sale_rows({**sale, "items": items}, _NOW))


def test_parts_edit_includes_items_outside_the_period(book):
    """Una fecha corregida a mano deja un producto en otro mes: al editar la
    venta tiene que aparecer igual, para no borrarlo sin aviso."""
    _add_sale(book, _NOW, "Turcite", "Husillo")
    book.rows[2][repuestos.HEADERS.index("Fecha")] = "05-01-20"
    sheets.read_parts_sales.clear()
    at = _open("repuestos")
    _pick_first_row(at)
    _ok(at.button(key="rep_editar").click().run())
    assert len([s for s in at.selectbox if s.key.startswith("pf_producto_")]) == 2


def test_parts_new_month_keeps_the_chosen_one(book):
    """Registrar una venta en un mes nuevo lo suma al filtro sin mover el mes
    elegido."""
    at = _open("repuestos")
    chosen = at.selectbox(key="mes").value
    _register(at)
    old = (_NOW - timedelta(days=400)).date()
    _field(at, "date_input", "fecha").set_value(old)
    _fill(at, "Turcite", 100.0)
    _ok(at.button(key="pf_save").click().run())
    _ok(at.run())
    box = at.selectbox(key="mes")
    assert box.value == chosen and len(box.options) == 3
    assert _names(book) == ["Turcite"]


def test_parts_page_without_bot(book, monkeypatch):
    """Si no se puede leer el bot, la página abre igual; las demás avisan."""
    _add_sale(book, _NOW, "Turcite")
    at = AppTest.from_file("../app.py", default_timeout=30)

    def boom(*a, **k):
        raise RuntimeError("sin conexión")

    monkeypatch.setattr(data, "load_bot", boom)
    monkeypatch.setattr(sheets, "get_last_bitrix_import", boom)
    _ok(at.run())
    assert any("sin conexión" in e.value for e in at.error)
    at._page_hash = calc_hash("repuestos")
    _ok(at.run())
    assert not at.error and _metrics(at)["Ventas"][0] == "1"
    assert "Consulta previa" not in at.dataframe[-1].value


def test_other_pages_work_without_sales(fake_io, monkeypatch):
    """Si no se pueden leer las ventas, sólo se ve afectada su página."""

    def boom():
        raise sheets.PartsError("cabecera inesperada")

    monkeypatch.setattr(sheets, "read_parts_sales", boom)
    at = _open("reporte")
    assert not at.error
    at = _open("repuestos")
    assert [e.value for e in at.error] == ["cabecera inesperada"]


@pytest.mark.parametrize(
    "url_path", ["dashboard", "reporte", "negocios", "clasificacion", "analisis"]
)
def test_month_without_queries(fake_io, monkeypatch, url_path):
    """Un mes que está en el filtro sólo por una venta no rompe las demás."""
    old = periods.shift_months(_YM, -14)
    monkeypatch.setattr(repuestos, "sale_months", lambda df: [old])
    empty = {"Bot": sheets.BOT_HEADERS, "Bitrix": sheets.BITRIX_HEADERS}
    tab = lambda ym, kind: pd.DataFrame(columns=empty[kind])  # noqa: E731
    monkeypatch.setattr(sheets, "read_month_dataframe", tab)
    monkeypatch.setattr(
        sheets, "read_months_batch", lambda yms, kind: {ym: tab(ym, kind) for ym in yms}
    )
    at = _open(url_path)
    assert at.selectbox(key="mes").value == _YM  # el inicial sigue siendo el último con consultas
    _ok(at.selectbox(key="mes").set_value(old).run())
    assert at.selectbox(key="mes").value == old
