# Declaraciones mensuales y anuales — 14-10-2026

En **Estadísticas y RESICO** están **Declaraciones mensuales**, **Análisis anual** e **Inconsistencias**. Las fechas visibles se capturan y muestran como DD-MM-YYYY. La fecha del periodo representa el mes completo.

## Cada mes

1. Selecciona una fecha del mes y pulsa **Calcular**. La parte superior muestra base efectivamente cobrada, IVA cobrado/retenido/acreditable, saldo estimado de IVA e ISR bruto/retenido/neto. La simulación de cobros futuros está separada del cálculo confirmado.
2. En **Declaraciones mensuales**, pulsa **Nuevo expediente mensual**. Puedes abrir nuevamente el mismo mes; no se duplica el expediente.
3. En el seguimiento, pulsa **Nueva declaración**. Elige **ISR e IVA** si el acuse contiene ambos impuestos, o **ISR** / **IVA** para acuses separados. Conserva ese formato en las correcciones. Captura número de operación, línea de captura, fecha de presentación, importes a cargo o a favor y cargos del SAT.
4. El estado inicial es **Borrador**. Solo **Presentada** incorpora el cargo al balance. Guarda como presentada únicamente después de haber presentado la declaración. Los importes se capturan del documento; adjuntar un PDF o XML no confirma automáticamente su presentación ni un pago.
5. Verifica el vencimiento aplicable antes de marcar **Verifiqué el vencimiento**. La fecha propuesta del 17 es orientativa; la vigencia de la línea de captura se registra por separado. Con saldo y vencimiento confirmado o línea caducada, aparece **Vencida: revisar complementaria**.
6. En **Documentos → Adjuntar PDF / XML**, selecciona la revisión correspondiente. Puedes adjuntar varios archivos, acuses y líneas de captura a la misma revisión. Se archivan copias permanentes: mover el original no afecta al expediente.
7. En **Pagos bancarios → Registrar pago bancario**, captura fecha e importe realmente pagado, banco, movimiento y/o comprobante. Distribuye el pago entre ISR, IVA y cargos. Un importe sin distribuir sigue pendiente de conciliación. Admite pagos parciales. El pago aparece como egreso rojo en el estado de cuenta del mes de su fecha bancaria; no reduce la base ISR RESICO.

## Corrección o pago fuera de plazo

Usa **Corrección / complementaria** y escribe el motivo. La revisión conserva su declaración anterior, documentos, fechas y bitácora. Adjunta el documento corregido a la revisión nueva. No se elimina el historial.

**Acumulado del periodo** significa que capturas el total corregido completo: sustituye el cargo de esa obligación y descuenta una sola vez los pagos reales previos. Ejemplo: cargo inicial de $300, pagado $100, total corregido $380 → pendiente $280.

**Adicional de esta declaración** significa que capturas únicamente un importe nuevo adicional, después de considerar pagos y cargos anteriores: se suma al cargo registrado. Ejemplo: cargo inicial $300 totalmente pagado y diferencia adicional $80 → pendiente $80. Confirma cuál interpretación corresponde al documento. Los saldos a favor se corrigen con importes acumulados.

La fecha del pago y el comprobante sirven para registrar el movimiento; los recargos, actualización y otros cargos se capturan conforme a la declaración/acuse del SAT. Una línea caducada no genera automáticamente una complementaria. El programa identifica la revisión pendiente para que registres el documento que efectivamente presentaste.

Los registros capturados por error se **anulan/excluyen con motivo**. Los pagos y documentos quedan consultables en la bitácora. Una declaración presentada no se edita: se conserva y se crea una revisión. Para excluir una declaración con pagos activos o revisiones posteriores, corrige primero esos registros relacionados.

## Año y ajuste ISR

**Análisis anual** reúne los doce meses, estimaciones, ISR retenido, importes declarados y pagos bancarios distribuidos a ISR/IVA mensual. La suma de IVA a cargo y a favor se muestra separada; no se compensan meses ni impuestos automáticamente. Los pagos del consolidado se agrupan por el periodo declarado, mientras que el estado de cuenta usa la fecha bancaria.

En **Expediente anual / ajuste ISR**, usa **Contexto anual / notas** para confirmar el supuesto. Puedes conservar solo un consolidado o registrar la declaración anual cuando corresponda, con los mismos documentos, correcciones y pagos que un expediente mensual.

Si procede conciliar el ajuste, captura ISR anual determinado, pagos mensuales acreditables, retenciones acreditables y otros créditos según el SAT. **Calcular ajuste con estos créditos** calcula la diferencia a cargo/a favor y verifica que coincida con el ISR declarado. No toma automáticamente todos los pagos o retenciones como créditos procedentes. El expediente anual controla ISR; el IVA conserva sus expedientes mensuales.

La RMF 2026, regla 3.13.7, establece pagos mensuales definitivos de RESICO persona física y relevo de anual por esos ingresos, con opción para los supuestos de copropiedad indicados. La regla 3.13.8 trata por separado el impuesto anual de otros ingresos previstos en ella. Para ejercicios históricos, confirma sus reglas antes de seleccionar el supuesto. [RMF 2026, SAT](https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rmf/rmf/RMF_2026-DOF-28122025.pdf).

## Inconsistencias y respaldos

La última pestaña revisa diferencias entre estimación y declaración, periodos con actividad fiscal sin presentación registrada, acuses faltantes, pagos sin distribuir, excesos, vencimientos, vigencia de línea, posibles gastos fiscales duplicados, créditos anuales superiores a la evidencia registrada y XML con RFC/ejercicio/mes diferentes. **Sin registro** significa que no se ha registrado en el programa; no afirma que no se haya presentado ante el SAT.

Los archivos se verifican por SHA-256. Se rechazan XML con entidades/DTD y archivos con formato inválido. Un CFDI adjunto se señala para revisión porque no acredita por sí mismo una declaración. La lectura de metadatos XML no sustituye una validación de acuse SAT; el programa no extrae automáticamente montos de esquemas desconocidos ni de PDF.

**Crear respaldo ZIP** incluye SQLite, cotizaciones y todos los adjuntos fiscales/bancarios. Se crearon respaldos previos de base y código en `output/*antes-declaraciones-14-10-2026*`. La ampliación agrega tablas SQLAlchemy sin reemplazar los datos existentes. Autenticación, servidor SQL y acceso remoto siguen pendientes en ARQUITECTURA.md.

Fuentes complementarias: [CFF, artículo 32](https://wwwmat.sat.gob.mx/articulo/39809/articulo-32), [guía SAT de declaraciones complementarias](https://www.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461176333532&ssbinary=true). Consultadas el 14-10-2026. Este programa mantiene el expediente administrativo y sus estimaciones; la presentación y los importes definitivos se obtienen del SAT.

## Colores, histórico y estados reportados — 14-10-2026

Las tablas comparten una leyenda: azul para generada/presentada, cian para enviada, verde para pagada/cumplida, verde azulado para entregada/sin cargo, naranja para pendientes, violeta para correcciones/revisiones/extemporáneos, rojo para cancelada/no presentada/vencida/error y gris para borradores/registros excluidos. El texto se mantiene visible; el color no sustituye el estado ni prueba recepción SAT o pago bancario. En Cotizador aparece **Estado de cotización** junto al cliente; las alternativas conservadas se distinguen de la cotización vigente.

Los seis estados de ISR se muestran con nombres uniformes: **Presentada**, **Presentada exenta de pago**, **Pagada**, **No presentada**, **Presentada y no pagada** y **Presentada y pago extemporáneo**. Se añadió **Por confirmar** para datos faltantes. El estatus ISR y el IVA se conservan por separado: un ISR sin cargo no significa que el IVA esté pagado o exento.

**Declaraciones mensuales → Importar historial** permite cargar TXT/TSV/CSV tabulado con las columnas de tu tabla. Presenta una vista previa y permite indicar si «Pagada» aplica solo al ISR o a ISR e IVA, y si el año anual significa ejercicio declarado o año de presentación. Una repetición del mismo archivo no duplica registros; un periodo con declaraciones previas no se sobrescribe.

Tu archivo contiene 22 declaraciones con información y cuatro meses sin datos. Los cuatro meses vacíos conservan **Sin presentación registrada** y no se dan por presentados o exentos. Las filas anuales se conservaron como **ejercicios 2025 y 2026**, conforme a tu indicación; el diagnóstico señala sus vencimientos anteriores al cierre del ejercicio para revisar los acuses, sin cambiar los años.

El histórico conserva importes negativos como valores a favor capturados, total original, número de operación, línea de captura, sello digital y notas. No deduce ISR negativo del IVA a cargo ni lo trata como una salida bancaria negativa. Los importes positivos/negativos originales se muestran en **ISR capturado**, **IVA capturado** y **Total fuente**. La base de datos también conserva una copia exacta del archivo importado.

Los estados del histórico son **reportados**. Una fila «Pagada» sin fecha bancaria no crea un movimiento ficticio, por lo que **Pagado banco confirmado** queda pendiente hasta registrar el pago real. Conserva el estatus reportado y completa el registro cuando tengas fecha, importe y referencia/comprobante. **Estados / fecha** permite completar fecha de presentación, estados y sello con motivo y bitácora; **Pagos bancarios** registra el movimiento económico. Una anotación de estado no cambia importes ni genera/anula pagos.

Para un pago extemporáneo, documenta la corrección desde **Corrección / complementaria**. Puedes seleccionar **Modificación de obligaciones**, **Dejar sin efecto obligación** u **Obligación no presentada**, según el acuse. El tipo **Dejar sin efecto obligación** registra cargos en cero de la obligación relacionada, mantiene pagos anteriores y señala cualquier exceso para revisión. Una anotación en la fuente no cancela automáticamente la deuda ni sustituye el acuse. La distinción de tipos se describe en las páginas 54–55 de la [guía del SAT](https://www.sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461176333532&ssbinary=true).

## Recepción de pagos comerciales

En **Cobros y pagos**, usa **Registrar cobro / pago**. Selecciona factura o abono sin CFDI ligado a una operación, fecha real, importe, banco/medio y referencia. Admite pagos parciales; los cobros sin CFDI conservan su conciliación fiscal pendiente. Puedes adjuntar un comprobante en el formulario o completar los documentos después desde **Comprobantes / detalle**. Busca por cliente/proveedor, concepto, fecha, referencia o factura.

El programa archiva PDF/XML/PNG/JPG del comprobante, revisa su integridad y evita relacionar el mismo comprobante con pagos activos diferentes. La importación/aplicación de un CFDI o complemento continúa en **Facturas y XML**; adjuntarlo al cobro no duplica ni aplica automáticamente movimientos fiscales. Los comprobantes excluidos y pagos anulados conservan su historial. En impuestos, el flujo equivalente está dentro de cada expediente: **Pagos bancarios → Registrar pago bancario** y **Documentos**.

Para un registro **No presentada** o **Por confirmar**, **Estados / fecha** permite marcar **Confirmo que esta declaración fue presentada** y capturar la fecha del acuse; así el importe entra en el balance de lo presentado sin fabricar un pago. Si ya existe otra presentación de esa obligación, usa su corrección en lugar de activar un registro duplicado.

En **Comprobantes / detalle**, **Completar datos bancarios** permite añadir banco/medio y movimiento posteriormente, con motivo y bitácora, sin modificar importe ni fecha del cobro. Los abonos históricos sin fecha aparecen como **Histórico: fecha pendiente**; completa su conciliación mediante el procedimiento histórico de anulación/recaptura documentado antes de incorporarlos a cálculos por fecha.

## Vista compacta para pantallas pequeñas

La interfaz utiliza texto de 9 puntos, filas de 28 píxeles y márgenes reducidos. El tamaño inicial se ajusta al espacio disponible en la pantalla. En **Análisis anual** e **Inconsistencias** el resumen mensual y sus campos de simulación se ocultan para reservar espacio a las tablas.

**Análisis anual** separa **Meses del ejercicio** y **Declaraciones anuales**. El panel **Totales del año / criterios fiscales** se despliega cuando quieras consultar el resumen; su contenido tiene desplazamiento propio.

**Inconsistencias** separa **Tabla de inconsistencias** y **Advertencias y fuentes**. Selecciona una fila y abre **Detalle del registro seleccionado** para leer el mensaje completo. Las tablas mantienen desplazamiento horizontal y vertical.

El botón **Ampliar tabla** oculta el menú lateral para ganar ancho. **Mostrar menú lateral** lo recupera. Los cálculos, colores y registros permanecen disponibles.
