# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""Regression tests for POS Next report COD classification, change netting, and DATETIME date filters.

Run via::

	bench --site <site> run-tests --skip-before-tests --module pos_next.tests.test_pos_reports_cod_and_dates
"""

import json
import unittest

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, now_datetime, nowdate

from pos_next.api.invoices import submit_invoice, update_invoice
from pos_next.pos_next.doctype.pos_closing_shift.pos_closing_shift import (
	make_closing_shift_from_opening,
	submit_closing_shift,
)
from pos_next.pos_next.report.cashier_performance_report.cashier_performance_report import (
	_build_shift_conditions,
)
from pos_next.pos_next.report.cashier_performance_report.cashier_performance_report import (
	execute as run_cashier_performance,
)
from pos_next.pos_next.report.offline_sync_and_system_health_report.offline_sync_and_system_health_report import (
	execute as run_offline_sync_health,
)
from pos_next.pos_next.report.offline_sync_and_system_health_report.offline_sync_and_system_health_report import (
	get_conditions as get_sync_conditions,
)
from pos_next.pos_next.report.payments_and_cash_control_report.payments_and_cash_control_report import (
	execute as run_payments_cash_control,
)
from pos_next.pos_next.report.payments_and_cash_control_report.payments_and_cash_control_report import (
	get_conditions as get_pcc_conditions,
)
from pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report import (
	_is_cash_payment_mode,
)
from pos_next.pos_next.report.sales_vs_shifts_report.sales_vs_shifts_report import (
	execute as run_sales_vs_shifts,
)


class TestPOSReportHelpers(unittest.TestCase):
	def test_cash_mode_classification_excludes_cod(self):
		# Standard and localized drawer cash modes -> Cash
		self.assertTrue(_is_cash_payment_mode("Cash", "Cash"))
		self.assertTrue(_is_cash_payment_mode("Cash USD", "Cash"))
		self.assertTrue(_is_cash_payment_mode("نقدي", "Cash"))
		self.assertTrue(_is_cash_payment_mode("Cash", None))

		# Cash on Delivery -> Non-Cash regardless of configured Mode of Payment type
		self.assertFalse(_is_cash_payment_mode("Cash on Delivery", "General"))
		self.assertFalse(_is_cash_payment_mode("Cash on Delivery", "Bank"))
		self.assertFalse(_is_cash_payment_mode("Cash on Delivery", "Cash"))
		self.assertFalse(_is_cash_payment_mode("Cash on Delivery", None))
		self.assertFalse(_is_cash_payment_mode("COD", "General"))
		self.assertFalse(_is_cash_payment_mode("COD", "Cash"))

		# Other non-cash modes
		self.assertFalse(_is_cash_payment_mode("Credit Card", "Bank"))
		self.assertFalse(_is_cash_payment_mode("Wallet Credit", "General"))

	def test_datetime_date_filters_wrap_with_date_and_handle_none(self):
		self.assertEqual(get_pcc_conditions(None), "")
		pcc_cond = get_pcc_conditions({"from_date": "2026-12-06", "to_date": "2026-12-06"})
		self.assertIn("DATE(pcs.period_end_date) >= %(from_date)s", pcc_cond)
		self.assertIn("DATE(pcs.period_end_date) <= %(to_date)s", pcc_cond)

		self.assertEqual(_build_shift_conditions(None), "")
		cp_cond = _build_shift_conditions({"from_date": "2026-12-06", "to_date": "2026-12-06"})
		self.assertIn("DATE(pcs.period_start_date) >= %(from_date)s", cp_cond)
		self.assertIn("DATE(pcs.period_end_date) <= %(to_date)s", cp_cond)

		sync_empty = get_sync_conditions(None)
		self.assertIn("ois.offline_id NOT LIKE", sync_empty)
		sync_cond = get_sync_conditions({"from_date": "2026-12-06", "to_date": "2026-12-06"})
		self.assertIn("DATE(ois.synced_at) >= %(from_date)s", sync_cond)
		self.assertIn("DATE(ois.synced_at) <= %(to_date)s", sync_cond)


class TestPOSReportsCODAndShiftClosing(FrappeTestCase):
	def _setup_shift_fixtures(self):
		company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
		currency = frappe.get_cached_value("Company", company, "default_currency")
		cash_account = frappe.get_cached_value(
			"Company", company, "default_cash_account"
		) or frappe.db.get_value(
			"Account",
			{"company": company, "account_type": "Cash", "is_group": 0, "disabled": 0},
			"name",
		)
		bank_group = frappe.db.get_value(
			"Account", {"company": company, "account_type": "Bank", "is_group": 1}, "name"
		)
		bank_account = frappe.db.get_value(
			"Account", {"company": company, "account_type": "Bank", "is_group": 0, "disabled": 0}, "name"
		)
		if not bank_account:
			bank_account = (
				frappe.get_doc(
					{
						"doctype": "Account",
						"account_name": "_PNXT_RPT_BANK",
						"parent_account": bank_group,
						"company": company,
						"account_type": "Bank",
						"is_group": 0,
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		cod_account = frappe.db.get_value(
			"Account", {"company": company, "account_name": "_PNXT_RPT_COD_CLEARING"}, "name"
		)
		if not cod_account:
			cod_account = (
				frappe.get_doc(
					{
						"doctype": "Account",
						"account_name": "_PNXT_RPT_COD_CLEARING",
						"parent_account": bank_group
						or frappe.db.get_value("Account", cash_account, "parent_account"),
						"company": company,
						"account_type": "Bank" if bank_group else "Cash",
						"is_group": 0,
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

		def ensure_mop(name, mop_type, account):
			if not frappe.db.exists("Mode of Payment", name):
				frappe.get_doc(
					{
						"doctype": "Mode of Payment",
						"mode_of_payment": name,
						"type": mop_type,
						"enabled": 1,
						"accounts": [{"company": company, "default_account": account}],
					}
				).insert(ignore_permissions=True)
			else:
				doc = frappe.get_doc("Mode of Payment", name)
				if not any(a.company == company for a in doc.accounts):
					doc.append("accounts", {"company": company, "default_account": account})
					doc.save(ignore_permissions=True)

		ensure_mop("Cash", "Cash", cash_account)
		ensure_mop("Cash on Delivery", "General", cod_account)
		ensure_mop("_PNXT_RPT_CARD", "Bank", bank_account)

		customer = frappe.db.get_value("Customer", {"customer_name": "_PNXT_RPT_WALKIN"}, "name")
		if not customer:
			customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
			territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
			customer = (
				frappe.get_doc(
					{
						"doctype": "Customer",
						"customer_name": "_PNXT_RPT_WALKIN",
						"customer_group": customer_group,
						"territory": territory,
						"customer_type": "Individual",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

		item_code = "_PNXT_RPT_SVC_ITEM"
		if not frappe.db.exists("Item", item_code):
			item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item_code,
					"item_name": item_code,
					"item_group": item_group,
					"stock_uom": "Nos",
					"is_stock_item": 0,
					"is_sales_item": 1,
				}
			).insert(ignore_permissions=True)

		warehouse = frappe.db.get_value(
			"Warehouse", {"company": company, "is_group": 0, "disabled": 0}, "name"
		)
		price_list = (
			frappe.db.get_value("Price List", {"selling": 1, "enabled": 1}, "name") or "Standard Selling"
		)
		profile_name = f"_PNXT_RPT_COD_{frappe.generate_hash(length=6)}"
		pos_profile = (
			frappe.get_doc(
				{
					"doctype": "POS Profile",
					"name": profile_name,
					"__newname": profile_name,
					"company": company,
					"currency": currency,
					"warehouse": warehouse,
					"customer": customer,
					"write_off_account": frappe.get_cached_value("Company", company, "write_off_account"),
					"write_off_cost_center": frappe.get_cached_value("Company", company, "cost_center"),
					"income_account": frappe.get_cached_value("Company", company, "default_income_account"),
					"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
					"selling_price_list": price_list,
					"update_stock": 0,
					"disable_rounded_total": 1,
					"payments": [
						{"mode_of_payment": "Cash", "default": 1},
						{"mode_of_payment": "_PNXT_RPT_CARD", "default": 0},
						{"mode_of_payment": "Cash on Delivery", "default": 0},
					],
					"applicable_for_users": [{"user": "Administrator", "default": 1}],
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

		frappe.get_doc(
			{
				"doctype": "POS Settings",
				"pos_profile": pos_profile,
				"allow_credit_sale": 1,
				"allow_partial_payment": 1,
				"enable_sales_persons": "Disabled",
			}
		).insert(ignore_permissions=True)

		return frappe._dict(
			company=company,
			customer=customer,
			item_code=item_code,
			pos_profile=pos_profile,
			card_mop="_PNXT_RPT_CARD",
			cod_mop="Cash on Delivery",
		)

	def test_shift_closing_and_all_reports_with_cash_cod_split_and_change(self):
		ctx = self._setup_shift_fixtures()
		today = nowdate()

		opening_shift = frappe.get_doc(
			{
				"doctype": "POS Opening Shift",
				"company": ctx.company,
				"pos_profile": ctx.pos_profile,
				"user": "Administrator",
				"period_start_date": now_datetime(),
				"posting_date": today,
				"balance_details": [
					{"mode_of_payment": "Cash", "amount": 500},
					{"mode_of_payment": ctx.card_mop, "amount": 0},
					{"mode_of_payment": ctx.cod_mop, "amount": 0},
				],
			}
		)
		opening_shift.insert(ignore_permissions=True)
		opening_shift.submit()

		def submit_sale(qty, rate, payments, req_id, is_credit_sale=0):
			cart = {
				"doctype": "Sales Invoice",
				"company": ctx.company,
				"pos_profile": ctx.pos_profile,
				"posa_pos_opening_shift": opening_shift.name,
				"customer": ctx.customer,
				"posting_date": today,
				"is_pos": 1,
				"items": [{"item_code": ctx.item_code, "qty": qty, "rate": rate, "price_list_rate": rate}],
				"payments": payments,
			}
			draft = update_invoice(json.dumps(cart))
			submit_data = {"client_request_id": req_id}
			if is_credit_sale:
				submit_data["is_credit_sale"] = 1
			return submit_invoice(
				json.dumps(
					{"doctype": "Sales Invoice", "name": draft["name"], "pos_profile": ctx.pos_profile}
				),
				json.dumps(submit_data),
			)

		run_id = frappe.generate_hash(length=6)
		# 1. Cash exact = 200
		submit_sale(2, 100, [{"mode_of_payment": "Cash", "amount": 200}], f"pn146_{run_id}_cash_1")
		# 2. Cash with change = 150 (tendered 200 -> change 50)
		submit_sale(1, 150, [{"mode_of_payment": "Cash", "amount": 200}], f"pn146_{run_id}_cash_change_2")
		# 3. Cash on Delivery = 360
		submit_sale(3, 120, [{"mode_of_payment": ctx.cod_mop, "amount": 360}], f"pn146_{run_id}_cod_3")
		# 4. Split Cash (200) + Card (300) = 500
		submit_sale(
			2,
			250,
			[
				{"mode_of_payment": "Cash", "amount": 200},
				{"mode_of_payment": ctx.card_mop, "amount": 300},
			],
			f"pn146_{run_id}_split_card_4",
		)
		# 5. Split Cash (100) + COD (300) = 400
		submit_sale(
			1,
			400,
			[
				{"mode_of_payment": "Cash", "amount": 100},
				{"mode_of_payment": ctx.cod_mop, "amount": 300},
			],
			f"pn146_{run_id}_split_cod_5",
		)
		# 6. Credit sale = 250
		submit_sale(1, 250, [], f"pn146_{run_id}_credit_6", is_credit_sale=1)

		closing_dict = make_closing_shift_from_opening(json.dumps(opening_shift.as_dict(), default=str))
		for pr in closing_dict["payment_reconciliation"]:
			pr["closing_amount"] = pr["expected_amount"]
		closing_name = submit_closing_shift(json.dumps(closing_dict, default=str))
		closing_doc = frappe.get_doc("POS Closing Shift", closing_name)

		# POS Closing Shift reconciliation:
		# Cash: 500 opening + 200 + (200 - 50) + 200 + 100 = 1150
		# Card: 300, COD: 360 + 300 = 660
		pr_map = {r.mode_of_payment: flt(r.expected_amount) for r in closing_doc.payment_reconciliation}
		self.assertEqual(pr_map["Cash"], 1150.0)
		self.assertEqual(pr_map[ctx.card_mop], 300.0)
		self.assertEqual(pr_map[ctx.cod_mop], 660.0)
		self.assertEqual(flt(closing_doc.grand_total), 1860.0)
		self.assertEqual(flt(closing_doc.collected_amount), 1610.0)
		self.assertEqual(flt(closing_doc.outstanding_total), 250.0)

		# 1. Sales vs Shifts Report: COD must be in non_cash, and change (50) subtracted from cash
		_, svs_data, _, _, _ = run_sales_vs_shifts(
			{"from_date": today, "to_date": today, "pos_profile": ctx.pos_profile, "shift": closing_name}
		)
		self.assertEqual(len(svs_data), 1)
		self.assertEqual(flt(svs_data[0].gross_sales), 1860.0)
		self.assertEqual(flt(svs_data[0].cash), 650.0)
		self.assertEqual(flt(svs_data[0].non_cash), 960.0)

		# 2. Payments and Cash Control Report: today's shift included when to_date == today
		_, pcc_data, _, _ = run_payments_cash_control(
			{"from_date": today, "to_date": today, "pos_profile": ctx.pos_profile}
		)
		self.assertEqual(len(pcc_data), 1)
		self.assertEqual(flt(pcc_data[0]["cash_expected"]), 1150.0)
		self.assertEqual(flt(pcc_data[0]["cash_on_delivery_expected"]), 660.0)
		self.assertEqual(flt(pcc_data[0]["_pnxt_rpt_card_expected"]), 300.0)

		# 3. Cashier Performance Report: shifts_worked counts today's shift when to_date == today
		_, cp_data, _, _ = run_cashier_performance(
			{"from_date": today, "to_date": today, "pos_profile": ctx.pos_profile}
		)
		self.assertEqual(len(cp_data), 1)
		self.assertEqual(cp_data[0].shifts_worked, 1)
		self.assertEqual(flt(cp_data[0].total_sales), 1860.0)
		self.assertEqual(flt(cp_data[0].avg_sales_per_shift), 1860.0)

		# 4. Offline Sync and System Health Report: today's synced rows included when to_date == today
		_, sync_data, _, _, _ = run_offline_sync_health(
			{"from_date": today, "to_date": today, "pos_profile": ctx.pos_profile}
		)
		self.assertEqual(len(sync_data), 6)

		# 5. None filters safety across all 4 reports
		run_sales_vs_shifts(None)
		run_payments_cash_control(None)
		run_cashier_performance(None)
		run_offline_sync_health(None)
