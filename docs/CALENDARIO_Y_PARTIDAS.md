# Calendario visual y partidas sin catálogo — 22-10-2026

## Abrir y recorrer el calendario

Pulsa **Calendario de actividad** en el menú lateral, o entra en **Cobros y pagos → Calendario visual**. Los controles anterior/siguiente cambian de mes; **Hoy** regresa al mes actual y **Ir a fecha** admite DD-MM-YYYY. La agenda inicial muestra el mes completo. Seleccionar un día activa **Solo el día seleccionado**; desmarca esa opción para volver a la agenda mensual.

Los indicadores de cada día distinguen:

- **Naranja / P o Prev.**: pagos estimados; la agenda marca en rojo los vencidos.
- **Azul / F o Fact.**: facturas y notas de crédito.
- **Morado / C o Compl.**: complementos de pago.
- **Verde / $ o Cobro**: cobros y pagos reales registrados.

Los números indican eventos, no cantidades monetarias sumadas. En celdas pequeñas se usan abreviaturas; todos los eventos se consultan en la agenda. Se puede filtrar por tipo, cliente, orden, folio o UUID. El selector de documentos alterna **fecha de carga a la aplicación** y **fecha de emisión del CFDI**. Una carga no acredita un envío al portal SAT/proveedor. Las fechas de un REP se muestran por separado de sus FechaPago y de los cobros registrados.

Selecciona un evento para ver importe, moneda, cliente, orden, estado, referencia, archivos y explicación. Doble clic amplía la ficha. Los divisores permiten redistribuir el espacio entre calendario, agenda y detalle. **Abrir orden** navega al seguimiento; si un REP agrupa varias órdenes, permite elegir la que interesa. **Ver archivos** ofrece los PDF/XML/ZIP vinculados y valida existencia, ruta y hash antes de abrirlos.

La agenda se actualiza al guardar cambios y con F5. Mientras está visible vuelve a leer cada 30 segundos. Cambiar de mes o filtrar usa datos en memoria. Si falla la actualización se indica explícitamente; los errores quedan en application.log.

## De dónde salen las fechas e importes

Actualización 27-10-2026: cuando hay vencimientos por factura, cada uno aparece por separado con sus productos recibidos y cobros asignados. **Abrir orden** sobre un vencimiento abre su factura y fecha seleccionadas. Consulta [Cobros por producto](COBROS_POR_PRODUCTO.md) para registrar las recepciones y dividir fechas dentro de una misma cotización o factura.

Los pagos estimados provienen de **Fecha pago estimado** de Seguimiento. Cuando existe un plan administrativo vigente, se muestran sus cuotas pendientes en lugar de duplicarlas con la fecha general. El importe previsto es el saldo actual, después de los abonos aplicados. Las propuestas generadas, enviadas, canceladas y operaciones ya saldadas no crean una cuenta por cobrar en la agenda. Los planes siguen sujetos a la modalidad **Sin comprobante fiscal**, como en el flujo existente.

Las cargas de documentos se obtienen de las fechas guardadas en archivos y eventos de importación. PDF, XML y ZIP del mismo CFDI cargados el mismo día aparecen en una entrada; si otro archivo se incorpora en otra fecha, se conserva esa carga adicional. La evidencia de seguimiento sin XML se identifica como tal y aparece por fecha de carga; no se le atribuye fecha de emisión fiscal. Cuando su mismo archivo ya está relacionado con un CFDI de esa orden, no se duplica. Si no se puede recuperar una fecha de carga, se informa y puede consultarse el CFDI por emisión; no se inventa una fecha.

Los complementos tienen Total CFDI cero: la agenda no lo convierte en un cobro ni suma el importe de los documentos relacionados como ingreso adicional. Un REP compartido mantiene sus órdenes relacionadas y se presenta una sola vez por fecha de carga. **Ver excluidos** incluye CFDI sustituidos/excluidos y movimientos anulados como historial, con su estado visible.

## Consultar datos de cotización y PDF

En **Cotizador**, selecciona una cotización: la tabla inferior muestra producto, clave SAT, clave de unidad, unidad, cantidad, precio, importe, referencia y descripción. Doble clic sobre una partida abre todas sus propiedades históricas. El formulario de cotización también muestra estos datos y conserva el orden original de las partidas.

Los PDF generados o regenerados incorporan **Clave SAT** y **Unidad SAT** junto a cada descripción. La columna de referencia del producto permanece separada de la clave fiscal. La clave se toma de la instantánea de la cotización; no se sustituye por el catálogo actual. No se modifican CFDI timbrados ni PDF archivados automáticamente. Usa **Abrir / regenerar PDF** para obtener una cotización con el formato nuevo.

## Historial de partidas sin catálogo

Pulsa **Historial de partidas sin catálogo** en Cotizador, o **Buscar partida anterior sin catálogo** al preparar una cotización. También se encuentran desde **Buscar en todo / Ctrl+K**, por nombre, referencia, descripción, clave SAT, unidad, cliente o folio. La búsqueda general abre la partida exacta y su cotización de origen.

Cada fila corresponde a una partida guardada sin product_id de catálogo. Se conserva cada aparición, revisión y cancelación con precio, moneda, fecha, cliente y propiedades originales. Una coincidencia de nombre o referencia con un producto registrado no cambia su origen automáticamente. Los cambios posteriores al catálogo no reescriben los datos de una cotización anterior.

**Usar esta partida en la cotización** copia las propiedades a un formulario para revisarlas antes de agregarla; conserva el folio de procedencia. No crea productos en el catálogo ni cambia la cotización de origen. Las nuevas partidas aparecen en el historial al guardar la cotización. Las partidas eliminadas antes de guardar un borrador no se registran como una cotización real.

Las cotizaciones antiguas que no guardaron clave SAT o clave de unidad se identifican como **Por confirmar**. No se asignan claves por semejanza. Para completar esos datos, crea una revisión, edita la partida y verifica las claves antes de adoptar la revisión y regenerar el PDF.

## Conservación de datos

Estas vistas consultan las tablas y snapshots existentes mediante SQLAlchemy. No necesitan tablas ni migraciones nuevas. Se creó respaldo previo de base y código antes de desarrollar. La actualización no reclasifica cobros, declaraciones ni productos históricos. El acceso remoto sigue siendo parte del trabajo futuro previsto en la arquitectura.
