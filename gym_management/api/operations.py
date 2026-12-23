"""Authenticated, read-only contracts for the independent Angular GYM frontend."""

import frappe

from gym_management.contracts import contract_detail as _contract_detail
from gym_management.contracts import list_contracts as _list_contracts
from gym_management.operations import (
	attendance_history,
	dashboard_insights,
	income_report,
	list_members as members_list,
	list_memberships as memberships_list,
	members_report,
	onboarding_steps,
	reception_panel,
)


@frappe.whitelist(methods=["GET", "POST"])
def get_reception_panel(business, branch=None, horizon_days=7):
	return reception_panel(business, branch, horizon_days)


@frappe.whitelist(methods=["GET", "POST"])
def list_attendance(business, from_date, to_date, branch=None, result=None, page=1, page_size=50):
	return attendance_history(business, from_date, to_date, branch, result, page, page_size)


@frappe.whitelist(methods=["GET", "POST"])
def get_income_report(business, from_date, to_date, branch=None):
	return income_report(business, from_date, to_date, branch)


@frappe.whitelist(methods=["GET", "POST"])
def get_members_report(business, branch=None):
	return members_report(business, branch)


@frappe.whitelist(methods=["GET", "POST"])
def get_dashboard_insights(business, branch=None):
	return dashboard_insights(business, branch)


@frappe.whitelist(methods=["GET", "POST"])
def list_memberships(business, branch=None, view="all", search="", member=None, page=1):
	return memberships_list(business, branch, view, search, member, page)


@frappe.whitelist(methods=["GET", "POST"])
def get_onboarding(business, branch):
	return onboarding_steps(business, branch)


@frappe.whitelist(methods=["GET", "POST"])
def list_members(
	business, branch, search="", state="all", sort="name", direction="asc", page=1, page_size=20
):
	return members_list(business, branch, search, state, sort, direction, page, page_size)


@frappe.whitelist(methods=["GET", "POST"])
def export_members(business, branch, search="", state="all", sort="name", direction="asc"):
	return members_list(business, branch, search, state, sort, direction, export=True)


@frappe.whitelist(methods=["GET", "POST"])
def list_contracts(
	business, branch, view="active", search="", member=None, plan=None, user=None, date_field="start",
	date_from=None, date_to=None, sort=None, direction=None, page=1, page_size=20
):
	return _list_contracts(
		business, branch, view, search, member, plan, user, date_field, date_from, date_to, sort, direction,
		page, page_size,
	)


@frappe.whitelist(methods=["GET", "POST"])
def export_contracts(
	business, branch, view="active", search="", member=None, plan=None, user=None, date_field="start",
	date_from=None, date_to=None, sort=None, direction=None
):
	return _list_contracts(
		business, branch, view, search, member, plan, user, date_field, date_from, date_to, sort, direction,
		export=True,
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_contract_detail(name):
	return _contract_detail(name)


@frappe.whitelist(methods=["GET", "POST"])
def search_members(business, branch, search="", member=None):
	"""Autocomplete for the new-membership screen: active members of the whole business, or one by name."""
	return members_list(
		business, branch, search, "all", "name", "asc", 1, 20, all_branches=True, active_only=True, member=member
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_plan_catalog(business):
	from gym_management.catalog import plan_catalog

	return plan_catalog(business)
