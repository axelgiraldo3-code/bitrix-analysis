La aplicación guarda una copia de la información para abrir más rápido. Por eso, algunos cambios recientes pueden tardar en verse.

| Información | Cómo se actualiza |
|---|---|
| Consultas de WhatsApp | Sola, cada pocos minutos |
| Negocios de Bitrix24 y teléfonos usados para clasificar | Al importar el export de Bitrix24 (ver abajo) |
| Ventas de repuestos | Al guardar cada venta; no pasan por "Cambios pendientes" |

En la barra lateral, bajo "Datos", se indica cuándo se importó Bitrix24 por última vez. Pasados {{dias_bitrix}} días figura como desactualizado.

## Importar el export de Bitrix24

Bitrix24 ya no permite que la aplicación lea los negocios directamente, así que se cargan desde un archivo exportado:

1. En Bitrix24, entrar en CRM › Negociaciones, pipeline de venta de máquinas, vista de lista.
2. Quitar los filtros para que aparezcan todos los negocios, incluidos los cerrados.
3. En el menú de configuración de la lista, elegir "Exportar a CSV" con todos los campos (también los del contacto).
4. En la aplicación, presionar "Importar export de Bitrix", subir el archivo y, después de revisar la comparación, presionar "Importar".

El archivo se sube tal como lo descarga Bitrix24, sin abrirlo antes en Excel: Excel corta los teléfonos y deja de reconocerse a quién pertenecen.

Cada importación actualiza los negocios de todos los meses con su situación actual y la lista de teléfonos que se usa para clasificar las consultas como DERIVADO A BITRIX. Sólo se toman los negocios de venta de máquinas; los de repuestos o mantenimiento cargados en el mismo pipeline no se cuentan.

### Comparación antes y después

Antes de importar se compara el archivo con los negocios que ya están en la aplicación: cuántos había, cuántos quedan, cuántos son nuevos, cuántos faltan y la diferencia en cada etapa.

Si faltan negocios, se muestra la lista y hay que confirmar para poder importar. Lo habitual es que el archivo se haya exportado con filtros: en ese caso conviene cerrar la ventana y exportarlo de nuevo sin ellos. Si esos negocios se eliminaron en Bitrix24, se puede confirmar.

Al terminar, la aplicación vuelve a leer lo guardado e indica si coincide con el archivo.

### Historial de cambios de etapa

Bitrix24 sólo informa la etapa actual y la anterior. Por eso, en cada importación la aplicación guarda qué negocios cambiaron de etapa y cuándo, para poder medir más adelante cuánto tarda cada paso. Si un negocio cambia dos veces entre dos importaciones sólo se registra la última, así que conviene importar al menos una vez por semana.

## Otros botones

- "Limpiar caché": descarta la copia guardada y vuelve a leer todo. Sirve cuando se modificó algo directamente en la planilla.

## Aviso "reintentá en un minuto"

Si se hacen muchas consultas en poco tiempo, Google limita por un momento el acceso a las planillas. La página sigue funcionando, pero algunos meses pueden aparecer sin datos. Basta con esperar un minuto y volver a cargar.
