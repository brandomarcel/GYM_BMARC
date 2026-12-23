"""Promotion discovery and pricing for Desk and future Angular consumers."""

import frappe
from frappe import _
from frappe.utils import cint, getdate, nowdate

from gym_management.permissions import require_access, require_branch
from gym_management.promotions import price_quote


def authorized_plan(business, plan, origin_branch):
	require_access(business, "gym.memberships.manage")
	require_branch(business, origin_branch)
	doc = frappe.get_doc("GYM Membership Plan", plan)
	doc.check_permission("read")
	if doc.business != business or doc.status != "Activo":
		frappe.throw(_("El plan no está disponible para este negocio."), frappe.PermissionError)
	return doc


@frappe.whitelist(methods=["GET", "POST"])
def list_promotions(business, plan, origin_branch, include_unavailable=0):
	"""Active promotions of the plan; with ``include_unavailable`` also the others, each with its reason."""
	authorized_plan(business, plan, origin_branch)
	today = getdate(nowdate())
	filters = {"business": business, "plan": plan}
	if not cint(include_unavailable):
		filters.update(
			status="Activo", valid_from=["<=", nowdate()], valid_until=[">=", nowdate()]
		)
	rows = frappe.get_list(
		"GYM Promotion",
		filters=filters,
		fields=["name", "promotion_name", "benefit_type", "benefit_value", "valid_from", "valid_until", "status"],
		order_by="valid_until asc, name asc",
		limit_page_length=100,
	)
	for row in rows:
		if row.status != "Activo":
			row["reason"] = _("La promoción está inactiva.")
		elif getdate(row.valid_from) > today:
			row["reason"] = _("Empieza el {0}.").format(row.valid_from)
		elif getdate(row.valid_until) < today:
			row["reason"] = _("Terminó el {0}.").format(row.valid_until)
		else:
			row["reason"] = ""
		row["available"] = not row["reason"]
	return rows


@frappe.whitelist(methods=["GET", "POST"])
def quote_price(business, plan, origin_branch, promotion=None, discount=0, discount_reason=None):
	doc = authorized_plan(business, plan, origin_branch)
	return price_quote(doc, promotion, discount, discount_reason)
