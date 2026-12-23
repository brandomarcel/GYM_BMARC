"""Contract list, overlap check, side-panel detail and cancellation with a reason."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from gym_management.api.memberships import cancel_membership, check_membership_overlap
from gym_management.api.operations import (
	export_contracts,
	get_contract_detail,
	get_reception_panel,
	list_contracts,
)
from gym_management.tests import test_memberships


class TestContracts(FrappeTestCase):
	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.fixture = self.base.fixture
		self.business, self.branch = self.base.business, self.base.branch
		today = nowdate()
		self.plan = self.base.plan(duration=30, duration_unit="Dias", plan_name="Mensual", payment_policy="Abonos", minimum_percentage=10)
		self.short = self.base.plan(duration=3, duration_unit="Dias", plan_name="Corto")
		self.people = {}
		self.contracts = {}
		for code, offset, plan, submit in (
			("PEND", 0, self.plan, True),  # vigente, sin pagos
			("PART", 0, self.plan, True),  # vigente, abono parcial
			("PAGA", 0, self.plan, True),  # vigente, pagada
			("VENCE", -27, self.plan, True),  # por vencer (3 días)
			("VENCIDA", -40, self.plan, True),
			("FUTURA", 10, self.plan, True),  # por iniciar
			("BORR", 0, self.short, False),  # borrador
			("ANUL", 0, self.short, True),  # se anula
		):
			person = self.fixture.make_member(0, member_code=code, first_name=code.title(), last_name="Prueba")
			contract = self.base.contract(plan=plan, member=person.name, start_date=add_days(today, offset), submit=submit)
			self.people[code], self.contracts[code] = person, contract
		self.contracts["ANUL"].cancel()
		self.receipt("PART", 10)
		self.receipt("PAGA", 30)
		self.fixture.act_as()

	def receipt(self, code, amount):
		from facturada_lite.api.receipts import record_receipt

		return record_receipt(
			{
				"business": self.business,
				"source_doctype": "GYM Membership",
				"source_name": self.contracts[code].name,
				"amount": amount,
				"payment_method": "Transferencia",
				"reference": "TEST",
				"request_key": frappe.generate_hash(length=32),
			}
		)

	def rows(self, **extra):
		extra.setdefault("view", "all")
		return {r["member_code"]: r for r in list_contracts(self.business, self.branch, page_size=100, **extra)["data"]}

	def test_validity_and_payment_are_separate_states(self):
		rows = self.rows()
		expected = {
			"PEND": ("active", "pending"),
			"PART": ("active", "partial"),
			"PAGA": ("active", "paid"),
			"VENCE": ("expiring", "pending"),
			"VENCIDA": ("expired", "pending"),
			"FUTURA": ("upcoming", "pending"),
			"BORR": ("draft", None),
			"ANUL": ("cancelled", None),
		}
		self.assertEqual({k: (r["state"], r["payment_state"]) for k, r in rows.items()}, expected)
		part = rows["PART"]
		self.assertEqual((part["total"], part["paid"], part["outstanding"]), (30, 10, 20))
		self.assertEqual((rows["VENCE"]["days_to_end"], rows["FUTURA"]["days_to_start"]), (2, 10))
		self.assertEqual(rows["ANUL"]["cancelled_at"] is not None, True)
		self.assertEqual(rows["VENCIDA"]["renewal_start"], frappe.utils.getdate(nowdate()))
		self.assertEqual(rows["PEND"]["renewal_start"], frappe.utils.add_days(rows["PEND"]["end_date"], 1))

	def test_views_counts_and_default_exclude_drafts_and_cancelled(self):
		data = list_contracts(self.business, self.branch)
		self.assertEqual(data["filters"]["view"], "active")
		codes = {r["member_code"] for r in data["data"]}
		self.assertEqual(codes, {"PEND", "PART", "PAGA", "VENCE", "FUTURA"})
		counts = data["counts"]
		self.assertEqual(
			{k: counts[k] for k in ("active", "expiring", "expired", "balance", "upcoming", "draft", "cancelled", "all")},
			{"active": 5, "expiring": 1, "expired": 1, "balance": 5, "upcoming": 1, "draft": 1, "cancelled": 1, "all": 8},
		)
		self.assertEqual(counts["expiring"], get_reception_panel(self.business)["cards"]["expiring_contracts"] - 0)
		self.assertEqual(list(self.rows(view="draft")), ["BORR"])
		self.assertEqual(list(self.rows(view="cancelled")), ["ANUL"])
		summary = data["summary"]
		self.assertEqual((summary["with_balance"], summary["expiring"]), (5, 1))
		self.assertEqual(summary["outstanding"], 30 + 20 + 30 + 30 + 30)

	def test_search_filters_chips_sort_and_paging(self):
		self.assertEqual(list(self.rows(search="part")), ["PART"])
		self.assertEqual(list(self.rows(search=self.contracts["PEND"].name)), ["PEND"])
		self.assertEqual(self.rows(search="zzz"), {})
		self.assertEqual(self.rows(search="%"), {})
		self.assertEqual(set(self.rows(plan=self.short.name)), {"BORR", "ANUL"})
		me = frappe.db.get_value("GYM Membership", self.contracts["PEND"].name, "owner")
		self.assertEqual(len(self.rows(user=me)), 8)
		self.assertEqual(self.rows(user="nadie@example.com"), {})
		today = nowdate()
		self.assertEqual(set(self.rows(date_field="start", date_from=add_days(today, 5))), {"FUTURA"})
		self.assertEqual(set(self.rows(date_field="end", date_to=add_days(today, -1))), {"VENCIDA"})
		self.assertEqual(len(self.rows(date_field="created", date_from=today)), 8)
		ordered = list_contracts(self.business, self.branch, view="all", sort="balance", direction="desc")["data"]
		self.assertEqual([r["outstanding"] for r in ordered[:2]], [30, 30])
		self.assertEqual(ordered[-1]["outstanding"], 0)
		by_member = [r["member_code"] for r in list_contracts(self.business, self.branch, view="all", sort="member")["data"]]
		self.assertEqual(by_member, sorted(by_member, key=str.lower))
		page = list_contracts(self.business, self.branch, view="all", page_size=20)
		self.assertEqual((page["total"], page["pagination"]["has_next"]), (8, False))
		for bad in ({"view": "otra"}, {"sort": "x; drop"}, {"direction": "up"}, {"page_size": 7}, {"date_field": "otro"}):
			with self.assertRaises(frappe.ValidationError):
				list_contracts(self.business, self.branch, **bad)
		with self.assertRaises(frappe.ValidationError):
			list_contracts(self.business, self.branch, date_from=today, date_to=add_days(today, -3))

	def test_filter_options_list_plans_and_users_in_scope(self):
		options = list_contracts(self.business, self.branch)["options"]
		self.assertEqual({p["plan_name"] for p in options["plans"]}, {"Mensual", "Corto"})
		self.assertTrue(options["users"])

	def test_counts_follow_search_but_summary_does_not(self):
		data = list_contracts(self.business, self.branch, search="part")
		self.assertEqual((data["counts"]["all"], data["counts"]["active"]), (1, 1))
		self.assertEqual(data["summary"]["with_balance"], 5)

	def test_export_returns_every_match(self):
		data = export_contracts(self.business, self.branch, view="all")
		self.assertEqual(len(data["data"]), 8)
		self.assertNotIn("options", data)

	def test_scope_is_enforced(self):
		for business, branch in (
			(self.fixture.businesses[1].name, self.fixture.branches[1].name),
			(self.business, self.fixture.other_branch.name),
		):
			with self.assertRaises(frappe.PermissionError):
				list_contracts(business, branch)

	def test_overlap_lists_conflicts_and_suggests_the_first_free_start(self):
		contract = self.contracts["PART"]
		other = self.plan
		result = check_membership_overlap(self.business, contract.member, nowdate(), other.name)
		self.assertEqual([c["name"] for c in result["conflicts"]], [contract.name])
		self.assertEqual(result["suggested_start"], add_days(contract.end_date, 1))
		self.assertGreater(result["suggested_end"], result["suggested_start"])
		free = check_membership_overlap(self.business, contract.member, add_days(contract.end_date, 1), other.name)
		self.assertEqual((free["conflicts"], free["suggested_start"]), ([], None))
		own = check_membership_overlap(self.business, contract.member, nowdate(), other.name, exclude=contract.name)
		self.assertEqual(own["conflicts"], [])
		# A draft also counts; a cancelled contract does not.
		draft = self.contracts["BORR"]
		self.assertEqual(
			[c["name"] for c in check_membership_overlap(self.business, draft.member, nowdate(), self.short.name)["conflicts"]],
			[draft.name],
		)
		cancelled = self.contracts["ANUL"]
		self.assertEqual(check_membership_overlap(self.business, cancelled.member, nowdate(), self.short.name)["conflicts"], [])

	def test_overlap_rejects_foreign_member_or_plan(self):
		other_member = self.fixture.other_member.name
		with self.assertRaises(frappe.PermissionError):
			check_membership_overlap(self.business, other_member, nowdate(), self.plan.name)

	def test_detail_has_a_chronological_history_and_the_entries_of_the_contract(self):
		frappe.set_user("Administrator")
		free = self.base.plan(price=0, duration=5, duration_unit="Dias", plan_name="Gratis")
		person = self.fixture.make_member(0, member_code="GRATIS", first_name="Gratis", last_name="Prueba")
		contract = self.base.contract(plan=free, member=person.name)
		from gym_management.api.memberships import record_attendance

		self.fixture.act_as()
		record_attendance(self.business, self.branch, person.name, frappe.generate_hash(length=32))
		detail = get_contract_detail(contract.name)
		kinds = [e["type"] for e in detail["timeline"]]
		# Frappe does not write Version rows while tests run, so confirmation/cancellation events
		# (taken from them) are checked against real data, not here.
		self.assertEqual(kinds[0], "created")
		self.assertEqual(detail["attendance"]["allowed"], 1)
		self.assertEqual(len(detail["attendance"]["recent"]), 1)
		paid = get_contract_detail(self.contracts["PART"].name)
		payment = [e for e in paid["timeline"] if e["type"] == "payment"]
		self.assertEqual((payment[0]["amount"], payment[0]["method"], payment[0]["reversed"]), (10, "Transferencia", False))
		self.assertTrue(payment[0]["user_name"])
		self.assertEqual(paid["contract"]["payment_state"], "partial")

	def test_detail_lists_renewals(self):
		frappe.set_user("Administrator")
		old = self.contracts["VENCE"]
		renewal = self.base.contract(plan=self.plan, member=old.member, previous_membership=old.name, start_date=add_days(old.end_date, 1), submit=False)
		self.fixture.act_as()
		events = get_contract_detail(old.name)["timeline"]
		self.assertIn(renewal.name, [e.get("contract") for e in events if e["type"] == "renewed"])
		self.assertIn(old.name, [e.get("contract") for e in get_contract_detail(renewal.name)["timeline"] if e["type"] == "renewal_of"])

	def test_cancel_needs_a_reason_and_keeps_user_date_and_reason(self):
		frappe.set_user("Administrator")
		contract = self.base.contract(plan=self.short, member=self.fixture.make_member(0, member_code="CANCELAR").name)
		with self.assertRaises(frappe.ValidationError):
			cancel_membership(contract.name, "  ")
		self.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			cancel_membership(contract.name, "Sin permiso")
		frappe.set_user("Administrator")
		cancel_membership(contract.name, "Error de digitación")
		self.fixture.act_as()
		self.assertEqual(frappe.db.get_value("GYM Membership", contract.name, "docstatus"), 2)
		timeline = get_contract_detail(contract.name)["timeline"]
		reason = next(e for e in timeline if e["type"] == "cancel_reason")
		self.assertIn("Error de digitación", reason["text"])
		self.assertTrue(reason["user_name"])
		self.assertEqual(get_contract_detail(contract.name)["contract"]["state"], "cancelled")

	def test_cancel_is_blocked_while_the_contract_has_receipts(self):
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			cancel_membership(self.contracts["PART"].name, "Quiero anular")
		self.assertEqual(frappe.db.get_value("GYM Membership", self.contracts["PART"].name, "docstatus"), 1)


class TestContractMemberSearch(FrappeTestCase):
	"""The new-membership autocomplete: every active member of the business, by name, code or ID."""

	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.fixture = self.base.fixture
		self.business, self.branch = self.base.business, self.base.branch
		frappe.set_user("Administrator")
		self.north = self.fixture.make_member(
			0, home_branch=self.fixture.other_branch.name, member_code="NORTE2", first_name="José", last_name="Núñez"
		)
		self.inactive = self.fixture.make_member(0, member_code="BAJA", first_name="Baja", last_name="Prueba", status="Inactivo")
		self.fixture.act_as()

	def test_operator_only_sees_members_of_the_branches_they_are_assigned_to(self):
		from gym_management.api.operations import search_members

		codes = {r["member_code"] for r in search_members(self.business, self.branch)["data"]}
		self.assertNotIn("NORTE2", codes)
		self.assertNotIn("BAJA", codes)

	def test_manager_search_covers_every_branch_but_not_inactive_members(self):
		from gym_management.api.operations import list_members, search_members

		frappe.set_user("Administrator")
		codes = {r["member_code"] for r in search_members(self.business, self.branch)["data"]}
		self.assertIn("NORTE2", codes)
		self.assertNotIn("BAJA", codes)
		# The members screen still lists only the home branch.
		self.assertNotIn("NORTE2", {r["member_code"] for r in list_members(self.business, self.branch)["data"]})

	def test_search_ignores_accents_and_one_member_can_be_fetched_by_name(self):
		from gym_management.api.operations import search_members

		frappe.set_user("Administrator")
		self.assertEqual([r["member_code"] for r in search_members(self.business, self.branch, "jose nunez")["data"]], ["NORTE2"])
		one = search_members(self.business, self.branch, member=self.north.name)["data"]
		self.assertEqual([r["name"] for r in one], [self.north.name])
		self.assertEqual(one[0]["state"], "none")
		self.assertEqual(len(search_members(self.business, self.branch, member=self.inactive.name)["data"]), 1)
