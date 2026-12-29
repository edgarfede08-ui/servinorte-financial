# SERVINORTE Financial V0.1

Public source snapshot and installation notes: [PUBLICATION.md](PUBLICATION.md).

Aplicación de escritorio en Python para cotizar, administrar clientes y productos, seguir órdenes de compra, registrar gastos e inversiones, importar CFDI y estimar IVA e ISR mensual de una persona física RESICO. Interfaz PySide6, base local SQLite y modelos SQLAlchemy.

Actualización 01-11-2026: pantalla principal con **lienzo Timeline UX y distribución Archify**, tarjetas, apertura PDF/XML, flechas de cobros y menú contextual. Las burbujas reúnen finanzas, catálogos y configuración. Google Calendar incorpora productos, precios y totales del XML en pagos estimados. Consulta [Guía del lienzo](docs/TIMELINE_UX.md).

Actualización 27-10-2026: en **Seguimiento → Entregas parciales / facturas**, cada fecha de pago puede relacionarse con productos recibidos concretos y recibir un cobro dirigido a esa fecha. Admite varias facturas por cotización y varias fechas por factura. Consulta [Recepciones, fechas y cobros por producto](docs/COBROS_POR_PRODUCTO.md).

## Abrir en esta computadora

Las dependencias ya están instaladas en `.venv`. Abre una terminal en esta carpeta y ejecuta:

```bash
./iniciar.sh
```

O desde cualquier carpeta:

```bash
/home/usuario/Documentos/SERVINORTE/SERVINORTE-Finnancial-V0.1/iniciar.sh
```

El entorno virtual utiliza el Python disponible en el runtime local de Codex. No requiere Tkinter. Si cambias de computadora, instala Python 3.12 o superior y ejecuta `./instalar.sh`; no copies `.venv`. En Windows, `iniciar.bat` crea el entorno e instala las dependencias cuando falta. El funcionamiento en Windows queda pendiente de validación en una computadora Windows.

## Primer uso

1. En **Configuración**, revisa razón social, RFC, dirección y contactos del emisor. Se tomó el RFC `XAXX010101000` de los XML: el formato anterior contiene `XAXX010101000`, una diferencia que debes revisar. El motor fiscal de esta versión está diseñado para persona física RESICO, régimen 626.
2. En **Clientes**, registra personas físicas, morales o genéricas. Guarda contactos, teléfonos, correo, RFC, CP, régimen y uso CFDI. Los desplegables muestran clave y nombre SAT; puedes buscar escribiendo la clave o una parte del nombre. El uso vacío se completa con G03; para datos fiscales específicos confirma la clave que corresponde con el receptor.
3. En **Productos**, guarda claves, descripción, unidad, precio sin IVA, costo de referencia y tasa IVA. Las tasas se expresan como `0.16` para 16%, `0.08` para 8% o `0` para cero; no determina por sí mismo la elegibilidad de una tasa.
4. En **Cotizador**, elige cliente, vigencia y moneda. Usa los buscadores de clientes/productos, agrega partidas del catálogo o partidas sin guardar en catálogo. **Añadir producto al catálogo** registra permanentemente el producto desde la misma ventana. Agrega partidas y ajusta cantidades, precios y descuentos. La casilla de retención ISR propone 1.25% para clientes morales. Para servicios sujetos a retención, marca **Servicio sujeto a retención de 2/3 del IVA** en el producto o partida y activa la opción de retención en la cotización. Calcula dos terceras partes del IVA de esas partidas (≈10.6667% de la base con IVA de 16%); no retiene el IVA de la mercancía. La tasa manual permanece disponible como alternativa. Confirma si el supuesto corresponde al servicio y receptor; no todo servicio lleva esa retención. Los PDF se guardan en `data/cotizaciones/` y se abren al generarlos.
5. **Crear revisión** conserva el original y su PDF como alternativa. **Usar cotización** la adopta como vigente y reemplaza el importe de esa rama en el pedido. **Recotizar / crear revisión** desde el mapa de seguimiento hace ambas cosas en secuencia cuando todavía no hay entregas o CFDI de ingreso activos; si ya hay movimientos, guarda la revisión como alternativa y avisa que no puede sustituir la base operativa mientras esos movimientos sigan activos. Los datos y partidas históricos son copias permanentes: editar un cliente o producto no cambia el PDF anterior.
6. En **Seguimiento**, activa **Requiere orden de compra** para habilitar requisición, tipo y código de documento y estatus OC. Captura entrega programada, fecha estimada de pago, comentarios y lo pendiente. **Agrupar cotización** reúne operaciones del mismo cliente/moneda sin movimientos en el origen; conserva la bitácora y marca la operación de origen como agrupada/cancelada. Úsalo para pedidos que agrupan varias cotizaciones.
7. Adjunta OC, documentos de entrega, PDF/XML, imágenes y evidencias de portal. Se copian al archivo permanente y se comprueba su hash en Diagnóstico. **Línea del tiempo / documentos** muestra las ramas de cotizaciones, una línea del tiempo con eventos y la bitácora completa. Puedes arrastrar la vista, ampliar con Ctrl + rueda y ver detalle al pasar el cursor sobre cada nodo. También permite abrir adjuntos.
8. En **Facturas y XML**, importa uno o varios XML de ingresos, egresos y pagos. La dirección emitida/recibida se reconoce por el RFC configurado. Los clientes de facturas emitidas se registran si no existen. Vincula cada factura al pedido correspondiente; debe coincidir el RFC y la moneda. Varias facturas pueden pertenecer al mismo pedido. El total del pedido se determina por ingresos activos menos egresos activos relacionados administrativamente.
9. **Confirmar cobro / pago** registra importe neto y fecha efectiva contra el CFDI. Admite parcialidades. Un XML PUE no se considera cobrado automáticamente. **Registrar abono** en Seguimiento admite abonos sin CFDI, que se excluyen del cálculo fiscal. Después usa **Cobros y pagos → Vincular abono a CFDI** para conciliarlos. Anula capturas incorrectas con motivo; quedan en el historial.
10. Importa el XML de complemento y pulsa **Aplicar complemento**. Reconoce las facturas por UUID, reutiliza un pago manual si fecha e importe coinciden y rechaza una aplicación que exceda el total o resulte ambigua. Reaplicar el mismo complemento no duplica cobros. Si el pago manual tiene fecha diferente, corrígelo mediante anulación y recaptura antes de conciliar.
11. En **Proveedores**, registra nombre, teléfono, correo, dirección y RFC opcional. Puedes registrar otro proveedor desde el formulario de gasto. En **Gastos e inversiones**, elige proveedor y categoría (Adquisición de mercancía, Equipos, Consumibles, Impuestos u Otro) y registra salidas administrativas en MXN, proveedores y pedido asociado. Elige **Sin CFDI** o **Adjuntar CFDI**; esta última opción habilita el selector de PDF/XML o de un XML ya importado. Al guardar, el XML se importa y vincula al gasto en una transacción. Los PDF se conservan como evidencia, sin extracción automática de impuestos. Para incluir su IVA, confirma el pago del CFDI y marca **IVA del gasto revisado como acreditable** en Facturas. Vincular el XML a un gasto no confirma automáticamente el pago. El costo de referencia de un producto no crea una inversión real: registra las salidas efectivas.
12. En **Estadísticas y RESICO**, selecciona cualquier fecha del mes con formato DD-MM-YYYY. **Estado de cuenta** muestra concepto y valor de cada movimiento: ingreso azul, egreso rojo, totales y balance. Cuando un pago de CFDI recibido ya está representado por un gasto registrado, se usa la salida administrativa y no se vuelve a sumar el pago. La pestaña **Desglose fiscal** conserva la estimación y su evidencia. Revisa el desglose y simula ingresos/IVA adicionales. En **Diagnóstico**, revisa pendientes, integridad y archivos. Exporta cualquier tabla a CSV y crea respaldos ZIP completos.

Todas las fechas capturadas usan `DD-MM-YYYY`. Las fechas de bitácora usan la zona de Ciudad de México. Los importes se capturan sin símbolos ni separadores de miles, con punto decimal.

## Estados

- 0. Cotización generada.
- 1. Cotización enviada.
- 2. Orden de compra recibida.
- 3. Mercancía entregada.
- 4. Factura subida al portal.
- 5. Pago recibido.
- 6. Complemento de pago subido.
- A. Pedido en proceso.
- B. Refacturación.
- C. Pendiente, con descripción obligatoria.
- D. Cotización cancelada, conservando el registro.

Los estados se confirman manualmente; las fechas y saldos son independientes. El estado 5 exige cobro completo; usa Pendiente para parcialidades. Los estados 4 y 6 requieren sus XML / complementos relacionados. La aplicación no se conecta al portal privado del parque, al SAT ni envía mensajes al cliente.

## Tu tabla anterior

En **Seguimiento → Importar historial CSV**, selecciona `docs/seguimiento_inicial.csv`. Contiene las 14 filas proporcionadas, con fechas DD-MM-YYYY y cantidades sin separadores. Importarla otra vez no duplica requisiciones. Se conservan los UUID como referencias en comentarios; no se crean CFDI inexistentes.

Los primeros cuatro saldos recibidos se conservan como cobros históricos sin fecha. No se inventó una fecha de pago. Para usarlos fiscalmente, anula el cobro histórico, importa y vincula el XML, y recaptura el cobro con su fecha efectiva. Las inversiones del ejemplo quedan como referencias en comentarios hasta registrar movimientos con fecha real.

No se asignó el RFC de MANUFACTURAS ZAPALINAME al cliente COMMERCIAL SEWING, INC.: el nombre de la plataforma y la razón social facturada pueden corresponder a entidades distintas. Confirma la razón social/RFC correcto en Clientes antes de vincular esos XML. Los estados originales, incluso cuando indican complemento pero recibido cero, quedan en comentarios; el estado inicial es **Pendiente de conciliación**.

## Cómo se estima el impuesto

**ISR:** base sin IVA, después de descuentos, de cobros confirmados amparados por CFDI activos. Aplica la tasa del tramo a toda la base mensual y resta ISR retenido. Los gastos e inversiones no reducen la base ISR RESICO. Los cobros parciales se prorratean contra el total neto del CFDI.

| Base mensual hasta | Tasa |
|---:|---:|
| 25,000.00 | 1.00% |
| 50,000.00 | 1.10% |
| 83,333.33 | 1.50% |
| 208,333.33 | 2.00% |
| 3,500,000.00 | 2.50% |

**IVA:** IVA cobrado menos IVA que te retuvieron y menos IVA de gastos efectivamente pagados y revisados como acreditables. Usa impuestos DR del complemento cuando existen; en los demás casos prorratea impuestos del CFDI. Los gastos con retenciones se excluyen del acreditamiento automático porque requieren revisar el entero y su momento de acreditamiento. Un IVA neto negativo se muestra como saldo a favor estimado. El excedente de retención ISR se muestra para revisión, sin prometer devolución ni compensación.

**Proyección:** suma a los cobros del mes los saldos de facturas vinculadas cuyo pago estimado está en ese mes y aplica el nuevo tramo ISR a la base completa. La simulación adicional permite explorar otros ingresos; no registra cobros reales. La proyección no incluye gastos futuros.

Fuentes oficiales consultadas el 13 de octubre de 2026: [LISR, artículo 113-E](https://wwwmatnp.sat.gob.mx/articulo/58780/articulo-113-e), [LISR, artículo 113-J](https://wwwmat.sat.gob.mx/articulo/59511/articulo-113-j), [LIVA, artículos 1-B y 5](https://www.diputados.gob.mx/LeyesBiblio/pdf/LIVA.pdf), [Complemento de pagos SAT](https://wwwmat.sat.gob.mx/consultas/92764/comprobante-de-recepcion-de-pagos). La tabla y sus fuentes están centralizadas en `financial/service.py` / configuración fiscal, para revisión y versionado futuro.

La estimación no consulta cancelaciones o vigencia SAT, no valida criptográficamente sellos ni XSD y no presenta declaraciones. Debes revisar las notas de crédito, CFDI de sustitución, monedas extranjeras, requisitos de acreditamiento, saldos fiscales anteriores y los demás ingresos que puedan afectar elegibilidad. Los impuestos adicionales a IVA/ISR se señalan para revisión. Los documentos de otras monedas se conservan administrativamente, pero los pagos y su conversión fiscal quedan pendientes. El margen mostrado en Seguimiento es total neto por recibir menos salidas administrativas, e incluye el efecto del IVA; no representa utilidad fiscal.

## Facturación y pendientes

La V0.1 genera **cotizaciones PDF** e importa **facturas y complementos ya timbrados**. La emisión y timbrado de CFDI queda pendiente de un proveedor PAC o del flujo oficial del SAT. No almacena e.firma, CSD ni contraseñas SAT. Los estados de envío, entrega y carga al portal son registros manuales con evidencias adjuntas.

La migración a PostgreSQL, acceso desde otras computadoras, autenticación, roles, TLS, cifrado, consulta de vigencia SAT y migraciones de esquema están detallados en `docs/ARQUITECTURA.md` como pendientes. No se debe compartir el archivo SQLite simultáneamente por red.

## Respaldo y recuperación

Usa **Diagnóstico → Crear respaldo ZIP** antes de una corrección importante y copia el ZIP a otra ubicación segura. Incluye una copia consistente de SQLite, PDF y adjuntos, incluso con WAL activo. `data/application.log` mantiene errores rotativos; no forma parte del respaldo.

Para restaurar: cierra la aplicación, conserva primero un respaldo de la carpeta actual `data`, verifica el contenido del ZIP y extrae su carpeta `data` en una carpeta distinta. Abre esa copia con:

```bash
./iniciar.sh --data-dir /ruta/a/la/copia/data
```

Comprueba Diagnóstico y los documentos antes de sustituir la base de trabajo. Los archivos locales y sus respaldos no están cifrados: protégelos con los permisos y el cifrado de disco del sistema.

## Comprobaciones

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
QT_QPA_PLATFORM=offscreen ./iniciar.sh --data-dir /tmp/servinorte-prueba --smoke
```

Las pruebas cubren importación XML, aritmética decimal, descuentos, tasas RESICO, pagos parciales por mes, conciliación REP, duplicados, estados, snapshots, agrupación, adopción de revisiones, búsquedas, validación de formularios, render de las 12 pantallas, respaldo/restauración SQL, diagnóstico, importación histórica transaccional y PDF multipágina. Las cuatro facturas locales de muestra se leen en pruebas sin modificar los originales.

`output/pdf/cotizacion_demostracion.pdf` y `output/vista_inicio.png` muestran el diseño con datos de prueba en una base separada bajo `/tmp`. La base de trabajo inicial se abre sin esos datos de demostración.

## Actualización del 13-10-2026

El campo de código interno se retiró de formularios, tablas, búsqueda, datos públicos e importador. Los datos de compatibilidad de bases anteriores se conservan fuera de la interfaz, junto con el respaldo previo. El diagnóstico ahora cuenta y enumera cotizaciones generadas/canceladas, detecta órdenes sin XML vinculado, documentos PDF sin XML fiscal, proveedores sin contacto, importes/fechas inconsistentes y archivos faltantes/alterados.

La actualización agrega tablas de proveedores y adjuntos de gastos y los campos de relación correspondientes automáticamente, sin borrar datos existentes. Se comprobó la migración de gastos con proveedor escrito como texto.

Las fuentes para las listas fiscales son [Catálogos CFDI del SAT](https://omawww.sat.gob.mx/tramitesyservicios/Paginas/documentos/catCFDI_V_4.xls) y [Regímenes en Datos Fiscales SAT](https://www.cloudb.sat.gob.mx/datos_fiscales/regimen). Son listas locales; la compatibilidad entre uso, régimen y tipo de persona debe confirmarse al timbrar. La retención de IVA de servicios se calcula conforme al [artículo 3 del Reglamento de IVA](https://www.ordenjuridico.gob.mx/Documentos/Federal/html/wo88442.html).

Para cargar los cambios en una ventana ya abierta, ciérrala después de guardar tus capturas y vuelve a ejecutar `./iniciar.sh`.

## Selección por folio y documentos PDF/XML/ZIP

En **Facturas y XML → Seleccionar folio (PDF/XML/ZIP)** elige la carpeta donde guardas tus documentos. El programa recuerda esa carpeta y puede incluir subcarpetas. Puedes seguir descargando en Descargas y mover los archivos a tu carpeta habitual; al abrir el selector o pulsar **Actualizar folios**, vuelve a leer su contenido.

La lista muestra folio o nombre de archivo, formatos disponibles, tipo, fecha, cliente/proveedor y UUID. Busca por folio, UUID o nombre; selecciona una fila y pulsa **Seleccionar folio**. Se importará el XML fiscal y se relacionarán sus PDF y ZIP. Si el XML solo está dentro del ZIP, se lee sin extraer archivos en tu carpeta. La relación usa el UUID del XML y coincidencias del nombre del archivo. Los PDF se asocian por nombre/UUID; el programa no afirma haber validado su contenido contra el XML.

La importación no duplica un CFDI ya registrado ni copias idénticas del mismo documento. Los originales no se mueven ni se borran. Se archiva una copia de PDF/XML/ZIP bajo `data/attachments`, y **Ver PDF/XML/ZIP** permite abrirla aunque luego hayas movido la carpeta original.

También puedes usar **Seguimiento → Adjuntar por folio** para vincular el paquete directamente a la operación seleccionada, o **Gastos e inversiones → Adjuntar CFDI → Seleccionar folio de carpeta** para asociarlo al gasto. En gastos, se incorpora al guardar el formulario. Para facturas emitidas, debe coincidir el RFC y moneda del pedido; para gastos, el XML debe ser recibido por tu RFC.

Importar un complemento relaciona sus archivos con los pedidos conocidos por los UUID de sus facturas. **Aplicar complemento** sigue siendo el paso para conciliar sus pagos. Importar la carpeta no registra automáticamente cobros de facturas PUE/PPD.

Un PDF sin XML sirve como evidencia. Si su UUID ya existe en la base, se añade a ese comprobante; en caso contrario se puede adjuntar al pedido o gasto, sin crear impuestos ni un CFDI inexistente. La biblioteca marca estos folios como evidencia sin XML. Un ZIP con varios CFDI se separa por UUID; si un PDF interior no se puede asignar inequívocamente, se informa en **Ver incidencias** y no se asocia por suposición.

**Elegir archivos sueltos** permite seleccionar un PDF, XML o ZIP directamente, y luego elegir su folio en la misma lista. Los ZIP con rutas inseguras, contraseña, expansión excesiva o sin PDF/XML se rechazan. Se admite hasta 30 MB por archivo, 200 entradas y 60 MB expandidos por ZIP; para carpetas extensas, selecciona una ubicación más específica.

## Facturas y complementos corregidos

1. Selecciona el comprobante original en **Facturas y XML** y pulsa **Registrar factura / complemento corregido**.
2. Elige el nuevo folio en la biblioteca o sus archivos sueltos. Se necesita el XML timbrado con un UUID distinto. Los PDF y ZIP acompañantes se relacionan automáticamente.
3. Escribe el motivo o error corregido. La vista indica si el XML incorpora una relación 04 de sustitución al original. Si no la incorpora, se registra como relación administrativa explícita, sin modificar el XML ni inventar una relación SAT.
Si un XML declara relación 04 con un original ya registrado y coinciden tipo, RFC y moneda, el programa reconoce la corrección automáticamente y la deja **Registrada** sin duplicar saldos. Puedes confirmar su motivo y aplicar la sustitución desde la lista de correcciones.

4. Puedes dejar la corrección **Registrada** para revisarla. El original conserva sus saldos y el corregido se excluye temporalmente del cálculo, para no duplicar importes. La operación queda en refacturación, con ambos UUID y el motivo en la bitácora, columna Correcciones y diagrama.
5. Para aplicar, usa la casilla del formulario o **Correcciones registradas → Aplicar corrección seleccionada**. El original pasa a excluido localmente y el corregido queda vigente. La fecha de aplicación se conserva.

Al corregir una factura con cobros/pagos confirmados, activa **Conservar cobros/pagos**. Conserva sus fechas e importes y los vincula al nuevo CFDI. Si superan el total corregido, se bloquea la aplicación para que revises el reembolso o los movimientos. Los complementos que todavía apuntan al UUID anterior quedan señalados para revisión; no se reescribe su XML.

Al corregir un complemento, se conservan los pagos anteriores como historial anulado por sustitución y se concilian los del nuevo XML en una transacción. Se reutilizan los abonos manuales coincidentes y se bloquean duplicados o excesos. Si la corrección falla, no se pierde el complemento anterior ni sus pagos. La vista previa muestra las fechas, UUID e importes pagados de ambos complementos, ya que el Total del CFDI P es cero.

Si primero corriges una factura y después su complemento, el dinero confirmado se mantiene y el nuevo complemento puede reutilizar esos mismos abonos. Las correcciones sucesivas se registran sobre el último comprobante vigente. El programa impide reactivar un original ya sustituido o activar un corregido pendiente desde el formulario general de exclusión.

En **Línea del tiempo / documentos**, las correcciones aparecen como ramas moradas con original, reemplazo, estado, fecha y motivo; los documentos de ambas versiones se conservan. Para gastos recibidos, el vínculo del gasto se actualiza al aplicar la sustitución y el IVA del nuevo CFDI requiere revisar nuevamente su acreditamiento.

La sustitución implementada es **administrativa y local**. No cancela, timbra ni carga documentos al SAT o al portal del proveedor. Debes confirmar esas acciones por separado. La relación debe conservar tipo, RFC de emisor/receptor y moneda; cambios de entidad, moneda o consolidación de varios CFDI requieren conciliación específica. Referencia oficial: [material SAT de sustitución y cancelación](https://wwwmat.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461175097632&ssbinary=true).

El diagnóstico incluye correcciones pendientes, complementos que refieren a facturas excluidas, integridad de los PDF/XML/ZIP archivados y carpetas de biblioteca que ya no estén disponibles. Los respaldos ZIP completos incluyen estos documentos y las nuevas relaciones.

Si el corregido ya tenía pagos confirmados o un complemento ya aplicado antes de registrar la relación, usa **Aplicar sustitución ahora** para conservar esos movimientos en una transacción. El programa bloquea dejarlo pendiente/excluido con esos pagos activos y valida que la suma no exceda el total corregido.

## Visor de equipos y refacciones

En **Productos → Abrir visor de refacciones** se abre el proyecto hermano `SERVINORTE-Refacciones-V0.1`, con su biblioteca de PDF y referencias OEM. Su base técnica y sus documentos permanecen en ese proyecto. Consulta su `README.md` y `COBERTURA.md` para fuentes, modelos disponibles y pendientes.

Para pasar productos al cotizador, revisa número/nombre de las refacciones en el visor, márcalas **Revisada** y usa **Exportar JSON**. Después abre **Productos → Importar refacciones revisadas** en Financial y comprueba la vista previa antes de pulsar **Añadir al catálogo**. Hay una exportación inicial de tres referencias revisadas en `../SERVINORTE-Refacciones-V0.1/output/refacciones_revisadas.json`.

La importación es transaccional e idempotente por clave `REF-MARCA-NUMEROOEM`. Conserva precios, costos y datos de las claves que ya existan. Los nuevos productos tienen precio/costo en cero y clave SAT pendiente: ajusta esos datos antes de cotizar. Solo las compatibilidades explícitamente confirmadas se describen como confirmadas en el producto. El importador no modifica clientes, cotizaciones, CFDI ni pagos.

## Declaraciones y análisis anual — 14-10-2026

**Estadísticas y RESICO** incorpora **Declaraciones mensuales**, **Análisis anual** e **Inconsistencias**. Puedes registrar acuses de ISR/IVA conjuntos o separados, conservar PDF/XML de cada revisión, capturar complementarias, pagos parciales, comprobantes y movimientos bancarios. Los pagos fiscales aparecen como egresos del estado de cuenta. Los borradores no generan deuda y las correcciones conservan el historial.

El análisis anual reúne los doce meses y permite registrar/conciliar un ajuste de ISR cuando corresponda al supuesto fiscal confirmado. No convierte la suma de estimaciones mensuales en una deuda anual. Consulta el [manual de declaraciones](docs/DECLARACIONES.md) para interpretar importes acumulados/adicionales, registrar pagos, confirmar vencimientos y revisar inconsistencias.

## Estados con colores y recepción de pagos

Las tablas ahora muestran estados con una paleta compartida y una leyenda visible. El Cotizador incluye el estado de cada cotización; los expedientes fiscales separan estatus ISR/IVA reportados de pagos bancarios confirmados. El histórico TXT/TSV/CSV conserva importes a favor, datos SAT y documentos pendientes, sin inventar fechas bancarias.

**Cobros y pagos** permite buscar clientes/proveedores y registrar recepciones con banco, movimiento y comprobantes PDF/XML/imágenes, con opción de adjuntarlos después. Consulta el [manual de declaraciones y recepción](docs/DECLARACIONES.md).

## Calendario y recibos sin comprobante fiscal

Selecciona **Sin comprobante fiscal** al cotizar o en **Seguimiento → Editar operación / estado**. En **Cobros y pagos → Calendario sin comprobante fiscal** puedes programar anticipos y cuotas semanales, cada 15 días, mensuales o con fechas/importes personalizados. Registrar un abono real actualiza las cuentas y genera un recibo administrativo PDF con folio, importe, fecha, medio de pago y saldo restante. Las operaciones facturadas no generan estos recibos.

Los calendarios son administrativos: programar un pago no cuenta como ingreso. Las sustituciones, cancelaciones y anulaciones conservan historial. [Instrucciones completas](docs/PLANES_DE_PAGO.md).

## Mesa de trabajo y ayuda integrada

Inicio reúne indicadores compactos, la ruta Cotizar → Seguimiento → Documentos → Cobros → Impuestos y acciones sobre la operación seleccionada. **Ctrl+K** busca registros y secciones; **F1** abre instrucciones de la sección actual; **Ctrl+N** inicia cotización y **F5** actualiza. Las tablas conservan la selección por ID y muestran orientación cuando están vacías. [Guía del escritorio](docs/GUIA_DE_TRABAJO.md).

## Cartera y periodos RESICO — 17-10-2026

Inicio excluye cotizaciones generadas, enviadas y canceladas de Por cobrar. El estado **Cotización por cobrar** identifica planes sin comprobante fiscal. El análisis mensual y anual muestra rangos de calendario, evidencia por fecha efectiva y CFDI pendientes de conciliación. [Cambios, fechas y fuentes SAT](docs/PERIODOS_RESICO.md).

## Seguimiento con documentos y conciliación — 17-10-2026

**Editar operación / estado** permite buscar folios ya registrados o adjuntar XML/PDF/ZIP desde la misma ventana. Detecta complementos por UUID, propone reutilizar cobros y exige confirmar cambios de fecha. Estado, documentos y conciliación se guardan juntos. Los PDF sin XML pueden respaldar una etapa administrativa explícita, quedando pendientes en Diagnóstico. [Pasos y ejemplo ORD-2026-00007](docs/SEGUIMIENTO_FOLIOS.md).

## Pago inmediato y catálogos SAT

**Seguimiento → Pago inmediato / PUE** permite declarar efectivo u otro medio recibido, sin comprobante bancario obligatorio. Reutiliza abonos y registra solo el saldo pendiente; la orden puede pasar a Pago recibido al liquidarse. Productos y partidas tienen unidades desplegables e historial editable de claves SAT con formato «clave - descripción». [Instrucciones](docs/PAGOS_PUE_Y_CATALOGOS.md).

## Conciliación de declaraciones

**Análisis mensual → Cálculo y declaración** muestra una tabla compacta de cálculo, importes declarados, diferencias y evidencia. Hay botones para adjuntar declaraciones mensuales/anuales y cargar una carpeta de acuses por su contenido. Se conservan originales y correcciones, con recargos separados. [Ejemplo de septiembre, carga de acuses y pendientes](docs/CONCILIACION_MENSUAL.md).


## Cobros PPD y reparación de capturas — 17-10-2026

El análisis mensual distingue el periodo de cobro del mes de emisión de la factura y del REP. La comparación por cercanía numérica fue reemplazada por trazabilidad de fechas. En el expediente fiscal, **Documentos → Conciliar captura con acuse** permite reparar campos locales respaldados por un PDF compatible, mostrando valores anteriores/nuevos y guardando bitácora. [Explicación, caso de septiembre/octubre y fuentes SAT](docs/CONCILIACION_MENSUAL.md).


## Calendario visual y partidas históricas — 22-10-2026

**Calendario de actividad** abre la vista mensual con pagos estimados, facturas, complementos y cobros reales, filtros por tipo/cliente/folio, agenda y detalle. **Cotizador** muestra clave SAT y unidad en las partidas y en el PDF; **Historial de partidas sin catálogo** permite consultar y reutilizar capturas anteriores conservando sus propiedades originales. También se buscan con Ctrl+K. [Pasos y criterios de fechas](docs/CALENDARIO_Y_PARTIDAS.md).

## Google Calendar

En **Configuración → Google Calendar** conecta `business@example.com` con un cliente OAuth de escritorio propio. La agenda se copia al calendario **SERVINORTE Financial** al abrir la aplicación o al pulsar **Sincronizar ahora**. Incluye previsiones, entregas, CFDI, complementos, cobros, cotizaciones, estados, gastos y presentaciones/pagos fiscales fechados. Los cambios de Google no modifican la base financiera.

La primera autorización requiere habilitar Calendar API y descargar el JSON OAuth en Google Cloud. Sigue [la guía de conexión](docs/GOOGLE_CALENDAR.md). Las credenciales no se incluyen en los respaldos ZIP. La conexión real permanece pendiente hasta autorizar la cuenta.

## Mapa de seguimiento con Archify

En **Seguimiento → Mapa de todas las cotizaciones · Archify** explora las ramas o elige **Mapa de la orden seleccionada**. Incluye recotizaciones, CFDI, cobros, complementos, entregas, cambios de estado y correcciones. Puedes filtrar, acercar, consultar el detalle de los nodos y abrir sus registros. La vista alternativa muestra una cronología por día.

Las transiciones 0 → 1 del mismo día se agrupan solo en el dibujo como **0-1. Cotización generada y enviada el mismo día**. La bitácora original se conserva. Consulta [el manual del mapa](docs/MAPA_DE_SEGUIMIENTO.md).
