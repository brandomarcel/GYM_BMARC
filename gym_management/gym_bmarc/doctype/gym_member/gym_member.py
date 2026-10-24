import re
from contextvars import ContextVar

import frappe
from frappe import _
from frappe.utils import cstr

from gym_management.gym_bmarc.doctype.gym_base import GymDocument

_fiscal_link = ContextVar("gym_member_fiscal_link", default=None)


def validate_identity(kind, number):
	patterns = {"Cedula": r"[0-9]{10}", "RUC": r"[0-9]{13}", "Pasaporte": r"[A-Z0-9-]{3,20}"}
	if not number:
		return
	if kind not in patterns or not re.fullmatch(patterns[kind], number):
		frappe.throw(
			_("Revise la identificación: cédula de 10 dígitos, RUC de 13 o pasaporte de 3 a 20 caracteres.")
		)


class GYMMember(GymDocument):
	def validate(self):
		super().validate()
		self.identification_type = cstr(self.identification_type).strip() or None
		self.identification_number = cstr(self.identification_number).strip().upper() or None
		self.billing_address = cstr(self.billing_address).strip()
		if self.identification_type not in (None, "Cedula", "RUC", "Pasaporte"):
			frappe.throw(_("Seleccione cédula, RUC o pasaporte."))
		validate_identity(self.identification_type, self.identification_number)
		previous = self.get_doc_before_save()
		allow_link = _fiscal_link.get() == (self.name, self.fiscal_customer)
		if not allow_link and self.fiscal_customer != (previous.fiscal_customer if previous else None):
			if self.fiscal_customer or (previous and previous.fiscal_customer):
				frappe.throw(
					_("Vincule el cliente fiscal desde el flujo de facturación."), frappe.PermissionError
				)
		if (
			previous
			and not allow_link
			and (
				previous.identification_type != self.identification_type
				or previous.identification_number != self.identification_number
			)
		):
			self.fiscal_customer = None
		if self.identification_number and frappe.db.exists(
			"GYM Member",
			{
				"business": self.business,
				"identification_type": self.identification_type,
				"identification_number": self.identification_number,
				"name": ["!=", self.name or ""],
			},
		):
			frappe.throw(_("Ya existe un socio con esta identificación en el negocio."))
