# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""Returns of one original invoice are serialised and checked against what is really returned.

The race itself (two returns at the same instant) needs two connections and is exercised by the
harness (perf_tools/return_race.py). These tests pin the behaviour that makes it work: the lock and
the current read, the unchanged read-only check the screen uses, and the quantities adding up across
returns made one after another.
"""

import json
from unittest.mock import patch

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase

RATE = 10.0
SOLD = 5


class _ReturnBase(_SubmitPathBase):
	def setUp(self):
		super().setUp()
		data = build_invoice(self.profile, self.items, 1)
		data["items"][0].update(qty=SOLD, rate=RATE, price_list_rate=RATE)
		data["payments"] = [{"mode_of_payment": "Cash", "amount": SOLD * RATE}]
		draft = invoices.update_invoice(json.dumps(data))
		self._submit(
			draft, {"client_request_id": f"pos_online_test-ret-orig-{frappe.generate_hash(length=6)}"}
		)
		self.original = frappe.get_doc("Sales Invoice", draft["name"])
		self.row = self.original.items[0]

	def _return_payload(self, qty):
		return {
			"doctype": "Sales Invoice",
			"pos_profile": self.profile.name,
			"customer": self.original.customer,
			"company": self.original.company,
			"is_return": 1,
			"return_against": self.original.name,
			"update_outstanding_for_self": 0,
			"is_pos": 1,
			"update_stock": 1,
			"items": [
				{
					"item_code": self.row.item_code,
					"item_name": self.row.item_name,
					"qty": -abs(qty),
					"rate": RATE,
					"warehouse": self.row.warehouse,
					"uom": self.row.uom,
					"conversion_factor": 1,
					"sales_invoice_item": self.row.name,
				}
			],
			"payments": [{"mode_of_payment": "Cash", "amount": -abs(qty) * RATE}],
		}

	def _return(self, qty, key=None):
		data = {"client_request_id": key} if key else {}
		return invoices.submit_invoice(invoice=json.dumps(self._return_payload(qty)), data=json.dumps(data))

	def _statements(self, action):
		seen = []
		real_sql = frappe.db.sql

		def sql(query, *args, **kwargs):
			seen.append(" ".join(str(query).split()).lower())
			return real_sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", sql):
			action()
		return seen


class TestReturnsAddUp(_ReturnBase):
	def test_returns_made_one_after_another_are_checked_against_each_other(self):
		first = self._return(2)
		second = self._return(3)  # exactly what is left

		self.assertNotEqual(first["name"], second["name"])
		frappe.clear_messages()
		with self.assertRaises(frappe.ValidationError):
			self._return(1)  # nothing is left

	def test_a_return_larger_than_what_was_sold_is_refused_and_nothing_is_saved(self):
		before = frappe.db.count("Sales Invoice", {"return_against": self.original.name})

		with self.assertRaises(frappe.ValidationError):
			self._return(SOLD + 1)

		self.assertEqual(frappe.db.count("Sales Invoice", {"return_against": self.original.name}), before)

	def test_the_same_keyed_return_twice_is_one_return(self):
		first = self._return(2, key="pos_online_test-ret-key-1")
		again = self._return(2, key="pos_online_test-ret-key-1")

		self.assertEqual(again["name"], first["name"])
		self.assertTrue(again.get("duplicate_prevented"))
		returns = frappe.get_all(
			"Sales Invoice", filters={"return_against": self.original.name, "docstatus": 1}, pluck="name"
		)
		self.assertEqual(returns, [first["name"]])


class TestReturnValidationLocking(_ReturnBase):
	def _items(self, qty):
		return [{"item_code": self.row.item_code, "qty": -qty, "sales_invoice_item": self.row.name}]

	def test_the_check_the_screen_calls_takes_no_lock(self):
		seen = self._statements(lambda: invoices.validate_return_items(self.original.name, self._items(1)))

		self.assertTrue(seen)
		self.assertFalse([s for s in seen if "for update" in s or "lock in share mode" in s])

	def test_the_check_that_guards_the_save_locks_the_original_first_and_reads_returns_currently(self):
		if frappe.db.db_type != "mariadb":
			self.skipTest("MariaDB only")
		current_reads = []
		real = invoices._read_committed

		def spy(query):
			current_reads.append(query.get_sql())
			return real(query)

		with patch.object(invoices, "_read_committed", spy):
			seen = self._statements(
				lambda: invoices._validate_return_items(self.original.name, self._items(1), lock=True)
			)

		# one locking statement: the original's own row, and it comes before anything is read
		locking = [s for s in seen if "for update" in s]
		self.assertEqual(len(locking), 1)
		self.assertIn("tabsales invoice".replace("tabsales", "tabSales").lower(), locking[0])
		self.assertEqual(
			seen.index(locking[0]), min(i for i, s in enumerate(seen) if "tabsales invoice" in s)
		)
		# the returned quantities come from a read that sees every committed return, and takes NO lock:
		# a locking read here gap-locks the return_against index, and returns of neighbouring
		# invoices then deadlock on their inserts
		self.assertEqual(len(current_reads), 1)
		self.assertIn("return_against", current_reads[0])
		self.assertNotIn("FOR UPDATE", current_reads[0].upper())
		self.assertFalse([s for s in seen if "return_against" in s and "group by" in s])

	def test_results_are_the_same_with_and_without_the_lock(self):
		for qty, valid in ((SOLD, True), (SOLD + 1, False)):
			plain = invoices._validate_return_items(self.original.name, self._items(qty))
			locked = invoices._validate_return_items(self.original.name, self._items(qty), lock=True)
			self.assertEqual(bool(plain.get("valid")), valid)
			self.assertEqual(plain, locked)

	def test_update_invoice_takes_the_lock_for_a_return(self):
		seen = self._statements(lambda: invoices.update_invoice(json.dumps(self._return_payload(1))))

		locks = [s for s in seen if "for update" in s]
		self.assertTrue(locks)  # the original invoice row, first thing the return validates
