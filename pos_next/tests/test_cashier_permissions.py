# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""What a cashier set up with the POSNext Cashier role profile can do.

ERPNext's ``get_batch_qty`` asks for ``select`` on Batch, and the sales person picker reads Sales
Person. The POSNext Cashier role gets both from the Custom DocPerm fixture, and the POS User and
Customer roles get their own rows there too. ``pos_next.install.keep_standard_permissions`` runs
before the fixtures so that ERPNext's own roles keep their access to those doctypes. The cashier
here is set up through the POSNext Cashier role profile (also a fixture: POSNext Cashier, POS User
and Customer); the role-only tests show each role's rows work without the others.
"""

import json

import frappe
from frappe.client import get_list
from frappe.permissions import get_role_permissions

from pos_next.api import items as items_api
from pos_next.api import pos_profile as profile_api
from pos_next.install import fixture_permission_rows, keep_standard_permissions
from pos_next.tests.test_submit_permissions import _UsersBase

CASHIER = "POSNext Cashier"
RIGHTS = (
	"select",
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"report",
	"import",
	"export",
	"print",
	"email",
	"share",
)
# What the POSNext Cashier role has, doctype by doctype: the table the project's roles are kept to.
# Not in it, but the POS needs them: select on Batch (ERPNext's get_batch_qty asks for it), select +
# read on Serial No (the serial picker) and on the governorates and districts of the new-customer dialog.
CASHIER_RIGHTS = {
	"POS Closing Entry": "read write create submit cancel amend report export print",
	"Sales Invoice": "read write create submit cancel amend report export print",
	"Territory": "read export",
	"POS Opening Entry": "read write create amend export",
	"POS Profile": "read export",
	"Payment Entry": "read write create submit export",
	"Customer": "select read write create report export print",
	"Bin": "select read report",
	"Item": "select read report",
	"Warehouse": "select read report",
	"Bank Deposits": "read write create submit cancel amend report export print",
	"Account": "select read export",
	"Promotional Scheme": "read export",
	"Serial and Batch Bundle": "read write create delete submit cancel export",
	"Selling Settings": "select read export",
	"Sales Person": "select read export",
	"Offline Invoice Sync": "read write create",
	"POS Opening Shift": "read write create submit cancel amend report export print",
	"One Time Customer Offer Usage": "select read report",
	"POS Closing Shift": "read write create submit cancel amend report export print",
	"Offline Expense Sync": "read write create",
	"POS Settings": "read write export",
	"Batch": "select",
	"Serial No": "select read",
	"POS Governorate": "select read",
	"POS District": "select read",
}
# What the fixtures give the POS User role, doctype by doctype
POS_USER_RIGHTS = {
	"Sales Invoice Item": {"read", "report", "export"},
	"Stock Entry": {"select", "read", "write", "create", "submit", "cancel", "amend", "report"},
	"Stock Entry Type": {"select", "read"},
	"Stock Settings": {"select", "read"},
	"Serial and Batch Bundle": {"select", "read", "write", "create", "submit", "cancel", "amend"},
	"Sales Person": {"select", "read", "export"},
}
PROFILE_ROLES = {CASHIER, "POS User", "Customer"}
BATCH_ITEM = "_PNXT_TEST_BATCH_ITEM"
BATCH_QTY = 10
SALES_PERSON = "_PNXT_TEST_SALES_PERSON"
GOVERNORATE = "_PNXT Test Governorate"
DISTRICT = "_PNXT Test District"
CASHIER_EMAIL = "_pnxt_cashier_profile@example.com"


class TestCashierPermissions(_UsersBase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._create_batch_item()
		cls._create_sales_person()

	@classmethod
	def _create_batch_item(cls):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": BATCH_ITEM,
				"item_name": BATCH_ITEM,
				"item_group": "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"is_sales_item": 1,
				"has_batch_no": 1,
				"create_new_batch": 1,
				"valuation_rate": 5,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": cls.profile.company,
				"items": [
					{
						"item_code": BATCH_ITEM,
						"qty": BATCH_QTY,
						"basic_rate": 5,
						"t_warehouse": cls.profile.warehouse,
					}
				],
			}
		).submit()
		cls.batch_no = frappe.db.get_value("Batch", {"item": BATCH_ITEM})

	@classmethod
	def _create_sales_person(cls):
		values = {
			"doctype": "Sales Person",
			"sales_person_name": SALES_PERSON,
			"parent_sales_person": "Sales Team",
			"enabled": 1,
			"is_group": 0,
		}
		if frappe.db.has_column("Sales Person", "company"):
			values["company"] = cls.profile.company
		frappe.get_doc(values).insert(ignore_permissions=True)

	def _cashier_only(self):
		# A cashier as a site sets one up: the POSNext Cashier role profile and nothing else,
		# working under a POS Profile that lists them
		for doctype, name in (
			("Role Profile", CASHIER),
			("Custom DocPerm", "batch_perm_posnext"),
			("Custom DocPerm", "sales_person_perm_posnext"),
		):
			self.assertTrue(frappe.db.exists(doctype, name), f"run migrate: {doctype} {name} is a fixture")

		if not frappe.db.exists("User", CASHIER_EMAIL):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": CASHIER_EMAIL,
					"first_name": "Test cashier profile",
					"send_welcome_email": 0,
					"role_profile_name": CASHIER,
				}
			).insert(ignore_permissions=True)
		self.assertEqual(
			set(frappe.get_all("Has Role", {"parent": CASHIER_EMAIL}, pluck="role")), PROFILE_ROLES
		)
		self._list_on_profile(CASHIER_EMAIL)
		return CASHIER_EMAIL

	def _cashier_role_only(self):
		# No role profile: the POSNext Cashier role alone, so only its own permissions count
		self.assertTrue(frappe.db.exists("Custom DocPerm", "batch_perm_posnext"), "run migrate")
		self.assertTrue(frappe.db.exists("Custom DocPerm", "sales_person_perm_posnext"), "run migrate")
		email = self._user("cashier_role_only", [CASHIER])
		self.assertEqual(frappe.get_all("Has Role", {"parent": email}, pluck="role"), [CASHIER])
		self._list_on_profile(email)
		return email

	def _list_on_profile(self, email):
		if not frappe.db.exists("POS Profile User", {"parent": self.profile.name, "user": email}):
			frappe.get_doc(
				{
					"doctype": "POS Profile User",
					"parent": self.profile.name,
					"parenttype": "POS Profile",
					"parentfield": "applicable_for_users",
					"user": email,
				}
			).insert(ignore_permissions=True)

	# -- Batch ------------------------------------------------------------

	def test_item_details_list_the_batches_for_a_cashier(self):
		frappe.set_user(self._cashier_only())

		details = items_api.get_item_details(item_code=BATCH_ITEM, pos_profile=self.profile.name)

		self.assertEqual(
			[(row["batch_no"], row["batch_qty"]) for row in details["batch_no_data"]],
			[(self.batch_no, BATCH_QTY)],
		)

	def test_the_offline_batch_cache_loads_for_a_cashier(self):
		frappe.set_user(self._cashier_only())

		data = items_api.get_batch_serial_data_for_items(
			item_codes=json.dumps([BATCH_ITEM]), warehouse=self.profile.warehouse
		)

		self.assertEqual(
			[(row["batch_no"], row["batch_qty"]) for row in data[BATCH_ITEM]["batch_no_data"]],
			[(self.batch_no, BATCH_QTY)],
		)

	def test_the_cashier_role_alone_reads_the_batches_of_an_item(self):
		frappe.set_user(self._cashier_role_only())

		details = items_api.get_item_details(item_code=BATCH_ITEM, pos_profile=self.profile.name)

		self.assertEqual([row["batch_no"] for row in details["batch_no_data"]], [self.batch_no])

	def test_the_serial_number_picker_loads_for_a_cashier(self):
		frappe.set_user(self._cashier_role_only())

		serials = get_list(
			"Serial No",
			filters={"item_code": BATCH_ITEM, "warehouse": self.profile.warehouse, "status": "Active"},
			fields=["name as serial_no", "warehouse"],
			limit_page_length=500,
		)

		self.assertEqual(serials, [])  # permitted: the item has no serials, and no error is raised

	# -- Sales Person -----------------------------------------------------

	def test_the_sales_person_picker_loads_for_a_cashier(self):
		frappe.set_user(self._cashier_only())

		sales_persons = profile_api.get_sales_persons(pos_profile=self.profile.name)

		self.assertIn(SALES_PERSON, [row["name"] for row in sales_persons])

	def test_the_cashier_role_alone_loads_the_sales_person_picker(self):
		frappe.set_user(self._cashier_role_only())

		sales_persons = profile_api.get_sales_persons(pos_profile=self.profile.name)

		self.assertIn(SALES_PERSON, [row["name"] for row in sales_persons])

	def test_a_cashier_cannot_change_a_sales_person(self):
		frappe.set_user(self._cashier_only())

		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Sales Person", SALES_PERSON).check_permission("write")

	# -- Territory (Customer role) ------------------------------------------

	def test_the_customer_role_gets_select_read_report_and_export_on_territory(self):
		self.assertTrue(frappe.db.exists("Custom DocPerm", "territory_customer_perm_posnext"), "run migrate")
		email = self._user("customer_role_only", ["Customer"])

		for ptype in ("select", "read", "report", "export"):
			self.assertTrue(frappe.has_permission("Territory", ptype, user=email), ptype)
		for ptype in ("write", "create", "delete"):
			self.assertFalse(frappe.has_permission("Territory", ptype, user=email), ptype)

	# -- New customer dialog ----------------------------------------------

	def test_the_new_customer_dialog_lists_governorates_and_districts_for_a_cashier(self):
		governorate = frappe.get_doc({"doctype": "POS Governorate", "governorate": GOVERNORATE}).insert()
		district = frappe.get_doc(
			{"doctype": "POS District", "governorate": governorate.name, "district": DISTRICT}
		).insert()
		frappe.set_user(self._user("cashier_geo", [CASHIER]))

		governorates = get_list("POS Governorate", fields=["name"], limit_page_length=500)
		districts = get_list(
			"POS District",
			fields=["name", "district"],
			filters={"governorate": governorate.name},
			limit_page_length=0,
		)

		self.assertIn(governorate.name, [row["name"] for row in governorates])
		self.assertEqual([row["name"] for row in districts], [district.name])

	# -- The cashier's rights, doctype by doctype ---------------------------

	def test_the_cashier_role_has_exactly_the_rights_of_the_table(self):
		email = self._user("cashier_table", [CASHIER])

		for doctype, granted in CASHIER_RIGHTS.items():
			rights = get_role_permissions(frappe.get_meta(doctype), user=email)
			self.assertEqual({ptype for ptype in RIGHTS if rights.get(ptype)}, set(granted.split()), doctype)

	# -- POS User ---------------------------------------------------------

	def test_the_pos_user_role_gets_the_rights_the_fixtures_give_it(self):
		email = self._user("pos_user_role_only", ["POS User"])

		for doctype, granted in POS_USER_RIGHTS.items():
			rows = frappe.get_all(
				"Custom DocPerm",
				filters={"parent": doctype, "role": "POS User"},
				fields=list(RIGHTS),
				limit=0,
			)
			self.assertEqual(len(rows), 1, doctype)
			self.assertEqual({ptype for ptype in RIGHTS if rows[0].get(ptype)}, granted, doctype)

			# Frappe reads no custom permissions for a child table: it follows its parent
			meta = frappe.get_meta(doctype)
			if not meta.istable:
				rights = get_role_permissions(meta, user=email)
				self.assertEqual({ptype for ptype in RIGHTS if rights.get(ptype)}, granted, doctype)

	# -- ERPNext's own roles ----------------------------------------------

	def test_erpnext_roles_keep_their_access_where_a_site_has_no_custom_rules(self):
		rows = fixture_permission_rows()
		doctypes = sorted({row["parent"] for row in rows})

		def key(perm):
			return (perm["role"], perm["permlevel"], perm["if_owner"])

		frappe.db.savepoint("keep_permissions")
		try:
			frappe.db.delete("Custom DocPerm", {"parent": ["in", doctypes]})

			keep_standard_permissions()
			keep_standard_permissions()  # a second run changes nothing

			for doctype in doctypes:
				fields = ["role", "permlevel", "if_owner"]
				standard = {key(p) for p in frappe.get_all("DocPerm", {"parent": doctype}, fields)}
				replaced = {key(row) for row in rows if row["parent"] == doctype}
				copied = {key(p) for p in frappe.get_all("Custom DocPerm", {"parent": doctype}, fields)}
				# every standard rule is kept, except where a fixture row takes its place
				self.assertEqual(copied, standard - replaced, doctype)
		finally:
			frappe.db.rollback(save_point="keep_permissions")
			for doctype in doctypes:
				frappe.clear_cache(doctype=doctype)
