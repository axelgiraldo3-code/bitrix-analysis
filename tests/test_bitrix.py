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
    assert bitrix.export_warnings(bitrix.read_export(_csv())) == []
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
