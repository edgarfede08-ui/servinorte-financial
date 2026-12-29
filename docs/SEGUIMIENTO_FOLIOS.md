# Facturas y complementos desde Seguimiento — 17-10-2026

Abre **Seguimiento → selecciona la orden → Editar operación / estado**. La ventana tiene dos pestañas: **Operación y estado** y **Documentos y conciliación**.

1. Selecciona el estado deseado. Los estados Factura subida al portal y Complemento de pago subido abren la pestaña de documentos.
2. **Buscar folio registrado** consulta la base de la aplicación por folio, UUID, cliente o archivo. Muestra CFDI activos compatibles y PDF/ZIP ya adjuntos a esa orden.
3. **Adjuntar XML / PDF / ZIP** abre directamente el explorador de archivos. Puedes seleccionar varios archivos. Los XML contenidos en ZIP se leen y los archivos del mismo folio se relacionan.
4. Revisa la tabla. Las facturas ya vinculadas se conservan. Los complementos se detectan por el UUID de sus documentos relacionados; no se asignan únicamente por monto o nombre.
5. Activa **Conciliar los cobros de estos complementos al guardar**. Al seleccionar el estado 6 se activa esta opción. La tabla presenta FechaPago del XML, importe y el cobro que se utilizará.
6. Si ya capturaste el cobro, elige **Reutilizar #…**. Si no existe, se registra a partir del XML al guardar. Las coincidencias múltiples requieren elegir el movimiento correcto.
7. Si la fecha manual difiere de FechaPago, revisa cuál es correcta. Para adoptar la del XML marca la confirmación de fecha. Se conservan importe, banco, movimiento y comprobantes; la bitácora registra ambas fechas. La fecha elegida también determina el periodo fiscal y el estado de cuenta. Si el error está en el XML, conserva el cobro y registra el complemento corregido desde Facturas y XML.
8. **Guardar** aplica vínculos, conciliación y estado en una misma transacción. Si falla una validación no se confirma parcialmente el expediente. **Cancelar** descarta la preparación.

## Ejemplo ORD-2026-00007

La factura PPD y el complemento ya están importados. El complemento declara pago el **02-10-2026**, y el cobro manual está fechado **17-10-2026**. La diferencia impedía reutilizarlo automáticamente.

La ventana detecta ambos documentos y propone reutilizar el cobro existente. Si 02-10-2026 es la fecha correcta, confirma el cambio y guarda el estado 6. No vuelvas a registrar el importe como otro cobro. La corrección se comprobó en una copia temporal; el registro real no se cambió automáticamente.

## Cuando solo tienes PDF/ZIP

Selecciona la evidencia ya adjunta o carga el archivo y marca **Confirmo esta etapa con PDF/ZIP; queda pendiente el XML fiscal**. Se conserva como confirmación administrativa con evento y pendiente en Diagnóstico. Para confirmar un complemento de esta manera debe existir un cobro real registrado; el PDF no crea dinero ni permite calcular impuestos por sí mismo. La modalidad Sin comprobante fiscal debe cambiarse antes de registrar una etapa de factura/complemento timbrado.

Cuando tengas el XML, adjúntalo y concilia sus datos. No se modifica un PDF ni se inventa un CFDI a partir de su contenido. El estado del portal sigue siendo una confirmación tuya: la aplicación no carga documentos al SAT o al portal de proveedores.

## Complementos con varias facturas

Solo se aplican los pagos de las facturas vinculadas o seleccionadas para la orden abierta. Las demás órdenes conservan sus cobros y estados. Si el complemento contiene varias facturas todavía sin orden, elige primero cuál corresponde a esta operación; el programa no agrupa todas por suposición.

Las facturas de otro cliente, moneda, orden o excluidas se rechazan. Las sustituciones pendientes deben resolverse desde Correcciones; no se reactiva un original sustituido para completar una etapa. Los recibos administrativos inmutables requieren revisar su anulación antes de modificar la fecha de su cobro.
