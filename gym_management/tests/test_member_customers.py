"""Optional identity and explicit fiscal customer preparation, without emission."""

import frappe
from frappe.tests.utils import FrappeTestCase

from gym_management.api.invoicing import get_member_customer_context, save_member_customer
from gym_management.tests import test_invoicing


class TestMemberCustomers(FrappeTestCase):
	def setUp(self):
		self.base = test_invoicing.TestInvoicing()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.member = frappe.get_doc("GYM Member", self.base.contract.member)
		self.values = dict(
			customer_name=self.member.full_name,
			identification_type="Cedula",
			identification_number="1712345678",
			email="socio@example.invalid",
			phone="0990000000",
			address="Quito",
		)

	def save(self, **values):
		return save_member_customer(self.base.contract.name, {**self.values, **values})

	def test_identity_is_optional_and_blank_members_do_not_collide(self):
		self.assertFalse(self.member.identification_number)
		self.member.save()
		other = self.base.fixture.make_member(0, member_code="SIN-CEDULA")
		self.assertFalse(other.identification_number)
		context = get_member_customer_context(self.base.contract.name)
		self.assertEqual(context["defaults"]["customer_name"], self.member.full_name)
		self.assertEqual(context["defaults"]["identification_number"], "")

	def test_create_retry_reuses_customer_and_preserves_existing_fiscal_data(self):
		first = self.save()
		self.assertFalse(first["reused"])
		second = self.save(customer_name="Nombre distinto", address="Otra dirección")
		self.assertTrue(second["reused"])
		self.assertEqual(first["customer"]["name"], second["customer"]["name"])
		self.assertEqual(second["customer"]["customer_name"], self.member.full_name)
		self.assertEqual(second["customer"]["address"], "Quito")
		self.member.reload()
		self.assertEqual(self.member.fiscal_customer, first["customer"]["name"])
		self.assertEqual(
			frappe.db.count(
				"FacturADA Lite Customer",
				{
					"business": self.member.business,
					"identification_number": self.values["identification_number"],
				},
			),
			1,
		)
		self.assertFalse(frappe.db.exists("GYM Billing Request", {"membership": self.base.contract.name}))

	def test_identity_validation_and_duplicate_scope(self):
		for kind, number in (("Cedula", "123"), ("RUC", "abc"), ("Pasaporte", "!"), ("", "1712345678")):
			self.member.identification_type, self.member.identification_number = kind, number
			with self.subTest(kind=kind), self.assertRaises(frappe.ValidationError):
				self.member.save()
		self.member.reload()
		self.member.identification_type = "Cedula"
		self.member.identification_number = self.values["identification_number"]
		self.member.save()
		with self.assertRaises(frappe.ValidationError):
			self.base.fixture.make_member(
				0,
				member_code="DUPLICADO",
				identification_type="Cedula",
				identification_number=self.values["identification_number"],
			)
		other = self.base.fixture.members[1]
		other.identification_type, other.identification_number = (
			"Cedula",
			self.values["identification_number"],
		)
		other.save()

	def test_readonly_link_cannot_be_injected_and_identity_change_detaches_it(self):
		self.member.fiscal_customer = self.base.customer.name
		self.member.flags.allow_fiscal_customer_link = True
		with self.assertRaises(frappe.PermissionError):
			self.member.save()
		self.member.reload()
		result = self.save()
		self.member.reload()
		self.member.identification_number = "1712345679"
		self.member.save()
		self.assertFalse(self.member.fiscal_customer)
		self.assertEqual(
			frappe.db.get_value(
				"FacturADA Lite Customer", result["customer"]["name"], "identification_number"
			),
			"1712345678",
		)

	def test_reception_and_foreign_business_cannot_create_fiscal_customer(self):
		self.base.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			self.save()
		self.member.identification_type, self.member.identification_number = "Cedula", "1712345678"
		self.member.save()
		self.base.fixture.act_as(1)
		with self.assertRaises(frappe.PermissionError):
			get_member_customer_context(self.base.contract.name)
		with self.assertRaises(frappe.PermissionError):
			self.save()

	def test_invalid_contact_rolls_back_customer_and_member(self):
		with self.assertRaises(frappe.ValidationError):
			self.save(email="not-an-email")
		self.assertFalse(
			frappe.db.exists(
				"FacturADA Lite Customer",
				{
					"business": self.member.business,
					"identification_number": self.values["identification_number"],
				},
			)
		)
		self.member.reload()
		self.assertFalse(self.member.fiscal_customer)
		with self.assertRaises(frappe.ValidationError):
			save_member_customer(self.base.contract.name, {**self.values, "business": "another"})

	def test_draft_blocks_replacing_fiscal_recipient(self):
		self.base.request()
		with self.assertRaises(frappe.ValidationError):
			self.save()
