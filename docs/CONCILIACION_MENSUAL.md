# Conciliación mensual y cobros PPD — 17-10-2026

## Periodo correcto

En RESICO persona física, el ISR mensual parte de ingresos efectivamente cobrados, sin IVA ni deducciones (LISR 113-E). El IVA sigue el cobro efectivo (LIVA 1-B), por mes de calendario (LIVA 5-D). El importe se reconoce proporcionalmente cuando hay parcialidades.

Una declaración de septiembre presentada en octubre comprende cobros del 01-09-2026 al 30-09-2026. No incluye cobros de octubre solo por haberse presentado en octubre ni por haber emitido la factura en septiembre.

El complemento de recepción de pagos (REP) relaciona el UUID de la factura con FechaPago, monto, moneda, parcialidad y saldos anterior/insoluto. Una sola cobranza se registra una vez; importar su REP no crea otra venta. La fecha de emisión o timbrado del REP no sustituye la fecha efectiva de pago. Un REP emitido en noviembre con FechaPago de octubre sigue documentando octubre. Un cobro real sin REP pendiente tampoco se difiere al mes de emisión del REP: hay que documentarlo y conciliarlo.

RMF 2026, regla 2.7.1.32: el REP se emite como máximo el quinto día natural del mes siguiente al cobro. Puede reunir pagos del mismo mes y receptor. Para cobros de octubre, la fecha límite es 05-11-2026. La presentación mensual tiene fecha base 17 del mes siguiente, con verificación de facilidades por RFC/días inhábiles y fechas confirmadas del acuse.

Fuentes primarias consultadas el 17-10-2026:

- [LISR 113-E](https://wwwmat.sat.gob.mx/articulo/58780/articulo-113-e)
- [LIVA 1-B](https://wwwmat.sat.gob.mx/articulo/09020/articulo-1-b)
- [LIVA 5-D](https://wwwmat.sat.gob.mx/articulo/73134/articulo-5-d)
- [RMF 2026, regla 2.7.1.32](https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rmf/rmf/RMF_2026-DOF-28122025.pdf)

## ORD-2026-00007: evidencia comprobada

| Evento | Fecha | Efecto |
|---|---|---|
| Factura PPD, UUID 2E5C1510-587B-4F79-807B-72E3F1EDBDAB | 01-09-2026 | Por sí sola no crea cobro de septiembre |
| Cobro confirmado / FechaPago del REP | 02-10-2026 | Octubre: cobro $6,616.77; base $5,766.25; IVA $922.60; ISR retenido $72.08 |
| Emisión REP, UUID 68276558-7FBE-4820-96DD-6FBB13928024 | 05-10-2026 | Documenta ese mismo cobro, sin duplicarlo |
| Declaración de octubre | Mes de noviembre de 2026 | Fecha base 17-11-2026, sujeta a verificación de plazo aplicable |

El vínculo factura–cobro–REP ya era correcto. No se cambiaron fechas ni importes de movimientos. Se retiró de la interfaz la búsqueda de una factura por cercanía numérica con los $14/$921 del acuse. Esa hipótesis podía sugerir equivocadamente que el cobro de octubre justificaba la declaración de septiembre. Se reemplazó por filas de trazabilidad de emisión y cobro, sin comparaciones de importes entre meses.

Con la evidencia local registrada a esta fecha:

| Periodo | Base cobrada | IVA cobrado / estimado antes de otros acreditamientos | Exceso de retención ISR, referencia |
|---|---:|---:|---:|
| Septiembre 2026 | $420.00 | $67.20 | $1.05 |
| Octubre 2026 | $5,766.25 | $922.60 | $14.42 |

Son estimaciones con la base disponible, no determinaciones oficiales completas ni una devolución autorizada. No hay CFDI recibidos revisados que acrediten IVA en esta base. Los gastos administrativos sin XML no se convierten automáticamente en IVA acreditable. Los PPD sin cobro confirmado quedan pendientes y no se suman por su fecha de emisión. Octubre aún no está cerrado.

## Acuse de septiembre y diferencias pendientes

El acuse `SAT/Declaracion/Mensual/2026/Acuse.XAXX010101000.38.2026(Septiembre).pdf` confirma ejercicio 2026, periodo septiembre, presentación 17-10-2026, operación 261580272489, ISR a favor $14 e IVA a cargo $921. Su vencimiento de obligación es 23-10-2026; la línea vence 26-10-2026. Se reparó el vencimiento capturado como 17-10-2026.

El PDF es un acuse de recibo de tres páginas: no incluye bases, acreditamientos ni la determinación completa. Por ello los importes oficiales permanecen en septiembre y la diferencia con la estimación local se identifica como conciliación pendiente. No se puede concluir, solo por cercanía numérica, que el SAT incluyó indebidamente la factura de octubre. Para confirmarlo se necesita el detalle de la declaración enviada y su visor/precarga de CFDI y pagos. Si ahí se verifica que se declararon cobros en un periodo equivocado, corresponde revisar una complementaria en SAT; la app no presenta ni modifica declaraciones oficiales.

## Reparación de capturas locales con evidencia

En el expediente, pestaña **Documentos → Conciliar captura con acuse**, se selecciona un PDF ya vinculado. El programa verifica el archivo por hash, relee su contenido, valida RFC, ejercicio, periodo, impuestos, tipo, operación y coherencia con revisiones/pagos. Muestra los valores anteriores y nuevos antes de guardar. No acepta documentos incompatibles ni conflictos entre acuses o una vista previa desactualizada.

La reparación conserva revisión, estado, histórico del cálculo, pagos y documentos. Registra motivo, hash y cambios en `source_data.capture_repairs` y en Bitácora. Corrige únicamente campos legibles del acuse; no reconstruye bases ni elimina avisos sobre datos faltantes. Una modificación realmente presentada al SAT continúa requiriendo otra revisión, con su acuse correspondiente.

Se conciliaron las capturas compatibles respaldadas por los PDF archivados. En diciembre de 2025, el acuse demuestra IVA a cargo $3,830 e ISR a favor $60, antes capturados ambos en cero. El resto de las reparaciones corresponde a fechas, vencimientos, vigencias, operaciones y confirmación del plazo. El detalle anterior/nuevo está en `output/reparaciones-captura-acuses-17-10-2026.csv`.

Los tres documentos sin revisión compatible siguen pendientes: anual 2024 ubicado en carpeta mensual, y normales de junio/septiembre de 2025 frente a históricos con otro tipo/estado. No se reasignaron los ejercicios anuales 2025/2026 previamente confirmados por el usuario ni se inventaron pagos bancarios. La diferencia de septiembre, los documentos faltantes y los conflictos de año/tipo requieren evidencia adicional; no se ocultan para producir un diagnóstico sin avisos.

## Uso de las tablas

**Estadísticas y RESICO → Análisis mensual → Cálculo y declaración** conserva texto de 8 puntos, filas de 24 píxeles y detalle al pasar el cursor. Se distingue cálculo local de importe declarado SAT y se muestra el periodo de cobros y presentación. Las filas PPD explican cobros en otros meses y facturas de meses anteriores pagadas en el mes seleccionado. El formato de fechas es DD-MM-YYYY.

Los botones de adjuntar mensual/anual usan el periodo/ejercicio elegido. El importador de carpetas identifica ejercicio y mes por contenido y conserva originales, correcciones y deduplicación por hash. El cobro PUE de $481.95 del 09-09-2026 sigue vinculado a su factura de la misma orden; esa relación ya se completó en la actualización anterior.

El cálculo conserva centavos; la referencia final de pago se ajusta a pesos conforme al [CFF 20](https://wwwmat.sat.gob.mx/articulo/22109/articulo-20). Ese ajuste no explica los $921 ni autoriza inventar acreditamientos. Los recibos administrativos y los estados del seguimiento no prueban por sí mismos una exención fiscal.
