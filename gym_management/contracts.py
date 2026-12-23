"""Contract (membership) read models for the Angular list and side panel.

Two independent states per contract: *validity* (draft, upcoming, active, expiring, expired,
frozen, cancelled; same rules as ``operations.MEMBERSHIP_STATE``) and *payment* (paid, partial,
pending). Money always comes from confirmed receipts; this module never records or reverses it.
"""

import json
import re
from datetime import timedelta

import frappe
from facturada_core.api.business import has_business_permission
from frappe import _
from frappe.utils import add_days, cint, cstr, getdate, nowdate

from gym_management.membership_rules import end_date as contract_end
from gym_management.operations import MEMBERSHIP_STATE, _like
from gym_management.permissions import require_access, require_branch, scope_condition

CONTRACT_PAGE_SIZES = (20, 50, 100)
CONTRACT_EXPORT_LIMIT = 5000
STALE_DRAFT_DAYS = 7
# Predicates over the `m` alias; `{balance}` is the unpaid amount of a confirmed contract.
CONTRACT_VIEWS = {
	"active": "m.docstatus = 1 AND m.end_date >= %(today)s",
	"expiring": "{state} = 'expiring'",
	"expired": "{state} = 'expired'",
	"balance": "m.docstatus = 1 AND {balance} > 0",
	"upcoming": "{state} = 'upcoming'",
	"draft": "m.docstatus = 0",
	"cancelled": "m.docstatus = 2",
	"all": "1=1",
}
CONTRACT_SORTS = {
	"member": "person.full_name {direction}",
	"start": "m.start_date {direction}",
	"end": "m.end_date {direction}",
	"balance": "{balance} {direction}",
}
DATE_FIELDS = {"start": "m.start_date", "end": "m.end_date", "created": "DATE(m.creation)"}
PAYMENT_STATE = """CASE WHEN m.docstatus != 1 THEN NULL WHEN {balance} <= 0 THEN 'paid'
	WHEN {paid} > 0 THEN 'partial' ELSE 'pending' END"""


def _payments_join(business, can_pay):
	if not can_pay:
		return "", "NULL", "NULL"
	join = """LEFT JOIN (SELECT source_name, SUM(amount) AS paid FROM `tabFacturADA Payment Receipt`
		WHERE business = %(business)s AND source_doctype = 'GYM Membership' AND docstatus = 1
		GROUP BY source_name) receipts ON receipts.source_name = m.name"""
	paid = "COALESCE(receipts.paid, 0)"
	return join, paid, f"GREATEST(m.total - {paid}, 0)"


def _dates(value, label):
	try:
		return getdate(value) if value else None
	except (ValueError, TypeError, OverflowError):
		frappe.throw(_("Indique fechas válidas en {0}.").format(label))


def list_contracts(
	business,
	branch,
	view="active",
	search="",
	member=None,
	plan=None,
	user=None,
	date_field="start",
	date_from=None,
	date_to=None,
	sort=None,
	direction=None,
	page=1,
	page_size=20,
	horizon_days=7,
	export=False,
	contract=None,
):
	require_access(business, "gym.memberships.read")
	require_branch(business, branch, allow_inactive=True)
	if view not in CONTRACT_VIEWS:
		frappe.throw(_("Vista de membresías no válida."))
	if sort not in (None, "") and sort not in CONTRACT_SORTS:
		frappe.throw(_("Orden no válido."))
	if direction not in (None, "", "asc", "desc"):
		frappe.throw(_("Orden no válido."))
	if date_field not in DATE_FIELDS:
		frappe.throw(_("Campo de fecha no válido."))
	page, page_size = max(cint(page), 1), cint(page_size)
	if not export and not contract and page_size not in CONTRACT_PAGE_SIZES:
		frappe.throw(_("Use 20, 50 o 100 membresías por página."))
	today = getdate(nowdate())
	params = {
		"business": business,
		"branch": branch,
		"today": today,
		"until": today + timedelta(days=min(max(cint(horizon_days), 1), 90)),
	}
	can_pay = has_business_permission(business, "gym.payments.read") and (
		"facturada_lite" in frappe.get_installed_apps()
	)
	join, paid, balance = _payments_join(business, can_pay)
	state = f"({MEMBERSHIP_STATE})"
	scope = scope_condition("GYM Membership").replace("`tabGYM Membership`", "m")
	member_scope = scope_condition("GYM Member").replace("`tabGYM Member`", "person")
	source = f"""`tabGYM Membership` m {join}
		LEFT JOIN `tabGYM Member` person ON person.name = m.member AND person.business = m.business
		AND {member_scope}
		LEFT JOIN `tabGYM Membership Plan` plan ON plan.name = m.plan
		LEFT JOIN `tabGYM Promotion` promo ON promo.name = m.promotion
		LEFT JOIN `tabUser` registrar ON registrar.name = m.owner"""
	base = f"{scope} AND m.business = %(business)s AND m.origin_branch = %(branch)s"
	if contract:
		base += " AND m.name = %(contract)s"
		params["contract"] = contract
	if member:
		base += " AND m.member = %(member)s"
		params["member"] = member

	# Search and the filter panel narrow the list and the counts; the view only narrows the list.
	narrow = "1=1"
	for index, token in enumerate(cstr(search).split()[:6]):
		params[f"t{index}"] = _like(token)
		narrow += (
			f" AND (person.full_name LIKE %(t{index})s OR person.member_code LIKE %(t{index})s"
			f" OR m.name LIKE %(t{index})s)"
		)
	if plan:
		narrow += " AND m.plan = %(plan)s"
		params["plan"] = plan
	if user:
		narrow += " AND m.owner = %(user)s"
		params["user"] = user
	start, end = _dates(date_from, _("desde")), _dates(date_to, _("hasta"))
	if start and end and start > end:
		frappe.throw(_("La fecha inicial no puede ser posterior a la final."))
	if start:
		narrow += f" AND {DATE_FIELDS[date_field]} >= %(date_from)s"
		params["date_from"] = start
	if end:
		narrow += f" AND {DATE_FIELDS[date_field]} <= %(date_to)s"
		params["date_to"] = end

	def predicate(key):
		return CONTRACT_VIEWS[key].format(state=state, balance=balance)

	counts = frappe.db.sql(
		"SELECT "
		+ ", ".join(f"COALESCE(SUM({predicate(key)}), 0) AS `{key}`" for key in CONTRACT_VIEWS)
		+ f" FROM {source} WHERE {base} AND {narrow}",
		params,
		as_dict=True,
	)[0]
	counts = {key: int(value) for key, value in counts.items()}
	total = counts[view]
	default_sort, default_dir = ("end", "asc") if view in ("active", "expiring", "balance", "upcoming") else ("end", "desc")
	if view in ("draft", "cancelled", "all"):
		default_sort, default_dir = "start", "desc"
	direction = direction or (default_dir if not sort else "asc")
	sort = sort or default_sort
	if sort == "balance" and not can_pay:
		sort = default_sort
	order = CONTRACT_SORTS[sort].format(direction=direction.upper(), balance=balance)
	paging = (
		f"LIMIT {CONTRACT_EXPORT_LIMIT}"
		if export
		else f"LIMIT {page_size} OFFSET {(page - 1) * page_size}"
	)
	rows = frappe.db.sql(
		f"""SELECT m.name, m.member, person.first_name, person.last_name, person.full_name AS member_name,
		person.member_code, person.phone AS member_phone, person.photo, m.plan, plan.plan_name,
		m.promotion, promo.promotion_name, m.start_date, m.end_date, m.docstatus, m.frozen_until,
		m.price, m.discount, m.discount_reason, m.total, m.payment_policy, m.previous_membership,
		{paid} AS paid, {balance} AS outstanding, {state} AS state,
		{PAYMENT_STATE.format(balance=balance, paid=paid)} AS payment_state,
		DATEDIFF(m.start_date, %(today)s) AS days_to_start, DATEDIFF(m.end_date, %(today)s) AS days_to_end,
		GREATEST(%(today)s, DATE_ADD(m.end_date, INTERVAL 1 DAY)) AS renewal_start,
		m.creation, m.modified, m.owner AS created_by, registrar.full_name AS created_by_name,
		IF(m.docstatus = 0, DATEDIFF(%(today)s, DATE(m.creation)), NULL) AS draft_age_days
		FROM {source} WHERE {base} AND {narrow} AND {predicate(view)}
		ORDER BY {order}, m.name ASC {paging}""",
		params,
		as_dict=True,
	)
	for row in rows:
		row["stale_draft"] = bool(row.docstatus == 0 and cint(row.draft_age_days) > STALE_DRAFT_DAYS)
		row["cancelled_at"] = row.modified if row.docstatus == 2 else None
		if not can_pay:
			row["payment_state"] = None
		if row.docstatus == 1 and can_pay:
			row["outstanding"] = float(row.outstanding or 0)
	result = {
		"data": rows,
		"counts": counts,
		"total": total,
		"pagination": {"page": page, "page_size": page_size, "total": total, "has_next": page * page_size < total},
		"filters": {"view": view, "sort": sort, "direction": direction},
		"capabilities": {"payments": can_pay},
		"today": today,
		"truncated": bool(export and total > CONTRACT_EXPORT_LIMIT),
	}
	if contract:
		return result
	# Whole-branch summary for the header line (not narrowed by search or filters).
	summary = frappe.db.sql(
		f"""SELECT COALESCE(SUM(m.docstatus = 1 AND {balance} > 0), 0) AS with_balance,
		COALESCE(SUM(CASE WHEN m.docstatus = 1 THEN {balance} ELSE 0 END), 0) AS outstanding,
		COALESCE(SUM({state} = 'expiring'), 0) AS expiring FROM {source} WHERE {base}""",
		params,
		as_dict=True,
	)[0]
	result["summary"] = {
		"with_balance": int(summary.with_balance),
		"outstanding": float(summary.outstanding) if can_pay else None,
		"expiring": int(summary.expiring),
	}
	if not export:
		result["options"] = {
			"plans": frappe.db.sql(
				f"""SELECT DISTINCT m.plan AS name, plan.plan_name FROM {source}
				WHERE {base} ORDER BY plan.plan_name""",
				params,
				as_dict=True,
			),
			"users": frappe.db.sql(
				f"""SELECT DISTINCT m.owner AS name, COALESCE(registrar.full_name, m.owner) AS full_name
				FROM {source} WHERE {base} ORDER BY full_name""",
				params,
				as_dict=True,
			),
		}
	return result


def membership_overlap(business, member, start_date, plan, exclude=None):
	"""Non-cancelled contracts of the member that share days with the new period, and a free start."""
	require_access(business, "gym.memberships.read")
	member_scope = scope_condition("GYM Member").replace("`tabGYM Member`", "person")
	member_row = frappe.db.sql(
		f"SELECT person.name FROM `tabGYM Member` person WHERE {member_scope} "
		"AND person.name = %(member)s AND person.business = %(business)s",
		{"member": member, "business": business},
	)
	plan_row = frappe.db.get_value(
		"GYM Membership Plan",
		{"name": plan, "business": business},
		["duration", "duration_unit"],
		as_dict=True,
	)
	if not member_row or not plan_row:
		frappe.throw(_("El socio y el plan deben pertenecer al negocio."), frappe.PermissionError)
	scope = scope_condition("GYM Membership").replace("`tabGYM Membership`", "m")
	start = getdate(start_date)

	def overlapping(first):
		last = contract_end(first, plan_row.duration, plan_row.duration_unit)
		return frappe.db.sql(
			f"""SELECT m.name, m.docstatus, m.start_date, m.end_date, plan.plan_name
			FROM `tabGYM Membership` m LEFT JOIN `tabGYM Membership Plan` plan ON plan.name = m.plan
			WHERE {scope} AND m.business = %(business)s AND m.member = %(member)s AND m.docstatus < 2
			AND m.start_date <= %(last)s AND m.end_date >= %(first)s AND m.name != %(exclude)s
			ORDER BY m.start_date""",
			{"business": business, "member": member, "first": first, "last": last, "exclude": exclude or ""},
			as_dict=True,
		), last

	conflicts, last = overlapping(start)
	suggested = None
	if conflicts:
		suggested = start
		for _attempt in range(12):
			found, _last = overlapping(suggested)
			if not found:
				break
			suggested = add_days(max(getdate(row.end_date) for row in found), 1)
	return {
		"conflicts": conflicts,
		"end_date": last,
		"suggested_start": suggested,
		"suggested_end": contract_end(suggested, plan_row.duration, plan_row.duration_unit) if suggested else None,
	}


def _user_names(users):
	users = [u for u in set(users) if u]
	if not users:
		return {}
	rows = frappe.get_all("User", filters={"name": ["in", users]}, fields=["name", "full_name"], ignore_permissions=True)
	return {row.name: row.full_name or row.name for row in rows}


def _plain(text):
	return re.sub(r"<[^>]*>", "", cstr(text)).strip()


def contract_detail(name):
	"""One contract with its chronological history and the entries recorded during it."""
	doc = frappe.get_doc("GYM Membership", name)
	doc.check_permission("read")
	require_branch(doc.business, doc.origin_branch, allow_inactive=True)
	row = list_contracts(doc.business, doc.origin_branch, view="all", contract=name, page_size=1)["data"]
	if not row:
		frappe.throw(_("No tiene acceso a esta membresía."), frappe.PermissionError)
	events = [{"type": "created", "at": doc.creation, "user": doc.owner}]
	for version in frappe.get_all(
		"Version",
		filters={"ref_doctype": "GYM Membership", "docname": name},
		fields=["owner", "creation", "data"],
		order_by="creation asc",
		ignore_permissions=True,
	):
		try:
			changed = json.loads(version.data or "{}").get("changed") or []
		except ValueError:
			continue
		for field, old, new in changed:
			if field == "docstatus" and cint(old) == 0 and cint(new) == 1:
				events.append({"type": "confirmed", "at": version.creation, "user": version.owner})
			if field == "docstatus" and cint(old) == 1 and cint(new) == 2:
				events.append({"type": "cancelled", "at": version.creation, "user": version.owner})
	if has_business_permission(doc.business, "gym.payments.read") and "facturada_lite" in frappe.get_installed_apps():
		for receipt in frappe.get_all(
			"FacturADA Payment Receipt",
			filters={"business": doc.business, "source_doctype": "GYM Membership", "source_name": name},
			fields=["name", "amount", "payment_method", "reference", "received_at", "received_by", "docstatus",
				"cancellation_reason", "modified"],
			order_by="received_at asc",
			ignore_permissions=True,
		):
			events.append({
				"type": "payment", "at": receipt.received_at, "user": receipt.received_by, "receipt": receipt.name,
				"amount": receipt.amount, "method": receipt.payment_method, "reference": receipt.reference,
				"reversed": receipt.docstatus == 2, "reversal_reason": receipt.cancellation_reason,
			})
	for renewal in frappe.get_all(
		"GYM Membership",
		filters={"business": doc.business, "previous_membership": name, "docstatus": ["<", 2]},
		fields=["name", "creation", "owner", "start_date"],
		ignore_permissions=True,
	):
		events.append({"type": "renewed", "at": renewal.creation, "user": renewal.owner,
			"contract": renewal.name, "start_date": renewal.start_date})
	if doc.previous_membership:
		events.append({"type": "renewal_of", "at": doc.creation, "user": doc.owner, "contract": doc.previous_membership})
	for comment in frappe.get_all(
		"Comment",
		filters={"reference_doctype": "GYM Membership", "reference_name": name, "comment_type": "Info"},
		fields=["creation", "owner", "content"],
		ignore_permissions=True,
	):
		text = _plain(comment.content)
		for prefix, kind in ((_("Congelada"), "frozen"), (_("Reanudada"), "resumed"), (_("Anulada"), "cancel_reason")):
			if text.startswith(prefix):
				events.append({"type": kind, "at": comment.creation, "user": comment.owner, "text": text})
	events.sort(key=lambda e: (str(e["at"]), e["type"] != "created"))
	names = _user_names([e["user"] for e in events])
	for event in events:
		event["user_name"] = names.get(event["user"], event["user"])
	attendance = None
	if has_business_permission(doc.business, "gym.attendance.read"):
		counts = frappe.db.sql(
			"""SELECT COALESCE(SUM(result = 'Permitido'), 0) AS allowed, COALESCE(SUM(result = 'Denegado'), 0) AS denied
			FROM `tabGYM Attendance` WHERE business = %s AND membership = %s""",
			(doc.business, name),
			as_dict=True,
		)[0]
		attendance = {
			"allowed": int(counts.allowed),
			"denied": int(counts.denied),
			"recent": frappe.db.sql(
				"""SELECT recorded_at, result, reason FROM `tabGYM Attendance`
				WHERE business = %s AND membership = %s ORDER BY recorded_at DESC LIMIT 5""",
				(doc.business, name),
				as_dict=True,
			),
		}
	return {"contract": row[0], "timeline": events, "attendance": attendance}


def cancel_contract(name, reason):
	"""Cancel with a mandatory reason, kept on the contract's timeline. Receipts must be reversed first."""
	reason = cstr(reason).strip()
	if len(reason) < 3:
		frappe.throw(_("Indique el motivo de la anulación."))
	doc = frappe.get_doc("GYM Membership", name)
	doc.check_permission("read")
	doc.cancel()
	doc.add_comment("Info", _("Anulada. Motivo: {0}").format(reason[:500]))
	return {"name": doc.name, "docstatus": doc.docstatus}
