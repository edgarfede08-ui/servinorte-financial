# Mapa de cotizaciones y seguimiento

Actualización: **25-10-2026**. En **Seguimiento** aparecen **Mapa de todas las cotizaciones · Archify** y **Mapa de la orden seleccionada**. También puedes abrirlo desde la ventana de línea del tiempo de una orden.

## Explorar el trabajo

1. Abre el mapa general para consultar las operaciones y sus cotizaciones. Elige una orden en el desplegable para concentrarte en su historia, o filtra por cliente, concepto, orden o UUID.
2. En **Mapa de ramas** se muestran cotizaciones, recotizaciones, cambios de estado, entregas, CFDI, cobros, complementos, correcciones y vencimientos por factura. Las recotizaciones conservan su relación con el folio original. Las ramas hermanas se ordenan por fecha; sus distancias no miden duración.
3. Usa **+ / −**, **Encajar** y **Centrar origen** para recorrer el mapa. Los controles +/− de cada rama permiten plegarla sin borrar registros. Puedes desplazarte por las barras horizontal y vertical.
4. Abre **Mostrar detalle / buscador** y selecciona un movimiento en su lista. El panel muestra las notas completas y **Abrir registro de origen** lleva a la cotización, factura, cobro u operación correspondiente. También puedes encontrar un nodo por texto desde ese panel.
5. Activa **Bitácora auxiliar** para incluir actividades como adjuntar documentos, vincular folios o editar gastos. El panel de detalle conserva esas entradas aunque sus nodos estén ocultos en la vista inicial. Desmarcar **Incluir canceladas** es solo un filtro.
6. Cambia a **Línea temporal por día** para comparar las fechas en carriles por orden. Las fechas visibles usan DD-MM-YYYY. Se posicionan por día civil de México: internamente el eje usa las 00:00 como coordenada del día, **no como hora real de envío, entrega o pago**. Los periodos sin actividad pueden comprimirse con una ruptura visible del eje.
7. **Actualizar mapa** vuelve a leer la base de forma consistente y regenera la vista en segundo plano. Ante un error se conserva la vista anterior con el aviso correspondiente.

## Agrupación visual 0-1

Cuando una orden tiene **0. Cotización generada → 1. Cotización enviada** en el mismo día de México, sin otro estado entre ambas, aparece un movimiento:

**0-1. Cotización generada y enviada el mismo día**.

Las dos entradas, sus IDs y sus horas originales se conservan en el detalle. La agrupación se aplica al mapa y al dibujo anterior de la línea del tiempo. La **Bitácora completa**, SQL, estados, saldos y Google Calendar mantienen sus registros originales. No se agrupan órdenes distintas, días distintos ni secuencias 0 → otro estado → 1. Las operaciones auxiliares entre generación y envío no se interpretan como cambios de estado.

## Qué significan los vínculos

- Una **recotización** nace de la cotización que figura como su padre en la base.
- Si una **factura** está vinculada solo a una orden, se muestra bajo esa orden. No se adivina qué revisión ni qué producto facturó.
- Los **cobros** se muestran bajo su factura, o bajo la orden si no tienen factura asignada. Los anulados conservan su condición. Ver un complemento no crea otro cobro.
- Los **complementos** se relacionan por los UUID de sus XML. Si un mismo complemento ampara varias facturas, sus referencias se muestran de forma explícita. Un documento compartido por varias órdenes puede aparecer como referencia en cada una; es el mismo folio, no varios pagos.
- Las **entregas** muestran las cantidades registradas. Sus vínculos con facturas aparecen como referencias a esa misma entrega; no duplican mercancía.
- Las **correcciones** muestran el original, el reemplazo, estado y motivo registrados. El mapa no solicita cancelaciones o timbrado al SAT.
- Los **pagos estimados** son previsiones por CFDI, con su saldo pendiente. No acreditan dinero recibido. Los calendarios generales o planes administrativos siguen disponibles en Calendario de actividad; no se atribuyen a una factura si falta ese vínculo.

Las fechas de los nodos explican su fuente: generación registrada en bitácora, fecha de carga de CFDI, fecha de entrega/cobro o vencimiento capturado. La emisión del CFDI se conserva en el detalle y sirve de referencia si no existe fecha de carga. Una fecha del documento puede ser distinta de la fecha de generación del registro. Un dato sin fecha queda marcado como pendiente; no se inventa una para incorporarlo a la cronología.

## Archivos y privacidad

El visor integra el motor local de [Archify 3.2.0](https://github.com/tt-a1i/archify), conservando sus licencias y avisos en `vendor/archify`. No envía la base ni sus diagramas a Archify. El navegador incrustado bloquea solicitudes de red; Google Calendar mantiene su configuración independiente.

**Guardar HTML interactivo** guarda una fotografía de la vista actual que puedes abrir en un navegador. Incluye los nodos y etiquetas de esa vista; las notas extensas y los accesos a la base se consultan dentro de SERVINORTE. El HTML exportado no se actualiza solo. Contiene información de tus clientes y operaciones, por lo que debes elegir dónde guardarlo. El menú Exportar del visor permite guardar imágenes o SVG; selecciona el archivo de destino cuando se solicite.

Se usa el Node.js disponible en esta computadora. En otra instalación se necesita Node.js 18 o posterior, disponible en PATH o indicado mediante `SERVINORTE_NODE`. La integración también reconoce el runtime local de Codex cuando está disponible. Los diagramas se generan en carpetas temporales con permisos privados; no modifican tablas SQL.

## Verificación

Se verificaron las proyecciones y sus relaciones, agrupaciones por día, conservación de entradas originales, renderizado real del motor, escape de etiquetas HTML, lectura consistente y las dos vistas dentro de QtWebEngine. El validador estático de Archify pasó con el mapa general. Su comprobación automática con Chrome independiente no se ejecutó porque Chrome no está instalado; la revisión visual y de interacción se realizó en el visor QtWebEngine de la aplicación.

Limitación de esta entrega: el clic en el dibujo permite las funciones propias de exploración de Archify; no abre automáticamente el panel nativo de notas completas. La comprobación de ese enlace no respondió tras dos revisiones y se desactivó. El acceso mediante Mostrar detalle / buscador y su lista se conserva. No se continuaron los intentos, conforme al límite solicitado.
