"""Group classes: schedule, bookings, capacity, membership rule and late cancellation."""

import json

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate, nowdate

from gym_management import classes
from gym_management.tests import test_memberships


class TestGymClasses(FrappeTestCase):
	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.business, self.branch, self.member = self.base.business, self.base.branch, self.base.member
		self.base.contract(self.base.plan(price=0))
		self.date = add_days(nowdate(), 3)
		self.weekday = classes.WEEKDAYS[getdate(self.date).weekday()]
		self.counter = 0

	def manager(self):
		frappe.set_user("Administrator")

	def make_class(self, as_manager=True, **values):
		if as_manager:
			self.manager()
		payload = {
			"class_name": "Spinning",
			"weekday": self.weekday,
			"start_time": "10:00:00",
			"duration_minutes": 45,
			"capacity": 2,
			**values,
		}
		return classes.save_class(self.business, self.branch, json.dumps(payload))

	def book(self, cls, member=None, key=None):
		self.counter += 1
		return classes.book(
			self.business, self.branch, cls["name"], self.date, member or self.member, key or f"k{self.counter}"
		)

	def test_reception_books_but_cannot_schedule(self):
		cls = self.make_class()
		self.base.fixture.act_as()
		self.assertEqual(self.book(cls)["status"], "Reservada")
		with self.assertRaises(frappe.PermissionError):
			self.make_class(as_manager=False, class_name="Otra")

	def test_schedule_lists_sessions_with_booked_count(self):
		cls = self.make_class()
		self.book(cls)
		sessions = [s for s in classes.schedule(self.business, self.branch) if s["gym_class"] == cls["name"]]
		self.assertEqual(
			[(s["session_date"], s["booked"], s["full"]) for s in sessions if s["session_date"] == str(self.date)],
			[(str(self.date), 1, False)],
		)

	def test_capacity_duplicates_and_retry_key(self):
		cls = self.make_class(capacity=1)
		first = self.book(cls, key="same")
		self.assertEqual(self.book(cls, key="same")["name"], first["name"])
		with self.assertRaises(frappe.ValidationError):
			self.book(cls)  # same member, same class: duplicate (checked before capacity)
		with self.assertRaises(frappe.ValidationError):
			self.book(self.make_class(class_name="Yoga", start_time="11:00:00"), key="same")

	def test_member_without_valid_membership_cannot_book(self):
		cls = self.make_class()
		frappe.db.set_value("GYM Membership", {"member": self.member}, "end_date", add_days(nowdate(), 1))
		with self.assertRaises(frappe.ValidationError):
			self.book(cls)

	def test_wrong_day_and_past_dates_are_rejected(self):
		cls = self.make_class()
		with self.assertRaises(frappe.ValidationError):
			classes.book(self.business, self.branch, cls["name"], add_days(self.date, 1), self.member, "x1")
		with self.assertRaises(frappe.ValidationError):
			classes.book(self.business, self.branch, cls["name"], add_days(self.date, -7), self.member, "x2")

	def test_late_cancellation_is_reserved_to_managers(self):
		cls = self.make_class()
		booking = self.book(cls)
		self.assertEqual(classes.cancel_booking(self.business, self.branch, booking["name"])["status"], "Cancelada")
		again = self.book(cls)
		# Move the class to start inside the cancellation window.
		frappe.db.set_value("GYM Class", cls["name"], "start_time", "00:00:01")
		frappe.db.set_value("GYM Class Booking", again["name"], "session_date", nowdate())
		self.base.fixture.act_as()
		with self.assertRaises(frappe.ValidationError):
			classes.cancel_booking(self.business, self.branch, again["name"])
		self.manager()
		self.assertEqual(classes.cancel_booking(self.business, self.branch, again["name"])["status"], "Cancelada")

	def test_direct_insert_cannot_bypass_the_rules(self):
		cls = self.make_class()
		self.manager()
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "GYM Class Booking",
					"business": self.business,
					"branch": self.branch,
					"gym_class": cls["name"],
					"session_date": self.date,
					"member": self.member,
					"request_key": "direct",
				}
			).insert()
