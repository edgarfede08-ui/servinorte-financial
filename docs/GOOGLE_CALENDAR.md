# Google Calendar de SERVINORTE

Actualización 01-11-2026: el engrane superior ofrece la conexión y sincronización. Los pagos estimados respaldados por factura incorporan productos, precios, subtotal, impuestos del XML y saldo por fecha; mantienen su identificador y los permisos existentes. Consulta [Timeline UX](TIMELINE_UX.md#google-calendar).

Integración añadida el **25-10-2026**. La app puede sincronizar su agenda al abrirse y con **Sincronizar ahora**, desde **Configuración → Google Calendar** o el botón inferior **Google Calendar**.

## Primera conexión: una sola vez

La cuenta prevista es **business@example.com**. El programa comprueba el correo autorizado y rechaza otras cuentas. No solicita ni guarda tu contraseña de Google.

1. Con esa cuenta, abre [Google Cloud Console](https://console.cloud.google.com/) y crea o elige un proyecto propio, por ejemplo «SERVINORTE Financial».
2. En **APIs y servicios → Biblioteca**, habilita **Google Calendar API**.
3. En **Google Auth Platform**, configura **Branding / Información de la aplicación** con su nombre y tu correo. Para una cuenta Gmail, el público será **Externo**. Si usas el estado **Pruebas**, agrega `business@example.com` como usuario de prueba en **Audience / Público**.
4. En **Clientes / Clients**, crea un **ID de cliente OAuth → Aplicación de escritorio**. Descarga su archivo JSON. No sirve una clave API, una cuenta de servicio ni un cliente de tipo web.
5. Abre SERVINORTE → **Configuración → Google Calendar → Seleccionar JSON OAuth**. Elige ese JSON.
6. Pulsa **Conectar / volver a autorizar**. Se abrirá el navegador. Selecciona la cuenta indicada y acepta los permisos. El navegador vuelve a un servidor temporal en `127.0.0.1`; regresa a SERVINORTE cuando termine. Si cierras o no respondes al navegador, la conexión vence después de 150 segundos; puedes volver a intentar.
7. La aplicación crea **SERVINORTE Financial** en esa cuenta y sube la agenda. Tras completar la primera carga, activa **Sincronizar automáticamente cada vez que abra SERVINORTE**. Comprueba la última sincronización en la misma ventana.

Los permisos son `calendar.app.created` (calendarios creados por esta app), `openid` y correo (para comprobar la cuenta). No se pide permiso para modificar los calendarios personales existentes. No se necesitan permisos de Gmail ni de Google Drive. Los nombres de opciones de Google Cloud pueden variar según el idioma de tu consola.

En modo OAuth **Pruebas**, Google puede caducar el acceso renovable a los siete días para estos permisos. Para uso continuo, revisa el cambio a **En producción** en Google Auth Platform y los requisitos que indique Google para tu proyecto personal. Si Google exige nueva autorización o revocas el permiso, usa **Conectar / volver a autorizar**; la app conserva el ID del calendario para no crear otro.

Fuentes oficiales: [inicio rápido para Python](https://developers.google.com/workspace/calendar/api/quickstart/python), [permisos de Calendar](https://developers.google.com/workspace/calendar/api/auth), [OAuth para escritorio](https://developers.google.com/identity/protocols/oauth2/native-app), [caducidad de tokens](https://developers.google.com/identity/protocols/oauth2#expiration).

## Qué se sincroniza

Se incluyen todos los registros disponibles con fecha válida, sin limitar el historial a un mes. Son eventos de día completo: no se inventan horas.

| Color | Información |
|---|---|
| Amarillo | Pagos estimados pendientes por operación, cuota o factura |
| Turquesa | Entregas registradas, incluidas las parciales |
| Azul | Cargas de facturas y notas de crédito |
| Morado | Cargas de complementos de pago |
| Verde | Cobros y pagos reales registrados |
| Gris | Cotizaciones y cambios de estado de las operaciones |
| Rojo | Gastos e inversiones |
| Naranja | Presentaciones de declaraciones y pagos fiscales registrados |

Los eventos incluyen concepto, cliente, orden, folio/UUID, importe cuando corresponde, estado y notas. Los archivos PDF/XML/ZIP y la base de datos permanecen locales. La carga de un CFDI se fecha cuando se adjuntó a SERVINORTE; la emisión y la FechaPago del complemento se explican en la descripción. La presentación de una declaración usa su fecha de presentación, no su mes fiscal. Los registros sin fecha no se suben y no se reconstruyen fechas fiscales ni vencimientos legales.

El historial anulado o sustituido conserva su condición en la descripción. Las fechas estimadas solo muestran saldos pendientes: al pagar o reprogramar se actualizan o retiran los eventos correspondientes. Los importes de cotizaciones, CFDI, previsiones y pagos son información de distintas etapas: **no sumes todos los eventos del calendario como si fueran ingresos**.

## Cómo se actualiza

La sincronización es **SERVINORTE → Google Calendar**. Los cambios de Google no editan facturas, pagos ni estados en la base local. Si editas un evento generado en Google, SERVINORTE volverá a reflejar su registro en la siguiente sincronización. Los eventos creados manualmente en Google se conservan.

Al abrir la aplicación, si está activada la opción, sincroniza en segundo plano. Los cambios que captures durante esa sesión se enviarán al pulsar **Sincronizar ahora** o al abrir la aplicación nuevamente. Con la app cerrada no hay sincronización. Se requiere internet; una desconexión conserva todos los datos locales y la siguiente ejecución reintenta sin duplicar eventos. Si hay dos instancias, solo una sincroniza a la vez.

El botón permite revisar la última sincronización completa. No se muestra como completada si Google rechaza alguna solicitud. Si intentas cerrar la app durante una carga, solicita detenerla; espera a que termine la solicitud en curso y vuelve a cerrar. La autorización en el navegador tiene su propio tiempo máximo.

## Recuperación y desconexión

Si se perdió la respuesta justo al crear el calendario, la aplicación detiene la creación para evitar un duplicado. Revisa en Google Calendar si existe **SERVINORTE Financial**. En **Configuración de ese calendario → Integrar el calendario**, copia su ID y usa **Recuperar ID del calendario** en SERVINORTE. Se verifica el identificador de esta instalación antes de tocar sus eventos. Si el calendario no existe, conserva la carpeta de integración para revisar el estado; no borres sus archivos como primer intento.

**Desconectar** borra el acceso guardado en esta computadora y desactiva la actualización automática. Conserva el calendario y su identificador. Para revocar también el permiso en Google, usa [las conexiones de tu cuenta](https://myaccount.google.com/connections).

La autorización y configuración se guardan con permisos privados en `data/integrations/google-calendar/`, fuera de la base SQL. El respaldo ZIP habitual de la app **no incluye credenciales ni la configuración de sincronización**. Al restaurar datos en otra computadora necesitarás conectar Google nuevamente; no actives dos copias independientes del mismo negocio contra calendarios duplicados. No compartas `token.json`. Esta carpeta usa permisos del sistema, no cifrado adicional.

## Validación

Las pruebas automatizadas simulan Google y verifican altas, reprogramaciones, retiros, reintentos tras cortes, paginación, calendario ajeno, eventos manuales, identidad estable, bloqueos entre procesos y exclusión de credenciales del respaldo. La conexión real requiere tu JSON OAuth y autorización: no se considera probada contra tu cuenta hasta completar esos pasos.
