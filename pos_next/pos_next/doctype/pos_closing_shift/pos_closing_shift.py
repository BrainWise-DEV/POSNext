# Copyright (c) 2020, Youssef Restom and contributors
# For license information, please see license.txt

import json
from collections import defaultdict

import frappe
from erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log import (
	consolidate_pos_invoices,
)
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, nowdate
from pos_next.api.security import ensure_desk_user, is_pos_supervisor

ALLOWED_INVOICE_DOCTYPES = frozenset({"Sales Invoice", "POS Invoice"})


def _ensure_opening_shift_access(pos_opening_shift: str):
	"""Load a POS Opening Shift and verify the caller owns it or is a POS supervisor."""
	current_user = ensure_desk_user()
	if not pos_opening_shift or not isinstance(pos_opening_shift, str):
		frappe.throw(_("POS Opening Shift is required"), frappe.ValidationError)

	opening_shift_doc = frappe.get_doc("POS Opening Shift", pos_opening_shift)
	if opening_shift_doc.user != current_user and not is_pos_supervisor(current_user):
		frappe.throw(
			_("You are not authorized to access this POS Opening Shift"),
			frappe.PermissionError,
		)
	return opening_shift_doc


def get_base_value(doc, fieldname, base_fieldname=None, conversion_rate=None):
	"""Return the value for a field in company currency."""

	base_fieldname = base_fieldname or f"base_{fieldname}"
	base_value = doc.get(base_fieldname)

	if base_value not in (None, ""):
		return flt(base_value)

	value = doc.get(fieldname)
	if value in (None, ""):
		return 0

	if conversion_rate is None:
		conversion_rate = (
			doc.get("conversion_rate")
			or doc.get("exchange_rate")
			or doc.get("target_exchange_rate")
			or doc.get("plc_conversion_rate")
			or 1
		)

	return flt(value) * flt(conversion_rate or 1)


class POSClosingShift(Document):
	def validate(self):
		if not self.pos_opening_shift:
			frappe.throw(_("POS Opening Shift is required."), title=_("Invalid Opening Entry"))

		opening_shift = frappe.db.get_value(
			"POS Opening Shift",
			self.pos_opening_shift,
			["name", "user", "pos_profile", "company", "period_start_date", "status", "docstatus"],
			as_dict=True,
		)
		if not opening_shift:
			frappe.throw(
				_("POS Opening Shift {0} not found.").format(self.pos_opening_shift),
				title=_("Invalid Opening Entry"),
			)

		current_user = frappe.session.user
		if opening_shift.user != current_user and not is_pos_supervisor(current_user):
			frappe.throw(
				_("You can only close your own POS Opening Shift."),
				frappe.PermissionError,
			)

		# Always derive authoritative shift ownership and scope from the opening shift
		self.user = opening_shift.user
		self.pos_profile = opening_shift.pos_profile
		self.company = opening_shift.company
		if opening_shift.period_start_date:
			self.period_start_date = opening_shift.period_start_date

		existing = frappe.get_all(
			"POS Closing Shift",
			filters={
				"user": self.user,
				"docstatus": 1,
				"pos_opening_shift": self.pos_opening_shift,
				"name": ["!=", self.name],
			},
		)

		if existing:
			frappe.throw(
				_(
					f"POS Closing Shift <strong>already exists</strong> against {frappe.bold(self.user)} between selected period"
				),
				title=_("Invalid Period"),
			)

		if opening_shift.docstatus != 1 or opening_shift.status != "Open":
			frappe.throw(
				_("Selected POS Opening Shift should be open."),
				title=_("Invalid Opening Entry"),
			)
		self.update_payment_reconciliation()

	def update_payment_reconciliation(self):
		# update the difference values in Payment Reconciliation child table
		# get default precision for site
		precision = frappe.get_cached_value("System Settings", None, "currency_precision") or 3
		for d in self.payment_reconciliation:
			d.difference = +flt(d.closing_amount, precision) - flt(d.expected_amount, precision)

	def on_submit(self):
		opening_entry = frappe.get_doc("POS Opening Shift", self.pos_opening_shift)
		opening_entry.pos_closing_shift = self.name
		opening_entry.set_status()
		self.delete_draft_invoices()
		opening_entry.save()
		# link invoices with this closing shift so ERPNext can block edits
		self._set_closing_entry_invoices()

	def on_cancel(self):
		if frappe.db.exists("POS Opening Shift", self.pos_opening_shift):
			opening_entry = frappe.get_doc("POS Opening Shift", self.pos_opening_shift)
			if opening_entry.pos_closing_shift == self.name:
				opening_entry.pos_closing_shift = ""
				opening_entry.set_status()
				opening_entry.save()
		# remove links from invoices so they can be cancelled
		self._clear_closing_entry_invoices()

	def _set_closing_entry_invoices(self):
		"""Set `pos_closing_entry` on linked invoices."""
		for d in self.pos_transactions:
			invoice = d.get("sales_invoice") or d.get("pos_invoice")
			if not invoice:
				continue
			doctype = "Sales Invoice" if d.get("sales_invoice") else "POS Invoice"
			if frappe.db.has_column(doctype, "pos_closing_entry"):
				frappe.db.set_value(doctype, invoice, "pos_closing_entry", self.name)

	def _clear_closing_entry_invoices(self):
		"""Clear closing shift links, cancel merge logs and cancel consolidated sales invoices."""
		consolidated_sales_invoices = set()
		for d in self.pos_transactions:
			pos_invoice = d.get("pos_invoice")
			sales_invoice = d.get("sales_invoice")
			if pos_invoice:
				if frappe.db.has_column("POS Invoice", "pos_closing_entry"):
					frappe.db.set_value("POS Invoice", pos_invoice, "pos_closing_entry", None)

				merge_logs = frappe.get_all(
					"POS Invoice Merge Log",
					filters={"pos_invoice": pos_invoice},
					pluck="name",
				)
				for log in merge_logs:
					log_doc = frappe.get_doc("POS Invoice Merge Log", log)
					for field in (
						"consolidated_invoice",
						"consolidated_credit_note",
					):
						si = log_doc.get(field)
						if si:
							consolidated_sales_invoices.add(si)
					if log_doc.docstatus == 1:
						log_doc.cancel()
					frappe.delete_doc("POS Invoice Merge Log", log_doc.name, force=1)

				if frappe.db.has_column("POS Invoice", "consolidated_invoice"):
					frappe.db.set_value("POS Invoice", pos_invoice, "consolidated_invoice", None)

				if frappe.db.has_column("POS Invoice", "status"):
					pos_doc = frappe.get_doc("POS Invoice", pos_invoice)
					pos_doc.set_status(update=True)

			if sales_invoice:
				if frappe.db.has_column("Sales Invoice", "pos_closing_entry"):
					frappe.db.set_value("Sales Invoice", sales_invoice, "pos_closing_entry", None)
				if self._is_consolidated_sales_invoice(sales_invoice):
					consolidated_sales_invoices.add(sales_invoice)

		for si in consolidated_sales_invoices:
			if frappe.db.exists("Sales Invoice", si):
				si_doc = frappe.get_doc("Sales Invoice", si)
				if si_doc.docstatus == 1:
					si_doc.cancel()

	def _is_consolidated_sales_invoice(self, sales_invoice):
		"""Return True if the Sales Invoice was generated by consolidating POS Invoices."""

		if not sales_invoice:
			return False

		if frappe.db.exists("POS Invoice Merge Log", {"consolidated_invoice": sales_invoice}):
			return True

		return bool(frappe.db.exists("POS Invoice Merge Log", {"consolidated_credit_note": sales_invoice}))

	def delete_draft_invoices(self):
		if frappe.get_value("POS Profile", self.pos_profile, "posa_allow_delete"):
			doctype = "Sales Invoice"
			data = frappe.db.sql(
				f"""
		select
		    name
		from
		    `tab{doctype}`
		where
		    docstatus = 0 and posa_is_printed = 0 and posa_pos_opening_shift = %s
		""",
				(self.pos_opening_shift),
				as_dict=1,
			)

			for invoice in data:
				frappe.delete_doc(doctype, invoice.name, force=1)

	@frappe.whitelist()
	def get_payment_reconciliation_details(self):
		ensure_desk_user()
		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")

		sales_breakdown = defaultdict(float)
		net_breakdown = defaultdict(float)
		payment_breakdown = {}

		def update_payment_breakdown(mode_of_payment, base_amount=0, currency=None, amount=0):
			if not mode_of_payment:
				return

			row = payment_breakdown.setdefault(
				mode_of_payment,
				{"base": 0.0, "currencies": defaultdict(float)},
			)
			row["base"] += flt(base_amount)
			if currency:
				row["currencies"][currency] += flt(amount)

		cash_mode_of_payment = (
			frappe.db.get_value("POS Profile", self.pos_profile, "posa_cash_mode_of_payment") or "Cash"
		)

		for row in self.get("pos_transactions", []):
			invoice = row.get("sales_invoice") or row.get("pos_invoice")
			if not invoice:
				continue

			doctype = "Sales Invoice" if row.get("sales_invoice") else "POS Invoice"
			if not frappe.db.exists(doctype, invoice):
				continue

			invoice_doc = frappe.get_cached_doc(doctype, invoice)
			currency = invoice_doc.get("currency") or company_currency
			conversion_rate = (
				invoice_doc.get("conversion_rate")
				or invoice_doc.get("exchange_rate")
				or invoice_doc.get("target_exchange_rate")
				or invoice_doc.get("plc_conversion_rate")
				or 1
			)

			sales_breakdown[currency] += flt(invoice_doc.get("grand_total") or 0)
			net_breakdown[currency] += flt(invoice_doc.get("net_total") or 0)

			for payment in invoice_doc.get("payments", []):
				update_payment_breakdown(
					payment.mode_of_payment,
					get_base_value(payment, "amount", "base_amount", conversion_rate),
					currency,
					payment.amount,
				)

			change_amount = invoice_doc.get("change_amount") or 0
			if change_amount:
				update_payment_breakdown(
					cash_mode_of_payment,
					-get_base_value(
						invoice_doc,
						"change_amount",
						"base_change_amount",
						conversion_rate,
					),
					currency,
					-change_amount,
				)

		for row in self.get("pos_payments", []):
			payment_entry = row.get("payment_entry")
			if not payment_entry or not frappe.db.exists("Payment Entry", payment_entry):
				continue

			payment_doc = frappe.get_cached_doc("Payment Entry", payment_entry)
			currency = (
				payment_doc.get("paid_from_account_currency")
				or payment_doc.get("paid_to_account_currency")
				or payment_doc.get("party_account_currency")
				or payment_doc.get("currency")
				or company_currency
			)
			base_amount = flt(payment_doc.get("base_paid_amount") or 0)
			paid_amount = flt(payment_doc.get("paid_amount") or 0)
			mode_of_payment = row.get("mode_of_payment") or payment_doc.get("mode_of_payment")

			update_payment_breakdown(mode_of_payment, base_amount, currency, paid_amount)

		mode_summaries = []
		payment_breakdown_copy = payment_breakdown.copy()
		for detail in self.get("payment_reconciliation", []):
			mop = detail.mode_of_payment
			breakdown = payment_breakdown_copy.pop(mop, None)
			currencies = []
			if breakdown:
				currencies = [
					frappe._dict({"currency": currency, "amount": amount})
					for currency, amount in sorted(breakdown["currencies"].items())
					if amount
				]

			base_total = flt(detail.expected_amount) - flt(detail.opening_amount)

			mode_summaries.append(
				frappe._dict(
					{
						"mode_of_payment": mop,
						"base_amount": base_total,
						"opening_amount": flt(detail.opening_amount),
						"expected_amount": flt(detail.expected_amount),
						"difference": flt(detail.difference),
						"currency_breakdown": currencies,
					}
				)
			)

		for mop, breakdown in payment_breakdown_copy.items():
			mode_summaries.append(
				frappe._dict(
					{
						"mode_of_payment": mop,
						"base_amount": breakdown["base"],
						"opening_amount": 0,
						"expected_amount": breakdown["base"],
						"difference": 0,
						"currency_breakdown": [
							frappe._dict({"currency": currency, "amount": amount})
							for currency, amount in sorted(breakdown["currencies"].items())
							if amount
						],
					}
				)
			)

		sales_currency_breakdown = [
			frappe._dict({"currency": currency, "amount": amount})
			for currency, amount in sorted(sales_breakdown.items())
			if amount
		]
		net_currency_breakdown = [
			frappe._dict({"currency": currency, "amount": amount})
			for currency, amount in sorted(net_breakdown.items())
			if amount
		]

		return frappe.render_template(
			"pos_next/pos_next/doctype/pos_closing_shift/closing_shift_details.html",
			{
				"data": self,
				"currency": company_currency,
				"company_currency": company_currency,
				"mode_summaries": mode_summaries,
				"sales_currency_breakdown": sales_currency_breakdown,
				"net_currency_breakdown": net_currency_breakdown,
			},
		)


@frappe.whitelist()
def get_cashiers(doctype, txt, searchfield, start, page_len, filters):
	ensure_desk_user()
	cashiers_list = frappe.get_all("POS Profile User", filters=filters, fields=["user"])
	result = []
	for cashier in cashiers_list:
		user_email = frappe.get_value("User", cashier.user, "email")
		if user_email:
			# Return list of tuples in format (value, label) where value is user ID and label shows both ID and email
			result.append([cashier.user, f"{cashier.user} ({user_email})"])
	return result


@frappe.whitelist()
def get_pos_invoices(pos_opening_shift, doctype=None):
	ensure_desk_user()
	_ensure_opening_shift_access(pos_opening_shift)
	if not doctype:
		doctype = "Sales Invoice"
	if doctype not in ALLOWED_INVOICE_DOCTYPES:
		frappe.throw(_("Invalid invoice doctype"), frappe.PermissionError)
	submit_printed_invoices(pos_opening_shift, doctype)
	cond = " and ifnull(consolidated_invoice,'') = ''" if doctype == "POS Invoice" else ""
	data = frappe.db.sql(
		f"""
	select
		name
	from
		`tab{doctype}`
	where
		docstatus = 1 and posa_pos_opening_shift = %s{cond}
	""",
		(pos_opening_shift),
		as_dict=1,
	)

	data = [frappe.get_doc(doctype, d.name).as_dict() for d in data]

	return data


@frappe.whitelist()
def get_payments_entries(pos_opening_shift):
	ensure_desk_user()
	_ensure_opening_shift_access(pos_opening_shift)
	return frappe.get_all(
		"Payment Entry",
		filters={
			"docstatus": 1,
			"reference_no": pos_opening_shift,
			"payment_type": "Receive",
		},
		fields=[
			"name",
			"mode_of_payment",
			"paid_amount",
			"base_paid_amount",
			"target_exchange_rate",
			"reference_no",
			"posting_date",
			"party",
		],
	)


def _get_cash_mode_of_payment(pos_profile):
	"""Get the cash mode of payment for a POS profile."""
	cash_mode = frappe.get_value("POS Profile", pos_profile, "posa_cash_mode_of_payment")
	return cash_mode or "Cash"


def _aggregate_payment(payments, mode_of_payment, amount, opening_amount=0):
	"""Add or update payment amount for a mode of payment."""
	for pay in payments:
		if pay.mode_of_payment == mode_of_payment:
			pay.expected_amount += flt(amount)
			return
	payments.append(
		frappe._dict(
			{
				"mode_of_payment": mode_of_payment,
				"opening_amount": opening_amount,
				"expected_amount": flt(amount) + opening_amount,
			}
		)
	)


def _aggregate_tax(taxes, account_head, rate, amount):
	"""Add or update tax amount for an account."""
	for tax in taxes:
		if tax.account_head == account_head and tax.rate == rate:
			tax.amount += amount
			return
	taxes.append(
		frappe._dict(
			{
				"account_head": account_head,
				"rate": rate,
				"amount": amount,
			}
		)
	)


def _process_invoice(invoice, invoice_field, company_currency, cash_mode, payments, taxes, summary):
	"""Process a single invoice and update aggregates."""
	conversion_rate = invoice.get("conversion_rate")
	is_return = invoice.get("is_return", 0)

	base_grand_total = get_base_value(invoice, "grand_total", "base_grand_total", conversion_rate)
	base_net_total = get_base_value(invoice, "net_total", "base_net_total", conversion_rate)

	posting_time = str(invoice.posting_time) if invoice.get("posting_time") is not None else ""

	# Credit returns with no payment rows were added to customer credit —
	# no money entered or left the drawer.  Skip entirely.
	if is_return and not invoice.payments:
		return frappe._dict(
			{
				invoice_field: invoice.name,
				"posting_date": invoice.posting_date,
				"posting_time": posting_time,
				"grand_total": 0,
				"transaction_currency": invoice.get("currency") or company_currency,
				"transaction_amount": flt(invoice.get("grand_total")),
				"customer": invoice.customer,
				"is_return": is_return,
				"return_against": invoice.get("return_against"),
				"collected_amount": 0,
				"outstanding_amount": 0,
			}
		)

	# Money actually collected on this sale, in company currency.  A pure
	# Pay-on-Account credit sale has paid_amount == 0; a partial sale carries
	# only its cash/card down-payment.  A return counts the cash it refunded
	# (its signed paid_amount), not its grand_total (Ruling 147).
	# paid_amount is the raw tendered total, so change given back to the
	# customer (e.g. a $20 bill on a $15.50 sale) must be netted out — it
	# never stayed in the drawer.
	base_change = get_base_value(invoice, "change_amount", "base_change_amount", conversion_rate)
	base_paid = get_base_value(invoice, "paid_amount", "base_paid_amount", conversion_rate) - base_change

	# Cash-basis figures are tracked alongside the accrual ones rather than
	# replacing them: grand_total / net_total / taxes stay invoiced so they
	# keep tying to the GL and to every existing report, while
	# collected_amount / outstanding_total answer "what is in the drawer".
	collected = base_paid
	outstanding = 0 if is_return else (base_grand_total - base_paid)

	# Build transaction record
	transaction = frappe._dict(
		{
			invoice_field: invoice.name,
			"posting_date": invoice.posting_date,
			"posting_time": posting_time,
			"grand_total": base_grand_total,
			"transaction_currency": invoice.get("currency") or company_currency,
			"transaction_amount": flt(invoice.get("grand_total")),
			"customer": invoice.customer,
			"is_return": is_return,
			"return_against": invoice.get("return_against") if is_return else None,
			# Display-only (stripped before the child table set): what was
			# actually taken on this invoice and what is still owed, used by
			# the closing dialog badge.
			"collected_amount": collected,
			"outstanding_amount": outstanding,
		}
	)

	# Update summary totals
	summary["grand_total"] += base_grand_total
	summary["net_total"] += base_net_total
	summary["total_quantity"] += flt(invoice.total_qty)
	summary["collected_total"] += collected
	summary["outstanding_total"] += outstanding

	if is_return:
		summary["returns_total"] += abs(base_grand_total)
		summary["returns_count"] += 1
	else:
		summary["sales_total"] += base_grand_total
		summary["sales_count"] += 1

	# Process taxes — full invoiced amount, never scaled.  Tax is posted to the
	# GL in full when the invoice is submitted regardless of what the customer
	# paid, so scaling it here would make this table impossible to reconcile
	# against the VAT accounts.
	for t in invoice.taxes:
		tax_amount = get_base_value(t, "tax_amount", "base_tax_amount", conversion_rate)
		_aggregate_tax(taxes, t.account_head, t.rate, tax_amount)

	# Process payments
	#
	# Cross-branch return safety net (Layer 3):
	# Return invoices may carry foreign payment modes from the original
	# invoice's POS profile.  Remap unknown modes to the cash mode so the
	# reconciliation table stays clean.
	known_modes = {pay.mode_of_payment for pay in payments}

	# Aggregate each payment row's amount into the reconciliation buckets.
	for p in invoice.payments:
		amount = get_base_value(p, "amount", "base_amount", conversion_rate)
		mode = p.mode_of_payment

		if is_return and mode not in known_modes:
			mode = cash_mode

		_aggregate_payment(payments, mode, amount)

	# Subtract change_amount once from the cash mode.  change_amount is an
	# invoice-level field — the customer overpaid and received change back,
	# so the drawer's net gain is (sum of cash rows - change).  Handling it
	# outside the loop avoids double-subtraction when multiple payment rows
	# share the same cash mode. (base_change computed above, reused here.)
	if base_change:
		_aggregate_payment(payments, cash_mode, -base_change)

	return transaction


def get_open_shift_drafts(pos_opening_shift, doctype="Sales Invoice"):
	"""The unprinted drafts still open on the shift (D-R2-18), oldest first.

	Printed drafts are submitted by the close itself (submit_printed_invoices); these
	stay at docstatus 0, or are deleted at close when the POS Profile allows it
	(delete_draft_invoices). The POS lists them so the cashier decides before closing.
	"""
	return frappe.get_all(
		doctype,
		filters={
			"posa_pos_opening_shift": pos_opening_shift,
			"docstatus": 0,
			"posa_is_printed": 0,
		},
		fields=["name", "customer", "customer_name", "grand_total", "rounded_total", "currency", "modified"],
		order_by="creation asc",
	)


@frappe.whitelist()
def make_closing_shift_from_opening(opening_shift):
	ensure_desk_user()
	if isinstance(opening_shift, str):
		try:
			parsed = json.loads(opening_shift)
		except (ValueError, TypeError):
			parsed = opening_shift
	else:
		parsed = opening_shift

	opening_shift_name = parsed.get("name") if isinstance(parsed, dict) else parsed
	opening_shift_doc = _ensure_opening_shift_access(opening_shift_name)
	opening_shift = opening_shift_doc.as_dict()
	doctype = "Sales Invoice"
	invoice_field = "sales_invoice"

	submit_printed_invoices(opening_shift.get("name"), doctype)

	# Initialize closing shift document
	closing_shift = frappe.new_doc("POS Closing Shift")
	closing_shift.update(
		{
			"pos_opening_shift": opening_shift.get("name"),
			"period_start_date": opening_shift.get("period_start_date"),
			"period_end_date": frappe.utils.get_datetime(),
			"pos_profile": opening_shift.get("pos_profile"),
			"user": opening_shift.get("user"),
			"company": opening_shift.get("company"),
		}
	)

	company_currency = frappe.get_cached_value("Company", closing_shift.company, "default_currency")
	cash_mode = _get_cash_mode_of_payment(opening_shift.get("pos_profile"))

	# Initialize collections
	payments = []
	taxes = []
	pos_transactions = []

	# Summary for tracking totals
	summary = {
		"grand_total": 0,
		"net_total": 0,
		"total_quantity": 0,
		"returns_total": 0,
		"returns_count": 0,
		"sales_total": 0,
		"sales_count": 0,
		"collected_total": 0,
		"outstanding_total": 0,
	}

	# Add opening balances to payments
	for detail in opening_shift.get("balance_details", []):
		opening_amount = flt(detail.get("amount"))
		payments.append(
			frappe._dict(
				{
					"mode_of_payment": detail.get("mode_of_payment"),
					"opening_amount": opening_amount,
					"expected_amount": opening_amount,
				}
			)
		)

	# Process invoices
	invoices = get_pos_invoices(opening_shift.get("name"), doctype)
	for invoice in invoices:
		txn = _process_invoice(invoice, invoice_field, company_currency, cash_mode, payments, taxes, summary)
		pos_transactions.append(txn)

	# Process payment entries
	pos_payments_table = []
	for py in get_payments_entries(opening_shift.get("name")):
		pos_payments_table.append(
			frappe._dict(
				{
					"payment_entry": py.name,
					"mode_of_payment": py.mode_of_payment,
					"paid_amount": py.paid_amount,
					"posting_date": py.posting_date,
					"customer": py.party,
				}
			)
		)
		amount = get_base_value(py, "paid_amount", "base_paid_amount")
		_aggregate_payment(payments, py.mode_of_payment, amount)
		summary["collected_total"] += amount

	# Process POS Expenses — reduce expected cash per payment mode
	from pos_next.api.expenses import get_pos_expenses

	pos_expenses_table = []
	expenses_total = 0
	expense_by_mode = defaultdict(float)

	for expense in get_pos_expenses(opening_shift.get("name")):
		expense_amount = flt(expense.amount)
		expenses_total += expense_amount
		expense_by_mode[expense.mode_of_payment] += expense_amount
		pos_expenses_table.append(
			frappe._dict(
				{
					"journal_entry": expense.journal_entry,
					"expense_account": expense.expense_account,
					"amount": expense_amount,
					"cashier": expense.cashier or expense.owner or "",
					"remarks": expense.remarks or "",
				}
			)
		)
		_aggregate_payment(payments, expense.mode_of_payment, -expense_amount)

	for pay in payments:
		pay.expense_amount = expense_by_mode.get(pay.mode_of_payment, 0)

	# Update closing shift with totals
	closing_shift.grand_total = summary["grand_total"]
	closing_shift.net_total = summary["net_total"]
	closing_shift.total_quantity = summary["total_quantity"]
	closing_shift.collected_amount = summary["collected_total"]
	closing_shift.outstanding_total = summary["outstanding_total"]
	closing_shift.total_pos_expenses = expenses_total

	# Set child tables (without return info - that's for display only)
	closing_shift.set(
		"pos_transactions",
		[
			{
				k: v
				for k, v in txn.items()
				if k not in ("is_return", "return_against", "collected_amount", "outstanding_amount", "posting_time")
			}
			for txn in pos_transactions
		],
	)
	closing_shift.set("payment_reconciliation", payments)
	closing_shift.set("taxes", taxes)
	closing_shift.set("pos_payments", pos_payments_table)
	closing_shift.set("pos_expenses", pos_expenses_table)

	# Build response with display-only fields
	result = closing_shift.as_dict()
	result.update(
		{
			"returns_total": summary["returns_total"],
			"returns_count": summary["returns_count"],
			"sales_total": summary["sales_total"],
			"sales_count": summary["sales_count"],
			"expenses_total": expenses_total,
			"expenses_count": len(pos_expenses_table),
			"pos_expenses": pos_expenses_table,
			"pos_transactions": pos_transactions,  # Include return info for display
			# Display only: drafts still open on the shift, and whether the close deletes them.
			"open_drafts": get_open_shift_drafts(opening_shift.get("name"), doctype),
			"open_drafts_deleted_on_close": bool(
				frappe.db.get_value("POS Profile", opening_shift.get("pos_profile"), "posa_allow_delete")
			),
		}
	)

	return result


@frappe.whitelist()
def submit_closing_shift(closing_shift):
	ensure_desk_user()
	if isinstance(closing_shift, str):
		closing_shift = json.loads(closing_shift)
	if not isinstance(closing_shift, dict):
		frappe.throw(_("Invalid closing shift payload"), frappe.ValidationError)

	# Reject any attempt to create/submit a doctype other than POS Closing Shift
	payload_doctype = closing_shift.get("doctype")
	if payload_doctype and payload_doctype != "POS Closing Shift":
		frappe.throw(_("Only POS Closing Shift documents may be submitted here"), frappe.PermissionError)

	opening_shift_name = closing_shift.get("pos_opening_shift")
	opening_shift_doc = _ensure_opening_shift_access(opening_shift_name)

	# Recompute authoritative transactions, taxes, payments, expenses, and expected amounts server-side
	computed = make_closing_shift_from_opening(opening_shift_doc.name)

	# Only accept counted closing amounts per mode_of_payment from the client payload
	closing_amounts_by_mode = {}
	for row in closing_shift.get("payment_reconciliation") or []:
		if isinstance(row, dict) and row.get("mode_of_payment"):
			closing_amounts_by_mode[row["mode_of_payment"]] = flt(row.get("closing_amount"))

	payment_reconciliation = []
	for row in computed.get("payment_reconciliation") or []:
		mop = row.get("mode_of_payment")
		payment_reconciliation.append(
			{
				"mode_of_payment": mop,
				"opening_amount": flt(row.get("opening_amount")),
				"expected_amount": flt(row.get("expected_amount")),
				"closing_amount": closing_amounts_by_mode.get(mop, flt(row.get("closing_amount"))),
			}
		)

	pos_transactions = [
		{
			k: v
			for k, v in txn.items()
			if k not in ("is_return", "return_against", "collected_amount", "outstanding_amount", "posting_time")
		}
		for txn in (computed.get("pos_transactions") or [])
	]

	closing_shift_doc = frappe.new_doc("POS Closing Shift")
	closing_shift_doc.update(
		{
			"pos_opening_shift": opening_shift_doc.name,
			"period_start_date": opening_shift_doc.period_start_date,
			"period_end_date": computed.get("period_end_date") or frappe.utils.get_datetime(),
			"posting_date": closing_shift.get("posting_date") or nowdate(),
			"pos_profile": opening_shift_doc.pos_profile,
			"user": opening_shift_doc.user,
			"company": opening_shift_doc.company,
			"grand_total": computed.get("grand_total") or 0,
			"net_total": computed.get("net_total") or 0,
			"collected_amount": computed.get("collected_amount") or 0,
			"outstanding_total": computed.get("outstanding_total") or 0,
			"total_quantity": computed.get("total_quantity") or 0,
			"total_pos_expenses": computed.get("total_pos_expenses") or 0,
		}
	)
	closing_shift_doc.set("pos_transactions", pos_transactions)
	closing_shift_doc.set("payment_reconciliation", payment_reconciliation)
	closing_shift_doc.set("taxes", computed.get("taxes") or [])
	closing_shift_doc.set("pos_payments", computed.get("pos_payments") or [])
	closing_shift_doc.set("pos_expenses", computed.get("pos_expenses") or [])

	closing_shift_doc.insert()
	closing_shift_doc.submit()
	return closing_shift_doc.name


def submit_printed_invoices(pos_opening_shift, doctype):
	invoices_list = frappe.get_all(
		doctype,
		filters={
			"posa_pos_opening_shift": pos_opening_shift,
			"docstatus": 0,
			"posa_is_printed": 1,
		},
	)
	for invoice in invoices_list:
		invoice_doc = frappe.get_doc(doctype, invoice.name)
		try:
			invoice_doc.submit()
		except frappe.ValidationError as error:
			# The shift does not close past it, and the cashier is told which (Ruling 114).
			frappe.throw(
				_("Printed invoice {0} could not be submitted: {1}").format(invoice.name, error),
				type(error),
			)
