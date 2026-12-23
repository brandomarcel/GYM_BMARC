"""Read models for the Angular reception UI; authorization stays on the server."""

from datetime import timedelta

import frappe
from facturada_core.api.business import has_business_permission
from frappe import _
from frappe.utils import add_days, cint, cstr, getdate, nowdate

from gym_management.permissions import require_access, require_branch, scope_condition


def date_range(from_date, to_date):
	try:
		start, end = getdate(from_date), getdate(to_date)
	except (ValueError, TypeError, OverflowError):
		frappe.throw(_("Indique fechas válidas."))
	if not from_date or not to_date or start > end or (end - start).days > 365:
		frappe.throw(_("Seleccione un período de hasta 366 días con inicio anterior o igual al fin."))
	return start, end


def attendance_history(business, from_date, to_date, branch=None, result=None, page=1, page_size=50):
	require_access(business, "gym.attendance.read")
	if branch:
		require_branch(business, branch, allow_inactive=True)
	start, end = date_range(from_date, to_date)
	page, size = cint(page), cint(page_size)
	if not 1 <= page <= 10000 or size not in {25, 50, 100, 200}:
		frappe.throw(_("Use página desde 1 hasta 10000 y tamaño 25, 50, 100 o 200."))
	if result not in (None, "", "Permitido", "Denegado"):
		frappe.throw(_("Resultado de acceso no válido."))
	condition = scope_condition("GYM Attendance")
	params = {"business": business, "start": start, "until": end + timedelta(days=1)}
	condition += " AND `tabGYM Attendance`.business = %(business)s"
	condition += " AND recorded_at >= %(start)s AND recorded_at < %(until)s"
	if branch:
		condition += " AND `tabGYM Attendance`.branch = %(branch)s"
		params["branch"] = branch
	if result:
		condition += " AND result = %(result)s"
		params["result"] = result
	totals = frappe.db.sql(
		f"""SELECT COUNT(*) AS records, COALESCE(SUM(result = 'Permitido'), 0) AS allowed,
		COALESCE(SUM(result = 'Denegado'), 0) AS denied FROM `tabGYM Attendance` WHERE {condition}""",
		params,
		as_dict=True,
	)[0]
	# Attendance can refer to a visitor from another home branch. Do not disclose
	# their full profile name simply because this operator may read the visit.
	member_scope = scope_condition("GYM Member")
	rows = frappe.db.sql(
		f"""SELECT `tabGYM Attendance`.name, `tabGYM Attendance`.branch,
		`tabGYM Attendance`.member, `tabGYM Member`.full_name AS member_name,
		`tabGYM Attendance`.membership, recorded_at, result, reason, recorded_by
		FROM `tabGYM Attendance` LEFT JOIN `tabGYM Member`
		ON `tabGYM Member`.name = `tabGYM Attendance`.member
		AND `tabGYM Member`.business = `tabGYM Attendance`.business AND {member_scope}
		WHERE {condition} ORDER BY recorded_at DESC, `tabGYM Attendance`.name DESC
		LIMIT %(limit)s OFFSET %(offset)s""",
		{**params, "limit": size, "offset": (page - 1) * size},
		as_dict=True,
	)
	return {
		"data": rows,
		"totals": {key: int(value) for key, value in totals.items()},
		"pagination": {
			"page": page,
			"page_size": size,
			"total": totals.records,
			"has_next": page * size < totals.records,
		},
		"filters": {
			"business": business,
			"branch": branch or None,
			"from_date": start,
			"to_date": end,
			"result": result or None,
		},
	}


def reception_panel(business, branch=None, horizon_days=7):
	for permission in ("gym.memberships.read", "gym.payments.read", "gym.attendance.read"):
		require_access(business, permission)
	if branch:
		require_branch(business, branch, allow_inactive=True)
	days = cint(horizon_days)
	if not 1 <= days <= 90:
		frappe.throw(_("El horizonte de vencimientos debe estar entre 1 y 90 días."))
	today = getdate(nowdate())
	until = today + timedelta(days=days)
	params = {"business": business, "today": today, "until": until}
	condition = scope_condition("GYM Membership")
	condition += " AND `tabGYM Membership`.business = %(business)s AND `tabGYM Membership`.docstatus = 1"
	if branch:
		condition += " AND `tabGYM Membership`.origin_branch = %(branch)s"
		params["branch"] = branch
	payments_available = "facturada_lite" in frappe.get_installed_apps()
	if payments_available:
		join = """LEFT JOIN (SELECT source_name, SUM(amount) AS paid
		FROM `tabFacturADA Payment Receipt` WHERE business = %(business)s
		AND source_doctype = 'GYM Membership' AND docstatus = 1 GROUP BY source_name) receipts
		ON receipts.source_name = `tabGYM Membership`.name"""
		paid = "COALESCE(receipts.paid, 0)"
	else:
		join, paid = "", "0"
	balance = f"GREATEST(`tabGYM Membership`.total - {paid}, 0)"
	criteria = {
		"active_contracts": "start_date <= %(today)s AND end_date >= %(today)s",
		"expiring_contracts": "end_date BETWEEN %(today)s AND %(until)s",
		"expired_contracts": "end_date < %(today)s",
		"contracts_with_balance": f"{balance} > 0",
	}
	aggregates = ", ".join(f"COALESCE(SUM({predicate}), 0) AS {key}" for key, predicate in criteria.items())
	cards = frappe.db.sql(
		f"""SELECT {aggregates}, COALESCE(SUM({balance}), 0) AS outstanding
		FROM `tabGYM Membership` {join} WHERE {condition}""",
		params,
		as_dict=True,
	)[0]
	member_scope = scope_condition("GYM Member")
	lists = {}
	for label, key, order in (
		("expiring", "expiring_contracts", "end_date ASC"),
		("expired", "expired_contracts", "end_date DESC"),
		("with_balance", "contracts_with_balance", "outstanding DESC"),
	):
		lists[label] = frappe.db.sql(
			f"""SELECT `tabGYM Membership`.name, `tabGYM Membership`.member,
			`tabGYM Member`.full_name AS member_name, `tabGYM Member`.phone AS member_phone,
			origin_branch, start_date, end_date,
			`tabGYM Membership`.total, {paid} AS paid, {balance} AS outstanding
			FROM `tabGYM Membership` {join} LEFT JOIN `tabGYM Member`
			ON `tabGYM Member`.name = `tabGYM Membership`.member
			AND `tabGYM Member`.business = `tabGYM Membership`.business AND {member_scope}
			WHERE {condition} AND {criteria[key]}
			ORDER BY {order}, `tabGYM Membership`.name ASC LIMIT 10""",
			params,
			as_dict=True,
		)
	attendance = attendance_history(business, today, today, branch, page_size=25)
	cards.update(entries_today=attendance["totals"]["allowed"], denials_today=attendance["totals"]["denied"])
	lists["recent_attendance"] = attendance["data"][:10]
	return {
		"business": business,
		"branch": branch or None,
		"today": today,
		"until": until,
		"horizon_days": days,
		"currency": "USD",
		"payments_available": payments_available,
		"cards": cards,
		"lists": lists,
		"list_limit": 10,
	}


def income_report(business, from_date, to_date, branch=None):
	"""Money received in a period by payment method, split into memberships and product sales."""
	require_access(business, "gym.reports.view")
	if branch:
		require_branch(business, branch, allow_inactive=True)
	start, end = date_range(from_date, to_date)
	params = {"business": business, "start": start, "until": end + timedelta(days=1), "end": end}
	condition = scope_condition("GYM Membership") + " AND `tabGYM Membership`.business = %(business)s"
	if branch:
		condition += " AND `tabGYM Membership`.origin_branch = %(branch)s"
		params["branch"] = branch
	memberships = []
	if "facturada_lite" in frappe.get_installed_apps():
		memberships = frappe.db.sql(
			f"""SELECT receipt.payment_method, SUM(receipt.amount) AS amount, COUNT(*) AS records
			FROM `tabFacturADA Payment Receipt` receipt INNER JOIN `tabGYM Membership`
			ON `tabGYM Membership`.name = receipt.source_name
			WHERE receipt.source_doctype = 'GYM Membership' AND receipt.docstatus = 1
			AND receipt.business = %(business)s AND receipt.received_at >= %(start)s
			AND receipt.received_at < %(until)s AND {condition}
			GROUP BY receipt.payment_method ORDER BY amount DESC""",
			params,
			as_dict=True,
		)
	products = []
	establishments = [
		row.establishment
		for row in frappe.get_list(
			"GYM Branch",
			filters={"business": business, **({"name": branch} if branch else {})},
			fields=["establishment"],
			limit_page_length=200,
		)
		if row.establishment
	]
	if establishments and frappe.db.exists("DocType", "FacturADA POS Sale Note"):
		products = frappe.db.sql(
			"""SELECT payment.payment_method, SUM(payment.amount) AS amount, COUNT(DISTINCT note.name) AS records
			FROM `tabFacturADA Lite Invoice Payment` payment INNER JOIN `tabFacturADA POS Sale Note` note
			ON note.name = payment.parent AND payment.parenttype = 'FacturADA POS Sale Note'
			WHERE note.business = %(business)s AND note.status IN ('Cobrada', 'Facturada')
			AND note.posting_date BETWEEN %(start)s AND %(end)s AND note.establishment IN %(establishments)s
			GROUP BY payment.payment_method ORDER BY amount DESC""",
			{**params, "establishments": tuple(set(establishments))},
			as_dict=True,
		)
	total = lambda rows: float(sum(row.amount or 0 for row in rows))  # noqa: E731
	return {
		"memberships": memberships,
		"products": products,
		"totals": {
			"memberships": total(memberships),
			"products": total(products),
			"all": total(memberships) + total(products),
		},
		"filters": {"business": business, "branch": branch or None, "from_date": start, "to_date": end},
	}


def members_report(business, branch=None):
	"""Membership health of the member base: who is active, who lapsed, renewals and birthdays."""
	require_access(business, "gym.reports.view")
	if branch:
		require_branch(business, branch, allow_inactive=True)
	today = getdate(nowdate())
	params = {
		"business": business,
		"today": today,
		"since": add_days(today, -30),
		"lapsed_since": add_days(today, -60),
	}
	member_scope = scope_condition("GYM Member") + " AND `tabGYM Member`.business = %(business)s"
	membership_scope = scope_condition("GYM Membership") + " AND `tabGYM Membership`.business = %(business)s"
	if branch:
		member_scope += " AND `tabGYM Member`.home_branch = %(branch)s"
		membership_scope += " AND `tabGYM Membership`.origin_branch = %(branch)s"
		params["branch"] = branch
	current = """EXISTS (SELECT 1 FROM `tabGYM Membership` current WHERE current.member = `tabGYM Member`.name
		AND current.business = `tabGYM Member`.business AND current.docstatus = 1
		AND current.start_date <= %(today)s AND current.end_date >= %(today)s)"""
	members = frappe.db.sql(
		f"""SELECT COUNT(*) AS total,
		COALESCE(SUM(status = 'Activo'), 0) AS active,
		COALESCE(SUM(status != 'Activo'), 0) AS inactive,
		COALESCE(SUM(status = 'Activo' AND {current}), 0) AS with_membership,
		COALESCE(SUM(status = 'Activo' AND NOT {current}), 0) AS without_membership,
		COALESCE(SUM(status = 'Activo' AND creation >= %(since)s), 0) AS new_members
		FROM `tabGYM Member` WHERE {member_scope}""",
		params,
		as_dict=True,
	)[0]
	contracts = frappe.db.sql(
		f"""SELECT COUNT(*) AS contracts,
		COALESCE(SUM(previous_membership IS NOT NULL AND previous_membership != ''), 0) AS renewals
		FROM `tabGYM Membership` WHERE docstatus = 1 AND start_date BETWEEN %(since)s AND %(today)s
		AND {membership_scope}""",
		params,
		as_dict=True,
	)[0]
	lapsed = frappe.db.sql(
		f"""SELECT `tabGYM Member`.name, `tabGYM Member`.full_name, `tabGYM Member`.phone, last.end_date
		FROM `tabGYM Member` INNER JOIN (
			SELECT member, MAX(end_date) AS end_date FROM `tabGYM Membership`
			WHERE business = %(business)s AND docstatus = 1 GROUP BY member
		) last ON last.member = `tabGYM Member`.name
		WHERE {member_scope} AND `tabGYM Member`.status = 'Activo'
		AND last.end_date < %(today)s AND last.end_date >= %(lapsed_since)s
		ORDER BY last.end_date DESC, `tabGYM Member`.full_name LIMIT 50""",
		params,
		as_dict=True,
	)
	birthdays = frappe.db.sql(
		f"""SELECT `tabGYM Member`.name, `tabGYM Member`.full_name, `tabGYM Member`.phone,
		`tabGYM Member`.birth_date FROM `tabGYM Member`
		WHERE {member_scope} AND `tabGYM Member`.status = 'Activo' AND `tabGYM Member`.birth_date IS NOT NULL
		AND MONTH(`tabGYM Member`.birth_date) = MONTH(%(today)s)
		ORDER BY DAY(`tabGYM Member`.birth_date), `tabGYM Member`.full_name LIMIT 100""",
		params,
		as_dict=True,
	)
	return {
		"cards": {
			**{key: int(value) for key, value in members.items()},
			"new_contracts": int(contracts.contracts),
			"renewals": int(contracts.renewals),
		},
		"lapsed": lapsed,
		"birthdays": birthdays,
		"today": today,
	}


def dashboard_insights(business, branch=None, trend_days=14, peak_days=30):
	"""Trends for the owner's dashboard: attendance per day, peak hours, sign-ups and month income.

	Month income is only included for users who may view reports; everything is scoped like the panel.
	"""
	for permission in ("gym.memberships.read", "gym.attendance.read"):
		require_access(business, permission)
	if branch:
		require_branch(business, branch, allow_inactive=True)
	today = getdate(nowdate())
	trend_days, peak_days = min(max(cint(trend_days), 1), 31), min(max(cint(peak_days), 1), 90)
	trend_from, peak_from = today - timedelta(days=trend_days - 1), today - timedelta(days=peak_days - 1)
	params = {"business": business, "today": today + timedelta(days=1), "branch": branch}

	attendance_scope = scope_condition("GYM Attendance") + " AND `tabGYM Attendance`.business = %(business)s"
	if branch:
		attendance_scope += " AND `tabGYM Attendance`.branch = %(branch)s"
	per_day = {
		str(row.day): row
		for row in frappe.db.sql(
			f"""SELECT DATE(recorded_at) AS day,
			COALESCE(SUM(result = 'Permitido'), 0) AS allowed, COALESCE(SUM(result = 'Denegado'), 0) AS denied
			FROM `tabGYM Attendance` WHERE {attendance_scope}
			AND recorded_at >= %(from)s AND recorded_at < %(today)s GROUP BY DATE(recorded_at)""",
			{**params, "from": trend_from},
			as_dict=True,
		)
	}
	attendance = []
	for offset in range(trend_days):
		day = trend_from + timedelta(days=offset)
		row = per_day.get(str(day))
		attendance.append(
			{"date": str(day), "allowed": int(row.allowed) if row else 0, "denied": int(row.denied) if row else 0}
		)
	by_hour = {
		int(row.hour): int(row.total)
		for row in frappe.db.sql(
			f"""SELECT HOUR(recorded_at) AS hour, COUNT(*) AS total FROM `tabGYM Attendance`
			WHERE {attendance_scope} AND result = 'Permitido'
			AND recorded_at >= %(from)s AND recorded_at < %(today)s GROUP BY HOUR(recorded_at)""",
			{**params, "from": peak_from},
			as_dict=True,
		)
	}
	hours = [{"hour": hour, "total": by_hour.get(hour, 0)} for hour in range(24)]

	member_scope = scope_condition("GYM Member") + " AND `tabGYM Member`.business = %(business)s"
	membership_scope = (
		scope_condition("GYM Membership")
		+ " AND `tabGYM Membership`.business = %(business)s AND `tabGYM Membership`.docstatus = 1"
	)
	if branch:
		member_scope += " AND `tabGYM Member`.home_branch = %(branch)s"
		membership_scope += " AND `tabGYM Membership`.origin_branch = %(branch)s"
	window = {**params, "from": peak_from}
	new_members = frappe.db.sql(
		f"SELECT COUNT(*) FROM `tabGYM Member` WHERE {member_scope} AND creation >= %(from)s", window
	)[0][0]
	new_memberships = frappe.db.sql(
		f"SELECT COUNT(*) FROM `tabGYM Membership` WHERE {membership_scope} AND start_date >= %(from)s",
		window,
	)[0][0]
	insights = {
		"business": business,
		"branch": branch or None,
		"attendance": attendance,
		"hours": hours,
		"peak_days": peak_days,
		"new_members": int(new_members),
		"new_memberships": int(new_memberships),
		"month_income": None,
	}
	if has_business_permission(business, "gym.reports.view"):
		income = income_report(business, today.replace(day=1), today, branch)
		insights["month_income"] = {"from": str(today.replace(day=1)), **income["totals"]}
	return insights


MEMBERSHIP_VIEWS = {
	"all": "1=1",
	"active": "m.docstatus = 1 AND m.start_date <= %(today)s AND m.end_date >= %(today)s",
	"expiring": "m.docstatus = 1 AND m.end_date BETWEEN %(today)s AND %(until)s",
	"expired": "m.docstatus = 1 AND m.end_date < %(today)s",
	"balance": "m.docstatus = 1 AND {balance} > 0",
	"frozen": "m.docstatus = 1 AND m.frozen_from <= %(today)s AND m.frozen_until >= %(today)s",
	"draft": "m.docstatus = 0",
	"cancelled": "m.docstatus = 2",
}
# Display state, first match wins; the Angular screen only maps these names to labels.
MEMBERSHIP_STATE = """CASE
	WHEN m.docstatus = 2 THEN 'cancelled'
	WHEN m.docstatus = 0 THEN 'draft'
	WHEN m.frozen_from <= %(today)s AND m.frozen_until >= %(today)s THEN 'frozen'
	WHEN m.end_date < %(today)s THEN 'expired'
	WHEN m.start_date > %(today)s THEN 'upcoming'
	WHEN m.end_date <= %(until)s THEN 'expiring'
	ELSE 'active' END"""


def membership_state(doc, today=None, horizon_days=7):
	"""Python twin of ``MEMBERSHIP_STATE`` for a single contract (same names and precedence).

	Keep both in step: any change to the SQL CASE must be mirrored here and vice versa.
	A missing freeze date never matches, as ``NULL <= date`` does not in SQL.
	"""
	today = getdate(today or nowdate())
	until = today + timedelta(days=min(max(cint(horizon_days), 1), 90))
	docstatus = cint(doc.get("docstatus"))
	if docstatus == 2:
		return "cancelled"
	if docstatus == 0:
		return "draft"
	frozen_from, frozen_until = doc.get("frozen_from"), doc.get("frozen_until")
	if frozen_from and frozen_until and getdate(frozen_from) <= today <= getdate(frozen_until):
		return "frozen"
	if getdate(doc.get("end_date")) < today:
		return "expired"
	if getdate(doc.get("start_date")) > today:
		return "upcoming"
	if getdate(doc.get("end_date")) <= until:
		return "expiring"
	return "active"


def list_memberships(business, branch=None, view="all", search="", member=None, page=1, page_size=20, horizon_days=7):
	"""Memberships with plan, derived state and balance, plus a count for every view."""
	for permission in ("gym.memberships.read", "gym.payments.read"):
		require_access(business, permission)
	if branch:
		require_branch(business, branch, allow_inactive=True)
	if view not in MEMBERSHIP_VIEWS:
		frappe.throw(_("Vista de membresías no válida."))
	page, page_size = max(cint(page), 1), min(max(cint(page_size), 1), 50)
	today = getdate(nowdate())
	params = {
		"business": business,
		"today": today,
		"until": today + timedelta(days=min(max(cint(horizon_days), 1), 90)),
	}
	if "facturada_lite" in frappe.get_installed_apps():
		join = """LEFT JOIN (SELECT source_name, SUM(amount) AS paid FROM `tabFacturADA Payment Receipt`
		WHERE business = %(business)s AND source_doctype = 'GYM Membership' AND docstatus = 1
		GROUP BY source_name) receipts ON receipts.source_name = m.name"""
		paid = "COALESCE(receipts.paid, 0)"
	else:
		join, paid = "", "0"
	balance = f"GREATEST(m.total - {paid}, 0)"
	scope = scope_condition("GYM Membership").replace("`tabGYM Membership`", "m")
	base = f"{scope} AND m.business = %(business)s"
	if branch:
		base += " AND m.origin_branch = %(branch)s"
		params["branch"] = branch
	if member:
		base += " AND m.member = %(member)s"
		params["member"] = member
	member_scope = scope_condition("GYM Member").replace("`tabGYM Member`", "person")
	source = f"""`tabGYM Membership` m {join}
		LEFT JOIN `tabGYM Member` person ON person.name = m.member
		AND person.business = m.business AND {member_scope}
		LEFT JOIN `tabGYM Membership Plan` plan ON plan.name = m.plan"""
	counts = frappe.db.sql(
		"SELECT "
		+ ", ".join(
			f"COALESCE(SUM({predicate.format(balance=balance)}), 0) AS `{key}`"
			for key, predicate in MEMBERSHIP_VIEWS.items()
		)
		+ f" FROM {source} WHERE {base}",
		params,
		as_dict=True,
	)[0]
	where = f"{base} AND {MEMBERSHIP_VIEWS[view].format(balance=balance)}"
	text = cstr(search).strip()
	if text:
		where += " AND (person.full_name LIKE %(text)s OR person.member_code LIKE %(text)s OR m.name LIKE %(text)s)"
		params["text"] = f"%{text}%"
	order = "m.end_date ASC" if view in {"expiring", "balance"} else "m.end_date DESC"
	rows = frappe.db.sql(
		f"""SELECT m.name, m.member, person.full_name AS member_name, person.member_code,
		person.phone AS member_phone, plan.plan_name, m.start_date, m.end_date, m.docstatus,
		m.total, {paid} AS paid, {balance} AS outstanding, {MEMBERSHIP_STATE} AS state
		FROM {source} WHERE {where} ORDER BY {order}, m.name ASC
		LIMIT {page_size + 1} OFFSET {(page - 1) * page_size}""",
		params,
		as_dict=True,
	)
	return {
		"data": rows[:page_size],
		"has_next": len(rows) > page_size,
		"counts": {key: int(value) for key, value in counts.items()},
		"view": view,
		"today": today,
	}


MEMBER_PAGE_SIZES = (20, 50, 100)
MEMBER_EXPORT_LIMIT = 5000
MEMBER_SORTS = {
	"name": "p.full_name {direction}",
	"expiry": "cur.end_date IS NULL, cur.end_date {direction}",
	"last_access": "att.last_access IS NULL, att.last_access {direction}",
}
# Same precedence as MEMBERSHIP_STATE; «none» is a member without any confirmed contract.
MEMBER_STATES = ("active", "expiring", "expired", "none", "frozen", "upcoming")
MEMBER_STATE = """CASE
	WHEN cur.membership IS NULL THEN 'none'
	WHEN cur.frozen_from <= %(today)s AND cur.frozen_until >= %(today)s THEN 'frozen'
	WHEN cur.end_date < %(today)s THEN 'expired'
	WHEN cur.start_date > %(today)s THEN 'upcoming'
	WHEN cur.end_date <= %(until)s THEN 'expiring'
	ELSE 'active' END"""


def _like(token):
	"""Literal text for LIKE: the collation already ignores case and accents."""
	return "%" + cstr(token).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_members(
	business,
	branch,
	search="",
	state="all",
	sort="name",
	direction="asc",
	page=1,
	page_size=20,
	horizon_days=7,
	export=False,
	member=None,
	all_branches=False,
	active_only=False,
):
	"""Members with their current contract, derived state, last entry and balance, in one pass.

	The «current» contract is the confirmed one that covers today, else the confirmed one that
	ends last. Columns the operator may not read (contracts, receipts, attendance) come back as
	null instead of being computed. ``export`` returns every match (capped) with the ID number.
	``member`` selects one exact member (any status); ``all_branches`` and ``active_only`` serve the
	contract screen, where any active member of the business can be chosen.
	"""
	require_access(business, "gym.members.read")
	require_branch(business, branch, allow_inactive=True)
	if state != "all" and state not in MEMBER_STATES:
		frappe.throw(_("Estado de socio no válido."))
	if sort not in MEMBER_SORTS or direction not in ("asc", "desc"):
		frappe.throw(_("Orden no válido."))
	page, page_size = max(cint(page), 1), cint(page_size)
	if not export and page_size not in MEMBER_PAGE_SIZES:
		frappe.throw(_("Use 20, 50 o 100 socios por página."))
	today = getdate(nowdate())
	params = {
		"business": business,
		"branch": branch,
		"today": today,
		"until": today + timedelta(days=min(max(cint(horizon_days), 1), 90)),
	}
	can_contracts = has_business_permission(business, "gym.memberships.read")
	can_receipts = has_business_permission(business, "gym.payments.read") and (
		"facturada_lite" in frappe.get_installed_apps()
	)
	can_attendance = has_business_permission(business, "gym.attendance.read")
	if (sort == "expiry" and not can_contracts) or (sort == "last_access" and not can_attendance):
		sort = "name"
	if state != "all" and not can_contracts:
		frappe.throw(_("No tiene acceso a las membresías de esta sucursal."), frappe.PermissionError)

	joins = ""
	if can_contracts:
		scope = scope_condition("GYM Membership").replace("`tabGYM Membership`", "m")
		joins += f"""LEFT JOIN (SELECT ranked.* FROM (
			SELECT m.name AS membership, m.member, m.plan, m.start_date, m.end_date, m.frozen_from,
			m.frozen_until, ROW_NUMBER() OVER (PARTITION BY m.member ORDER BY
				(m.start_date <= %(today)s AND m.end_date >= %(today)s) DESC, m.end_date DESC, m.name DESC) AS rn
			FROM `tabGYM Membership` m WHERE m.business = %(business)s AND m.docstatus = 1 AND {scope}
		) ranked WHERE ranked.rn = 1) cur ON cur.member = p.name"""
	state_sql = MEMBER_STATE if can_contracts else "NULL"
	select_extra = (
		", cur.membership, plan.plan_name, cur.start_date, cur.end_date, cur.frozen_until, "
		"DATEDIFF(cur.end_date, %(today)s) AS days_left"
		if can_contracts
		else ", NULL AS membership, NULL AS plan_name, NULL AS start_date, NULL AS end_date, "
		"NULL AS frozen_until, NULL AS days_left"
	)
	if can_contracts:
		joins += " LEFT JOIN `tabGYM Membership Plan` plan ON plan.name = cur.plan"
	if can_attendance:
		scope = scope_condition("GYM Attendance")
		joins += f"""
		LEFT JOIN (SELECT member, MAX(recorded_at) AS last_access FROM `tabGYM Attendance`
		WHERE business = %(business)s AND result = 'Permitido' AND {scope} GROUP BY member) att
		ON att.member = p.name"""
	if can_receipts and can_contracts:
		scope = scope_condition("GYM Membership").replace("`tabGYM Membership`", "bm")
		joins += f"""
		LEFT JOIN (SELECT bm.member, SUM(GREATEST(bm.total - COALESCE(r.paid, 0), 0)) AS outstanding
		FROM `tabGYM Membership` bm LEFT JOIN (SELECT source_name, SUM(amount) AS paid
			FROM `tabFacturADA Payment Receipt` WHERE business = %(business)s
			AND source_doctype = 'GYM Membership' AND docstatus = 1 GROUP BY source_name) r
		ON r.source_name = bm.name WHERE bm.business = %(business)s AND bm.docstatus = 1 AND {scope}
		GROUP BY bm.member) bal ON bal.member = p.name"""
	select_extra += ", att.last_access" if can_attendance else ", NULL AS last_access"
	select_extra += ", COALESCE(bal.outstanding, 0) AS outstanding" if can_receipts and can_contracts else ", NULL AS outstanding"

	member_scope = scope_condition("GYM Member").replace("`tabGYM Member`", "p")
	base = f"{member_scope} AND p.business = %(business)s"
	if not all_branches:
		base += " AND p.home_branch = %(branch)s"
	if member:
		base += " AND p.name = %(member)s"
		params["member"] = member
	elif active_only:
		base += " AND p.status = 'Activo'"
	match = "1=1"
	tokens = cstr(search).split()[:6]
	if tokens:
		clauses = []
		for index, token in enumerate(tokens):
			params[f"t{index}"] = _like(token)
			clauses.append(
				f"(p.full_name LIKE %(t{index})s OR p.member_code LIKE %(t{index})s "
				f"OR p.identification_number LIKE %(t{index})s)"
			)
		match = " AND ".join(clauses)

	state_source = f"`tabGYM Member` p {joins if can_contracts else ''}"
	if can_contracts:
		# Counts need only the contract join: keep it small even when attendance/receipts are joined above.
		state_source = f"`tabGYM Member` p {joins.split('LEFT JOIN `tabGYM Membership Plan`')[0]}"
	aggregates = [f"COUNT(*) AS members_total", f"COALESCE(SUM({match}), 0) AS `all`"]
	if can_contracts:
		aggregates += [
			f"COALESCE(SUM(({match}) AND ({state_sql}) = '{key}'), 0) AS `{key}`" for key in MEMBER_STATES
		]
	counts = frappe.db.sql(
		f"SELECT {', '.join(aggregates)} FROM {state_source} WHERE {base}", params, as_dict=True
	)[0]
	counts = {key: int(value or 0) for key, value in counts.items()}

	where = f"{base} AND ({match})"
	if state != "all":
		where += f" AND ({state_sql}) = %(state)s"
		params["state"] = state
	total = counts["all"] if state == "all" else counts[state]
	order = MEMBER_SORTS[sort].format(direction=direction.upper())
	paging = (
		f"LIMIT {MEMBER_EXPORT_LIMIT}" if export else f"LIMIT {page_size} OFFSET {(page - 1) * page_size}"
	)
	identification = ", p.identification_number, p.identification_type" if export else ""
	rows = frappe.db.sql(
		f"""SELECT p.name, p.member_code, p.first_name, p.last_name, p.full_name, p.phone, p.email,
		p.status, p.photo{identification}, {state_sql} AS state{select_extra}
		FROM `tabGYM Member` p {joins} WHERE {where} ORDER BY {order}, p.name ASC {paging}""",
		params,
		as_dict=True,
	)
	return {
		"data": rows,
		"counts": counts,
		"total": total,
		"pagination": {"page": page, "page_size": page_size, "total": total, "has_next": page * page_size < total},
		"filters": {"state": state, "search": cstr(search).strip(), "sort": sort, "direction": direction},
		"capabilities": {"contracts": can_contracts, "receipts": can_receipts, "attendance": can_attendance},
		"today": today,
		"truncated": bool(export and total > MEMBER_EXPORT_LIMIT),
	}


def onboarding_steps(business, branch):
	"""First-run guide for a new gym: what exists already and what to do next (counts only)."""
	for permission in ("gym.memberships.read", "gym.plans.read"):
		require_access(business, permission)
	require_branch(business, branch, allow_inactive=True)
	scoped = {"business": business}
	steps = [
		("plan", frappe.db.count("GYM Membership Plan", {**scoped, "status": "Activo"})),
		("member", frappe.db.count("GYM Member", {**scoped, "home_branch": branch})),
		("membership", frappe.db.count("GYM Membership", {**scoped, "origin_branch": branch, "docstatus": 1})),
		("attendance", frappe.db.count("GYM Attendance", {**scoped, "branch": branch})),
	]
	rows = [{"key": key, "count": count, "done": count > 0} for key, count in steps]
	return {"steps": rows, "completed": all(row["done"] for row in rows)}
