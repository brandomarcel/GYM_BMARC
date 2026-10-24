"""Gym product catalog and stock: permissions, scoping, validation and stock arithmetic."""

import json

import frappe
from frappe.tests.utils import FrappeTestCase

from gym_management import products


class TestGymProducts(FrappeTestCase):
	def setUp(self):
		from gym_management.tests import test_desk_cash

		self.cash = test_desk_cash.TestDeskCash()
		self.cash.setUp()
		self.addCleanup(self.cash.doCleanups)
		self.business, self.branch, self.terminal = self.cash.business, self.cash.branch, self.cash.terminal
		sub = frappe.get_doc("FacturADA Business Subscription", {"business": self.business})
		sub.enable_inventory = 1
		sub.save()
		frappe.set_user("Administrator")

	def create(self, **values):
		payload = {
			"item_code": "agua-1",
			"item_name": "Agua 500ml",
			"standard_rate": 1.5,
			"tax_rate": 0,
			"track_stock": 1,
			**values,
		}
		return products.save_product(self.business, self.branch, json.dumps(payload))

	def test_reception_cannot_manage_catalog_or_stock(self):
		self.cash.payments.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			self.create()
		with self.assertRaises(frappe.PermissionError):
			products.list_products(self.business, self.branch)

	def test_create_edit_search_and_duplicates(self):
		product = self.create()
		self.assertEqual(product["item_code"], "AGUA-1")
		self.assertEqual(product["current_stock"], 0)
		with self.assertRaises(frappe.ValidationError):
			self.create()
		with self.assertRaises(frappe.ValidationError):
			self.create(item_code="neg", standard_rate=-1)
		edited = products.save_product(
			self.business, self.branch, json.dumps({"standard_rate": 2, "status": "Inactivo"}), product["name"]
		)
		self.assertEqual((edited["standard_rate"], edited["status"]), (2, "Inactivo"))
		self.assertEqual(products.list_products(self.business, self.branch, "agua", "Activo")["data"], [])
		found = products.list_products(self.business, self.branch, "agua")["data"]
		self.assertEqual([row["item_code"] for row in found], ["AGUA-1"])

	def test_stock_movements_follow_entry_exit_and_adjustment(self):
		product = self.create()
		entry = products.adjust_stock(self.business, self.branch, product["name"], "Entrada", 10, "Compra")
		self.assertEqual(entry["product"]["current_stock"], 10)
		out = products.adjust_stock(self.business, self.branch, product["name"], "Salida", 3, "Consumo")
		self.assertEqual(out["product"]["current_stock"], 7)
		adjusted = products.adjust_stock(self.business, self.branch, product["name"], "Ajuste", 4, "Conteo")
		self.assertEqual(adjusted["product"]["current_stock"], 4)
		history = products.list_movements(self.business, self.branch, product["name"])
		self.assertEqual([row["movement_type"] for row in history], ["Ajuste", "Salida", "Entrada"])
		with self.assertRaises(frappe.ValidationError):
			products.adjust_stock(self.business, self.branch, product["name"], "Entrada", 1, "  ")
		with self.assertRaises(frappe.ValidationError):
			products.adjust_stock(self.business, self.branch, product["name"], "Entrada", 0, "Nada")

	def test_stock_needs_tracking_and_cannot_be_turned_off_with_units(self):
		untracked = self.create(item_code="svc-1", track_stock=0)
		with self.assertRaises(frappe.ValidationError):
			products.adjust_stock(self.business, self.branch, untracked["name"], "Entrada", 1, "x")
		tracked = self.create(item_code="trk-1")
		products.adjust_stock(self.business, self.branch, tracked["name"], "Entrada", 2, "Inicial")
		with self.assertRaises(frappe.ValidationError):
			products.save_product(self.business, self.branch, json.dumps({"track_stock": 0}), tracked["name"])

	def test_products_of_another_business_are_rejected(self):
		other = self.cash.payments.fixture.businesses[1].name
		foreign = frappe.get_doc(
			{
				"doctype": "FacturADA Lite Item",
				"business": other,
				"item_code": "X-1",
				"item_name": "Ajeno",
				"item_type": "Producto",
			}
		).insert()
		with self.assertRaises(frappe.PermissionError):
			products.save_product(self.business, self.branch, json.dumps({"item_name": "Robo"}), foreign.name)
		with self.assertRaises(frappe.PermissionError):
			products.adjust_stock(self.business, self.branch, foreign.name, "Entrada", 1, "x")

	def test_services_such_as_day_passes_have_no_stock_and_are_listed(self):
		service = self.create(item_code="pase-dia", item_name="Pase por día", item_type="Servicio", track_stock=1)
		self.assertEqual((service["item_type"], service["track_stock"]), ("Servicio", 0))
		with self.assertRaises(frappe.ValidationError):
			products.adjust_stock(self.business, self.branch, service["name"], "Entrada", 1, "x")
		with self.assertRaises(frappe.ValidationError):
			self.create(item_code="otro", item_type="Otro")
		self.assertIn("PASE-DIA", [r["item_code"] for r in products.list_products(self.business, self.branch)["data"]])
