# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""A coupon authorizes its own discount on the whole invoice, not any discount the client asks for."""

import json
from unittest.mock import patch

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase

COUPON = "PNXTHEADERCOUPON"
CART_LINES = 3  # build_invoice prices them 10, 11 and 12
CART_TOTAL = 33.0


class TestCouponHeaderDiscount(_SubmitPathBase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("coupon_header_discount_test")
		self.addCleanup(frappe.db.rollback, save_point="coupon_header_discount_test")
		self._set_cashier_discount(allowed=0, maximum=0)

	def _set_cashier_discount(self, allowed, maximum):
		settings = frappe.db.get_value("POS Settings", {"pos_profile": self.profile.name})
		values = {"allow_user_to_edit_additional_discount": allowed, "max_discount_allowed": maximum}
		if settings:
			frappe.db.set_value("POS Settings", settings, values)
		else:
			frappe.get_doc({"doctype": "POS Settings", "pos_profile": self.profile.name, **values}).insert(
				ignore_permissions=True
			)

	def _coupon(self, **values):
		return frappe.get_doc(
			{
				"doctype": "POS Coupon",
				"coupon_name": "_PNXT header coupon",
				"coupon_code": COUPON,
				"coupon_type": "Promotional",
				"company": self.profile.company,
				"discount_type": "Percentage",
				"discount_percentage": 5,
				"apply_on": "Grand Total",
				"maximum_use": 100,
				**values,
			}
		).insert(ignore_permissions=True)

	def _draft(self, discount, **extra):
		data = build_invoice(self.profile, self.items, CART_LINES)
		data.update({"coupon_code": COUPON, "discount_amount": discount, **extra})
		return invoices.update_invoice(json.dumps(data))

	def _assert_refused(self, discount, **extra):
		with self.assertRaisesRegex(frappe.ValidationError, "Coupon .* allows a discount of at most"):
			self._draft(discount, **extra)

	def test_the_coupons_own_discount_is_accepted(self):
		self._coupon()
		draft = self._draft(1.65)
		self.assertAlmostEqual(draft["grand_total"], CART_TOTAL - 1.65, places=2)

	def test_a_small_coupon_does_not_unlock_a_larger_discount(self):
		self._coupon()
		self._assert_refused(30)
		self._assert_refused(0, additional_discount_percentage=90)

	def test_the_coupons_maximum_and_minimum_amounts_are_enforced(self):
		coupon = self._coupon(discount_percentage=50, max_amount=4)
		self._draft(4)
		self._assert_refused(10)

		coupon.db_set("min_amount", CART_TOTAL + 1)
		self._assert_refused(4)

	def test_a_grand_total_coupon_also_covers_the_tax(self):
		self._coupon(discount_percentage=10)
		account = frappe.db.get_value(
			"Account", {"company": self.profile.company, "account_type": "Tax", "is_group": 0}, "name"
		)
		tax = {"charge_type": "On Net Total", "account_head": account, "description": "VAT", "rate": 10}
		self._draft(3.63, taxes=[tax])  # 10% of 33 + 3.30
		self._assert_refused(4, taxes=[tax])

	def test_the_cashiers_own_allowance_is_added_to_the_coupon(self):
		self._coupon()
		self._set_cashier_discount(allowed=1, maximum=10)
		self._draft(1.65 + 3.3)
		self._assert_refused(6)

	def test_a_cashier_without_a_limit_is_not_held_to_the_coupon(self):
		self._coupon()
		self._set_cashier_discount(allowed=1, maximum=0)
		self._draft(20)

	def test_a_coupon_does_not_unlock_an_order_rule_of_another_coupon(self):
		self._coupon()
		rule = frappe._dict(
			name="TXN-OTHER-COUPON",
			company=self.profile.company,
			rate_or_discount="Discount Percentage",
			discount_percentage=90,
			coupon_code_based=1,
		)
		real_get_all = frappe.get_all

		def get_all(doctype, *args, **kwargs):
			if doctype == "Pricing Rule" and (kwargs.get("filters") or {}).get("apply_on") == "Transaction":
				return [rule]
			return real_get_all(doctype, *args, **kwargs)

		with patch("pos_next.api.pricing.frappe.get_all", side_effect=get_all):
			self._assert_refused(25)


class TestOfflineHeaderDiscount(TestCouponHeaderDiscount):
	"""An offline sale is held to the same limits, give or take the offline price tolerance.

	``offline_id`` comes from the client, so on its own it must not switch the check off.
	"""

	TOLERANCE_PCT = 10  # 3.30 on this cart

	def setUp(self):
		super().setUp()
		tolerance = patch(
			"pos_next.api.pricing.get_offline_price_tolerance_pct", return_value=self.TOLERANCE_PCT
		)
		tolerance.start()
		self.addCleanup(tolerance.stop)

	def _draft(self, discount, **extra):
		return super()._draft(discount, offline_id="pos_offline_test-header-discount", **extra)

	def test_an_offline_id_does_not_unlock_a_discount(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Additional invoice discount is not allowed"):
			self._draft(30, coupon_code=None)

	def test_a_small_difference_is_accepted(self):
		self._draft(3, coupon_code=None)

	def test_the_cashiers_limit_applies(self):
		self._set_cashier_discount(allowed=1, maximum=20)
		self._draft(6, coupon_code=None)
		with self.assertRaisesRegex(frappe.ValidationError, "exceeds maximum allowed discount"):
			self._draft(30, coupon_code=None)

	# The coupon grants what it does online, plus the tolerance
	def test_the_coupons_maximum_and_minimum_amounts_are_enforced(self):
		self._coupon(discount_percentage=50, max_amount=4)
		self._draft(4 + 3.3)
		self._assert_refused(10)

	def test_a_grand_total_coupon_also_covers_the_tax(self):
		self.skipTest("Same calculation online and offline")

	def test_the_cashiers_own_allowance_is_added_to_the_coupon(self):
		self._coupon()
		self._set_cashier_discount(allowed=1, maximum=10)
		self._draft(1.65 + 3.3 + 3.3)
		self._assert_refused(9)
