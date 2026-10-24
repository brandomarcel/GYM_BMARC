"""Member-to-fiscal-customer adapter; never mutates an existing Lite customer."""

import json

import frappe
from facturada_core.api.business import has_business_permission
from frappe import _
from frappe.utils import cstr

from gym_management.billing.service import authorized_membership
from gym_management.gym_bmarc.doctype.gym_member.gym_member import _fiscal_link, validate_identity
from gym_management.permissions import check_document, require_access

FIELDS = ("customer_name", "identification_type", "identification_number", "email", "phone", "address")


def member_for(membership, write=False, lock=False):
	contract = authorized_membership(membership)
	member = frappe.get_doc("GYM Member", contract.member, for_update=lock)
	check_document(member, "write" if write else "read")
	return contract, member


def context(membership):
	contract, member = member_for(membership)
	return {
		"member_name": member.full_name,
		"can_save": has_business_permission(contract.business, "customers.manage")
		and has_business_permission(contract.business, "gym.members.manage"),
		"defaults": {
			"customer_name": member.full_name,
			"identification_type": member.identification_type or "Cedula",
			"identification_number": member.identification_number or "",
			"email": member.email or "",
			"phone": member.phone or "",
			"address": member.billing_address or "",
		},
	}


def save_customer(membership, payload):
	from facturada_lite.api.master_data import create_customer, serialize_customer

	data = json.loads(payload) if isinstance(payload, str) else payload
	if not isinstance(data, dict) or set(data) - set(FIELDS):
		frappe.throw(_("Los datos del cliente fiscal contienen campos no permitidos."))
	contract, member = member_for(membership, write=True, lock=True)
	require_access(contract.business, "customers.manage")
	require_access(contract.business, "customers.read")
	if frappe.db.get_value("GYM Billing Request", {"membership": contract.name}, "name", for_update=True):
		frappe.throw(_("La membresía ya tiene un borrador fiscal. Abra el comprobante existente."))
	values = {key: cstr(data.get(key)).strip() for key in FIELDS}
	values["identification_number"] = values["identification_number"].upper()
	if not values["customer_name"] or not values["identification_number"]:
		frappe.throw(_("Complete el nombre fiscal y la identificación para facturar a nombre del socio."))
	validate_identity(values["identification_type"], values["identification_number"])
	# Serialize customer lookup/create across members of this business. Lite also
	# owns the unique business/identification database constraint.
	frappe.db.get_value("FacturADA Business", contract.business, "name", for_update=True)
	existing = frappe.db.get_value(
		"FacturADA Lite Customer",
		{
			"business": contract.business,
			"identification_number": values["identification_number"],
		},
		"name",
		for_update=True,
	)
	if existing:
		customer = frappe.get_doc("FacturADA Lite Customer", existing, for_update=True)
		if customer.status != "Activo" or customer.identification_type != values["identification_type"]:
			frappe.throw(
				_(
					"El cliente fiscal existente está inactivo o tiene otro tipo de identificación. Revíselo en Frappe."
				)
			)
		result = serialize_customer(customer)
	else:
		result = create_customer({**values, "business": contract.business})["data"]
	member.identification_type = values["identification_type"]
	member.identification_number = values["identification_number"]
	member.billing_address = values["address"]
	member.email = values["email"]
	member.phone = values["phone"]
	member.fiscal_customer = result["name"]
	token = _fiscal_link.set((member.name, member.fiscal_customer))
	try:
		member.save()
	finally:
		_fiscal_link.reset(token)
	return {"customer": {key: result.get(key) for key in ("name", *FIELDS)}, "reused": bool(existing)}
