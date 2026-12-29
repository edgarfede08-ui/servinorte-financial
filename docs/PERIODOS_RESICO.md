# Cartera y periodos fiscales — 17-10-2026

## Por cobrar en Inicio

Cotización generada, Cotización enviada y D. Cotización cancelada no suman al indicador Por cobrar ni al vencido. Las propuestas siguen visibles en el historial y las dos primeras aparecen con la leyenda «Propuesta; no suma». Los demás estados conservan su cálculo de saldo: total menos cobros vigentes.

Se añadió **E. Cotización por cobrar** para operaciones MXN en modalidad **Sin comprobante fiscal**, sin facturas vinculadas. Puede seleccionarse en Seguimiento. Guardar un calendario con saldo pendiente activa este estado y registra el cambio en la bitácora. Los calendarios anteriores no se reclasifican por suposición. Los abonos reales reducen el saldo; programar cuotas no crea ingresos.

Este filtro es administrativo: cambiar el estado de una cotización no modifica por sí mismo la obligación fiscal de un cobro confirmado.

## Análisis mensual

Cada periodo abarca del día 1 al último día del mes. El programa usa la fecha efectiva del cobro/pago confirmado, vinculada al CFDI. Importar un archivo no acredita por sí solo recepción de dinero.

- Una factura emitida el 20-08-2026 y cobrada el 01-09-2026 se analiza en septiembre.
- En PPD, al aplicar el complemento se utiliza FechaPago. Un complemento emitido en septiembre con FechaPago 31-08-2026 corresponde al periodo de agosto.
- Las parcialidades se distribuyen en sus respectivos meses. Conciliar un complemento reutiliza los abonos coincidentes para evitar duplicarlos.
- PUE sin cobro confirmado se señala para cotejar con el visor/precarga SAT. PUE cobrado en otro mes requiere revisar el CFDI y su posible corrección.
- Un cobro sin XML relacionado se muestra pendiente de regularizar y queda fuera de la estimación automática. Esto **no significa exención de impuestos**.
- Pagos futuros o con fecha inválida no entran en el cálculo confirmado. Las proyecciones siguen separadas.

El ISR se estima sobre la base efectivamente cobrada, sin IVA, aplicando la tarifa configurada y retenciones. El IVA considera cobros y pagos efectivos; el acreditamiento de gastos requiere revisión. Notas de crédito, moneda extranjera y gastos con retenciones requieren conciliación específica.

En **Estadísticas y RESICO → Desglose fiscal**:

1. **Pagos incluidos** muestra los movimientos utilizados y sus CFDI/complementos.
2. **CFDI y conciliación** explica qué se incluyó y qué sigue pendiente, con fechas, UUID e importes.
3. **Periodos fiscales** muestra los doce rangos del año y su fecha base de presentación.

La fecha base es el día 17 del mes siguiente. Días inhábiles, la facilidad aplicable por sexto dígito numérico del RFC y la vigencia de la línea pueden afectar el vencimiento real. Por ello se identifica como **fecha base**, y se conservan los vencimientos oficiales capturados. El calendario no calcula automáticamente esas extensiones.

Ejemplo: septiembre abarca 01-09-2026 a 30-09-2026; su fecha base es 17-10-2026. Esa base cae en sábado: confirma el vencimiento aplicable en el SAT antes de pagar.

## Análisis anual

El consolidado comprende 01-01 a 31-12 del ejercicio declarado, sumando sus doce meses. **CFDI del ejercicio** permite revisar su evidencia y pendientes. No se compensan automáticamente saldos de distintos meses ni se convierte la suma en otro adeudo.

La RMF 2026, reglas 3.13.7 y 3.13.8, contempla pagos mensuales definitivos y relevo de anual por ingresos RESICO PF. Otros ingresos o supuestos particulares requieren revisión independiente. El IVA conserva su determinación mensual. Los registros anuales históricos y sus documentos se mantienen.

Si procede una anual de persona física, la referencia general es abril del año siguiente: ejercicio 2025 en abril de 2026 y ejercicio 2026 en abril de 2027, sujeto a la normativa y facilidades aplicables. No es una afirmación de que debas presentarla solo por estar en RESICO.

## Fuentes oficiales consultadas

- [LISR, artículo 113-E: ingresos cobrados y pagos mensuales](https://wwwmat.sat.gob.mx/articulo/58780/articulo-113-e).
- [LIVA, artículo 1-B: cobro efectivo](https://wwwmat.sat.gob.mx/articulo/09020/articulo-1-b).
- [LIVA, artículo 5-D: cálculo mensual](https://wwwmat.sat.gob.mx/articulo/73134/articulo-5-d).
- [RMF 2026: reglas 3.13.7 y 3.13.8](https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rmf/rmf/RMF_2026-DOF-28122025.pdf).
- [SAT: plazos y facilidad por RFC](https://wwwmatnp.sat.gob.mx/declaracion/53359/simulador-de-declaraciones-de-pagos-mensuales-y-definitivos).
- [LISR, artículo 150: referencia general de anual](https://wwwmatnp.sat.gob.mx/articulo/83662/articulo-150).

El cálculo usa los documentos y movimientos locales, sin conexión al SAT. La conciliación con su precarga y los importes de las declaraciones oficiales continúa siendo necesaria.
