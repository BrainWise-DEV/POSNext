# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from pos_next.api import customers, security


class TestCustomerSearchSecurity(FrappeTestCase):
	def test_ensure_desk_user_blocks_guest_disabled_and_website_users(self):
		with self.assertRaises(frappe.AuthenticationError):
			security.ensure_desk_user("Guest")

		with patch(
			"pos_next.api.security.frappe.db.get_value",
			return_value={"enabled": 0, "user_type": "System User"},
		):
			with self.assertRaises(frappe.PermissionError):
				security.ensure_desk_user("disabled@example.com")

		with patch(
			"pos_next.api.security.frappe.db.get_value",
			return_value={"enabled": 1, "user_type": "Website User"},
		):
			with self.assertRaises(frappe.PermissionError):
				security.ensure_desk_user("portal@example.com")

	def test_ensure_pos_user_enforces_profile_assignment(self):
		with patch(
			"pos_next.api.security.frappe.db.get_value",
			return_value={"enabled": 1, "user_type": "System User"},
		):
			with self.assertRaises(frappe.ValidationError):
				security.ensure_pos_user("", user="cashier@example.com")

			with (
				patch("pos_next.api.security.frappe.get_roles", return_value=["POSNext Cashier"]),
				patch("pos_next.api.security.frappe.db.exists", return_value=None),
			):
				with self.assertRaises(frappe.PermissionError):
					security.ensure_pos_user("Other POS", user="cashier@example.com")

			with (
				patch("pos_next.api.security.frappe.get_roles", return_value=["POSNext Cashier"]),
				patch("pos_next.api.security.frappe.db.exists", return_value="ROW-1"),
			):
				self.assertEqual(
					security.ensure_pos_user("Main POS", user="cashier@example.com"),
					"cashier@example.com",
				)

	def test_get_customers_caps_limit_zero_negative_and_large_limit(self):
		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=True),
			patch("pos_next.api.customers.frappe.get_cached_doc", return_value=frappe._dict()),
			patch("pos_next.api.customers.frappe.get_list", return_value=[]) as mock_get_list,
		):
			customers.get_customers(pos_profile="Main POS", limit=0)
			self.assertEqual(mock_get_list.call_args.kwargs["limit_page_length"], customers.MAX_CUSTOMERS_LIMIT)

			customers.get_customers(pos_profile="Main POS", limit=-10)
			self.assertEqual(mock_get_list.call_args.kwargs["limit_page_length"], customers.MAX_CUSTOMERS_LIMIT)

			customers.get_customers(pos_profile="Main POS", limit=999999)
			self.assertEqual(mock_get_list.call_args.kwargs["limit_page_length"], customers.MAX_CUSTOMERS_LIMIT)

			customers.get_customers(pos_profile="Main POS", limit=15)
			self.assertEqual(mock_get_list.call_args.kwargs["limit_page_length"], 15)

	def test_get_customers_requires_pos_profile_and_enforces_permissions(self):
		with patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"):
			with self.assertRaises(frappe.ValidationError):
				customers.get_customers()
			with self.assertRaises(frappe.ValidationError):
				customers.get_customers(pos_profile="")

		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.customers.ensure_pos_user",
				side_effect=frappe.PermissionError("No access"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				customers.get_customers(pos_profile="Other POS")

		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=False),
		):
			with self.assertRaises(frappe.PermissionError):
				customers.get_customers(pos_profile="Main POS")

	def test_get_customers_filters_by_profile_customer_groups_and_descendants(self):
		profile_doc = frappe._dict(
			name="Retail POS",
			customer_groups=[frappe._dict(customer_group="Retail")],
		)
		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=True),
			patch("pos_next.api.customers.frappe.get_cached_doc", return_value=profile_doc),
			patch("pos_next.api.customers.get_descendants_of", return_value=["Retail VIP"]),
			patch("pos_next.api.customers.frappe.get_list", return_value=[]) as mock_get_list,
		):
			customers.get_customers(search_term="ali", pos_profile="Retail POS", limit=20)
			filters = mock_get_list.call_args.kwargs["filters"]
			self.assertEqual(filters["customer_group"], ["in", ["Retail", "Retail VIP"]])
			self.assertEqual(filters["disabled"], 0)

	def test_get_customer_details_enforces_profile_group_permission_and_filters_fields(self):
		full_doc = frappe._dict(
			name="CUST-001",
			customer_name="Jane Doe",
			customer_group="Retail",
			mobile_no="123456",
			email_id="jane@example.com",
			disabled=0,
			tax_id="SECRET-TAX-999",
			credit_limits=[{"credit_limit": 50000}],
			accounts=[{"account": "Secret AR"}],
			owner="Administrator",
		)
		with patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"):
			with self.assertRaises(frappe.ValidationError):
				customers.get_customer_details("CUST-001")

		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch(
				"pos_next.api.customers.ensure_pos_user",
				side_effect=frappe.PermissionError("No access"),
			),
		):
			with self.assertRaises(frappe.PermissionError):
				customers.get_customer_details("CUST-001", pos_profile="Other POS")

		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=False),
		):
			with self.assertRaises(frappe.PermissionError):
				customers.get_customer_details("CUST-001", pos_profile="Main POS")

		restricted_profile = frappe._dict(
			name="Wholesale POS",
			customer="Walk-In Wholesale",
			customer_groups=[frappe._dict(customer_group="Wholesale")],
		)
		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=True),
			patch("pos_next.api.customers.frappe.get_doc", return_value=full_doc),
			patch("pos_next.api.customers.frappe.get_cached_doc", return_value=restricted_profile),
			patch("pos_next.api.customers.get_descendants_of", return_value=[]),
		):
			with self.assertRaises(frappe.PermissionError):
				customers.get_customer_details("CUST-001", pos_profile="Wholesale POS")

		retail_profile = frappe._dict(
			name="Retail POS",
			customer_groups=[frappe._dict(customer_group="Retail")],
		)
		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=True),
			patch("pos_next.api.customers.frappe.get_doc", return_value=full_doc),
			patch("pos_next.api.customers.frappe.get_cached_doc", return_value=retail_profile),
			patch("pos_next.api.customers.get_descendants_of", return_value=[]),
		):
			result = customers.get_customer_details("CUST-001", pos_profile="Retail POS")
			self.assertEqual(result["name"], "CUST-001")
			self.assertEqual(result["customer_name"], "Jane Doe")
			self.assertNotIn("tax_id", result)
			self.assertNotIn("credit_limits", result)
			self.assertNotIn("accounts", result)
			self.assertNotIn("owner", result)

		default_walkin_profile = frappe._dict(
			name="Wholesale POS",
			customer="CUST-001",
			customer_groups=[frappe._dict(customer_group="Wholesale")],
		)
		with (
			patch("pos_next.api.customers.ensure_desk_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.ensure_pos_user", return_value="cashier@example.com"),
			patch("pos_next.api.customers.frappe.has_permission", return_value=True),
			patch("pos_next.api.customers.frappe.get_doc", return_value=full_doc),
			patch("pos_next.api.customers.frappe.get_cached_doc", return_value=default_walkin_profile),
			patch("pos_next.api.customers.get_descendants_of", return_value=[]),
		):
			result = customers.get_customer_details("CUST-001", pos_profile="Wholesale POS")
			self.assertEqual(result["name"], "CUST-001")
