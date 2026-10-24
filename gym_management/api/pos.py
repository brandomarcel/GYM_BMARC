"""Authenticated transport for GYM product sales; the rules live in ``gym_management.pos``."""

import frappe

from gym_management import pos


@frappe.whitelist(methods=["GET", "POST"])
def get_pos_context(business, branch):
	return pos.get_pos_context(business, branch)


@frappe.whitelist(methods=["GET", "POST"])
def search_products(business, branch, search="", limit=20):
	return pos.search_products(business, branch, search, limit)


@frappe.whitelist(methods=["POST"])
def create_sale(business, branch, pos_terminal, items, payments, request_key, customer=None, notes=None):
	return pos.create_sale(business, branch, pos_terminal, items, payments, request_key, customer, notes)


@frappe.whitelist(methods=["GET", "POST"])
def list_sales(business, branch, from_date, to_date, page=1):
	return pos.list_sales(business, branch, from_date, to_date, page)


@frappe.whitelist(methods=["POST"])
def cancel_sale(business, branch, name):
	return pos.cancel_sale(business, branch, name)


@frappe.whitelist(methods=["GET", "POST"])
def search_customers(business, branch, search):
	return pos.search_customers(business, branch, search)


@frappe.whitelist(methods=["POST"])
def invoice_sale(business, branch, name, customer=None):
	return pos.invoice_sale(business, branch, name, customer)


@frappe.whitelist(methods=["POST"])
def query_sale_invoice(business, branch, name):
	return pos.query_sale_invoice(business, branch, name)


@frappe.whitelist(methods=["POST"])
def create_customer(business, branch, payload):
	return pos.create_customer(business, branch, payload)


@frappe.whitelist(methods=["POST"])
def credit_note_sale(business, branch, name, reason):
	return pos.credit_note_sale(business, branch, name, reason)


@frappe.whitelist(methods=["POST"])
def query_sale_credit_note(business, branch, name):
	return pos.query_sale_credit_note(business, branch, name)
