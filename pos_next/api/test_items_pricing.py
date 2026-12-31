# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

import unittest

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from pos_next.api.items import (
	_fetch_item_uom_prices,
	_fetch_template_min_prices_map,
	_fetch_uom_prices_map,
	_resolve_item_display_price,
	get_item_variants,
	get_items,
	get_items_bulk,
	search_by_barcode,
)


class TestResolveItemDisplayPrice(unittest.TestCase):
	"""Unit tests for the shared price-resolution helper."""

	def test_explicit_zero_stock_uom_price_is_marked_has_price(self):
		rate, uom, has_price = _resolve_item_display_price("SAMPLE-001", "Nos", {"Nos": 0.0, "Box": 10.0}, {})
		self.assertEqual(rate, 0.0)
		self.assertEqual(uom, "Nos")
		self.assertTrue(has_price)

	def test_blank_uom_price_beats_unrelated_uom(self):
		rate, uom, has_price = _resolve_item_display_price(
			"ITEM-001", "Nos", {"Box": 120.0, "": 12.5}, {"ITEM-001": {"Box": 10}}
		)
		self.assertEqual(rate, 12.5)
		self.assertEqual(uom, "Nos")
		self.assertTrue(has_price)

	def test_non_stock_uom_converts_using_conversion_factor(self):
		rate, uom, has_price = _resolve_item_display_price(
			"ITEM-002", "Nos", {"Box": 120.0}, {"ITEM-002": {"Box": 12}}
		)
		self.assertEqual(rate, 10.0)
		self.assertEqual(uom, "Nos")
		self.assertTrue(has_price)

	def test_non_stock_uom_without_conversion_keeps_price_uom(self):
		rate, uom, has_price = _resolve_item_display_price("ITEM-003", "Nos", {"Box": 50.0}, {})
		self.assertEqual(rate, 50.0)
		self.assertEqual(uom, "Box")
		self.assertTrue(has_price)

	def test_template_derived_price_including_explicit_zero(self):
		rate, uom, has_price = _resolve_item_display_price("TPL-001", "Nos", {}, {}, derived_price=0.0)
		self.assertEqual(rate, 0.0)
		self.assertEqual(uom, "Nos")
		self.assertTrue(has_price)

	def test_missing_price_returns_zero_and_has_price_false(self):
		rate, uom, has_price = _resolve_item_display_price("UNPRICED-001", "Nos", {}, {})
		self.assertEqual(rate, 0.0)
		self.assertEqual(uom, "Nos")
		self.assertFalse(has_price)


class TestPOSItemPricingDB(FrappeTestCase):
	"""Integration tests verifying get_items / get_items_bulk / get_item_variants / search_by_barcode."""

	def setUp(self):
		super().setUp()
		self.prefix = f"_PNXT_PRICE_{frappe.generate_hash(length=6)}"
		self.company = frappe.db.get_value("Company", {}, "name")
		self.currency = frappe.db.get_value("Company", self.company, "default_currency") or "SAR"
		self.warehouse = frappe.db.get_value(
			"Warehouse", {"company": self.company, "is_group": 0, "disabled": 0}, "name"
		)
		self.item_group = f"{self.prefix}_Group"
		frappe.get_doc(
			{
				"doctype": "Item Group",
				"item_group_name": self.item_group,
				"parent_item_group": "All Item Groups",
				"is_group": 0,
				"custom_is_publish": 0,
			}
		).insert(ignore_permissions=True)

		self.price_list = f"{self.prefix}_PL"
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": self.price_list,
				"currency": self.currency,
				"selling": 1,
				"enabled": 1,
				"custom_magento_selling": 0,
			}
		).insert(ignore_permissions=True)

		self.other_price_list = f"{self.prefix}_OTHER_PL"
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": self.other_price_list,
				"currency": self.currency,
				"selling": 1,
				"enabled": 1,
				"custom_magento_selling": 0,
			}
		).insert(ignore_permissions=True)

		self.pos_profile = f"{self.prefix}_Profile"
		income_account = frappe.db.get_value("Company", self.company, "default_income_account")
		cost_center = frappe.db.get_value("Company", self.company, "cost_center")
		write_off_account = (
			frappe.db.get_value("Company", self.company, "write_off_account") or income_account
		)
		mop = frappe.db.get_value("Mode of Payment Account", {"company": self.company}, "parent")
		if not mop:
			cash_account = frappe.db.get_value(
				"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}, "name"
			) or frappe.db.get_value(
				"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
			)
			mop = f"{self.prefix}_Cash"
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": mop,
					"type": "Cash",
					"accounts": [{"company": self.company, "default_account": cash_account}],
				}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "POS Profile",
				"name": self.pos_profile,
				"company": self.company,
				"warehouse": self.warehouse,
				"currency": self.currency,
				"selling_price_list": self.price_list,
				"write_off_account": write_off_account,
				"write_off_cost_center": cost_center,
				"income_account": income_account,
				"cost_center": cost_center,
				"item_groups": [{"item_group": self.item_group}],
				"payments": [{"mode_of_payment": mop, "default": 1}],
			}
		).insert(ignore_permissions=True)

		self.customer = f"{self.prefix}_Customer"
		customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": self.customer,
				"customer_group": customer_group,
				"territory": territory,
				"custom_is_publish": 0,
			}
		).insert(ignore_permissions=True)

		self.item_attribute = f"{self.prefix}_Size"
		frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": self.item_attribute,
				"custom_publish_to_magento": 0,
				"item_attribute_values": [
					{"attribute_value": "Small", "abbr": "S"},
					{"attribute_value": "Medium", "abbr": "M"},
					{"attribute_value": "Large", "abbr": "L"},
				],
			}
		).insert(ignore_permissions=True)

	def _make_item(
		self,
		suffix,
		stock_uom="Nos",
		has_variants=0,
		variant_of=None,
		uoms=None,
		barcode=None,
		has_batch_no=0,
		attribute_value=None,
	):
		code = f"{self.prefix}_{suffix}"
		doc_dict = {
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": self.item_group,
			"stock_uom": stock_uom,
			"is_stock_item": 1 if has_batch_no else 0,
			"is_sales_item": 1,
			"has_variants": has_variants,
			"has_batch_no": has_batch_no,
			"custom_is_publish": 0,
		}
		if has_variants:
			doc_dict["attributes"] = [{"attribute": self.item_attribute}]
		if variant_of:
			doc_dict["variant_of"] = variant_of
			doc_dict["attributes"] = [
				{
					"attribute": self.item_attribute,
					"attribute_value": attribute_value or "Small",
				}
			]
		if uoms:
			doc_dict["uoms"] = uoms
		if barcode:
			doc_dict["barcodes"] = [{"barcode": barcode}]
		doc = frappe.get_doc(doc_dict)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		return doc.name

	def _make_item_price(
		self,
		item_code,
		rate,
		price_list=None,
		uom="Nos",
		valid_from=None,
		valid_upto=None,
		customer=None,
		batch_no=None,
		selling=1,
	):
		doc = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list or self.price_list,
				"uom": uom,
				"price_list_rate": rate,
				"valid_from": valid_from,
				"valid_upto": valid_upto,
				"customer": customer,
				"batch_no": batch_no,
				"custom_publish_to_magento": 0,
			}
		)
		doc.insert(ignore_permissions=True)
		if not selling:
			frappe.db.set_value("Item Price", doc.name, "selling", 0, update_modified=False)
		return doc.name

	def test_get_items_and_get_items_bulk_parity_across_price_scenarios(self):
		today = nowdate()
		# 1. Normal priced item
		regular = self._make_item("REGULAR")
		self._make_item_price(regular, 25.5)

		# 2. Intentional zero-priced sample (e.g. "Cerave Sample")
		sample = self._make_item("SAMPLE")
		self._make_item_price(sample, 0.0)

		# 3. Truly unpriced item (no Item Price in POS Profile price list; only in other price list)
		unpriced = self._make_item("UNPRICED")
		self._make_item_price(unpriced, 19.0, price_list=self.other_price_list)

		# 4. Expired price only
		expired = self._make_item("EXPIRED")
		self._make_item_price(expired, 30.0, valid_from=add_days(today, -10), valid_upto=add_days(today, -1))

		# 5. Non-stock UOM price only (1 Box = 10 Nos, Box price = 150 → 15 per Nos)
		box_uom = "Box"
		if not frappe.db.exists("UOM", box_uom):
			frappe.get_doc({"doctype": "UOM", "uom_name": box_uom}).insert(ignore_permissions=True)
		non_stock_uom = self._make_item(
			"NON_STOCK_UOM",
			stock_uom="Nos",
			uoms=[{"uom": "Nos", "conversion_factor": 1}, {"uom": box_uom, "conversion_factor": 10}],
		)
		self._make_item_price(non_stock_uom, 150.0, uom=box_uom)

		# 6. Item Price with selling=0 flag in the selling price list (imported data edge case)
		selling_zero_flag = self._make_item("SELLING_ZERO_FLAG")
		self._make_item_price(selling_zero_flag, 42.0, selling=0)

		# 7. Template item whose price comes from its variants
		template = self._make_item("TEMPLATE", has_variants=1)
		variant_a = self._make_item("VARIANT_A", variant_of=template, attribute_value="Small")
		variant_b = self._make_item("VARIANT_B", variant_of=template, attribute_value="Medium")
		self._make_item_price(variant_a, 80.0)
		self._make_item_price(variant_b, 55.0)

		items_grid = {
			row["item_code"]: row for row in get_items(self.pos_profile, item_group=self.item_group, limit=50)
		}
		items_bulk = {
			row["item_code"]: row
			for row in get_items_bulk(self.pos_profile, item_groups=[self.item_group], limit=50)
		}

		expected = {
			regular: (25.5, True),
			sample: (0.0, True),
			unpriced: (0.0, False),
			expired: (0.0, False),
			non_stock_uom: (15.0, True),
			selling_zero_flag: (42.0, True),
			template: (55.0, True),
		}

		for code, (exp_rate, exp_has_price) in expected.items():
			for label, dataset in (("get_items", items_grid), ("get_items_bulk", items_bulk)):
				self.assertIn(code, dataset, f"{code} missing from {label}")
				row = dataset[code]
				self.assertAlmostEqual(
					row["rate"], exp_rate, places=3, msg=f"{label} rate mismatch for {code}"
				)
				self.assertEqual(
					row["has_price"],
					exp_has_price,
					msg=f"{label} has_price mismatch for {code}",
				)

	def test_customer_and_batch_specific_prices_do_not_leak_into_general_pos_grid(self):
		today = nowdate()
		item_code = self._make_item("PARTY_LEAK", has_batch_no=1)
		batch = frappe.get_doc(
			{"doctype": "Batch", "batch_id": f"{self.prefix}_BATCH", "item": item_code}
		).insert(ignore_permissions=True)

		# Older general price = 50.0
		self._make_item_price(item_code, 50.0, valid_from=add_days(today, -5))
		# Newer customer-specific price = 0.0 (must NOT overwrite general POS price)
		self._make_item_price(item_code, 0.0, valid_from=today, customer=self.customer)
		# Newer batch-specific price = 0.0 (must NOT overwrite general POS price)
		self._make_item_price(item_code, 0.0, valid_from=today, batch_no=batch.name)

		uom_map = _fetch_uom_prices_map([item_code], self.price_list)
		self.assertEqual(uom_map.get(item_code, {}).get("Nos"), 50.0)

		single_map = _fetch_item_uom_prices(item_code, self.price_list)
		self.assertEqual(single_map.get("Nos"), 50.0)

		grid = {r["item_code"]: r for r in get_items(self.pos_profile, item_group=self.item_group, limit=50)}
		self.assertAlmostEqual(grid[item_code]["rate"], 50.0, places=3)
		self.assertTrue(grid[item_code]["has_price"])

		bulk = {
			r["item_code"]: r
			for r in get_items_bulk(self.pos_profile, item_groups=[self.item_group], limit=50)
		}
		self.assertAlmostEqual(bulk[item_code]["rate"], 50.0, places=3)
		self.assertTrue(bulk[item_code]["has_price"])

	def test_template_min_price_excludes_customer_specific_prices(self):
		today = nowdate()
		template = self._make_item("TPL_PARTY", has_variants=1)
		variant = self._make_item("VAR_PARTY", variant_of=template)
		self._make_item_price(variant, 60.0, valid_from=add_days(today, -3))
		self._make_item_price(variant, 0.0, valid_from=today, customer=self.customer)

		min_prices = _fetch_template_min_prices_map([template], self.price_list)
		self.assertEqual(min_prices.get(template), 60.0)

	def test_get_item_variants_distinguishes_explicit_zero_from_unpriced(self):
		template = self._make_item("TPL_VAR_CHECK", has_variants=1)
		var_priced = self._make_item("VAR_PRICED", variant_of=template, attribute_value="Small")
		var_sample = self._make_item("VAR_SAMPLE", variant_of=template, attribute_value="Medium")
		var_unpriced = self._make_item("VAR_UNPRICED", variant_of=template, attribute_value="Large")

		self._make_item_price(var_priced, 12.5)
		self._make_item_price(var_sample, 0.0)

		variants = {v["item_code"]: v for v in get_item_variants(template, self.pos_profile)}
		self.assertAlmostEqual(variants[var_priced]["rate"], 12.5, places=3)
		self.assertTrue(variants[var_priced]["has_price"])
		self.assertAlmostEqual(variants[var_sample]["rate"], 0.0, places=3)
		self.assertTrue(variants[var_sample]["has_price"])
		self.assertAlmostEqual(variants[var_unpriced]["rate"], 0.0, places=3)
		self.assertFalse(variants[var_unpriced]["has_price"])

	def test_search_by_barcode_sets_has_price_accurately(self):
		bc_sample = f"BC{frappe.generate_hash(length=8)}S"
		bc_unpriced = f"BC{frappe.generate_hash(length=8)}U"

		sample = self._make_item("BC_SAMPLE", barcode=bc_sample)
		self._make_item_price(sample, 0.0)
		self._make_item("BC_UNPRICED", barcode=bc_unpriced)

		res_sample = search_by_barcode(bc_sample, self.pos_profile)
		self.assertTrue(res_sample["has_price"])

		res_unpriced = search_by_barcode(bc_unpriced, self.pos_profile)
		self.assertFalse(res_unpriced["has_price"])
