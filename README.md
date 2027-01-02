# COTEAR — Informe de Actividad Comercial

Aplicación Streamlit para analizar los reportes del bot de WhatsApp
(Neurolinks) y las negociaciones de Bitrix24 de Cotear SRL, y para registrar
las ventas de repuestos.

## Setup local

1. Crear entorno virtual e instalar dependencias:
   ```
   python -m venv .venv
   .venv\Scripts\activate            # Windows
   pip install -r requirements.txt
   ```
2. Completar `.streamlit/secrets.toml` (ver `secrets.example.toml`).
3. Crear el libro de destino (una vez):
   ```
   python -m scripts.create_destination_sheet "COTEAR - Persistencia"
   ```
   Pegar el `spreadsheet_id` que imprime en la sección `[google_sheets.dest]`
   del `secrets.toml`.
4. Ejecutar:
   ```
   streamlit run app.py
   ```
5. Importar los negocios: en Bitrix24, CRM › Negociaciones (pipeline Venta de
   máquinas, vista de lista sin filtros) › Exportar a CSV con todos los campos,
   y subir el archivo con "Importar export de Bitrix" en la barra lateral, sin
   abrirlo antes en Excel.

## Bitrix24

La API REST de Bitrix24 quedó fuera del plan que paga Cotear: los negocios se
cargan desde el export CSV de negociaciones. Cada importación regenera la
pestaña `YYYY-MM_Bitrix` de todos los meses con actividad (negocios creados o
con cambio de etapa ese mes, con su estado actual) y el índice
`_bitrix_telefonos`, en pocos pedidos a Sheets. Sólo se toman los negocios del
pipeline Venta de máquinas con tipo "Ventas de maquinas". Antes de importar se
compara el archivo con lo ya importado (si faltan negocios, hay que confirmarlo)
y después se relee la planilla para verificar que coincida. Para revisar un
export sin importarlo: `python verify_setup.py export.csv`.

## Estructura

```
app.py                      Punto de entrada: estilos, datos comunes, barra lateral y navegación
docs/ayuda/                 Notas de la Ayuda (Markdown estilo Obsidian, índice en Ayuda.md)
views/
  dashboard.py              Página "Dashboard" (inicio): KPI y gráficos principales en una pantalla
  reporte.py                Página "Reporte de consultas" (consultas del bot)
  negocios.py               Página "Negocios Bitrix24"
  repuestos.py              Página "Ventas de repuestos" (carga, edición y análisis)
  clasificacion.py          Página "Clasificación manual"
  analisis.py               Página "Análisis preliminar" (embudo e informe del período)
  ayuda.py                  Página "Ayuda": muestra las notas de docs/ayuda/
  importar.py               Diálogo "Importar export de Bitrix": comparación, importación y verificación
  common.py                 Filtros de período y de mes, tarjeta de provincias (mapa + ranking)
utils/
  data.py                   Carga con caché (bot, Bitrix, índice) y armado del mes / período
  ui.py                     CSS y componentes: KPI, tarjeta gráfico ⇄ datos, datos crudos
  charts.py                 Opciones de ECharts (torta, barras, columnas apiladas)
  kpis.py                   Variación de KPIs contra el período anterior
  metrics.py                Cálculo de los KPI de consultas y negocios, común a las páginas
  repuestos.py              Ventas de repuestos cargadas a mano: validación, cálculos y tabla del CSV
  sheets.py                 gspread I/O (fuente, pestañas mensuales, índice de teléfonos, ventas de repuestos)
  bitrix.py                 Lectura del export CSV de Bitrix24: actividad por mes e índice de teléfonos
  phone_ar.py               Formato '+54 9 <area> <local>', provincia y localidad (ENACOM) por código de área
  geo.py                    Conteo por provincia y localidad, mapa de provincias y de burbujas por localidad
  cache.py                  Limpieza, unificación mensual, reglas automáticas, áreas
  bot_report.py             Lectura del texto de los reportes del bot (sector, columna, detalle)
  informe.py                Informe del período descargable (nota Markdown)
  machinery.py              Clasificación de maquinaria por nombre del negocio
  pending.py                Cola de clasificaciones sin sincronizar
  periods.py                Período elegido (mes / trimestre / semestre / año / rango), anterior y textos
  branding.py, styling.py   Colores Cotear y coloreo de tablas
data/
  codigos_area_argentina.json   Código de área → provincia
  localidades_ar.json           Código de área → localidad cabecera y centroide (ENACOM + Georef)
  departamentos_ar.geojson      Departamentos y partidos (IGN vía Georef) para el detalle por provincia
  provincias_argentina.geojson  Contornos de provincias para el mapa (CABA dentro de Buenos Aires)
scripts/                    Creación del libro destino y generación de los datos geográficos
tests/                      Pruebas de funciones puras (pytest)
.streamlit/
  config.toml               Tema visual claro (fondo gris, tarjetas blancas, azul #01498E)
  secrets.toml              (NO commitear)
```

## Páginas

Navegación y filtros en la barra lateral; sólo se ejecuta la página abierta.
El período (mes, trimestre T1–T4, semestre S1–S2, año o rango de fechas) es el
mismo en Dashboard, Reporte de consultas, Negocios Bitrix24, Ventas de repuestos
y Análisis preliminar y se conserva al cambiar de página; Clasificación manual
usa sólo el mes. Se listan los meses con consultas o ventas y el actual.

- **Dashboard** (inicio): 6 KPIs (consultas, % sin interés real, negocios, en
  curso, cerrados, ganados) y 6 gráficos (consultas y negocios por mes, calidad,
  área de interés, etapas, máquinas y fuentes) en una pantalla, sin selectores ni
  descargas. Usa los mismos cálculos que Reporte de consultas y Negocios.
- **Reporte de consultas**: KPIs con variación contra el período anterior de
  igual duración (mini línea de 6 meses sólo con período Mes) (consultas,
  provincia y área principal, % sin interés real = sin respuestas + sin
  interés), distribución por clasificación (barras ⇄ torta), área de interés
  (barras sólidas por derivación interna ⇄ segmentadas por clasificación), mapa + ranking de provincias (clic en una
  provincia: detalle por localidad), día de la semana, día × hora y datos crudos del período.
- **Negocios Bitrix24**: mismo período compartido. Sólo
  cuenta los negocios **creados** dentro del período (con su etapa actual). Los
  KPIs se comparan con el período anterior de igual duración (mes, trimestre o
  año anterior; en un rango, los mismos días justo antes). Tipo de máquina ×
  etapa (total ⇄ etapas), motivos de baja (torta ⇄ barras), fuentes (sólidas ⇄
  apiladas por etapa), mapa + ranking de provincias (con detalle por localidad), campañas de anuncios
  (total ⇄ por red ⇄ por etapa), etapas del pipeline y lista de negocios (columna
  Tipo maquinaria oculta). "Cartera abierta": negocios sin cerrar de **todos** los
  meses a la última importación, por antigüedad en la etapa y por responsable, con
  los más demorados.
- **Ventas de repuestos**: carga manual en dólares con IVA incluido, una fila por
  producto y varios productos por venta (teléfono y e-mail opcionales). KPIs
  (facturación, ventas, ticket promedio, producto estrella), productos
  (facturación ⇄ unidades), canales (torta ⇄ barras), facturación mes a mes, tabla
  para editar o eliminar y *Exportar CSV* (`Fecha, Canal, Cliente, Producto,
  Facturado`). Se guardan en la pestaña `Repuestos_Ventas` del libro destino, que
  se crea con la primera venta; reintentar un guardado no duplica. La página abre
  aunque no se puedan leer los reportes del bot.
- **Clasificación manual**: selección de un reporte y guardado en cola; el
  botón *Sincronizar* de la barra lateral lo escribe en Sheets.
- **Análisis preliminar**: embudo consultas → derivadas → cotizadas → ganadas
  y "Descargar informe (.md)": borrador del reporte de actividad del período en
  Markdown (estilo Obsidian) que enlaza los gráficos descargados de la app. El
  título lleva el período y debajo un recuadro "Período analizado" lo detalla
  (nombre, meses, fechas y, si sigue en curso, hasta qué día hay datos). Incluye
  variaciones contra el período anterior, campañas, cierres del período y
  ventas de repuestos; las secciones sin datos no van.

### Diseño

- Gráficos con ECharts nativo (`st.echarts_chart`, dibujados en SVG): etiquetas
  en porcentaje, tooltip con la cantidad al pasar el mouse, sin controles de
  zoom y un ícono para descargar en SVG (vectorial) a 800 × 600 fijo, sin
  importar la pantalla. Torta con leyenda a la derecha; nombres largos de
  barras en 2 renglones; leyendas de barras en columnas parejas. El mapa de
  provincias usa Plotly sin barra de herramientas (ECharts nativo no admite
  contornos propios); al hacer clic en una provincia muestra su mapa político (departamentos) con
  burbujas por localidad y etiquetas con flecha.
- Tarjetas blancas con borde suave y esquinas de 8 px, sin sombra ni acentos
  de color. Sin emojis: íconos Material sólo en las acciones principales.
- Números con coma decimal ("14,3 %") en gráficos, mapa y KPIs; las tablas
  conservan el punto para seguir siendo ordenables.
- Cada tarjeta (salvo en el Dashboard) tiene el botón Gráfico ⇄ Datos: el gráfico se desliza y aparece
  la tabla. Es sólo CSS (`on_change="ignore"`), no vuelve a ejecutar la app.
  Cambiar el tipo de gráfico re-ejecuta sólo esa tarjeta (`st.fragment`).
- KPIs: verde/rojo según la polaridad del indicador. Indicadores negativos
  (bajar es bueno): % sin interés real y motivo de baja más frecuente. "En
  curso" y "Vida de negocio" son neutros y se informan en gris.
- Datos crudos al final, en un desplegable con su botón de descarga (CSV UTF-8
  con BOM).

## Reglas automáticas de clasificación

Se aplican al cargar los reportes del mes:

- Todos los reportes de un mismo número dentro del mismo mes calendario se
  **unifican** sobre el último (los resúmenes previos quedan debajo).
- Número extranjero → `SIN INTERES`.
- Teléfono presente en algún negocio de venta de Bitrix → `DERIVADO A BITRIX`,
  y el nombre se reemplaza por el de Bitrix. El cruce usa el índice
  `_bitrix_telefonos` (todos los negocios, se regenera al importar) más los negocios
  del mes.
- Según los campos "Columna" y "Sector" del reporte del bot ("sin sector" = falta
  o "-"), sin pisar las dos anteriores:
  - sin sector y columna Sin respuesta → `SIN RESPUESTAS`;
  - sin sector y columna Cerrados → `SIN INTERES`, o `DERIVADO A RRHH` si el
    título habla de un currículum o una búsqueda laboral;
  - sector Búsqueda laboral → `DERIVADO A RRHH`.
- Columna Serv. Tecnico (en los reportes anteriores a diciembre de 2026, `Tipo de
  contacto = SI_RESUMEN_G2`) → `DERIVADO A TÉCNICA`, también sobre Bitrix.
- Las que salen de "Columna" o "Sector" no se guardan en Sheets: el bot actualiza
  el reporte mientras avanza la conversación y se recalculan en cada carga.
- `VENTA DE REPUESTOS` no es automática: se reserva para ventas concretadas y se
  asigna a mano.
- Resto → `SIN CLASIFICAR` (placeholder: no se guarda en Sheets, así una
  coincidencia posterior con Bitrix lo reclasifica sola).

La clasificación manual sobrescribe cualquier valor previo y persiste en la
pestaña `YYYY-MM_Bot` del libro destino; sólo se escriben las filas que cambian.

## Tests

```
pip install -r requirements-dev.txt
pytest
```
