"""Informe del período descargable: una nota Markdown (estilo Obsidian) con
las tablas armadas y los enlaces a los gráficos, para revisar y completar a
mano. El período es el del filtro compartido (mes, trimestre, semestre, año o
rango) y se detalla en un recuadro debajo del título.

Los gráficos no se generan acá: la nota enlaza ``img/<nombre>.svg`` (a 500 px
de ancho) con el nombre que la app le pone a cada gráfico al descargarlo
(ícono de descarga de cada tarjeta), así alcanza con guardarlos en ``img/``
junto a la nota.

Las secciones siguen el recorrido comercial: qué entró, qué se convirtió, qué
se cerró, qué está trabado, demanda y repuestos. Los números salen de:
- Consultas: los reportes del bot del período, ya procesados y clasificados.
- Negocios: los creados en el período, con su etapa actual.
- Cierres: los negocios de todos los meses (``portfolio``).
- Repuestos: las ventas cargadas a mano.

Con menos de ``MIN_CASES`` casos los textos dan la cantidad ("1 de 2") y no un
porcentaje. Las conclusiones quedan como borrador marcado para revisar.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

import pandas as pd

from . import cache, funnel, geo, metrics, periods, repuestos
from .branding import BITRIX_STAGE_ORDER, _plain
from .charts import fmt_dec, pct_label
from .machinery import OTHER as MACHINE_OTHER
from .metrics import SIN_INTERES_REAL
from .phone_ar import province_of

# Descripción de cada clasificación, en el orden fijo de la tabla del informe
CLASS_DESCRIPTIONS = {
    "DERIVADO A BITRIX": "El contacto tiene un negocio en Bitrix (nuevo o anterior).",
    "DERIVADO A TÉCNICA": "Consultas derivadas al área técnica.",
    "VENTA DE REPUESTOS": "Generó una venta de repuestos.",
    "DERIVADO A RRHH": "Búsqueda laboral, presentación de CV o propuestas comerciales.",
    "SIN RESPUESTAS": "Nunca se pudo identificar la necesidad (abandono temprano).",
    "SIN INTERES": "Ofrecimiento de servicios o spam comercial.",
    "NECESIDAD INCOMPATIBLE": "Necesidad real fuera del catálogo de la empresa.",
    "SIN CLASIFICAR": "Todavía sin clasificar.",
}
CLASS_ORDER = list(CLASS_DESCRIPTIONS)
# Consultas con una necesidad que Cotear cubre (RRHH se informa aparte: búsquedas
# laborales y propuestas no son una necesidad comercial)
COMPATIBLES = ["DERIVADO A BITRIX", "DERIVADO A TÉCNICA", "VENTA DE REPUESTOS"]
RRHH = "DERIVADO A RRHH"
# Productos de repuestos que se listan (los mismos que dibuja la app)
TOP_PARTS = 10
# Con menos casos un porcentaje engaña ("50 %" de 2)
MIN_CASES = 10
NO_MOTIVO = "Sin motivo cargado"
REVISAR = "> [!todo] Revisar\n> "
# Ancho de los gráficos en la nota (px), igual para todos en Obsidian y el PDF
IMG_WIDTH = 500


# ---------------------------------------------------------------------------
# Datos
# ---------------------------------------------------------------------------
def period_deals(deals: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Negocios creados entre ``start`` y ``end`` (inclusive), con fuente y
    motivo unificados, zona y marcas de perdido y ganado. ``deals`` puede traer otros
    (el snapshot de cada mes incluye los negocios viejos que se movieron): se
    descartan."""
    if deals.empty:
        return deals.assign(Zona=[], _perdido=[], _ganado=[])
    created = pd.to_datetime(deals["Fecha creacion"], format="%d-%m-%y", errors="coerce").dt.date
    d = deals[(created >= start) & (created <= end)].copy()
    if d.empty:
        return d.assign(Zona=[], _perdido=[], _ganado=[])
    if "Motivo de baja" not in d:
        d["Motivo de baja"] = ""
    d = metrics.canonicalize_deals(d)
    d["Zona"] = d["Telefono"].map(province_of)
    stages = d["Etapa"].map(_plain)
    d["_perdido"] = stages.str.startswith("cerrado perdido")
    d["_ganado"] = stages.str.startswith(("ganado en desarrollo", "cerrado ganado"))
    return d


def _pct(n: float, total: float) -> float:
    return round(n / total * 100, 1) if total else 0.0


def share(n: int, total: int, noun: str) -> str:
    """'el 37,5 % de los negocios' o, con pocos casos, '1 de 2 negocios'."""
    if total < MIN_CASES:
        return f"{n} de {total} {noun}"
    article = "las" if noun.startswith("consultas") else "los"
    return f"el {pct_label(_pct(n, total))} de {article} {noun}"


def variation(current: float, previous: float | None) -> str:
    """'-43,0 %' o, si el anterior tiene pocos casos, la diferencia ('+3')."""
    if previous is None:
        return "—"
    if previous < MIN_CASES:
        return f"{current - previous:+.0f}" if current != previous else "0"
    return f"{(current - previous) / previous * 100:+.1f} %".replace(".", ",")


def class_table(df: pd.DataFrame) -> pd.DataFrame:
    """[Clasificación | Cantidad | Porcentaje | Descripción] en el orden fijo de
    ``CLASS_ORDER`` (sólo las que tienen consultas; las desconocidas al final).
    "Porcentaje" con el nombre completo para que la columna tenga ancho."""
    counts = df["Clasificacion interna"].astype(str).value_counts()
    order = [c for c in CLASS_ORDER if c in counts] + [
        c for c in counts.index if c not in CLASS_ORDER
    ]
    total = int(counts.sum())
    return pd.DataFrame(
        {
            "Clasificación": order,
            "Cantidad": [int(counts[c]) for c in order],
            "Porcentaje": [_pct(counts[c], total) for c in order],
            "Descripción": [CLASS_DESCRIPTIONS.get(c, "") for c in order],
        }
    )


def source_table(d: pd.DataFrame) -> pd.DataFrame:
    """[Fuente | Cantidad | %], de mayor a menor."""
    counts = d["Fuente"].value_counts()
    total = int(counts.sum())
    return pd.DataFrame(
        {
            "Fuente": counts.index.tolist(),
            "Cantidad": [int(v) for v in counts.values],
            "%": [_pct(v, total) for v in counts.values],
        }
    )


def zone_table(d: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Provincias agrupando las más chicas en "Otros" (como la app: hasta el
    10 % del total), con Extranjero / Sin identificar aparte al final, y los
    nombres de las agrupadas. El % es sobre el total."""
    zones = d["Zona"].fillna("").astype(str)
    total = len(zones)
    prov = zones[~zones.isin(geo.NON_PROVINCE_ZONES)]
    full = geo.zone_counts(prov, threshold=0)
    grouped = geo.zone_counts(prov, threshold=0.10 * total / len(prov)) if len(prov) else full
    others = [z for z in full["Zona"] if z not in set(grouped["Zona"])]
    rest = geo.zone_counts(zones[zones.isin(geo.NON_PROVINCE_ZONES)], threshold=0)
    out = pd.concat([grouped, rest], ignore_index=True)
    out["%"] = [_pct(n, total) for n in out["Cantidad"]]
    return out.rename(columns={"Zona": "Provincia"}), others


def motivos_table(d: pd.DataFrame) -> pd.DataFrame:
    lost = d.loc[d["_perdido"], "Motivo de baja"].replace("", NO_MOTIVO)
    counts = lost.value_counts()
    total = int(counts.sum())
    return pd.DataFrame(
        {
            "Motivo de baja": counts.index.tolist(),
            "Cantidad": [int(v) for v in counts.values],
            "% sobre perdidos": [_pct(v, total) for v in counts.values],
        }
    )


def is_no_response(motivo: str) -> bool:
    """ "Sin respuestas", "Sin repuestas" (así está en Bitrix) o "Sin respuesta inicial"."""
    m = _plain(motivo)
    return m.startswith("sin respuesta") or m.startswith("sin repuesta")


def efficiency_table(d: pd.DataFrame) -> pd.DataFrame:
    """Por fuente: negocios en curso, ganados (en desarrollo o cerrados), perdidos
    y tasa de pérdida (vacía con menos de ``MIN_CASES`` negocios)."""
    g = d.groupby("Fuente").agg(
        total=("_perdido", "size"), lost=("_perdido", "sum"), won=("_ganado", "sum")
    )
    g = g.sort_values("total", ascending=False, kind="stable").astype(int)
    return pd.DataFrame(
        {
            "Fuente": g.index.tolist(),
            "En curso": (g["total"] - g["lost"] - g["won"]).tolist(),
            "Ganados": g["won"].tolist(),
            "Perdidos": g["lost"].tolist(),
            "Tasa de pérdida": pd.Series(
                [_pct(p, t) if t >= MIN_CASES else None for t, p in zip(g["total"], g["lost"])],
                dtype=float,
            ),
            "Total": g["total"].tolist(),
        }
    )


def campaign_table(d: pd.DataFrame) -> pd.DataFrame:
    """[Campaña | etapas… | Total] de los negocios que llegaron por un anuncio."""
    ads = d[d["Campaña"] != ""]
    t = pd.crosstab(ads["Campaña"], ads["Etapa"])
    t = t[metrics.stage_sorted(ads["Etapa"])]
    t["Total"] = t.sum(axis=1)
    t = t.sort_values("Total", ascending=False, kind="stable")
    return t.rename_axis(index="Campaña", columns=None).reset_index()


def area_table(bot: pd.DataFrame) -> pd.DataFrame:
    """[Clasificación | las 4 áreas de interés | Total], en el orden fijo."""
    t = pd.crosstab(bot["Clasificacion interna"].astype(str), bot["Area"])
    order = [c for c in CLASS_ORDER if c in t.index] + [c for c in t.index if c not in CLASS_ORDER]
    t = t.reindex(index=order, columns=cache.AREA_BUCKETS, fill_value=0)
    t["Total"] = t.sum(axis=1)
    return t.rename_axis(index="Clasificación", columns=None).reset_index()


def closed_table(closed: pd.DataFrame) -> pd.DataFrame:
    """[Resultado | Etapa anterior | Motivo | Cantidad] de los cierres."""
    d = pd.DataFrame(
        {
            "Resultado": closed["Etapa"],
            "Etapa anterior": closed["Etapa anterior"].replace("", "Sin dato"),
            "Motivo": [
                (m or NO_MOTIVO) if _plain(e).startswith("cerrado perdido") else ""
                for e, m in zip(closed["Etapa"], closed["Motivo de baja"])
            ],
        }
    )
    t = d.value_counts().rename("Cantidad").reset_index()
    return t.sort_values(["Resultado", "Cantidad"], ascending=[True, False], kind="stable")


def indicators(
    bot: pd.DataFrame,
    d: pd.DataFrame,
    prev_bot: pd.DataFrame | None,
    prev_d: pd.DataFrame | None,
    period: periods.Period,
) -> pd.DataFrame:
    """[Indicador | período | anterior | Variación] del resumen. "—": sin datos
    (sin negocios en ninguno de los dos períodos, no es que haya habido 0)."""

    def count(name: str, now: int | None, before: int | None) -> list[str]:
        shown = ["—" if v is None else str(v) for v in (now, before)]
        return [name, *shown, "—" if now is None else variation(now, before)]

    def deal_counts(deals: pd.DataFrame | None) -> list[int | None]:
        """Creados, ganados y pendientes de cotizar."""
        if deals is None:
            return [None] * 3
        if deals.empty:
            return [0] * 3
        pending = deals["Etapa"].map(_plain).str.startswith("pendiente")
        return [len(deals), int(deals["_ganado"].sum()), int(pending.sum())]

    sin, prev_sin = metrics.pct_sin_interes(bot), metrics.pct_sin_interes(prev_bot)
    diff = None if sin is None or prev_sin is None else sin - prev_sin
    rows = [
        count("Consultas", len(bot), None if prev_bot is None else len(prev_bot)),
        [
            "Consultas sin interés real",
            "—" if sin is None else pct_label(sin),
            "—" if prev_sin is None else pct_label(prev_sin),
            "—" if diff is None else f"{diff:+.1f} p.p.".replace(".", ",", 1),
        ],
    ]
    names = [
        "Negocios creados",
        "Ganados, de los creados",
        "Pendientes de cotizar, de los creados",
    ]
    now = deal_counts(None if d.empty and prev_d is None else d)
    rows += [count(*row) for row in zip(names, now, deal_counts(prev_d))]
    cols = [period.label(), period.previous.label()]
    return pd.DataFrame(rows, columns=["Indicador", *cols, "Variación"])


def zone_shift(bot: pd.DataFrame, prev_bot: pd.DataFrame | None) -> str:
    """Provincia con más consultas y la que más cambió contra el período
    anterior ("" si no hay provincias)."""
    if "Zona" not in bot:
        return ""

    def counts(df: pd.DataFrame) -> pd.Series:
        return df.loc[~df["Zona"].isin(geo.NON_PROVINCE_ZONES), "Zona"].value_counts()

    now = counts(bot)
    if now.empty:
        return ""
    text = f"{now.index[0]} encabeza con {share(int(now.iloc[0]), len(bot), 'consultas')}"
    if prev_bot is not None:
        before = counts(prev_bot)
        diff = now.sub(before, fill_value=0)
        if diff.abs().max() > 0:
            zone = diff.abs().idxmax()
            text += (
                f"; el mayor cambio es el de {zone} "
                f"({int(before.get(zone, 0))} → {int(now.get(zone, 0))})"
            )
    return text + "."


def machinery_table(d: pd.DataFrame) -> pd.DataFrame:
    counts = d["Tipo maquinaria"].value_counts()
    # "Otro / Sin clasificar" al final aunque sea grande
    order = [c for c in counts.index if c != MACHINE_OTHER] + [
        c for c in counts.index if c == MACHINE_OTHER
    ]
    total = int(counts.sum())
    return pd.DataFrame(
        {
            "Tipo de máquina": order,
            "Cantidad": [int(counts[c]) for c in order],
            "%": [_pct(counts[c], total) for c in order],
        }
    )


def stage_table(d: pd.DataFrame) -> pd.DataFrame:
    """Etapa actual en el orden del pipeline (las desconocidas al final)."""
    counts = d["Etapa"].astype(str).value_counts()
    rank = {_plain(s): i for i, s in enumerate(BITRIX_STAGE_ORDER)}

    def key(stage: str) -> int:
        p = _plain(stage)
        return next((i for s, i in rank.items() if p.startswith(s)), len(rank))

    order = sorted(counts.index, key=key)
    total = int(counts.sum())
    return pd.DataFrame(
        {
            "Etapa": order,
            "Cantidad": [int(counts[s]) for s in order],
            "%": [_pct(counts[s], total) for s in order],
        }
    )


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------
def _cell(v) -> str:
    if isinstance(v, float):
        return fmt_dec(v)
    # Un salto de línea (hay nombres de negocio que lo traen) cortaría la fila
    return " ".join(str(v).split()).replace("|", "\\|")


def md_table(
    df: pd.DataFrame,
    pct_cols: tuple[str, ...] = (),
    total_row: dict | None = None,
    right: tuple[int, ...] = (),
) -> str:
    """Tabla Markdown; las columnas de ``pct_cols`` van como "13,2 %" y las
    numéricas (y las posiciones de ``right``) alineadas a la derecha."""
    cols = list(df.columns)
    numeric = [pd.api.types.is_numeric_dtype(df[c]) or i in right for i, c in enumerate(cols)]
    lines = [
        "| " + " | ".join(cols) + " |",
        "|" + "|".join("---:" if n else "---" for n in numeric) + "|",
    ]
    for row in df.itertuples(index=False):
        cells = [
            ("—" if pd.isna(v) else pct_label(v)) if c in pct_cols else _cell(v)
            for c, v in zip(cols, row)
        ]
        lines.append("| " + " | ".join(cells) + " |")
    if total_row:
        lines.append(
            "| " + " | ".join(f"**{total_row[c]}**" if c in total_row else "" for c in cols) + " |"
        )
    return "\n".join(lines)


def chart_names(period: periods.Period) -> dict[str, str]:
    """Nombre del SVG que descarga la app para cada gráfico del informe
    (mismos nombres que usan las páginas: ``clasificaciones_2026-10`` o
    ``clasificaciones_2026-T3``, ``negocios_por_fuente_01-10-26_a_31-10-26``, ...)."""
    label = periods.range_label(period.start, period.end)
    return {
        "clasificacion": f"clasificaciones_{period.slug}.svg",
        "embudo": f"embudo_{period.slug}.svg",
        "fuentes": f"negocios_por_fuente_{label}.svg",
        "provincias": f"provincias_negocios_{label}.svg",
        "motivos": f"motivos_baja_{label}.svg",
        "fuentes_etapa": f"fuentes_etapa_{label}.svg",
        "maquinas": f"demanda_productos_{label}.svg",
        "etapas": f"etapas_{label}.svg",
        "areas": f"area_clasificacion_{period.slug}.svg",
        "provincias_consultas": f"provincias_consultas_{period.slug}.svg",
        "campanas": f"campanas_etapa_{label}.svg",
        "evolucion": f"evolucion_negocios_{label}.svg",
        "maquinas_etapa": f"actividad_{label}.svg",
        "rep_productos": f"repuestos_productos_facturacion_{period.slug}.svg",
        "rep_canales": f"repuestos_canales_{period.slug}.svg",
        "rep_evolucion": f"repuestos_mes_a_mes_{period.slug}.svg",
    }


def _img(name: str, alt: str, where: str) -> list[str]:
    """Enlace a la imagen a 500 px de ancho ("|500", Obsidian) y, como
    comentario de Obsidian (no se ve al leer ni al exportar), de qué tarjeta
    de la app descargarla."""
    return [f"![{alt}|{IMG_WIDTH}](img/{name})", f"%% Descargar de: {where} %%"]


def _list_es(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def funnel_table(counts: list[int], noun: str = "mes") -> pd.DataFrame:
    """[Etapa | Cantidad | % de las consultas | % de la etapa anterior]."""
    first = counts[0]
    return pd.DataFrame(
        {
            "Etapa": funnel.stages(noun),
            "Cantidad": counts,
            "% de las consultas": [_pct(c, first) for c in counts],
            "% de la etapa anterior": [None]
            + [_pct(c, p) if p else None for p, c in zip(counts, counts[1:])],
        }
    )


def title(period: periods.Period) -> str:
    """'REPORTE DE ACTIVIDAD COMERCIAL - OCTUBRE 2026' / '- T3 2026' / '- AÑO 2026'."""
    label = f"Año {period.start.year}" if period.kind == "Año" else period.label()
    return f"REPORTE DE ACTIVIDAD COMERCIAL - {label.upper()}"


def period_callout(
    period: periods.Period, today: date | None = None, cutoff: date | None = None
) -> str:
    """Recuadro con el período trabajado y la fecha de los datos de Bitrix."""
    text = f"> [!info] Período analizado\n> {period.detail(today)}"
    if cutoff:
        text += f"\n> Etapas de los negocios según Bitrix al {cutoff:%d-%m-%y}"
    return text


def _summary(
    bot: pd.DataFrame,
    d: pd.DataFrame,
    period: periods.Period,
    prev_bot: pd.DataFrame | None,
    prev_d: pd.DataFrame | None,
) -> list[str]:
    """Resumen y highlights: indicadores con su variación y frases armadas."""
    noun, n_bot, n_deals = period.noun, len(bot), len(d)
    out = [
        "## Resumen y highlights",
        "",
        REVISAR + f"Borrador armado con los datos del {noun}: revisar y completar.",
        "",
        md_table(indicators(bot, d, prev_bot, prev_d, period), right=(1, 2, 3)),
        "",
        "- **Contexto del período:** *(Completar: campañas pausadas, feriados, cambios del "
        "asistente u otro motivo que explique las variaciones.)*",
    ]
    if n_bot:
        by_class = bot["Clasificacion interna"].astype(str).value_counts()

        def classed(names: list[str]) -> str:
            return share(int(by_class.reindex(names).fillna(0).sum()), n_bot, "consultas")

        out.append(
            f"- **Calidad de las consultas:** {classed(COMPATIBLES)} con una necesidad "
            f"compatible y {classed(SIN_INTERES_REAL)} sin interés real (sin respuestas o "
            f"sin interés / spam). RRHH: {int(by_class.get(RRHH, 0))}."
        )
        zones = zone_shift(bot, prev_bot)
        if zones:
            out.append(f"- **Foco de consultas:** {zones}")
    if n_deals:
        top = source_table(d).head(2)
        names = " y ".join(f"**{f}**" for f in top["Fuente"])
        out.append(
            f"- **Canales clave:** {names} con "
            f"{share(int(top['Cantidad'].sum()), n_deals, f'negocios del {noun}')}."
        )
        m0 = machinery_table(d).iloc[0]
        out.append(
            f"- **Demanda concentrada:** **{m0['Tipo de máquina']}** encabeza con "
            f"{share(int(m0['Cantidad']), n_deals, 'negocios')}."
        )
    return [*out, "", "---", ""]


def _incoming(bot: pd.DataFrame, period: periods.Period, img: dict[str, str]) -> list[str]:
    """1. Qué entró: clasificación y área de interés de las consultas."""
    n_bot = len(bot)
    out = [
        "## 1. Qué entró",
        "",
        f"Se registraron **{n_bot} consultas** en el asistente de WhatsApp durante "
        f"{period.phrase}.",
        "",
    ]
    if not n_bot:
        return out
    classes = class_table(bot)
    by_class = dict(zip(classes["Clasificación"], classes["Cantidad"]))
    discarded = sum(by_class.get(c, 0) for c in [*SIN_INTERES_REAL, "NECESIDAD INCOMPATIBLE"])
    out += [
        "### 1.1 Calidad del tráfico inicial",
        "",
        *_img(
            img["clasificacion"],
            "Calidad de las consultas",
            "Reporte de consultas · Por clasificación (barras)",
        ),
        "",
        md_table(
            classes,
            pct_cols=("Porcentaje",),
            total_row={"Clasificación": "TOTAL", "Cantidad": n_bot},
        ),
        "",
        "> [!note] Filtro previo",
        f"> Spam, sin respuesta o necesidad incompatible: {share(discarded, n_bot, 'consultas')}.",
        "",
    ]
    if "Area" in bot:
        out += [
            "### 1.2 Qué área buscaban",
            "",
            *_img(
                img["areas"],
                "Área de interés y clasificación",
                "Reporte de consultas · Por área de interés (barras segmentadas)",
            ),
            "",
            md_table(area_table(bot)),
            "",
        ]
    return out


def _conversion(
    d: pd.DataFrame,
    period: periods.Period,
    img: dict[str, str],
    funnel_counts: list[int] | None,
    origins: pd.Series | None,
) -> list[str]:
    """2. Qué se convirtió: embudo, fuentes y campañas."""
    noun, n_deals = period.noun, len(d)
    out = ["## 2. Qué se convirtió", ""]
    if funnel_counts and funnel_counts[0]:
        out += [
            "### 2.1 De la consulta a la venta",
            "",
            *_img(
                img["embudo"], "Embudo de consultas", "Análisis preliminar · Embudo de consultas"
            ),
            "",
            md_table(
                funnel_table(funnel_counts, noun),
                pct_cols=("% de las consultas", "% de la etapa anterior"),
            ),
            "",
            "> [!note] Cómo se cruzan consultas y negocios",
            "> Las consultas derivadas se buscan por teléfono entre los negocios con "
            f"actividad en el {noun} o en el {'' if period.is_month else 'mes '}siguiente; "
            "si hay varios, cuenta el más avanzado. "
            '**Cotizadas:** el negocio llegó a "Cotizado aguardando devolución" o más '
            '(un perdido cuenta si se perdió después de cotizar). **Ganadas:** "Ganado en '
            'Desarrollo" o "Cerrado Ganado".',
            "",
        ]
        if origins is not None and len(origins):
            n = origins.value_counts()
            out += [
                f"Derivadas a Bitrix: {len(origins)}. Con negocio nuevo: "
                f"**{n.get(funnel.DEAL_NEW, 0)}**. De contactos que ya tenían uno: "
                f"**{n.get(funnel.DEAL_PREVIOUS, 0)}**. Sin negocio con ese teléfono: "
                f"**{n.get(funnel.DEAL_MISSING, 0)}**.",
                "",
            ]
        out += ["- *(Completar: dónde está la caída más grande y por qué.)*", ""]
    if not n_deals:
        return [*out, f"Sin negocios de Bitrix creados en el {noun}.", ""]

    out += [
        "### 2.2 Negocios por fuente",
        "",
        f"Se crearon **{n_deals} negocios** de venta de máquinas durante {period.phrase}.",
        "",
    ]
    if len(period.months_to_date()) > 1:
        out += [
            *_img(img["evolucion"], "Negocios mes a mes", "Negocios Bitrix24 · Mes a mes"),
            "",
        ]
    out += [
        *_img(
            img["fuentes"],
            "Negocios por fuente",
            f"Negocios Bitrix24 (período {period.kind}) · Por fuente (barras sólidas)",
        ),
        "",
        md_table(
            source_table(d), pct_cols=("%",), total_row={"Fuente": "TOTAL", "Cantidad": n_deals}
        ),
        "",
        *_img(
            img["fuentes_etapa"],
            "Negocios por fuente y etapa",
            "Negocios Bitrix24 · Por fuente (barras segmentadas por etapa)",
        ),
        "",
        md_table(efficiency_table(d), pct_cols=("Tasa de pérdida",)),
        "",
        f"> Ganados: en Ganado en Desarrollo o Cerrado Ganado. Con menos de {MIN_CASES} "
        "negocios no se calcula la tasa de pérdida.",
        "",
    ]
    campaigns = campaign_table(d)
    if len(campaigns):
        out += [
            "### 2.3 Negocios por campaña",
            "",
            *_img(
                img["campanas"],
                "Negocios por campaña y etapa",
                "Negocios Bitrix24 · Por campaña (Por etapa)",
            ),
            "",
            md_table(campaigns),
            "",
            "> Según la información de origen cargada en el contacto.",
            "",
        ]
    return out


def _closings(
    d: pd.DataFrame, period: periods.Period, img: dict[str, str], portfolio: pd.DataFrame | None
) -> list[str]:
    """3. Qué se cerró: cierres del período y motivos de baja."""
    noun = period.noun
    out = ["## 3. Qué se cerró", ""]
    if portfolio is not None:
        closed = metrics.closed_between(portfolio, period.start, period.end)
        won = int(closed["Etapa"].map(_plain).str.startswith("cerrado ganado").sum())
        out += [
            f"### 3.1 Cierres del {noun}",
            "",
            f"Negocios cerrados durante {period.phrase}, sin importar cuándo se crearon: "
            f"**{len(closed)}** (ganados: {won}, perdidos: {len(closed) - won}). En Ganado en "
            f"Desarrollo, a la fecha de corte: {metrics.sold_in_progress(portfolio)}.",
            "",
        ]
        if len(closed):
            out += [md_table(closed_table(closed)), ""]
    n_lost = int(d["_perdido"].sum()) if len(d) else 0
    if n_lost:
        motivos = motivos_table(d)
        no_resp = int(motivos.loc[motivos["Motivo de baja"].map(is_no_response), "Cantidad"].sum())
        out += [
            f"### 3.2 Motivos de baja de los negocios creados en el {noun}",
            "",
            f'A la fecha de corte, hay **{n_lost} negocios en etapa "Cerrado Perdido"**: '
            f"{share(n_lost, len(d), 'negocios creados')}.",
            "",
            *_img(img["motivos"], "Motivos de baja", "Negocios Bitrix24 · Motivos de baja (torta)"),
            "",
            md_table(motivos, pct_cols=("% sobre perdidos",)),
            "",
            "> [!warning] Abandono",
            "> Cerrados por falta de respuesta o sin respuesta inicial: "
            f"{share(no_resp, n_lost, 'negocios perdidos')}.",
            "",
        ]
    return out if len(out) > 2 else [*out, f"Sin cierres para mostrar en el {noun}.", ""]


def _stuck(d: pd.DataFrame, period: periods.Period, img: dict[str, str]) -> list[str]:
    """4. Qué está trabado: etapa actual de los negocios del período."""
    noun, n_deals = period.noun, len(d)
    out = ["## 4. Qué está trabado", ""]
    if n_deals:
        stages = d["Etapa"].map(_plain)
        pending = int(stages.str.startswith("pendiente").sum())
        quoted = int(stages.str.startswith("cotizado").sum())
        out += [
            f"### 4.1 Etapa de los negocios creados en el {noun}",
            "",
            *_img(img["etapas"], "Etapas del pipeline", "Negocios Bitrix24 · Etapas del pipeline"),
            "",
            md_table(
                stage_table(d), pct_cols=("%",), total_row={"Etapa": "TOTAL", "Cantidad": n_deals}
            ),
            "",
            "> [!warning] Acumulación",
            f"> Pendientes de cotizar: {share(pending, n_deals, 'negocios')}. Cotizados "
            f"aguardando devolución: {share(quoted, n_deals, 'negocios')}.",
            "",
        ]
    return out if len(out) > 2 else []


def _usd_table(totals: pd.Series, name: str) -> pd.DataFrame:
    """[``name`` | Facturación | %] de mayor a menor; el % es sobre todo lo
    facturado, aunque después se muestren sólo los primeros."""
    total = float(totals.sum())
    return pd.DataFrame(
        {
            name: totals.index.tolist(),
            "Facturación": [repuestos.fmt_usd(v) for v in totals],
            "%": [_pct(v, total) for v in totals],
        }
    )


def _parts(parts: pd.DataFrame | None, period: periods.Period, img: dict[str, str]) -> list[str]:
    """6. Repuestos: ventas del período cargadas en la app."""
    if parts is None:
        return []
    cur = repuestos.in_period(parts, period.start, period.end)
    if cur.empty:
        return []
    prev = repuestos.in_period(parts, period.previous.start, period.previous.end)
    now, before = repuestos.stats(cur), repuestos.stats(prev)
    had = not prev.empty

    def usd(stats: dict, key: str) -> str:
        return repuestos.fmt_usd(stats[key])

    table = pd.DataFrame(
        [
            ["Facturación", usd(now, "facturacion"), usd(before, "facturacion") if had else "—"],
            ["Ventas", str(now["ventas"]), str(before["ventas"]) if had else "—"],
            ["Ticket promedio", usd(now, "ticket"), usd(before, "ticket") if had else "—"],
        ],
        columns=["Indicador", period.label(), period.previous.label()],
    )
    products = _usd_table(repuestos.by_product(cur), "Producto")
    out = [
        "## 6. Repuestos",
        "",
        "Ventas registradas en la app, en dólares con IVA incluido.",
        "",
        md_table(table, right=(1, 2)),
        "",
        f"- **Producto con más facturación:** {now['producto']} ({usd(now, 'producto_total')}).",
        "",
    ]
    if len(period.months_to_date()) > 1:
        out += [
            *_img(
                img["rep_evolucion"],
                "Facturación de repuestos mes a mes",
                "Ventas de repuestos · Facturación mes a mes",
            ),
            "",
        ]
    return [
        *out,
        "### 6.1 Productos estrella",
        "",
        *_img(
            img["rep_productos"],
            "Productos estrella",
            "Ventas de repuestos · Productos estrella (Facturación)",
        ),
        "",
        md_table(products.head(TOP_PARTS), pct_cols=("%",), right=(1,)),
        "",
        "### 6.2 Ventas por canal",
        "",
        *_img(img["rep_canales"], "Repuestos por canal", "Ventas de repuestos · Por canal (torta)"),
        "",
        md_table(_usd_table(repuestos.by_channel(cur), "Canal"), pct_cols=("%",), right=(1,)),
        "",
        "---",
        "",
    ]


def _annex(bot: pd.DataFrame, d: pd.DataFrame, img: dict[str, str]) -> list[str]:
    """Anexo: distribución geográfica de las consultas y los negocios."""
    out = ["## Anexo: distribución geográfica", ""]
    if "Zona" in bot and len(bot):
        out += [
            "**Consultas por provincia:**",
            "",
            *_img(
                img["provincias_consultas"],
                "Consultas por provincia",
                "Reporte de consultas · Por provincia (ranking; el mapa no se descarga)",
            ),
            "",
        ]
    if d.empty:
        return out if len(out) > 2 else []
    zones, others = zone_table(d)
    if others:
        zones["Provincia"] = zones["Provincia"].replace(geo.OTHERS, f"Otras ({', '.join(others)})")
    top3 = zones[
        ~zones["Provincia"].isin(geo.NON_PROVINCE_ZONES)
        & ~zones["Provincia"].str.startswith("Otras")
    ].head(3)
    out += [
        "**Negocios por provincia**, a partir del código de área del teléfono:",
        "",
        *_img(
            img["provincias"],
            "Negocios por provincia",
            "Negocios Bitrix24 · Por provincia (vista barras; el mapa no se "
            "descarga, se puede reemplazar por una captura)",
        ),
        "",
        md_table(zones, pct_cols=("%",)),
        "",
    ]
    if len(top3):
        out += [
            f"- **Zona principal:** {_list_es(top3['Provincia'].tolist())}, con "
            f"{share(int(top3['Cantidad'].sum()), len(d), 'negocios')}.",
            "",
        ]
    return out


def _renumber(lines: list[str]) -> list[str]:
    """Numera las secciones y subsecciones de corrido: las que no tienen datos
    no van y dejarían un salto."""
    out, main, minor = [], 0, 0
    for line in lines:
        if re.match(r"## \d+\. ", line):
            main, minor = main + 1, 0
            line = re.sub(r"^## \d+\.", f"## {main}.", line)
        elif re.match(r"### \d+\.\d+ ", line):
            minor += 1
            line = re.sub(r"^### \d+\.\d+", f"### {main}.{minor}", line)
        out.append(line)
    return out


def build(
    bot: pd.DataFrame,
    deals: pd.DataFrame,
    period: periods.Period,
    funnel_counts: list[int] | None = None,
    today: date | None = None,
    *,
    prev_bot: pd.DataFrame | None = None,
    prev_deals: pd.DataFrame | None = None,
    portfolio: pd.DataFrame | None = None,
    cutoff: date | None = None,
    origins: pd.Series | None = None,
    parts: pd.DataFrame | None = None,
) -> str:
    """Markdown del informe del período. Lo que falta (``None``) no va.

    ``funnel_counts``: etapas del embudo (``funnel.funnel_counts``).
    ``prev_bot`` y ``prev_deals``: consultas y negocios del período anterior.
    ``portfolio``: negocios de todos los meses, para los cierres. ``cutoff``:
    día de la última importación de Bitrix.
    ``origins``: ``funnel.deal_origin`` de las derivadas. ``parts``: ventas de
    repuestos de todos los meses."""
    d = period_deals(deals, period.start, period.end)
    prev = period.previous
    prev_d = period_deals(prev_deals, prev.start, prev.end) if prev_deals is not None else None
    img = chart_names(period)
    out = [
        f"# {title(period)}",
        "",
        period_callout(period, today, cutoff),
        "",
        *_summary(bot, d, period, prev_bot, prev_d),
        *_incoming(bot, period, img),
        "---",
        "",
        *_conversion(d, period, img, funnel_counts, origins),
        "---",
        "",
        *_closings(d, period, img, portfolio),
        "---",
        "",
    ]
    stuck = _stuck(d, period, img)
    out += [*stuck, "---", ""] if stuck else []
    if len(d):
        out += [
            "## 5. Demanda de productos",
            "",
            *_img(
                img["maquinas"],
                "Demanda por tipo de máquina",
                "Negocios Bitrix24 · Por máquina y etapa (Total)",
            ),
            "",
            md_table(
                machinery_table(d),
                pct_cols=("%",),
                total_row={"Tipo de máquina": "TOTAL", "Cantidad": len(d)},
            ),
            "",
            *_img(
                img["maquinas_etapa"],
                "Tipo de máquina y etapa",
                "Negocios Bitrix24 · Por máquina y etapa (Etapas)",
            ),
            "",
            "> Tipo de máquina según el nombre del negocio. "
            f'"{MACHINE_OTHER}": nombres sin un tipo reconocible (revisar a mano).',
            "",
            "---",
            "",
        ]
    out += _parts(parts, period, img)
    out += _annex(bot, d, img)
    return "\n".join(_renumber(out))


def file_name(period: periods.Period) -> str:
    """'Reporte de actividad 2026-10.md' / '… 2026-T3.md' / '… 2026.md'."""
    return f"Reporte de actividad {period.slug}.md"


def md_builder(*args, **kwargs) -> Callable[[], bytes]:
    """Función sin argumentos para ``st.download_button`` (arma la nota recién
    al hacer clic), con los mismos parámetros que ``build``."""
    return lambda: build(*args, **kwargs).encode("utf-8")
