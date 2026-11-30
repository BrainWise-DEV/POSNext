# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""submit_invoice: behaviour that must hold however the code is organised.

Written against real invoices, not against helper names, so they are valid before and after the
removal of duplicated checks (payment accounts, customer, branch, pricing-rule normalisation).
"""

import json

import frappe
from erpnext.accounts.party import get_party_account

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase


class _SubmitBase(_SubmitPathBase):
	def _data(self, lines=2, **extra):
		data = build_invoice(self.profile, self.items, lines)
		data.update(extra)
		return data

	def _submit_data(self, data, submit_data=None):
		draft = invoices.update_invoice(json.dumps(data))
		return invoices.submit_invoice(
			invoice=json.dumps(draft, default=str), data=json.dumps(submit_data or {})
		)

	def _set_profile(self, **values):
		for field, value in values.items():
			frappe.db.set_value("POS Profile", self.profile.name, field, value)
		frappe.clear_document_cache("POS Profile", self.profile.name)


class TestWriteOff(_SubmitBase):
	def _with_write_off_account(self, limit):
		account = frappe.db.get_value("Company", self.profile.company, "write_off_account")
		cost_center = frappe.db.get_value("Company", self.profile.company, "cost_center")
		account = account or frappe.db.get_value(
			"Account", {"company": self.profile.company, "root_type": "Expense", "is_group": 0}, "name"
		)
		self.assertTrue(account, "the test company needs an expense account to write off to")
		self._set_profile(write_off_account=account, write_off_cost_center=cost_center, write_off_limit=limit)

	def test_a_write_off_within_the_limit_is_applied(self):
		self._with_write_off_account(limit=5)
		data = self._data()
		data["payments"][0]["amount"] -= 2  # 2 short, written off

		result = self._submit_data(data, {"write_off_amount": 2})

		self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "write_off_amount"), 2)
		self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "docstatus"), 1)

	def test_a_write_off_over_the_limit_is_refused_not_silently_dropped(self):
		self._with_write_off_account(limit=1)
		data = self._data()
		data["payments"][0]["amount"] -= 3
		draft = invoices.update_invoice(json.dumps(data))

		with self.assertRaises(frappe.ValidationError):
			invoices.submit_invoice(
				invoice=json.dumps(draft, default=str), data=json.dumps({"write_off_amount": 3})
			)

		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 0)


class TestPaymentAccountMatchesReceivable(_SubmitBase):
	"""A payment mode that posts to the customer's receivable account would debit and credit the same
	account. The sale must be refused, whichever layer notices it."""

	def test_refused_when_the_mode_of_payment_account_is_the_receivable_account(self):
		receivable = get_party_account("Customer", self.profile.customer, self.profile.company)
		mode = "_PNXT_TEST_MOP_RECEIVABLE"
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": mode,
					"type": "General",
					"accounts": [{"company": self.profile.company, "default_account": receivable}],
				}
			).insert(ignore_permissions=True)
		data = self._data()
		data["payments"][0]["mode_of_payment"] = mode

		with self.assertRaises(frappe.ValidationError) as ctx:
			self._submit_data(data)

		self.assertIn("same as the invoice receivable account", str(ctx.exception))


class TestPricingRulesPayload(_SubmitBase):
	def test_a_comma_separated_string_is_accepted(self):
		data = self._data()
		data["items"][0]["pricing_rules"] = ""

		result = self._submit_data(data)

		self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "docstatus"), 1)

	def test_a_list_is_refused_with_a_clear_message(self):
		"""The cashier screens send a string. A list is a client bug: say so, do not guess."""
		data = self._data()
		data["items"][0]["pricing_rules"] = ["PRLE-0001"]
		frappe.clear_messages()

		with self.assertRaises(frappe.ValidationError) as ctx:
			invoices.update_invoice(json.dumps(data))

		self.assertIn("pricing_rules", str(ctx.exception))


class TestSubmitArguments(_SubmitBase):
	def test_both_parameters_given_separately(self):
		draft = invoices.update_invoice(json.dumps(self._data()))

		result = invoices.submit_invoice(invoice=json.dumps(draft, default=str), data="{}")

		self.assertEqual(result["status"], 1)

	def test_the_offline_sync_form_with_both_parameters_nested_in_data(self):
		"""utils/offline/sync.js sends everything as one JSON string in ``data``."""
		draft = invoices.update_invoice(json.dumps(self._data()))
		nested = json.dumps({"invoice": json.loads(json.dumps(draft, default=str)), "data": {}})

		result = invoices.submit_invoice(data=nested)

		self.assertEqual(result["status"], 1)

	def test_nothing_to_submit_is_a_clear_error(self):
		with self.assertRaises(frappe.ValidationError):
			invoices.submit_invoice()
		with self.assertRaises(frappe.ValidationError):
			invoices.submit_invoice(invoice="[1, 2]")

	def test_a_cart_that_names_a_draft_that_no_longer_exists_is_built_again(self):
		cart = self._data()
		draft = invoices.update_invoice(json.dumps(cart))
		frappe.delete_doc("Sales Invoice", draft["name"], force=True, ignore_permissions=True)

		result = invoices.submit_invoice(invoice=json.dumps({**cart, "name": draft["name"]}), data="{}")

		self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "docstatus"), 1)


class TestBranchFromProfile(_SubmitBase):
	"""A POS Profile branch goes onto the invoice and its rows (update_invoice does it, submit keeps it).
	Not every site has the Branch field on POS Profile: there the sale must simply go through."""

	def test_the_profile_branch_reaches_the_invoice_and_its_rows(self):
		if not frappe.get_meta("POS Profile").has_field("branch"):
			result = self._submit_data(self._data())
			self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "docstatus"), 1)
			self.assertFalse(
				frappe.get_meta("Sales Invoice").has_field("branch")
				and frappe.db.get_value("Sales Invoice", result["name"], "branch")
			)
			return

		branch = (
			frappe.db.get_value("Branch", {}, "name")
			or frappe.get_doc({"doctype": "Branch", "branch": "_PNXT_TEST_BRANCH"})
			.insert(ignore_permissions=True)
			.name
		)
		self._set_profile(branch=branch)

		result = self._submit_data(self._data())

		doc = frappe.get_doc("Sales Invoice", result["name"])
		self.assertEqual(doc.branch, branch)
		self.assertTrue(all(row.branch == branch for row in doc.items))


class TestSubmitIsAProperEndpoint(_SubmitBase):
	def test_it_accepts_post_only(self):
		self.assertIn(invoices.submit_invoice, frappe.whitelisted)
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[invoices.submit_invoice], ["POST"])

	def test_frappe_validates_the_argument_types_for_both_calling_forms(self):
		draft = invoices.update_invoice(json.dumps(self._data()))
		body = json.dumps(draft, default=str)

		# what the cashier screens send (two JSON strings)
		first = frappe.call(invoices.submit_invoice, invoice=body, data="{}")
		self.assertEqual(first["status"], 1)

		# what the offline sync sends (everything nested in one JSON string)
		other = invoices.update_invoice(json.dumps(self._data()))
		nested = json.dumps({"invoice": json.loads(json.dumps(other, default=str)), "data": {}})
		second = frappe.call(invoices.submit_invoice, data=nested)
		self.assertEqual(second["status"], 1)

	def test_a_list_instead_of_an_invoice_is_refused_by_frappe_itself(self):
		with self.assertRaises(frappe.exceptions.FrappeTypeError):
			frappe.call(invoices.submit_invoice, invoice=[1, 2], data="{}")
