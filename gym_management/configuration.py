"""Operational configuration; Core remains the owner of staff and POS terminals."""

import json

import frappe
from facturada_core.api.business import get_available_business_roles, list_business_users, save_business_user
from facturada_core.api.pos_terminal import list_pos_terminals, save_pos_terminal
from frappe import _

from gym_management.permissions import require_access, require_branch


def authorize(business):
	require_access(business, "gym.branches.manage")
	require_access(business, "gym.users.manage")


def context(business):
	authorize(business)
	return {
		"branches": frappe.get_all(
			"GYM Branch",
			filters={"business": business},
			fields=[
				"name",
				"business",
				"branch_code",
				"branch_name",
				"address",
				"establishment",
				"status",
				"modified",
			],
			order_by="branch_name asc",
		),
		"assignments": frappe.get_all(
			"GYM Branch User",
			filters={"business": business},
			fields=[
				"name",
				"branch",
				"user",
				"status",
				"modified",
			],
		),
		"users": list_business_users(business)["data"],
		"roles": get_available_business_roles(business)["data"],
		"terminals": list_pos_terminals(business, status=None)["data"],
		"establishments": frappe.get_all(
			"FacturADA Establishment",
			filters={"business": business},
			fields=[
				"name",
				"establishment_name",
				"status",
			],
		),
		"points": frappe.get_all(
			"FacturADA Emission Point",
			filters={"business": business},
			fields=[
				"name",
				"establishment",
				"emission_point_name",
				"status",
			],
		),
	}


def save(business, kind, payload):
	authorize(business)
	data = json.loads(payload) if isinstance(payload, str) else payload
	allowed = {
		"branch": {"name", "modified", "branch_code", "branch_name", "address", "establishment", "status"},
		"assignment": {"name", "modified", "branch", "user", "status"},
		"staff": {"name", "user", "business_role", "status"},
		"terminal": {"name", "terminal_name", "branch", "emission_point", "status", "users"},
	}
	if kind not in allowed or not isinstance(data, dict) or set(data) - allowed[kind]:
		frappe.throw(_("Configuración no permitida."))
	data = dict(data)
	if kind == "staff":
		return save_business_user({**data, "business": business})["data"]
	if kind == "terminal":
		branch = data.pop("branch", None)
		require_branch(business, branch)
		# require_branch authorizes; read the existing location without trusting payload.
		establishment = frappe.db.get_value("GYM Branch", branch, "establishment")
		if not establishment:
			frappe.throw(_("Vincule primero un establecimiento a la sucursal."))
		if data.get("name"):
			old = frappe.get_doc("FacturADA POS Terminal", data["name"])
			if old.business != business or old.establishment != establishment:
				frappe.throw(_("El terminal no pertenece a esta sucursal."), frappe.PermissionError)
			if (
				old.status == "Activo"
				and data.get("status") == "Inactivo"
				and frappe.db.exists(
					"FacturADA Restaurant Cash Opening",
					{"business": business, "pos_terminal": old.name, "status": "Abierta"},
				)
			):
				frappe.throw(_("Cierre las cajas antes de desactivar el terminal."))
		users = data.get("users", [])
		if not isinstance(users, list) or any(not isinstance(user, str) for user in users):
			frappe.throw(_("Seleccione los usuarios del terminal."))
		for user in users:
			require_access(business, "gym.payments.record", user=user)
			require_branch(business, branch, user=user)
		return save_pos_terminal(
			{
				**data,
				"business": business,
				"establishment": establishment,
				"users": [{"user": user} for user in users],
			}
		)["data"]
	doctype = "GYM Branch" if kind == "branch" else "GYM Branch User"
	doc = frappe.get_doc(doctype, data["name"]) if data.get("name") else frappe.new_doc(doctype)
	if not doc.is_new() and doc.business != business:
		frappe.throw(_("El registro no pertenece al negocio."), frappe.PermissionError)
	for key, value in data.items():
		if key != "name":
			doc.set(key, value)
	doc.business = business
	doc.save()
	return {"name": doc.name}
