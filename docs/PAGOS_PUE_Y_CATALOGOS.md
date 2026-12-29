# Pago PUE y captura de unidades/claves SAT — 17-10-2026

## Confirmar una factura pagada al contado

En **Seguimiento → Editar operación / estado → Pago inmediato / PUE**:

1. Selecciona la factura PUE de la orden. Puedes adjuntarla primero en Documentos y conciliación, incluso si el XML está dentro de un ZIP.
2. Marca **Confirmo que recibí el pago de esta factura PUE**.
3. Indica la **fecha real del cobro**. Puede ser anterior a la emisión de la factura. La fecha inicial sugerida debe revisarse; no se interpreta como cobro confirmado hasta guardar.
4. Selecciona **Efectivo** u otro medio. El número de movimiento y las notas son opcionales; no se exige comprobante bancario.
5. Si ya registraste un abono de esa orden por el mismo importe, selecciona **Reutilizar #…**. Se conserva su fecha y sus datos bancarios. Los abonos sin vincular deben conciliarse antes de crear más dinero.
6. Guarda. Se registra solo el saldo pendiente de esa factura. Con la opción **Cambiar la orden a Pago recibido si queda liquidada**, la orden pasa a ese estado cuando el saldo total queda cubierto. Si hay otras facturas pendientes, conserva su estado.

También se abre esta ventana al usar **Facturas y XML → Confirmar cobro / pago** sobre una factura PUE emitida ya vinculada a una orden.

El cobro actualiza Por cobrar, estado de cuenta y estimaciones fiscales del mes de su fecha real. Se registra su confirmación manual en la bitácora. Confirmar una factura ya liquidada no crea otro cobro. Cancelar la ventana no registra dinero. No se genera recibo administrativo sin comprobante fiscal para una operación facturada ni se crea un complemento PPD.

PUE es el método de pago; efectivo, transferencia, tarjeta o cheque describen la forma o medio. Esta opción confirma lo que recibiste; no cambia los datos del XML ni marca automáticamente como cobrados todos los PUE importados. [Referencia del SAT sobre forma y método de pago](https://www.sat.gob.mx/minisitio/Factura/documentos/infografias/formaspagometodopagos.pdf).

## Unidades desplegables

Productos y partidas de cotización ofrecen búsqueda por unidad y clave, con opciones frecuentes:

| Clave | Nombre |
|---|---|
| E48 | Unidad de servicio |
| C62 | Uno |
| XPK | Paquete |
| A76 | Galón |
| GLL | Galón (EUA) |
| H87 | Pieza |
| KGM | Kilogramo |
| LTR | Litro |
| MTR | Metro |
| XBX | Caja |

La unidad de servicio es **E48**, no H48. Al seleccionar una unidad conocida se sincronizan nombre y clave. La validación rechaza combinaciones conocidas contradictorias, por ejemplo Kilogramo con H87, y Diagnóstico señala estos casos en productos antiguos sin corregirlos por suposición. Puedes capturar otras claves/unidades con formato válido; esta selección frecuente no es el catálogo SAT completo ni certifica la clasificación fiscal del producto. Referencias: [sugerencias SAT con E48 y C62](https://sat.gob.mx/cs/Satellite?blobcol=urldata&blobkey=id&blobtable=MungoBlobs&blobwhere=1461173887930&ssbinary=true), [ejemplo institucional con A76 - Galón](https://inai.fonatur.gob.mx/FMT/Art70/FrXXVIIIB/2022/1er%20Trimestre/CONTRATOS/2022-A-A-NAC-A-C-21-W3S-00001688%20SUMINISTRO%20DE%20MATERIALES_Censurado.pdf).

## Historial de claves de producto/servicio

El desplegable **Clave producto SAT (historial o nueva)** reúne las claves de productos, partidas guardadas y el historial persistente. Puedes buscar por clave o descripción y también escribir una nueva, por ejemplo **81101605 - Servicios Electromecánicos**. Se aceptan los separadores ` - `, ` – ` y ` — `; se conserva el resto de la descripción, incluidos otros guiones.

Al guardar se separan la clave de ocho dígitos y su descripción, manteniendo la presentación «clave - descripción» en la interfaz. Se conserva la clave anterior en el historial al cambiarla en un producto. Abrir o cancelar un formulario no añade entradas. En partidas sin catálogo, la clave se incorpora al historial al guardar la cotización.

Las capturas antiguas con clave y descripción juntas siguen disponibles en la lista. No se reescriben automáticamente sus productos ni cotizaciones: la separación se aplica cuando guardas explícitamente un registro nuevo o editado. Los documentos históricos mantienen sus instantáneas.
