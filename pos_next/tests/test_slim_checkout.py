# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""The two checkout requests exchange names, not documents.

``update_invoice`` returns the draft's name and totals. ``submit_invoice`` receives that name, loads the
draft itself and reads nothing else of the invoice from the client: a client cannot change what was saved.
"""

import json

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase

SUMMARY_FIELDS = {
	"name",
	"doctype",
	"docstatus",
	"total",
	"net_total",
	"grand_total",
	"paid_amount",
	"outstanding_amount",
}


class _SlimBase(_SubmitPathBase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint("slim_checkout_test")
		self.addCleanup(frappe.db.rollback, save_point="slim_checkout_test")

	def _cart(self, lines=3, **extra):
		data = build_invoice(self.profile, self.items, lines)
		data.update(extra)
		return data

	def _draft(self, cart=None, **extra):
		return invoices.update_invoice(json.dumps(cart or self._cart(**extra)))

	def _submit_name(self, draft, data=None, **tampered):
		payload = {"doctype": "Sales Invoice", "name": draft["name"], **tampered}
		return invoices.submit_invoice(invoice=json.dumps(payload), data=json.dumps(data or {}))

	def _snapshot(self, name):
		doc = frappe.get_doc("Sales Invoice", name)
		return {
			"customer": doc.customer,
			"pos_profile": doc.pos_profile,
			"company": doc.company,
			"owner": doc.owner,
			"is_return": doc.is_return,
			"update_stock": doc.update_stock,
			"debit_to": doc.debit_to,
			"posting_date": str(doc.posting_date),
			"total": doc.total,
			"grand_total": doc.grand_total,
			"discount_amount": doc.discount_amount,
			"write_off_amount": doc.write_off_amount,
			"coupon_code": doc.coupon_code,
			"items": [(row.item_code, row.qty, row.rate, row.warehouse) for row in doc.items],
			"payments": [(row.mode_of_payment, row.amount, row.account) for row in doc.payments],
		}


class TestUpdateInvoiceReturnsASummary(_SlimBase):
	def test_only_the_name_and_totals_come_back(self):
		draft = self._draft()

		self.assertEqual(set(draft), SUMMARY_FIELDS)

	def test_the_totals_are_the_saved_drafts(self):
		draft = self._draft()
		saved = frappe.get_doc("Sales Invoice", draft["name"])

		self.assertEqual(draft["doctype"], "Sales Invoice")
		self.assertEqual(draft["docstatus"], 0)
		for field in ("total", "net_total", "grand_total", "paid_amount", "outstanding_amount"):
			self.assertEqual(draft[field], saved.get(field) or 0, field)

	def test_the_response_is_a_small_fraction_of_the_document(self):
		cart = self._cart(lines=20)
		draft = self._draft(cart)

		whole = len(json.dumps(frappe.get_doc("Sales Invoice", draft["name"]).as_dict(), default=str))

		self.assertLess(len(json.dumps(draft)), 600)
		self.assertGreater(whole, 20 * len(json.dumps(draft)))

	def test_the_draft_itself_is_saved_in_full(self):
		draft = self._draft(lines=4)

		saved = frappe.get_doc("Sales Invoice", draft["name"])

		self.assertEqual((saved.docstatus, len(saved.items), len(saved.payments)), (0, 4, 1))


class TestSubmitByName(_SlimBase):
	def test_the_name_is_all_it_takes(self):
		draft = self._draft()

		result = self._submit_name(draft, {"client_request_id": "pos_online_test-slim-1"})

		saved = frappe.get_doc("Sales Invoice", draft["name"])
		self.assertEqual((result["name"], result["status"]), (draft["name"], 1))
		self.assertEqual(saved.docstatus, 1)
		self.assertEqual(result["grand_total"], saved.grand_total)
		self.assertTrue(frappe.db.exists("GL Entry", {"voucher_no": saved.name}))
		self.assertTrue(frappe.db.exists("Stock Ledger Entry", {"voucher_no": saved.name}))

	def test_the_doctype_defaults_to_sales_invoice(self):
		draft = self._draft()

		result = invoices.submit_invoice(invoice=json.dumps({"name": draft["name"]}), data="{}")

		self.assertEqual(result["name"], draft["name"])

	def test_the_summary_of_update_invoice_can_be_sent_back_as_it_is(self):
		draft = self._draft()

		result = invoices.submit_invoice(invoice=json.dumps(draft), data="{}")

		self.assertEqual(result["name"], draft["name"])

	def test_a_retry_with_the_same_key_returns_the_sale_and_does_not_submit_again(self):
		draft = self._draft()
		data = {"client_request_id": "pos_online_test-slim-retry"}
		first = self._submit_name(draft, data)

		again = self._submit_name(draft, data)

		self.assertEqual(again["name"], first["name"])
		self.assertTrue(again["duplicate_prevented"])
		self.assertEqual(frappe.db.count("GL Entry", {"voucher_no": draft["name"], "is_cancelled": 0}), 6)

	def test_a_draft_that_no_longer_exists_is_a_clear_error_and_leaves_no_trace(self):
		draft = self._draft()
		frappe.delete_doc("Sales Invoice", draft["name"], force=True, ignore_permissions=True)
		key = "pos_online_test-slim-gone"
		before = frappe.db.count("Sales Invoice")

		with self.assertRaises(frappe.DoesNotExistError):
			self._submit_name(draft, {"client_request_id": key})

		self.assertEqual(frappe.db.count("Sales Invoice"), before)
		self.assertFalse(frappe.db.exists("Offline Invoice Sync", {"offline_id": key}))

	def test_an_invoice_that_is_already_submitted_cannot_be_submitted_again_under_another_key(self):
		draft = self._draft()
		self._submit_name(draft, {"client_request_id": "pos_online_test-slim-a"})
		before = self._snapshot(draft["name"])

		with self.assertRaises(frappe.ValidationError):
			self._submit_name(draft, {"client_request_id": "pos_online_test-slim-b"})

		self.assertEqual(self._snapshot(draft["name"]), before)
		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 1)
		self.assertEqual(
			frappe.db.get_value("Offline Invoice Sync", {"offline_id": "pos_online_test-slim-b"}, "status"),
			"Failed",
		)

	def test_a_whole_cart_is_still_accepted_for_offline_sync_and_returns(self):
		result = invoices.submit_invoice(invoice=json.dumps(self._cart()), data="{}")

		self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "docstatus"), 1)

	def test_the_offline_sync_form_is_still_accepted(self):
		nested = json.dumps({"invoice": self._cart(), "data": {}})

		result = invoices.submit_invoice(data=nested)

		self.assertEqual(frappe.db.get_value("Sales Invoice", result["name"], "docstatus"), 1)


class TestTheClientCannotOverwriteTheDraft(_SlimBase):
	"""Whatever else is sent with the name is not read."""

	def _tampered(self, name):
		return {
			"customer": "Someone Else",
			"pos_profile": "Some Other Profile",
			"company": "Another Company",
			"owner": "attacker@example.com",
			"total": 1,
			"net_total": 1,
			"grand_total": 1,
			"base_grand_total": 1,
			"paid_amount": 999,
			"outstanding_amount": -980,
			"discount_amount": 15,
			"write_off_amount": 9999,
			"is_return": 1,
			"return_against": name,
			"update_stock": 0,
			"debit_to": "No Such Account",
			"posting_date": "2000-01-01",
			"set_posting_time": 1,
			"docstatus": 2,
			"is_pos": 0,
			"coupon_code": "FREEEVERYTHING",
			"items": [{"item_code": "Other Item", "qty": 1000, "rate": 0}],
			"payments": [{"mode_of_payment": "Cash", "amount": 1}],
			"sales_team": [{"sales_person": "Nobody", "allocated_percentage": 100}],
			"offline_id": "tampered-offline-id",
			"client_request_id": "tampered-request-id",
			"is_credit_sale": 1,
			"redeemed_customer_credit": 500,
			"customer_credit_dict": [{"type": "Invoice", "credit_origin": "X", "credit_to_redeem": 500}],
			"authorization_token": "forged",
			"add_to_customer_balance": 1,
		}

	def test_nothing_the_draft_holds_can_be_changed_through_the_invoice_parameter(self):
		draft = self._draft()
		before = self._snapshot(draft["name"])

		result = self._submit_name(
			draft, {"client_request_id": "pos_online_test-slim-tamper"}, **self._tampered(draft["name"])
		)

		after = self._snapshot(draft["name"])
		self.assertEqual(after, before)
		self.assertEqual(result["grand_total"], draft["grand_total"])
		self.assertEqual(frappe.db.get_value("Sales Invoice", draft["name"], "docstatus"), 1)

	def test_the_tampered_keys_do_not_become_keys_of_the_sale(self):
		draft = self._draft()

		self._submit_name(
			draft, {"client_request_id": "pos_online_test-slim-keys"}, **self._tampered(draft["name"])
		)

		self.assertFalse(frappe.db.exists("Offline Invoice Sync", {"offline_id": "tampered-offline-id"}))
		self.assertFalse(frappe.db.exists("Offline Invoice Sync", {"offline_id": "tampered-request-id"}))
		self.assertTrue(frappe.db.exists("Offline Invoice Sync", {"offline_id": "pos_online_test-slim-keys"}))

	def test_a_forged_credit_redemption_creates_no_journal_entry(self):
		draft = self._draft()
		before = frappe.db.count("Journal Entry")

		self._submit_name(
			draft, {"client_request_id": "pos_online_test-slim-credit"}, **self._tampered(draft["name"])
		)

		self.assertEqual(frappe.db.count("Journal Entry"), before)

	def test_a_coupon_named_by_the_client_is_not_counted(self):
		coupon = frappe.get_doc(
			{
				"doctype": "POS Coupon",
				"coupon_name": "_PNXT slim coupon",
				"coupon_code": "PNXTSLIMCOUPON",
				"coupon_type": "Promotional",
				"company": self.profile.company,
				"discount_type": "Percentage",
				"discount_percentage": 5,
				"apply_on": "Grand Total",
				"maximum_use": 100,
			}
		).insert(ignore_permissions=True)
		draft = self._draft()  # saved without a coupon

		self._submit_name(
			draft,
			{"client_request_id": "pos_online_test-slim-coupon", "coupon_code": coupon.coupon_code},
			coupon_code=coupon.coupon_code,
		)

		self.assertEqual(frappe.db.get_value("POS Coupon", coupon.name, "used") or 0, 0)

	def test_the_coupon_the_draft_was_saved_with_is_counted_once(self):
		coupon = frappe.get_doc(
			{
				"doctype": "POS Coupon",
				"coupon_name": "_PNXT slim coupon 2",
				"coupon_code": "PNXTSLIMCOUPON2",
				"coupon_type": "Promotional",
				"company": self.profile.company,
				"discount_type": "Percentage",
				"discount_percentage": 5,
				"apply_on": "Grand Total",
				"maximum_use": 100,
			}
		).insert(ignore_permissions=True)
		draft = self._draft(coupon_code=coupon.coupon_code)

		self._submit_name(draft, {"client_request_id": "pos_online_test-slim-coupon2"})

		self.assertEqual(frappe.db.get_value("POS Coupon", coupon.name, "used"), 1)

	def test_another_submitted_invoice_cannot_be_reached_by_naming_it(self):
		done = self._draft()
		self._submit_name(done, {"client_request_id": "pos_online_test-slim-done"})
		before = self._snapshot(done["name"])

		with self.assertRaises(frappe.ValidationError):
			self._submit_name(
				done, {"client_request_id": "pos_online_test-slim-other"}, grand_total=1, customer="X"
			)

		self.assertEqual(self._snapshot(done["name"]), before)


class TestManualRateEditsAreAuditedFromTheDraft(_SlimBase):
	"""The audit log used to come from the document the client echoed back; it now comes from the draft."""

	def setUp(self):
		super().setUp()
		settings = frappe.db.get_value("POS Settings", {"pos_profile": self.profile.name})
		frappe.db.set_value(
			"POS Settings", settings, {"allow_user_to_edit_rate": 1, "max_discount_allowed": 100}
		)

	def _edited_cart(self, new_rate=5):
		cart = self._cart(lines=2)
		row = cart["items"][0]
		row.update(is_rate_manually_edited=1, original_rate=row["rate"], rate=new_rate)
		return cart

	def _audit_comments(self, invoice):
		return frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Sales Invoice",
				"reference_name": invoice,
				"content": ["like", "Manual rate edit%"],
			},
			pluck="content",
		)

	def test_the_edit_is_kept_on_the_draft_and_logged_once_when_the_sale_is_submitted(self):
		cart = self._edited_cart(new_rate=5)
		draft = self._draft(cart)

		self.assertEqual(self._audit_comments(draft["name"]), [])  # nothing is logged by a mere draft
		stored = json.loads(frappe.db.get_value("Sales Invoice", draft["name"], "pos_manual_rate_edits"))
		self.assertEqual(
			stored,
			[
				{
					"item_code": cart["items"][0]["item_code"],
					"item_name": cart["items"][0]["item_name"],
					"rate": 5,
					"original_rate": cart["items"][0]["price_list_rate"],
				}
			],
		)

		self._submit_name(draft, {"client_request_id": "pos_online_test-slim-audit"})

		comments = self._audit_comments(draft["name"])
		self.assertEqual(len(comments), 1)
		self.assertIn(cart["items"][0]["item_code"], comments[0])

	def test_saving_the_same_draft_again_does_not_double_the_log(self):
		cart = self._edited_cart()
		cart["draft_key"] = "pos_online_test-slim-audit2:d0"
		first = invoices.update_invoice(json.dumps(cart))
		second = invoices.update_invoice(json.dumps(cart))

		self._submit_name(second, {"client_request_id": "pos_online_test-slim-audit2"})

		self.assertEqual(first["name"], second["name"])
		self.assertEqual(len(self._audit_comments(first["name"])), 1)

	def test_edits_the_client_adds_at_submit_are_not_logged(self):
		draft = self._draft()  # a sale without any manual edit
		forged = [{"item_code": "X", "rate": 1, "original_rate": 9, "is_rate_manually_edited": 1}]

		self._submit_name(draft, {"client_request_id": "pos_online_test-slim-audit3"}, items=forged)

		self.assertEqual(self._audit_comments(draft["name"]), [])
		self.assertFalse(frappe.db.get_value("Sales Invoice", draft["name"], "pos_manual_rate_edits"))

	def test_a_sale_submitted_as_a_cart_logs_its_edits_too(self):
		result = invoices.submit_invoice(invoice=json.dumps(self._edited_cart()), data="{}")

		self.assertEqual(len(self._audit_comments(result["name"])), 1)

	def test_a_rejected_edit_leaves_no_draft_and_no_log(self):
		settings = frappe.db.get_value("POS Settings", {"pos_profile": self.profile.name})
		frappe.db.set_value("POS Settings", settings, "allow_user_to_edit_rate", 0)
		before = frappe.db.count("Sales Invoice")

		with self.assertRaises(frappe.ValidationError):
			self._draft(self._edited_cart())

		self.assertEqual(frappe.db.count("Sales Invoice"), before)
