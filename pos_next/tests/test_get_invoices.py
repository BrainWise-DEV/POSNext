# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""get_invoices: the invoice history list of a POS Profile.

Data is created in setUpClass through the real checkout (update_invoice + submit_invoice), so the
rows are what the POS itself saves; the framework rolls everything back.
"""

import json

import frappe
from frappe.utils import add_days, nowdate

from pos_next.api import invoices
from pos_next.test_promotions import CUSTOMER
from pos_next.tests.invoice_fixtures import build_invoice
from pos_next.tests.test_invoice_submit_performance import _SubmitPathBase

LIST_FIELDS = {
	"name",
	"customer",
	"customer_name",
	"posting_date",
	"posting_time",
	"grand_total",
	"paid_amount",
	"outstanding_amount",
	"status",
	"docstatus",
	"is_return",
	"return_against",
	"payments",
	"items",
}


def _customer(name):
	return (
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_group": frappe.db.get_value("Customer", CUSTOMER, "customer_group"),
				"territory": frappe.db.get_value("Customer", CUSTOMER, "territory"),
				"customer_type": "Individual",
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


class _HistoryBase(_SubmitPathBase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		# A profile of this class's own: the shared test profile already holds invoices that earlier
		# suites committed, and these tests count exactly what is listed
		own = frappe.copy_doc(cls.profile)
		own.name = "_PNXT_GI_PROFILE"
		own.insert(ignore_permissions=True)
		cls.profile = own
		cls.alpha, cls.beta = _customer("_PNXT GI Alpha"), _customer("_PNXT GI Beta")
		# oldest to newest
		cls.a = cls._sale(cls.alpha, days_ago=3, lines=2)
		cls.b = cls._sale(cls.beta, days_ago=2, lines=1)
		cls.c = cls._sale(cls.alpha, days_ago=1, lines=3)
		cls.d = cls._sale(cls.beta, days_ago=0, lines=1, submit=False)  # a draft
		# rows that must never be listed for this profile
		cls.other_profile = cls._sale(cls.alpha, days_ago=0, lines=1)
		frappe.db.set_value("Sales Invoice", cls.other_profile, "pos_profile", "Some Other Profile")
		cls.not_pos = cls._sale(cls.alpha, days_ago=0, lines=1)
		frappe.db.set_value("Sales Invoice", cls.not_pos, "is_pos", 0)
		cls.cancelled = cls._sale(cls.alpha, days_ago=0, lines=1)
		frappe.db.set_value("Sales Invoice", cls.cancelled, "docstatus", 2)

	@classmethod
	def _sale(cls, customer, days_ago, lines, submit=True, time="10:00:00"):
		data = build_invoice(cls.profile, cls.items, lines)
		data.update(
			customer=customer,
			posting_date=add_days(nowdate(), -days_ago),
			posting_time=time,
			set_posting_time=1,
		)
		draft = invoices.update_invoice(json.dumps(data))
		if submit:
			key = f"pos_online_test-gi-{frappe.generate_hash(length=10)}"
			invoices.submit_invoice(
				invoice=json.dumps(draft, default=str), data=json.dumps({"client_request_id": key})
			)
		return draft["name"]

	def _list(self, **kwargs):
		return invoices.get_invoices(pos_profile=self.profile.name, **kwargs)

	def _names(self, **kwargs):
		return [row["name"] for row in self._list(**kwargs)]

	def _user(self, label, roles):
		email = f"_pnxt_gi_{label}@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": f"Test {label}",
					"send_welcome_email": 0,
					"roles": [{"role": role} for role in roles],
				}
			).insert(ignore_permissions=True)
		return email

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("get_invoices_test")  # a test that adds invoices must not change the next one

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="get_invoices_test")
		super().tearDown()


class TestWhatIsListed(_HistoryBase):
	def test_the_profiles_pos_invoices_newest_first(self):
		self.assertEqual(self._names(), [self.d, self.c, self.b, self.a])

	def test_other_profiles_non_pos_and_cancelled_invoices_are_left_out(self):
		listed = set(self._names())

		for name in (self.other_profile, self.not_pos, self.cancelled):
			self.assertNotIn(name, listed)

	def test_each_row_has_the_fields_the_screens_read(self):
		for row in self._list():
			self.assertEqual(set(row), LIST_FIELDS)

	def test_payments_and_items_come_with_each_invoice(self):
		row = next(r for r in self._list() if r["name"] == self.a)

		self.assertEqual([p["mode_of_payment"] for p in row["payments"]], ["Cash"])
		self.assertEqual(row["payments"][0]["amount"], row["paid_amount"])
		self.assertEqual(len(row["items"]), 2)
		self.assertEqual(set(row["items"][0]), {"item_code", "item_name", "qty", "rate", "amount"})

	def test_a_draft_has_no_payment_rows_of_a_sale_but_is_listed(self):
		row = next(r for r in self._list() if r["name"] == self.d)

		self.assertEqual(row["docstatus"], 0)
		self.assertEqual(len(row["items"]), 1)

	def test_an_empty_history_is_an_empty_list(self):
		self.assertEqual(invoices.get_invoices(pos_profile="No Such Profile"), [])


class TestFilters(_HistoryBase):
	def test_search_by_invoice_name(self):
		self.assertEqual(self._names(search=self.b), [self.b])

	def test_search_by_customer_name_or_id(self):
		self.assertEqual(self._names(search="GI Alpha"), [self.c, self.a])
		self.assertEqual(self._names(search=self.beta), [self.d, self.b])

	def test_a_search_with_no_match(self):
		self.assertEqual(self._names(search="no-such-thing-anywhere"), [])

	def test_from_and_to_date(self):
		self.assertEqual(self._names(from_date=add_days(nowdate(), -2)), [self.d, self.c, self.b])
		self.assertEqual(self._names(to_date=add_days(nowdate(), -2)), [self.b, self.a])
		self.assertEqual(
			self._names(from_date=add_days(nowdate(), -2), to_date=add_days(nowdate(), -1)),
			[self.c, self.b],
		)

	def test_docstatus_one_or_several(self):
		self.assertEqual(self._names(docstatus=1), [self.c, self.b, self.a])
		self.assertEqual(self._names(docstatus=[0, 1]), [self.d, self.c, self.b, self.a])
		self.assertEqual(self._names(docstatus=2), [self.cancelled])

	def test_filters_combine(self):
		self.assertEqual(
			self._names(search="GI Alpha", docstatus=1, from_date=add_days(nowdate(), -1)), [self.c]
		)


class TestPaging(_HistoryBase):
	def test_pages_follow_each_other_without_gaps_or_repeats(self):
		first = self._names(limit=2, offset=0)
		second = self._names(limit=2, offset=2)

		self.assertEqual(first + second, [self.d, self.c, self.b, self.a])

	def test_the_page_size_is_kept_between_1_and_100(self):
		self.assertEqual(len(self._names(limit=1)), 1)
		self.assertEqual(len(self._names(limit=-5)), 1)
		self.assertEqual(len(self._names(limit=100000)), 4)  # capped at 100, there are only 4

	def test_a_negative_offset_is_the_first_page(self):
		self.assertEqual(self._names(limit=2, offset=-3), [self.d, self.c])

	def test_invoices_with_the_same_date_and_time_keep_a_stable_order(self):
		first = self._sale(self.alpha, days_ago=5, lines=1, time="09:00:00")
		second = self._sale(self.alpha, days_ago=5, lines=1, time="09:00:00")

		oldest = self._names(from_date=add_days(nowdate(), -5), to_date=add_days(nowdate(), -5))

		self.assertEqual(oldest, sorted([first, second], reverse=True))
		# and a page boundary between them neither loses nor repeats one
		window = self._names(from_date=add_days(nowdate(), -5), to_date=add_days(nowdate(), -5), limit=1)
		window += self._names(
			from_date=add_days(nowdate(), -5), to_date=add_days(nowdate(), -5), limit=1, offset=1
		)
		self.assertEqual(window, oldest)


class TestQueries(_HistoryBase):
	def _statements(self, action):
		seen = []
		real = frappe.db.sql

		def sql(query, *args, **kwargs):
			seen.append(" ".join(str(query).split()))
			return real(query, *args, **kwargs)

		from unittest.mock import patch

		with patch.object(frappe.db, "sql", sql):
			action()
		return seen

	def test_items_and_payments_are_read_in_one_query_each_however_many_invoices(self):
		seen = self._statements(lambda: self._list())

		self.assertEqual(
			len([s for s in seen if "`tabSales Invoice Item`" in s and "select" in s.lower()]), 1
		)
		self.assertEqual(
			len([s for s in seen if "`tabSales Invoice Payment`" in s and "select" in s.lower()]), 1
		)

	def test_the_number_of_queries_does_not_grow_with_the_page(self):
		one = len(self._statements(lambda: self._list(limit=1)))
		four = len(self._statements(lambda: self._list(limit=4)))

		self.assertEqual(one, four)


class TestWhoMayList(_HistoryBase):
	"""Frappe's own Sales Invoice permissions decide; the project's cashier role carries read."""

	def test_a_cashier_lists_the_history(self):
		cashier = self._user("cashier", ["POS User", "POSNext Cashier"])
		frappe.set_user(cashier)

		self.assertEqual(self._names(), [self.d, self.c, self.b, self.a])

	def test_a_user_without_sales_invoice_read_is_refused_even_when_assigned_to_the_profile(self):
		pos_user = self._user("pos_user_only", ["POS User"])
		frappe.get_doc(
			{
				"doctype": "POS Profile User",
				"parent": self.profile.name,
				"parenttype": "POS Profile",
				"parentfield": "applicable_for_users",
				"user": pos_user,
			}
		).db_insert()
		frappe.set_user(pos_user)

		with self.assertRaises(frappe.PermissionError):
			self._list()

	def test_the_pos_manager_role_alone_has_no_invoice_access(self):
		manager = self._user("manager_only", ["Nexus POS Manager"])
		frappe.set_user(manager)

		with self.assertRaises(frappe.PermissionError):
			self._list()


class TestEndpoint(_HistoryBase):
	def test_frappe_checks_the_argument_types(self):
		self.assertEqual(
			sorted(frappe.allowed_http_methods_for_whitelisted_func[invoices.get_invoices]), ["GET", "POST"]
		)
		with self.assertRaises(frappe.exceptions.FrappeTypeError):
			frappe.call(invoices.get_invoices, pos_profile=self.profile.name, limit="many")
		self.assertEqual(
			[r["name"] for r in frappe.call(invoices.get_invoices, pos_profile=self.profile.name, limit=1)],
			[self.d],
		)

	def test_the_arguments_no_caller_sends_are_gone(self):
		import inspect

		parameters = set(inspect.signature(invoices.get_invoices).parameters)

		self.assertEqual(
			parameters, {"pos_profile", "search", "limit", "offset", "from_date", "to_date", "docstatus"}
		)
