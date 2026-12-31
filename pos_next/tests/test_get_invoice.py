# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""``get_invoice``: one Sales Invoice for the POS, behind Frappe's own read permission."""

import json

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_submit_permissions import _UsersBase


class TestGetInvoice(_UsersBase):
	def _sale(self):
		frappe.set_user("Administrator")
		draft = invoices.update_invoice(json.dumps(build_invoice(self.profile, self.items, 2)))
		return invoices.submit_invoice(invoice=json.dumps(draft), data="{}")["name"]

	def test_a_cashier_gets_the_invoice_with_its_items_and_payments(self):
		name = self._sale()
		frappe.set_user(self._cashier())

		result = invoices.get_invoice(name)

		self.assertEqual(result["name"], name)
		self.assertEqual(result["docstatus"], 1)
		self.assertEqual(len(result["items"]), 2)
		self.assertEqual([p["mode_of_payment"] for p in result["payments"]], ["Cash"])

	def test_a_user_without_read_permission_is_refused(self):
		name = self._sale()
		frappe.set_user(self._user("noroles", []))

		with self.assertRaises(frappe.PermissionError):
			invoices.get_invoice(name)

	def test_a_missing_invoice_is_not_found(self):
		with self.assertRaises(frappe.DoesNotExistError):
			invoices.get_invoice("NO-SUCH-INVOICE")

	def test_filters_in_place_of_a_name_are_refused(self):
		self._sale()
		for not_a_name in ({"docstatus": 1}, [["docstatus", "=", 1]], None):
			with self.subTest(invoice_name=not_a_name), self.assertRaises(frappe.FrappeTypeError):
				invoices.get_invoice(not_a_name)

	def test_it_answers_get_and_post(self):
		self.assertEqual(
			frappe.allowed_http_methods_for_whitelisted_func[invoices.get_invoice], ["GET", "POST"]
		)
