/* global gym */
/* Static explanation of how the business works. No data is read or written here. */
frappe.pages["gym-guide"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Cómo funciona el gimnasio"),
		single_column: true,
	});
	const body = document.createElement("div");
	body.className = "p-4";
	page.body.append(body);
	const section = (title, intro) => {
		gym.desk.text(body, "h4", title, "mt-4");
		if (intro) gym.desk.text(body, "p", intro, "text-muted");
		const grid = document.createElement("div");
		grid.className = "row";
		body.append(grid);
		return grid;
	};
	const card = (grid, heading, text, action) => {
		const col = document.createElement("div");
		col.className = "col-sm-6 col-lg-4 mb-3";
		const box = document.createElement("div");
		box.className = "border rounded p-3 h-100";
		col.append(box);
		grid.append(col);
		gym.desk.text(box, "strong", heading, "d-block mb-1");
		gym.desk.text(box, "p", text, "mb-2");
		if (action) gym.desk.button(box, action[0], () => frappe.set_route(...action[1]));
	};
	gym.desk.text(
		body,
		"p",
		__(
			"Un día normal en el gimnasio sigue siempre el mismo camino. Cada paso tiene su pantalla; los importes, fechas y permisos los calcula el sistema, no hay que calcularlos a mano."
		)
	);

	const steps = section(
		__("La jornada, paso a paso"),
		__("Recepción trabaja de arriba hacia abajo. Los pasos 1 y 6 los hace el administrador.")
	);
	card(
		steps,
		__("1. Abrir caja"),
		__("Antes de cobrar en efectivo: terminal y fondo inicial, aunque sea cero."),
		[__("Ir a Caja"), ["gym-cash"]]
	);
	card(
		steps,
		__("2. Registrar al socio"),
		__("Nombre y código propio. La cédula o RUC es opcional."),
		[__("Ir a Socios"), ["List", "GYM Member"]]
	);
	card(
		steps,
		__("3. Contratar la membresía"),
		__(
			"Elija el plan y revise fechas y promoción. Al confirmar, el sistema fija importes y vigencia."
		),
		[__("Ir a Membresías"), ["List", "GYM Membership"]]
	);
	card(
		steps,
		__("4. Cobrar"),
		__(
			"Pago completo o abonos, según el plan. Efectivo, transferencia o tarjeta (con referencia)."
		)
	);
	card(
		steps,
		__("5. Registrar ingresos"),
		__("El socio da su código; el sistema responde Permitido o Denegado y por qué."),
		[__("Ir a Control de acceso"), ["gym-access"]]
	);
	card(
		steps,
		__("6. Cerrar caja"),
		__("Cuente el efectivo (con el fondo). El sistema calcula la diferencia."),
		[__("Ir a Caja"), ["gym-cash"]]
	);

	const concepts = section(
		__("Qué significa cada cosa"),
		__("Los nombres que verá en pantallas e informes.")
	);
	card(
		concepts,
		__("Negocio"),
		__("El gimnasio como cliente del sistema: sus socios, planes y usuarios son solo suyos.")
	);
	card(
		concepts,
		__("Sucursal"),
		__("Un local físico del negocio. El personal trabaja en las sucursales que se le asignan.")
	);
	card(
		concepts,
		__("Plan"),
		__("Lo que se vende: duración, precio y a qué sucursales da acceso.")
	);
	card(
		concepts,
		__("Membresía"),
		__(
			"El contrato de un socio con un plan. Guarda las condiciones de ese día aunque el plan cambie después."
		)
	);
	card(
		concepts,
		__("Cobro"),
		__("Un pago recibido por una membresía. Un cobro no es una factura.")
	);
	card(
		concepts,
		__("Factura"),
		__("Es opcional: se pide solo si el socio la necesita. Nunca hace falta para contratar.")
	);

	const roles = section(
		__("Quién hace qué"),
		__("Cada persona ve solo lo que su cargo permite; el sistema lo comprueba en el servidor.")
	);
	card(
		roles,
		__("Recepción"),
		__("Socios, membresías, cobros, acceso y su propia caja. No abre ni cierra cajas ajenas.")
	);
	card(
		roles,
		__("Gerente o dueño"),
		__(
			"Además: cajas del equipo, congelar membresías, reportes, productos y configuración del negocio."
		)
	);
	card(
		roles,
		__("Administrador técnico"),
		__("Crea negocios y cuentas, licencias y la configuración tributaria avanzada."),
		[__("Configuración de GYM"), ["gym-setup"]]
	);

	gym.desk.text(
		body,
		"p",
		__(
			"¿Algo no cuadra? Revise primero que el negocio y la sucursal elegidos arriba sean los correctos; casi todos los avisos dependen de eso."
		),
		"text-muted mt-4"
	);
};
