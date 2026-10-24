"""Operational configuration respects Core ownership and GYM branch boundaries."""

import frappe
from frappe.tests.utils import FrappeTestCase

from gym_management.api.configuration import get_context, save_configuration
from gym_management.tests import test_desk_cash


class TestConfiguration(FrappeTestCase):
	def setUp(self):
		self.base = test_desk_cash.TestDeskCash()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.business = self.base.business

	def test_context_and_terminal_save_use_core_and_branch_assignments(self):
		context = get_context(self.business)
		self.assertIn(self.base.branch, [row.name for row in context["branches"]])
		terminal = frappe.get_doc("FacturADA POS Terminal", self.base.terminal)
		result = save_configuration(
			self.business,
			"terminal",
			{
				"name": terminal.name,
				"branch": self.base.branch,
				"terminal_name": "Recepción",
				"emission_point": terminal.emission_point,
				"users": [self.base.user],
				"status": "Activo",
			},
		)
		self.assertEqual(result["terminal_name"], "Recepción")
		self.assertEqual(result["users"][0].user, self.base.user)
		self.base.open()
		with self.assertRaises(frappe.ValidationError):
			save_configuration(
				self.business,
				"terminal",
				{
					"name": terminal.name,
					"branch": self.base.branch,
					"status": "Inactivo",
				},
			)

	def test_reception_foreign_branch_and_payload_injection_are_denied(self):
		with self.assertRaises(frappe.PermissionError):
			save_configuration(
				self.business,
				"terminal",
				{
					"name": self.base.terminal,
					"branch": self.base.payments.fixture.branches[1].name,
				},
			)
		with self.assertRaises(frappe.ValidationError):
			save_configuration(self.business, "branch", {"business": "other", "branch_name": "Injection"})
		self.base.payments.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			get_context(self.business)
		with self.assertRaises(frappe.PermissionError):
			save_configuration(
				self.business, "staff", {"user": self.base.user, "business_role": "Administrador"}
			)

	def test_branch_location_cannot_erase_cash_history(self):
		self.base.open()
		with self.assertRaises(frappe.ValidationError):
			save_configuration(self.business, "branch", {"name": self.base.branch, "establishment": ""})

	def test_create_branch_and_assign_existing_business_staff(self):
		result = save_configuration(
			self.business,
			"branch",
			{
				"branch_name": "Sede Norte",
				"branch_code": "NUEVA",
				"status": "Activo",
			},
		)
		assignment = save_configuration(
			self.business,
			"assignment",
			{
				"branch": result["name"],
				"user": self.base.user,
				"status": "Activo",
			},
		)
		self.assertTrue(frappe.db.exists("GYM Branch User", assignment["name"]))
		with self.assertRaises(frappe.PermissionError):
			save_configuration(
				self.business,
				"branch",
				{
					"name": self.base.payments.fixture.branches[1].name,
					"branch_name": "Intrusión",
				},
			)
