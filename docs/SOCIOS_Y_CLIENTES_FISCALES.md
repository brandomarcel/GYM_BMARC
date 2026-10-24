# Socios e identificación para facturar

El socio puede registrarse sin cédula. La identificación se completa cuando se
necesita facturar a su nombre; también se puede elegir otro cliente como pagador.

## En Angular

1. **Socios → Nuevo socio**: completar código, nombres y apellidos. Contacto y
   datos fiscales son opcionales para guardar el registro.
2. Abrir **Datos para facturación · opcionales** para indicar cédula, RUC o
   pasaporte y dirección. Estos campos también están disponibles al editar.
   La búsqueda de socios admite nombre, código o identificación.
3. En una membresía confirmada, entrar en **Facturar membresía** y elegir:
   - **Usar datos del socio**: Frappe recupera su nombre, identificación y contacto.
     Completar lo que falte y pulsar **Guardar datos y usar para facturar**.
   - **Otra persona o empresa**: buscar y elegir al pagador en **Cliente fiscal**.
     Esto no modifica el perfil del socio. El cliente debe existir en Lite.
4. Revisar el resumen del cliente seleccionado antes de continuar con servicio,
   terminal, impuestos y vista previa del comprobante.

Guardar los datos del socio no emite una factura ni registra otro cobro. Si el
cliente fiscal ya existe en el negocio, se reutiliza sin sobrescribir su nombre,
correo o dirección; el resumen muestra sus datos actuales. Las diferencias se
corrigen desde la administración de clientes de Lite. Las cuentas con permisos
para contratar socios no adquieren por ello permisos para crear clientes fiscales.

## Backend y migración

`GYM Member` incorpora `identification_type`, `identification_number`,
`billing_address` y `fiscal_customer`. Los tres primeros se editan en el perfil;
la referencia fiscal solo se establece mediante el caso de uso autorizado. Al
cambiar la identificación se desvincula la referencia anterior, sin modificar el
cliente Lite ni los comprobantes históricos.

La validación de formato admite cédula de 10 dígitos, RUC de 13 y pasaporte de
3 a 20 caracteres alfanuméricos/guiones. No sustituye una consulta al registro
tributario ni certifica la identidad. La identificación es única por negocio y
tipo cuando está informada; los campos vacíos se normalizan a NULL para permitir
múltiples socios sin identificación. Los perfiles de otros negocios no se mezclan.

`billing/customers.py` autoriza contrato y perfil, bloquea el socio y serializa la
búsqueda/creación de cliente del negocio. Reutiliza `master_data.create_customer`
de Lite con sus permisos. El RPC guarda la operación con savepoint y rollback;
los reintentos reutilizan el cliente existente por identificación. No cambia un
borrador fiscal que ya existe ni crea recibos o emisiones. Un ContextVar interno
protege el vínculo fiscal frente a valores/flags enviados por CRUD genérico.

RPC en `gym_management.api.invoicing`:

- `get_member_customer_context(membership)` devuelve datos sugeridos y permiso de
  preparación; exige acceso a membresía y perfil además de `billing.create`.
- `save_member_customer(membership, payload)` admite únicamente nombre fiscal,
  tipo/número, correo, teléfono y dirección. Exige permisos de edición del socio
  y `customers.manage/read` del negocio. Devuelve el cliente seleccionado y si
  fue reutilizado; no modifica clientes existentes.

Las instalaciones nuevas obtienen el índice desde `install.setup`. Para
actualizaciones, `patches.add_member_identity` sincroniza solo el DocType afectado
y su índice; está registrado en `patches.txt` y puede repetirse sin duplicar datos.
El piloto local `gym_bmarc` fue respaldado antes de aplicar esta actualización
específica, sin sincronizar las otras apps. Las pruebas se ejecutan en
`gym_stage2_test.localhost`; no se crean socios sintéticos en el piloto.

## Validación

Regresión: 135 pruebas backend aprobadas en el sitio aislado, 22 unitarias
Angular y 7 Playwright con APIs simuladas. Los casos nuevos cubren campos vacíos,
formato, duplicados por negocio, permisos, reversión de fallos y protección del
vínculo fiscal. Build, Ruff y formato aprobados.

Recorrido Chromium contra Frappe real: editar identificación/contacto del socio,
recuperarlos al facturar, preparar y reutilizar el mismo cliente, cambiar a otro
pagador y crear un borrador vinculado. También se comprobó móvil sin desbordamiento
ni errores JavaScript. No hubo emisión SRI ni cobros. Las fixtures sintéticas se
retiraron al terminar; el piloto solo recibió la actualización de esquema respaldada.
