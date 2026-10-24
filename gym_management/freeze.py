"""Freeze a running membership: access is denied meanwhile and the end date moves by the frozen days.

Rule (product decision of 2026-10-23, adjustable here): a freeze starts today, lasts 1 to
MAX_FREEZE_DAYS days in total per contract, needs a reason, has no cost and is reserved to
managers (``gym.memberships.freeze``). The contract's payment state is not touched.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, date_diff, getdate, nowdate

from gym_management.permissions import check_document, require_access

MAX_FREEZE_DAYS = 60
PERMISSION = "gym.memberships.freeze"


def is_frozen(doc, date=None):
	date = getdate(date or nowdate())
	return bool(doc.frozen_from and doc.frozen_until and getdate(doc.frozen_from) <= date <= getdate(doc.frozen_until))


def days_left(doc):
	return max(MAX_FREEZE_DAYS - cint(doc.frozen_days), 0)


def can_freeze(doc, date=None):
	date = getdate(date or nowdate())
	return (
		doc.docstatus == 1
		and getdate(doc.start_date) <= date <= getdate(doc.end_date)
		and not is_frozen(doc, date)
		and days_left(doc) > 0
	)


def _locked(name):
	"""Take the member lock before the contract lock, like every other contract transition."""
	member = frappe.db.get_value("GYM Membership", name, "member")
	frappe.db.get_value("GYM Member", member, "name", for_update=True)
	doc = frappe.get_doc("GYM Membership", name, for_update=True)
	check_document(doc, "write")
	require_access(doc.business, PERMISSION)
	return doc


def freeze(name, days, reason):
	doc = _locked(name)
	today = getdate(nowdate())
	days, reason = cint(days), cstr(reason).strip()
	if not reason or len(reason) > 500:
		frappe.throw(_("Indique el motivo del congelamiento (hasta 500 caracteres)."))
	if doc.docstatus != 1 or not getdate(doc.start_date) <= today <= getdate(doc.end_date):
		frappe.throw(_("Solo se congela una membresía confirmada y vigente."))
	if is_frozen(doc, today):
		frappe.throw(_("La membresía ya está congelada. Reanúdala antes de congelarla de nuevo."))
	if not 1 <= days <= days_left(doc):
		frappe.throw(
			_("Puedes congelar entre 1 y {0} días más en este contrato (máximo {1} en total).").format(
				days_left(doc), MAX_FREEZE_DAYS
			)
		)
	new_end = add_days(doc.end_date, days)
	if frappe.db.get_value(
		"GYM Membership",
		{
			"business": doc.business,
			"member": doc.member,
			"docstatus": 1,
			"name": ["!=", doc.name],
			"start_date": ["between", [add_days(doc.end_date, 1), new_end]],
		},
		"name",
	):
		frappe.throw(_("El socio tiene una membresía posterior que chocaría con las fechas ampliadas."))
	doc.db_set(
		{
			"frozen_from": today,
			"frozen_until": add_days(today, days - 1),
			"frozen_days": cint(doc.frozen_days) + days,
			"freeze_reason": reason,
			"end_date": new_end,
		}
	)
	doc.add_comment(
		"Info", _("Congelada {0} días desde {1}. Nuevo fin: {2}. Motivo: {3}").format(days, today, new_end, reason)
	)
	doc.reload()
	return doc


def resume(name):
	doc = _locked(name)
	today = getdate(nowdate())
	if not is_frozen(doc, today):
		frappe.throw(_("La membresía no está congelada."))
	total = date_diff(doc.frozen_until, doc.frozen_from) + 1
	used = date_diff(today, doc.frozen_from)
	unused = total - used
	values = {
		"frozen_days": cint(doc.frozen_days) - unused,
		"end_date": add_days(doc.end_date, -unused),
	}
	if used:
		values["frozen_until"] = add_days(today, -1)
	else:
		values.update(frozen_from=None, frozen_until=None, freeze_reason=None)
	doc.db_set(values)
	doc.add_comment(
		"Info", _("Reanudada el {0}. Se devuelven {1} días. Nuevo fin: {2}").format(today, unused, values["end_date"])
	)
	doc.reload()
	return doc
