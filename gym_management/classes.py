"""Group classes: weekly schedule per branch and member bookings with capacity.

Rules (product decision of 2026-10-27, adjustable here): booking requires a membership that
grants access on the class date (same evaluation as the access desk); a booking may be cancelled
until CANCEL_HOURS_BEFORE hours before the class, and later only by managers; a missed class has no
penalty. Capacity is checked under a lock on the class row. Sessions are computed from the weekly
schedule; only bookings are stored.
"""

import json
from datetime import datetime, timedelta

import frappe
from facturada_core.api.business import has_business_permission
from frappe import _
from frappe.utils import add_days, cint, cstr, get_time, getdate, now_datetime, nowdate

from gym_management.permissions import check_document, require_access, require_branch

WEEKDAYS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
CANCEL_HOURS_BEFORE = 2
BOOKING_HORIZON_DAYS = 14
MAX_CAPACITY = 500
CLASS_FIELDS = ("name", "class_name", "instructor", "weekday", "start_time", "duration_minutes", "capacity", "status")
EDITABLE = ("class_name", "instructor", "weekday", "start_time", "duration_minutes", "capacity", "status")


def authorize(business, branch, permission):
	require_access(business, permission)
	require_branch(business, branch)


def validate_class(doc):
	doc.class_name = cstr(doc.class_name).strip()
	doc.instructor = cstr(doc.instructor).strip()
	if not doc.class_name or len(doc.class_name) > 140:
		frappe.throw(_("Indique el nombre de la clase (hasta 140 caracteres)."))
	if doc.weekday not in WEEKDAYS or doc.status not in {"Activo", "Inactivo"}:
		frappe.throw(_("Día o estado de clase no válido."))
	if not 1 <= cint(doc.capacity) <= MAX_CAPACITY:
		frappe.throw(_("El cupo debe estar entre 1 y {0}.").format(MAX_CAPACITY))
	if not 5 <= cint(doc.duration_minutes) <= 480:
		frappe.throw(_("La duración debe estar entre 5 y 480 minutos."))
	if not doc.start_time:
		frappe.throw(_("Indique la hora de inicio."))
	if frappe.db.get_value("GYM Branch", doc.branch, "business") != doc.business:
		frappe.throw(_("La sucursal no pertenece al negocio."), frappe.PermissionError)
	previous = doc.get_doc_before_save()
	if previous and (previous.business, previous.branch) != (doc.business, doc.branch):
		frappe.throw(_("No puede trasladar una clase a otro negocio o sucursal."), frappe.PermissionError)


def _start(session_date, start_time):
	return datetime.combine(getdate(session_date), get_time(start_time))


def booked_count(gym_class, session_date=None):
	filters = {"gym_class": gym_class, "status": "Reservada"}
	if session_date:
		filters["session_date"] = getdate(session_date)
	return frappe.db.count("GYM Class Booking", filters)


def _class(business, branch, name, lock=False):
	doc = frappe.get_doc("GYM Class", name, for_update=lock)
	if doc.business != business or doc.branch != branch:
		frappe.throw(_("La clase no pertenece a esta sucursal."), frappe.PermissionError)
	return doc


def list_classes(business, branch):
	authorize(business, branch, "gym.classes.read")
	return frappe.get_all(
		"GYM Class",
		filters={"business": business, "branch": branch},
		fields=list(CLASS_FIELDS),
		order_by="status asc, weekday asc, start_time asc",
		limit_page_length=200,
	)


def save_class(business, branch, payload, name=None):
	authorize(business, branch, "gym.classes.manage")
	data = json.loads(payload) if isinstance(payload, str) else dict(payload or {})
	values = {key: data.get(key) for key in EDITABLE if key in data}
	if name:
		doc = _class(business, branch, name, lock=True)
		doc.update(values)
	else:
		doc = frappe.get_doc({"doctype": "GYM Class", "business": business, "branch": branch, **values})
	doc.save() if name else doc.insert()
	return {key: doc.get(key) for key in CLASS_FIELDS}


def schedule(business, branch, from_date=None, days=7):
	"""Upcoming sessions with booked counts; ``from_date`` defaults to today."""
	authorize(business, branch, "gym.classes.read")
	start = max(getdate(from_date or nowdate()), getdate(nowdate()))
	days = min(max(cint(days), 1), BOOKING_HORIZON_DAYS)
	rows = frappe.get_all(
		"GYM Class",
		filters={"business": business, "branch": branch, "status": "Activo"},
		fields=list(CLASS_FIELDS),
		order_by="start_time asc",
		limit_page_length=200,
	)
	counts = {
		(row.gym_class, getdate(row.session_date)): row.total
		for row in frappe.db.sql(
			"""SELECT gym_class, session_date, COUNT(*) AS total FROM `tabGYM Class Booking`
			WHERE business = %s AND branch = %s AND status = 'Reservada'
			AND session_date BETWEEN %s AND %s GROUP BY gym_class, session_date""",
			(business, branch, start, add_days(start, days - 1)),
			as_dict=True,
		)
	}
	now = now_datetime()
	sessions = []
	for offset in range(days):
		date = add_days(start, offset)
		for row in rows:
			if WEEKDAYS[getdate(date).weekday()] != row.weekday or _start(date, row.start_time) <= now:
				continue
			booked = counts.get((row.name, getdate(date)), 0)
			sessions.append(
				{
					"gym_class": row.name,
					"class_name": row.class_name,
					"instructor": row.instructor,
					"session_date": str(date),
					"start_time": cstr(row.start_time),
					"duration_minutes": row.duration_minutes,
					"capacity": row.capacity,
					"booked": booked,
					"full": booked >= row.capacity,
				}
			)
	return sessions


def list_bookings(business, branch, gym_class, session_date):
	authorize(business, branch, "gym.classes.read")
	_class(business, branch, gym_class)
	return frappe.db.sql(
		"""SELECT booking.name, booking.member, member.full_name AS member_name, booking.status
		FROM `tabGYM Class Booking` booking
		INNER JOIN `tabGYM Member` member ON member.name = booking.member
		WHERE booking.business = %s AND booking.branch = %s AND booking.gym_class = %s
		AND booking.session_date = %s ORDER BY booking.creation""",
		(business, branch, gym_class, getdate(session_date)),
		as_dict=True,
	)


def _view(doc):
	return {key: doc.get(key) for key in ("name", "gym_class", "session_date", "member", "status", "membership")}


def book(business, branch, gym_class, session_date, member, request_key):
	authorize(business, branch, "gym.classes.book")
	key = cstr(request_key).strip()
	if not key or len(key) > 100:
		frappe.throw(_("Indique una clave de reintento válida."))
	if not frappe.db.exists("GYM Member", {"name": member, "business": business}):
		frappe.throw(_("Socio no disponible."), frappe.PermissionError)
	frappe.db.get_value("GYM Member", member, "name", for_update=True)
	existing = frappe.db.get_value("GYM Class Booking", {"business": business, "request_key": key}, "name", for_update=True)
	if existing:
		doc = frappe.get_doc("GYM Class Booking", existing)
		doc.check_permission("read")
		if (doc.gym_class, str(doc.session_date), doc.member) != (gym_class, str(getdate(session_date)), member):
			frappe.throw(_("La clave ya fue usada para otra reserva."))
		return _view(doc)
	cls = _class(business, branch, gym_class, lock=True)
	date = getdate(session_date)
	if cls.status != "Activo":
		frappe.throw(_("La clase no está disponible."))
	if WEEKDAYS[date.weekday()] != cls.weekday:
		frappe.throw(_("La clase no se dicta ese día."))
	if _start(date, cls.start_time) <= now_datetime():
		frappe.throw(_("La clase ya comenzó."))
	if date > getdate(add_days(nowdate(), BOOKING_HORIZON_DAYS)):
		frappe.throw(_("Solo se reserva con hasta {0} días de anticipación.").format(BOOKING_HORIZON_DAYS))
	if frappe.db.exists(
		"GYM Class Booking", {"gym_class": cls.name, "session_date": date, "member": member, "status": "Reservada"}
	):
		frappe.throw(_("El socio ya tiene una reserva en esta clase."))
	if booked_count(cls.name, date) >= cls.capacity:
		frappe.throw(_("La clase está llena."))
	from gym_management.api.memberships import evaluate_access

	access = evaluate_access(business, branch, member, at_date=date, for_update=True)
	if access["result"] != "Permitido":
		frappe.throw(_("El socio no puede reservar: {0}.").format(_(access["reason"])))
	doc = frappe.get_doc(
		{
			"doctype": "GYM Class Booking",
			"business": business,
			"branch": branch,
			"gym_class": cls.name,
			"session_date": date,
			"member": member,
			"membership": access["membership"],
			"status": "Reservada",
			"request_key": key,
		}
	)
	doc.flags.via_service = True
	doc.insert()
	return _view(doc)


def cancel_booking(business, branch, booking):
	authorize(business, branch, "gym.classes.book")
	doc = frappe.get_doc("GYM Class Booking", booking, for_update=True)
	if doc.business != business or doc.branch != branch:
		frappe.throw(_("La reserva no pertenece a esta sucursal."), frappe.PermissionError)
	doc.check_permission("write")
	if doc.status == "Cancelada":
		return _view(doc)
	start = _start(doc.session_date, frappe.db.get_value("GYM Class", doc.gym_class, "start_time"))
	late = now_datetime() > start - timedelta(hours=CANCEL_HOURS_BEFORE)
	if late and not has_business_permission(business, "gym.classes.manage"):
		frappe.throw(
			_("Solo se cancela hasta {0} horas antes de la clase; consulte a un gerente.").format(CANCEL_HOURS_BEFORE)
		)
	doc.status = "Cancelada"
	doc.cancelled_at = now_datetime()
	doc.cancelled_by = frappe.session.user
	doc.flags.via_service = True
	doc.save()
	return _view(doc)
