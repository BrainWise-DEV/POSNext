# Copyright (c) 2025, BrainWise and contributors
# For license information, please see license.txt

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from pos_next.api.offers import validate_coupon


class TestValidateCoupon(FrappeTestCase):
	# Only the two database calls validate_coupon makes are replaced; the rest of frappe.db stays real.
	# (Replacing the whole of frappe.db with a mock breaks the translation lookup that _() does for the
	# message: it reads the language from the mock and tries to cache it, pickling the mock.)
	@patch("pos_next.api.offers.frappe.db.get_value")
	@patch("pos_next.api.offers.frappe.db.table_exists")
	def test_coupons_not_enabled_takes_precedence_over_missing_customer(
		self, mock_table_exists, mock_get_value
	):
		"""Table-existence must be checked before the customer requirement, so a
		site without POS Coupon set up reports the accurate reason even when no
		customer is selected either."""
		mock_table_exists.return_value = False

		result = validate_coupon(coupon_code="SAVE10", company="Test Company", customer=None)

		self.assertFalse(result["valid"])
		self.assertEqual(result["message"], "Coupons are not enabled")
		# Must never reach the coupon lookup (get_value may still be called by
		# unrelated framework internals, e.g. translation lookups for _()).
		for call in mock_get_value.call_args_list:
			self.assertNotEqual(call.args[0] if call.args else None, "POS Coupon")

	@patch("pos_next.api.offers.frappe.db.get_value")
	@patch("pos_next.api.offers.frappe.db.table_exists")
	def test_missing_customer_is_rejected_with_friendly_message(self, mock_table_exists, mock_get_value):
		"""No customer selected must return a clean message, not crash on the
		coupon lookup (regression test for PN-77)."""
		mock_table_exists.return_value = True

		result = validate_coupon(coupon_code="SAVE10", company="Test Company", customer=None)

		self.assertFalse(result["valid"])
		self.assertEqual(result["message"], "Please choose a customer")
		for call in mock_get_value.call_args_list:
			self.assertNotEqual(call.args[0] if call.args else None, "POS Coupon")

	@patch("pos_next.api.offers.frappe.db.get_value")
	@patch("pos_next.api.offers.frappe.db.table_exists")
	def test_empty_string_customer_is_also_rejected(self, mock_table_exists, mock_get_value):
		"""The frontend sends '' rather than omitting the param — must be treated
		the same as no customer at all."""
		mock_table_exists.return_value = True

		result = validate_coupon(coupon_code="SAVE10", company="Test Company", customer="")

		self.assertFalse(result["valid"])
		self.assertEqual(result["message"], "Please choose a customer")

	@patch("pos_next.api.offers.frappe.db.get_value")
	@patch("pos_next.api.offers.frappe.db.table_exists")
	def test_valid_customer_proceeds_to_coupon_lookup(self, mock_table_exists, mock_get_value):
		mock_table_exists.return_value = True
		mock_get_value.return_value = None  # coupon not found

		result = validate_coupon(coupon_code="SAVE10", company="Test Company", customer="Customer A")

		self.assertFalse(result["valid"])
		self.assertEqual(result["message"], "Invalid coupon code")
		mock_get_value.assert_any_call(
			"POS Coupon", {"coupon_code": "SAVE10", "company": "Test Company"}, ["*"], as_dict=1
		)
