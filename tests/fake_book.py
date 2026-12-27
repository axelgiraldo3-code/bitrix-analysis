"""Libro de Google Sheets en memoria para probar las ventas de repuestos.

Aplica los mismos pedidos que recibe la API (todo o nada) y puede simular un
corte antes o después de guardar."""

import copy
import time
from types import SimpleNamespace

import gspread

from utils import sheets


class FakeBook:
    """Libro en memoria: aplica cada ``batch_update`` entero o nada."""

    def __init__(self):
        self.tabs: dict[str, dict] = {}  # título → {"id", "cols", "rows"}
        self.calls: list[list[dict]] = []
        self.fail = ""  # "antes" / "despues" de guardar, "rechazo" (429)
        self.offline = False

    def install(self, monkeypatch) -> None:
        """Reemplaza el libro destino real por éste."""
        monkeypatch.setattr(sheets, "_open_dest", lambda: self)
        monkeypatch.setattr(sheets, "_PARTS_CHECK_DELAY_SEC", 0)
        # Sólo en ``sheets``: el módulo ``time`` lo usa también Streamlit
        no_wait = SimpleNamespace(sleep=lambda s: None, time=time.time, monotonic=time.monotonic)
        monkeypatch.setattr(sheets, "time", no_wait)
        sheets.read_parts_sales.clear()

    def add(self, rows: list[list], cols: int = 26) -> None:
        self.tabs[sheets.PARTS_TAB] = {"id": 7, "cols": cols, "rows": copy.deepcopy(rows)}

    @property
    def rows(self) -> list[list]:
        return self.tabs[sheets.PARTS_TAB]["rows"]

    def worksheet(self, title):
        if self.offline:
            raise ConnectionError("sin red")
        if title not in self.tabs:
            raise gspread.WorksheetNotFound(title)
        return FakeTab(self.tabs[title])

    def batch_update(self, body):
        mode, self.fail = self.fail, ""
        self.calls.append(body["requests"])
        if mode == "rechazo":
            raise api_error(429)
        if mode == "antes":
            raise ConnectionError("corte antes de guardar")
        tabs = copy.deepcopy(self.tabs)
        for req in body["requests"]:
            ((kind, r),) = req.items()
            self._apply(tabs, kind, r)
        self.tabs = tabs
        if mode in ("despues", "despues y sin red"):
            self.offline = mode.endswith("sin red")
            raise ConnectionError("corte después de guardar")

    @staticmethod
    def _apply(tabs, kind, r):
        def cells(row):
            return [next(iter(c["userEnteredValue"].values())) for c in row["values"]]

        def tab(sheet_id):
            return next(t for t in tabs.values() if t["id"] == sheet_id)

        def by_id(sheet_id, width=0):
            assert width <= tab(sheet_id)["cols"], "escribe fuera de la hoja"
            return tab(sheet_id)["rows"]

        if kind == "addSheet":
            p = r["properties"]
            assert p["title"] not in tabs
            tabs[p["title"]] = {
                "id": p["sheetId"],
                "cols": p["gridProperties"]["columnCount"],
                "rows": [],
            }
        elif kind == "appendDimension":
            assert r["dimension"] == "COLUMNS"
            tab(r["sheetId"])["cols"] += r["length"]
        elif kind == "updateCells":
            new, i = cells(r["rows"][0]), r["start"]["rowIndex"]
            rows = by_id(r["start"]["sheetId"], len(new))
            rows.extend([] for _ in range(i + 1 - len(rows)))
            rows[i] = new + rows[i][len(new) :]
        elif kind == "appendCells":
            new = [cells(row) for row in r["rows"]]
            by_id(r["sheetId"], max(map(len, new))).extend(new)
        elif kind == "deleteDimension":
            g = r["range"]
            del by_id(g["sheetId"])[g["startIndex"] : g["endIndex"]]
        else:
            raise AssertionError(kind)


class FakeTab:
    def __init__(self, tab):
        self.id, self.col_count, self._rows = tab["id"], tab["cols"], tab["rows"]

    def get_all_values(self, value_render_option=None):
        assert value_render_option == "UNFORMATTED_VALUE"
        return copy.deepcopy(self._rows)


def api_error(status):
    class _Resp:
        status_code = status
        text = "error"

        def json(self):
            return {"error": {"code": status, "message": "error", "status": "X"}}

    return gspread.exceptions.APIError(_Resp())
