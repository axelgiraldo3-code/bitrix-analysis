"""Página "Ventas de repuestos": carga manual y análisis de las ventas de
repuestos del período, en dólares con IVA incluido.

No depende del bot: si no se puede leer, abre igual sin la columna "Consulta
previa". Los formularios se abren según ``st.session_state`` (``FORM`` y
``DELETE``) y sólo se cierran con sus botones, así un error al guardar o un
clic afuera no borran lo cargado."""

from __future__ import annotations

import zlib

import pandas as pd
import streamlit as st

from utils import charts, data, kpis, periods, repuestos, sheets, ui
from utils.branding import COTEAR_BLUE, COTEAR_GRAY, PARTS_CHANNEL_COLORS, PARTS_CHANNELS
from utils.repuestos import fmt_usd
from views.common import period_filter, period_vs

TYPE_PIE = ":material/donut_large:"
TYPE_BAR = ":material/align_horizontal_left:"
MODE_AMOUNT, MODE_UNITS = "Facturación", "Unidades"
TOP_PRODUCTS = 10
CHART_H = 380
EVOL_H = 300
FORM, DELETE = "_parts_form", "_parts_delete"


def _styled(df: pd.DataFrame):
    """Importes, unidades y % con formato argentino. Los valores siguen siendo
    números: la tabla se ordena bien."""
    formats = {
        "Facturado": lambda v: fmt_usd(v, 2),
        "Facturado USD": lambda v: fmt_usd(v, 2),
        "Cantidad": "{:.0f}",
        "Unidades": "{:.0f}",
        "%": lambda v: f"{v:.1f} %".replace(".", ","),
    }
    return df.style.format({c: f for c, f in formats.items() if c in df})


def _error_text(e: Exception, what: str) -> str:
    if isinstance(e, sheets.PartsError):
        return str(e)
    if sheets.is_quota_error(e):
        return f"{what}: Google Sheets limitó los pedidos por un momento. Reintentá en un minuto."
    return f"{what}: {e}"


# ---------------------------------------------------------------------------
# Formulario
# ---------------------------------------------------------------------------
def _open_form(sale: pd.DataFrame | None = None) -> None:
    """Prepara el formulario, vacío o con la venta a editar. Los ID se definen
    acá y no cambian hasta que se confirma el guardado."""
    editing = sale is not None
    first = sale.iloc[0] if editing else {}
    items = (
        [
            {
                "id": r["ID item"],
                "producto": r["Producto"],
                "cantidad": max(int(r["Cantidad"]), 1),
                "facturado": float(r["Facturado USD"]),
            }
            for _, r in sale.iterrows()
        ]
        if editing
        else [_blank_item()]
    )
    st.session_state[FORM] = {
        "id": first["ID venta"] if editing else repuestos.new_id(),
        "previous": sale,
        "fecha": first["_dt"].date() if editing and pd.notna(first["_dt"]) else None,
        "canal": first.get("Canal"),
        "cliente": first.get("Cliente"),
        "telefono": first.get("Telefono", ""),
        "email": first.get("E-mail", ""),
        "items": items,
        "errors": [],
    }


def _blank_item() -> dict:
    return {"id": repuestos.new_id(), "producto": None, "cantidad": 1, "facturado": None}


def _key(form: dict, field: str, item: dict | None = None) -> str:
    return f"pf_{field}_{item['id'] if item else form['id']}"


def _add_item() -> None:
    st.session_state[FORM]["items"].append(_blank_item())


def _remove_item(item_id: str) -> None:
    form = st.session_state[FORM]
    form["items"] = [i for i in form["items"] if i["id"] != item_id]


def _mark(state: str, field: str) -> None:
    """Pide guardar / eliminar en la próxima ejecución del formulario."""
    if state in st.session_state:
        st.session_state[state][field] = True


def _close(state: str) -> None:
    st.session_state.pop(state, None)


def _form_sale(form: dict) -> dict:
    """La venta con lo que hay escrito en los campos."""
    get = st.session_state.get
    return {
        "id": form["id"],
        **{f: get(_key(form, f)) for f in ("fecha", "canal", "cliente", "telefono", "email")},
        "items": [
            {
                "id": i["id"],
                **{f: get(_key(form, f, i)) for f in ("producto", "cantidad", "facturado")},
            }
            for i in form["items"]
        ],
    }


def _save(form: dict) -> bool:
    """Valida y guarda. ``False`` si hubo errores (quedan en el formulario)."""
    sale, previous = _form_sale(form), form["previous"]
    now = repuestos.now_ar()
    form["errors"] = repuestos.validate(sale, now.date())
    if form["errors"]:
        return False
    try:
        with st.spinner("Guardando en Google Sheets…"):
            sheets.save_parts_sale(
                repuestos.sale_rows(sale, now, previous), editing=previous is not None
            )
    except Exception as e:
        form["errors"] = [_error_text(e, "No se pudo guardar (lo cargado sigue acá)")]
        return False
    return True


def _with_current(options: list[str], value: str | None) -> list[str]:
    return [value, *options] if value and value not in options else options


def _name_input(col, label: str, options: list[str], value: str | None, key: str, **kw) -> None:
    """Lista con lo ya cargado que también acepta un nombre nuevo."""
    options = _with_current(options, value)
    col.selectbox(
        label,
        options,
        index=options.index(value) if value else None,
        key=key,
        accept_new_options=True,
        placeholder="Elegí o escribí uno nuevo",
        **kw,
    )


@st.dialog("Venta de repuestos", width="large", dismissible=False)
def _form_dialog(clients: list[str], products: list[str]) -> None:
    form = st.session_state.get(FORM)
    # Un segundo clic en Guardar llega con el formulario ya cerrado, o repite el
    # guardado con los mismos ID y no escribe nada
    if form is None:
        st.rerun()
    if form.pop("saving", False) and _save(form):
        _close(FORM)
        st.toast("Venta guardada.", icon=":material/check_circle:")
        st.rerun()

    today = repuestos.now_ar().date()
    c1, c2 = st.columns(2)
    c1.date_input(
        "Fecha",
        value=form["fecha"] or today,
        max_value=max(today, form["fecha"] or today),
        format="DD/MM/YYYY",
        key=_key(form, "fecha"),
    )
    c2.selectbox(
        "Canal",
        PARTS_CHANNELS,
        index=PARTS_CHANNELS.index(form["canal"]) if form["canal"] in PARTS_CHANNELS else None,
        placeholder="Elegí un canal",
        key=_key(form, "canal"),
    )
    c3, c4, c5 = st.columns([4, 3, 4])
    _name_input(c3, "Cliente", clients, form["cliente"], _key(form, "cliente"))
    c4.text_input(
        "Teléfono (opcional)",
        value=form["telefono"],
        key=_key(form, "telefono"),
        help="Sirve para saber si antes consultó por WhatsApp. No va en el CSV.",
    )
    c5.text_input(
        "E-mail (opcional)",
        value=form["email"],
        key=_key(form, "email"),
        help="No va en el CSV.",
    )

    st.markdown("**Productos**")
    widths = [6, 2, 3, 1]
    for n, item in enumerate(form["items"]):
        visible = "visible" if n == 0 else "collapsed"
        p1, p2, p3, p4 = st.columns(widths, vertical_alignment="bottom")
        _name_input(
            p1,
            "Producto",
            products,
            item["producto"],
            _key(form, "producto", item),
            label_visibility=visible,
        )
        p2.number_input(
            "Cantidad",
            min_value=1,
            step=1,
            value=item["cantidad"],
            key=_key(form, "cantidad", item),
            label_visibility=visible,
        )
        p3.number_input(
            "Facturado (US$)",
            min_value=0.0,
            step=1.0,
            value=item["facturado"],
            format="%.2f",
            placeholder="Total, IVA incl.",
            key=_key(form, "facturado", item),
            label_visibility=visible,
        )
        p4.button(
            "",
            icon=":material/delete:",
            key=_key(form, "quitar", item),
            help="Quitar producto",
            disabled=len(form["items"]) == 1,
            on_click=_remove_item,
            args=(item["id"],),
        )
    a1, a2 = st.columns(2, vertical_alignment="center")
    a1.button("Agregar producto", icon=":material/add:", key="pf_add", on_click=_add_item)
    total = sum(i["facturado"] or 0 for i in _form_sale(form)["items"])
    a2.markdown(f"**Total: {fmt_usd(total, 2)}** · IVA incluido", text_alignment="right")

    for error in form["errors"]:
        st.error(error)
    b1, b2 = st.columns(2)
    b1.button("Cancelar", key="pf_cancel", width="stretch", on_click=_close, args=(FORM,))
    b2.button(
        "Guardar",
        icon=":material/save:",
        type="primary",
        key="pf_save",
        width="stretch",
        on_click=_mark,
        args=(FORM, "saving"),
    )


@st.dialog("Eliminar venta", dismissible=False)
def _delete_dialog() -> None:
    pending = st.session_state.get(DELETE)
    if pending is None:
        st.rerun()
    error = ""
    if pending.pop("confirmed", False):
        try:
            with st.spinner("Eliminando…"):
                sheets.delete_parts_sale(pending["id"])
            _close(DELETE)
            st.toast("Venta eliminada.", icon=":material/check_circle:")
        except Exception as e:
            error = _error_text(e, "No se pudo eliminar")
        if not error:
            st.rerun()
    st.markdown(f"Se elimina la venta completa: **{pending['label']}**. No se puede deshacer.")
    if error:
        st.error(error)
    b1, b2 = st.columns(2)
    b1.button("Cancelar", key="pd_cancel", width="stretch", on_click=_close, args=(DELETE,))
    b2.button(
        "Eliminar",
        icon=":material/delete:",
        type="primary",
        key="pd_confirm",
        width="stretch",
        on_click=_mark,
        args=(DELETE, "confirmed"),
    )


# ---------------------------------------------------------------------------
# KPIs
# ---------------------------------------------------------------------------
def _previous(df: pd.DataFrame, period: periods.Period) -> pd.DataFrame | None:
    """Ventas del período anterior; ``None`` si es previo a la primera venta
    cargada (no hay datos, que no es lo mismo que no haber vendido)."""
    prev = period.previous
    first = df["_dt"].min()
    if pd.isna(first) or pd.Timestamp(prev.end) < first:
        return None
    return repuestos.in_period(df, prev.start, prev.end)


def _kpis(df: pd.DataFrame, cur: pd.DataFrame, period: periods.Period) -> None:
    prev = _previous(df, period)
    now, before = repuestos.stats(cur), repuestos.stats(prev) if prev is not None else {}
    vs = f"vs. {period.previous.label(short=True)}"
    star, star_kw = kpis.amount_leader_kwargs(
        repuestos.by_product(cur),
        repuestos.by_product(prev) if prev is not None else None,
        kpis.UP_GOOD,
        fmt_usd,
        vs=vs,
    )
    months, trend = None, {}
    if period.is_month:
        months = [
            periods.shift_months(period.year_month, -i)
            for i in range(data.TREND_MONTHS - 1, -1, -1)
        ]
        by_m = [repuestos.in_period(df, *periods.month_bounds(m)) for m in months]
        monthly = [repuestos.stats(m) for m in by_m]
        trend = {k: [m[k] for m in monthly] for k in ("facturacion", "ventas", "ticket")}
        trend["star"] = [float(repuestos.by_product(m).get(star, 0.0)) for m in by_m]

    def d(key, **kw):
        return kpis.delta_kwargs(now[key], before.get(key), kpis.UP_GOOD, vs=vs, **kw)

    k1, k2, k3, k4 = ui.kpi_row("repuestos")
    ui.kpi(
        k1,
        "Facturación (USD, IVA incl.)",
        fmt_usd(now["facturacion"]),
        d("facturacion", fmt=fmt_usd),
        trend=trend.get("facturacion"),
        months=months,
        fmt=fmt_usd,
    )
    ui.kpi(
        k2,
        "Ventas",
        now["ventas"],
        d("ventas"),
        help="Cantidad de ventas, sin importar cuántos productos tenga cada una.",
        trend=trend.get("ventas"),
        months=months,
    )
    ui.kpi(
        k3,
        "Ticket promedio",
        fmt_usd(now["ticket"]) if now["ticket"] is not None else "—",
        d("ticket", fmt=fmt_usd),
        help="Facturación dividida por la cantidad de ventas.",
        trend=trend.get("ticket"),
        months=months,
        fmt=fmt_usd,
    )
    ui.kpi(
        k4,
        "Producto estrella",
        star,
        star_kw,
        help="Producto con mayor facturación.",
        trend=trend.get("star"),
        months=months,
        fmt=fmt_usd,
    )


# ---------------------------------------------------------------------------
# Tarjetas
# ---------------------------------------------------------------------------
@st.fragment
def _productos_card(cur: pd.DataFrame, slug: str) -> None:
    amounts = repuestos.by_product(cur)
    units = repuestos.by_product(cur, "Cantidad")

    def by_units() -> bool:
        return st.session_state.get("repuestos_modo", MODE_AMOUNT) == MODE_UNITS

    def controls():
        st.segmented_control(
            "Mostrar",
            [MODE_AMOUNT, MODE_UNITS],
            default=MODE_AMOUNT,
            required=True,
            key="repuestos_modo",
            label_visibility="collapsed",
            persist_state="session",
        )

    def chart():
        values = units if by_units() else amounts
        top = values.head(TOP_PRODUCTS)
        opt = charts.hbar(
            top.index.tolist(),
            top.tolist(),
            COTEAR_BLUE,
            f"repuestos_productos_{'unidades' if by_units() else 'facturacion'}_{slug}",
            unit=" unidades" if by_units() else "",
            label_width=170,
            total=float(values.sum()),
            fmt=None if by_units() else fmt_usd,
        )
        ui.echart(opt, height=CHART_H)

    def table():
        values = units if by_units() else amounts
        t = pd.DataFrame({"Facturado": amounts, "Unidades": units}).reindex(values.index)
        t["%"] = (values / (values.sum() or 1) * 100).round(1)
        st.dataframe(
            _styled(t.rename_axis("Producto").reset_index()), hide_index=True, width="stretch"
        )

    ui.chart_card("rep_productos", "Productos estrella", chart, table, controls=controls)


@st.fragment
def _canales_card(cur: pd.DataFrame, slug: str) -> None:
    amounts = repuestos.by_channel(cur)
    names, values = amounts.index.tolist(), amounts.tolist()
    colors = [PARTS_CHANNEL_COLORS.get(n, COTEAR_GRAY) for n in names]

    def controls():
        st.segmented_control(
            "Tipo",
            [TYPE_PIE, TYPE_BAR],
            default=TYPE_PIE,
            required=True,
            key="repuestos_tipo_canal",
            label_visibility="collapsed",
            persist_state="session",
        )

    def chart():
        name = f"repuestos_canales_{slug}"
        if st.session_state.get("repuestos_tipo_canal", TYPE_PIE) == TYPE_BAR:
            opt = charts.hbar(names, values, colors, name, label_width=170, fmt=fmt_usd)
        else:
            opt = charts.donut(
                names, values, colors, name, width=400, height=CHART_H, label_width=170, fmt=fmt_usd
            )
        ui.echart(opt, height=CHART_H)

    def table():
        sales = cur.groupby("Canal")["ID venta"].nunique()
        t = pd.DataFrame({"Facturado": amounts, "Ventas": sales}).reindex(names)
        t["%"] = (amounts / (amounts.sum() or 1) * 100).round(1)
        st.dataframe(
            _styled(t.rename_axis("Canal").reset_index()), hide_index=True, width="stretch"
        )

    ui.chart_card("rep_canales", "Por canal", chart, table, controls=controls)


def _evolucion_card(cur: pd.DataFrame, months: list[str], slug: str) -> None:
    cats = [periods.month_label(m) for m in months]
    values = repuestos.by_month(cur, months)

    def chart():
        opt = charts.timeseries(
            cats,
            [("Facturación", values, COTEAR_BLUE)],
            f"repuestos_mes_a_mes_{slug}",
            kind="bar",
            fmt=fmt_usd,
        )
        opt.pop("legend")
        opt["grid"]["bottom"] = 8
        ui.echart(opt, height=EVOL_H)

    def table():
        st.dataframe(
            _styled(pd.DataFrame({"Mes": cats, "Facturado": values})),
            hide_index=True,
            width="stretch",
        )

    ui.chart_card("rep_evolucion", "Facturación mes a mes", chart, table)


def _ventas_card(df: pd.DataFrame, cur: pd.DataFrame, bot: pd.DataFrame | None) -> None:
    """Tabla de ventas; al elegir una fila se edita o elimina la venta completa,
    que se busca en ``df`` (todas) por si una fecha corregida a mano en la
    planilla dejó parte de la venta fuera del período."""
    rows = cur.sort_values("_dt", ascending=False, kind="stable").reset_index(drop=True)
    cols = ["Fecha", "Canal", "Cliente", "Producto", "Cantidad", "Facturado USD"]
    cols += ["Telefono", "E-mail"]
    shown = rows[cols].copy()
    if bot is not None:
        previous = repuestos.with_previous_query(rows, bot)
        shown["Consulta previa"] = previous.map({True: "Sí", False: ""})
    with ui.card("rep_ventas", "Ventas registradas", "Elegí una fila para editar o eliminar"):
        # La key depende de las filas: si cambian, no queda elegida otra venta
        ids = zlib.crc32("|".join(rows["ID item"]).encode())
        event = st.dataframe(
            _styled(shown),
            hide_index=True,
            width="stretch",
            height=min(38 * (len(shown) + 1) + 3, 420),
            on_select="rerun",
            selection_mode="single-row",
            key=f"rep_tabla_{ids}",
            column_config={
                "Telefono": "Teléfono",
                "Facturado USD": "Facturado",
                "Consulta previa": st.column_config.TextColumn(
                    help="El mismo teléfono consultó por WhatsApp ese día o antes."
                ),
            },
        )
        picked = [i for i in event.selection.rows if i < len(rows)] if event.selection else []
        if not picked:
            return
        sale = df[df["ID venta"] == rows["ID venta"].iloc[picked[0]]]
        first = sale.iloc[0]
        label = f"{first['Cliente']} · {first['Fecha']} · {fmt_usd(sale['Facturado USD'].sum(), 2)}"
        c1, c2, c3 = st.columns([6, 1.5, 1.5], vertical_alignment="center")
        c1.markdown(f"**{label}** · {ui.plural(len(sale), 'productos')}")
        if (sale["ID item"] == "").any() or first["ID venta"].startswith(repuestos.NO_ID):
            c1.caption("Se agregó a mano en la planilla, sin ID: se corrige ahí.")
            return
        c2.button(
            "Editar",
            icon=":material/edit:",
            key="rep_editar",
            width="stretch",
            on_click=_open_form,
            args=(sale,),
        )
        c3.button(
            "Eliminar",
            icon=":material/delete:",
            key="rep_eliminar",
            width="stretch",
            on_click=st.session_state.__setitem__,
            args=(DELETE, {"id": first["ID venta"], "label": label}),
        )


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------
def _header(period: periods.Period, cur: pd.DataFrame) -> None:
    c1, c2 = st.columns([7, 4], vertical_alignment="bottom")
    with c1:
        ui.page_header(
            "Ventas de repuestos",
            f"Importes en dólares, con IVA incluido · {period_vs(period)}",
        )
    with c2, st.container(horizontal=True, horizontal_alignment="right"):
        st.button(
            "Registrar venta",
            icon=":material/add:",
            type="primary",
            key="rep_registrar",
            on_click=_open_form,
        )
        st.download_button(
            "Exportar CSV",
            data=ui.csv_bytes(repuestos.csv_table(cur), sep=";", decimal=",", float_format="%.2f"),
            file_name=f"ventas_repuestos_{period.slug}.csv",
            mime="text/csv",
            icon=":material/download:",
            on_click="ignore",
            key="rep_csv",
            disabled=cur.empty,
        )


def render() -> None:
    period = period_filter(st.session_state["_months"])
    if period is None:
        ui.page_header("Ventas de repuestos")
        st.info("Elegí un rango válido en la barra lateral.")
        return
    try:
        df, warns = sheets.read_parts_sales()
    except Exception as e:
        ui.page_header("Ventas de repuestos")
        st.error(_error_text(e, "No se pudieron leer las ventas"))
        return
    cur = repuestos.in_period(df, period.start, period.end)
    _header(period, cur)
    for w in warns:
        st.warning(w)

    if FORM in st.session_state:
        _form_dialog(repuestos.suggestions(df["Cliente"]), repuestos.suggestions(df["Producto"]))
    elif DELETE in st.session_state:
        _delete_dialog()

    if cur.empty:
        st.info(
            f"No hay ventas de repuestos registradas en el {period.noun} elegido. "
            'Para cargar una, usá "Registrar venta".'
        )
        return

    _kpis(df, cur, period)
    ui.section("Qué se vende y por dónde")
    c1, c2 = st.columns(2)
    with c1:
        _productos_card(cur, period.slug)
    with c2:
        _canales_card(cur, period.slug)
    months = period.months_to_date()
    if len(months) > 1:
        ui.section("Evolución del período")
        _evolucion_card(cur, months, period.slug)
    ui.section("Detalle")
    _ventas_card(df, cur, st.session_state.get("_bot_raw"))
