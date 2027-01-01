"""Pruebas de la cola de cambios pendientes y del guardado de clasificaciones,
sobre una pestaña del mes en memoria (sin red ni datos reales)."""

import json
from datetime import datetime
from types import SimpleNamespace

import gspread
import pandas as pd
import pytest
import streamlit as st
from fake_book import api_error

from utils import cache, data, pending, sheets

ANA, LUIS, PRUEBA = "+54 9 341 686-8753", "+54 9 351 111-2222", "+54 9 11 5555-0000"
REPUESTOS = "VENTA DE REPUESTOS"


class MonthTab:
    """Pestaña ``YYYY-MM_Bot`` en memoria. ``cut``: nombre del pedido que se
    guarda pero pierde la respuesta."""

    id = 5

    def __init__(self, rows):
        self.rows = [list(sheets.BOT_HEADERS), *[list(r) for r in rows]]
        self.calls, self.cut = [], ""
        self.spreadsheet = SimpleNamespace(batch_update=self._delete)

    def _done(self, name):
        self.calls.append(name)
        if self.cut == name:
            raise ConnectionError("se cortó la respuesta")

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def batch_update(self, changes, value_input_option):
        for c in changes:
            self.rows[int(c["range"][1:].split(":")[0]) - 1] = list(c["values"][0])
        self._done("update")

    def append_rows(self, rows, value_input_option, table_range):
        self.rows += [list(r) for r in rows]
        self._done("append")

    def _delete(self, body):
        for req in body["requests"]:
            r = req["deleteDimension"]["range"]
            assert (r["sheetId"], r["dimension"]) == (self.id, "ROWS")
            del self.rows[r["startIndex"] : r["endIndex"]]
        self._done("delete")


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setattr(st, "session_state", {})
    monkeypatch.setattr(pending, "PENDING_FILE", tmp_path / "pending.json")
    monkeypatch.setattr(
        sheets, "time", SimpleNamespace(sleep=lambda s: waits.append(s), time=lambda: 0)
    )
    waits: list[float] = []
    return waits


@pytest.fixture
def tab(monkeypatch, session):
    """Instala una pestaña con las filas pedidas como la del mes."""

    def install(*rows):
        t = MonthTab(rows)
        book = SimpleNamespace(worksheet=lambda title: t)
        monkeypatch.setattr(sheets, "_open_dest", lambda: book)
        monkeypatch.setattr(
            sheets,
            "read_month_dataframe",
            lambda ym, kind: sheets._values_to_df(t.get_all_values(), sheets.BOT_HEADERS),
        )
        return t

    return install


def _month(numero=ANA, fecha="03-12-26", clase=cache.SIN_CLASIFICAR) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Fecha": [fecha],
            "Numero": [numero],
            "Nombre": ["Ana"],
            "Area de interes": [""],
            "Clasificacion interna": [clase],
            "_clase_bot": [""],
            "_phone_sig": ["3416868753"],
        }
    )


def _queue(clase=REPUESTOS, numero=ANA, fecha="03-12-26"):
    pending.add(numero, {"Fecha": fecha, "Nombre": "Ana", "Clasificacion interna": clase})


# --- Cola de pendientes -----------------------------------------------------------
def _month_data(monkeypatch, **kw):
    monkeypatch.setattr(data, "process_month", lambda *a: _month())
    empty = pd.DataFrame(columns=["_phone_sig", "Negocio"])
    raw = pd.DataFrame({"_dt": [datetime(2026, 12, 3)]})
    return data.month_data(raw, "2026-12", empty, empty, kw.get("ignored", set()))


def test_queue_is_not_written_until_synced(monkeypatch, tab):
    """Ver el mes sincroniza lo automático, pero no lo que está en la cola."""
    t = tab(["03-12-26", ANA, "Ana", ""])
    _queue()
    out = _month_data(monkeypatch)
    assert out["Clasificacion interna"].tolist() == [REPUESTOS]  # se ve en pantalla
    assert t.rows[1][-1] == ""
    pending.remove(ANA, "03-12-26")
    assert _month_data(monkeypatch)["Clasificacion interna"].tolist() == [cache.SIN_CLASIFICAR]


def test_queue_only_affects_its_month(session):
    _queue(fecha="03-12-26")
    _queue("SIN INTERES", fecha="20-11-26")
    assert pending.count() == 2
    dic = pending.apply_to_df(_month(fecha="28-12-26"))  # otra fecha del mismo mes
    nov, oct_ = (pending.apply_to_df(_month(fecha=f)) for f in ("20-11-26", "05-10-26"))
    assert [d["Clasificacion interna"].iloc[0] for d in (dic, nov, oct_)] == [
        REPUESTOS,
        "SIN INTERES",
        cache.SIN_CLASIFICAR,
    ]
    assert pending.has(ANA, "28-12-26") and not pending.has(ANA, "05-10-26")
    assert set(pending.as_dataframe()["Numero"]) == {ANA}


def test_queue_saved_by_a_previous_version_is_recovered(session):
    """Antes la clave era sólo el número."""
    old = {ANA: {"Fecha": "03-12-26", "Nombre": "Ana", "Clasificacion interna": REPUESTOS}}
    pending.PENDING_FILE.write_text(json.dumps(old), encoding="utf-8")
    assert pending.load_from_disk_once() == 1
    assert pending.has(ANA, "03-12-26")
    assert pending.as_dataframe()["Numero"].tolist() == [ANA]
    assert [r["Numero"] for r in pending.get().values()] == [ANA]


# --- Números ignorados --------------------------------------------------------------
def test_ignored_rows_are_deleted_without_rewriting_the_tab(tab):
    t = tab(
        ["01-12-26", PRUEBA, "Prueba", ""],
        ["02-12-26", LUIS, "Luis", "SIN INTERES"],
        ["02-12-26", PRUEBA, "Prueba", ""],
        ["03-12-26", ANA, "", ""],
    )
    sheets.sync_month_bot("2026-12", _month(), {"1155550000"})
    assert t.rows[1:] == [
        ["02-12-26", LUIS, "Luis", "SIN INTERES"],
        ["03-12-26", ANA, "Ana", ""],
    ]
    assert t.calls == ["update", "delete"]


def test_deleting_ignored_rows_is_not_repeated(tab):
    """Repetir el borrado por posición eliminaría otras filas."""
    t = tab(["01-12-26", PRUEBA, "Prueba", ""], ["02-12-26", LUIS, "Luis", "SIN INTERES"])
    t.cut = "delete"
    with pytest.raises(ConnectionError):
        sheets.sync_month_bot("2026-12", _month(LUIS, "02-12-26"), {"1155550000"})
    assert [r[1] for r in t.rows[1:]] == [LUIS]


def test_month_is_not_synced_if_ignored_cannot_be_read(monkeypatch, tab):
    t = tab()
    monkeypatch.setattr(sheets, "load_ignored_phones", lambda: 1 / 0)
    monkeypatch.setattr(st, "warning", lambda m: None)
    assert data.load_ignored() is None
    assert len(_month_data(monkeypatch, ignored=data.load_ignored())) == 1
    assert t.calls == []


# --- Reintentos -----------------------------------------------------------------------
def test_cut_append_does_not_duplicate(tab):
    t = tab()
    t.cut = "append"
    with pytest.raises(ConnectionError):
        sheets.sync_month_bot("2026-12", _month())
    t.cut = ""
    sheets.sync_month_bot("2026-12", _month())  # la próxima sincronización relee
    assert [r[1] for r in t.rows[1:]] == [ANA]


@pytest.mark.parametrize(
    "error, tries",
    [
        (ConnectionError("corte"), 3),
        (api_error(503), 3),
        (api_error(429), 3),
        (api_error(403), 1),
        (gspread.WorksheetNotFound("x"), 1),
        (PermissionError("x"), 1),
        (ValueError("x"), 1),
    ],
)
def test_retry_only_what_can_be_fixed(session, error, tries):
    calls = []

    def fail():
        calls.append(1)
        raise error

    with pytest.raises(type(error)):
        sheets._with_retry(fail)
    assert len(calls) == tries and len(session) == tries - 1  # sin esperar tras el último


def test_monthly_read_retries_a_short_cut(monkeypatch, session):
    results = [ConnectionError("corte"), (None, pd.DataFrame({"a": [1]}))]

    def read(ym, kind):
        r = results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(sheets, "_read_month_fresh", read)
    sheets._read_month_past.clear()
    assert len(sheets.read_month_dataframe("2020-01", "Bot")) == 1
    sheets._read_month_past.clear()


def test_text_outside_the_table_is_ignored():
    df = sheets._values_to_df(
        [sheets.BOT_HEADERS, ["03-12-26", ANA, "Ana", "", "nota"], ["04-12-26", LUIS]],
        sheets.BOT_HEADERS,
    )
    assert df.values.tolist() == [["03-12-26", ANA, "Ana", ""], ["04-12-26", LUIS, "", ""]]


# --- Copia local de los reportes ------------------------------------------------------
def test_local_copy_is_only_a_fallback(monkeypatch, session, tmp_path):
    monkeypatch.setattr(sheets, "_CACHE_DIR", tmp_path)
    monkeypatch.setattr(sheets, "_BOT_SNAPSHOT", tmp_path / "bot.json")
    monkeypatch.setattr(sheets, "_source_cfg", lambda: {"spreadsheet_id": "x"})
    shown = []
    monkeypatch.setattr(st, "warning", shown.append)
    values = [["viejo"]]
    source = SimpleNamespace(sheet1=SimpleNamespace(get_all_values=lambda: values))
    client = SimpleNamespace(open_by_key=lambda key: source)
    monkeypatch.setattr(sheets, "get_client", lambda: client)
    assert sheets.read_source_bot_reports().iat[0, 0] == "viejo"
    values[0][0] = "nuevo"
    assert sheets.read_source_bot_reports().iat[0, 0] == "nuevo" and not shown
    client.open_by_key = lambda key: (_ for _ in ()).throw(ConnectionError("corte"))
    assert sheets.read_source_bot_reports().iat[0, 0] == "nuevo" and len(shown) == 1


# --- Lecturas que fallan ----------------------------------------------------------------
def test_phone_index_recovers_after_an_error(monkeypatch, session):
    monkeypatch.setattr(sheets, "read_phone_index", lambda: 1 / 0)
    assert data.load_phone_index()[1]
    good = pd.DataFrame({"_phone_sig": ["3416868753"]})
    monkeypatch.setattr(sheets, "read_phone_index", lambda: (good, None))
    assert data.load_phone_index() == (good, "")
    monkeypatch.setattr(sheets, "read_phone_index", lambda: 1 / 0)
    assert data.load_phone_index() == (good, "")  # lo leído bien se recuerda


@pytest.mark.parametrize("months", [("2026-12",), ("2026-10", "2026-11", "2026-12")])
def test_bitrix_cut_is_a_warning(monkeypatch, session, months):
    def boom(*a):
        raise ConnectionError("corte de red")

    monkeypatch.setattr(sheets, "read_month_dataframe", boom)
    monkeypatch.setattr(sheets, "read_months_batch", boom)
    df, sources, warns = data.load_bitrix_period(months)
    assert df.empty and set(sources.values()) == {"error"}
    assert len(warns) == 1 and "corte de red" in warns[0]
