# Recepciones, fechas y cobros por producto — 27-10-2026

Una cotización admite varias recepciones parciales, varias facturas y varias fechas por factura. Cada fecha puede referirse a cantidades concretas de los productos recibidos. El cobro se registra contra su factura y puede dirigirse al vencimiento elegido, aunque se pague antes que otro.

## Capturar el seguimiento

1. En **Seguimiento**, selecciona la cotización y pulsa **Entregas parciales / facturas**.
2. En **Entregas y cantidades → Registrar entrega**, captura la fecha real y las cantidades efectivamente recibidas. Puedes adjuntar el acuse y relacionar la factura. El resto de las cantidades sigue pendiente. Si todavía no conoces las entregas, deja esa captura pendiente: no se deducen de una fecha de pago.
3. En **Facturas y vencimientos**, adjunta o busca los XML que ya corresponden a esa cotización. Cada factura conserva su UUID, importe neto, cobros, complementos y fechas propios.
4. Selecciona una factura y pulsa **Programar pagos**. Añade fecha e importe neto en cada fila, en orden de fechas. Para relacionar mercancía, selecciona la fila y pulsa **Relacionar productos recibidos con la fecha**. Introduce las cantidades procedentes de cada recepción. Al guardar confirmas su correspondencia con esa factura; revisa sus conceptos XML.
5. Repite la programación con las demás facturas de la cotización. Por ejemplo, la factura del equipo puede vencer el **13-11-2026** y la del trapo el **30-10-2026**. Estas fechas se capturan de forma independiente.

Los importes programados no pueden superar el saldo neto de la factura. **Importe informado** sirve para conservar una referencia antes de retenciones y no aumenta el saldo. Los ejemplos y las capturas usan datos ficticios; esta actualización no asigna fechas ni entregas a registros reales por semejanza de nombre, UUID incompleto o importe aproximado.

## Registrar el dinero recibido

En la tabla inferior de **Facturas y vencimientos**, selecciona la fecha y pulsa **Cobrar fecha seleccionada**. El formulario prepara la factura, el vencimiento y su saldo. Captura el importe realmente recibido, la fecha real, el medio y la referencia. Puedes recibir solo una parte del vencimiento. Para cobrar otra factura o distribuir el pago entre facturas, registra la porción que corresponde a cada una.

Si ya registraste el cobro o lo aplicaste desde el complemento, usa **Asignar cobro a esta fecha**. Esta acción reparte dinero existente y conserva la fecha real del cobro. Admite asignar partes de un mismo cobro a varias fechas de su misma factura. La suma no puede superar el cobro ni el importe del vencimiento. No crea un segundo ingreso. Usa **Corregir asignación** para retirar un destino explícito; el dinero vuelve a la distribución automática por fechas y el cambio queda en la bitácora.

Los destinos explícitos tienen prioridad. El resto del dinero de la factura se aplica a sus vencimientos en orden de fecha. Los abonos de otra factura nunca liquidan estos vencimientos. Los cobros antiguos incluidos al reprogramar el saldo no vuelven a utilizarse en la nueva programación. Si se anula uno de esos cobros, revisa el saldo sin fecha y reprográmalo antes de asignar nuevos destinos.

El selector de vencimiento también aparece al registrar un cobro desde **Cobros y pagos**. Si no eliges un destino, continúa la distribución automática por fechas.

## Consultar calendario, mapa y comprobantes

- El calendario muestra cada vencimiento pendiente por separado, con sus productos, recepción de origen, factura e importe pendiente. **Abrir orden** sobre ese evento abre la factura y el vencimiento correspondientes.
- **Ver productos y cobros** muestra la relación completa de la fila seleccionada. Las tablas permiten desplazamiento horizontal y los divisores permiten repartir su altura.
- El mapa de seguimiento incorpora los productos y las referencias a las recepciones y cobros asignados. Una referencia visual no suma otro ingreso.
- Los complementos siguen conciliándose por UUID de factura y FechaPago. Reutilizar el mismo cobro conserva su destino y evita duplicar dinero. Si un REP abarca varias facturas, cada movimiento mantiene su factura.
- Diagnóstico señala vencimientos sin productos relacionados, referencias a recepciones anuladas, bases de cobro anuladas y asignaciones cuya factura cambió por una corrección.

Relacionar productos es una confirmación administrativa: no modifica cantidades, claves, impuestos o totales de un CFDI timbrado. Una misma mercancía financiada puede figurar en varias fechas del mismo acuerdo; sus referencias no representan nuevas entregas ni facturación adicional. Las cantidades recibidas solo se contabilizan desde las recepciones reales. El periodo fiscal continúa dependiendo de los cobros y de los XML correspondientes, nunca de las fechas estimadas.

## Conservación de información

Se añaden tres tablas SQLAlchemy: `invoice_due_products`, `invoice_due_contexts` y `payment_due_allocations`. La actualización crea las tablas al abrir la aplicación. Conserva cotizaciones, XML, entregas, calendarios y cobros previos. No reconstruye automáticamente vínculos históricos que no se hayan confirmado.

Las reprogramaciones conservan sus filas y referencias anteriores como historial. Los cobros nuevos y su destino se guardan en una sola transacción; si el vencimiento es incorrecto se revierte el registro del cobro. Los bloqueos de escritura impiden que dos ventanas distribuyan más dinero del disponible. Antes de este cambio se guardaron respaldos locales de la base y del código en `output/`.
