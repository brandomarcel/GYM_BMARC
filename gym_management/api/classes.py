"""Authenticated transport for group classes; rules live in ``gym_management.classes``."""

import frappe

from gym_management import classes


@frappe.whitelist(methods=["GET", "POST"])
def list_classes(business, branch):
	return classes.list_classes(business, branch)


@frappe.whitelist(methods=["POST"])
def save_class(business, branch, payload, name=None):
	return classes.save_class(business, branch, payload, name)


@frappe.whitelist(methods=["GET", "POST"])
def get_schedule(business, branch, from_date=None, days=7):
	return classes.schedule(business, branch, from_date, days)


@frappe.whitelist(methods=["GET", "POST"])
def list_bookings(business, branch, gym_class, session_date):
	return classes.list_bookings(business, branch, gym_class, session_date)


@frappe.whitelist(methods=["POST"])
def book_class(business, branch, gym_class, session_date, member, request_key):
	return classes.book(business, branch, gym_class, session_date, member, request_key)


@frappe.whitelist(methods=["POST"])
def cancel_booking(business, branch, booking):
	return classes.cancel_booking(business, branch, booking)
