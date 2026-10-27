import frappe
from frappe import _
from frappe.model.document import Document

from gym_management.permissions import check_document


class GYMClassBooking(Document):
	def validate(self):
		check_document(self, "create" if self.is_new() else "write")
		if not self.flags.via_service:
			frappe.throw(_("Las reservas se hacen desde Clases, que valida cupo y membresía."))

	def on_trash(self):
		frappe.throw(_("Conserve el historial de reservas; cancélelas en su lugar."), frappe.PermissionError)
