import frappe
from frappe.tests.utils import FrappeTestCase

from gym_management.api.cash import close_cash, get_cash_context, get_cash_summary, open_cash
from gym_management.tests import test_membership_payments


class TestDeskCash(FrappeTestCase):
	def setUp(self):
		self.payments = test_membership_payments.TestMembershipPayments()
		self.payments.setUp()
		self.addCleanup(self.payments.doCleanups)
		frappe.set_user("Administrator")
		sub = frappe.get_doc("FacturADA Business Subscription", {"business": self.payments.base.business})
		sub.enable_pos = 1
		sub.enable_billing = 1
		sub.save()
		establishment = frappe.get_doc(
			{
				"doctype": "FacturADA Establishment",
				"business": self.payments.base.business,
				"establishment_code": "001",
				"establishment_name": "Sede de prueba",
			}
		).insert()
		point = frappe.get_doc(
			{
				"doctype": "FacturADA Emission Point",
				"business": self.payments.base.business,
				"establishment": establishment.name,
				"emission_point_code": "001",
				"emission_point_name": "Caja de prueba",
			}
		).insert()
		assignment = frappe.db.get_value(
			"FacturADA Business User",
			{"business": self.payments.base.business, "user": self.payments.fixture.users[0].name},
			"name",
		)
		terminal = frappe.get_doc(
			{
				"doctype": "FacturADA POS Terminal",
				"business": self.payments.base.business,
				"establishment": establishment.name,
				"emission_point": point.name,
				"terminal_name": "Caja GYM",
				"users": [{"business_user": assignment}],
			}
		).insert()
		branch = frappe.get_doc("GYM Branch", self.payments.base.branch)
		branch.establishment = establishment.name
		branch.save()
		self.terminal = terminal.name
		self.business = self.payments.base.business
		self.branch = self.payments.base.branch
		self.user = self.payments.fixture.users[0].name

	def open(self, **values):
		return open_cash(
			self.business, self.branch, self.terminal, user=self.user, **{"opening_amount": 10, **values}
		)

	def test_open_pay_close_uses_shared_engine_and_does_not_duplicate(self):
		opening = self.open()
		with self.assertRaises(frappe.ValidationError):
			self.open()
		self.payments.fixture.act_as()
		context = get_cash_context(self.business, self.branch)
		self.assertEqual(context["opening"].name, opening["name"])
		self.assertFalse(context["can_manage"])
		self.assertEqual([row["name"] for row in context["users"]], [self.user])
		self.payments.pay(20, "desk-cash", payment_method="Efectivo", cash_opening=opening["name"])
		frappe.set_user("Administrator")
		summary = get_cash_summary(self.business, self.branch, opening["name"], user=self.user)
		self.assertEqual(summary["cash_system"], 30)
		closing = close_cash(self.business, self.branch, opening["name"], 29, user=self.user)
		self.assertEqual(closing["cash_system"], 30)
		self.assertEqual(closing["difference"], -1)
		self.assertEqual(
			frappe.db.get_value("FacturADA Restaurant Cash Opening", opening["name"], "status"), "Cerrada"
		)
		with self.assertRaises(frappe.ValidationError):
			close_cash(self.business, self.branch, opening["name"], 29, user=self.user)
		self.assertEqual(
			frappe.db.count("FacturADA Restaurant Cash Closing", {"cash_opening": opening["name"]}), 1
		)

	def test_reception_cannot_open_close_or_inspect_other_cashier(self):
		opening = self.open()
		self.payments.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			self.open()
		with self.assertRaises(frappe.PermissionError):
			close_cash(self.business, self.branch, opening["name"], 10)
		with self.assertRaises(frappe.PermissionError):
			get_cash_summary(self.business, self.branch, opening["name"])
		with self.assertRaises(frappe.PermissionError):
			get_cash_context(self.business, self.branch, user="Administrator")

	def test_business_branch_and_terminal_boundaries(self):
		opening = self.open()
		fixture = self.payments.fixture
		fixture.act_as(1)
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			get_cash_context(self.business, self.branch)
		fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			get_cash_context(self.business, fixture.other_branch.name)
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.PermissionError):
			open_cash(self.business, fixture.other_branch.name, self.terminal, 0, user="Administrator")
		with self.assertRaises(frappe.PermissionError):
			get_cash_summary(self.business, fixture.other_branch.name, opening["name"], user="Administrator")

	def test_invalid_amounts_disabled_user_and_missing_terminal(self):
		for value in (None, "", -1, "NaN", "Infinity"):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				self.open(opening_amount=value)
		with self.assertRaises(frappe.PermissionError):
			open_cash(self.business, self.branch, "", 0, user=self.user)
		frappe.db.set_value("User", self.user, "enabled", 0)
		with self.assertRaises(frappe.PermissionError):
			self.open()

	def test_disabled_pos_and_unconfigured_branch_are_explicit(self):
		self.assertEqual(
			get_cash_context(self.business, self.payments.fixture.other_branch.name)["terminals"], []
		)
		sub = frappe.get_doc("FacturADA Business Subscription", {"business": self.business})
		sub.enable_pos = 0
		sub.save()
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			get_cash_context(self.business, self.branch)

	def test_zero_fund_and_zero_count_are_explicit_valid_amounts(self):
		opening = self.open(opening_amount=0)
		closing = close_cash(self.business, self.branch, opening["name"], 0, user=self.user)
		self.assertEqual(closing["difference"], 0)

	def test_withdrawal_retry_and_closing_share_the_same_money(self):
		from frappe.utils import nowdate

		from gym_management.api.cash import cash_detail, cash_history, withdraw_cash

		opening = self.open()
		values = dict(
			business=self.business,
			branch=self.branch,
			cash_opening=opening["name"],
			amount=3,
			reason="Transporte",
			request_key="withdraw-test",
			user=self.user,
		)
		withdrawal = withdraw_cash(**values)
		self.assertEqual(withdraw_cash(**values)["name"], withdrawal["name"])
		with self.assertRaises(frappe.ValidationError):
			withdraw_cash(**{**values, "amount": 4})
		self.assertEqual(
			get_cash_summary(self.business, self.branch, opening["name"], self.user)["cash_system"], 7
		)
		closing = close_cash(self.business, self.branch, opening["name"], 7, user=self.user)
		self.assertEqual(closing["difference"], 0)
		self.assertEqual(withdraw_cash(**values)["name"], withdrawal["name"])
		with self.assertRaises(frappe.ValidationError):
			withdraw_cash(**{**values, "request_key": "another-withdraw"})
		# Closed-turn history must survive terminal deactivation.
		frappe.db.set_value("FacturADA POS Terminal", self.terminal, "status", "Inactivo")
		history = cash_history(self.business, self.branch, nowdate(), nowdate(), self.user)
		self.assertEqual(history["data"][0].name, opening["name"])
		detail = cash_detail(self.business, self.branch, opening["name"], self.user)
		self.assertEqual(detail["closing"]["withdrawals_total"], 3)
		self.assertEqual(len(detail["withdrawals"]), 1)

	def test_withdrawal_and_history_do_not_cross_branch_or_role(self):
		from frappe.utils import nowdate

		from gym_management.api.cash import cash_detail, cash_history, withdraw_cash

		opening = self.open()
		for branch in (self.payments.fixture.other_branch.name, self.payments.fixture.branches[1].name):
			with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
				withdraw_cash(self.business, branch, opening["name"], 1, "Test", "key", self.user)
			with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
				cash_detail(self.business, branch, opening["name"], self.user)
		self.payments.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			withdraw_cash(self.business, self.branch, opening["name"], 1, "Test", "key")
		with self.assertRaises(frappe.PermissionError):
			cash_history(self.business, self.branch, nowdate(), nowdate())

	def test_invalid_withdrawal_and_history_range(self):
		from gym_management.api.cash import cash_history, withdraw_cash

		opening = self.open()
		for amount in (0, -1, "NaN", "Infinity", "", "0.001"):
			with self.subTest(amount=amount), self.assertRaises(frappe.ValidationError):
				withdraw_cash(self.business, self.branch, opening["name"], amount, "Test", "key", self.user)
		with self.assertRaises(frappe.ValidationError):
			withdraw_cash(self.business, self.branch, opening["name"], 1, " ", "key", self.user)
		with self.assertRaises(frappe.ValidationError):
			cash_history(self.business, self.branch, "2020-01-01", "2026-10-18", self.user)

	def test_legacy_shared_withdrawal_without_key_still_closes_correctly(self):
		from facturada_restaurante.api.frontend import create_cash_withdrawal

		opening = self.open()
		result = create_cash_withdrawal(
			{
				"business": self.business,
				"user": self.user,
				"cash_opening": opening["name"],
				"monto": 2,
				"motivo": "Retiro heredado",
			}
		)
		self.assertEqual(result["data"]["amount"], 2)
		closing = close_cash(self.business, self.branch, opening["name"], 8, user=self.user)
		self.assertEqual(closing["withdrawals_total"], 2)
		self.assertEqual(closing["difference"], 0)
