# Adaptación local de SERVINORTE — 25-10-2026

Motor upstream: Archify 3.2.0, `tt-a1i/archify`, commit `81c6be8d87090670c45d08a8f97f9d29c5af0bec`.

Se conserva la licencia Apache-2.0, su NOTICE y los avisos incluidos. La integración de Python no envía datos a servicios de Archify.

Archivo modificado: `archify/renderers/timeline/render-timeline.mjs`. Para locale `es`, las etiquetas de fechas usan DD-MM-YYYY y se omiten marcas de eje intradiarias. SERVINORTE proyecta días civiles; no se muestran horas que no constan en sus registros. El comportamiento de otros idiomas se conserva. El archivo lleva un aviso de modificación al inicio.
