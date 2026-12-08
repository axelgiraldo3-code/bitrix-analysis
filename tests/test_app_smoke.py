"""Prueba de humo: cada página abre sin excepciones con datos sintéticos.

Las lecturas y escrituras de Google Sheets (bot, pestañas de Bitrix e índice
de teléfonos) se reemplazan por datos falsos en memoria (sin red ni datos
reales). No revisa el aspecto visual:
sólo detecta errores de ejecución antes de abrir la app.
"""

import re
from datetime import datetime, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from utils import pending, periods, sheets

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
    index = _bitrix_month(_YM)
    index["_phone_sig"] = index["Telefono"].str.replace(r"\D", "", regex=True).str[-10:]
    index["Negocio"] = index["Nombre negocio"]
    monkeypatch.setattr(
        sheets, "read_phone_index", lambda: (index[sheets.PHONE_INDEX_HEADERS], datetime.now())
    )
    monkeypatch.setattr(sheets, "load_ignored_phones", lambda: set())
    for name in (
        "sync_month_bot",
        "write_month_dataframe",
        "write_bitrix_months",
        "set_last_bitrix_import",
        "write_phone_index",
        "batch_upsert_bot_rows",
    ):
        monkeypatch.setattr(sheets, name, lambda *a, **k: None)


@pytest.mark.parametrize("url_path", ["reporte", "negocios", "clasificacion", "analisis", "ayuda"])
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


@pytest.mark.parametrize("url_path", ["reporte", "negocios", "analisis"])
@pytest.mark.parametrize("kind", ["Trimestre", "Año", "Rango personalizado"])
def test_page_runs_with_period(fake_io, url_path, kind):
    """Las tres páginas con filtro de período abren con períodos de varios
    meses (elegido en Reporte, la página por defecto, y conservado al cambiar)."""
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
    """El período elegido en una página es el mismo en las otras dos."""
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.run()
    at._page_hash = calc_hash("reporte")
    at.session_state["periodo_tipo"] = "Semestre"
    at.run()
    sem = f"S{1 if _NOW.month <= 6 else 2} {_NOW.year}"
    for url_path in ("negocios", "analisis"):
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
