# Mesa de trabajo SERVINORTE

La aplicación conserva sus doce secciones. La pantalla Inicio concentra indicadores, operaciones pendientes y accesos para continuar el trabajo.

## Atajos y ayuda

| Acceso | Acción |
| --- | --- |
| **Ctrl+K** / Buscar en todo | Busca sección, cliente, RFC, teléfono, orden, cotización, UUID, producto, proveedor o recibo administrativo. |
| **F1** / Cómo usar | Abre una guía de tres pasos para la sección actual, dentro de la aplicación. Incluye la leyenda de colores. |
| **Ctrl+N** | Inicia una cotización nueva. |
| **F5** | Actualiza tablas, saldos e indicadores desde la base local. |
| **Escape** | Cierra la búsqueda sin cambiar registros. |

El buscador utiliza los identificadores del registro para seleccionar la fila correcta, aunque varios clientes o proveedores tengan el mismo nombre. Escribe al menos dos caracteres para buscar registros. Muestra hasta 80 coincidencias: afina con un folio, UUID, RFC o teléfono cuando haya muchas. Enter abre la coincidencia seleccionada.

## Flujo habitual

1. **Cotizar:** busca cliente/productos, elige modalidad de comprobante, revisa fechas e importes y genera PDF. Puedes registrar productos desde ese formulario.
2. **Seguimiento:** confirma envío, OC cuando aplique y entrega. Editar operación / estado incluye Documentos y conciliación para buscar folios registrados o adjuntar archivos y reutilizar cobros al guardar la etapa. [Guía de folios](SEGUIMIENTO_FOLIOS.md). Crear una revisión conserva el original; Usar cotización adopta el total de la revisión elegida.
3. **Documentos:** importa XML o selecciona folio de la carpeta para relacionar PDF/XML/ZIP. Vincula la factura a su operación. Importar un complemento y aplicarlo a los cobros son acciones diferentes.
4. **Cobros:** registra monto, fecha y medio de cada abono recibido. Las operaciones Sin comprobante fiscal pueden utilizar calendario y recibos administrativos. Programar una cuota no registra un ingreso.
5. **Impuestos:** revisa el periodo, conserva declaraciones y correcciones, adjunta documentos y registra pagos bancarios. Consulta las inconsistencias antes de cerrar el periodo.

Las tarjetas numeradas de Inicio llevan a estas secciones. **Siguiente paso sugerido** orienta según el estado y los datos disponibles; no cambia etapas ni confirma envíos, entregas o pagos por sí mismo. Selecciona una operación y pulsa **Ver seguimiento** o **Registrar abono** para continuar con ese registro.

## Tablas y ventanas

- La actualización conserva la fila seleccionada por ID. Si el registro desaparece del filtro, no se elige automáticamente otra fila para editarla o anularla.
- Las tablas vacías indican cómo comenzar o revisar el filtro. Los buscadores incluyen un botón para limpiar el texto.
- La leyenda completa de colores está en F1 para reservar más altura a las tablas.
- Cotizaciones y formularios adaptan su tamaño al espacio disponible; usa la barra de desplazamiento para los campos inferiores.
- En Análisis anual e Inconsistencias se conservan los resúmenes desplegables, subpestañas y Ampliar tabla.

Los datos, documentos y cálculos existentes conservan su funcionamiento. Las guías se consultan localmente y la búsqueda no modifica la base. El programa continúa siendo administrativo: la emisión oficial y la confirmación de acciones en portales se documentan con los archivos y estados correspondientes.
