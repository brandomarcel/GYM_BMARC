"""Authenticated transport for the gym product catalog; rules live in ``gym_management.products``."""

import frappe

from gym_management import products


@frappe.whitelist(methods=["GET", "POST"])
def list_products(business, branch, search="", status="", page=1):
	return products.list_products(business, branch, search, status, page)


@frappe.whitelist(methods=["POST"])
def save_product(business, branch, payload, name=None):
	return products.save_product(business, branch, payload, name)


@frappe.whitelist(methods=["POST"])
def adjust_stock(business, branch, item, movement_type, quantity, notes, pos_terminal=None):
	return products.adjust_stock(business, branch, item, movement_type, quantity, notes, pos_terminal)


@frappe.whitelist(methods=["GET", "POST"])
def list_movements(business, branch, item, limit=20):
	return products.list_movements(business, branch, item, limit)
