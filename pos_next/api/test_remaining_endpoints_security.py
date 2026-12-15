# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from pos_next.api import credit_sales, email_verification, invoices, promotions, qz
from pos_next.pos_next.report.sales_vs_shifts_report import sales_vs_shifts_report


class TestRemainingEndpointsSecurity(FrappeTestCase):
	def test_removed_unsafe_draft_cleanup_and_return_endpoints_stay_removed(self):
		# PR #453 (v3.0.0) removed these unused/unsafe endpoints from pos_next.api.invoices.
		self.assertFalse(hasattr(invoices, "cleanup_old_drafts"))
		self.assertFalse(hasattr(invoices, "get_invoice_for_return"))
		self.assertFalse(hasattr(invoices, "search_invoices_for_return"))

	def test_return_endpoints_reject_invalid_doctype_and_missing_permissions(self):
		with patch("pos_next.api.invoices.ensure_desk_user", return_value="cashier@example.com"):
			with self.assertRaises(frappe.PermissionError):
				invoices.validate_return_items("SINV-001", [], doctype="User")

		with (
			patch("pos_next.api.invoices.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.invoices.frappe.has_permission",
				side_effect=frappe.PermissionError("No read"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				invoices.validate_return_items("SINV-001", [])
			with self.assertRaises(frappe.PermissionError):
				invoices.get_returnable_invoices()
			with self.assertRaises(frappe.PermissionError):
				invoices.search_invoice_by_number("SINV-001")
			with self.assertRaises(frappe.PermissionError):
				invoices.check_invoice_return_validity("SINV-001")
			with self.assertRaises(frappe.PermissionError):
				invoices.prepare_return_invoice("SINV-001")

		with (
			patch("pos_next.api.invoices.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.invoices.ensure_pos_user", side_effect=frappe.PermissionError("Denied")),
		):
			with self.assertRaises(frappe.PermissionError):
				invoices.get_returnable_invoices(pos_profile="Other POS")
			with self.assertRaises(frappe.PermissionError):
				invoices.search_invoice_by_number("SINV-001", pos_profile="Other POS")

		with (
			patch("pos_next.api.invoices.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.invoices.is_pos_supervisor", return_value=False),
			patch("pos_next.api.invoices.frappe.has_permission", return_value=True),
			patch(
				"pos_next.api.invoices.frappe.db.get_value",
				return_value=frappe._dict(
					user="other@example.com", pos_profile="Main POS", status="Open", docstatus=1
				),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				invoices.prepare_return_invoice("SINV-001", pos_opening_shift="SHIFT-OTHER")

	def test_credit_sales_endpoints_enforce_profile_and_permissions(self):
		with (
			patch("pos_next.api.credit_sales.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.credit_sales.ensure_pos_user",
				side_effect=frappe.PermissionError("No access"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				credit_sales.get_credit_sale_summary("Other POS")
			with self.assertRaises(frappe.PermissionError):
				credit_sales.get_credit_invoices("Other POS")
			with self.assertRaises(frappe.PermissionError):
				credit_sales.get_available_credit("CUST-1", "Test Co", pos_profile="Other POS")

		with (
			patch("pos_next.api.credit_sales.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.credit_sales.frappe.has_permission",
				side_effect=frappe.PermissionError("No Customer read"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				credit_sales.get_customer_balance("CUST-1")
			with self.assertRaises(frappe.PermissionError):
				credit_sales.get_available_credit("CUST-1", "Test Co")

		with (
			patch("pos_next.api.credit_sales.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.credit_sales.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.credit_sales.is_pos_supervisor", return_value=False),
			patch("pos_next.api.credit_sales.frappe.has_permission", return_value=False),
			patch(
				"pos_next.api.credit_sales.frappe.get_doc",
				return_value=frappe._dict(name="SINV-1", pos_profile="Main POS", docstatus=1),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				credit_sales.redeem_customer_credit(
					"SINV-1",
					[{"type": "Invoice", "credit_origin": "SINV-0", "credit_to_redeem": 10}],
				)
			with self.assertRaises(frappe.PermissionError):
				credit_sales.cancel_credit_journal_entries("SINV-1")

		with (
			patch("pos_next.api.credit_sales.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.credit_sales.frappe.db.sql", return_value=[]) as mock_sql,
		):
			credit_sales.get_credit_invoices("Main POS", limit=9999)
			self.assertEqual(mock_sql.call_args.args[1]["limit"], 100)

	def test_email_otp_enforces_pos_profile_access(self):
		with (
			patch("pos_next.api.email_verification.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.email_verification.ensure_pos_user",
				side_effect=frappe.PermissionError("Denied"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				email_verification.send_email_otp("CUST-1", pos_profile="Other POS")
			with self.assertRaises(frappe.PermissionError):
				email_verification.verify_email_otp("CUST-1", "123456", pos_profile="Other POS")

		with (
			patch("pos_next.api.email_verification.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.email_verification.frappe.has_permission", return_value=False),
		):
			with self.assertRaises(frappe.PermissionError):
				email_verification.get_email_verification_status("CUST-1")

	def test_qz_requires_pos_membership_and_caps_message_size(self):
		with (
			patch("pos_next.api.qz.ensure_desk_user", return_value="random_desk@example.com"),
			patch("pos_next.api.qz.is_pos_supervisor", return_value=False),
			patch.object(frappe.db, "exists", return_value=None),
		):
			with self.assertRaises(frappe.PermissionError):
				qz.get_certificate()
			with self.assertRaises(frappe.PermissionError):
				qz.get_certificate_download()
			with self.assertRaises(frappe.PermissionError):
				qz.sign_message("hello")

		with patch("pos_next.api.qz._ensure_qz_pos_user", return_value="cashier@example.com"):
			with self.assertRaises(frappe.ValidationError):
				qz.sign_message("")
			with self.assertRaises(frappe.ValidationError):
				qz.sign_message("x" * (qz.MAX_QZ_MESSAGE_LENGTH + 1))

	def test_referral_endpoints_enforce_permissions(self):
		with (
			patch("pos_next.api.promotions.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.promotions.frappe.has_permission",
				side_effect=frappe.PermissionError("No Customer write"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				promotions.apply_referral_code("REF-1", "CUST-1")

		with (
			patch("pos_next.api.promotions.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.promotions.check_promotion_permissions",
				side_effect=frappe.PermissionError("No promo read"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				promotions.get_referral_codes()
			with self.assertRaises(frappe.PermissionError):
				promotions.get_referral_details("REF-1")

	def test_sales_vs_shifts_report_charts_enforce_access(self):
		with (
			patch(
				"pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report.ensure_desk_user",
				return_value="cashier@example.com",
			),
			patch(
				"pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report.ensure_pos_user",
				side_effect=frappe.PermissionError("Denied"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				sales_vs_shifts_report.get_hourly_breakdown({"pos_profile": "Other POS"})
			with self.assertRaises(frappe.PermissionError):
				sales_vs_shifts_report.get_payment_method_breakdown({"pos_profile": "Other POS"})
			with self.assertRaises(frappe.PermissionError):
				sales_vs_shifts_report.get_daily_trend({"pos_profile": "Other POS"})

		with (
			patch(
				"pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report.ensure_desk_user",
				return_value="cashier@example.com",
			),
			patch(
				"pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report.is_pos_supervisor",
				return_value=False,
			),
			patch(
				"pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report.frappe.has_permission",
				return_value=False,
			),
		):
			with self.assertRaises(frappe.PermissionError):
				sales_vs_shifts_report.get_hourly_breakdown({})
			with self.assertRaises(frappe.PermissionError):
				sales_vs_shifts_report.get_payment_method_breakdown({})
			with self.assertRaises(frappe.PermissionError):
				sales_vs_shifts_report.get_daily_trend({})
