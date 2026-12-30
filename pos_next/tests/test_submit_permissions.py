# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""submit_invoice runs under the caller's own permissions.

The roles are the project's own (pos_next/fixtures/role.json and custom_docperm.json): the POSNext
Cashier role carries read / write / create / submit on Sales Invoice, plus read on the master data the
sale needs (Item, Warehouse, Bin, Account, POS Profile) and create on Customer. The checkout does not
switch Frappe's permission checks off, so what the role does not carry is refused by the framework.
"""

import json

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase


class _UsersBase(_SubmitPathBase):
	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _user(self, label, roles):
		email = f"_pnxt_{label}@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": f"Test {label}",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in roles],
				}
			).insert(ignore_permissions=True)
		return email

	def _cashier(self, label="cashier"):
		# A cashier as the project defines one: ERPNext's POS User role plus POSNext Cashier
		self.assertTrue(
			frappe.db.exists("Role", "POSNext Cashier"), "run migrate: the role comes from fixtures"
		)
		return self._user(label, ["POS User", "POSNext Cashier"])

	def _admin_draft(self):
		frappe.set_user("Administrator")
		return invoices.update_invoice(json.dumps(build_invoice(self.profile, self.items, 2)))

	def _as(self, email, **kwargs):
		frappe.set_user(email)
		return invoices.submit_invoice(**kwargs)


class TestCashierWorkflow(_UsersBase):
	"""What a cashier does all day must keep working, with no permission switched off."""

	def _assert_posted(self, name):
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Sales Invoice", name, "docstatus"), 1)
		self.assertTrue(frappe.db.exists("GL Entry", {"voucher_no": name}), "no ledger entries")
		self.assertTrue(frappe.db.exists("Stock Ledger Entry", {"voucher_no": name}), "no stock entries")

	def test_a_new_cart_is_drafted_and_submitted_by_the_cashier(self):
		cart = build_invoice(self.profile, self.items, 3)

		result = self._as(self._cashier(), invoice=json.dumps(cart), data="{}")

		self._assert_posted(result["name"])

	def test_a_saved_draft_is_submitted_by_the_cashier(self):
		draft = self._admin_draft()

		result = self._as(self._cashier("cashier_draft"), invoice=json.dumps(draft, default=str), data="{}")

		self._assert_posted(result["name"])

	def test_the_offline_sync_form_works_for_the_cashier(self):
		draft = self._admin_draft()
		nested = json.dumps({"invoice": json.loads(json.dumps(draft, default=str)), "data": {}})

		result = self._as(self._cashier("cashier_offline"), data=nested)

		self._assert_posted(result["name"])

	def test_a_retry_with_the_same_key_returns_the_sale_that_was_made(self):
		cashier = self._cashier("cashier_retry")
		cart = build_invoice(self.profile, self.items, 2)
		data = json.dumps({"client_request_id": "pos_online_test-perm-retry"})

		first = self._as(cashier, invoice=json.dumps(cart), data=data)
		again = self._as(cashier, invoice=json.dumps(cart), data=data)

		self.assertEqual(again["name"], first["name"])
		self.assertTrue(again.get("duplicate_prevented"))


class TestWhoIsRefused(_UsersBase):
	"""A user the project's roles do not give Sales Invoice access cannot get around it here."""

	def _no_invoice_created(self, before):
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("Sales Invoice"), before)

	def test_a_user_without_the_cashier_role_cannot_submit_a_saved_draft(self):
		draft = self._admin_draft()
		pos_user = self._user("pos_user_only", ["POS User"])

		with self.assertRaises(frappe.PermissionError):
			self._as(pos_user, invoice=json.dumps(draft, default=str), data="{}")

		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 0)

	def test_a_user_without_the_cashier_role_cannot_create_a_sale(self):
		pos_user = self._user("pos_user_cart", ["POS User"])
		before = frappe.db.count("Sales Invoice")

		with self.assertRaises(frappe.PermissionError):
			self._as(pos_user, invoice=json.dumps(build_invoice(self.profile, self.items, 2)), data="{}")

		self._no_invoice_created(before)

	def test_the_pos_manager_role_alone_does_not_carry_invoice_permissions(self):
		manager = self._user("manager_only", ["Nexus POS Manager"])
		before = frappe.db.count("Sales Invoice")

		with self.assertRaises(frappe.PermissionError):
			self._as(manager, invoice=json.dumps(build_invoice(self.profile, self.items, 2)), data="{}")

		self._no_invoice_created(before)

	def test_the_checkout_cannot_be_used_to_create_other_documents(self):
		cashier = self._cashier("cashier_other_doc")
		before = frappe.db.count("Journal Entry")
		payload = {
			"doctype": "Journal Entry",
			"pos_profile": self.profile.name,
			"voucher_type": "Journal Entry",
		}

		with self.assertRaises(Exception):  # whatever stops it: the point is nothing is created
			self._as(cashier, invoice=json.dumps(payload), data="{}")

		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("Journal Entry"), before)

	def test_a_key_does_not_reveal_the_sale_behind_it_to_a_user_who_may_not_read_it(self):
		key = "pos_online_test-perm-reveal"
		frappe.set_user("Administrator")
		first = invoices.submit_invoice(
			invoice=json.dumps(build_invoice(self.profile, self.items, 2)),
			data=json.dumps({"client_request_id": key}),
		)
		pos_user = self._user("pos_user_peek", ["POS User"])

		with self.assertRaises(frappe.PermissionError):
			self._as(
				pos_user,
				invoice=json.dumps({"doctype": "Sales Invoice"}),
				data=json.dumps({"client_request_id": key}),
			)

		self.assertTrue(first["name"])
