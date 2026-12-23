# API operativa para Angular GYM

El frontend será un proyecto Angular independiente. Frappe conserva cálculos,
permisos y persistencia. Estas APIs autenticadas de lectura sirven al panel de
recepción y al historial de asistencias; no crean cobros, contratos ni ingresos.

Se mantiene la sesión por cookie Frappe y la protección CSRF existente para POST.
No introducir JWT, claves API ocultas, `allow_guest` ni autorización basada solo
en filtros del cliente. Configurar el proxy/origen al preparar Angular; no asumir
CORS abierto. Las respuestas RPC usan el envoltorio estándar `message` de Frappe.

## Contexto

`gym_management.api.context.get_context` devuelve negocios y sucursales visibles.
El cliente elige entre ellos y envía `business`/`branch`; el servidor vuelve a
comprobar acceso. No asumir que el primer negocio es siempre el correcto ni
conservar datos del negocio anterior al cambiar selección o cerrar sesión.

## Panel

`gym_management.api.operations.get_reception_panel`

Parámetros: `business` obligatorio; `branch` opcional; `horizon_days` entre 1 y 90,
por defecto 7. Admite GET y POST autenticados. Requiere `gym.memberships.read`,
`gym.payments.read`, `gym.attendance.read` y feature GYM activa.

Devuelve:

- `business`, `branch`, `today`, `until`, `horizon_days`, `currency` (USD).
- `cards`: `active_contracts`, `expiring_contracts`, `expired_contracts`,
  `contracts_with_balance`, `outstanding`, `entries_today`, `denials_today`.
- `lists`: `expiring`, `expired`, `with_balance`, `recent_attendance`;
  como máximo `list_limit = 10` filas por lista.
- `payments_available`: indica si Lite está instalada.

Los contadores de membresías cuentan **contratos confirmados**, no personas
únicas ni derechos de acceso. Vigencia significa inicio <= hoy <= fin; un
contrato vigente puede tener acceso denegado por deuda o sede. Vencidos incluye
historial confirmado anterior a hoy, incluso si existe una renovación: no
etiquetar ese contador como «socios sin renovar». Por vencer incluye fin entre
hoy y el horizonte, ambos inclusive.

La sucursal de un contrato es su sede de origen; una asistencia pertenece a la
sede donde ocurrió. No atribuir toda la deuda de un contrato multisede a cada
sede de visita. Sin sucursal, se consolidan solo las sedes autorizadas. Los
saldos se calculan a partir de recibos confirmados de ese contrato; no de pagos
fiscales ni aplicaciones duplicadas. Sin Lite, no hay recibos disponibles y el
panel informa esa condición. Se excluyen recibos cancelados y borradores.

## Historial de asistencias

`gym_management.api.operations.list_attendance`

Parámetros: `business`, `from_date` y `to_date` obligatorios; `branch` opcional;
`result` vacío, `Permitido` o `Denegado`; `page` de 1 a 10000; `page_size`
25/50/100/200 (por defecto 50). Período máximo de 366 días, extremos inclusivos.
Admite GET y POST autenticados; requiere `gym.attendance.read` y GYM activa.

Devuelve `data`, `totals`, `pagination`, `filters`. `totals` contiene `records`,
`allowed`, `denied` de todo el resultado filtrado. `pagination` contiene `page`,
`page_size`, `total`, `has_next`. Orden: fecha/hora descendente y nombre como
segundo criterio para empates. Las páginas no constituyen un snapshot congelado;
una nueva asistencia puede desplazar filas al refrescar.

Cada fila incluye `name`, `branch`, `member`, `member_name`, `membership`,
`recorded_at`, `result`, `reason`, `recorded_by`. Los intentos denegados se
conservan. Las fechas usan la zona horaria del sitio Frappe; no usar UTC del
navegador para cambiar los límites del día.

El permiso del registro de asistencia no abre automáticamente el perfil del
visitante. `member_name` es null si el operador no puede leer su sede de origen;
los identificadores de socio/contrato pertenecen al historial de la visita y no
conceden acceso a esos documentos. Angular debe respetar esa ausencia y manejar
403 al abrir enlaces, sin recuperar perfiles por otra ruta.

## Lista de socios

`operations.list_members(business, branch, search, state, sort, direction, page, page_size)` devuelve los socios de la sucursal con su membresía **actual**, el estado derivado, el último ingreso permitido y el saldo. `operations.export_members` usa los mismos filtros pero devuelve todas las coincidencias (hasta 5000) con la identificación.

- **Membresía actual:** entre los contratos confirmados del socio, el que cubre hoy y, si no hay, el que termina más tarde (una sola pasada con `ROW_NUMBER`).
- **Estado:** `frozen`, `expired`, `upcoming`, `expiring` (fin dentro del horizonte de 7 días, igual que la tarjeta de Inicio), `active` o `none` (sin contrato confirmado).
- **Saldo:** suma de lo pendiente de todos sus contratos confirmados según recibos confirmados; `null` sin Lite o sin `gym.payments.read`. `last_access` es `null` sin `gym.attendance.read`; el estado y el plan son `null` sin `gym.memberships.read`.
- **Búsqueda:** cada palabra debe aparecer en nombre, código o identificación; la intercalación de Frappe ignora mayúsculas y tildes y `%` / `_` se toman literales. `counts` sigue la búsqueda; `members_total` no.
- **Orden:** `name`, `expiry`, `last_access` (los vacíos al final). Tamaños de página: 20, 50 o 100.

## Autocompletado de socios y promociones (Nueva membresía)

- `operations.search_members(business, branch, search, member)` usa la misma consulta de la lista de socios, pero devuelve socios **activos de todas las sedes a las que el operador tiene acceso** (no solo la sede de origen) y, con `member`, un socio exacto de cualquier estado. Cada fila trae estado, plan, vencimiento, saldo y último acceso.
- `promotions.list_promotions(..., include_unavailable=0)`: con `1` devuelve también las promociones inactivas, futuras o vencidas del plan, con `available` y el motivo (`reason`).
- `memberships.check_membership_overlap` devuelve además `end_date`, que la pantalla usa para mostrar «Termina el …».

## Catálogo de planes y promociones

`operations.get_plan_catalog(business)` (exige `gym.plans.read`) devuelve `today`, los planes del negocio
con `branches` (sedes de «Varias sedes») y `current` (membresías confirmadas del plan que aún no terminan), y
las promociones con `phase` (`paused` si están inactivas; si no, `scheduled`, `ended` o `active` según hoy) y
`uses` (membresías confirmadas que la aplicaron). `current` y `uses` son `null` sin `gym.memberships.read` y
solo cuentan contratos de las sedes que el usuario ve. Es de solo lectura: crear y editar siguen con la
validación de cada documento (`catalog.py`).

## Administración

Ver [CONFIGURACION_RAPIDA.md](CONFIGURACION_RAPIDA.md). El checklist
`gym_management.api.setup.get_setup_checklist` y el selector
`get_setup_businesses` están reservados al administrador técnico System Manager
con acceso Core al negocio. No consumirlos como atajo de autorización desde la
recepción Angular. Solo consultan; los cambios usan los formularios/controladores
existentes y sus validaciones.

## Validación de esta entrega

En `gym_stage2_test.localhost` pasaron **97 pruebas GYM**, incluidas 11 de
operación/configuración. Cubren permisos, visitas desde otra sede sin exponer
el perfil, revocación, GYM deshabilitado, paginación, fechas, contratos
vencidos/futuros/cancelados, recibos cancelados y operación sin Lite. Se repitió
además el caso del checklist sin suscripción propia, aun si existiera una
licencia global habilitada.

Chromium verificó la página administrativa con un usuario técnico sintético,
el selector de negocio, los cinco pasos, los accesos a formularios, la creación
de un plan sin guardar con negocio preseleccionado y ambas APIs autenticadas.
No hubo errores JavaScript ni HTTP en esos flujos; se excluye el Socket.IO no
iniciado del servidor temporal. No se creó una interfaz Angular ni se evaluó
su integración de cookies/proxy; esa validación corresponde a la siguiente
entrega. Se retiran las cuentas/documentos sintéticos y el servidor al terminar.

Python: Ruff 0.8.1; JavaScript administrativo: ESLint 8.44 y Prettier 2.7.1.
No se modificaron apps vecinas, se migró únicamente el sitio de pruebas y no
se migró `gym_bmarc`.

## Arranque de Angular y sesión

La base independiente vive en `~/front-gym`. El cliente consulta por GET
`gym_management.api.context.get_context`, que conserva `businesses` y `branches`
y añade `user` y `csrf_token` de la sesión actual. Solo responde para usuarios
habilitados y autenticados; las listas conservan el alcance Core/GYM por sede.
El token se conserva únicamente en memoria y se envía en
`X-Frappe-CSRF-Token` para escrituras del mismo origen. No se desactiva CSRF.
Las selecciones recordadas se revalidan contra el contexto actual.

## Consumidores Angular 0.2.0

`get_context` conserva la respuesta anterior y añade `today` (fecha del sitio),
`permissions_by_business` (permisos explícitos por negocio autorizado) y
`payments_available` (disponibilidad de Lite). No exponer negocios ajenos.
El cliente usa estas capacidades para navegación; cada escritura sigue
validándose en Frappe. `get_membership_summary` añade
`suggested_renewal_start`, sugerencia que el controlador revalida al contratar.

Angular usa `frappe.client` para leer/guardar socios, planes/promociones y
editar/confirmar borradores; conserva los hooks de autorización por negocio/sede.
Contratación, crédito, recibos y asistencia usan sus casos de uso específicos.
La caja conserva el adaptador GYM hacia Restaurante. Los reportes consumen
`list_attendance` paginado y `GYM Membership Overview` para los saldos.

### Caja y configuración para Angular 0.3.0

RPC autenticados en `gym_management.api.cash`:

- `withdraw_cash(business, branch, cash_opening, amount, reason, request_key, user?)`:
  requiere administración de caja; delega al servicio Restaurante, que bloquea la
  apertura y conserva el retiro por clave de reintento. Mismos datos devuelven el
  mismo retiro, incluso después del cierre; datos distintos con esa clave fallan.
- `cash_history(business, branch, from_date, to_date, user?, page=1)`: períodos de
  hasta 366 días; 50 registros por página y `has_next`. El SQL filtra negocio,
  establecimiento de la sucursal y cajero antes de paginar.
- `cash_detail(business, branch, cash_opening, user?)`: apertura, cierre compartido
  y hasta 500 retiros. Permite consultar terminales inactivos y personal histórico;
  conserva los permisos vigentes del administrador que consulta.

`gym_management.api.configuration.get_context(business)` devuelve sucursales,
asignaciones, personal/roles Core, terminales, establecimientos y puntos del
negocio autorizado. `save_configuration(business, kind, payload)` admite `branch`,
`assignment`, `staff` y `terminal`, con listas explícitas de campos. Exige
`gym.branches.manage` y `gym.users.manage`. `staff` vincula usuarios existentes;
Core valida roles, pertenencia y permisos. `terminal` exige sucursal, punto de
emisión correspondiente y personal con acceso/cobro en esa sede. No se puede
mover un terminal desde otra sede ni desactivarlo con una caja abierta.

El contexto Angular incorpora `gym.branches.manage`, `gym.users.manage` y
`billing.read/create/manage`; no cambia la matriz de roles Core. La pantalla fiscal
consume las APIs existentes de GYM/Lite, incluyendo aplicaciones y reversos,
confirmación de emisión y consulta posterior. No implementa correcciones fiscales.

### Identificación opcional del socio

`get_member_customer_context(membership)` y `save_member_customer(membership,
payload)` en `api/invoicing.py` conectan el perfil con un cliente Lite del negocio.
La identificación sigue siendo opcional al guardar socios; el segundo RPC exige
identificación y nombre fiscal, edición del perfil y permisos de clientes. Solo
admite nombre, tipo/número, correo, teléfono y dirección. Reutiliza clientes sin
sobrescribirlos y no altera una solicitud fiscal existente. Ver
[SOCIOS_Y_CLIENTES_FISCALES.md](SOCIOS_Y_CLIENTES_FISCALES.md).

### Contexto de acceso y estado del contrato

`record_attendance` conserva `name`, `result`, `reason`, `membership` y
`recorded_at`, y añade datos de solo lectura para recepción: `member_name` y
`photo` del socio y, cuando hay contrato, `plan_name` y `end_date`. `outstanding`
(saldo de `payment_summary`) solo se incluye con `gym.payments.read` en el negocio;
sin ese permiso la clave no aparece. Estos datos se leen al responder: un reintento
con la misma clave devuelve la misma asistencia con el plan, fin y saldo vigentes.
No cambian la evaluación ni lo grabado.

`get_membership_summary` añade `state` (`cancelled`, `draft`, `frozen`, `expired`,
`upcoming`, `expiring`, `active`), calculado por `operations.membership_state` con
la misma precedencia y horizonte de 7 días que `MEMBERSHIP_STATE` de
`list_memberships`. Ambas definiciones deben cambiar juntas.
