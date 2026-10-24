# Caja, facturación y configuración en Angular

La versión 0.3.0 de `~/front-gym` incorpora estas operaciones. Abrir
`http://192.168.100.195:4201` con el backend `gym_bmarc` en 10100 y recargar el
navegador para renovar el contexto de permisos.

## Caja

1. Entrar con un administrador autorizado y abrir **Caja**.
2. Elegir cajero, terminal de su sucursal y fondo inicial. Confirmar **Abrir caja**.
3. Para retirar efectivo, indicar importe y motivo y pulsar **Confirmar retiro**.
   Si se pierde la respuesta, reintentar el mismo retiro. La clave se conserva;
   corregir datos también conserva esa clave y Frappe rechaza un cambio si ya
   registró el retiro original.
4. Al finalizar, contar el efectivo incluyendo el fondo. **Revisar cierre** muestra
   la confirmación; **Confirmar cierre de caja** guarda el cálculo de Restaurante.
5. En **Historial de turnos del cajero**, seleccionar fechas y consultar.
   **Ver movimientos y cierre** presenta retiros, efectivo esperado/contado y
   diferencia. El historial tiene páginas de 50 turnos; el detalle muestra hasta
   500 retiros y avisa al llegar al límite.

Ejemplo validado con datos sintéticos: fondo USD 10, retiro USD 3 y cierre USD 7,
sin diferencia. Los cobros de membresías continúan siendo recibos Lite y no se
registran otra vez al facturar.

## Facturación de la membresía

1. Abrir una membresía confirmada y pulsar **Facturar membresía**.
2. Buscar y seleccionar cliente fiscal, servicio Lite y terminal de la sucursal.
   Estas entidades deben estar configuradas previamente en Frappe. Las búsquedas
   muestran hasta 50 resultados; precisar el texto para encontrar otros.
3. Elegir **Impuestos incluidos** o **Impuestos no incluidos**. Frappe valida que
   el total fiscal corresponda con el contrato; no se decide silenciosamente.
4. **Calcular vista previa** → revisar ambiente, total y tarifa → **Crear borrador
   fiscal**. Esto todavía no numera, no envía y no cobra.
5. En **Aplicar cobros ya recibidos**, elegir recibo e importe y aplicar. El saldo
   fiscal refleja esos vínculos. El reverso requiere motivo y conserva las
   restricciones de recibos/cajas cerradas.
6. Completar las formas y plazos fiscales del saldo pendiente, si existe. Son
   condiciones del saldo futuro, no cobros recibidos. Todos los recibos del
   contrato deben estar aplicados antes de emitir.
7. **Revisar emisión** → verificar importe y ambiente → **Confirmar envío al
   proveedor**. Esta acción puede emitir realmente si el negocio está configurado.
8. Tras iniciarse el intento se muestra **Consultar comprobante en el proveedor**.
   Ante un error o los códigos 43/70 se conserva el comprobante; no se reenvía.
9. **Descargar PDF/XML** usa las rutas autorizadas de Lite. El XML solo está
   disponible cuando el proveedor lo devuelve y el backend lo conserva.

La prueba real de navegador utilizó un proveedor simulado en el sitio aislado:
contrato USD 30, recibo aplicado USD 30, código 70 y autorización por consulta.
No se emitió al SRI ni se habilitaron credenciales fiscales en el piloto. Las
correcciones y devoluciones vinculadas siguen pendientes en el backend; no se
resuelven creando una nota de crédito genérica desvinculada.

## Configuración operativa

Solo los administradores con permisos GYM de configuración ven esta pantalla.

- **Sucursales:** alta/edición de código, nombre, dirección, estado y
  establecimiento existente. Cada sede usa su propio establecimiento para ubicar
  las cajas; no se cambia esa relación cuando hay historial de caja.
- **Personal y roles:** vincular una cuenta Frappe existente por correo y asignar
  un rol disponible para el negocio. Core valida los roles y su autorización.
- **Acceso a sucursales:** asignar personal activo a sedes y activar/desactivar
  esas asignaciones. El administrador conserva el acceso definido por Core.
- **Terminales:** seleccionar sucursal, punto de emisión y cajeros con acceso y
  permiso de cobro en esa sede. No se mueve un terminal desde otra sucursal ni
  se desactiva si tiene una caja abierta.

Cuentas nuevas, contraseñas, licencias, establecimientos/puntos, certificados y
configuración tributaria avanzada se administran en Frappe. La pantalla no
incorpora otro sistema de roles ni almacena contraseñas predeterminadas.

## Archivos principales

Frontend: `features/cash-history.component.ts`, `billing.component.ts` y
`configuration.component.ts`, integrados con rutas, menú, caja y membresía.
Backend: `cash.py`/`api/cash.py` y `configuration.py`/`api/configuration.py`.
El motor compartido de Restaurante añade el bloqueo de apertura y reintento de
retiros por clave opcional. No hay nuevos DocTypes, dependencias ni migraciones.

Validación final: 128 pruebas backend en el sitio aislado, 22 unitarias Angular,
5 recorridos Playwright con APIs simuladas, build y formato aprobados. El recorrido
Chromium contra Frappe real validó caja, configuración, borrador, aplicación y
emisión/consulta con proveedor simulado. Fixtures y servidores temporales retirados.
La descarga de un XML de proveedor real queda sujeta a la integración fiscal real.
