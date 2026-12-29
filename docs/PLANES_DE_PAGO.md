# Calendario y recibos administrativos

Disponible exclusivamente para operaciones en MXN con modalidad **Sin comprobante fiscal**, sin facturas I/E vinculadas y que no estén canceladas. La modalidad se elige en una cotización nueva o en **Seguimiento → Editar operación / estado → Comprobante de la operación**. Las operaciones anteriores quedan **Por definir**, sin cambiar su información.

## Crear un acuerdo

1. En **Cobros y pagos → Calendario sin comprobante fiscal**, pulsa **Crear calendario** y selecciona la operación. También puedes hacerlo desde **Seguimiento → Calendario de pagos**.
2. Indica periodicidad semanal, quincenal (cada 15 días) o mensual, primera fecha y número de cuotas. El anticipo es opcional y tiene su propia fecha.
3. Pulsa **Generar vista previa**. Para un acuerdo personalizado, edita las fechas, importes y conceptos con doble clic. Las fechas deben estar ordenadas y la suma debe coincidir con el total de la operación.
4. Guarda el calendario. **Programar cuotas no registra ingresos ni reduce el saldo**.

El calendario cubre toda la compra, incluidos anticipos y abonos ya registrados. Los pagos reales se distribuyen desde la primera cuota hacia las siguientes; un mismo abono puede cubrir varias cuotas. Mensual mantiene el día original: 31 de enero pasa a 28/29 de febrero y vuelve al 31 de marzo. Los centavos se reparten sin alterar el total.

La tabla muestra primero vencimiento, estado y saldo pendiente, para que sean visibles en pantallas pequeñas. Puedes filtrar cuotas pendientes, parciales, vencidas o pagadas y buscar por cliente, orden, concepto o fecha. El vencimiento se evalúa con la fecha local al actualizar/abrir el programa.

## Recibir un abono y emitir su recibo

1. Selecciona una cuota y pulsa **Registrar abono de la operación**, o utiliza **Registrar abono** en Seguimiento. El abono se aplica a las cuotas más antiguas, aunque hayas seleccionado una cuota posterior.
2. Captura fecha efectiva, importe y medio de pago (por ejemplo, efectivo o transferencia / banco). La referencia y el comprobante bancario son opcionales.
3. Al guardar se actualizan el saldo de la operación, las cuotas y el estado de cuenta administrativo. Se crea un folio de recibo `RA-año-consecutivo` y se genera/abre su PDF automáticamente.
4. Para volver a abrirlo: **Cobros registrados → seleccionar abono → Abrir / regenerar recibo administrativo PDF**. El botón solo se habilita para pagos con recibo administrativo.

Los recibos se guardan en `data/recibos/` y entran en el respaldo del programa. Incluyen cliente, orden, concepto, fecha, medio de pago, referencia, importe, saldo anterior y saldo restante al registrar. Su leyenda es **COMPROBANTE ADMINISTRATIVO - SIN EFECTOS FISCALES**.

La instantánea de datos e importes se conserva en SQL. Reimprimir no crea otro pago ni actualiza el saldo histórico del recibo con abonos posteriores. Si falla la generación/apertura del PDF, el pago queda guardado y se puede regenerar desde Cobros registrados; no es necesario volver a capturarlo. Los abonos antiguos que se registraron antes de seleccionar esta modalidad no reciben retroactivamente un folio ni saldos históricos inventados.

## Cambios y correcciones

- **Sustituir calendario** exige un motivo y conserva todas las versiones. Los abonos siguen perteneciendo a la operación y se distribuyen en el acuerdo vigente.
- **Cancelar calendario** conserva los abonos, sin anular ni borrar dinero recibido.
- **Anular seleccionado** en Cobros registrados exige motivo, revierte el abono en las cuentas y reabre las cuotas. Al reimprimir ese recibo se obtiene una versión marcada **ANULADO**; la versión emitida originalmente se conserva como evidencia histórica.
- Si cambia el total de la operación, Diagnóstico indica que debes revisar y sustituir el calendario.
- Cambiar la modalidad a **Con comprobante fiscal** o cancelar la operación cancela el calendario vigente. No borra abonos ni recibos previos. Se permite reimprimir la evidencia histórica; los nuevos cobros de operaciones facturadas no generan estos recibos.
- Para vincular una factura, primero cambia la modalidad en Seguimiento. La importación/vinculación de XML y folios fiscales bloquea su enlace con una operación todavía marcada Sin comprobante fiscal.

La modalidad identifica el documento del flujo administrativo; no determina por sí sola si un ingreso tiene obligaciones fiscales. Se mantiene la conciliación fiscal del programa: los abonos sin CFDI se muestran como pendientes de conciliación y no se incorporan automáticamente al cálculo fiscal basado en XML.
