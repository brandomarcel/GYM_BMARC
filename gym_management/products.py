"""Product catalog and stock for the gym POS, over FacturADA Lite items and stock movements.

Prices, taxes and stock arithmetic stay in Lite; this adapter authorizes the operator,
restricts fields and scopes every call to a business and an active branch.
"""

import frappe
from facturada_core.api.license import enforce_feature
from facturada_lite.api.inventory import MOVEMENT_DOCTYPE, serialize_movement
from frappe import _
from frappe.utils import cint, cstr, flt

from gym_management.cash import terminals_for
from gym_management.permissions import require_access, require_branch

ITEM = "FacturADA Lite Item"
FIELDS = [
	"name",
	"item_code",
	"barcode",
	"item_name",
	"unit",
	"standard_rate",
	"tax_rate",
	"track_stock",
	"minimum_stock",
	"current_stock",
	"status",
	"item_type",
]
ITEM_TYPES = ("Producto", "Servicio")
EDITABLE = (
	"item_code",
	"barcode",
	"item_name",
	"unit",
	"standard_rate",
	"tax_rate",
	"track_stock",
	"minimum_stock",
	"status",
)
MOVEMENTS = ("Entrada", "Salida", "Ajuste")


def authorize(business, branch, permission):
	require_access(business, permission)
	enforce_feature("billing", business=business)
	enforce_feature("pos", business=business)
	require_branch(business, branch)


def _item(business, name, for_update=False):
	doc = frappe.get_doc(ITEM, name, for_update=for_update)
	if doc.business != business or doc.item_type not in ITEM_TYPES:
		frappe.throw(_("El producto no pertenece a este negocio."), frappe.PermissionError)
	return doc


def list_products(business, branch, search="", status="", page=1):
	authorize(business, branch, "products.read")
	text, page = cstr(search).strip(), max(cint(page), 1)
	if status not in ("", "Activo", "Inactivo"):
		frappe.throw(_("Estado no válido."))
	rows = frappe.get_all(
		ITEM,
		filters={"business": business, "item_type": ["in", ITEM_TYPES], **({"status": status} if status else {})},
		or_filters=(
			{"item_name": ["like", f"%{text}%"], "item_code": ["like", f"%{text}%"], "barcode": text}
			if text
			else None
		),
		fields=FIELDS,
		order_by="item_name asc",
		limit_start=(page - 1) * 50,
		limit_page_length=51,
	)
	return {"data": rows[:50], "has_next": len(rows) > 50}


def save_product(business, branch, payload, name=None):
	"""Create or edit a product. Stock only changes through stock movements."""
	authorize(business, branch, "products.manage")
	data = frappe.parse_json(payload)
	if not isinstance(data, dict):
		frappe.throw(_("Datos de producto no válidos."))
	values = {key: data.get(key) for key in EDITABLE if key in data}
	if "item_code" in values:
		values["item_code"] = cstr(values["item_code"]).strip().upper()
	for key in ("standard_rate", "tax_rate", "minimum_stock"):
		if key in values and flt(values[key]) < 0:
			frappe.throw(_("Los importes y el stock mínimo no pueden ser negativos."))
	frappe.db.get_value("FacturADA Business", business, "name", for_update=True)
	if name:
		doc = _item(business, name, for_update=True)
		if "track_stock" in values and not cint(values["track_stock"]) and cint(doc.track_stock):
			if flt(doc.current_stock):
				frappe.throw(_("Deja el stock en cero antes de dejar de controlarlo."))
		doc.update(values)
		doc.save(ignore_permissions=True)
	else:
		if not cstr(values.get("item_code")).strip() or not cstr(values.get("item_name")).strip():
			frappe.throw(_("Indique el código y el nombre del producto."))
		item_type = cstr(data.get("item_type") or "Producto")
		if item_type not in ITEM_TYPES:
			frappe.throw(_("Tipo no válido."))
		if item_type == "Servicio":
			values["track_stock"] = 0  # a service (day pass, session) has no stock
		doc = frappe.get_doc(
			{"doctype": ITEM, "business": business, "item_type": item_type, "current_stock": 0, **values}
		)
		doc.insert(ignore_permissions=True)
	return {key: doc.get(key) for key in FIELDS}


def adjust_stock(business, branch, item, movement_type, quantity, notes, pos_terminal=None):
	authorize(business, branch, "inventory.manage")
	enforce_feature("inventory", business=business)
	if movement_type not in MOVEMENTS:
		frappe.throw(_("Tipo de movimiento no válido."))
	notes = cstr(notes).strip()
	if not notes or len(notes) > 500:
		frappe.throw(_("Indique el motivo del movimiento."))
	quantity = flt(quantity)
	if quantity < 0 or (movement_type != "Ajuste" and quantity <= 0):
		frappe.throw(_("Indique una cantidad válida."))
	terminals = [row["name"] for row in terminals_for(business, branch, frappe.session.user)]
	if pos_terminal and pos_terminal not in terminals:
		frappe.throw(_("Seleccione un terminal asignado a esta sucursal."), frappe.PermissionError)
	pos_terminal = pos_terminal or (terminals[0] if len(terminals) == 1 else None)
	product = _item(business, item, for_update=True)
	if not cint(product.track_stock):
		frappe.throw(_("Activa el control de stock del producto antes de registrar movimientos."))
	from facturada_core.api.warehouse import resolve_inventory_warehouse

	movement = frappe.get_doc(
		{
			"doctype": MOVEMENT_DOCTYPE,
			"business": business,
			"warehouse": resolve_inventory_warehouse(business, pos_terminal=pos_terminal),
			"item": product.name,
			"movement_type": movement_type,
			**({"target_stock": quantity} if movement_type == "Ajuste" else {"quantity": quantity}),
			"notes": notes,
		}
	)
	movement.insert(ignore_permissions=True)
	movement.submit()
	product.reload()
	return {"product": {key: product.get(key) for key in FIELDS}, "movement": serialize_movement(movement)}


def list_movements(business, branch, item, limit=20):
	authorize(business, branch, "inventory.read")
	enforce_feature("inventory", business=business)
	_item(business, item)
	return frappe.get_all(
		MOVEMENT_DOCTYPE,
		filters={"business": business, "item": item, "docstatus": 1},
		fields=[
			"name",
			"movement_type",
			"quantity",
			"previous_stock",
			"resulting_stock",
			"posting_date",
			"notes",
			"creation as created_at",
		],
		order_by="creation desc",
		limit_page_length=min(max(cint(limit), 1), 50),
	)
