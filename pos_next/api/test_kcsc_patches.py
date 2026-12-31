# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""KCSC patches: the POS customer list (P1) and the get_items fast path (P4)."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from pos_next.api import customers, items

GROUP = "_KCSC Test Group"
SHOP_USER = customers.KCSC_WEB_SHOP_USER


class TestKcscPatches(FrappeTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("kcsc")
		self.addCleanup(frappe.db.rollback, save_point="kcsc")
		self.tag = frappe.generate_hash(length=8)

	# -- P1: customers ---------------------------------------------------

	def _customer(self, label: str, owner: str, group: str, **fields) -> str:
		doc = frappe.new_doc("Customer")
		doc.update(
			{
				"name": f"{self.tag}-{label}",
				"customer_name": f"{self.tag} {label}",
				"customer_group": group,
				"owner": owner,
				"creation": "2099-01-01 00:00:00",
				"modified": "2099-01-01 00:00:00",
				**fields,
			}
		)
		doc.db_insert()
		return doc.name

	def _pos_invoice(self, customer: str, **fields):
		doc = frappe.new_doc("Sales Invoice")
		doc.update({"name": f"SI-{customer}", "customer": customer, "is_pos": 1, "docstatus": 1, **fields})
		doc.db_insert()

	def _names(self, groups=(), default_customer=None, shop_user_exists=True, **kwargs) -> set[str]:
		profile = frappe._dict(
			name="P", customer=default_customer, customer_groups=[{"customer_group": g} for g in groups]
		)
		real_exists = frappe.db.exists

		def exists(doctype, *args, **kw):
			if doctype == "User" and args == (SHOP_USER,):
				return shop_user_exists
			return real_exists(doctype, *args, **kw)

		with (
			patch("pos_next.api.customers.ensure_pos_user"),
			patch("pos_next.api.customers.frappe.get_cached_doc", return_value=profile),
			patch.object(frappe.db, "exists", side_effect=exists),
		):
			rows = customers.get_customers(pos_profile="P", limit=50, **kwargs)
		self.assertFalse([row for row in rows if "modified" in row])
		return {row["name"] for row in rows if row["name"].startswith(self.tag)}

	def test_web_shop_customers_are_left_out_unless_the_pos_needs_them(self):
		web = self._customer("web", SHOP_USER, "General")
		cashier = self._customer("cashier", "Administrator", "General")
		buyer = self._customer("buyer", SHOP_USER, "General")
		cancelled = self._customer("cancelled", SHOP_USER, "General")
		default = self._customer("default", SHOP_USER, "General")
		grouped = self._customer("grouped", SHOP_USER, GROUP)
		self._pos_invoice(buyer)
		self._pos_invoice(cancelled, docstatus=2)

		self.assertEqual(
			self._names(["General", GROUP], default_customer=default), {cashier, buyer, default, grouped}
		)
		# searching still finds every customer
		self.assertIn(web, self._names(["General", GROUP], search_term=self.tag))

	def test_customers_outside_the_profile_groups_stay_hidden(self):
		inside = self._customer("inside", "Administrator", GROUP)
		self._customer("outside", "Administrator", "General")
		self._pos_invoice(self._customer("outside-buyer", SHOP_USER, "General"))
		self.assertEqual(self._names([GROUP]), {inside})

	def test_disabled_customers_only_in_a_delta_sync(self):
		disabled = self._customer("disabled", SHOP_USER, "General", disabled=1)
		self._pos_invoice(disabled)
		self.assertEqual(self._names(), set())
		self.assertEqual(self._names(modified_since="2098-01-01"), {disabled})
		self.assertEqual(self._names(modified_since="2099-06-01"), set())

	def test_sites_without_the_web_shop_user_keep_the_plain_list(self):
		with patch("pos_next.api.customers._list_pos_customers") as pos_list:
			self._names(shop_user_exists=False)
		pos_list.assert_not_called()

	# -- P4: items -------------------------------------------------------

	def _item(self, label: str, item_name: str, barcodes=()) -> str:
		doc = frappe.new_doc("Item")
		doc.update(
			{
				"name": f"{self.tag}-{label}",
				"item_code": f"{self.tag}-{label}",
				"item_name": item_name,
				"item_group": GROUP,
				"stock_uom": "Nos",
				"is_sales_item": 1,
				"is_stock_item": 1,
			}
		)
		doc.db_insert()
		for barcode in barcodes:
			row = frappe.new_doc("Item Barcode")
			row.update(
				{
					"name": frappe.generate_hash(length=10),
					"parent": doc.name,
					"parenttype": "Item",
					"parentfield": "barcodes",
					"barcode": barcode,
					"uom": "Nos",
				}
			)
			row.db_insert()
		return doc.name

	def _browse(self, **kwargs) -> list[dict]:
		profile = frappe._dict(
			name="P",
			warehouse="_KCSC WH",
			selling_price_list="_KCSC PL",
			hide_unavailable_items=kwargs.pop("hide_unavailable", 0),
		)
		with (
			patch("pos_next.api.items.ensure_pos_user"),
			patch("pos_next.api.items.frappe.get_cached_doc", return_value=profile),
			patch("pos_next.api.items._get_pos_profile_allowed_item_groups", return_value=[GROUP]),
			patch("pos_next.api.items._get_allowed_profile_brands", return_value=[]),
		):
			return items.get_items("P", **kwargs)

	def _browse_both(self, **kwargs) -> tuple[list[dict], list[dict]]:
		with patch("pos_next.api.items.frappe.log_error") as log_error:
			fast = self._browse(**kwargs)
		log_error.assert_not_called()  # an error would silently fall back to the original query
		with patch("pos_next.api.items._kcsc_fast_items_page", return_value=None):
			original = self._browse(**kwargs)
		return fast, original

	def test_fast_path_returns_what_the_original_query_returns(self):
		in_stock = self._item("a", "B name", barcodes=[f"{self.tag}1", f"{self.tag}2"])
		self._item("b", "A name", barcodes=[f"{self.tag}3"])
		self._item("c", "C name")
		stock = frappe.new_doc("Bin")
		stock.update({"name": self.tag, "item_code": in_stock, "warehouse": "_KCSC WH", "actual_qty": 4})
		stock.db_insert()

		for kwargs in ({}, {"start": 1, "limit": 1}, {"start": 9}, {"hide_unavailable": 1}):
			fast, original = self._browse_both(**kwargs)
			self.assertEqual(fast, original, kwargs)
		self.assertEqual([row["item_code"] for row in fast], [in_stock])
		self.assertEqual(set(fast[0]["barcode"].split(",")), {f"{self.tag}1", f"{self.tag}2"})

	def test_search_does_not_use_the_fast_path(self):
		self._item("a", "Searched")
		with patch("pos_next.api.items._kcsc_fast_items_page") as fast_page:
			self.assertEqual(len(self._browse(search_term="Searched")), 1)
		fast_page.assert_not_called()

	def test_same_item_names_are_paged_without_gaps(self):
		codes = [self._item(str(n), "Same name") for n in range(6)]
		seen = [row["item_code"] for start in range(0, 6, 2) for row in self._browse(start=start, limit=2)]
		self.assertEqual(seen, codes)
