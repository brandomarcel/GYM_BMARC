"""Authenticated configuration transport for Angular."""

import frappe

from gym_management import configuration


@frappe.whitelist(methods=["GET", "POST"])
def get_context(business):
	return configuration.context(business)


@frappe.whitelist(methods=["POST"])
def save_configuration(business, kind, payload):
	return configuration.save(business, kind, payload)
