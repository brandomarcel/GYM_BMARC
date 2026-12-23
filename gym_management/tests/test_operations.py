"""Reception read models use real scope policy, receipts and attendance records."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from gym_management.api.memberships import record_attendance
from gym_management.api.operations import (
	get_dashboard_insights,
	get_onboarding,
	get_plan_catalog,
	get_reception_panel,
	export_members,
	list_attendance,
	list_members,
	list_memberships,
)
from gym_management.api.setup import get_setup_businesses, get_setup_checklist
from gym_management.tests import test_memberships


class TestOperations(FrappeTestCase):
	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.fixture = self.base.fixture
		self.business, self.branch = self.base.business, self.base.branch
		self.contract = self.base.contract(
			plan=self.base.plan(
				duration=3, duration_unit="Dias", payment_policy="Abonos", minimum_percentage=10
			)
		)

	def receipt(self, value=10):
		from facturada_lite.api.receipts import record_receipt

		return record_receipt(
			{
				"business": self.business,
				"source_doctype": "GYM Membership",
				"source_name": self.contract.name,
				"amount": value,
				"payment_method": "Transferencia",
				"reference": "TEST",
				"request_key": frappe.generate_hash(length=32),
			}
		)

	def history(self, **extra):
		return list_attendance(self.business, nowdate(), nowdate(), **extra)

	def attendance(self, **extra):
		return record_attendance(
			self.business, self.branch, self.base.member, frappe.generate_hash(length=32), **extra
		)

	def test_panel_counts_contracts_and_receipts_without_fiscal_permissions(self):
		self.receipt()
		self.attendance()
		self.fixture.act_as()
		data = get_reception_panel(self.business, self.branch)
		self.assertEqual(data["cards"]["active_contracts"], 1)
		self.assertEqual(data["cards"]["expiring_contracts"], 1)
		self.assertEqual(data["cards"]["outstanding"], 20)
		self.assertEqual(data["cards"]["entries_today"], 1)
		self.assertEqual(data["lists"]["with_balance"][0]["name"], self.contract.name)
		self.assertEqual(data["currency"], "USD")

	def test_attendance_keeps_denials_and_date_boundaries(self):
		self.attendance()
		self.receipt()
		self.attendance()
		old = self.attendance()
		frappe.db.set_value(
			"GYM Attendance", old["name"], "recorded_at", add_days(nowdate(), -1) + " 23:59:59"
		)
		self.fixture.act_as()
		rows = self.history()
		self.assertEqual(rows["totals"], {"records": 2, "allowed": 1, "denied": 1})
		self.assertEqual(self.history(result="Denegado")["totals"]["records"], 1)
		self.assertEqual(self.history(result="Permitido")["totals"]["records"], 1)
		self.assertEqual(len(rows["data"]), 2)

	def test_business_and_explicit_foreign_branch_are_denied(self):
		self.fixture.act_as()
		for business, branch in (
			(self.fixture.businesses[1].name, self.fixture.branches[1].name),
			(self.business, self.fixture.other_branch.name),
			(self.business, self.fixture.branches[1].name),
		):
			with self.assertRaises(frappe.PermissionError):
				get_reception_panel(business, branch)
			with self.assertRaises(frappe.PermissionError):
				list_attendance(business, nowdate(), nowdate(), branch)

	def test_unfiltered_totals_and_names_do_not_leak_other_branches(self):
		self.attendance()
		other = self.base.contract(
			member=self.fixture.other_member.name, origin_branch=self.fixture.other_branch.name
		)
		record_attendance(
			self.business, self.fixture.other_branch.name, self.fixture.other_member.name, "other-branch"
		)
		# A visit is visible at its recorded branch; the foreign home profile is not.
		visit = record_attendance(self.business, self.branch, self.fixture.other_member.name, "visitor")
		self.fixture.act_as()
		panel = get_reception_panel(self.business)
		self.assertEqual(panel["cards"]["active_contracts"], 1)
		self.assertNotIn(other.name, [row.name for row in panel["lists"]["with_balance"]])
		rows = self.history()
		self.assertEqual(rows["totals"]["records"], 2)
		self.assertIsNone(next(row.member_name for row in rows["data"] if row.name == visit["name"]))

	def test_revoked_assignment_and_disabled_feature_take_effect(self):
		self.attendance()
		frappe.db.set_value(
			"GYM Branch User", {"business": self.business, "branch": self.branch}, "status", "Inactivo"
		)
		self.fixture.act_as()
		self.assertEqual(self.history()["totals"]["records"], 0)
		self.assertEqual(get_reception_panel(self.business)["cards"]["active_contracts"], 0)
		frappe.set_user("Administrator")
		frappe.db.set_value("FacturADA Business Subscription", {"business": self.business}, "enable_gym", 0)
		self.fixture.act_as()
		with self.assertRaises(frappe.ValidationError):
			get_reception_panel(self.business)
		with self.assertRaises(frappe.ValidationError):
			self.history()

	def test_invalid_filters_cannot_change_query_scope(self):
		for values in (
			{"from_date": "oops"},
			{"from_date": "2020-01-01"},
			{"from_date": add_days(nowdate(), 1)},
			{"result": "Permitido' OR 1=1"},
			{"page": 0},
			{"page_size": 100000},
		):
			with self.assertRaises(frappe.ValidationError):
				list_attendance(
					**{"business": self.business, "from_date": nowdate(), "to_date": nowdate(), **values}
				)
		for days in (0, -1, 91):
			with self.assertRaises(frappe.ValidationError):
				get_reception_panel(self.business, horizon_days=days)

	def test_pagination_has_stable_order_and_totals(self):
		for _index in range(27):
			self.attendance()
		self.fixture.act_as()
		first = self.history(page_size=25)
		second = self.history(page=2, page_size=25)
		self.assertEqual(first["pagination"]["total"], 27)
		self.assertTrue(first["pagination"]["has_next"])
		self.assertFalse(second["pagination"]["has_next"])
		self.assertEqual(len(first["data"]), 25)
		self.assertEqual(len(second["data"]), 2)
		self.assertFalse({r.name for r in first["data"]} & {r.name for r in second["data"]})

	def test_cancelled_receipts_and_draft_contracts_are_not_counted(self):
		from facturada_lite.api.receipts import cancel_receipt

		receipt = self.receipt()
		cancel_receipt(receipt["name"], "Prueba")
		self.base.contract(submit=False)
		panel = get_reception_panel(self.business)
		self.assertEqual(panel["cards"]["active_contracts"], 1)
		self.assertEqual(panel["cards"]["outstanding"], 30)

	def test_panel_without_lite_does_not_require_its_tables(self):
		apps = [app for app in frappe.get_installed_apps() if app != "facturada_lite"]
		with patch("gym_management.operations.frappe.get_installed_apps", return_value=apps):
			panel = get_reception_panel(self.business)
		self.assertFalse(panel["payments_available"])
		self.assertEqual(panel["cards"]["outstanding"], 30)

	def test_setup_checklist_is_read_only_and_for_technical_admin(self):
		before = frappe.db.count("GYM Branch", {"business": self.business})
		self.assertIn(self.business, [row.name for row in get_setup_businesses()])
		data = get_setup_checklist(self.business)
		self.assertTrue(next(row["ready"] for row in data["steps"] if row["key"] == "subscription"))
		self.assertEqual(frappe.db.count("GYM Branch", {"business": self.business}), before)
		frappe.db.delete("FacturADA Business Subscription", {"business": self.business})
		with patch("gym_management.api.setup.is_feature_enabled", return_value=True):
			data = get_setup_checklist(self.business)
		self.assertFalse(next(row["ready"] for row in data["steps"] if row["key"] == "subscription"))
		self.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			get_setup_checklist(self.business)
		with self.assertRaises(frappe.PermissionError):
			get_setup_businesses()

	def test_panel_distinguishes_dates_and_ignores_cancelled_contracts(self):
		for code, start, cancel in (
			("EXPIRED", add_days(nowdate(), -10), False),
			("FUTURE", add_days(nowdate(), 10), False),
			("CANCELLED", nowdate(), True),
		):
			member = self.fixture.make_member(0, member_code=code)
			contract = self.base.contract(
				member=member.name, start_date=start, plan=self.base.plan(duration=3, duration_unit="Dias")
			)
			if cancel:
				contract.cancel()
		cards = get_reception_panel(self.business)["cards"]
		self.assertEqual(cards["active_contracts"], 1)
		self.assertEqual(cards["expiring_contracts"], 1)
		self.assertEqual(cards["expired_contracts"], 1)
		self.assertEqual(cards["contracts_with_balance"], 3)
		self.assertEqual(cards["outstanding"], 90)


	def test_dashboard_insights_count_days_hours_and_hide_income_from_reception(self):
		self.receipt()
		self.attendance()
		self.attendance()
		self.fixture.act_as()
		data = get_dashboard_insights(self.business, self.branch)
		self.assertEqual(len(data["attendance"]), 14)
		today = data["attendance"][-1]
		self.assertEqual(today["date"], nowdate())
		self.assertEqual(today["allowed"] + today["denied"], 2)
		self.assertEqual(sum(day["allowed"] for day in data["attendance"][:-1]), 0)
		self.assertEqual(len(data["hours"]), 24)
		self.assertEqual(sum(h["total"] for h in data["hours"]), today["allowed"])
		self.assertEqual(data["new_memberships"], 1)
		self.assertIsNone(data["month_income"])
		frappe.set_user("Administrator")
		self.assertEqual(get_dashboard_insights(self.business, self.branch)["month_income"]["memberships"], 10)

	def test_dashboard_insights_deny_foreign_business_and_branch(self):
		self.fixture.act_as()
		for business, branch in (
			(self.fixture.businesses[1].name, self.fixture.branches[1].name),
			(self.business, self.fixture.other_branch.name),
		):
			with self.assertRaises(frappe.PermissionError):
				get_dashboard_insights(business, branch)

	def test_membership_list_derives_state_balance_and_counts_per_view(self):
		self.receipt()
		self.fixture.act_as()
		data = list_memberships(self.business, self.branch)
		row = data["data"][0]
		self.assertEqual(row["name"], self.contract.name)
		self.assertEqual(row["state"], "expiring")
		self.assertEqual((row["paid"], row["outstanding"]), (10, 20))
		self.assertTrue(row["member_name"])
		self.assertEqual(
			{key: data["counts"][key] for key in ("all", "active", "expiring", "balance", "expired", "draft")},
			{"all": 1, "active": 1, "expiring": 1, "balance": 1, "expired": 0, "draft": 0},
		)
		self.assertEqual(len(list_memberships(self.business, self.branch, "balance")["data"]), 1)
		self.assertEqual(list_memberships(self.business, self.branch, "expired")["data"], [])

	def test_membership_list_searches_by_member_and_rejects_unknown_views(self):
		self.fixture.act_as()
		name = list_memberships(self.business, self.branch)["data"][0]["member_name"]
		found = list_memberships(self.business, self.branch, search=name.split()[0])
		self.assertEqual(len(found["data"]), 1)
		self.assertEqual(list_memberships(self.business, self.branch, search="zzz-no-existe")["data"], [])
		with self.assertRaises(frappe.ValidationError):
			list_memberships(self.business, self.branch, view="otra")

	def test_membership_list_denies_foreign_scope(self):
		self.fixture.act_as()
		for business, branch in (
			(self.fixture.businesses[1].name, self.fixture.branches[1].name),
			(self.business, self.fixture.other_branch.name),
		):
			with self.assertRaises(frappe.PermissionError):
				list_memberships(business, branch)

	def test_onboarding_marks_what_exists_and_denies_foreign_scope(self):
		self.fixture.act_as()
		data = get_onboarding(self.business, self.branch)
		done = {row["key"]: row["done"] for row in data["steps"]}
		self.assertEqual(done, {"plan": True, "member": True, "membership": True, "attendance": False})
		self.assertFalse(data["completed"])
		self.attendance()
		self.assertTrue(get_onboarding(self.business, self.branch)["completed"])
		with self.assertRaises(frappe.PermissionError):
			get_onboarding(self.business, self.fixture.other_branch.name)

	def test_plan_catalog_counts_current_contracts_and_phases_promotions(self):
		plan = self.contract.plan
		today = nowdate()
		rows = {}
		for key, start, end, status in (
			("active", add_days(today, -1), add_days(today, 1), "Activo"),
			("scheduled", add_days(today, 3), add_days(today, 9), "Activo"),
			("ended", add_days(today, -9), add_days(today, -3), "Activo"),
			("paused", add_days(today, -1), add_days(today, 1), "Inactivo"),
		):
			rows[key] = frappe.get_doc(
				{
					"doctype": "GYM Promotion",
					"business": self.business,
					"promotion_name": f"Promo {key}",
					"plan": plan,
					"status": status,
					"valid_from": start,
					"valid_until": end,
					"benefit_type": "Porcentaje",
					"benefit_value": 10,
				}
			).insert().name
		self.fixture.act_as()
		data = get_plan_catalog(self.business)
		self.assertEqual(data["today"], str(frappe.utils.getdate(today)))
		row = next(p for p in data["plans"] if p["name"] == plan)
		self.assertEqual(row["current"], 1)
		self.assertEqual(row["branches"], [])
		phases = {p["name"]: p["phase"] for p in data["promotions"]}
		self.assertEqual({key: phases[name] for key, name in rows.items()}, {k: k for k in rows})
		self.assertTrue(all(p["uses"] == 0 for p in data["promotions"]))
		with self.assertRaises(frappe.PermissionError):
			get_plan_catalog(self.fixture.businesses[1].name)


class TestIncomeReport(FrappeTestCase):
	def setUp(self):
		from gym_management.tests import test_membership_payments

		self.payments = test_membership_payments.TestMembershipPayments()
		self.payments.setUp()
		self.addCleanup(self.payments.doCleanups)
		self.business, self.branch = self.payments.base.business, self.payments.base.branch

	def test_receipts_are_grouped_by_method_and_need_report_permission(self):
		from gym_management.operations import income_report

		self.payments.pay(10, "a")
		self.payments.pay(5, "b", payment_method="Tarjeta de crédito", reference="TEST-ONLY")
		today = frappe.utils.nowdate()
		with self.assertRaises(frappe.PermissionError):
			income_report(self.business, today, today, self.branch)
		frappe.set_user("Administrator")
		report = income_report(self.business, today, today, self.branch)
		by_method = {row.payment_method: row.amount for row in report["memberships"]}
		self.assertEqual(by_method, {"Transferencia": 10, "Tarjeta de crédito": 5})
		self.assertEqual(report["totals"]["all"], 15)
		self.assertEqual(report["products"], [])
		with self.assertRaises(frappe.ValidationError):
			income_report(self.business, today, "2000-01-01", self.branch)


class TestMembersReport(FrappeTestCase):
	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.business, self.branch = self.base.business, self.base.branch

	def test_lapsed_member_is_listed_until_renewed_and_birthdays_use_current_month(self):
		from gym_management.operations import members_report

		today = frappe.utils.getdate(nowdate())
		frappe.db.set_value("GYM Member", self.base.member, "birth_date", today.replace(year=1990))
		self.base.contract(self.base.plan(price=0), start_date=add_days(today, -40))
		frappe.set_user("Administrator")
		report = members_report(self.business, self.branch)
		self.assertEqual([row.name for row in report["lapsed"]], [self.base.member])
		self.assertEqual(report["cards"]["without_membership"], 1)
		self.assertEqual(report["cards"]["with_membership"], 0)
		self.assertEqual([row.name for row in report["birthdays"]], [self.base.member])
		renewed = self.base.contract(self.base.plan(price=0), start_date=today)
		report = members_report(self.business, self.branch)
		self.assertEqual(report["lapsed"], [])
		self.assertEqual(report["cards"]["with_membership"], 1)
		self.assertEqual(report["cards"]["new_contracts"], 1)
		self.assertEqual(renewed.docstatus, 1)

	def test_requires_report_permission(self):
		from gym_management.operations import members_report

		self.base.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			members_report(self.business, self.branch)


class TestMemberList(FrappeTestCase):
	"""Members list: current contract, derived state, last entry, balance, search, sort and paging."""

	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.fixture = self.base.fixture
		self.business, self.branch = self.base.business, self.base.branch
		today = nowdate()
		plan3 = self.base.plan(duration=3, duration_unit="Dias")
		plan30 = self.base.plan(duration=30, duration_unit="Dias", plan_name="Mensual")
		# SOCIO-1 ends in two days (por vencer); the others cover every other state.
		self.expiring = self.fixture.members[0]
		self.base.contract(plan=plan3, member=self.expiring.name)
		self.active = self.fixture.make_member(0, member_code="LARGO", first_name="Ana", last_name="Larga")
		self.base.contract(plan=plan30, member=self.active.name)
		self.expired = self.fixture.make_member(0, member_code="VENCIDO", first_name="Vera", last_name="Vieja")
		self.base.contract(plan=plan3, member=self.expired.name, start_date=add_days(today, -10))
		self.none = self.fixture.make_member(0, member_code="NUEVO", first_name="Nico", last_name="Nuevo")
		self.frozen = self.fixture.make_member(0, member_code="HIELO", first_name="Fran", last_name="Frío")
		contract = self.base.contract(plan=plan30, member=self.frozen.name)
		frappe.db.set_value(
			"GYM Membership",
			contract.name,
			{"frozen_from": today, "frozen_until": add_days(today, 5), "frozen_days": 5},
		)
		self.accent = self.fixture.make_member(
			0, member_code="ACENTO", first_name="José", last_name="Peña",
            identification_type="Cedula", identification_number="0912345678"
		)
		self.fixture.act_as()

	def states(self, **extra):
		rows = list_members(self.business, self.branch, **extra)["data"]
		return {row["member_code"]: row for row in rows}

	def test_every_member_gets_one_state_with_days_plan_and_balance(self):
		rows = self.states()
		self.assertEqual(
			{code: row["state"] for code, row in rows.items()},
			{
				"SOCIO-1": "expiring",
				"LARGO": "active",
				"VENCIDO": "expired",
				"NUEVO": "none",
				"HIELO": "frozen",
				"ACENTO": "none",
			},
		)
		self.assertEqual(rows["SOCIO-1"]["days_left"], 2)
		self.assertEqual(rows["LARGO"]["days_left"], 29)
		self.assertEqual(rows["VENCIDO"]["days_left"], -8)
		self.assertEqual(rows["LARGO"]["plan_name"], "Mensual")
		self.assertIsNone(rows["NUEVO"]["end_date"])
		self.assertIsNone(rows["NUEVO"]["days_left"])
		self.assertGreater(rows["SOCIO-1"]["outstanding"], 0)
		self.assertEqual(rows["NUEVO"]["outstanding"], 0)

	def test_seven_days_is_still_por_vencer_and_eight_is_vigente(self):
		frappe.set_user("Administrator")
		plan = self.base.plan(duration=8, duration_unit="Dias")
		edge = self.fixture.make_member(0, member_code="BORDE7")
		contract = self.base.contract(plan=plan, member=edge.name, start_date=add_days(nowdate(), -1))
		self.fixture.act_as()
		self.assertEqual(self.states()["BORDE7"]["state"], "expiring")
		self.assertEqual(self.states()["BORDE7"]["days_left"], 6)
		frappe.db.set_value("GYM Membership", contract.name, "end_date", add_days(nowdate(), 7))
		self.assertEqual(self.states()["BORDE7"]["state"], "expiring")
		frappe.db.set_value("GYM Membership", contract.name, "end_date", add_days(nowdate(), 8))
		self.assertEqual(self.states()["BORDE7"]["state"], "active")

	def test_counts_match_the_filters_and_the_same_expiring_criterion_as_home(self):
		data = list_members(self.business, self.branch)
		self.assertEqual(
			{key: data["counts"][key] for key in ("members_total", "all", "active", "expiring", "expired", "none", "frozen")},
			{"members_total": 6, "all": 6, "active": 1, "expiring": 1, "expired": 1, "none": 2, "frozen": 1},
		)
		self.assertEqual(data["counts"]["expiring"], get_reception_panel(self.business)["cards"]["expiring_contracts"])
		for state, expected in (("expiring", 1), ("none", 2), ("frozen", 1)):
			filtered = list_members(self.business, self.branch, state=state)
			self.assertEqual((filtered["total"], len(filtered["data"])), (expected, expected))
			self.assertTrue(all(row["state"] == state for row in filtered["data"]))

	def test_search_ignores_case_and_accents_and_matches_name_code_or_id(self):
		for term in ("jose", "JOSÉ", "pena", "peña", "acento", "0912345678", "jose pena"):
			self.assertEqual(list(self.states(search=term)), ["ACENTO"], term)
		self.assertEqual(list(self.states(search="ana larga")), ["LARGO"])
		self.assertEqual(self.states(search="zzz"), {})
		# Wildcards typed by the user are literal text, not patterns.
		self.assertEqual(self.states(search="%"), {})
		self.assertEqual(self.states(search="_"), {})

	def test_counts_follow_the_search_but_keep_the_gym_total(self):
		counts = list_members(self.business, self.branch, search="jose")["counts"]
		self.assertEqual((counts["members_total"], counts["all"], counts["none"], counts["expiring"]), (6, 1, 1, 0))

	def test_sorting_and_paging_are_stable_and_validated(self):
		by_name = [r["member_code"] for r in list_members(self.business, self.branch)["data"]]
		self.assertEqual(by_name, ["LARGO", "HIELO", "ACENTO", "NUEVO", "SOCIO-1", "VENCIDO"])
		expiry = [r["member_code"] for r in list_members(self.business, self.branch, sort="expiry")["data"]]
		self.assertEqual(expiry[:2], ["VENCIDO", "SOCIO-1"])
		self.assertEqual(set(expiry[-2:]), {"NUEVO", "ACENTO"})
		page = list_members(self.business, self.branch, page_size=20)
		self.assertEqual((page["total"], page["pagination"]["has_next"]), (6, False))
		self.assertEqual(list_members(self.business, self.branch, page=2)["data"], [])
		for bad in ({"sort": "full_name; DROP"}, {"direction": "up"}, {"state": "otra"}, {"page_size": 7}):
			with self.assertRaises(frappe.ValidationError):
				list_members(self.business, self.branch, **bad)

	def test_last_entry_is_the_latest_allowed_one(self):
		frappe.set_user("Administrator")
		free = self.fixture.make_member(0, member_code="GRATIS")
		self.base.contract(plan=self.base.plan(price=0, duration=5, duration_unit="Dias"), member=free.name)
		self.fixture.act_as()
		self.assertIsNone(self.states()["GRATIS"]["last_access"])
		record_attendance(self.business, self.branch, free.name, frappe.generate_hash(length=32))
		# A denied attempt (unpaid contract) is not an entry.
		record_attendance(self.business, self.branch, self.expiring.name, frappe.generate_hash(length=32))
		rows = self.states()
		self.assertIsNotNone(rows["GRATIS"]["last_access"])
		self.assertIsNone(rows["SOCIO-1"]["last_access"])
		ordered = list_members(self.business, self.branch, sort="last_access", direction="desc")["data"]
		self.assertEqual(ordered[0]["member_code"], "GRATIS")

	def test_unreadable_columns_come_back_null_instead_of_invented(self):
		def deny(business, permission, user=None):
			return permission not in ("gym.payments.read", "gym.attendance.read")

		with patch("gym_management.operations.has_business_permission", side_effect=deny):
			data = list_members(self.business, self.branch)
		row = data["data"][0]
		self.assertIsNone(row["outstanding"])
		self.assertIsNone(row["last_access"])
		self.assertEqual(data["capabilities"], {"contracts": True, "receipts": False, "attendance": False})
		with patch("gym_management.operations.has_business_permission", return_value=False):
			data = list_members(self.business, self.branch)
			self.assertIsNone(data["data"][0]["state"])
			self.assertNotIn("expiring", data["counts"])
			with self.assertRaises(frappe.PermissionError):
				list_members(self.business, self.branch, state="expiring")

	def test_scope_excludes_other_branches_and_denies_foreign_ones(self):
		codes = set(self.states())
		self.assertNotIn("NORTE", codes)
		for business, branch in (
			(self.fixture.businesses[1].name, self.fixture.branches[1].name),
			(self.business, self.fixture.other_branch.name),
		):
			with self.assertRaises(frappe.PermissionError):
				list_members(business, branch)

	def test_export_returns_every_match_with_the_id_number(self):
		data = export_members(self.business, self.branch, search="jose")
		self.assertEqual([r["identification_number"] for r in data["data"]], ["0912345678"])
		everyone = export_members(self.business, self.branch, state="expiring")
		self.assertEqual(len(everyone["data"]), 1)
		self.assertFalse(everyone["truncated"])
