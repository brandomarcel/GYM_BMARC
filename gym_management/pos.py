"""Product sales (POS) for gyms whose license enables the ``pos`` feature.

Money, taxes and stock stay in FacturADA Lite: this adapter only authorizes the
GYM operator/branch and reuses Lite's note controller and stock helpers.
"""

import frappe
from facturada_core.api.license import enforce_feature
from facturada_core.api.pos_terminal import resolve_pos_terminal_for_invoice
from facturada_lite.api.payment import SRI_PAYMENT_NAMES
from facturada_lite.api.pos_sale import (
	NOTE_DOCTYPE,
	_apply_note_data,
	cancel_note_stock_movements,
	create_note_stock_movements,
	invoice_pos_sale_note,
	serialize_pos_sale_note,
)
from frappe import _
from frappe.utils import cint, cstr, flt, getdate

from gym_management.cash import get_cash_context, terminals_for
from gym_management.permissions import require_access, require_branch

REQUEST_KEY_FIELD = "gym_request_key"
PAYMENT_CODES = ("01", "19", "16", "20")
ITEM_FIELDS = [
	"name",
	"item_code",
	"barcode",
	"item_name",
	"unit",
	"standard_rate",
	"tax_rate",
	"track_stock",
	"current_stock",
	"item_type",
]


def authorize(business, branch, permission="gym.pos.sell"):
	require_access(business, permission)
	enforce_feature("billing", business=business)
	enforce_feature("pos", business=business)
	require_branch(business, branch)


def _credit_state(invoice):
	"""Lite's summary of the credit notes issued against an invoice."""
	from facturada_lite.api.invoice_credit_summary import credit_summaries

	original = frappe.get_doc("FacturADA Lite Invoice", invoice)
	summary = credit_summaries([original]).get(invoice) or {"state": "NONE", "documents": []}
	return {
		"state": summary["state"],
		"documents": [
			{"name": row["name"], "status": row["status"], "document_number": row.get("document_number")}
			for row in summary["documents"]
		],
	}


def sale_view(doc):
	"""Sale plus the fiscal state of its invoice, so the UI never guesses it."""
	view = serialize_pos_sale_note(doc)
	invoice = _invoice_for(doc)
	view["credit_note"] = _credit_state(invoice) if invoice else None
	view["invoice"] = (
		frappe.db.get_value(
			"FacturADA Lite Invoice", invoice, ["name", "status", "document_number"], as_dict=True
		)
		if invoice
		else None
	)
	return view


def _invoice_for(doc):
	"""A note's invoice, also when an interrupted attempt created it without linking the note."""
	return doc.lite_invoice or frappe.db.get_value(
		"FacturADA Lite Invoice",
		{"business": doc.business, "source_doctype": NOTE_DOCTYPE, "source_name": doc.name, "docstatus": ["!=", 2]},
		"name",
	)


def sale_in_branch(business, branch, name, lock=False):
	doc = frappe.get_doc(NOTE_DOCTYPE, name, for_update=lock)
	if doc.business != business or doc.establishment != frappe.db.get_value(
		"GYM Branch", branch, "establishment"
	):
		frappe.throw(_("La venta no pertenece a esta sucursal."), frappe.PermissionError)
	return doc


def cash_open_terminal(business, branch):
	"""Terminal of the operator's open cash in this branch, if any."""
	opening = get_cash_context(business, branch)["opening"]
	return opening["pos_terminal"] if opening else None


def settle_change(doc):
	"""Store what was charged, not what was handed over, so cash expected in the till is right.

	The shared cash engine adds payment rows as they are. Only cash can give change.
	"""
	excess = flt(doc.paid_amount) - flt(doc.total)
	if excess <= 0:
		return 0
	cash_rows = [row for row in doc.payments if row.payment_code == "01"]
	if excess > flt(sum(flt(row.amount) for row in cash_rows)) + 0.001:
		frappe.throw(_("Solo el efectivo puede dar cambio: el importe cobrado supera el total."))
	remaining = excess
	for row in reversed(cash_rows):
		cut = min(flt(row.amount), remaining)
		row.amount = flt(row.amount) - cut
		remaining = flt(remaining - cut, 2)
	doc.payments = [row for row in doc.payments if flt(row.amount) > 0]
	return excess


def get_pos_context(business, branch):
	authorize(business, branch)
	return {
		"cash_terminal": cash_open_terminal(business, branch),
		"terminals": terminals_for(business, branch, frappe.session.user),
		"payment_methods": [{"code": code, "name": SRI_PAYMENT_NAMES[code]} for code in PAYMENT_CODES],
	}


def search_products(business, branch, search="", limit=20):
	authorize(business, branch)
	text = cstr(search).strip()
	filters = {"business": business, "status": "Activo", "item_type": ["in", ["Producto", "Servicio"]]}
	or_filters = (
		{"item_name": ["like", f"%{text}%"], "item_code": ["like", f"%{text}%"], "barcode": text}
		if text
		else None
	)
	return frappe.get_all(
		"FacturADA Lite Item",
		filters=filters,
		or_filters=or_filters,
		fields=ITEM_FIELDS,
		order_by="item_name asc",
		limit_page_length=min(max(cint(limit) or 20, 1), 50),
	)


def _existing_sale(business, request_key):
	name = frappe.db.get_value(NOTE_DOCTYPE, {"business": business, REQUEST_KEY_FIELD: request_key})
	return frappe.get_doc(NOTE_DOCTYPE, name) if name else None


def create_sale(business, branch, pos_terminal, items, payments, request_key, customer=None, notes=None):
	"""Create and collect one sale atomically. The same request key never creates a second sale."""
	authorize(business, branch)
	request_key = cstr(request_key).strip()
	if not 16 <= len(request_key) <= 64:
		frappe.throw(_("Falta la clave del intento de venta."))
	# Serialize concurrent retries of the same attempt.
	frappe.db.get_value("FacturADA Business", business, "name", for_update=True)
	if (existing := _existing_sale(business, request_key)) is not None:
		return sale_view(existing)
	if pos_terminal not in {row["name"] for row in terminals_for(business, branch, frappe.session.user)}:
		frappe.throw(_("Seleccione un terminal asignado a esta sucursal."), frappe.PermissionError)
	items, payments = frappe.parse_json(items), frappe.parse_json(payments)
	if not isinstance(items, list) or not items or not isinstance(payments, list) or not payments:
		frappe.throw(_("Agregue productos y al menos una forma de cobro."))
	if len(payments) > len(PAYMENT_CODES):
		frappe.throw(_("Demasiadas formas de cobro."))
	for row in payments:
		if cstr(row.get("payment_code")) not in PAYMENT_CODES:
			frappe.throw(_("Forma de cobro no válida."))
	if any(cstr(row.get("payment_code")) == "01" for row in payments) and cash_open_terminal(
		business, branch
	) != pos_terminal:
		frappe.throw(_("Para cobrar en efectivo necesitas una caja abierta a tu nombre en este terminal."))
	terminal = resolve_pos_terminal_for_invoice(business, pos_terminal=pos_terminal)
	doc = frappe.new_doc(NOTE_DOCTYPE)
	doc.business = business
	doc.pos_terminal = terminal.name
	doc.establishment, doc.emission_point, doc.warehouse = (
		terminal.establishment,
		terminal.emission_point,
		terminal.warehouse,
	)
	doc.status = "Cobrada"
	doc.set(REQUEST_KEY_FIELD, request_key)
	# Prices, taxes and discounts come from the Lite item; the client only sends product and quantity.
	_apply_note_data(
		doc,
		{
			"customer": customer or None,
			"notes": notes,
			"items": [{"item": cstr(r.get("item")), "qty": r.get("qty")} for r in items],
			"payments": [
				{"payment_code": r.get("payment_code"), "amount": r.get("amount"), "reference": r.get("reference")}
				for r in payments
			],
		},
		allow_terminal_change=False,
	)
	doc.insert(ignore_permissions=True)
	change = settle_change(doc)
	if change:
		doc.save(ignore_permissions=True)
	create_note_stock_movements(doc)
	view = sale_view(doc)
	view["change_amount"] = change
	return view


def list_sales(business, branch, from_date, to_date, page=1):
	authorize(business, branch)
	start, end = getdate(from_date), getdate(to_date)
	if start > end or (end - start).days > 92:
		frappe.throw(_("Seleccione un período de hasta 93 días."))
	establishment = frappe.db.get_value("GYM Branch", branch, "establishment")
	if not establishment:
		return {"data": [], "has_next": False}
	page = max(cint(page), 1)
	names = frappe.get_all(
		NOTE_DOCTYPE,
		filters={
			"business": business,
			"establishment": establishment,
			"posting_date": ["between", [start, end]],
		},
		pluck="name",
		order_by="posting_date desc, creation desc",
		limit_start=(page - 1) * 50,
		limit_page_length=51,
	)
	return {
		"data": [sale_view(frappe.get_doc(NOTE_DOCTYPE, n)) for n in names[:50]],
		"has_next": len(names) > 50,
	}


def cancel_sale(business, branch, name):
	authorize(business, branch, "gym.payments.cancel")
	doc = sale_in_branch(business, branch, name)
	if _invoice_for(doc):
		frappe.throw(_("La venta tiene factura electrónica; use una nota de crédito."))
	if doc.status != "Anulada":
		cancel_note_stock_movements(doc)
		doc.status = "Anulada"
		doc.save(ignore_permissions=True)
	return sale_view(doc)


def search_customers(business, branch, search):
	from facturada_lite.api.search import search_customers as lite_search

	authorize(business, branch, "billing.create")
	require_access(business, "customers.read")
	return lite_search(search, business)["data"]


def invoice_sale(business, branch, name, customer):
	"""Issue the electronic invoice of a collected sale. A retry links the existing invoice, never re-sends."""
	authorize(business, branch, "billing.create")
	require_access(business, "customers.read")
	# Serialize concurrent attempts on the same business before looking for an invoice.
	frappe.db.get_value("FacturADA Business", business, "name", for_update=True)
	doc = sale_in_branch(business, branch, name, lock=True)
	if doc.status != "Cobrada" and not doc.lite_invoice:
		frappe.throw(_("Solo se factura una venta cobrada y no anulada."))
	if not _invoice_for(doc):
		if not customer:
			frappe.throw(_("Seleccione el cliente de la factura."))
		doc.customer = customer
		doc.save(ignore_permissions=True)
	invoice_pos_sale_note(doc.name, business)
	doc.reload()
	return sale_view(doc)


def query_sale_invoice(business, branch, name):
	"""Ask the provider for the state of the sale's invoice (the only action after an unknown result)."""
	from facturada_lite.api.invoice import refresh_emission_status

	authorize(business, branch, "billing.manage")
	doc = sale_in_branch(business, branch, name, lock=True)
	invoice = _invoice_for(doc)
	if not invoice:
		frappe.throw(_("Esta venta no tiene una factura en proceso."))
	refresh_emission_status(invoice)
	if not doc.lite_invoice:
		doc.db_set({"lite_invoice": invoice, "status": "Facturada"})
		doc.reload()
	return sale_view(doc)


def create_customer(business, branch, payload):
	"""Create (or reuse) the fiscal customer without leaving the sale."""
	from facturada_lite.api.master_data import create_customer as lite_create, serialize_customer

	authorize(business, branch, "billing.create")
	require_access(business, "customers.manage")
	data = frappe.parse_json(payload)
	if not isinstance(data, dict):
		frappe.throw(_("Datos de cliente no válidos."))
	values = {
		key: cstr(data.get(key)).strip()
		for key in ("customer_name", "identification_type", "identification_number", "email", "phone", "address")
	}
	if not values["customer_name"] or not values["identification_number"]:
		frappe.throw(_("Indique el nombre y la identificación del cliente."))
	frappe.db.get_value("FacturADA Business", business, "name", for_update=True)
	existing = frappe.db.get_value(
		"FacturADA Lite Customer",
		{"business": business, "identification_number": values["identification_number"].upper()},
	)
	if existing:
		return serialize_customer(frappe.get_doc("FacturADA Lite Customer", existing))
	return lite_create({"business": business, **values})["data"]


def credit_note_sale(business, branch, name, reason):
	"""Return a whole invoiced sale with a credit note. One attempt; afterwards only a status query."""
	from facturada_lite.api.invoice import create_credit_note_from_invoice

	authorize(business, branch, "billing.manage")
	reason = cstr(reason).strip()
	if not reason or len(reason) > 300:
		frappe.throw(_("Indique el motivo de la devolución (hasta 300 caracteres)."))
	frappe.db.get_value("FacturADA Business", business, "name", for_update=True)
	doc = sale_in_branch(business, branch, name, lock=True)
	invoice = _invoice_for(doc)
	if not invoice:
		frappe.throw(_("La venta no tiene factura electrónica: anúlala en lugar de devolverla."))
	if _credit_state(invoice)["state"] != "NONE":
		frappe.throw(_("La factura ya tiene una nota de crédito. Consulta su estado."))
	create_credit_note_from_invoice(invoice, reason)
	return sale_view(doc)


def query_sale_credit_note(business, branch, name):
	from facturada_lite.api.invoice import refresh_emission_status

	authorize(business, branch, "billing.manage")
	doc = sale_in_branch(business, branch, name, lock=True)
	invoice = _invoice_for(doc)
	documents = _credit_state(invoice)["documents"] if invoice else []
	if not documents:
		frappe.throw(_("Esta venta no tiene una nota de crédito en proceso."))
	for row in documents:
		refresh_emission_status(row["name"])
	return sale_view(doc)
