"""Member photo: only private files, scoped like the member, returned to the access desk."""

import io

import frappe
from PIL import Image
from frappe.tests.utils import FrappeTestCase

from gym_management.api.memberships import find_access_member
from gym_management.tests import test_memberships


def jpeg():
	buffer = io.BytesIO()
	Image.new("RGB", (8, 8), "gray").save(buffer, "JPEG")
	return buffer.getvalue()


class TestMemberPhoto(FrappeTestCase):
	def setUp(self):
		self.base = test_memberships.TestMemberships()
		self.base.setUp()
		self.addCleanup(self.base.doCleanups)
		self.business, self.branch, self.member = self.base.business, self.base.branch, self.base.member

	def attach(self, **values):
		return frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "foto.jpg",
				"content": jpeg(),
				"attached_to_doctype": "GYM Member",
				"attached_to_name": self.member,
				"attached_to_field": "photo",
				"is_private": 1,
				**values,
			}
		).insert()

	def test_private_photo_is_returned_by_the_access_lookup(self):
		self.base.fixture.act_as()
		photo = self.attach()
		self.assertTrue(photo.file_url.startswith("/private/files/"))
		# Frappe does not fill the field on upload: the client saves the URL on the member.
		frappe.db.set_value("GYM Member", self.member, "photo", photo.file_url)
		code = frappe.db.get_value("GYM Member", self.member, "member_code")
		found = find_access_member(self.business, self.branch, code)
		self.assertEqual(found["photo"], photo.file_url)

	def test_public_photos_of_members_are_rejected(self):
		self.base.fixture.act_as()
		with self.assertRaises(frappe.PermissionError):
			self.attach(is_private=0)

	def test_other_business_cannot_attach_to_this_member(self):
		other = self.base.fixture.users[1]
		frappe.set_user(other.name)
		with self.assertRaises(frappe.PermissionError):
			self.attach()

	def test_non_images_are_rejected_by_the_server(self):
		self.base.fixture.act_as()
		with self.assertRaises(Exception):
			self.attach(content=b"not an image")
