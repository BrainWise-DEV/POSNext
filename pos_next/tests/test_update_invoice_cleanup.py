# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""update_invoice: behaviour that must hold however the code is organised."""

import json
from unittest.mock import patch

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase


class _UpdateBase(_SubmitPathBase):
	def _data(self, lines=2, **extra):
		data = build_invoice(self.profile, self.items, lines)
		data.update(extra)
		return data

	def _update(self, **extra):
		return invoices.update_invoice(json.dumps(self._data(**extra)))

	def _saved(self, draft):
		"""The draft as saved: the response of update_invoice is only its name and totals."""
		return frappe.get_doc("Sales Invoice", draft["name"])

	def _set_profile(self, **values):
		for field, value in values.items():
			frappe.db.set_value("POS Profile", self.profile.name, field, value)
		frappe.clear_document_cache("POS Profile", self.profile.name)


class TestTypedCustomer(_UpdateBase):
	"""A customer typed at the till that does not exist yet is created."""

	def test_it_is_created_with_a_customer_group_and_territory_ERPNext_accepts(self):
		draft = self._update(customer="_PNXT Typed Customer")

		customer = frappe.get_doc("Customer", self._saved(draft).customer)
		self.assertEqual(customer.customer_name, "_PNXT Typed Customer")
		self.assertFalse(frappe.db.get_value("Customer Group", customer.customer_group, "is_group"))
		self.assertFalse(frappe.db.get_value("Territory", customer.territory, "is_group"))

	def test_a_default_that_is_a_group_node_is_not_used(self):
		root = frappe.db.get_value("Customer Group", {"is_group": 1}, "name")
		with patch.object(frappe.db, "get_single_value", return_value=root):
			self.assertNotEqual(invoices._leaf_default("Customer Group", "customer_group"), root)

	def test_a_default_that_is_a_leaf_is_used(self):
		leaf = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		with patch.object(frappe.db, "get_single_value", return_value=leaf):
			self.assertEqual(invoices._leaf_default("Customer Group", "customer_group"), leaf)

	def test_a_creation_failure_is_the_error_the_cashier_sees(self):
		with patch.object(invoices, "_leaf_default", return_value="No Such Group"):
			with self.assertRaises(frappe.LinkValidationError) as ctx:
				self._update(customer="_PNXT Typed Customer 2")
		self.assertIn("No Such Group", str(ctx.exception))

	def test_an_existing_customer_is_left_alone(self):
		before = frappe.db.count("Customer")

		self._update()

		self.assertEqual(frappe.db.count("Customer"), before)


class TestManualRateEdit(_UpdateBase):
	def _edited(self, rate):
		data = self._data()
		row = data["items"][0]
		row.update(is_rate_manually_edited=1, original_rate=row["rate"], rate=rate)
		return data

	def _settings(self, allow, max_discount=100):
		settings = frappe.db.get_value("POS Settings", {"pos_profile": self.profile.name})
		frappe.db.set_value(
			"POS Settings", settings, {"allow_user_to_edit_rate": allow, "max_discount_allowed": max_discount}
		)

	def test_an_edit_is_refused_when_the_profile_does_not_allow_it(self):
		self._settings(allow=0)

		with self.assertRaises(frappe.ValidationError):
			invoices.update_invoice(json.dumps(self._edited(rate=5)))

	def test_an_edit_is_accepted_when_the_profile_allows_it(self):
		self._settings(allow=1)

		draft = invoices.update_invoice(json.dumps(self._edited(rate=5)))

		self.assertEqual(self._saved(draft).items[0].rate, 5)

	def test_settings_are_read_once_however_many_rows_are_edited(self):
		self._settings(allow=1)
		data = self._data(lines=4)
		for row in data["items"]:
			row.update(is_rate_manually_edited=1, original_rate=row["rate"], rate=row["rate"] - 1)
		reads = []
		real = frappe.db.get_value

		def spy(doctype, *args, **kwargs):
			# the rate-edit settings only (other code in the save reads other POS Settings fields)
			if doctype == "POS Settings" and "allow_user_to_edit_rate" in str(args):
				reads.append(1)
			return real(doctype, *args, **kwargs)

		with patch.object(frappe.db, "get_value", spy):
			invoices.update_invoice(json.dumps(data))

		self.assertEqual(len(reads), 1)

	def test_a_plain_cart_does_not_read_the_settings_at_all(self):
		reads = []
		real = frappe.db.get_value

		def spy(doctype, *args, **kwargs):
			# the rate-edit settings only (other code in the save reads other POS Settings fields)
			if doctype == "POS Settings" and "allow_user_to_edit_rate" in str(args):
				reads.append(1)
			return real(doctype, *args, **kwargs)

		with patch.object(frappe.db, "get_value", spy):
			self._update()

		self.assertEqual(reads, [])


class TestRoundingFollowsTheProfile(_UpdateBase):
	def test_rounding_is_off_when_the_profile_says_so(self):
		self._set_profile(disable_rounded_total=1)
		self.assertEqual(self._saved(self._update()).disable_rounded_total, 1)

	def test_rounding_is_on_when_the_profile_says_so(self):
		self._set_profile(disable_rounded_total=0)
		self.assertEqual(self._saved(self._update()).disable_rounded_total, 0)


class TestTotals(_UpdateBase):
	def test_totals_are_calculated_by_the_save(self):
		draft = self._update()

		saved = self._saved(draft)
		rates = sum(row.rate for row in saved.items)
		self.assertEqual(draft["total"], rates)  # the summary, and
		self.assertEqual(draft["grand_total"], rates)
		self.assertEqual(saved.base_grand_total, rates)  # the saved draft agree

	def test_a_draft_with_nothing_to_charge_has_zero_totals_not_none(self):
		data = self._data()
		for row in data["items"]:
			row["rate"] = row["price_list_rate"] = 0
		data["payments"] = []

		draft = invoices.update_invoice(json.dumps(data))

		self.assertEqual(draft["grand_total"], 0)
		self.assertEqual(self._saved(draft).base_grand_total, 0)


class TestReturnsAndPricingRules(_UpdateBase):
	def test_pricing_rule_names_are_cleared_after_being_read(self):
		data = self._data()
		data["items"][0]["pricing_rules"] = '["PRLE-0001"]'  # ERPNext's JSON form is understood too

		draft = invoices.update_invoice(json.dumps(data))

		self.assertFalse(self._saved(draft).items[0].pricing_rules)


class TestEndpoint(_UpdateBase):
	def test_post_only_with_frappe_checking_the_argument(self):
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[invoices.update_invoice], ["POST"])
		with self.assertRaises(frappe.exceptions.FrappeTypeError):
			frappe.call(invoices.update_invoice, data=[1, 2])
		draft = frappe.call(invoices.update_invoice, data=json.dumps(self._data()))
		self.assertTrue(draft["name"])
