"""Ventas de repuestos: validación, cálculos y guardado en la planilla.

El guardado se prueba contra ``FakeBook``, que aplica en memoria los mismos
pedidos que recibe la API de Google Sheets (todo o nada) y puede simular un
corte antes o después de guardar. Todos los datos son inventados."""

import csv
import io
from datetime import date, datetime

import gspread
import pandas as pd
import pytest
from fake_book import FakeBook

from utils import charts, data, kpis, periods, sheets, ui
from utils import repuestos as rp
from utils.branding import PARTS_CHANNEL_COLORS, PARTS_CHANNELS

TODAY = date(2026, 12, 26)
NOW = datetime(2026, 12, 26, 10, 30)


def _item(producto="Turcite", cantidad=1, facturado=100.0, **kw) -> dict:
    item = {"id": rp.new_id(), "producto": producto, "cantidad": cantidad}
    return {**item, "facturado": facturado, **kw}


def _sale(*items, **kw) -> dict:
    sale = {
        "id": rp.new_id(),
        "fecha": date(2026, 12, 20),
        "canal": "WhatsApp",
        "cliente": "Taller Prueba",
        "telefono": "",
        "email": "",
        "items": list(items) or [_item()],
    }
    return {**sale, **kw}


def _df(*sales) -> pd.DataFrame:
    """Tabla de trabajo a partir de ventas del formulario."""
    rows = [r for s in sales for r in rp.sale_rows(s, NOW)]
    return rp.parse_rows([rp.HEADERS, *[[r[h] for h in rp.HEADERS] for r in rows]])[0]


# --- validación ---------------------------------------------------------------
def test_validate_ok():
    assert rp.validate(_sale(_item(), _item("Husillo", 2, 0.01)), TODAY) == []
    assert rp.validate(_sale(fecha=TODAY, email=" Compras@Taller.com.ar "), TODAY) == []


@pytest.mark.parametrize(
    "sale, error",
    [
        (_sale(fecha=None), "Falta la fecha."),
        (_sale(fecha=date(2026, 12, 27)), "La fecha no puede ser futura."),
        (_sale(canal=None), "Falta el canal."),
        (_sale(canal="Fax"), "Falta el canal."),
        (_sale(cliente="  "), "Falta el cliente."),
        (_sale(telefono="no tiene"), "El teléfono no tiene números."),
        (_sale(email="compras@taller"), "El e-mail no es válido."),
        (_sale(email="a@taller.com, b@taller.com"), "El e-mail no es válido."),
        (_sale(_item("", 1, None)), "Cargá al menos un producto."),
        (_sale(_item("", 1, 50)), "Producto 1: falta el nombre."),
        (_sale(_item(cantidad=0)), '"Turcite": la cantidad tiene que ser un entero de 1 o más.'),
        (_sale(_item(cantidad=1.5)), '"Turcite": la cantidad tiene que ser un entero de 1 o más.'),
        (_sale(_item(facturado=None)), '"Turcite": el facturado tiene que ser mayor que 0.'),
        (_sale(_item(facturado=-5)), '"Turcite": el facturado tiene que ser mayor que 0.'),
        (_sale(_item(facturado=0.004)), '"Turcite": el facturado tiene que ser mayor que 0.'),
        (
            _sale(_item(facturado=float("nan"))),
            '"Turcite": el facturado tiene que ser mayor que 0.',
        ),
    ],
)
def test_validate_errors(sale, error):
    assert rp.validate(sale, TODAY) == [error]


def test_sale_rows_new():
    sale = _sale(
        _item("  Turcite   0,8 mm ", 2, 150.456),
        _item("", 1, None),  # renglón en blanco: no se guarda
        _item("Husillo"),
        telefono="5493415550123",
        email=" Compras@Taller.com.ar ",
    )
    rows = rp.sale_rows(sale, NOW)
    assert [r["Producto"] for r in rows] == ["Turcite 0,8 mm", "Husillo"]
    assert list(rows[0]) == rp.HEADERS
    assert len({r["ID item"] for r in rows}) == 2 and len({r["ID venta"] for r in rows}) == 1
    first = rows[0]
    assert (first["Fecha"], first["Telefono"]) == ("20-12-26", "+54 9 341 555-0123")
    assert first["E-mail"] == "compras@taller.com.ar"
    assert (first["Cantidad"], first["Facturado USD"]) == (2, 150.46)
    assert first["Creado"] == first["Modificado"] == "2026-12-26T10:30:00"


def test_sale_rows_editing_keeps_ids():
    prev = _df(_sale(_item("A"), _item("B")))
    ids = prev["ID item"].tolist()
    later = datetime(2026, 12, 27, 9, 0)
    rows = rp.sale_rows(
        _sale(_item("A2", id=ids[0]), _item("C"), id=prev["ID venta"].iloc[0]), later, prev
    )
    assert {r["ID venta"] for r in rows} == set(prev["ID venta"])
    assert rows[0]["ID item"] == ids[0] and rows[1]["ID item"] not in ids
    assert rows[0]["Creado"] == "2026-12-26T10:30:00"
    assert rows[1]["Creado"] == rows[0]["Modificado"] == "2026-12-27T09:00:00"


# --- lectura ------------------------------------------------------------------
@pytest.mark.parametrize(
    "value, expected",
    [
        (1234.5, 1234.5),
        ("1.234,50", 1234.5),
        ("US$ 1.234", 1234.0),
        ("12.5", 12.5),
        ("-3", -3.0),
        ("", None),
        ("doce", None),
        (None, None),
        (True, None),
        (float("nan"), None),
    ],
)
def test_number(value, expected):
    assert rp.number(value) == expected


@pytest.mark.parametrize("value", ["20-12-26", "20/12/2026", " 20-12-2026 ", 46376, 46376.0])
def test_parse_date(value):
    assert rp.parse_date(value) == date(2026, 12, 20)


@pytest.mark.parametrize("value", ["", "ayer", 0, 5, 1e12, True, None])
def test_parse_date_invalid(value):
    assert rp.parse_date(value) is None


def test_parse_rows_tolerates_manual_edits():
    base = ["i1", "v1", 46376, "Llamada", "Cliente", 5493415550123, "Turcite", 2, "1.234,50"]
    values = [
        rp.HEADERS,
        base,  # sin las últimas columnas
        [""] * 11,  # fila vacía: se saltea
        ["", "", "21-12-26", "Correo", "Otro", "", "TURCITE", "", 10, "", ""],
        ["i3", "v3", "ayer", "Correo", "Otro", "", "Correa", 1, 5, "", ""],
        ["i4", "v4", "22-12-26", "Correo", "Otro", "", "", 1, "nada", "", ""],
    ]
    df, warns = rp.parse_rows(values)
    assert df["Fecha"].tolist() == ["20-12-26", "21-12-26", "ayer", "22-12-26"]
    assert df["Facturado USD"].tolist() == [1234.5, 10.0, 5.0, 0.0]
    assert df["Cantidad"].tolist() == [2.0, 1.0, 1.0, 1.0]
    assert df["ID venta"].tolist() == ["v1", "fila-4", "v3", "v4"]
    assert df["_phone_sig"].tolist()[0] == "3415550123"
    assert df["_producto"].iloc[0] == df["_producto"].iloc[1]
    assert df["_producto"].iloc[3] == rp.NO_PRODUCT
    assert len(warns) == 2 and "(fila 5)" in warns[0] and "(fila 6)" in warns[1]


def test_parse_rows_empty():
    for values in ([], [rp.HEADERS]):
        df, warns = rp.parse_rows(values)
        assert df.empty and warns == [] and list(df) == list(rp.empty_sales())


# --- análisis -----------------------------------------------------------------
def test_stats_count_sales_not_rows():
    df = _df(
        _sale(_item("Turcite", 3, 100), _item("Husillo", 1, 250)), _sale(_item("turcité", 1, 200))
    )
    s = rp.stats(df)
    assert (s["facturacion"], s["ventas"], s["ticket"]) == (550.0, 2, 275.0)
    assert (s["producto"], s["producto_total"]) == ("turcité", 300.0)  # une Turcite y turcité
    assert rp.by_product(df, "Cantidad").tolist() == [4.0, 1.0]


def test_everything_works_without_sales():
    df = rp.empty_sales()
    assert rp.stats(df) == {
        "facturacion": 0.0,
        "ventas": 0,
        "ticket": None,
        "producto": None,
        "producto_total": 0.0,
    }
    bot = pd.DataFrame({"_phone_sig": ["3415550123"], "_dt": [datetime(2026, 12, 1)]})
    assert rp.in_period(df, TODAY, TODAY).empty and rp.by_channel(df).empty
    assert rp.by_month(df, ["2026-12"]) == [0.0] and rp.sale_months(df) == []
    assert rp.with_previous_query(df, bot).empty
    assert list(rp.csv_table(df)) == rp.CSV_COLUMNS


def test_period_month_and_channel():
    df = _df(
        _sale(_item(facturado=10), fecha=date(2026, 11, 30)),
        _sale(_item(facturado=20), fecha=date(2026, 12, 1), canal="Correo"),
        _sale(_item(facturado=40), fecha=date(2026, 12, 31)),
    )
    dic = rp.in_period(df, date(2026, 12, 1), date(2026, 12, 31))
    assert dic["Facturado USD"].tolist() == [20.0, 40.0]  # ambos bordes inclusive
    assert rp.by_month(df, ["2026-10", "2026-11", "2026-12"]) == [0.0, 10.0, 60.0]
    assert rp.sale_months(df) == ["2026-12", "2026-11"]
    assert rp.by_channel(df).to_dict() == {"WhatsApp": 50.0, "Correo": 20.0}


def test_previous_query_same_day_or_before():
    phones = ["3415550123", "3514567890", "1145678901", ""]
    df = _df(*[_sale(telefono=p) for p in phones])  # todas del 20-12-26
    bot = pd.DataFrame(
        {
            "_phone_sig": ["3415550123", "3415550123", "3514567890", ""],
            "_dt": [
                datetime(2026, 12, 25),
                datetime(2026, 12, 20, 23, 50),  # el mismo día, más tarde: cuenta
                datetime(2026, 12, 21),  # después de la venta: no
                datetime(2026, 1, 1),
            ],
        }
    )
    assert rp.with_previous_query(df, bot).tolist() == [True, False, False, False]
    assert not rp.with_previous_query(df, bot.iloc[:0]).any()


def test_fmt_usd():
    assert rp.fmt_usd(12345.4) == "US$ 12.345"
    assert rp.fmt_usd(-120) == "-US$ 120"
    assert rp.fmt_usd(1234567.5, 2) == "US$ 1.234.567,50"
    assert rp.fmt_usd(-0.2) == "US$ 0"


def test_csv_table():
    df = _df(_sale(_item("B", 2, 20), telefono="3415550123"), _sale(fecha=date(2026, 12, 1)))
    out = rp.csv_table(df)
    assert list(out) == ["Fecha", "Canal", "Cliente", "Producto", "Facturado"]
    assert out["Fecha"].tolist() == ["01-12-26", "20-12-26"]
    assert out["Facturado"].sum() == rp.stats(df)["facturacion"]


def test_channels_have_colors():
    assert len(PARTS_CHANNELS) == 6 and "Derivación de otra área" in PARTS_CHANNELS
    assert len(set(PARTS_CHANNEL_COLORS.values())) == 6


# --- guardado -----------------------------------------------------------------
@pytest.fixture
def book(monkeypatch):
    b = FakeBook()
    b.install(monkeypatch)
    yield b
    sheets.read_parts_sales.clear()


def _read() -> pd.DataFrame:
    return sheets.read_parts_sales()[0]


def test_reading_does_not_create_the_tab(book):
    assert _read().empty
    assert book.tabs == {} and book.calls == []


def test_first_sale_creates_tab_in_one_request(book):
    sheets.save_parts_sale(rp.sale_rows(_sale(_item("A"), _item("=B")), NOW))
    assert len(book.calls) == 1 and book.rows[0] == rp.HEADERS
    assert _read()["Producto"].tolist() == ["A", "=B"]


def test_texts_and_numbers_keep_their_type(book):
    sheets.save_parts_sale(rp.sale_rows(_sale(telefono="3415550123"), NOW))
    row = next(r["appendCells"]["rows"][0]["values"] for r in book.calls[0] if "appendCells" in r)
    by_col = {h: c["userEnteredValue"] for h, c in zip(rp.HEADERS, row)}
    assert by_col["Telefono"] == {"stringValue": "+54 9 341 555-0123"}
    assert by_col["Fecha"] == {"stringValue": "20-12-26"}
    assert by_col["Facturado USD"] == {"numberValue": 100.0}


def test_edit_changes_adds_and_removes_in_one_request(book):
    other = rp.sale_rows(_sale(_item("Otra")), NOW)
    sheets.save_parts_sale(rp.sale_rows(_sale(_item("A"), _item("B"), _item("C")), NOW))
    sheets.save_parts_sale(other)
    df = _read()
    prev = df[df["ID venta"] != other[0]["ID venta"]]
    ids = prev["ID item"].tolist()
    # Se corrige B, se quitan A y C, y se agrega D
    sale = _sale(_item("B", 1, 999, id=ids[1]), _item("D"), id=prev["ID venta"].iloc[0])
    calls = len(book.calls)
    sheets.save_parts_sale(rp.sale_rows(sale, NOW, prev), editing=True)
    assert len(book.calls) == calls + 1
    after = _read()
    assert after["Producto"].tolist() == ["B", "Otra", "D"]
    assert after["Facturado USD"].tolist() == [999.0, 100.0, 100.0]
    assert after["ID venta"].nunique() == 2


def test_rows_are_found_by_id_after_a_manual_reorder(book):
    a, b = (rp.sale_rows(_sale(_item(p)), NOW) for p in "AB")
    sheets.save_parts_sale(a)
    sheets.save_parts_sale(b)
    _read()  # la pantalla queda con el orden viejo en caché
    book.rows[1], book.rows[2] = book.rows[2], book.rows[1]
    sheets.delete_parts_sale(a[0]["ID venta"])
    assert _read()["Producto"].tolist() == ["B"]


def test_delete_removes_the_whole_sale(book):
    rows = rp.sale_rows(_sale(_item("A"), _item("B")), NOW)
    sheets.save_parts_sale(rows)
    sheets.delete_parts_sale(rows[0]["ID venta"])
    assert _read().empty and book.rows == [rp.HEADERS]
    sheets.delete_parts_sale(rows[0]["ID venta"])  # repetirlo no rompe nada
    with pytest.raises(sheets.PartsError, match="ya no está"):
        sheets.save_parts_sale(rows, editing=True)


def test_cut_after_saving_does_not_duplicate(book):
    rows = rp.sale_rows(_sale(_item("A"), _item("B")), NOW)
    book.fail = "despues"
    sheets.save_parts_sale(rows)  # se confirma releyendo: no hay error
    again = [{**x, "Creado": "más tarde", "Modificado": "más tarde"} for x in rows]
    sheets.save_parts_sale(again)  # doble clic: no vuelve a escribir
    assert len(book.calls) == 1 and len(_read()) == 2


def test_cut_before_saving_reports_and_can_be_retried(book):
    rows = rp.sale_rows(_sale(), NOW)
    book.fail = "antes"
    with pytest.raises(ConnectionError):
        sheets.save_parts_sale(rows)
    assert len(book.calls) == 1  # no se reintenta solo
    sheets.save_parts_sale(rows)
    assert len(_read()) == 1


def test_cut_without_confirmation_then_retry_does_not_duplicate(book):
    rows = rp.sale_rows(_sale(), NOW)
    book.fail = "despues y sin red"
    with pytest.raises(sheets.PartsError, match="no se pudo confirmar"):
        sheets.save_parts_sale(rows)
    book.offline = False
    sheets.save_parts_sale(rows)
    assert len(book.calls) == 1 and len(_read()) == 1


def test_quota_error_is_reported_as_such(book):
    book.fail = "rechazo"
    with pytest.raises(gspread.exceptions.APIError) as e:
        sheets.save_parts_sale(rp.sale_rows(_sale(), NOW))
    assert sheets.is_quota_error(e.value) and book.tabs == {}


def test_unexpected_header_is_never_overwritten(book):
    foreign = [["Fecha", "Importe"], ["01-01-26", 5]]
    book.add(foreign)
    with pytest.raises(sheets.PartsError, match="cabecera"):
        sheets.read_parts_sales()
    with pytest.raises(sheets.PartsError, match="cabecera"):
        sheets.save_parts_sale(rp.sale_rows(_sale(), NOW))
    assert book.rows == foreign and book.calls == []


def _old_tab(book) -> list[dict]:
    """Pestaña creada antes de sumar el e-mail, con una venta."""
    rows = rp.sale_rows(_sale(_item("A")), NOW)
    old = [rp.OLD_HEADERS, [rows[0][h] for h in rp.OLD_HEADERS]]
    book.add(old, cols=len(rp.OLD_HEADERS))
    return rows


def test_tab_without_email_is_read_and_completed_on_save(book):
    rows = _old_tab(book)
    assert _read()["E-mail"].tolist() == [""]
    sheets.save_parts_sale(rows)  # igual a lo guardado: no escribe
    assert book.calls == []
    sheets.save_parts_sale(rp.sale_rows(_sale(_item("B"), email="b@taller.com"), NOW))
    assert len(book.calls) == 1 and book.rows[0] == rp.HEADERS
    assert _read()["E-mail"].tolist() == ["", "b@taller.com"]
    sheets.save_parts_sale([{**rows[0], "E-mail": "a@taller.com"}], editing=True)
    assert _read()["E-mail"].tolist() == ["a@taller.com", "b@taller.com"]


def test_tab_without_email_delete_and_retry(book):
    rows = _old_tab(book)
    book.fail = "despues"
    sheets.save_parts_sale([{**rows[0], "E-mail": "a@taller.com"}], editing=True)
    assert len(book.calls) == 1 and _read()["E-mail"].tolist() == ["a@taller.com"]
    rows = _old_tab(book)
    sheets.delete_parts_sale(rows[0]["ID venta"])
    assert book.rows == [rp.OLD_HEADERS]


@pytest.mark.parametrize("where", [0, 1])
def test_old_tab_with_something_else_in_the_email_column_stops(book, where):
    rows = _old_tab(book)
    values = [list(r) for r in book.rows]
    values[where].append("Notas")
    book.add(values)
    with pytest.raises(sheets.PartsError, match="cabecera"):
        sheets.save_parts_sale([{**rows[0], "E-mail": "a@taller.com"}], editing=True)
    assert book.rows == values and book.calls == []


def test_blank_tab_gets_the_header(book):
    book.add([])
    sheets.save_parts_sale(rp.sale_rows(_sale(), NOW))
    assert book.rows[0] == rp.HEADERS and len(_read()) == 1


def test_repeated_item_id_stops_the_change(book):
    rows = rp.sale_rows(_sale(), NOW)
    sheets.save_parts_sale(rows)
    book.rows.append(list(book.rows[1]))  # fila copiada a mano en la planilla
    with pytest.raises(sheets.PartsError, match="repetido"):
        sheets.delete_parts_sale(rows[0]["ID venta"])
    assert len(book.rows) == 3


def test_extra_columns_added_by_hand_survive_an_edit(book):
    sheets.save_parts_sale(rp.sale_rows(_sale(), NOW))
    book.rows[0].append("Notas")
    book.rows[1].append("llamar en enero")
    prev = _read()
    sale = _sale(_item(facturado=5, id=prev["ID item"].iloc[0]), id=prev["ID venta"].iloc[0])
    sheets.save_parts_sale(rp.sale_rows(sale, NOW, prev), editing=True)
    assert book.rows[1][-1] == "llamar en enero" and book.rows[1][8] == 5.0


def test_bitrix_import_does_not_touch_the_parts_tab():
    assert not sheets._BITRIX_TAB.match(sheets.PARTS_TAB)


# --- formato en dólares y CSV -----------------------------------------------------
def test_suggestions_most_used_first_without_spelling_variants():
    names = pd.Series(["Husillo", "Turcité", "turcite", "TURCITE", ""])
    assert rp.suggestions(names) == ["Turcité", "Husillo"]  # queda la que tiene tilde
    assert rp.suggestions(rp.empty_sales()["Cliente"]) == []


def test_charts_with_amounts():
    bars = charts.hbar(["A", "B"], [3000, 1000], "#000000", "x", fmt=rp.fmt_usd)
    tip = bars["series"][0]["data"][-1]["tooltip"]["formatter"]
    assert "US$ 3.000" in tip and "75" in tip
    pie = charts.donut(["A"], [1500], ["#000000"], "x", fmt=rp.fmt_usd)
    assert "US$ 1.500" in pie["series"][0]["data"][0]["tooltip"]["formatter"]
    line = charts.timeseries(
        ["Nov", "Dic"], [("Facturación", [1500, None], "#000000")], "x", kind="bar", fmt=rp.fmt_usd
    )
    first, hole = line["series"][0]["data"]
    assert first["value"] == 1500 and first["label"]["formatter"] == "US$ 1.500" and hole == "-"
    assert line["yAxis"]["axisLabel"] == {"show": False}
    spark = charts.sparkline(["Nov", "Dic"], [1500, None], "#000000", fmt=rp.fmt_usd)
    assert spark["xAxis"]["data"] == ["Nov - US$ 1.500", "Dic - sin datos"]


def test_amount_kpis():
    up = kpis.delta_kwargs(1500, 300, kpis.UP_GOOD, vs="vs. nov-26", fmt=rp.fmt_usd)
    assert up["delta"] == "+US$ 1.200"
    down = kpis.delta_kwargs(300, 1500, kpis.UP_GOOD, fmt=rp.fmt_usd)
    assert down["delta"] == "-US$ 1.200"  # el signo adelante define el color


def test_amount_leader():
    cur, prev = pd.Series({"Husillo": 900.0, "Turcite": 100.0}), pd.Series({"Turcite": 500.0})
    top, kw = kpis.amount_leader_kwargs(cur, prev, kpis.UP_GOOD, rp.fmt_usd, vs="vs. nov-26")
    assert (top, kw["delta"]) == ("Husillo", "+US$ 900")
    assert kw["delta_description"] == "US$ 900 · antes Turcite · vs. nov-26"
    top, kw = kpis.amount_leader_kwargs(cur, None, kpis.UP_GOOD, rp.fmt_usd)
    assert top == "Husillo" and kw["delta"] is None
    assert kpis.amount_leader_kwargs(cur.iloc[:0], prev, kpis.UP_GOOD, rp.fmt_usd)[0] == "—"


def test_csv_for_excel_adds_up_to_the_kpi():
    df = _df(_sale(_item("Perno; largo", 2, 1234.5), _item("Ñandú", 1, 0.07)), _sale())
    raw = ui.csv_bytes(rp.csv_table(df), sep=";", decimal=",", float_format="%.2f")
    assert raw.startswith(b"\xef\xbb\xbf")  # sin BOM, Excel rompe las tildes
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
    assert rows[0] == ["Fecha", "Canal", "Cliente", "Producto", "Facturado"]
    assert rows[1][3:] == ["Perno; largo", "1234,50"]
    total = sum(float(r[4].replace(",", ".")) for r in rows[1:])
    assert round(total, 2) == rp.stats(df)["facturacion"]


# --- meses del filtro -------------------------------------------------------------
def test_filter_months(monkeypatch):
    sales = _df(_sale(fecha=date(2026, 10, 5)), _sale(fecha=date(2026, 8, 5)))
    monkeypatch.setattr(periods, "now_ar", lambda: datetime(2026, 12, 1, 9))
    monkeypatch.setattr(data.st, "session_state", {})
    monkeypatch.setattr(sheets, "read_parts_sales", lambda: (sales, []))
    months, default = data.filter_months(["2026-11", "2026-10"])
    assert months == ["2026-12", "2026-11", "2026-10", "2026-08"] and default == "2026-11"
    assert data.filter_months([])[1] == "2026-12"


def test_filter_months_when_sales_cannot_be_read(monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        raise ConnectionError("sin red")

    monkeypatch.setattr(periods, "now_ar", lambda: datetime(2026, 12, 1, 9))
    monkeypatch.setattr(data.st, "session_state", {})
    monkeypatch.setattr(sheets, "read_parts_sales", boom)
    for _ in range(2):
        assert data.filter_months(["2026-11"]) == (["2026-12", "2026-11"], "2026-11")
    assert len(calls) == 1  # no insiste en cada interacción
