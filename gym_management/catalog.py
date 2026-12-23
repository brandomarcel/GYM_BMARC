"""Read model of the commercial catalog (plans and promotions) for the Angular admin pages.

Saving still goes through the documents' own validation; this module only reads.
"""

import frappe
from facturada_core.api.business import has_business_permission
from frappe.utils import getdate, nowdate

from gym_management.permissions import require_access, scope_condition

PLAN_FIELDS = (
	"name",
	"plan_code",
	"plan_name",
	"status",
	"price",
	"duration",
	"duration_unit",
	"access_mode",
	"renewal_mode",
	"payment_policy",
	"minimum_percentage",
	"grace_days",
	"modified",
)
PROMOTION_FIELDS = (
	"name",
	"promotion_name",
	"plan",
	"status",
	"valid_from",
	"valid_until",
	"benefit_type",
	"benefit_value",
	"description",
	"modified",
)
CATALOG_LIMIT = 500


def promotion_phase(status, valid_from, valid_until, today):
	"""paused (inactive), scheduled (not started), ended (past) or active."""
	if status != "Activo":
		return "paused"
	if getdate(valid_from) > today:
		return "scheduled"
	if getdate(valid_until) < today:
		return "ended"
	return "active"


def plan_catalog(business):
	"""Plans with their branches and promotions with their phase.

	`current` (confirmed memberships of a plan that have not ended) and `uses` (confirmed
	memberships that applied a promotion) are `null` without `gym.memberships.read`, and only
	count contracts of the branches the user can see.
	"""
	require_access(business, "gym.plans.read")
	today = getdate(nowdate())
	plans = frappe.get_all(
		"GYM Membership Plan",
		filters={"business": business},
		fields=list(PLAN_FIELDS),
		order_by="plan_name asc",
		limit_page_length=CATALOG_LIMIT,
	)
	promotions = frappe.get_all(
		"GYM Promotion",
		filters={"business": business},
		fields=list(PROMOTION_FIELDS),
		order_by="valid_from desc, promotion_name asc",
		limit_page_length=CATALOG_LIMIT,
	)
	branches = {}
	if plans:
		for row in frappe.get_all(
			"GYM Membership Branch",
			filters={"parenttype": "GYM Membership Plan", "parent": ["in", [p.name for p in plans]]},
			fields=["parent", "branch"],
			order_by="idx asc",
		):
			branches.setdefault(row.parent, []).append(row.branch)
	current, uses = {}, {}
	can_count = has_business_permission(business, "gym.memberships.read")
	if can_count:
		scope = scope_condition("GYM Membership").replace("`tabGYM Membership`", "m")
		values = {"business": business, "today": today}
		current = dict(
			frappe.db.sql(
				f"""SELECT m.plan, COUNT(*) FROM `tabGYM Membership` m
				WHERE m.business = %(business)s AND m.docstatus = 1 AND m.end_date >= %(today)s
				AND {scope} GROUP BY m.plan""",
				values,
			)
		)
		uses = dict(
			frappe.db.sql(
				f"""SELECT m.promotion, COUNT(*) FROM `tabGYM Membership` m
				WHERE m.business = %(business)s AND m.docstatus = 1 AND IFNULL(m.promotion, '') != ''
				AND {scope} GROUP BY m.promotion""",
				values,
			)
		)
	for plan in plans:
		plan["branches"] = branches.get(plan.name, [])
		plan["current"] = current.get(plan.name, 0) if can_count else None
	for promotion in promotions:
		promotion["phase"] = promotion_phase(
			promotion.status, promotion.valid_from, promotion.valid_until, today
		)
		promotion["uses"] = uses.get(promotion.name, 0) if can_count else None
	return {"today": str(today), "plans": plans, "promotions": promotions}
