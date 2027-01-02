## Consultas de WhatsApp

El asistente de WhatsApp registra un resumen de cada conversación y lo actualiza mientras avanza. La aplicación toma esos registros y agrega:

- Provincia: se deduce de la característica del teléfono. Los números de otros países figuran como "Extranjero", los que no tienen número como "Sin identificar" y los argentinos con una característica que no figura en la numeración oficial como "Sin verificar". La característica 11 (Ciudad de Buenos Aires y Gran Buenos Aires) se cuenta dentro de Buenos Aires.
- Localidad: también sale de la característica, según la numeración geográfica del ENACOM. Cada característica corresponde a una localidad cabecera (la 11 figura como AMBA).
- Área de interés: área a la que el asistente derivó la conversación (Máquinas, Repuestos o Servicio Técnico). Si no se puede determinar, figura como "No identificado".

Si una persona escribe varias veces en el mismo mes, sus conversaciones se agrupan y cuenta como una sola consulta, también si el número es de otro país. En el detalle se pueden leer todos los resúmenes.

Los números de prueba o internos se excluyen para que no se cuenten como consultas.

## Clasificación interna

Cada consulta recibe una clasificación que indica su calidad real.

| Clasificación | Significado |
|---|---|
| DERIVADO A BITRIX | Interés real en maquinaria; se derivó a un asesor comercial. |
| VENTA DE REPUESTOS | Terminó en una venta de repuestos. |
| DERIVADO A TÉCNICA | Consulta real de servicio técnico. |
| DERIVADO A RRHH | Búsqueda laboral, propuestas comerciales y similares. |
| NECESIDAD INCOMPATIBLE | Necesidad real que Cotear no cubre. |
| SIN RESPUESTAS | La persona dejó de responder. |
| SIN INTERES | Sin intención de compra; suelen ser ofrecimientos de servicios o mensajes no deseados. |
| SIN CLASIFICAR | Consulta que todavía no se revisó. |

SIN RESPUESTAS y SIN INTERES se agrupan como "sin interés real".

### Clasificación automática

Algunas consultas se clasifican solas:

- Números de otros países: SIN INTERES.
- Teléfonos que ya figuran en un negocio de Bitrix24: DERIVADO A BITRIX. El nombre del contacto se reemplaza por el registrado en Bitrix24.
- Consultas que el asistente derivó a servicio técnico: DERIVADO A TÉCNICA.
- Personas que dejaron de responder sin decir qué necesitaban: SIN RESPUESTAS.
- Conversaciones que se cerraron sin una necesidad identificada: SIN INTERES, o DERIVADO A RRHH si se trata de un currículum o una búsqueda laboral.

Las tres últimas pueden cambiar solas si la conversación continúa, hasta que se confirmen a mano. Si la persona llegó a decir qué necesitaba y después dejó de responder, la consulta queda SIN CLASIFICAR para revisarla.

VENTA DE REPUESTOS no se asigna sola: se reserva para las ventas concretadas. Una consulta por repuestos se reconoce por su área de interés.

El resto queda SIN CLASIFICAR hasta que se revise en [[Clasificación manual]]. Una clasificación hecha a mano siempre prevalece sobre la automática.

## Negocios de Bitrix24

Los negocios llegan desde el archivo que se exporta de Bitrix24 y se importa en la aplicación (ver [[Actualización de los datos]]). Se toman los del pipeline de venta de máquinas, con su etapa actual y la anterior, las fechas de creación y del último cambio de etapa, el cliente, la empresa, el teléfono, la fuente, el motivo de baja, el responsable y la información de origen del contacto.

El tipo de máquina se obtiene del nombre del negocio. Se reconocen las variantes más comunes; por ejemplo, "centro de torneado" se cuenta como Torno CNC y "VMC" como Centro de mecanizado. Si el nombre no menciona la máquina, el negocio queda como "Otro / Sin clasificar". La lista completa está en [[Tipos de máquina]].

Las fuentes y los motivos de baja escritos de distintas formas se cuentan juntos, y cada uno conserva el mismo color en todos los gráficos.

## Ventas de repuestos

Se cargan a mano en la página [[Ventas de repuestos]], con importes en dólares e IVA incluido. No dependen de las consultas ni de Bitrix24.
