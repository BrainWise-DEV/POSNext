# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""The checkout key row (Offline Invoice Sync): statuses, key length and completion.

Covers the guarantees a retry or a late request relies on:

* a final (Cancelled or unknown) record is never turned back into Pending, so a late request cannot
  record a sale the cashier was told did not happen;
* the statuses that are meant to be retried (Failed, an expired Pending, Synced without an invoice)
  still are;
* a key too long for the column is rejected instead of silently switching duplicate protection off;
* a failure while completing the record fails the request, so Frappe rolls the invoice back with it
  instead of committing a submitted invoice beside a Pending record.
"""

import json
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.tests.utils import FrappeTestCase

from pos_next.api import invoices
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase


def _last_title() -> str | None:
	"""Title of the most recent frappe.throw(...) message."""
	if not frappe.local.message_log:
		return None
	last = frappe.local.message_log[-1]
	return (json.loads(last) if isinstance(last, str) else last).get("title")


def _insert_row(key: str, status: str, invoice: str = "", modified=None) -> str:
	"""A sync row with ANY status (a raw insert: the Select field would refuse some of them)."""
	name = frappe.generate_hash(length=10)
	frappe.db.sql(
		"insert into `tabOffline Invoice Sync` "
		"(name, creation, modified, modified_by, owner, docstatus, idx, offline_id, status, sales_invoice) "
		"values (%s, %s, %s, 'Administrator', 'Administrator', 0, 0, %s, %s, %s)",
		(
			name,
			modified or frappe.utils.now_datetime(),
			modified or frappe.utils.now_datetime(),
			key,
			status,
			invoice,
		),
	)
	return name


def _status(name: str) -> str:
	return frappe.db.get_value("Offline Invoice Sync", name, "status")


class TestFinalSyncRecordsAreNeverReset(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.clear_messages()

	def test_a_cancelled_record_stops_a_late_request(self):
		name = _insert_row("pos_online_test-final-1", "Cancelled")

		with self.assertRaises(frappe.ValidationError):
			invoices._ensure_offline_uniqueness("pos_online_test-final-1")

		self.assertEqual(_last_title(), "SYNC_CANCELLED")
		self.assertEqual(_status(name), "Cancelled")  # untouched: it was NOT reset to Pending

	def test_the_reuse_helper_refuses_a_final_record_even_when_called_directly(self):
		name = _insert_row("pos_online_test-final-2", "Cancelled")

		with self.assertRaises(frappe.ValidationError):
			invoices._reuse_sync_record(name)

		self.assertEqual(_status(name), "Cancelled")

	def test_a_status_this_code_does_not_know_is_final_too(self):
		name = _insert_row("pos_online_test-final-3", "Archived")

		with self.assertRaises(frappe.ValidationError):
			invoices._ensure_offline_uniqueness("pos_online_test-final-3")

		self.assertEqual(_last_title(), "SYNC_CANCELLED")
		self.assertEqual(_status(name), "Archived")


class TestRetryableSyncRecordsAreStillReused(FrappeTestCase):
	"""The change must not break the retries that are meant to work."""

	def setUp(self):
		frappe.set_user("Administrator")

	def test_failed_is_reused(self):
		name = _insert_row("pos_online_test-reuse-1", "Failed")

		result = invoices._ensure_offline_uniqueness("pos_online_test-reuse-1")

		self.assertEqual(result, {"already_synced": False, "sync_record_name": name})
		self.assertEqual(_status(name), "Pending")

	def test_an_expired_pending_is_reused(self):
		old = frappe.utils.now_datetime() - timedelta(minutes=invoices.PENDING_TIMEOUT_MINUTES + 1)
		name = _insert_row("pos_online_test-reuse-2", "Pending", modified=old)

		result = invoices._ensure_offline_uniqueness("pos_online_test-reuse-2")

		self.assertFalse(result["already_synced"])
		self.assertEqual(result["sync_record_name"], name)

	def test_a_fresh_pending_is_still_refused_as_in_progress(self):
		_insert_row("pos_online_test-reuse-3", "Pending")

		with self.assertRaises(frappe.ValidationError):
			invoices._ensure_offline_uniqueness("pos_online_test-reuse-3")

		self.assertEqual(_last_title(), "SYNC_IN_PROGRESS")

	def test_synced_without_an_invoice_is_reused(self):
		name = _insert_row("pos_online_test-reuse-4", "Synced", invoice="")

		result = invoices._ensure_offline_uniqueness("pos_online_test-reuse-4")

		self.assertFalse(result["already_synced"])
		self.assertEqual(_status(name), "Pending")


class TestCheckoutKeyLength(FrappeTestCase):
	def test_the_key_leaves_room_for_the_draft_stage_suffix(self):
		column = frappe.get_meta("Offline Invoice Sync").get_field("offline_id").length or 140
		# "<key>:d<n>" with n up to three digits
		self.assertLessEqual(invoices.CLIENT_REQUEST_ID_MAX_LENGTH + len(":d999"), column)

	def test_keys_up_to_the_limit_are_accepted_and_trimmed(self):
		key = "k" * invoices.CLIENT_REQUEST_ID_MAX_LENGTH
		self.assertEqual(invoices._clean_client_request_id(f"  {key}  "), key)

	def test_a_key_that_is_too_long_is_rejected_not_ignored(self):
		frappe.clear_messages()
		with self.assertRaises(frappe.ValidationError):
			invoices._clean_client_request_id("k" * (invoices.CLIENT_REQUEST_ID_MAX_LENGTH + 1))
		self.assertEqual(_last_title(), "INVALID_REQUEST_KEY")

	def test_anything_that_is_not_a_usable_string_is_still_ignored(self):
		for value in (None, "", "   ", 42, {"a": 1}, ["k"]):
			self.assertIsNone(invoices._clean_client_request_id(value))


class TestKeyHandlingInASubmit(_SubmitPathBase):
	def test_a_too_long_key_fails_the_submit_and_leaves_the_draft_alone(self):
		draft, _ = self._draft(3)
		key = "k" * (invoices.CLIENT_REQUEST_ID_MAX_LENGTH + 1)

		with self.assertRaises(frappe.ValidationError):
			self._submit(draft, {"client_request_id": key})

		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 0)
		self.assertFalse(frappe.db.exists("Offline Invoice Sync", {"offline_id": key}))


class TestFailingToCompleteTheRecordFailsTheRequest(_SubmitPathBase):
	"""Before: the error was logged and swallowed, so the invoice committed beside a Pending record
	with no invoice, and a retry after 5 minutes created a second sale."""

	def _fail_completion(self):
		real_save = Document.save

		def save(doc, *args, **kwargs):
			if doc.doctype == "Offline Invoice Sync" and doc.status == "Synced":
				raise frappe.ValidationError("sync completion failed")
			return real_save(doc, *args, **kwargs)

		return patch.object(Document, "save", save)

	def test_the_request_raises_and_a_rollback_removes_the_invoice_and_the_record(self):
		draft, submit_data = self._draft(3, request_id="pos_online_test-complete-1")

		frappe.db.savepoint("complete_test")  # what Frappe's request handler does on any exception
		with self._fail_completion(), self.assertRaises(frappe.ValidationError):
			self._submit(draft, submit_data)
		frappe.db.rollback(save_point="complete_test")

		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 0)
		self.assertFalse(
			frappe.db.exists("Offline Invoice Sync", {"offline_id": "pos_online_test-complete-1"})
		)

	def test_the_retry_after_that_failure_makes_exactly_one_sale(self):
		draft, submit_data = self._draft(3, request_id="pos_online_test-complete-2")

		frappe.db.savepoint("complete_test")
		with self._fail_completion(), self.assertRaises(frappe.ValidationError):
			self._submit(draft, submit_data)
		frappe.db.rollback(save_point="complete_test")

		result = self._submit(draft, submit_data)

		self.assertEqual(result["name"], draft["name"])
		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 1)
		rows = frappe.get_all(
			"Offline Invoice Sync",
			filters={"offline_id": "pos_online_test-complete-2"},
			fields=["status", "sales_invoice"],
		)
		self.assertEqual([(r.status, r.sales_invoice) for r in rows], [("Synced", draft["name"])])

	def test_a_normal_submit_still_completes_the_record(self):
		draft, submit_data = self._draft(3, request_id="pos_online_test-complete-3")

		self._submit(draft, submit_data)

		self.assertEqual(
			frappe.db.get_value(
				"Offline Invoice Sync",
				{"offline_id": "pos_online_test-complete-3"},
				["status", "sales_invoice"],
			),
			("Synced", draft["name"]),
		)
