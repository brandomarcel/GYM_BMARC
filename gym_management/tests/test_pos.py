"""GYM product sales: license gate, permission, branch scope, idempotency and totals."""

import frappe
from frappe.tests.utils import FrappeTestCase

from gym_management import pos
from gym_management.api.context import get_context
from gym_management.tests import test_business_isolation


class TestGymPos(FrappeTestCase):
	def setUp(self):
		self.fixture = test_business_isolation.TestBusinessIsolation()
		self.fixture.setUp()
		self.addCleanup(self.fixture.doCleanups)
		self.business = self.fixture.businesses[0].name
		self.branch = self.fixture.branches[0].name

	def set_features(self, **features):
		name = frappe.db.get_value("FacturADA Business Subscription", {"business": self.business})
		for key, value in features.items():
			frappe.db.set_value("FacturADA Business Subscription", name, key, value)

	def test_permission_only_appears_when_license_enables_pos(self):
		self.fixture.act_as()
		self.assertNotIn("gym.pos.sell", get_context()["permissions_by_business"][self.business])
		frappe.set_user("Administrator")
		self.set_features(enable_pos=1, enable_billing=1)
		self.fixture.act_as()
		self.assertIn("gym.pos.sell", get_context()["permissions_by_business"][self.business])

	def test_sales_are_rejected_without_license_feature(self):
		self.fixture.act_as()
		with self.assertRaises(frappe.ValidationError):
			pos.get_pos_context(self.business, self.branch)

	def test_unknown_terminal_and_missing_key_are_rejected(self):
		frappe.set_user("Administrator")
		self.set_features(enable_pos=1, enable_billing=1)
		self.fixture.act_as()
		with self.assertRaises(frappe.ValidationError):
			pos.create_sale(self.business, self.branch, "x", "[]", "[]", "short")
		with self.assertRaises(frappe.PermissionError):
			pos.create_sale(self.business, self.branch, "x", "[]", "[]", "k" * 32)


class TestGymPosSale(FrappeTestCase):
	def setUp(self):
		from gym_management.tests import test_desk_cash

		self.cash = test_desk_cash.TestDeskCash()
		self.cash.setUp()
		self.addCleanup(self.cash.doCleanups)
		self.business, self.branch, self.terminal = self.cash.business, self.cash.branch, self.cash.terminal
		sub = frappe.get_doc("FacturADA Business Subscription", {"business": self.business})
		sub.enable_inventory = 1
		sub.save()
		self.item = frappe.get_doc(
			{
				"doctype": "FacturADA Lite Item",
				"business": self.business,
				"item_code": "AGUA-1",
				"item_name": "Agua 500ml",
				"item_type": "Producto",
				"standard_rate": 1.5,
				"tax_rate": 0,
				"track_stock": 1,
				"current_stock": 10,
			}
		).insert()
		self.key = "k" * 32
		self.opened = False
		self.cash.payments.fixture.act_as()

	def sell(self, qty=2, key=None, amount=3, auto_open=True):
		if auto_open and not self.opened:
			self.open_cash()
		return pos.create_sale(
			self.business,
			self.branch,
			self.terminal,
			[{"item": self.item.name, "qty": qty, "rate": 0}],
			[{"payment_code": "01", "amount": amount}],
			key or self.key,
		)

	def stock(self):
		return frappe.db.get_value("FacturADA Lite Item", self.item.name, "current_stock")

	def test_sale_uses_server_price_moves_stock_and_retry_is_idempotent(self):
		sale = self.sell()
		self.assertEqual(sale["status"], "Cobrada")
		# The client sent rate 0: the price comes from the catalog.
		self.assertEqual(sale["total"], 3)
		self.assertEqual(self.stock(), 8)
		self.assertEqual(self.sell()["name"], sale["name"])
		self.assertEqual(self.stock(), 8)
		self.assertEqual(
			len(frappe.get_all("FacturADA POS Sale Note", {"gym_request_key": self.key})), 1
		)

	def test_underpayment_is_rejected_without_moving_stock(self):
		with self.assertRaises(frappe.ValidationError):
			self.sell(amount=1)
		self.assertEqual(self.stock(), 10)

	def test_products_are_listed_and_cancel_needs_manager_permission(self):
		found = pos.search_products(self.business, self.branch, "agua")
		self.assertEqual([row["item_code"] for row in found], ["AGUA-1"])
		sale = self.sell()
		self.assertEqual(len(pos.list_sales(self.business, self.branch, sale["posting_date"], sale["posting_date"])["data"]), 1)
		with self.assertRaises(frappe.PermissionError):
			pos.cancel_sale(self.business, self.branch, sale["name"])
		frappe.set_user("Administrator")
		self.assertEqual(pos.cancel_sale(self.business, self.branch, sale["name"])["status"], "Anulada")
		self.assertEqual(self.stock(), 10)

	def make_customer(self):
		return frappe.get_doc(
			{
				"doctype": "FacturADA Lite Customer",
				"business": self.business,
				"customer_name": "CONSUMIDOR FINAL",
				"identification_type": "Consumidor Final",
				"identification_number": "9999999999999",
			}
		).insert()

	def test_reception_cannot_invoice_or_search_customers(self):
		sale = self.sell()
		with self.assertRaises(frappe.PermissionError):
			pos.invoice_sale(self.business, self.branch, sale["name"], "x")
		with self.assertRaises(frappe.PermissionError):
			pos.search_customers(self.business, self.branch, "con")

	def test_invoice_links_customer_and_delegates_emission_once(self):
		from unittest import mock

		sale = self.sell()
		frappe.set_user("Administrator")
		customer = self.make_customer()
		with mock.patch("gym_management.pos.invoice_pos_sale_note") as lite:
			with self.assertRaises(frappe.ValidationError):
				pos.invoice_sale(self.business, self.branch, sale["name"], None)
			view = pos.invoice_sale(self.business, self.branch, sale["name"], customer.name)
		lite.assert_called_once_with(sale["name"], self.business)
		self.assertEqual(view["customer"]["name"], customer.name)
		found = pos.search_customers(self.business, self.branch, "CONSUMIDOR")
		self.assertEqual([row["name"] for row in found], [customer.name])

	def test_query_without_invoice_and_cancelled_sale_cannot_be_invoiced(self):
		sale = self.sell()
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			pos.query_sale_invoice(self.business, self.branch, sale["name"])
		pos.cancel_sale(self.business, self.branch, sale["name"])
		with self.assertRaises(frappe.ValidationError):
			pos.invoice_sale(self.business, self.branch, sale["name"], self.make_customer().name)

	def open_cash(self):
		from gym_management.api.cash import open_cash

		frappe.set_user("Administrator")
		opening = open_cash(self.business, self.branch, self.terminal, 10, user=self.cash.user)
		self.opened = True
		self.cash.payments.fixture.act_as()
		return opening

	def test_cash_sale_needs_open_cash_and_change_does_not_inflate_the_till(self):
		from gym_management.api.cash import get_cash_context, get_cash_summary

		with self.assertRaises(frappe.ValidationError):
			self.sell(auto_open=False)
		sale = self.sell(amount=5)
		self.assertEqual(sale["change_amount"], 2)
		self.assertEqual(sale["paid_amount"], 3)
		opening = get_cash_context(self.business, self.branch)["opening"]["name"]
		frappe.set_user("Administrator")
		summary = get_cash_summary(self.business, self.branch, opening, user=self.cash.user)
		self.assertEqual(summary["cash_system"], 13)

	def test_split_payment_and_change_only_from_cash(self):
		self.open_cash()
		pay = lambda *rows: pos.create_sale(  # noqa: E731
			self.business,
			self.branch,
			self.terminal,
			[{"item": self.item.name, "qty": 2}],
			list(rows),
			frappe.generate_hash(length=32),
		)
		sale = pay({"payment_code": "01", "amount": 1}, {"payment_code": "19", "amount": 2})
		self.assertEqual(sale["paid_amount"], 3)
		with self.assertRaises(frappe.ValidationError):
			pay({"payment_code": "01", "amount": 1}, {"payment_code": "19", "amount": 4})
		with self.assertRaises(frappe.ValidationError):
			pay({"payment_code": "99", "amount": 3})

	def test_customer_is_created_once_and_requires_fiscal_permissions(self):
		payload = {
			"customer_name": "CONSUMIDOR FINAL",
			"identification_type": "Consumidor Final",
			"identification_number": "9999999999999",
		}
		with self.assertRaises(frappe.PermissionError):
			pos.create_customer(self.business, self.branch, payload)
		frappe.set_user("Administrator")
		first = pos.create_customer(self.business, self.branch, payload)
		self.assertEqual(pos.create_customer(self.business, self.branch, payload)["name"], first["name"])

	def test_income_report_counts_product_sales_without_change(self):
		from gym_management.operations import income_report

		self.sell(amount=5)
		frappe.set_user("Administrator")
		today = frappe.utils.nowdate()
		report = income_report(self.business, today, today, self.branch)
		self.assertEqual({row.payment_method: row.amount for row in report["products"]}, {"Efectivo": 3})
		self.assertEqual(report["totals"]["products"], 3)

	def test_credit_note_is_one_attempt_scoped_and_needs_a_reason(self):
		from unittest import mock

		sale = self.sell()
		with self.assertRaises(frappe.PermissionError):
			pos.credit_note_sale(self.business, self.branch, sale["name"], "Devolución")
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			pos.credit_note_sale(self.business, self.branch, sale["name"], "Devolución")  # not invoiced
		none = {"state": "NONE", "documents": []}
		with mock.patch("gym_management.pos._invoice_for", return_value="INV-1"), mock.patch(
			"gym_management.pos._credit_state", return_value=none
		), mock.patch("facturada_lite.api.invoice.create_credit_note_from_invoice") as lite:
			with self.assertRaises(frappe.ValidationError):
				pos.credit_note_sale(self.business, self.branch, sale["name"], "  ")
			pos.credit_note_sale(self.business, self.branch, sale["name"], "Producto defectuoso")
			lite.assert_called_once_with("INV-1", "Producto defectuoso")
		pending = {"state": "PENDING", "documents": [{"name": "NC-1", "status": "Pendiente"}]}
		with mock.patch("gym_management.pos._invoice_for", return_value="INV-1"), mock.patch(
			"gym_management.pos._credit_state", return_value=pending
		), mock.patch("facturada_lite.api.invoice.create_credit_note_from_invoice") as lite, mock.patch(
			"facturada_lite.api.invoice.refresh_emission_status"
		) as refresh:
			with self.assertRaises(frappe.ValidationError):
				pos.credit_note_sale(self.business, self.branch, sale["name"], "Otra vez")
			lite.assert_not_called()
			pos.query_sale_credit_note(self.business, self.branch, sale["name"])
			refresh.assert_called_once_with("NC-1")

	def test_credit_state_reads_lites_real_summary(self):
		invoice = frappe.get_doc(
			{
				"doctype": "FacturADA Lite Invoice",
				"business": self.business,
				"document_type": "Factura",
				"status": "Autorizada",
				"grand_total": 3,
				"currency": "USD",
				"environment": "Pruebas",
			}
		)
		invoice.flags.ignore_validate = True
		invoice.flags.ignore_mandatory = True
		invoice.insert(ignore_permissions=True)
		self.assertEqual(pos._credit_state(invoice.name), {"state": "NONE", "documents": []})
		note = frappe.get_doc(
			{
				"doctype": "FacturADA Lite Invoice",
				"business": self.business,
				"document_type": "Nota de Credito",
				"related_invoice": invoice.name,
				"status": "Autorizada",
				"authorization_status": "AUTORIZADO",
				"grand_total": 3,
				"currency": "USD",
				"environment": "Pruebas",
			}
		)
		note.flags.ignore_validate = True
		note.flags.ignore_mandatory = True
		note.insert(ignore_permissions=True)
		state = pos._credit_state(invoice.name)
		self.assertEqual(state["state"], "FULL")
		self.assertEqual([row["name"] for row in state["documents"]], [note.name])

	def test_a_service_can_be_sold_without_moving_stock(self):
		pass_ = frappe.get_doc(
			{
				"doctype": "FacturADA Lite Item",
				"business": self.business,
				"item_code": "PASE-DIA",
				"item_name": "Pase por día",
				"item_type": "Servicio",
				"standard_rate": 3,
				"tax_rate": 0,
			}
		).insert(ignore_permissions=True)
		self.open_cash()
		found = pos.search_products(self.business, self.branch, "pase")
		self.assertEqual([row["item_type"] for row in found], ["Servicio"])
		sale = pos.create_sale(
			self.business,
			self.branch,
			self.terminal,
			[{"item": pass_.name, "qty": 1}],
			[{"payment_code": "01", "amount": 3}],
			"s" * 32,
		)
		self.assertEqual((sale["status"], sale["total"]), ("Cobrada", 3))
		self.assertEqual(self.stock(), 10)
