import frappe
from facturada_core.api.business import has_business_permission
from facturada_core.api.license import is_feature_enabled
from frappe import _
from frappe.sessions import get_csrf_token
from frappe.utils import cint, nowdate

from gym_management.permissions import allowed_businesses, deny, require_access

UI_PERMISSIONS = (
	"gym.branches.manage",
	"gym.users.manage",
	"billing.read",
	"billing.create",
	"billing.manage",
	"gym.members.read",
	"gym.members.manage",
	"gym.memberships.read",
	"gym.memberships.manage",
	"gym.memberships.cancel",
	"gym.memberships.discount",
	"gym.memberships.freeze",
	"gym.plans.read",
	"gym.plans.manage",
	"gym.payments.read",
	"gym.payments.record",
	"gym.payments.cancel",
	"gym.credit.approve",
	"gym.attendance.read",
	"gym.attendance.record",
	"gym.classes.read",
	"gym.classes.manage",
	"gym.classes.book",
	"gym.reports.view",
	"restaurant.cash.manage",
	"gym.pos.sell",
	"products.manage",
	"inventory.manage",
)
# Permissions that only make sense while the business license enables the POS feature.
POS_PERMISSIONS = {"restaurant.cash.manage", "gym.pos.sell"}


def pos_enabled(business, permission):
	# Product sales also need Lite billing (items, terminals); restaurant cash only needs POS.
	return is_feature_enabled("pos", business=business) and (
		permission != "gym.pos.sell" or is_feature_enabled("billing", business=business)
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_context():
	if frappe.session.user == "Guest" or not frappe.db.get_value("User", frappe.session.user, "enabled"):
		deny()
	businesses = allowed_businesses("gym.branches.read", frappe.session.user)
	return {
		"user": frappe.session.user,
		"today": nowdate(),
		"csrf_token": get_csrf_token(),
		"permissions_by_business": {
			business: [
				permission
				for permission in UI_PERMISSIONS
				if has_business_permission(business, permission)
				and (permission not in POS_PERMISSIONS or pos_enabled(business, permission))
			]
			for business in businesses
		},
		"payments_available": "facturada_lite" in frappe.get_installed_apps(),
		"businesses": frappe.get_all(
			"FacturADA Business", filters={"name": ["in", businesses]}, fields=["name", "business_name"]
		)
		if businesses
		else [],
		"branches": frappe.get_list(
			"GYM Branch", fields=["name", "business", "branch_name", "status"], limit_page_length=200
		),
	}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def business_query(doctype, txt, searchfield, start, page_len, filters):
	if doctype != "FacturADA Business":
		frappe.throw(_("Tipo de búsqueda no permitido."), frappe.PermissionError)
	names = allowed_businesses("gym.branches.read", frappe.session.user)
	if not names:
		return []
	return frappe.get_all(
		"FacturADA Business",
		filters={"name": ["in", names], "business_name": ["like", f"%{txt}%"]},
		fields=["name", "business_name"],
		as_list=True,
		limit_start=max(cint(start), 0),
		limit_page_length=min(max(cint(page_len), 1), 50),
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def business_link_query(doctype, txt, searchfield, start, page_len, filters):
	filters = frappe._dict(filters or {})
	business = filters.get("business")
	require_access(business, "gym.users.manage" if doctype == "User" else "gym.branches.manage")
	if doctype == "User":
		names = frappe.get_all(
			"FacturADA Business User", filters={"business": business, "status": "Activo"}, pluck="user"
		)
		return (
			frappe.get_all(
				"User",
				filters={"name": ["in", names], "enabled": 1},
				or_filters={"name": ["like", f"%{txt}%"], "full_name": ["like", f"%{txt}%"]},
				fields=["name", "full_name"],
				as_list=True,
				limit_start=max(cint(start), 0),
				limit_page_length=min(max(cint(page_len), 1), 50),
			)
			if names
			else []
		)
	if doctype == "FacturADA Establishment":
		return frappe.get_all(
			doctype,
			filters={"business": business, "establishment_name": ["like", f"%{txt}%"]},
			fields=["name", "establishment_name"],
			as_list=True,
			limit_start=max(cint(start), 0),
			limit_page_length=min(max(cint(page_len), 1), 50),
		)
	frappe.throw(_("Tipo de búsqueda no permitido."), frappe.PermissionError)
