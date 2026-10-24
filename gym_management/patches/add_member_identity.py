"""Add optional member identity without synchronizing unrelated installed apps."""

import frappe


def execute():
	frappe.reload_doc("gym_bmarc", "doctype", "gym_member")
	frappe.db.add_unique("GYM Member", ["business", "identification_type", "identification_number"])
