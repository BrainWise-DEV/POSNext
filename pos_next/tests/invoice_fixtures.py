# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""Fixtures for the invoice submit regression tests: stocked items, a realistic cart, a statement
counter and a business-result fingerprint of a submitted invoice. Used only by tests, which run
inside a transaction the test framework rolls back."""

import re
import time

import frappe
from frappe.utils import flt


def create_stocked_items(
	profile, count: int, prefix: str = "_PNXT_TEST_PERF_ITEM", item_group: str = "All Item Groups"
) -> list[dict]:
	"""Create ``count`` clean stock items with opening stock (rolled back later).

	Existing site stock is not used: demo/legacy ledgers can have inconsistent
	``qty_after_transaction`` values that make real submits fail.
	"""
	rows = []
	items = []
	for i in range(count):
		code = f"{prefix}-{i:04d}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": code,
				"item_group": item_group,
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"is_sales_item": 1,
				"valuation_rate": 5,
			}
		).insert(ignore_permissions=True)
		rows.append({"item_code": code, "qty": 100000, "basic_rate": 5, "t_warehouse": profile.warehouse})
		items.append(frappe._dict(name=code, item_name=code, stock_uom="Nos"))

	frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": profile.company,
			"items": rows,
		}
	).submit()
	return items


def pick_sales_person() -> str | None:
	"""Some profiles require a Sales Person on every line."""
	return frappe.db.get_value("Sales Person", {"enabled": 1, "is_group": 0}, "name")


def build_invoice(profile: dict, items: list[dict], lines: int) -> dict:
	sales_person = pick_sales_person()
	rows = []
	total = 0.0
	for i in range(lines):
		it = items[i % len(items)]
		rate = 10.0 + (i % 7)
		rows.append(
			{
				"item_code": it.name,
				"item_name": it.item_name,
				"qty": 1,
				"rate": rate,
				"price_list_rate": rate,
				"uom": it.stock_uom,
				"warehouse": profile.warehouse,
				"conversion_factor": 1,
				"discount_percentage": 0,
				"discount_amount": 0,
				"sales_person": sales_person,
			}
		)
		total += rate
	return {
		"doctype": "Sales Invoice",
		"pos_profile": profile.name,
		"customer": profile.customer,
		"items": rows,
		"payments": [{"mode_of_payment": "Cash", "amount": total}],
		"is_pos": 1,
		"update_stock": 1,
	}


class QueryCounter:
	"""Count SQL statements issued through frappe.db.sql and group them by shape."""

	def __enter__(self):
		self.count = 0
		self.by_shape: dict[str, list] = {}
		self._orig = frappe.db.sql

		def counting(*args, **kwargs):
			self.count += 1
			query = args[0] if args else kwargs.get("query", "")
			shape = re.sub(r"\s+", " ", str(query))[:110]
			start = time.perf_counter()
			try:
				return self._orig(*args, **kwargs)
			finally:
				slot = self.by_shape.setdefault(shape, [0, 0.0])
				slot[0] += 1
				slot[1] += time.perf_counter() - start

		frappe.db.sql = counting
		return self

	def __exit__(self, *exc):
		frappe.db.sql = self._orig


def fingerprint(invoice_name: str) -> dict:
	"""Business-visible outcome of a submitted invoice (names/timestamps excluded)."""
	doc = frappe.get_doc("Sales Invoice", invoice_name)
	gl = frappe.get_all(
		"GL Entry",
		filters={"voucher_type": "Sales Invoice", "voucher_no": invoice_name, "is_cancelled": 0},
		fields=["account", "debit", "credit", "party", "against_voucher", "cost_center"],
		order_by="account, debit, credit",
	)
	sle = frappe.get_all(
		"Stock Ledger Entry",
		filters={"voucher_type": "Sales Invoice", "voucher_no": invoice_name, "is_cancelled": 0},
		fields=["item_code", "warehouse", "actual_qty", "valuation_rate", "stock_value_difference"],
		order_by="item_code, actual_qty",
	)
	return {
		"docstatus": doc.docstatus,
		"status": doc.status,
		"totals": [
			flt(doc.total),
			flt(doc.net_total),
			flt(doc.grand_total),
			flt(doc.rounded_total),
			flt(doc.paid_amount),
			flt(doc.change_amount),
			flt(doc.outstanding_amount),
			flt(doc.write_off_amount),
			flt(doc.discount_amount),
		],
		"items": [
			[
				d.item_code,
				flt(d.qty),
				flt(d.rate),
				flt(d.amount),
				flt(d.net_amount),
				flt(d.discount_percentage),
				d.warehouse,
				d.cost_center,
				d.income_account,
			]
			for d in doc.items
		],
		"payments": [[p.mode_of_payment, flt(p.amount), p.account] for p in doc.payments],
		"taxes": [[t.account_head, flt(t.tax_amount)] for t in doc.taxes],
		"sales_team": [
			[t.sales_person, flt(t.allocated_percentage), flt(t.allocated_amount)] for t in doc.sales_team
		],
		"gl": [[g.account, flt(g.debit), flt(g.credit), g.party, g.cost_center] for g in gl],
		"sle": [
			[
				e.item_code,
				e.warehouse,
				flt(e.actual_qty),
				flt(e.valuation_rate),
				flt(e.stock_value_difference),
			]
			for e in sle
		],
	}


def other_connection():
	"""A second database connection with autocommit: what it writes is committed at once, as another
	request's would be."""
	import pymysql

	connection = pymysql.connect(**frappe.db.get_connection_settings())
	connection.autocommit(True)
	return connection


def remove_committed_sync_rows_after_class(test_class) -> list:
	"""Names of ``Offline Invoice Sync`` rows another connection committed during a test class.

	Call from ``setUpClass`` BEFORE ``super().setUpClass()``: class cleanups run last-registered
	first, and Frappe registers its own rollback of the class's data there. Registered earlier, this
	cleanup runs after that rollback has released the test's locks on those rows, so a test never has
	to roll back the whole transaction itself. Append a name to the returned list BEFORE inserting it.
	"""
	names: list[str] = []

	def delete():
		if not names:
			return
		connection = other_connection()
		try:
			with connection.cursor() as cursor:
				for name in names:
					cursor.execute("delete from `tabOffline Invoice Sync` where name = %s", (name,))
		finally:
			connection.close()

	test_class.addClassCleanup(delete)
	return names


def create_pos_profile(enable_sales_persons: str = "Disabled"):
	"""A POS Profile with everything a test sale needs (company, warehouse, price list, customer, a
	Cash mode with an account), created for the test and rolled back with it. Tests use this instead of
	searching the site for a profile that happens to fit."""
	from pos_next import test_promotions as promo

	# The site's default company: ERPNext's own "_Test Company" (which the promotion tests prefer) makes
	# every sale an order of magnitude slower
	company = frappe.defaults.get_global_default("company") or promo._resolve_company()
	if not frappe.db.exists("Mode of Payment", "Cash"):
		frappe.get_doc(
			{"doctype": "Mode of Payment", "mode_of_payment": "Cash", "type": "Cash", "enabled": 1}
		).insert(ignore_permissions=True)
	mode = frappe.get_doc("Mode of Payment", "Cash")
	if not any(row.company == company for row in mode.accounts):
		account = (
			frappe.get_cached_value("Company", company, "default_cash_account")
			or frappe.db.get_value(
				"Account", {"company": company, "account_type": "Cash", "is_group": 0}, "name"
			)
			or frappe.db.get_value("Account", {"company": company, "is_group": 0}, "name")
		)
		mode.append("accounts", {"company": company, "default_account": account})
		mode.save(ignore_permissions=True)

	promo._ensure_customer()
	name = promo._ensure_pos_profile(
		company, promo._resolve_warehouse(company), promo._resolve_price_list(company), "Cash"
	)
	settings = frappe.db.get_value("POS Settings", {"pos_profile": name})
	if settings:
		frappe.db.set_value("POS Settings", settings, "enable_sales_persons", enable_sales_persons)
	else:
		frappe.get_doc(
			{
				"doctype": "POS Settings",
				"pos_profile": name,
				"enabled": 1,
				"enable_sales_persons": enable_sales_persons,
			}
		).insert(ignore_permissions=True)
	return frappe.get_doc("POS Profile", name)
