# Línea de cotizaciones y mercancía · 07-12-2026

La aplicación agrupa internamente por ORD, pero la lista y el encabezado dan prioridad al folio C y al nickname opcional de cada cotización. Archify distribuye el mapa; las tarjetas y sus acciones funcionan dentro de la aplicación de escritorio.

## Flujo de trabajo

Cotización → mercancía documentada / confirmada → factura de esos productos → complemento de pago → cobro conciliado. Las OC del cliente siguen disponibles como vínculo opcional. Los estados y las cargas al portal son burbujas indicadoras; no crean ramas comerciales. El estado administrativo se conserva en el detalle y la barra inferior, sin un cuadro adicional de «Seguimiento».

1. Selecciona una cotización en la lista lateral. Puedes buscar folio, nickname, cliente o grupo interno.
2. Adjunta un comprobante mediante clic derecho → Relacionar o adjuntar factura / complemento. Declara su tipo antes de guardar.
3. En la mercancía, pulsa **Ver**. Compara cantidades cotizadas, documentadas en XML y recibidas. Las columnas adicionales muestran las descripciones, unidades y folios para detectar referencias distintas o especificaciones incompatibles.
4. **Confirmar / capturar cantidades** abre una recepción. Al seleccionar XML se proponen cantidades por referencia única, descontando lo ya recibido con esa factura. Son editables. Revisa productos, unidades y fecha real, y marca la confirmación antes de registrar. Un documento subido no inserta automáticamente mercancía recibida.
5. Programa vencimientos y registra cobros en Entregas y facturas. Cada factura conserva su calendario y sus complementos. Una previsión no representa dinero recibido.

En una entrega parcial, las cantidades restantes aparecen como mercancía pendiente de entrega. Las siguientes recepciones forman ramas de mercancía; no duplican la cotización vigente.

El botón **Ver** de mercancía pendiente presenta el saldo acumulado por partida: cantidad cotizada, recibido en todas las recepciones vigentes y pendiente por entregar. Conserva las partidas completas con pendiente cero. Las entregas anuladas no se descuentan; las facturas por sí solas tampoco cuentan como recepción. Cada rama dividida utiliza su propia cotización, aunque comparta referencias de producto con otra. En una recepción histórica, la cantidad de esa recepción se conserva y la columna Pendiente refleja el saldo acumulado actual.

## Editar, corregir y dividir

- **Editar cotización** guarda una versión hija que continúa la misma línea. Permite cambiar partidas, cantidades, precios, nickname y condiciones. Las versiones anteriores siguen disponibles como información y PDF.
- **Corregir cotización** conserva una versión hija identificada como corrección, útil para destinatario, fecha o términos incorrectos. Continúa la línea existente.
- **Dividir cotización** es la acción que abre una rama de cotización explícita. La primera hija sustituye la base padre para evitar sumar ambos importes; otras hijas expresamente divididas pueden coexistir como líneas independientes. Revisa sus productos y cantidades.

Solo la última versión compatible de cada línea se utiliza como base operativa. Al adoptarla se conservan IDs, cantidades y descripciones de recepciones reales; sus partidas se reubican por referencia única. Si elimina un producto entregado, cotiza menos de lo recibido o no respalda facturas activas, queda pendiente de conciliación. La comparación muestra la última propuesta y bloquea nuevas capturas con una base anterior hasta resolverla. No se alteran XML ni cantidades recibidas para hacer coincidir los documentos.

Los borradores conservan también si se estaba editando, corrigiendo o dividiendo. Se retoman desde **Pendientes → Cotizaciones → Abrir pendiente**.

## Recepciones y comprobantes

Las tarjetas de mercancía muestran su folio de factura o recibo y el botón **Ver**. Si no hay folio, indican comprobante pendiente. **Relacionar factura existente** exige confirmar correspondencia. **Relacionar partida XML** permite indicar el concepto exacto y, si procede, una conversión explícita entre cantidad recibida y cantidad facturada. Se conservan las unidades y descripciones originales para revisarlas.

**Generar PDF de mercancía entregada** produce una relación administrativa con cliente, fecha, productos, cantidades y espacio para recepción/firma. Requiere una recepción real; no es un recibo de dinero y no modifica cobros ni impuestos. Su archivo se conserva como comprobante de esa recepción.

Los formatos PDF / XML / ZIP abren los adjuntos verificados. **ACUSE** abre la evidencia disponible. El clic en una factura muestra el ticket XML; **Ampliar ticket** incluye una tabla completa y una pestaña de seguimiento. Las referencias de facturas o complementos compartidos representan el mismo UUID y no vuelven a sumar su importe.

## Declarar documentos y refacturaciones

Elige **Factura**, **Factura corregida**, **Complemento de pago**, **Complemento corregido**, **Recibo** o **Confirmación manual**. El tipo declarado se compara con el XML. Puedes adjuntar archivos, seleccionar un folio de la carpeta de documentos o elegir uno registrado en la base. Los archivos sin XML conservan su carácter administrativo y quedan pendientes de completar.

En **Refacturación · factura o complemento**, elige el original y adjunta el corregido. Puedes añadir un PDF de acuse, opcional y recomendado. La secuencia conserva original → corrección → corregido. La acción **Aplicar refacturación registrada** confirma la sustitución local y permite conservar los cobros cuando corresponde. **Adjuntar acuse de corrección** añade posteriormente el respaldo al mismo proceso. La aplicación no realiza cancelaciones ni trámites ante el SAT.

Una confirmación manual requiere referencia y explicación de la acción. No crea un CFDI, un cobro o una cantidad recibida por sí misma. Los recibos y comprobantes se pueden asociar a una recepción concreta. Si se adjuntan antes de capturar cantidades, el mapa mantiene una mercancía pendiente de confirmación con botón Ver.

## Atender pendientes

**Entregas parciales / pendientes**, al pie del lienzo, escanea todas las operaciones. El filtro **Solo mercancía parcialmente entregada** muestra lo que queda por recibir. También se listan revisiones pendientes de adoptar, XML con cantidades sin confirmar, comprobantes sin recepción y diferencias entre productos recibidos y facturados. Las unidades y especificaciones distintas deben revisarse en la comparación.

La barra **Pendientes** permite abrir las confirmaciones de mercancía y los casos de última revisión incompatible. Las correcciones no resueltas y los complementos por conciliar conservan sus tareas fiscales y financieras.

## Navegación

☰ abre las cotizaciones. 💰 reúne cobros, pagos y RESICO. 🏪 contiene catálogos, registros y calendario. ⚙ reúne sincronización, datos fiscales, respaldos y diagnóstico. Arrastra el lienzo y usa Ctrl + rueda para zoom. **Ver facturas** acerca la zona de mercancía y facturación; **Encajar** muestra el conjunto. Los paneles laterales se ajustan y el detalle se cierra con ×.

Google Calendar mantiene los permisos configurados y los identificadores de sus eventos. Los productos y totales de pagos estimados provienen del XML; no se prorratean impuestos de una factura completa como si cada vencimiento fuera otro CFDI. La siguiente sincronización refleja los cambios administrativos y conserva el historial local.

## Respaldo y conservación

Antes de esta actualización se guardaron copias privadas de base y código en output/reestructura-flujo-07-12-2026. Los archivos originales, los eventos y las cantidades recibidas se conservan. Las reparaciones solo vinculan coincidencias únicas o sustituciones confirmadas por el usuario. El informe JSON de reparación y la revisión final quedan en esa carpeta, excluida de Git junto con base, documentos y credenciales.
