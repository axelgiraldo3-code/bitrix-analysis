Muestra los negocios de venta de máquinas creados en el período elegido y la situación en la que se encuentran hoy.

## Cómo se cuentan los negocios

Se toman los negocios creados dentro del período, con su etapa actual. Un negocio creado en marzo y ganado en agosto figura como ganado al consultar marzo y no aparece al consultar agosto.

De esta forma se evalúa la calidad de lo que ingresó en cada período. La contrapartida es que los períodos recientes siempre muestran menos negocios cerrados que los antiguos, porque sus negocios todavía no tuvieron tiempo de avanzar. Por eso es más justo comparar períodos cercanos entre sí que un mes reciente con uno de hace un año.

## Período

En la barra lateral se elige (y se comparte con Reporte de consultas y Análisis preliminar) un mes, un trimestre (T1 a T4), un semestre (S1 de enero a junio, S2 de julio a diciembre), un año o un rango de fechas. Los negocios son los de la última importación del export de Bitrix24 (ver [[Actualización de los datos]]).

## Indicadores

### Volumen

| Indicador | Qué muestra |
|---|---|
| Negocios del período | Negocios creados en el período. |
| En curso | De esos, los que todavía no se cerraron. |
| Fuente destacada | Fuente que generó más negocios. |
| Provincia con más negocios | Según la característica del teléfono del cliente. |

### Resultado

| Indicador | Qué muestra |
|---|---|
| Negocios cerrados | Negocios del período que hoy están ganados o perdidos. |
| Ganados | Negocios del período que hoy están en Cerrado Ganado. |
| Motivo de baja más frecuente | Motivo más repetido entre los negocios perdidos. Una baja es una mejora. |
| Vida de negocio | Días promedio entre la creación y el cierre de los negocios creados y cerrados dentro del período. |

La vida de negocio sólo considera los negocios que se crearon y se cerraron dentro del período. En períodos cortos refleja sobre todo los negocios que se resolvieron rápido. Por eso puede incluir menos negocios que "Negocios cerrados", que también cuenta los que se cerraron después.

## Evolución del período

Aparece cuando el período abarca más de un mes. Los meses que todavía no empezaron no se muestran.

### Mes a mes

Negocios creados en cada mes y cuántos de ellos ya se cerraron, en línea o en barras. La distancia entre ambas series corresponde a los negocios que siguen abiertos.

### Fuente principal

Para cada mes, la fuente que generó más negocios, con su color. Al pasar el cursor se ve qué parte del mes representa, por ejemplo "12 de 30 (40,0 %)". Permite ver si el canal principal cambia de un mes a otro, por ejemplo durante una campaña.

## Estado del pipeline

### Por máquina y etapa

Una columna por tipo de máquina, dividida según la etapa actual de sus negocios. Se muestran los {{tipos_maquina}} tipos con más negocios y el resto se agrupa en "Otros"; la tabla los incluye a todos. Cómo se determina el tipo: [[Tipos de máquina]].

Con la opción Etapas, el alto de cada tramo es la cantidad de negocios y su etiqueta, el porcentaje dentro de ese tipo (cada columna suma 100 %). Así se puede comparar qué proporción de cada tipo avanzó o se perdió, aunque las cantidades sean muy distintas.

La opción Total muestra sólo la cantidad de negocios de cada tipo, sin dividir por etapa. Es el gráfico de demanda de productos del informe mensual.

### Etapas del pipeline

Cantidad de negocios del período en cada etapa actual. Muestra dónde se acumulan, por ejemplo si la mayoría sigue pendiente de cotizar.

### Motivos de baja

Distribución de los motivos cargados en los negocios perdidos. Es la principal referencia para entender por qué no se concretan las ventas.

## Distribución de negocios

### Por fuente

Cantidad de negocios de cada fuente, de mayor a menor. Sólo aparecen las fuentes con al menos un negocio.

El selector cambia a barras segmentadas: cada fuente se divide según la etapa en la que están hoy sus negocios. Sirve para comparar qué canales traen negocios que avanzan y cuáles se pierden.

### Por provincia

Mapa con el porcentaje de negocios por provincia. El selector de la tarjeta permite verlo en barras. Al hacer clic en una provincia, el mapa, las barras y la tabla muestran sus localidades; "Todas las provincias" vuelve atrás.

### Por campaña

Negocios de clientes que llegaron por un anuncio, según la "Información de origen" cargada en el contacto de Bitrix (por ejemplo, "Anuncio de Facebook, campaña tornos convencionales"). Las variantes de escritura de una misma campaña se agrupan ("corte láser" y "cortadoras láser" cuentan como Cortadora láser).

El selector cambia la vista: Total muestra cuántos negocios trajo cada campaña; Por red los divide entre Facebook e Instagram; Por etapa muestra en qué etapa están hoy, para ver qué campañas traen negocios que avanzan.

## Cartera abierta

Negocios de todos los meses que todavía no se vendieron ni se cerraron, según la última importación de Bitrix24. No depende del período elegido. Los que están en Ganado en Desarrollo no se incluyen, porque ya se vendieron.

- Antigüedad por etapa: cuántos días pasaron desde el último cambio de etapa, en cuatro tramos (hasta 7 días, de 8 a 15, de 16 a 30 y más de 30).
- Por responsable: los mismos tramos para cada asesor. Aparece cuando el archivo importado trae el responsable del negocio.
- Los más demorados: los {{negocios_demorados}} negocios que llevan más tiempo en su etapa, para retomarlos primero.

## Lista de negocios

La tabla desplegable al final lista todos los negocios del período con sus datos principales y permite descargarlos.
