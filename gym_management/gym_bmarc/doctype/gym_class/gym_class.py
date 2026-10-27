import frappe
from frappe import _
from frappe.model.document import Document

from gym_management.permissions import check_document


class GYMClass(Document):
	def validate(self):
		check_document(self, "create" if self.is_new() else "write")
		from gym_management import classes

		classes.validate_class(self)

	def on_trash(self):
		check_document(self, "delete")
		if frappe.db.exists("GYM Class Booking", {"gym_class": self.name}):
			frappe.throw(_("La clase tiene reservas; márquela como Inactivo."))
