# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""The per-cart draft slot of ``update_invoice`` (``draft_key``).

A cart's draft is created once however many times the request arrives (a lost answer, a late
request), the slot is the first lock of the request (before the series row), and it commits or rolls
back together with the draft itself.
"""

import json
from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.tests.utils import FrappeTestCase

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import (
	build_invoice,
	other_connection,
	remove_committed_sync_rows_after_class,
)
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase
from pos_next.tests.test_sync_row_handling import _last_title


class TestDraftKeyValidation(FrappeTestCase):
	def test_no_key_means_no_protection_and_no_error(self):
		for value in (None, "", "   ", 42, {"a": 1}):
			self.assertIsNone(invoices._clean_draft_key(value))

	def test_a_draft_key_is_the_checkout_key_plus_a_slot_number(self):
		self.assertEqual(invoices._clean_draft_key("  pos_online_x:d0 "), "pos_online_x:d0")
		self.assertEqual(invoices._clean_draft_key("pos_online_x:d12"), "pos_online_x:d12")
		self.assertEqual(invoices._clean_draft_key("pos_online_x:d999"), "pos_online_x:d999")

	def test_anything_that_could_be_a_submit_key_is_rejected(self):
		frappe.clear_messages()
		for value in ("pos_online_x", "pos_online_x:d", "pos_online_x:dd1", "pos_online_x:d1234", ":d1"):
			with self.assertRaises(frappe.ValidationError, msg=value):
				invoices._clean_draft_key(value)
			self.assertEqual(_last_title(), "INVALID_REQUEST_KEY")

	def test_a_key_longer_than_the_column_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			invoices._clean_draft_key("k" * 140 + ":d0")

	def test_the_longest_accepted_checkout_key_still_fits(self):
		key = "k" * invoices.CLIENT_REQUEST_ID_MAX_LENGTH
		self.assertEqual(invoices._clean_draft_key(f"{key}:d999"), f"{key}:d999")


class TestUpdateInvoiceDraftKey(_SubmitPathBase):
	def _data(self, key, lines=3):
		data = build_invoice(self.profile, self.items, lines)
		if key:
			data["draft_key"] = key
		return data

	def _update(self, key, lines=3):
		return invoices.update_invoice(json.dumps(self._data(key, lines)))

	def _row(self, key):
		return frappe.db.get_value(
			"Offline Invoice Sync",
			{"offline_id": key},
			["sales_invoice", "status", "pos_profile"],
			as_dict=True,
		)

	def test_the_first_request_creates_the_draft_and_the_row_points_at_it(self):
		draft = self._update("pos_online_test-dk-1:d0")

		row = self._row("pos_online_test-dk-1:d0")
		self.assertEqual(row.sales_invoice, draft["name"])
		self.assertEqual(row.status, "Synced")  # not Pending: the health report would list it as stuck
		self.assertEqual(row.pos_profile, self.profile.name)
		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 0)

	def test_the_same_key_again_updates_the_same_draft_instead_of_making_another(self):
		first = self._update("pos_online_test-dk-2:d0", lines=3)
		second = self._update("pos_online_test-dk-2:d0", lines=3)

		self.assertEqual(second["name"], first["name"])
		drafts = frappe.get_all("Offline Invoice Sync", filters={"offline_id": "pos_online_test-dk-2:d0"})
		self.assertEqual(len(drafts), 1)
		self.assertEqual(len(frappe.get_doc("Sales Invoice", second["name"]).items), 3)

	def test_reusing_the_draft_does_not_rewrite_the_row(self):
		"""Requests that waited for the first one each hold a shared lock on the row: all of them
		asking for an exclusive lock to write the same value is a lock-upgrade deadlock."""
		writes = []
		real_sql = frappe.db.sql

		def sql(query, *args, **kwargs):
			text = " ".join(str(query).split()).lower()
			if text.startswith(
				"update `tabofflineinvoicesync`".replace("tabofflineinvoicesync", "taboffline invoice sync")
			):
				writes.append(text)
			return real_sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", sql):
			self._update("pos_online_test-dk-2b:d0")
			self.assertEqual(len(writes), 1)  # the first request points the row at its draft
			self._update("pos_online_test-dk-2b:d0")

		self.assertEqual(len(writes), 1)  # and the repeat does not touch it again

	def test_a_second_request_with_a_changed_cart_in_the_same_slot_updates_that_draft(self):
		first = self._update("pos_online_test-dk-3:d0", lines=3)
		second = self._update("pos_online_test-dk-3:d0", lines=5)

		self.assertEqual(second["name"], first["name"])
		self.assertEqual(len(frappe.get_doc("Sales Invoice", first["name"]).items), 5)

	def test_each_slot_of_a_checkout_has_its_own_draft(self):
		first = self._update("pos_online_test-dk-4:d0")
		second = self._update("pos_online_test-dk-4:d1")

		self.assertNotEqual(first["name"], second["name"])

	def test_the_draft_key_is_not_a_field_of_the_invoice(self):
		draft = self._update("pos_online_test-dk-5:d0")

		self.assertNotIn("draft_key", draft)

	def test_without_a_key_nothing_changes(self):
		before = frappe.db.count("Offline Invoice Sync")

		draft = self._update(None)

		self.assertTrue(draft["name"])
		self.assertEqual(frappe.db.count("Offline Invoice Sync"), before)

	def test_a_malformed_key_fails_the_request_before_anything_is_created(self):
		before = frappe.db.count("Sales Invoice", {"docstatus": 0})

		with self.assertRaises(frappe.ValidationError):
			self._update("not-a-draft-key")

		self.assertEqual(frappe.db.count("Sales Invoice", {"docstatus": 0}), before)

	def test_an_explicit_draft_name_is_updated_as_before_and_the_slot_is_not_taken(self):
		first = self._update(None)
		data = self._data("pos_online_test-dk-6:d0")
		data["name"] = first["name"]

		again = invoices.update_invoice(json.dumps(data))

		self.assertEqual(again["name"], first["name"])
		self.assertIsNone(self._row("pos_online_test-dk-6:d0"))

	def test_a_draft_that_was_cleaned_up_is_replaced_and_the_row_follows(self):
		first = self._update("pos_online_test-dk-7:d0")
		frappe.delete_doc("Sales Invoice", first["name"], force=True, ignore_permissions=True)

		second = self._update("pos_online_test-dk-7:d0")

		# (Frappe hands the series number back when the newest draft is deleted: the name may repeat)
		self.assertEqual(frappe.db.get_value("Sales Invoice", second["name"], "docstatus"), 0)
		self.assertEqual(self._row("pos_online_test-dk-7:d0").sales_invoice, second["name"])

	def test_a_checkout_that_was_already_completed_is_refused_not_drafted_again(self):
		draft = self._update("pos_online_test-dk-8:d0")
		self._submit(draft, {"client_request_id": "pos_online_test-dk-8"})
		drafts_before = frappe.db.count("Sales Invoice", {"docstatus": 0})
		frappe.clear_messages()

		with self.assertRaises(frappe.ValidationError):
			self._update("pos_online_test-dk-8:d0")

		self.assertEqual(_last_title(), "DRAFT_ALREADY_COMPLETED")
		self.assertEqual(frappe.db.count("Sales Invoice", {"docstatus": 0}), drafts_before)

	def test_another_users_draft_is_never_reused(self):
		draft = self._update("pos_online_test-dk-9:d0")
		frappe.db.set_value("Sales Invoice", draft["name"], "owner", "someone.else@example.com")
		frappe.clear_messages()

		with self.assertRaises(frappe.ValidationError):
			self._update("pos_online_test-dk-9:d0")

		self.assertEqual(_last_title(), "DRAFT_KEY_CONFLICT")

	def test_a_draft_of_another_pos_profile_is_never_reused(self):
		draft = self._update("pos_online_test-dk-10:d0")
		frappe.db.set_value("Sales Invoice", draft["name"], "pos_profile", "Some Other Profile")
		frappe.clear_messages()

		with self.assertRaises(frappe.ValidationError):
			self._update("pos_online_test-dk-10:d0")

		self.assertEqual(_last_title(), "DRAFT_KEY_CONFLICT")


class TestDraftKeyCurrentRead(FrappeTestCase):
	"""A plain read cannot see a row another request committed after this snapshot (the reported
	class of bug "... not found"). Its own class: the test must roll back, which would remove the
	items another class creates once for all its tests."""

	@classmethod
	def setUpClass(cls):
		cls.committed_rows = remove_committed_sync_rows_after_class(
			cls
		)  # before super: runs after Frappe's rollback
		super().setUpClass()

	def test_a_row_another_request_committed_after_our_snapshot_is_found(self):
		if frappe.db.db_type != "mariadb":
			self.skipTest("MariaDB only")

		key, name = "pos_online_test-dk-11:d9", frappe.generate_hash(length=10)
		self.committed_rows.append(name)
		frappe.db.sql("select count(*) from `tabItem`")  # take this transaction's snapshot
		other = other_connection()
		try:
			with other.cursor() as cur:
				cur.execute(
					"insert into `tabOffline Invoice Sync` "
					"(name, creation, modified, modified_by, owner, docstatus, idx, offline_id, status, sales_invoice) "
					"values (%s, now(6), now(6), 'Administrator', 'Administrator', 0, 0, %s, 'Synced', 'ACC-SINV-FAKE')",
					(name, key),
				)
			self.assertEqual(invoices._claim_draft_key(key), (name, "ACC-SINV-FAKE"))
		finally:
			other.close()

	def test_a_new_key_creates_the_row_and_has_no_draft_yet(self):
		row_name, draft = invoices._claim_draft_key("pos_online_test-dk-12:d0")

		self.assertIsNone(draft)
		self.assertEqual(
			frappe.db.get_value("Offline Invoice Sync", row_name, "offline_id"), "pos_online_test-dk-12:d0"
		)

	def test_gives_up_cleanly_instead_of_waiting_for_ever(self):
		with (
			patch.object(invoices, "_read_sync_record", return_value=None),
			patch.object(frappe, "get_doc") as get_doc,
		):
			get_doc.return_value.insert.side_effect = frappe.UniqueValidationError(
				"Offline Invoice Sync", "x"
			)
			with self.assertRaises(frappe.ValidationError):
				invoices._claim_draft_key("pos_online_test-dk-13:d0")
		self.assertEqual(get_doc.return_value.insert.call_count, invoices.SYNC_LOOKUP_ATTEMPTS)


class TestDraftKeyLockOrderAndAtomicity(_SubmitPathBase):
	def _data(self, key):
		data = build_invoice(self.profile, self.items, 3)
		data["draft_key"] = key
		return data

	def test_the_slot_is_taken_before_the_series_row(self):
		"""Lock order: the new row comes first; nothing existing is reordered after it."""
		seen = []
		real_sql = frappe.db.sql

		def sql(query, *args, **kwargs):
			text = " ".join(str(query).split()).lower()
			if "tabseries" in text and "for update" in text:
				seen.append("series")
			elif "tabsales invoice`" in text and (
				"insert into" in text and "tabsales invoice`" in text.split("(")[0]
			):
				seen.append("invoice_insert")
			elif "tabsales invoice item" in text and "insert into" in text:
				seen.append("items_insert")
			elif "insert into `taboffline invoice sync`" in text:
				seen.append("slot")
			return real_sql(query, *args, **kwargs)

		with patch.object(frappe.db, "sql", sql):
			invoices.update_invoice(json.dumps(self._data("pos_online_test-order-1:d0")))

		self.assertIn("slot", seen)
		self.assertIn("series", seen)
		self.assertLess(seen.index("slot"), seen.index("series"))

	def test_a_failed_save_leaves_neither_a_draft_nor_a_row(self):
		real_save = Document.save

		def save(doc, *args, **kwargs):
			if doc.doctype == "Sales Invoice":
				raise frappe.ValidationError("save failed")
			return real_save(doc, *args, **kwargs)

		frappe.db.savepoint("draft_key_test")  # what the request handler does on any exception
		with patch.object(Document, "save", save), self.assertRaises(frappe.ValidationError):
			invoices.update_invoice(json.dumps(self._data("pos_online_test-atomic-1:d0")))
		frappe.db.rollback(save_point="draft_key_test")

		self.assertFalse(
			frappe.db.exists("Offline Invoice Sync", {"offline_id": "pos_online_test-atomic-1:d0"})
		)

	def test_the_draft_row_does_not_disturb_the_submit_row_of_the_same_checkout(self):
		draft = invoices.update_invoice(json.dumps(self._data("pos_online_test-both-1:d0")))

		result = invoices.submit_invoice(
			invoice=json.dumps(draft, default=str),
			data=json.dumps({"client_request_id": "pos_online_test-both-1"}),
		)

		self.assertEqual(result["name"], draft["name"])
		submit_row = frappe.db.get_value(
			"Offline Invoice Sync",
			{"offline_id": "pos_online_test-both-1"},
			["status", "sales_invoice"],
			as_dict=True,
		)
		self.assertEqual((submit_row.status, submit_row.sales_invoice), ("Synced", draft["name"]))
