## Indicadores

Cada página empieza con una fila de indicadores. Cada uno muestra el valor del período elegido, la diferencia con el período anterior y una pequeña línea con la evolución de los últimos meses (sólo con el período Mes).

### Comparación con el período anterior

Se compara con el período anterior de igual duración: un mes con el mes previo, un trimestre con el trimestre previo, un año con el año previo y un rango de fechas con la misma cantidad de días inmediatamente anteriores. Debajo de la diferencia se indica el período de comparación, por ejemplo "vs. sep-26". En el [[Dashboard]], ese período figura en el encabezado.

Si no hay información del período anterior, aparece la leyenda "sin datos del período anterior", que no equivale a cero.

### Colores

El color de la diferencia indica si el cambio es favorable.

| Color | Indicadores |
|---|---|
| Verde al subir, rojo al bajar | Consultas, negocios, cerrados, ganados, los indicadores de ventas de repuestos y las categorías principales (provincia, área, fuente) |
| Verde al bajar, rojo al subir | Porcentaje sin interés real y motivo de baja más frecuente |
| Gris | Negocios en curso y vida de negocio, que no son buenos ni malos por sí mismos |

Cuando el indicador es un porcentaje, la diferencia se expresa en puntos porcentuales (p.p.). Pasar de 20 % a 25 % es una suba de 5 p.p.

### Indicadores de categoría

Algunos indicadores muestran un nombre en lugar de un número, como la provincia con más consultas. En ese caso, la diferencia indica cuántos casos más o menos tuvo esa categoría respecto del período anterior (en el producto estrella, cuánto cambió su facturación). Si en el período anterior la primera era otra, se aclara cuál ("antes Salta").

### Línea de evolución

Muestra los últimos {{meses_tendencia}} meses; el último punto corresponde al mes elegido. Al pasar el cursor sobre un punto se ve el mes y su valor. La línea toma el color de la diferencia y se interrumpe en los meses sin datos.

Sólo aparece cuando el período elegido es un mes. En los indicadores de categoría, sigue a la categoría que hoy está primera, aunque en meses anteriores haya liderado otra.

## Tarjetas de gráficos

En la esquina superior derecha de cada tarjeta (salvo en el Dashboard) hay dos controles:

- Los íconos de gráfico y de tabla alternan entre el gráfico y una tabla con sus valores exactos.
- En algunas tarjetas, otro selector cambia la forma de presentar los mismos datos, por ejemplo barras o torta.

Las etiquetas de barras y porciones muestran el porcentaje: sobre el total del gráfico o, en las barras divididas en tramos, dentro de cada barra. Al pasar el cursor sobre una barra, una porción o una celda se ve su detalle con la cantidad. El ícono de descarga de cada gráfico lo guarda como imagen SVG de 800 × 600, siempre del mismo tamaño sin importar la pantalla o el zoom, y nítida en el PDF del informe. Los mapas y los gráficos del Dashboard no tienen esta opción.

Los porcentajes de las tortas se redondean por separado, por lo que a veces suman 99,9 % o 100,1 %.

## Datos completos

Al final de las páginas de consultas y de negocios hay una sección desplegable con la tabla completa que alimenta los gráficos y un botón para descargarla y abrirla en Excel.
