"""Authenticated, read-only contracts for the independent Angular GYM frontend."""

import frappe

from gym_management.operations import (
	attendance_history,
	dashboard_insights,
	income_report,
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
