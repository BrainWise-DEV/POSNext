# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""Sales and returns through the checkout, and what ERPNext posts for them.

Clients send money as positive amounts. ERPNext stores a POS return's payments with the return's
sign (``verify_payment_amount_is_negative``; ``make_return_doc`` does ``-1 * amount``), and derives
the paid amount, outstanding amount, GL entries and Payment Ledger Entries from the stored rows. The
sign conversion lives in the invoice controller, so the same refund gives the same books whichever
sign a client uses.
"""

import json

import frappe

from pos_next.api import invoices
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase

RATE, QTY = 10.0, 2  # sold: 2 units at 10 = 20


class _AccountingBase(_SubmitPathBase):
	def _sell(self):
		data = build_invoice(self.profile, self.items, 1)
		data["items"][0].update(qty=QTY, rate=RATE, price_list_rate=RATE)
		data["payments"] = [{"mode_of_payment": "Cash", "amount": QTY * RATE}]
		draft = invoices.update_invoice(json.dumps(data))
		invoices.submit_invoice(invoice=json.dumps(draft, default=str), data="{}")
		return frappe.get_doc("Sales Invoice", draft["name"])

	def _return(self, original, units=1, refund=None):
		"""Return ``units``; ``refund`` is the payment amount as the client sends it (None: no payment)."""
		row = original.items[0]
		payload = {
			"doctype": "Sales Invoice",
			"pos_profile": self.profile.name,
			"customer": original.customer,
			"company": original.company,
			"is_return": 1,
			"return_against": original.name,
			"update_outstanding_for_self": 0,
			"is_pos": 1,
			"update_stock": 1,
			"items": [
				{
					"item_code": row.item_code,
					"qty": -units,
					"rate": RATE,
					"warehouse": row.warehouse,
					"uom": row.uom,
					"conversion_factor": 1,
					"sales_invoice_item": row.name,
				}
			],
			"payments": [] if refund is None else [{"mode_of_payment": "Cash", "amount": refund}],
		}
		result = invoices.submit_invoice(invoice=json.dumps(payload), data="{}")
		return frappe.get_doc("Sales Invoice", result["name"])

	def _gl(self, voucher):
		"""{account: (debit, credit)} for a voucher, summed per account."""
		totals = {}
		for row in frappe.get_all(
			"GL Entry", filters={"voucher_no": voucher}, fields=["account", "debit", "credit"]
		):
			debit, credit = totals.get(row.account, (0.0, 0.0))
			totals[row.account] = (debit + row.debit, credit + row.credit)
		return totals

	def _cash_account(self, doc):
		return doc.payments[0].account

	def _receivable(self, doc):
		return doc.debit_to

	def _ple_total(self, voucher):
		return sum(frappe.get_all("Payment Ledger Entry", filters={"voucher_no": voucher}, pluck="amount"))

	def _assert_balanced(self, voucher):
		gl = self._gl(voucher)
		self.assertAlmostEqual(sum(d for d, _ in gl.values()), sum(c for _, c in gl.values()), places=2)


class TestASale(_AccountingBase):
	def test_a_cash_sale_debits_cash_and_credits_sales(self):
		sale = self._sell()
		gl = self._gl(sale.name)

		self.assertEqual(sale.grand_total, QTY * RATE)
		self.assertEqual(sale.paid_amount, QTY * RATE)
		self.assertEqual(sale.outstanding_amount, 0)
		self.assertEqual(sale.payments[0].amount, QTY * RATE)
		self.assertEqual(gl[self._cash_account(sale)], (QTY * RATE, 0))
		self.assertEqual(gl[sale.items[0].income_account], (0, QTY * RATE))
		self._assert_balanced(sale.name)
		self.assertAlmostEqual(self._ple_total(sale.name), 0, places=2)

	def test_a_sale_cannot_be_paid_with_a_negative_amount(self):
		"""The sign convention is ERPNext's: a sale's payments are positive. Only a return flips them."""
		data = build_invoice(self.profile, self.items, 1)
		data["payments"] = [{"mode_of_payment": "Cash", "amount": -RATE}]

		with self.assertRaises(frappe.ValidationError):
			invoices.submit_invoice(invoice=json.dumps(data), data="{}")


class TestACashRefund(_AccountingBase):
	def _assert_standard_cash_refund(self, ret, original, refunded=RATE):
		cash, receivable = self._cash_account(ret), self._receivable(ret)
		gl = self._gl(ret.name)

		# The document, as ERPNext stores a return
		self.assertEqual(ret.is_return, 1)
		self.assertEqual(ret.grand_total, -refunded)
		self.assertEqual(ret.paid_amount, -refunded)
		self.assertEqual(ret.payments[0].amount, -refunded)
		self.assertEqual(ret.payments[0].base_amount, -refunded)
		self.assertEqual(ret.outstanding_amount, 0)  # fully refunded: nothing left to settle
		self.assertEqual(ret.change_amount, 0)
		# The books: cash goes out (credit), revenue is reversed (debit)
		self.assertEqual(gl[cash], (0, refunded))
		self.assertEqual(gl[ret.items[0].income_account], (refunded, 0))
		self.assertEqual(gl[receivable], (refunded, refunded))  # credit note, then the refund against it
		self._assert_balanced(ret.name)
		# The ledger: the credit note and the refund cancel out, against the original invoice
		self.assertAlmostEqual(self._ple_total(ret.name), 0, places=2)
		for entry in frappe.get_all(
			"Payment Ledger Entry",
			filters={"voucher_no": ret.name},
			fields=["against_voucher_no", "delinked"],
		):
			self.assertEqual(entry.against_voucher_no, original.name)
			self.assertEqual(entry.delinked, 0)
		# The original: settled, now marked as credited
		original.reload()
		self.assertEqual(original.outstanding_amount, 0)
		self.assertEqual(original.status, "Credit Note Issued")

	def test_a_refund_sent_as_a_positive_amount(self):
		original = self._sell()

		ret = self._return(original, refund=RATE)

		self._assert_standard_cash_refund(ret, original)

	def test_a_refund_sent_negative_by_an_older_client_gives_the_same_result(self):
		original = self._sell()

		ret = self._return(original, refund=-RATE)

		self._assert_standard_cash_refund(ret, original)

	def test_both_signs_post_identical_books(self):
		first, second = self._sell(), self._sell()

		by_positive = self._return(first, refund=RATE)
		by_negative = self._return(second, refund=-RATE)

		self.assertEqual(self._gl(by_positive.name), self._gl(by_negative.name))
		self.assertEqual(
			(by_positive.grand_total, by_positive.paid_amount, by_positive.outstanding_amount),
			(by_negative.grand_total, by_negative.paid_amount, by_negative.outstanding_amount),
		)

	def test_the_stock_comes_back(self):
		original = self._sell()
		sold = frappe.get_all("Stock Ledger Entry", filters={"voucher_no": original.name}, pluck="actual_qty")

		ret = self._return(original, refund=RATE)

		returned = frappe.get_all("Stock Ledger Entry", filters={"voucher_no": ret.name}, pluck="actual_qty")
		self.assertEqual(sold, [-QTY])
		self.assertEqual(returned, [1])

	def test_a_second_partial_refund_leaves_the_rest_returnable(self):
		original = self._sell()

		self._return(original, units=1, refund=RATE)
		second = self._return(original, units=1, refund=RATE)

		self.assertEqual(second.paid_amount, -RATE)
		original.reload()
		self.assertEqual(original.outstanding_amount, 0)

	def test_a_refund_of_more_than_the_return_is_refused_whichever_sign_it_has(self):
		original = self._sell()

		for refund in (RATE + 5, -(RATE + 5)):
			with self.assertRaises(frappe.ValidationError, msg=str(refund)):
				self._return(original, refund=refund)


class TestAReturnWithoutRefund(_AccountingBase):
	"""The cashier adds the amount to the customer's balance instead of handing cash back."""

	def test_the_amount_stays_as_credit_on_the_customer_not_as_cash(self):
		original = self._sell()

		ret = self._return(original, refund=None)

		gl = self._gl(ret.name)
		self.assertEqual(ret.grand_total, -RATE)
		self.assertEqual(ret.paid_amount, 0)
		self.assertEqual(ret.outstanding_amount, -RATE)  # negative: owed to the customer
		self.assertEqual(gl[self._receivable(ret)], (0, RATE))
		self.assertEqual(gl[ret.items[0].income_account], (RATE, 0))
		self.assertFalse([a for a in gl if a.startswith("Cash")], "no cash moved")
		self._assert_balanced(ret.name)


class TestReturnPaymentNetting(frappe.tests.utils.FrappeTestCase):
	"""PN-151: verify tendered change_amount is netted out before pre-filling return refund."""

	def test_net_change_from_payments_reduces_tendered_cash(self):
		"""PN-151: tendered cash (251 on a 250 invoice, change=1) nets to 250 for return pre-fill."""
		from pos_next.api.invoices import _net_change_from_payments

		payments = [
			frappe._dict(
				{"mode_of_payment": "Cash", "amount": 251.0, "base_amount": 251.0, "account": "Cash - TC"}
			)
		]
		netted = _net_change_from_payments(
			payments, change_amount=1.0, base_change_amount=1.0, change_account="Cash - TC"
		)
		self.assertEqual(netted[0]["amount"], 250.0)
		self.assertEqual(netted[0]["base_amount"], 250.0)

		# Split payment: only the change account / cash row is reduced, card untouched.
		split = [
			frappe._dict(
				{"mode_of_payment": "Credit Card", "amount": 100.0, "base_amount": 100.0, "account": "Bank - TC"}
			),
			frappe._dict(
				{"mode_of_payment": "Cash", "amount": 50.0, "base_amount": 50.0, "account": "Cash - TC"}
			),
		]
		netted_split = _net_change_from_payments(
			split, change_amount=30.0, base_change_amount=30.0, change_account="Cash - TC"
		)
		self.assertEqual(netted_split[0]["amount"], 100.0)
		self.assertEqual(netted_split[1]["amount"], 20.0)
