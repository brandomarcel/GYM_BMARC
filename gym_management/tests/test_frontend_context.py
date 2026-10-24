"""The Angular bootstrap exposes only the authenticated user's GYM scope."""

import frappe
from frappe.tests.utils import FrappeTestCase

from gym_management.api.context import get_context
from gym_management.tests import test_business_isolation


class TestFrontendContext(FrappeTestCase):
	def setUp(self):
		self.fixture = test_business_isolation.TestBusinessIsolation()
		self.fixture.setUp()
		self.addCleanup(self.fixture.doCleanups)

	def test_bootstrap_returns_own_session_token_and_scoped_branches(self):
		self.fixture.act_as()
		context = get_context()
		self.assertEqual(context["user"], self.fixture.users[0].name)
		self.assertTrue(context["csrf_token"])
		self.assertEqual(context["csrf_token"], frappe.session.data.csrf_token)
		self.assertEqual([b.name for b in context["businesses"]], [self.fixture.businesses[0].name])
		self.assertEqual([b.name for b in context["branches"]], [self.fixture.branches[0].name])
		self.assertEqual(get_context()["csrf_token"], context["csrf_token"])

	def test_guest_and_disabled_user_cannot_receive_context(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_context()
		frappe.set_user("Administrator")
		frappe.db.set_value("User", self.fixture.users[0].name, "enabled", 0)
		self.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			get_context()

	def test_navigation_permissions_follow_business_policy(self):
		self.fixture.act_as()
		context = get_context()
		permissions = context["permissions_by_business"]
		self.assertEqual(set(permissions), {self.fixture.businesses[0].name})
		self.assertIn("gym.memberships.manage", permissions[self.fixture.businesses[0].name])
		self.assertNotIn("gym.plans.manage", permissions[self.fixture.businesses[0].name])
		self.assertNotIn("restaurant.cash.manage", permissions[self.fixture.businesses[0].name])
