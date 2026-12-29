# Arquitectura y ampliaciones pendientes

## Implementado

- `main.py`: inicio, datos configurables, registro rotativo de errores y prueba de arranque.
- `financial/ui.py`: ventanas, formularios, tablas, búsqueda, importación XML en hilo separado y exportación CSV.
- `financial/models.py`: modelos SQLAlchemy 2; clientes, productos, operaciones, cotizaciones, CFDI, pagos, gastos, adjuntos, eventos y configuración, proveedores y documentos adjuntos de gastos.
- `financial/service.py`: transacciones, validaciones de relaciones, archivo de evidencias, conciliación, adopción de revisiones, respaldo online SQLite y diagnóstico.
- `financial/order_workflow.py`: vista previa sin escrituras y transacción de seguimiento/documentos/cobros; conciliación por UUID acotada a una orden y confirmación de cambios de fecha. Usa las tablas existentes, sin migración ni reclasificación automática.
- `financial/order_workflow_ui.py`: búsqueda de folios registrados y preparación de archivos/conciliación dentro de Seguimiento.
- `financial/sat_catalog.py`: historial persistente de claves y lectura compatible de capturas antiguas. `sat_code_history` conserva claves reutilizables; `products.sat_description` separa descripción y clave en guardados nuevos. La ampliación añade tabla/columna sin reescribir datos históricos.
- `financial/tax_pdf.py`: lectura conservadora de acuses SAT PDF con pypdf. Identifica resumen, RFC, ejercicio/periodo, presentación, vencimientos, operación, impuestos base y cargos, sin reconstruir bases ausentes.
- `financial/tax_ingest.py`: archivo por contenido e identificación de complementarias respaldadas por acuse; deduplica por hash y conserva documentos sin revisión compatible como evidencia pendiente.
- `financial/tax_reconciliation.py`: comparación del cálculo mensual con la declaración y los metadatos del PDF. Explica emisión/cobro PPD entre meses sin usar cercanía de importes como evidencia. El ajuste CFF 20 se presenta separado del cálculo en centavos.
- `financial/tax_capture.py`: vista previa y reparación auditada de captura local contra un acuse compatible; conserva valores anteriores, revisiones, pagos y snapshots, sin cambios ante SAT.
- `financial/cfdi.py`: lectura de CFDI 3.3/4.0 y complementos 1.0/2.0 con espacios de nombres SAT, XML sin DTD/entidades externas y validación de UUID/importes.
- `financial/fiscal.py`: funciones independientes de interfaz para estimación mensual y proyección.
- `financial/pdf.py`: ReportLab con fuentes DejaVu incorporadas, tablas que continúan en páginas posteriores y snapshots de datos.
- `financial/timeline.py`: visualización Qt de ramas y eventos con zoom y desplazamiento.
- `financial/catalogs.py`: claves/nombres para usos CFDI, regímenes y categorías de egresos.
- `financial/legacy.py`: importación histórica atómica e idempotente por requisición.
- `tests/`: pruebas de servicios, importación, cálculo, PDF e interfaz Qt.

Cada cotización es inmutable. `parent_id` permite ramas y revisiones; `accepted` indica la opción adoptada en cada familia. Varias familias pueden pertenecer a la misma operación. `budget_total` conserva el total administrativo previo a facturas; al vincular CFDI se utiliza el total neto de los comprobantes activos. Las revisiones no cambian el total hasta adoptarlas explícitamente.

Cada pago confirmado es una fila con importe neto y fecha. El complemento almacena referencias a UUID y su aplicación es transaccional. `rep_key` identifica de forma única el documento relacionado dentro del complemento; un pago manual se reutiliza cuando coincide fecha e importe. No se borran pagos o documentos por corregir: se anulan/excluyen con motivo y evento.

Seguimiento también permite seleccionar expresamente un cobro de igual importe y de la misma orden/factura cuando difiere la fecha: requiere confirmar FechaPago, conserva referencias bancarias y agrega el evento de fechas anterior/nueva. No modifica fechas automáticamente. Los REP compartidos se aplican solo a los UUID de la orden. Evidencia PDF/ZIP sin XML requiere confirmación administrativa, una referencia de adjunto y evento; no crea facturas ni impuestos y se señala en diagnóstico.

La confirmación manual PUE comparte la transacción del seguimiento. Requiere declaración explícita, fecha real y medio; admite efectivo sin documento bancario. Reutiliza abonos elegidos o crea solo el saldo, impide duplicación al repetir/concurrir y deja un evento. No inventa REP. Las partidas nuevas conservan clave SAT, descripción y unidad en su instantánea. Las capturas antiguas combinadas deben normalizarse explícitamente antes de una futura migración a un servidor SQL con longitudes estrictas.

Los importes de negocio usan Decimal y columnas Numeric. Las partidas y snapshots usan JSON con importes en texto para conservar precisión. SQLite conserva Numeric con su afinidad propia; los servicios cuantizan montos a centavos y las pruebas cubren resultados. Para necesidades contables de alta concurrencia y precisión SQL agregada, PostgreSQL Numeric es el destino previsto.

## Migración SQL y acceso remoto — PENDIENTE

1. Introducir Alembic y migraciones explícitas con respaldos previos, versiones de esquema y pruebas de migración. La V0.1 incluye solo creación y las adiciones iniciales locales de `budget_total` y `accepted`.
2. Extraer configuración del motor y soportar PostgreSQL. Revisar índices de RFC, fecha, UUID, cliente, operación y búsquedas; sustituir búsquedas en memoria y consultas por registro por consultas SQL paginadas.
3. Exponer servicios mediante API, por ejemplo FastAPI. Los escritorios se conectarán a la API; no abrirán una misma SQLite sobre carpetas compartidas.
4. Implementar autenticación, roles, permisos por operación y sesión, registro de usuario en eventos, gestión de secretos, TLS y autorización de descarga de adjuntos.
5. Añadir control de concurrencia optimista para edición, idempotencia de solicitudes, filas bloqueadas cuando corresponda y pruebas de dos usuarios actualizando al mismo tiempo.
6. Mover archivos a un almacén privado y versionado, con acceso autorizado, copia inmutable y respaldos cifrados. Diseñar política de retención y restauración verificada.
7. Establecer tareas de respaldo y monitoreo de integridad; recuperación probada de base y adjuntos completos.

No se ha habilitado red, cuentas de usuario, cifrado de base ni un servidor. SQLAlchemy facilita cambiar el motor, pero no sustituye esas tareas.

## Ampliaciones fiscales — PENDIENTE

- Consulta autorizada de vigencia y cancelación SAT y validación de sello/XSD.
- Emisión CFDI 4.0 y complementos con PAC, catálogos SAT versionados, manejo seguro de CSD y separación entre preparación y timbrado.
- Conciliación de sustituciones/egresos/reembolsos con efecto fiscal y relaciones UUID verificadas.
- Política fiscal por periodo, historial de reglas, acreditamiento de retenciones enteradas, saldos a favor anteriores y ajustes soportados por declaración.
- Conversiones de moneda extranjera y equivalencias DR/Pago con evidencia del tipo de cambio.
- Conciliación de bancos, anticipos, entregas parciales, presupuestos e inventario.
- Importación de catálogos masivos desde el ODS/CSV anterior, una vez definidos nombres de campos y reglas de deduplicación.

## Operación local

El directorio `data` es configurable por `--data-dir`. Los adjuntos están identificados por SHA-256 y extensión; los nombres de origen se registran como metadatos. Los archivos y SQLite se crean con permisos locales restringidos. Los PDF conservan datos del emisor y cliente de su fecha de emisión.

El motor activa claves foráneas, WAL y un tiempo de espera de 30 segundos. La copia de respaldo usa SQLite Online Backup. Un error de importación revierte su transacción; un lote informa el resultado de cada archivo por separado. No se almacenan credenciales ni se envía información a servicios externos.

La interfaz muestra DD-MM-YYYY. Las fechas internas se conservan en ISO para ordenar, comparar y conciliar CFDI originales. Los archivos XML no se reescriben al cambiar el formato visible. Las migraciones aditivas de proveedores/adjuntos y la marca de servicio se ejecutan al iniciar; la columna legacy del código retirado se conserva solo por compatibilidad con bases y ventanas anteriores.

## Biblioteca por folio y correcciones

`financial/library.py` inspecciona PDF/XML/ZIP, indexa UUID, aliases de nombre y contexto de carpeta, y materializa copias temporales acotadas de los miembros del ZIP. No extrae rutas del archivo en el sistema ni modifica originales. El selector usa `LibraryScan` en un hilo Qt, con cancelación al cerrar y búsqueda local. Su carpeta e inclusión de subcarpetas se guardan en la tabla de configuración.

`InvoiceDocument` conserva nombre, tipo, ruta archivada, SHA-256 y origen de cada documento relacionado con un CFDI. La combinación CFDI/hash/tipo es única. Se crean registros para los XML importados en versiones anteriores; el esquema existente no se reconstruye ni se borran datos.

`Correction` registra original, reemplazo, motivo, fechas, estado y auditoría de pagos anteriores. El reemplazo tiene una única relación de origen. El registro deja el nuevo documento excluido mientras está pendiente; la aplicación es transaccional e idempotente. Sustituir facturas conserva cobros confirmados mediante opción explícita y separa enlaces a complementos del UUID anterior. Sustituir complementos conserva su historial y concilia los pagos del reemplazo sin duplicar importes activos. Los archivos XML se conservan inmutables.

El lector verifica de nuevo el XML al importar, para rechazar archivos que hayan cambiado desde el escaneo. La asociación de PDF por nombre es administrativa; la validación semántica/criptográfica del PDF contra CFDI y la comprobación de cancelación SAT siguen pendientes. También quedan pendientes cambios de RFC/moneda y sustituciones que consolidan múltiples originales.

## Expedientes de declaraciones

`financial/declarations.py` agrega servicios transaccionales mediante `DeclarationStore`; `financial/tax_ui.py` contiene las vistas y formularios Qt. `fiscal.annual` consolida las doce estimaciones de cobros confirmados sin generar un impuesto anual ficticio. La tabla ISR mensual anterior y sus CFDI no se alteran.

`TaxPeriod` identifica un mes o ejercicio anual de forma única. `TaxDeclaration` conserva revisiones, la obligación del acuse (ISR, IVA o conjunta), presentación, vencimiento confirmado, vigencia de línea, cargos/favor, motivo, snapshots y créditos anuales capturados. Cada obligación separada conserva su propia cadena de revisiones y vencimiento. No se mezclan acuses conjuntos/separados activos en un mismo expediente. Solo se edita el borrador; los presentados se sustituyen mediante una revisión y se excluyen con auditoría en caso de error de captura.

`TaxPayment` conserva pagos reales, distribución por impuesto/cargos, banco, referencia y anulación. El cargo acumulado sustituye el anterior de la misma obligación; el adicional se suma. Todos los pagos activos del periodo se descuentan una sola vez. Los excesos de ISR no liquidan IVA, y los cargos de acuses independientes no se compensan automáticamente. Los montos sin distribuir mantienen la conciliación pendiente.

`TaxDocument` archiva PDF/XML y comprobantes por hash, identifica declaración/pago y conserva metadatos XML acotados. `TaxEvent` registra creación, revisiones, documentos, pagos y exclusiones. Los adjuntos fiscales usan el mismo almacén privado y respaldo completo. La migración es aditiva; el futuro servicio remoto debe incorporar estas tablas, bloqueo/idempotencia de operaciones, autorización de documentos y usuario en auditoría junto con los pendientes generales.

## Estados, recepción e importación histórica

`status_colors.py` centraliza colores de estados, correcciones, activos/inactivos, ingresos/egresos y saldos a favor. El helper `fill` conserva texto, datos de ordenamiento y selección. El estado mostrado en Cotizador deriva de la operación o de su condición de alternativa; no se reescriben snapshots ni PDFs.

`tax_history.py` importa tablas tabuladas atómicamente. `TaxImport` identifica el archivo por hash, conserva la copia fuente y las opciones de interpretación. `TaxDeclaration.historical`, `source_data`, `digital_seal` y `reported_statuses` conservan información incompleta sin fabricar presentaciones o movimientos. Una fecha de presentación desconocida se admite solo mediante el registro histórico explícito. La conciliación económica usa exclusivamente `TaxPayment` activo; el estatus del histórico se conserva aparte.

`receipts.py` archiva documentos en `PaymentDocument`. Los campos `Payment.bank` y `movement` complementan las identidades de abonos manuales y REP existentes. Los documentos siguen vinculados al mismo pago cuando después se concilia o sustituye su CFDI. Las migraciones agregan columnas/tablas con valores por defecto y conservan datos; el respaldo completo incluye los nuevos adjuntos y la fuente histórica. El acceso remoto y permisos por usuario permanecen pendientes.

## Calendarios y recibos administrativos — 15-10-2026

`payment_plans.py` incorpora `PaymentPlanStore`; `payment_plan_ui.py` contiene el editor con vista previa y calendario de fechas. SQLAlchemy crea `payment_plans` (versiones por operación), `installments` (vencimientos) y `administrative_receipts` (folio único por pago e instantánea JSON). La migración aditiva de `orders.fiscal_mode` deja los registros previos en `Por definir`.

Las cuotas no generan filas `Payment`. Sus saldos son una distribución FIFO de los abonos activos de la operación, derivada al consultar. Las anulaciones reabren automáticamente cuotas. Crear/sustituir calendarios y registrar abonos toman un bloqueo de escritura SQLite `BEGIN IMMEDIATE` antes de leer los saldos; evita duplicar un calendario vigente o aceptar cobros concurrentes que sobrepasen el total.

`add_payment` registra la instantánea del recibo dentro de la misma transacción del abono, exclusivamente para modalidad Sin comprobante fiscal, operación MXN sin CFDI y medio de pago capturado. ReportLab genera el PDF a partir de esa instantánea; un fallo posterior de generación no revierte ni duplica el abono. El archivo se escribe temporalmente y se reemplaza al completar. Anular conserva la instantánea y permite una copia PDF marcada ANULADO; el respaldo incluye `data/recibos` además de la base, adjuntos y cotizaciones. La vinculación fiscal posterior exige cambiar modalidad, cancela planes vigentes y conserva los recibos como evidencia histórica.

## Mesa de trabajo y lecturas agrupadas — 15-10-2026

`financial/workbench.py` mantiene las guías contextuales, la búsqueda transversal, atajos y navegación por identificadores. La búsqueda usa lecturas locales y no ejecuta transiciones de estado ni registra pagos. Sus diálogos detienen el temporizador al cerrar y se liberan al terminar. `compact_widgets.py` añade mensajes de tabla vacía y formularios adaptables a la pantalla; los avisos de vacío comprueban la validez de los objetos Qt durante su destrucción.

`Store.orders` lee operaciones, clientes, cotizaciones, facturas, abonos activos, gastos y correcciones por grupos. El número de consultas ya no crece por cada operación. Un `BEGIN` explícito mantiene una instantánea de lectura SQLite consistente mientras el importador u otra sesión escribe, con WAL para permitir la escritura concurrente. No hay una caché global de saldos que pueda quedar obsoleta.

El repintado de tablas bloquea temporalmente señales y actualizaciones, restaura esas propiedades incluso ante una excepción y emite una única notificación final. La selección se conserva por ID; si el registro desaparece, la vista no cambia silenciosamente a otra fila. El conteo de comprobantes de cobros también se agrupa en una lectura, evitando releer todos los documentos por cada pago.


## Calendario y consulta histórica de partidas

`activity_calendar.py` reúne eventos derivados de órdenes, cuotas, documentos, importaciones y movimientos. Agrupa formatos del mismo CFDI por día y conserva las órdenes de REP compartidos, sin generar movimientos. `activity_calendar_ui.py` dibuja el mes, aplica filtros y ofrece navegación a órdenes/archivos; los refrescos automáticos se acotan a la vista visible.

`quote_history.py` consulta instantáneas Quote.items y conserva una identidad por quote_id/índice. `quote_history_ui.py` muestra propiedades de partidas sin catálogo y entrega una copia explícita al formulario de cotización. No modifica snapshots ni agrega productos por semejanza. Ambos módulos reutilizan el esquema SQLAlchemy existente; no añaden migraciones ni cambian la interpretación fiscal.

## Integración Google Calendar (25-10-2026)

`google_calendar.py` prepara eventos de negocio con identificadores estables y etiquetas privadas de instalación, verifica la cuenta autorizada y sincroniza en un calendario secundario creado por la app. Utiliza `google-auth`/`google-auth-oauthlib`, OAuth de escritorio con PKCE, correo y el alcance `calendar.app.created`. `google_calendar_ui.py` ejecuta la red en QThread; el inicio real dispara la sincronización configurada y `--smoke` la omite.

`data/integrations/google-calendar` guarda JSON privados fuera de SQL y de los respaldos habituales. Un bloqueo `flock` evita sincronizaciones concurrentes entre procesos. Completa la paginación antes de retirar previsiones antiguas y solo toca eventos de su propio namespace. Los reintentos recuperan IDs remotos; se conservan alias cuando Google mantiene una lápida de un evento cancelado. Una creación de calendario incierta requiere recuperar su ID antes de volver a crear. No importa cambios de Calendar a movimientos financieros.

## Mapa de seguimiento — 25-10-2026

`tracking_map.py` toma una instantánea de lectura SQL consistente y la proyecta a nodos con referencias a los registros originales. Agrupa 0→1 únicamente en la proyección cuando son estados consecutivos de la misma orden y día de México. Los folios de recotización conservan su padre; facturas y cobros usan sus vínculos explícitos. Los complementos compartidos conservan su UUID y sus referencias por orden. No actualiza estados ni importes.

Se incluye Archify 3.2.0 bajo `vendor/archify`, con licencias, NOTICE y procedencia fijada a un commit. El proceso Node de renderizado utiliza sus renderizadores locales directamente; no hace comprobaciones de actualizaciones durante el uso del programa. Su adaptación de fechas para español está documentada en `SERVINORTE-MODIFICATIONS.md`. `SERVINORTE_NODE` permite seleccionar otro runtime Node.js ≥18.

`tracking_map_ui.py` ejecuta el renderizado en QThread, conserva la última vista ante fallos y utiliza un perfil temporal de QtWebEngine. El perfil bloquea red y las navegaciones fuera del HTML generado. El detalle se consulta con referencias de la instantánea; el HTML no recibe una interfaz para modificar SQL. Las carpetas de renderizado son temporales y los HTML exportados son instantáneas de la vista seleccionada.
