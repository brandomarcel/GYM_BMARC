"""Scoped Desk adapter. Restaurante remains the owner of cash transactions."""

import frappe
from facturada_core.api.business import has_business_permission, require_business_permission
from facturada_core.api.license import enforce_feature
from facturada_core.api.pos_terminal import list_pos_terminals, resolve_pos_terminal_for_invoice
from frappe import _

from gym_management.membership_rules import money
from gym_management.permissions import require_access, require_branch

OPENING = "FacturADA Restaurant Cash Opening"


def authorize(business, branch, user=None, manage=False):
	require_access(business, "gym.payments.read")
	require_branch(business, branch)
	if "facturada_restaurante" not in frappe.get_installed_apps():
		frappe.throw(_("Instale Restaurante para utilizar la caja compartida."))
	enforce_feature("pos", business=business)
	user = user or frappe.session.user
	if manage or user != frappe.session.user:
		require_business_permission(business, "restaurant.cash.manage")
	require_access(business, "gym.payments.record", user=user)
	require_branch(business, branch, user=user)
	return user


def terminals_for(business, branch, user):
	establishment = frappe.db.get_value("GYM Branch", branch, "establishment")
	if not establishment:
		return []
	return [
		{"name": row["name"], "terminal_name": row["terminal_name"]}
		for row in list_pos_terminals(business=business, user=user)["data"]
		if row["establishment"] == establishment
	]


def get_cash_context(business, branch, user=None):
	user = authorize(business, branch, user)
	terminals = terminals_for(business, branch, user)
	names = [row["name"] for row in terminals]
	opening = (
		frappe.db.get_value(
			OPENING,
			{"business": business, "user": user, "status": "Abierta", "pos_terminal": ["in", names]},
			["name", "pos_terminal", "opened_at", "opening_amount", "user"],
			as_dict=True,
		)
		if names
		else None
	)
	can_manage = has_business_permission(business, "restaurant.cash.manage")
	users = []
	if can_manage:
		for row in frappe.get_all(
			"FacturADA Business User", filters={"business": business, "status": "Activo"}, fields=["user"]
		):
			try:
				require_access(business, "gym.payments.record", user=row.user)
				require_branch(business, branch, user=row.user)
			except (frappe.PermissionError, frappe.ValidationError):
				continue
			users.append({"name": row.user, "full_name": frappe.db.get_value("User", row.user, "full_name")})
	if not any(row["name"] == user for row in users):
		users.insert(0, {"name": user, "full_name": frappe.db.get_value("User", user, "full_name")})
	return {
		"opening": opening,
		"terminals": terminals,
		"users": users,
		"user": user,
		"can_manage": can_manage,
	}


def get_cash_summary(business, branch, cash_opening, user=None):
	user = authorize(business, branch, user, manage=True)
	from facturada_restaurante.api.frontend import get_cash_payment_totals, get_withdrawals_total

	opening = scoped_opening(business, branch, user, cash_opening)
	payments = get_cash_payment_totals(opening)
	withdrawals = money(get_withdrawals_total(opening))
	cash = sum((money(row.amount) for row in payments if row.payment_code == "01"), money(0))
	return {
		"opening_amount": money(opening.opening_amount),
		"payments": payments,
		"withdrawals": withdrawals,
		"cash_system": money(opening.opening_amount) + cash - withdrawals,
	}


def scoped_opening(business, branch, user, name, for_update=False, historical=False):
	opening = frappe.get_doc(OPENING, name, for_update=for_update)
	if opening.business != business or opening.user != user:
		frappe.throw(
			_("La apertura no corresponde al negocio y cajero seleccionados."), frappe.PermissionError
		)
	terminal = (
		frappe.db.get_value(
			"FacturADA POS Terminal",
			{"name": opening.pos_terminal, "business": business},
			["name", "establishment"],
			as_dict=True,
		)
		if historical
		else resolve_pos_terminal_for_invoice(business, pos_terminal=opening.pos_terminal, user=user)
	)
	if not terminal or terminal.establishment != frappe.db.get_value("GYM Branch", branch, "establishment"):
		frappe.throw(_("La caja no corresponde a esta sucursal."), frappe.PermissionError)
	if not historical and opening.status != "Abierta":
		frappe.throw(_("La caja ya está cerrada. Actualice la pantalla."))
	return opening


def nonnegative(value):
	if value is None or value == "":
		frappe.throw(_("Indique el importe, incluso cuando sea cero."))
	amount = money(value)
	if amount < 0:
		frappe.throw(_("El importe no puede ser negativo."))
	return amount


def open_cash(business, branch, pos_terminal, opening_amount, user=None, notes=None):
	user = authorize(business, branch, user, manage=True)
	amount = nonnegative(opening_amount)
	if not pos_terminal:
		frappe.throw(_("Seleccione el terminal de esta sucursal."), frappe.PermissionError)
	terminal = resolve_pos_terminal_for_invoice(business, pos_terminal=pos_terminal, user=user)
	if not terminal or terminal.establishment != frappe.db.get_value("GYM Branch", branch, "establishment"):
		frappe.throw(_("Seleccione un terminal de esta sucursal."), frappe.PermissionError)
	# Serialize attempts for this cashier before delegating to the existing engine.
	frappe.db.get_value("User", user, "name", for_update=True)
	if frappe.db.get_value(
		OPENING, {"business": business, "user": user, "status": "Abierta"}, "name", for_update=True
	):
		frappe.throw(_("Este cajero ya tiene una caja abierta. Actualice antes de continuar."))
	from facturada_restaurante.api.frontend import open_cash_register

	return open_cash_register(
		{
			"business": business,
			"user": user,
			"pos_terminal": pos_terminal,
			"opening_amount": float(amount),
			"notes": notes,
		}
	)["data"]


def close_cash(business, branch, cash_opening, cash_counted, user=None, notes=None):
	user = authorize(business, branch, user, manage=True)
	amount = nonnegative(cash_counted)
	frappe.db.get_value(OPENING, cash_opening, "name", for_update=True)
	scoped_opening(business, branch, user, cash_opening, for_update=True)
	from facturada_restaurante.api.frontend import close_cash_register

	return close_cash_register(
		{
			"business": business,
			"user": user,
			"cash_opening": cash_opening,
			"cash_counted": float(amount),
			"notes": notes,
		}
	)["data"]


def withdraw_cash(business, branch, cash_opening, amount, reason, request_key, user=None):
	user = authorize(business, branch, user, manage=True)
	if not request_key or not isinstance(request_key, str):
		frappe.throw(_("Indique una clave de reintento para el retiro."))
	# Historical mode permits recovery of the same committed withdrawal after close.
	scoped_opening(business, branch, user, cash_opening, for_update=True, historical=True)
	from facturada_restaurante.api.frontend import create_cash_withdrawal

	return create_cash_withdrawal(
		{
			"business": business,
			"user": user,
			"cash_opening": cash_opening,
			"amount": amount,
			"reason": reason,
			"request_key": request_key,
		}
	)["data"]


def authorize_history(business, branch, user):
	# A manager can inspect historical turns of staff who are no longer enabled
	# or assigned. Only the current operator's permissions authorize this read.
	require_access(business, "gym.payments.read")
	require_access(business, "restaurant.cash.manage")
	require_branch(business, branch, allow_inactive=True)
	if "facturada_restaurante" not in frappe.get_installed_apps():
		frappe.throw(_("Instale Restaurante para consultar la caja."))
	enforce_feature("pos", business=business)
	return user or frappe.session.user


def cash_history(business, branch, from_date, to_date, user=None, page=1):
	from datetime import timedelta

	from frappe.utils import cint

	from gym_management.operations import date_range

	user = authorize_history(business, branch, user)
	start, end = date_range(from_date, to_date)
	page = cint(page)
	if not 1 <= page <= 10000:
		frappe.throw(_("Página no válida."))
	establishment = frappe.db.get_value("GYM Branch", branch, "establishment")
	rows = frappe.db.sql(
		"""
		SELECT o.name, o.user, o.opened_at, o.opening_amount, o.status,
		t.terminal_name, c.name AS closing, c.closed_at, c.cash_counted, c.difference
		FROM `tabFacturADA Restaurant Cash Opening` o
		INNER JOIN `tabFacturADA POS Terminal` t ON t.name = o.pos_terminal AND t.business = o.business
		LEFT JOIN `tabFacturADA Restaurant Cash Closing` c ON c.cash_opening = o.name AND c.business = o.business
		WHERE o.business = %(business)s AND o.user = %(user)s AND t.establishment = %(establishment)s
		AND o.opened_at >= %(start)s AND o.opened_at < %(until)s
		ORDER BY o.opened_at DESC, o.name DESC LIMIT 51 OFFSET %(offset)s
	""",
		{
			"business": business,
			"user": user,
			"establishment": establishment,
			"start": start,
			"until": end + timedelta(days=1),
			"offset": (page - 1) * 50,
		},
		as_dict=True,
	)
	return {"data": rows[:50], "has_next": len(rows) > 50, "page": page}


def cash_detail(business, branch, cash_opening, user=None):
	user = authorize_history(business, branch, user)
	opening = scoped_opening(business, branch, user, cash_opening, historical=True)
	from facturada_restaurante.api.frontend import serialize_cash_closing

	closing = frappe.db.get_value(
		"FacturADA Restaurant Cash Closing",
		{
			"business": business,
			"cash_opening": opening.name,
			"user": user,
		},
		"name",
	)
	return {
		"opening": {
			key: opening.get(key) for key in ("name", "opened_at", "opening_amount", "status", "notes")
		},
		"closing": serialize_cash_closing(frappe.get_doc("FacturADA Restaurant Cash Closing", closing))
		if closing
		else None,
		"withdrawals": frappe.get_all(
			"FacturADA Restaurant Cash Withdrawal",
			filters={
				"business": business,
				"cash_opening": opening.name,
				"user": user,
			},
			fields=["name", "posted_at", "amount", "reason", "status"],
			order_by="creation desc",
			limit_page_length=500,
		),
	}
