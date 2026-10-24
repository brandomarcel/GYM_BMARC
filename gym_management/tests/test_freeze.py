"""Membership freeze: permission, limits, access denial, date shift and resume."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate, nowdate

from gym_management import freeze
from gym_management.api.memberships import evaluate_access, get_membership_summary
from gym_management.tests import test_memberships


class TestMembershipFreeze(FrappeTestCase):
	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.contract = self.base.contract(self.base.plan(price=0))
		self.end = getdate(self.contract.end_date)
		self.base.fixture.act_as()

	def access(self):
		return evaluate_access(self.base.business, self.base.branch, self.base.member)

	def manager(self):
		frappe.set_user("Administrator")

	def test_reception_cannot_freeze_or_see_the_option(self):
		with self.assertRaises(frappe.PermissionError):
			freeze.freeze(self.contract.name, 5, "Viaje")
		self.assertFalse(get_membership_summary(self.contract.name)["can_freeze"])

	def test_freeze_denies_access_and_moves_the_end_date_then_resume_restores_it(self):
		self.manager()
		self.assertTrue(get_membership_summary(self.contract.name)["can_freeze"])
		doc = freeze.freeze(self.contract.name, 10, "Viaje")
		self.assertEqual(getdate(doc.end_date), add_days(self.end, 10))
		self.assertEqual(doc.frozen_days, 10)
		access = self.access()
		self.assertEqual(access["result"], "Denegado")
		self.assertIn("congelada hasta", access["reason"])
		self.assertTrue(get_membership_summary(self.contract.name)["is_frozen"])
		# Resuming the same day returns every day and re-enables access.
		resumed = freeze.resume(self.contract.name)
		self.assertEqual(getdate(resumed.end_date), self.end)
		self.assertEqual(resumed.frozen_days, 0)
		self.assertIsNone(resumed.frozen_from)
		self.assertEqual(self.access()["result"], "Permitido")

	def test_limits_reason_and_double_freeze_are_enforced(self):
		self.manager()
		for days, reason in ((0, "x"), (freeze.MAX_FREEZE_DAYS + 1, "x"), (5, "  ")):
			with self.assertRaises(frappe.ValidationError):
				freeze.freeze(self.contract.name, days, reason)
		freeze.freeze(self.contract.name, 5, "Lesión")
		with self.assertRaises(frappe.ValidationError):
			freeze.freeze(self.contract.name, 5, "Otra vez")

	def test_resume_requires_an_active_freeze(self):
		self.manager()
		with self.assertRaises(frappe.ValidationError):
			freeze.resume(self.contract.name)

	def test_total_cap_counts_previous_freezes(self):
		self.manager()
		freeze.freeze(self.contract.name, freeze.MAX_FREEZE_DAYS, "Largo")
		# The freeze already ran its course: the cap still counts its days.
		frappe.db.set_value("GYM Membership", self.contract.name, "frozen_until", add_days(nowdate(), -1))
		with self.assertRaises(frappe.ValidationError):
			freeze.freeze(self.contract.name, 1, "Ya no queda")

	def test_a_later_membership_blocks_the_freeze(self):
		self.manager()
		self.base.contract(self.base.plan(price=0), start_date=add_days(self.end, 3))
		with self.assertRaises(frappe.ValidationError):
			freeze.freeze(self.contract.name, 10, "Choca con la renovación")
