"""Pruebas de las funciones puras (sin Sheets ni Bitrix)."""

from datetime import datetime

import pandas as pd
import pytest

from utils import cache, geo
from utils.machinery import classify_machinery
from utils.phone_ar import (
    area_code_of,
    format_ar,
    is_foreign,
    load_localities,
    locality_of,
    province_of,
    significant_ar,
)
from views.common import clicked_province


# --- phone_ar ----------------------------------------------------------------
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("5493416868753", "+54 9 341 686-8753"),  # ejemplo del requisito
        ("https://wa.me/5491155891098", "+54 9 11 5589-1098"),
        ("3516868753", "+54 9 351 686-8753"),
        ("158995511824620", "158995511824620"),  # extranjero: sin formato
    ],
)
def test_format_ar(raw, expected):
    assert format_ar(raw) == expected


def test_significant_ar_compares_last_10_digits():
    assert significant_ar("5493416868753") == significant_ar("+54 341 686-8753") == "3416868753"
    assert significant_ar("5934987654321") == ""


@pytest.mark.parametrize(
    "raw, prov",
    [
        ("5493516868753", "Córdoba"),
        ("5491155891098", "Buenos Aires"),
        ("5493416868753", "Santa Fe"),
        ("5492974170867", "Chubut"),
        ("5934987654321", "Extranjero"),
        ("", "Sin identificar"),
        ("5492362123456", "Buenos Aires"),  # código sólo en la tabla de provincias
        ("5499991234567", "Sin verificar"),  # argentino, código inexistente
    ],
)
def test_province_of(raw, prov):
    assert province_of(raw) == prov


@pytest.mark.parametrize(
    "raw, code, loc",
    [
        ("5493416868753", "341", "Rosario"),
        ("+54 9 11 5589-1098", "11", "AMBA"),
        ("3516868753", "351", "Córdoba"),
        ("5492964123456", "2964", "Río Grande"),
        ("5492362123456", "2362", "Sin verificar"),  # no figura en el ENACOM
        ("5499991234567", "", "Sin verificar"),
        ("5934987654321", "", "Extranjero"),
        ("", "", "Sin identificar"),
    ],
)
def test_locality_of(raw, code, loc):
    assert area_code_of(raw) == code
    assert locality_of(raw) == loc


def test_localities_table_complete():
    locs = load_localities()
    assert len(locs) == 300
    assert all({"localidad", "provincia", "lat", "lon"} <= set(e) for e in locs.values())
    # Mismas provincias que el mapa
    provinces = {f["id"] for f in geo.load_provinces()["features"]}
    assert {e["provincia"] for e in locs.values()} <= provinces


def test_is_foreign():
    assert is_foreign("5934987654321")
    assert not is_foreign("5493516868753")
    assert not is_foreign("")


# --- machinery ---------------------------------------------------------------
@pytest.mark.parametrize(
    "title, cat",
    [
        ("Torno CNC Travis", "Torno CNC"),
        ("Torno paralelo", "Torno convencional"),
        ("Tornos paralelos", "Torno convencional"),
        ("Tornos CNC", "Torno CNC"),
        ("Torno paralelo CNC", "Torno CNC"),
        ("Tornos petroleros", "Torno CNC"),
        ("Fresadoras CNC", "Fresadora CNC"),
        ("Fresadoras", "Fresadora convencional"),
        ("Plegadoras y guillotinas", "Cortadora guillotina"),
        ("Centros de mecanizado", "Centro de mecanizado"),
        ("Rectificadoras planas", "Rectificadora CNC"),
        ("Láser tubo y chapa 3kW", "Cortadora láser dual"),
        ("Laser de tubo", "Cortadora de tubo láser"),
        ("Laser fibra 3015", "Cortadora de chapa láser"),
        ("Plegadora hidráulica", "Plegadora"),
        ("Sierra sin fin", "Otro / Sin clasificar"),
    ],
)
def test_classify_machinery(title, cat):
    assert classify_machinery(title) == cat


# --- cache -------------------------------------------------------------------
def _bot_df(rows):
    df = pd.DataFrame(rows)
    df["_dt"] = df["_dt"].map(lambda s: datetime.fromisoformat(s))
    for c, v in {
        "Nombre": "",
        "Area de interes": "",
        "Clasificacion interna": "",
        "Tipo de contacto": "SI_RESUMEN",
        "Fecha": "",
    }.items():
        df[c] = df[c].fillna(v) if c in df.columns else v
    df["_phone_sig"] = df["Numero"].map(significant_ar)
    return df


def test_unify_recent_collapses_same_number_same_month():
    df = _bot_df(
        [
            {
                "Numero": "+54 9 351 686-8753",
                "_dt": "2026-10-01 10:00:00",
                "Resumen general": "A",
                "Nombre": "Juan",
            },
            {"Numero": "+54 9 351 686-8753", "_dt": "2026-10-20 10:00:00", "Resumen general": "B"},
            {"Numero": "+54 9 351 686-8753", "_dt": "2026-11-02 10:00:00", "Resumen general": "C"},
        ]
    )
    out = cache.unify_recent(df)
    assert len(out) == 2
    octubre = out[out["_dt"].map(lambda d: d.month) == 10].iloc[0]
    assert octubre["Resumen general"].startswith("B")
    assert "A" in octubre["Resumen general"]
    assert octubre["Nombre"] == "Juan"


def test_unify_recent_foreign_numbers():
    """Los extranjeros no tienen dígitos significativos: se unifican por el
    número completo. Sin número no se pueden agrupar."""
    rows = [
        {"Numero": n, "_dt": f"2026-10-0{i} 10:00:00", "Resumen general": str(i)}
        for i, n in enumerate(["34612345678", "+34612345678", "", "", "34699999999"], start=1)
    ]
    out = cache.unify_recent(_bot_df(rows))
    assert out["Resumen general"].tolist() == ["2\n---\n[previos]\n1", "3", "4", "5"]
    assert set(out["_phone_sig"]) == {""}


def _raw_reports(dates):
    from utils.bot_report import SOURCE_COLUMNS

    rows = [
        [d, f"549341000000{i}", "", "", "", "", "Torno", "", "", ""] for i, d in enumerate(dates)
    ]
    return pd.DataFrame(rows, columns=SOURCE_COLUMNS)


@pytest.mark.parametrize("bad", ["", "basura", None, "Fecha"])
def test_report_without_date_does_not_stop_the_load(bad):
    df = cache.clean_source(_raw_reports([bad, "2026-12-03 10:00:00"]))
    assert df["Fecha"].tolist() == ["", "03-12-26"]
    assert len(cache.unify_recent(df)) == 2
    assert cache.available_year_months(df) == ["2026-12"]
    assert len(cache.filter_by_year_month(df, "2026-12")) == 1
    assert cache.available_year_months(cache.clean_source(_raw_reports([bad]))) == []


@pytest.mark.parametrize(
    "value",
    [
        "2026-12-03 13:20:00",
        "2026-12-03 13:20",
        "2026-12-03T13:20:00",
        "2026-12-03T13:20:00Z",
        "03/12/2026 13:20:00",
        "03/12/2026 13:20",
        "03-12-2026 13:20",
        "3/12/2026 13:20",
    ],
)
def test_report_date_is_day_first(value):
    assert cache._parse_dt(value) == datetime(2026, 12, 3, 13, 20)


def test_apply_auto_rules_order():
    df = _bot_df(
        [
            {"Numero": "+593987654321", "_dt": "2026-10-01 10:00:00", "Resumen general": ""},
            {"Numero": "+54 9 351 686-8753", "_dt": "2026-10-01 10:00:00", "Resumen general": ""},
            {
                "Numero": "+54 9 341 111-2222",
                "_dt": "2026-10-01 10:00:00",
                "Resumen general": "",
                "Tipo de contacto": "SI_RESUMEN_G2",
            },
            {"Numero": "+54 9 11 5589-1098", "_dt": "2026-10-01 10:00:00", "Resumen general": ""},
        ]
    )
    out = cache.apply_auto_rules(df, {"3516868753", "3411112222"})
    assert out["Clasificacion interna"].tolist() == [
        cache.SIN_INTERES,
        cache.DERIVADO_BITRIX,
        cache.DERIVADO_TECNICA,
        cache.SIN_CLASIFICAR,
    ]


@pytest.mark.parametrize(
    "area, bucket",
    [
        ("Repuestos", cache.AREA_REPUESTOS),
        ("Venta de máquinas", cache.AREA_MAQUINAS),
        ("Asistencia técnica", cache.AREA_TECNICA),
        ("", cache.AREA_NO_IDENTIFICADA),
    ],
)
def test_area_bucket(area, bucket):
    assert cache.area_bucket(area) == bucket


# --- geo ---------------------------------------------------------------------
def test_zone_counts_groups_small_zones_under_10_percent():
    zones = pd.Series(
        ["Córdoba"] * 60
        + ["Santa Fe"] * 30
        + ["Salta"] * 4
        + ["Jujuy"] * 3
        + ["Chaco"] * 2
        + ["Extranjero"] * 1
    )
    out = geo.zone_counts(zones)
    # Extranjero 1 + Chaco 2 + Jujuy 3 = 6 % < 10 %; sumar Salta llegaría a 10 %
    assert out["Zona"].tolist() == ["Córdoba", "Santa Fe", "Salta", "Otros"]
    assert out.set_index("Zona").loc["Otros", "Cantidad"] == 6
    assert out["Cantidad"].sum() == 100


def test_zone_counts_keeps_single_small_zone():
    zones = pd.Series(["Córdoba"] * 95 + ["Salta"] * 5)
    assert geo.zone_counts(zones)["Zona"].tolist() == ["Córdoba", "Salta"]


def test_top_province_ignores_foreign_and_unknown():
    zones = pd.Series(["Extranjero"] * 5 + ["Sin identificar"] * 4 + ["Córdoba"] * 2)
    assert geo.top_province(zones) == ("Córdoba", 2)


# --- mejoras oct-19 ------------------------------------------------------------
@pytest.mark.parametrize(
    "title, cat",
    [
        ("Centro de torneado DMTG", "Torno CNC"),
        ("Torno C.N.C. 500", "Torno CNC"),
        ("VMC 850", "Centro de mecanizado"),
        ("Fresa CNC", "Fresadora CNC"),
        ("Cizalla hidráulica", "Cortadora guillotina"),
        ("Dobladora de caños", "Curvadora de tubos"),
        ("Tronzadora de caños", "Cortadora de caños a disco"),
        ("Taladro radial", "Centro de perforado"),
        ("Mandrinadora", "Alesadora"),
        ("Cortadora laser de caños", "Cortadora de tubo láser"),
    ],
)
def test_classify_machinery_synonyms(title, cat):
    assert classify_machinery(title) == cat


# Sinónimos tomados de los aliases del vault de Obsidian (Maquinas/)
@pytest.mark.parametrize(
    "title, cat",
    [
        ('Torno slant bed 8"', "Torno CNC"),
        ("Torno tipo suizo 32 mm", "Torno CNC"),
        ('Torno petrolero 9" pasaje', "Torno CNC"),
        ("Torno petrolero convencional", "Torno convencional"),
        ("Torno pesado 630", "Torno convencional"),
        ("VTL 1600", "Torno CNC"),
        ("Centro de maquinado 5 ejes", "Centro de mecanizado"),
        ("Drill tap 600", "Centro de perforado"),
        ("Fresadora a control numérico", "Fresadora CNC"),
        ("Fresadora tipo Bridgeport", "Fresadora convencional"),
        ("Mandriladora horizontal", "Alesadora"),
        ("Boring mill 110", "Alesadora"),
        ("Brochadora hidráulica", "Brochadora"),
        ("Surface grinder 618", "Rectificadora CNC"),
        ("Tube bender CNC", "Curvadora de tubos"),
    ],
)
def test_classify_machinery_vault_aliases(title, cat):
    assert classify_machinery(title) == cat


def test_short_labels_trim_and_keep_unique():
    from utils.styling import short_labels

    out = short_labels(
        [
            "Sin respuesta inicial (el interesado no responde ante el primer intento de contacto)",
            "Proyecto suspendido.",
            "Extraccion de informacion para comparar con competencia",
            "Extraccion de informacion para comprar China directo",
        ]
    )
    assert out[0] == "Sin respuesta inicia…"
    assert out[1] == "Proyecto suspendido"
    assert all(len(x) <= 25 for x in out)  # 20 + "…" + sufijo " (2)"
    assert len(set(out)) == len(out)


def test_attach_deal_names():
    df = pd.DataFrame({"_phone_sig": ["3516868753", "1155891098", ""]})
    lookup = pd.DataFrame({"_phone_sig": ["3516868753"], "Negocio": ["Torno CNC Travis"]})
    assert cache.attach_deal_names(df, lookup)["Negocio"].tolist() == ["Torno CNC Travis", "", ""]


def test_province_map_only_active_provinces():
    zones = pd.Series(["Córdoba"] * 3 + ["Buenos Aires"] * 5 + ["Extranjero"] * 2)
    counts = geo.zone_counts(zones, threshold=0)
    fig = geo.province_map(counts, len(zones))
    choro, labels = fig.data
    assert sorted(choro.locations) == ["Buenos Aires", "Córdoba"]
    assert sorted(labels.text) == ["30,0 %", "50,0 %"]
    assert "Extranjero: 2 consultas (20,0 %)" in geo.outside_map_note(counts, len(zones))
    # El nombre de la provincia viaja en customdata para identificar el clic
    assert [cd[0] for cd in choro.customdata] == list(choro.locations)


def test_clicked_province():
    locations = ["Buenos Aires", "Córdoba"]
    by_name = {"selection": {"points": [{"curve_number": 0, "customdata": ["Córdoba", "30 %"]}]}}
    by_index = {"selection": {"points": [{"curve_number": 0, "point_index": 0}]}}
    label = {"selection": {"points": [{"curve_number": 1, "point_index": 0}]}}
    assert clicked_province(by_name, locations) == "Córdoba"
    assert clicked_province(by_index, locations) == "Buenos Aires"
    assert clicked_province(label, locations) is None
    assert clicked_province(None, locations) is None
    assert clicked_province({"selection": {"points": []}}, locations) is None


def test_locality_counts_within_province():
    zones = pd.Series(["Santa Fe"] * 4 + ["Córdoba"] * 2 + ["Santa Fe"])
    locs = pd.Series(["Rosario"] * 3 + ["Rafaela"] + ["Córdoba"] * 2 + ["Sin verificar"])
    t = geo.locality_counts(zones, locs, "Santa Fe")
    assert t["Localidad"].tolist() == ["Rosario", "Rafaela", "Sin verificar"]
    assert t["Cantidad"].tolist() == [3, 1, 1]
    assert t["%"].tolist() == [60.0, 20.0, 20.0]  # sobre el total de la provincia
    assert geo.locality_counts(zones, locs, "Salta").empty


def test_locality_map_political_with_callouts():
    t = pd.DataFrame({"Localidad": ["Rosario", "Rafaela", "Sin verificar"], "Cantidad": [3, 1, 1]})
    fig = geo.locality_map(t, "Santa Fe", height=420)
    by_name = {tr.type: [] for tr in fig.data}
    for tr in fig.data:
        by_name[tr.type].append(tr)
    neighbors, depts, outline = by_name["choropleth"]
    assert "Santa Fe" not in neighbors.locations and "Córdoba" in neighbors.locations
    assert len(depts.locations) == 19  # departamentos de Santa Fe (IGN)
    assert list(outline.locations) == ["Santa Fe"]
    bubbles = next(tr for tr in by_name["scattergeo"] if tr.customdata is not None)
    assert [cd[0] for cd in bubbles.customdata] == ["Rosario", "Rafaela"]  # sin "Sin verificar"
    texts = [x for tr in by_name["scattergeo"] if tr.mode == "text" for x in tr.text]
    assert "<b>Rosario</b> 60,0 %" in texts and "<b>Rafaela</b> 20,0 %" in texts
    arrows = next(tr for tr in by_name["scattergeo"] if tr.marker.symbol == "arrow")
    assert len(arrows.lon) == 2
    assert fig.layout.geo.fitbounds is False
    assert "Sin verificar" in geo.outside_locality_note(t, "Santa Fe")
    assert not geo.locality_map(t, "Provincia inexistente").data


def test_callout_layout_spreads_labels():
    # Tres burbujas casi a la misma altura del lado derecho: las etiquetas
    # quedan separadas al menos un renglón y fuera de la provincia
    box = (-62.0, -33.0, -60.0, -28.0)
    bubbles = [(-60.5, -30.0, 12), (-60.6, -30.05, 10), (-60.4, -29.98, 14)]
    labels, frame, scale = geo._callout_layout(bubbles, box, 420)
    ys = sorted(y for _, y, _ in labels)
    assert all(b - a >= geo.LINE_PX / scale - 1e-9 for a, b in zip(ys, ys[1:]))
    assert all(side == "right" and lon > box[2] for lon, _, side in labels)
    # Encuadre: a lo sumo FRAME_ASPECT_MAX veces más ancho que alto
    x0, y0, x1, y1 = frame
    assert (x1 - x0) / (y1 - y0) <= geo.FRAME_ASPECT_MAX + 1e-9


def test_arrow_touches_bubble_edge():
    # Etiqueta a la izquierda: la flecha apunta a la derecha (90°) y su
    # centro queda a radio + media flecha del centro de la burbuja
    lon, y, angle = geo._arrow(0.0, 0.0, 10.0, 0.0, radius_px=10, scale=2.0)
    assert angle == pytest.approx(90.0)
    assert (10.0 - lon) * 2.0 == pytest.approx(10 + geo.ARROW_PX / 2)
    assert y == pytest.approx(0.0)


def test_departments_cover_all_provinces():
    depts = geo.load_departments()
    provinces = {f["id"] for f in geo.load_provinces()["features"]}
    assert set(depts) == provinces
    assert len(depts["Buenos Aires"]["features"]) == 135 + 15  # partidos + comunas de CABA


def test_geojson_has_all_provinces():
    names = {f["id"] for f in geo.load_provinces()["features"]}
    assert len(names) == 23 and {"Buenos Aires", "Tierra del Fuego", "Córdoba"} <= names


# --- fuentes ------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw, canon",
    [
        ("Email", "Correo"),
        ("correo electrónico", "Correo"),
        ("WhatsApp", "WhatsApp"),
        ("Recomendación", "Por Recomendación"),
        ("Sitio web", "Sitio Web"),
        ("Redes sociales", "RRSS"),
        ("Derivación de otra área", "Derivación de otra area"),
        ("CLIENTE EXISTENTE", "Cliente existente"),
        ("", "Sin fuente"),
        (None, "Sin fuente"),
        ("Feria", "Feria"),
        ("OTROS", "Otro"),
        ("Casa Matriz", "Casa matriz"),
        ("impulso de ventas", "Impulso de venta"),
    ],
)
def test_canonical_source(raw, canon):
    from utils.branding import canonical_source

    assert canonical_source(raw) == canon


def test_source_colors_static():
    from utils.branding import COTEAR_GRAY, SOURCE_COLORS, SOURCE_ORDER, source_color

    assert set(SOURCE_ORDER) == set(SOURCE_COLORS)
    assert len(set(SOURCE_COLORS.values())) == len(SOURCE_COLORS)
    assert source_color("Otra cosa") == COTEAR_GRAY
    assert source_color("Sin fuente") == COTEAR_GRAY
    assert COTEAR_GRAY not in SOURCE_COLORS.values()


# --- motivos de baja ----------------------------------------------------------
def test_canonical_motivo_strips_explanation():
    from utils.branding import canonical_motivo

    assert (
        canonical_motivo(
            "Sin respuesta inicial (el interesado no responde ante el primer intento de contacto)"
        )
        == "Sin respuesta inicial"
    )
    assert canonical_motivo("  precio alto ") == "Precio alto"
    assert canonical_motivo(None) == "" and canonical_motivo("") == ""


def test_motivo_colors_fixed_and_stable():
    from utils.branding import motivo_color

    assert motivo_color("Sin respuesta inicial") == motivo_color("SIN RESPUESTA INICIAL")
    assert motivo_color("Necesidad de producto no comercializado") == motivo_color(
        "Necesidad de producto"
    )
    assert motivo_color("Motivo nuevo") == motivo_color("Motivo nuevo")


# --- gráficos nuevos ----------------------------------------------------------
def test_donut_equal_values_same_percent():
    import json

    from utils import charts

    opt = charts.donut(
        ["a", "b", "c", "d", "e", "f", "g"], [3, 1, 1, 1, 1, 0, 0], ["#01498E"] * 7, "x"
    )
    labels = [d["label"]["formatter"] for d in opt["series"][0]["data"]]
    assert labels[1] == labels[2] == labels[3] == labels[4] == "14,3 %"
    json.dumps(opt)


def test_donut_legend_right_and_percent_layout():
    from utils import charts

    opt = charts.donut(
        ["DERIVADO A BITRIX", "NECESIDAD INCOMPATIBLE"],
        [3, 1],
        ["#11734B", "#E67E22"],
        "x",
        width=480,
        height=400,
        label_width=170,
    )
    legend, serie = opt["legend"], opt["series"][0]
    assert legend["orient"] == "vertical" and legend["right"] == 8
    assert legend["textStyle"]["overflow"] == "break"
    # En %: la torta escala igual en la tarjeta y en la descarga
    assert all(str(r).endswith("%") for r in serie["radius"])
    cx = int(serie["center"][0].rstrip("%"))
    assert 25 <= cx < 50  # a la izquierda, libre de la leyenda


def test_wrap_label_two_lines():
    from utils import charts

    assert charts.wrap_label("Torno CNC", 20) == "Torno CNC"
    assert charts.wrap_label("Cotizado aguardando devolución", 20) == (
        "Cotizado aguardando\ndevolución"
    )
    # Segundo renglón demasiado largo: termina en "…"
    assert charts.wrap_label("Derivación de otra area muy larga", 12) == "Derivación\nde otra are…"
    # Una sola palabra larga: corte a la fuerza
    assert charts.wrap_label("Electroerosionadora", 10) == "Electroero\nsionadora"


def test_hbar_wraps_long_names():
    from utils import charts

    opt = charts.hbar(["Derivación de otra area"], [1], "#01498E", "x", label_width=100)
    assert opt["yAxis"]["data"] == ["Derivación de\notra area"]
    assert "Derivación de otra area<br/>" in opt["series"][0]["data"][0]["tooltip"]["formatter"]


def test_bottom_legend_equal_columns():
    from utils import charts

    stages = ["Pendiente de cotizar", "Cotizado aguardando devolución", "En negociación"]
    opt = charts.stacked_bars(["x"], [(s, [1], "#01498E") for s in stages], "f", width=600)
    style = opt["legend"]["textStyle"]
    assert style["width"] == int(charts.CHAR_W * len(stages[1]) + 2)  # el más largo
    assert style["overflow"] == "truncate"
    assert charts.legend_rows(stages, 1000) == 1
    assert charts.legend_rows(stages, 450) == 2  # 2 por fila
    assert charts.legend_rows(stages, 100) == 3  # nunca 0 por fila


def test_funnel_keeps_order_and_percent_of_first():
    from utils import charts

    opt = charts.funnel(["A", "B"], [10, 4], ["#01498E", "#11734B"], "x")
    s = opt["series"][0]
    assert s["sort"] == "none"
    assert "40,0 %" in s["data"][1]["label"]["formatter"]


def test_fmt_dec_uses_decimal_comma():
    from utils import charts

    assert charts.fmt_dec(14.26) == "14,3"
    assert charts.fmt_dec(3) == "3,0"
    assert charts.pct_label(52.5) == "52,5 %"


def test_stacked_bars_percent_within_each_column():
    from utils import charts

    opt = charts.stacked_bars(
        ["Torno", "Fresa"],
        [("A", [1, 3], "#01498E"), ("B", [2, 1], "#11734B")],
        "x",
    )
    a, b = (s["data"] for s in opt["series"])
    assert a[0]["value"] == 1.0  # la altura sigue siendo la cantidad
    assert [a[0]["label"]["formatter"], b[0]["label"]["formatter"]] == ["33,3 %", "66,7 %"]
    assert [a[1]["label"]["formatter"], b[1]["label"]["formatter"]] == ["75,0 %", "25,0 %"]
    assert a[0]["tooltip"]["formatter"] == "Torno<br/>A: 1 (33,3 %)"
    assert opt["tooltip"]["trigger"] == "item"


def test_stacked_bars_single_series_percent_of_total():
    from utils import charts

    opt = charts.stacked_bars(
        ["Máquinas", "Repuestos", "Servicio Técnico", "No identificado"],
        [("Derivación interna", [19, 4, 3, 1], "#01498E")],
        "x",
    )
    labels = [d["label"]["formatter"] for d in opt["series"][0]["data"]]
    assert labels == ["70,4 %", "14,8 %", "11,1 %", "3,7 %"]


def test_stacked_bars_zero_without_label():
    from utils import charts

    opt = charts.stacked_bars(["x", "y"], [("A", [1, 0], "#01498E")], "f")
    assert opt["series"][0]["data"][1]["label"] == {"show": False}


def test_hbar_percent_labels_and_count_tooltip():
    from utils import charts

    opt = charts.hbar(["A", "B"], [3, 1], "#01498E", "f")
    data = opt["series"][0]["data"]  # de abajo hacia arriba
    assert [d["label"]["formatter"] for d in data] == ["25,0 %", "75,0 %"]
    assert data[1]["tooltip"]["formatter"] == "A<br/>3 (75,0 %)"


def test_heatmap_zero_cells_blank_and_tooltips():
    from utils import charts

    opt = charts.heatmap(["0h", "1h"], ["Lun"], [(0, 0, 0), (1, 0, 3)], "x", tooltips=["t0", "t1"])
    data = opt["series"][0]["data"]
    assert data[0]["value"][2] == "-" and data[1]["value"][2] == 3.0
    assert data[1]["tooltip"]["formatter"] == "t1"


# --- tendencias ---------------------------------------------------------------
def test_leader_trend_follows_current_leader():
    import pandas as pd

    from utils.trends import leader_trend

    months = [pd.Series(["A", "B", "B"]), None, pd.Series(["A", "A", "B"])]
    assert leader_trend(months) == [1, None, 2]


def test_top_with_others_groups_rest():
    import pandas as pd

    from utils.trends import OTHERS, top_with_others

    p = pd.DataFrame({"x": [9, 8, 7, 6, 5, 4, 3, 2]}, index=list("abcdefgh"))
    out = top_with_others(p, 6)
    assert list(out.index) == list("abcdef") + [OTHERS]
    assert out.loc[OTHERS, "x"] == 5
    small = top_with_others(p.iloc[:7], 6)  # sobra una sola: se muestra con su nombre
    assert OTHERS not in small.index


def test_daily_counts_and_weekday_hour():
    from datetime import date, datetime

    import pandas as pd

    from utils.trends import daily_counts, weekday_hour_cells

    dts = pd.Series(
        [
            datetime(2026, 9, 7, 10, 5),
            datetime(2026, 9, 7, 10, 50),
            datetime(2026, 9, 8, 23, 0),
            None,
        ]
    )
    days, counts = daily_counts(dts, "2026-09", today=date(2026, 10, 1))
    assert len(days) == 30 and counts[6] == 2 and counts[7] == 1
    cells = {(h, wd): v for h, wd, v in weekday_hour_cells(dts)}
    assert len(cells) == 7 * 24
    assert cells[(10, 0)] == 2 and cells[(23, 1)] == 1  # 7-sep-26 es lunes
    days, _ = daily_counts(dts, "2026-10", today=date(2026, 10, 23))
    assert len(days) == 23  # mes en curso: hasta hoy


# --- embudo -------------------------------------------------------------------
def test_stage_rank_lost_after_quote():
    from utils.funnel import stage_rank

    assert stage_rank("Pendiente de cotizar") == 1
    assert stage_rank("Cotizado aguardando devolución") == 2
    assert stage_rank("En negociación") == 3
    assert stage_rank("Cerrado Ganado") == 5
    assert stage_rank("Cerrado Perdido", "En negociacion") == 3
    assert stage_rank("Cerrado Perdido, motivo?", "Pendiente de cotizar") == 1


def test_funnel_counts_uses_most_advanced_deal():
    import pandas as pd

    from utils.funnel import funnel_counts, match_deals

    consultas = pd.DataFrame(
        {
            "Clasificacion interna": [
                "DERIVADO A BITRIX",
                "DERIVADO A BITRIX",
                "SIN INTERES",
                "DERIVADO A BITRIX",
            ],
            "_phone_sig": ["111", "222", "333", "444"],
        }
    )
    deals = pd.DataFrame(
        {
            "_phone_sig": ["111", "111", "222"],
            "Nombre negocio": ["Torno", "Torno 2", "Plegadora"],
            "Etapa": ["Pendiente de cotizar", "Cerrado Ganado", "Cerrado Perdido"],
            "Etapa anterior": ["", "", "Cotizado aguardando devolución"],
        }
    )
    matched = match_deals(consultas, deals)
    assert funnel_counts(consultas, matched) == [4, 3, 2, 1]
    assert matched.set_index("_phone_sig").loc["111", "Negocio Bitrix"] == "Torno 2"


# --- semestre y mini línea -----------------------------------------------------
def test_semester_bounds_and_previous():
    from datetime import date

    from utils.periods import period_label, previous_period, semester_bounds

    assert semester_bounds(2026, 1) == (date(2026, 1, 1), date(2026, 6, 30))
    assert semester_bounds(2026, 2) == (date(2026, 7, 1), date(2026, 12, 31))
    assert previous_period(date(2026, 7, 1), date(2026, 12, 31), "Semestre") == (
        date(2026, 1, 1),
        date(2026, 6, 30),
    )
    assert previous_period(date(2026, 1, 1), date(2026, 6, 30), "Semestre") == (
        date(2025, 7, 1),
        date(2025, 12, 31),
    )
    assert period_label(date(2026, 7, 1), date(2026, 12, 31), "Semestre") == "S2 2026"


def test_sparkline_smooth_tooltip_and_gaps():
    import json

    from utils import charts

    opt = charts.sparkline(["May", "Jun", "Jul"], [None, 72, 52.5], "#21C354", unit=" %")
    s = opt["series"][0]
    assert s["smooth"] and s["data"] == ["-", 72, 52.5]
    assert opt["tooltip"]["formatter"] == "{b}"
    assert opt["xAxis"]["data"] == ["May - sin datos", "Jun - 72 %", "Jul - 52,5 %"]
    assert "toolbox" not in opt
    json.dumps(opt)


def test_timeseries_lines_are_smooth():
    from utils import charts

    opt = charts.timeseries(["a", "b"], [("x", [1, 2], "#000000")], "f")
    assert opt["series"][0]["smooth"]


def test_leader_by_month():
    from datetime import datetime

    import pandas as pd

    from utils.trends import leader_by_month

    dts = pd.Series(
        [datetime(2026, 8, 3), datetime(2026, 8, 9), datetime(2026, 8, 20), datetime(2026, 9, 1)]
    )
    src = pd.Series(["WhatsApp", "RRSS", "WhatsApp", "Correo"])
    out = leader_by_month(dts, src, ["2026-07", "2026-08", "2026-09"])
    assert out == [("—", 0, 0), ("WhatsApp", 2, 3), ("Correo", 1, 1)]


def test_leader_bars():
    from utils import charts

    leaders = [("—", 0, 0), ("WhatsApp", 2, 3), ("Correo", 1, 1), ("WhatsApp", 4, 8)]
    opt = charts.leader_bars(
        ["Jul", "Ago", "Sep", "Oct"], leaders, {"WhatsApp": "#11734B", "Correo": "#E67E22"}, "f"
    )
    assert [s["name"] for s in opt["series"]] == ["WhatsApp", "Correo"]
    wa = opt["series"][0]
    assert wa["itemStyle"]["color"] == "#11734B"
    assert wa["data"][0] == "-" and wa["data"][2] == "-"
    assert wa["data"][3]["value"] == 4.0
    assert "4 de 8 (50,0 %)" in wa["data"][3]["tooltip"]["formatter"]
    assert wa["data"][3]["label"]["formatter"] == "50,0 %"


def test_weekday_counts():
    from datetime import date, datetime

    import pandas as pd

    from utils.trends import weekday_counts

    dts = pd.Series(
        [
            datetime(2026, 9, 7, 10, 5),
            datetime(2026, 9, 14, 9, 0),
            datetime(2026, 9, 8, 23, 0),
            None,
        ]
    )
    totals, n_days = weekday_counts(dts, "2026-09", today=date(2026, 10, 1))
    assert totals == [2, 1, 0, 0, 0, 0, 0]  # 7 y 14-sep-26 son lunes
    assert sum(n_days) == 30 and n_days[0] == 4 and n_days[1] == 5
    _, n_days = weekday_counts(dts, "2026-10", today=date(2026, 10, 3))
    assert sum(n_days) == 3  # mes en curso: hasta hoy


# --- campañas de anuncios -----------------------------------------------------
@pytest.mark.parametrize(
    "origin, network, campaign",
    [
        ("Anuncio de Instagram, campaña tornos convencionales", "Instagram", "Torno convencional"),
        ("Anuncio de Facebook, campaña de tornos convencionales", "Facebook", "Torno convencional"),
        ("Anuncio de Facebook, tornos convencionales", "Facebook", "Torno convencional"),
        ("Anuncio de instagram, campaña cortadoras láser", "Instagram", "Cortadora láser"),
        ("Anuncio de Facebook, campaña corte láser", "Facebook", "Cortadora láser"),
        ("Anuncio de Facebook, campaña centros de mecanizado", "Facebook", "Centro de mecanizado"),
        ("Anuncio de Facebook, campaña del torno Topway", "Facebook", "Torno Topway"),
        ("Anuncio de Facebook, campaña torno CNC topway", "Facebook", "Torno CNC Topway"),
        ("Anuncio de Facebook", "Facebook", "Sin campaña"),
        ("Anuncio de TikTok, campaña plegadoras", "Otra", "Plegadora"),
        ("Recomendación de un cliente", "", ""),
        ("", "", ""),
        (None, "", ""),
    ],
)
def test_campaign_from_origin(origin, network, campaign):
    from utils.campaigns import ad_network, campaign_name

    assert ad_network(origin) == network
    assert campaign_name(origin) == campaign


def test_campaign_laser_always_accented():
    from utils.campaigns import campaign_name

    assert campaign_name("Anuncio de Facebook, campaña tubo laser") == "Tubo láser"
    assert campaign_name("Anuncio de Facebook, campaña tubos LÁSER") == "Tubo láser"
    assert campaign_name("Anuncio de Facebook, campaña láser CNC") == "Láser CNC"


def test_unify_spelling_joins_accent_variants():
    from utils.campaigns import unify_spelling

    s = pd.Series(
        ["Plegadora hidraulica", "Plegadora hidraulica", "Plegadora hidráulica", "", "Torno"]
    )
    assert unify_spelling(s).tolist() == [
        "Plegadora hidráulica",
        "Plegadora hidráulica",
        "Plegadora hidráulica",
        "",
        "Torno",
    ]


# --- origen del negocio de cada derivada ----------------------------------------
def test_deal_origin():
    from utils import funnel

    matched = pd.DataFrame(
        {"_phone_sig": ["1", "2", "3", ""], "_dt": pd.to_datetime(["2026-11-20"] * 4)}
    )
    deals = pd.DataFrame(
        {
            # El 1 tiene uno viejo y otro del mes, anterior al último reporte
            "_phone_sig": ["1", "1", "2", ""],
            "_cre_dt": pd.to_datetime(["2026-03-01", "2026-11-05", "2026-10-31", "2026-11-02"]),
        }
    )
    assert funnel.deal_origin(matched, deals).tolist() == [
        funnel.DEAL_NEW,
        funnel.DEAL_PREVIOUS,
        funnel.DEAL_MISSING,
        funnel.DEAL_MISSING,
    ]
    assert funnel.deal_origin(matched.iloc[:0], deals).empty
