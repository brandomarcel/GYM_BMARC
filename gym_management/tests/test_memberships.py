import uuid
from unittest.mock import patch

import frappe
from frappe.client import get, get_list
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, get_datetime, getdate, nowdate

from gym_management.api.memberships import approve_credit, check_access, create_membership, record_attendance
from gym_management.membership_rules import end_date
from gym_management.tests import test_business_isolation


class TestMemberships(FrappeTestCase):
	def setUp(self):
		self.fixture = test_business_isolation.TestBusinessIsolation()
		self.fixture.setUp()
		self.addCleanup(self.fixture.doCleanups)
		self.business = self.fixture.businesses[0].name
		self.branch = self.fixture.branches[0].name
		self.member = self.fixture.members[0].name

	def plan(self, **values):
		return frappe.get_doc(
			{
				"doctype": "GYM Membership Plan",
				"business": self.business,
				"plan_code": uuid.uuid4().hex[:10],
				"plan_name": "Plan de prueba",
				"duration": 1,
				"duration_unit": "Meses",
				"price": 30,
				"currency": "USD",
				**values,
			}
		).insert()

	def contract(self, plan=None, submit=True, **values):
		doc = frappe.get_doc(
			{
				"doctype": "GYM Membership",
				"business": self.business,
				"origin_branch": self.branch,
				"member": self.member,
				"plan": (plan or self.plan()).name,
				"start_date": nowdate(),
				**values,
			}
		).insert()
		return doc.submit() if submit else doc

	def test_calendar_boundaries(self):
		self.assertEqual(end_date("2028-02-01", 1, "Meses"), getdate("2028-02-29"))
		self.assertEqual(end_date("2027-02-01", 1, "Meses"), getdate("2027-02-28"))
		self.assertEqual(end_date("2026-01-31", 1, "Meses"), getdate("2026-02-27"))
		self.assertEqual(end_date("2026-10-17", 1, "Dias"), getdate("2026-10-17"))

	def test_contract_copies_server_policy_and_preserves_history(self):
		plan = self.plan()
		contract = self.contract(plan, price=1, total=1, end_date="2099-01-01")
		self.assertEqual(contract.total, 30)
		self.assertNotEqual(getdate(contract.end_date), getdate("2099-01-01"))
		plan.price = 99
		plan.save()
		contract.reload()
		self.assertEqual(contract.price, 30)
		contract.price = 1
		with self.assertRaises((frappe.ValidationError, frappe.PermissionError)):
			contract.save()

	def test_overlapping_contracts_are_rejected(self):
		plan = self.plan()
		self.contract(plan)
		with self.assertRaises(frappe.ValidationError):
			self.contract(plan)

	def test_continuous_renewal_and_return_start(self):
		plan = self.plan(renewal_mode="Continua")
		old = self.contract(plan)
		renewed = self.contract(plan, previous_membership=old.name)
		self.assertEqual(getdate(renewed.start_date), getdate(add_days(old.end_date, 1)))
		plan.renewal_mode = "Desde regreso"
		plan.save()
		returned_date = add_days(renewed.end_date, 15)
		returned = self.contract(plan, previous_membership=renewed.name, start_date=returned_date)
		self.assertEqual(getdate(returned.start_date), getdate(returned_date))

	def test_free_and_unpaid_access_and_immutable_attendance(self):
		self.contract(self.plan(price=0))
		self.fixture.act_as()
		access = check_access(self.business, self.branch, self.member)
		self.assertEqual(access["result"], "Permitido")
		first = record_attendance(self.business, self.branch, self.member, "same-request")
		second = record_attendance(self.business, self.branch, self.member, "same-request")
		self.assertEqual(first["name"], second["name"])
		doc = frappe.get_doc("GYM Attendance", first["name"])
		doc.reason = "Alterado"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_allowed_attendance_returns_reception_context(self):
		contract = self.contract(self.plan(price=0, plan_name="Plan recepción"))
		self.fixture.act_as()
		with patch("gym_management.api.memberships.has_business_permission", return_value=True):
			first = record_attendance(self.business, self.branch, self.member, "context-access")
		self.assertEqual(first["result"], "Permitido")
		self.assertEqual(first["membership"], contract.name)
		self.assertEqual(first["member_name"], frappe.db.get_value("GYM Member", self.member, "full_name"))
		self.assertEqual(first["plan_name"], "Plan recepción")
		self.assertEqual(getdate(first["end_date"]), getdate(contract.end_date))
		self.assertEqual(first["outstanding"], 0)
		with patch("gym_management.api.memberships.has_business_permission", return_value=False):
			retry = record_attendance(self.business, self.branch, self.member, "context-access")
		self.assertEqual(retry["name"], first["name"])
		self.assertEqual(retry["plan_name"], "Plan recepción")
		self.assertNotIn("outstanding", retry)

	def test_attendance_is_allowed_on_membership_start_date(self):
		contract = self.contract(
			self.plan(price=0, duration=2, duration_unit="Dias"), start_date=add_days(nowdate(), 2)
		)
		self.fixture.act_as()
		first_day = getdate(contract.start_date)
		recorded_at = get_datetime(f"{first_day} 12:00:00")
		with (
			patch("gym_management.api.memberships.nowdate", return_value=str(first_day)),
			patch(
				"gym_management.gym_bmarc.doctype.gym_attendance.gym_attendance.now_datetime",
				return_value=recorded_at,
			),
		):
			result = record_attendance(self.business, self.branch, self.member, "first-day-access")
		self.assertEqual(result["result"], "Permitido")
		doc = frappe.get_doc("GYM Attendance", result["name"])
		self.assertEqual(doc.result, "Permitido")
		self.assertEqual(doc.reason, "Membresía habilitada")
		self.assertEqual(doc.membership, contract.name)
		self.assertEqual(doc.member, self.member)
		self.assertEqual(doc.branch, self.branch)
		self.assertEqual(get_datetime(doc.recorded_at), recorded_at)
		self.assertEqual(doc.recorded_by, frappe.session.user)

	def test_attendance_is_denied_the_day_before_membership_start_date(self):
		contract = self.contract(
			self.plan(price=0, duration=2, duration_unit="Dias"), start_date=add_days(nowdate(), 2)
		)
		self.fixture.act_as()
		day_before = add_days(contract.start_date, -1)
		recorded_at = get_datetime(f"{day_before} 12:00:00")
		with (
			patch("gym_management.api.memberships.nowdate", return_value=str(day_before)),
			patch(
				"gym_management.gym_bmarc.doctype.gym_attendance.gym_attendance.now_datetime",
				return_value=recorded_at,
			),
		):
			result = record_attendance(self.business, self.branch, self.member, "before-start-access")
		self.assertEqual(result["result"], "Denegado")
		doc = frappe.get_doc("GYM Attendance", result["name"])
		self.assertEqual(doc.result, "Denegado")
		self.assertEqual(doc.reason, "Sin membresía vigente")
		self.assertFalse(doc.membership)
		self.assertEqual(doc.member, self.member)
		self.assertEqual(doc.branch, self.branch)
		self.assertEqual(get_datetime(doc.recorded_at), recorded_at)
		self.assertEqual(doc.recorded_by, frappe.session.user)

	def test_attendance_is_allowed_on_membership_end_date(self):
		# A free plan isolates date eligibility from payment conditions.
		contract = self.contract(self.plan(price=0, duration=2, duration_unit="Dias"))
		self.fixture.act_as()
		last_day = getdate(contract.end_date)
		recorded_at = get_datetime(f"{last_day} 12:00:00")
		with (
			patch("gym_management.api.memberships.nowdate", return_value=str(last_day)),
			patch(
				"gym_management.gym_bmarc.doctype.gym_attendance.gym_attendance.now_datetime",
				return_value=recorded_at,
			),
		):
			result = record_attendance(self.business, self.branch, self.member, "last-day-access")
		self.assertEqual(result["result"], "Permitido")
		doc = frappe.get_doc("GYM Attendance", result["name"])
		self.assertEqual(doc.result, "Permitido")
		self.assertEqual(doc.reason, "Membresía habilitada")
		self.assertEqual(doc.membership, contract.name)
		self.assertEqual(get_datetime(doc.recorded_at), recorded_at)
		self.assertEqual(doc.recorded_by, frappe.session.user)

	def test_attendance_is_denied_the_day_after_membership_end_date(self):
		contract = self.contract(self.plan(price=0, duration=2, duration_unit="Dias"))
		self.fixture.act_as()
		next_day = add_days(contract.end_date, 1)
		recorded_at = get_datetime(f"{next_day} 12:00:00")
		with (
			patch("gym_management.api.memberships.nowdate", return_value=str(next_day)),
			patch(
				"gym_management.gym_bmarc.doctype.gym_attendance.gym_attendance.now_datetime",
				return_value=recorded_at,
			),
		):
			result = record_attendance(self.business, self.branch, self.member, "expired-access")
		self.assertEqual(result["result"], "Denegado")
		doc = frappe.get_doc("GYM Attendance", result["name"])
		self.assertEqual(doc.result, "Denegado")
		self.assertEqual(doc.reason, "Sin membresía vigente")
		self.assertFalse(doc.membership)
		self.assertEqual(get_datetime(doc.recorded_at), recorded_at)
		self.assertEqual(doc.recorded_by, frappe.session.user)

	def test_attendance_without_membership_records_denial(self):
		self.assertFalse(frappe.db.exists("GYM Membership", {"member": self.member}))
		self.fixture.act_as()
		result = record_attendance(self.business, self.branch, self.member, "no-membership-access")
		self.assertEqual(result["result"], "Denegado")
		doc = frappe.get_doc("GYM Attendance", result["name"])
		self.assertEqual(doc.result, "Denegado")
		self.assertEqual(doc.reason, "Sin membresía vigente")
		self.assertFalse(doc.membership)
		self.assertEqual(doc.member, self.member)
		self.assertEqual(doc.branch, self.branch)
		self.assertEqual(doc.recorded_by, frappe.session.user)
		self.assertIsNotNone(doc.recorded_at)

	def test_cancelled_membership_denies_access_and_preserves_prior_attendance(self):
		contract = self.contract(self.plan(price=0))
		self.fixture.act_as()
		before = record_attendance(self.business, self.branch, self.member, "before-cancel-access")
		self.assertEqual(before["result"], "Permitido")
		frappe.set_user("Administrator")
		contract.cancel()
		self.assertEqual(frappe.db.get_value("GYM Membership", contract.name, "docstatus"), 2)
		self.fixture.act_as()
		after = record_attendance(self.business, self.branch, self.member, "after-cancel-access")
		self.assertEqual(after["result"], "Denegado")
		self.assertNotEqual(before["name"], after["name"])
		doc = frappe.get_doc("GYM Attendance", after["name"])
		self.assertEqual(doc.result, "Denegado")
		self.assertEqual(doc.reason, "Sin membresía vigente")
		self.assertFalse(doc.membership)
		self.assertEqual(doc.member, self.member)
		self.assertEqual(doc.branch, self.branch)
		self.assertEqual(doc.recorded_by, frappe.session.user)
		self.assertIsNotNone(doc.recorded_at)
		previous = frappe.get_doc("GYM Attendance", before["name"])
		self.assertEqual(previous.result, "Permitido")
		self.assertEqual(previous.membership, contract.name)

	def test_credit_needs_explicit_authorization(self):
		contract = self.contract(self.plan(payment_policy="Credito"))
		self.fixture.act_as()
		self.assertEqual(check_access(self.business, self.branch, self.member)["result"], "Denegado")
		with self.assertRaises(frappe.PermissionError):
			approve_credit(contract.name, "No autorizado")
		frappe.set_user("Administrator")
		approve_credit(contract.name, "Crédito aprobado para prueba")
		self.fixture.act_as()
		self.assertEqual(check_access(self.business, self.branch, self.member)["result"], "Permitido")

	def test_wrong_business_branch_and_member_are_rejected(self):
		with self.assertRaises(frappe.PermissionError):
			self.plan(access_mode="Varias sedes", branches=[{"branch": self.fixture.branches[1].name}])
		with self.assertRaises(frappe.PermissionError):
			self.contract(member=self.fixture.members[1].name)
		self.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			check_access(
				self.fixture.businesses[1].name, self.fixture.branches[1].name, self.fixture.members[1].name
			)

	def test_catalog_and_contract_permissions(self):
		plan = self.plan()
		own = self.contract(plan)
		self.fixture.act_as()
		self.assertEqual(get("GYM Membership", own.name).name, own.name)
		self.assertEqual(len(get_list("GYM Membership", fields=["name"])), 1)
		plan.price = 1
		with self.assertRaises(frappe.PermissionError):
			plan.save()
		with self.assertRaises(frappe.PermissionError):
			own.cancel()

	def test_creation_retries_do_not_duplicate_or_change_request(self):
		plan = self.plan()
		payload = {
			"business": self.business,
			"member": self.member,
			"origin_branch": self.branch,
			"plan": plan.name,
			"start_date": nowdate(),
			"request_key": "create-contract",
		}
		self.fixture.act_as()
		first = create_membership(payload)
		second = create_membership(payload)
		self.assertEqual(first["name"], second["name"])
		with self.assertRaises(frappe.ValidationError):
			create_membership({**payload, "start_date": add_days(nowdate(), 1)})

	def test_multisite_access_does_not_expose_full_foreign_branch_member(self):
		contract = self.contract(self.plan(price=0, access_mode="Todas las sedes"))
		assignment = frappe.get_doc(
			"GYM Branch User", {"branch": self.branch, "user": self.fixture.users[0].name}
		)
		assignment.status = "Inactivo"
		assignment.save()
		frappe.get_doc(
			{
				"doctype": "GYM Branch User",
				"business": self.business,
				"branch": self.fixture.other_branch.name,
				"user": self.fixture.users[0].name,
			}
		).insert()
		self.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			get("GYM Member", self.member)
		result = record_attendance(self.business, self.fixture.other_branch.name, self.member, "multisede")
		self.assertEqual(result["result"], "Permitido")
		self.assertEqual(result["membership"], contract.name)

	def test_unpaid_contract_fails_closed(self):
		self.contract()
		self.fixture.act_as()
		self.assertEqual(check_access(self.business, self.branch, self.member)["result"], "Denegado")
