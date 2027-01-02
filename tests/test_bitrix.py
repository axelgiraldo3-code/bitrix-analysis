"""Importación del export CSV de negociaciones de Bitrix24 (datos inventados)."""

import pandas as pd
import pytest

from utils import bitrix

_HEADER = [
    "ID",
    "Pipeline",
    "Etapa",
    "Etapa anterior",
    "Nombre de la negociación",
    "Tipo",
    "Origen",
    "Compañía",
    "Contacto",
    "Creado",
    "Fecha de cambio de la etapa",
    "Motivo de baja",
    "Contacto: ID",
    "Contacto: Nombre",
    "Contacto: Apellido",
    "Contacto: Información de origen",
    "Contacto: Teléfono del trabajo",
    "Contacto: Móvil",
    "Contacto: Otro número de teléfono",
    "Contacto: E-mail del trabajo",
]

_ROWS = [
    # Creado en noviembre, sin movimientos; teléfono del trabajo sobre el móvil
    [
        "101",
        "Pipeline venta de maquinas",
        "Pendiente de cotizar",
        "",
        "Torno CNC 400",
        "Ventas de maquinas",
        "RRSS",
        "",
        "Ana Pérez",
        "05/11/2026 10:00:00",
        "05/11/2026 10:00:00",
        "",
        "7",
        "Ana",
        "Pérez",
        "Anuncio de Instagram, campaña tornos",
        "+5493416868753",
        "+5491100000000",
        "",
        "",
    ],
    # Creado en octubre, perdido en noviembre; mismo contacto que el anterior
    [
        "90",
        "Pipeline venta de maquinas",
        "Cerrado Perdido, motivo?",
        "Cotizado aguardando devolucion",
        "Plegadora\nhidráulica",
        "Ventas de maquinas",
        "ADVERTISING",
        "Metalúrgica SA",
        "Ana Pérez",
        "20/10/2026 09:00:00",
        "12/11/2026 18:30:00",
        "Precio alto",
        "7",
        "Ana",
        "Pérez",
        "",
        "+5493416868753",
        "",
        "",
        "",
    ],
    # Sin teléfono: móvil vacío, cae al e-mail; sin "Contacto" usa nombre y apellido
    [
        "80",
        "Pipeline venta de maquinas",
        "En negociacion",
        "Pendiente de cotizar",
        "Cortadora láser",
        "Ventas de maquinas",
        "UC_54ULHN",
        "",
        "",
        "01/09/2026 08:00:00",
        "",
        "",
        "8",
        "Luis",
        "Gómez",
        "",
        "",
        "",
        "",
        "luis@example.com, otro@example.com",
    ],
    # Repuestos en el pipeline de máquinas: no se importa
    [
        "70",
        "Pipeline venta de maquinas",
        "Pendiente de cotizar",
        "",
        "Repuesto husillo",
        "Venta de repuestos",
        "WhatsApp",
        "",
        "Carla",
        "02/11/2026 08:00:00",
        "02/11/2026 08:00:00",
        "",
        "9",
        "Carla",
        "",
        "",
        "+5492614567890",
        "",
        "",
        "",
    ],
    # Varios números en la misma celda: el primero
    [
        "60",
        "Pipeline venta de maquinas",
        "Ganado en desarrollo",
        "En negociacion",
        "Centro de mecanizado VMC",
        "Ventas de maquinas",
        "Sitio Web",
        "",
        "Pedro",
        "15/08/2026 11:00:00",
        "03/10/2026 12:00:00",
        "",
        "10",
        "Pedro",
        "",
        "",
        "",
        "",
        "+5493514567890, +5493510000000",
        "",
    ],
]


def _csv(rows=_ROWS, header=_HEADER, encoding="utf-8-sig") -> bytes:
    """CSV como el de Bitrix: ';', todo entre comillas y ';' al final de cada línea."""

    def line(values):
        return ";".join('"' + str(v).replace('"', '""') + '"' for v in values) + ";"

    return "\n".join([line(header), *(line(r) for r in rows)]).encode(encoding)


@pytest.fixture
def deals() -> pd.DataFrame:
    return bitrix.normalize_export(bitrix.read_export(_csv()))


def test_read_export_format():
    df = bitrix.read_export(_csv())
    assert list(df.columns) == _HEADER  # sin la columna vacía del ';' final
    assert len(df) == len(_ROWS)
    assert df.loc[1, "Nombre de la negociación"] == "Plegadora\nhidráulica"


def test_read_export_cp1252():
    df = bitrix.read_export(_csv(encoding="cp1252"))
    assert "Nombre de la negociación" in df.columns


def test_read_export_rejects_other_files():
    with pytest.raises(ValueError, match="Nombre de la negociación"):
        bitrix.read_export(b'"ID";"Nombre";\n"1";"Ana";\n')


def test_export_warnings():
    full = _csv([[*r, "Asesor"] for r in _ROWS], [*_HEADER, "Responsable"])
    assert bitrix.export_warnings(bitrix.read_export(full)) == []
    header = [h for h in _HEADER if h != "Contacto: Información de origen"]
    rows = [[v for h, v in zip(_HEADER, r) if h in header] for r in _ROWS]
    rows[0][header.index("Contacto: Teléfono del trabajo")] = "5,49342E+12"
    warns = bitrix.export_warnings(bitrix.read_export(_csv(rows, header)))
    assert any("Información de origen" in w for w in warns)
    assert any("Excel" in w for w in warns)


def test_normalize_filters_and_maps(deals):
    assert list(deals["ID negocio"]) == [
        "101",
        "90",
        "80",
        "60",
    ]  # sin repuestos, más nuevo primero
    d = deals.set_index("ID negocio")
    assert d.loc["90", "Etapa"] == "Cerrado Perdido"
    assert d.loc["90", "Etapa anterior"] == "Cotizado aguardando devolución"
    assert d.loc["80", "Etapa"] == "En negociación"
    assert d.loc["60", "Etapa"] == "Ganado en Desarrollo"
    assert d.loc["90", "Fuente"] == "Publicidad"
    assert d.loc["80", "Fuente"] == "UC_54ULHN"
    assert d.loc["90", "Fecha creacion"] == "20-10-26"
    assert d.loc["90", "Fecha movimiento"] == "12-11-26"
    assert d.loc["80", "Fecha movimiento"] == "01-09-26"  # sin cambio de etapa: la creación
    assert d.loc["90", "Compania"] == "Metalúrgica SA"
    assert d.loc["90", "Motivo de baja"] == "Precio alto"
    assert d.loc["101", "Origen"] == "Anuncio de Instagram, campaña tornos"
    assert d.loc["101", "Tipo maquinaria"] == "Torno CNC"


def test_phone_priority(deals):
    d = deals.set_index("ID negocio")
    assert d.loc["101", "_phone_sig"] == "3416868753"  # trabajo sobre móvil
    assert d.loc["60", "_phone_sig"] == "3514567890"  # primero de la celda
    assert d.loc["80", "Telefono"] == "luis@example.com"  # sin teléfono: e-mail
    assert d.loc["80", "_phone_sig"] == ""
    assert d.loc["80", "Cliente"] == "Luis Gómez"


def test_month_activity(deals):
    assert bitrix.activity_months(deals) == ["2026-08", "2026-09", "2026-10", "2026-11"]
    nov = bitrix.month_activity(deals, "2026-11").set_index("ID negocio")
    assert list(nov.index) == ["101", "90"]  # creado y movido en noviembre
    assert nov.loc["101", "Nuevo"] == "Sí" and nov.loc["90", "Nuevo"] == ""
    oct_ = bitrix.month_activity(deals, "2026-10").set_index("ID negocio")
    assert sorted(oct_.index) == ["60", "90"]
    assert oct_.loc["90", "Nuevo"] == "Sí" and oct_.loc["60", "Nuevo"] == ""
    assert list(bitrix.month_activity(deals, "2026-11").columns) == bitrix.DEAL_COLUMNS_OUT
    assert bitrix.month_activity(deals, "2025-01").empty


def test_phone_index(deals):
    idx = bitrix.phone_index(deals).set_index("_phone_sig")
    assert list(idx.columns) == ["Cliente", "Telefono", "Negocio"]
    assert idx.loc["3416868753", "Negocio"] == "Torno CNC 400 | Plegadora\nhidráulica"
    assert "" not in idx.index
    assert len(idx) == 2


def test_import_writes_all_months(deals, monkeypatch):
    from utils import data, sheets

    calls = {}
    monkeypatch.setattr(data.st, "session_state", {"_bitrix_memo": {"x": 1}})
    monkeypatch.setattr(
        sheets, "write_bitrix_months", lambda tabs: calls.setdefault("tabs", tabs) and sorted(tabs)
    )
    monkeypatch.setattr(sheets, "write_phone_index", lambda df: calls.setdefault("index", df))
    monkeypatch.setattr(sheets, "set_last_bitrix_import", lambda: calls.setdefault("meta", True))
    written = data.import_bitrix_export(deals)
    assert written == ["2026-08", "2026-09", "2026-10", "2026-11"]
    assert "_phone_sig" not in calls["tabs"]["2026-11"].columns
    assert len(calls["index"]) == 2 and calls["meta"]
    assert "_bitrix_memo" not in data.st.session_state


class _FakeWs:
    def __init__(self, title, sid):
        self.title, self.id = title, sid


class _FakeSheet:
    def __init__(self, titles):
        self._ws = [_FakeWs(t, i) for i, t in enumerate(titles)]
        self.requests, self.data = None, None

    def worksheets(self):
        return self._ws

    def batch_update(self, body):
        self.requests = body["requests"]

    def values_batch_update(self, body):
        self.data = body["data"]


def test_write_bitrix_months_batches_and_clears(monkeypatch):
    from utils import sheets

    sh = _FakeSheet(["2026-10_Bitrix", "2026-09_Bitrix", "2026-10_Bot", "_meta"])
    monkeypatch.setattr(sheets, "_open_dest", lambda: sh)
    tab = pd.DataFrame([{"ID negocio": "1", "Etapa": "Pendiente de cotizar"}])
    written = sheets.write_bitrix_months({"2026-10": tab, "2026-11": tab})
    # 2026-09 ya existía sin actividad: queda sólo con la cabecera
    assert written == ["2026-09", "2026-10", "2026-11"]
    kinds = [next(iter(r)) for r in sh.requests]
    assert kinds == ["updateSheetProperties", "updateSheetProperties", "addSheet"]
    by_range = {d["range"]: d["values"] for d in sh.data}
    assert by_range["'2026-09_Bitrix'!A1"] == [sheets.BITRIX_HEADERS]
    assert by_range["'2026-11_Bitrix'!A1"][1][0] == "1"
    assert len(by_range["'2026-11_Bitrix'!A1"][1]) == len(sheets.BITRIX_HEADERS)


# --- Recuento antes y después ------------------------------------------------------
def _tab(rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["ID negocio", "Etapa"]).reindex(
        columns=[*bitrix.DEAL_COLUMNS_OUT], fill_value=""
    )


def test_compare_deals():
    before = _tab([("1", "Pendiente de cotizar"), ("2", "En negociación"), ("3", "Etapa vieja")])
    after = _tab([("1", "Cerrado Ganado"), ("2", "En negociación"), ("4", "En negociación")])
    d = bitrix.compare_deals(before, after)
    assert (d["antes"], d["despues"], d["nuevos"], d["cambian"]) == (3, 3, 1, 1)
    assert d["faltan"]["ID negocio"].tolist() == ["3"]
    assert d["etapas"].values.tolist() == [
        ["Pendiente de cotizar", 1, 0, -1],
        ["En negociación", 1, 2, 1],
        ["Cerrado Ganado", 0, 1, 1],
        ["Etapa vieja", 1, 0, -1],
        ["Total", 3, 3, 0],
    ]


def test_compare_with_nothing_imported(deals):
    empty = pd.DataFrame(columns=bitrix.DEAL_COLUMNS_OUT)
    d = bitrix.compare_deals(empty, bitrix.importable(deals))
    assert (d["antes"], d["despues"], d["nuevos"], d["cambian"]) == (0, 4, 4, 0)
    assert d["faltan"].empty


def test_importable_skips_repeated_and_undated(deals):
    undated = deals.iloc[:1].assign(**{"ID negocio": "999", "_created": pd.NaT, "_moved": pd.NaT})
    assert len(bitrix.importable(pd.concat([deals, deals, undated]))) == len(deals)


def test_read_all_bitrix_joins_the_months(monkeypatch, deals):
    """Lo que se escribe y se vuelve a leer coincide con el archivo."""
    from utils import sheets

    sh = _FakeSheet(["_meta", "2026-10_Bot", "2026-11_Bitrix", "2026-10_Bitrix", "2026-08_Bitrix"])
    months = [t[:7] for t in ("2026-08_", "2026-10_", "2026-11_")]
    tabs = {f"'{m}_Bitrix'": bitrix.month_activity(deals, m) for m in months}

    def values(ranges):
        rows = [
            [sheets.BITRIX_HEADERS, *tabs[r][sheets.BITRIX_HEADERS].values.tolist()] for r in ranges
        ]
        return {"valueRanges": [{"values": r} for r in rows]}

    sh.values_batch_get = values
    monkeypatch.setattr(sheets, "_open_dest", lambda: sh)
    saved = sheets.read_all_bitrix()
    assert sorted(saved["ID negocio"]) == ["101", "60", "90"]  # el 90 está en dos meses
    d = bitrix.compare_deals(saved, bitrix.importable(deals))
    assert (d["cambian"], len(d["faltan"]), d["nuevos"]) == (0, 0, 1)  # falta septiembre


# --- Historial de cambios de etapa ---------------------------------------------------
def _moved(rows) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["ID negocio", "Etapa", "Fecha movimiento"])


def test_stage_changes():
    before = _moved(
        [("1", "Pendiente de cotizar", "01-11-26"), ("2", "En negociación", "05-11-26")]
        + [("3", "Cerrado Perdido", "20-11-26"), ("4", "En negociación", "01-11-26")]
    )
    after = _moved(
        [("1", "En negociación", "09-11-26"), ("2", "En negociación", "05-11-26")]
        # El 3 viene de un export más viejo: no es un cambio. El 5 es nuevo.
        + [("3", "En negociación", "02-11-26"), ("5", "En negociación", "01-11-26")]
    )
    t = bitrix.stage_changes(before, after)
    assert t.values.tolist() == [["1", "Pendiente de cotizar", "En negociación", "09-11-26"]]


class _HistoryTab:
    def __init__(self):
        self.rows = []

    def row_values(self, n):
        return self.rows[n - 1] if self.rows else []

    def update(self, range_name, values, value_input_option):
        self.rows[:1] = values

    def get_all_values(self):
        return [list(r) for r in self.rows]

    def append_rows(self, rows, value_input_option, table_range):
        self.rows += rows


def test_stage_history_does_not_repeat(monkeypatch):
    from types import SimpleNamespace

    from utils import sheets

    tab = _HistoryTab()
    monkeypatch.setattr(sheets, "_open_dest", lambda: SimpleNamespace(worksheet=lambda t: tab))
    row = ["1", "Pendiente de cotizar", "En negociación", "09-11-26"]
    first = pd.DataFrame([row], columns=bitrix.CHANGE_COLUMNS)
    assert sheets.append_stage_changes(first) == 1
    more = pd.DataFrame(
        [row, ["1", "En negociación", "Cerrado Ganado", "12-11-26"]], columns=bitrix.CHANGE_COLUMNS
    )
    assert sheets.append_stage_changes(more) == 1  # reimportar no duplica
    assert sheets.append_stage_changes(more) == 0
    assert tab.rows[0] == sheets.CHANGES_HEADERS and len(tab.rows) == 3
    assert tab.rows[1][:4] == row and tab.rows[1][4]
    assert sheets.append_stage_changes(first.iloc[:0]) == 0


# --- Responsable -------------------------------------------------------------------
@pytest.mark.parametrize("title", ["Responsable", "Persona responsable"])
def test_owner_column(title):
    raw = _csv([[*r, "Asesor"] for r in _ROWS], [*_HEADER, title])
    d = bitrix.normalize_export(bitrix.read_export(raw))
    assert set(d["Responsable"]) == {"Asesor"}
    assert set(bitrix.month_activity(d, "2026-11")["Responsable"]) == {"Asesor"}


def test_export_without_owner_warns(deals):
    assert set(deals["Responsable"]) == {""}
    assert any("Responsable" in w for w in bitrix.export_warnings(bitrix.read_export(_csv())))
