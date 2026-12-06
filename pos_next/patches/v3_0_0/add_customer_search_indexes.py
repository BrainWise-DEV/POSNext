# Copyright (c) 2026, BrainWise and contributors
# For license information, please see license.txt

"""Add B-tree search indexes on Customer.mobile_no and Customer.email_id.

Without these indexes, POS customer search by phone or email on large Customer
tables (millions of rows) degrades to full table / index scans. Adding them in
a single ALTER TABLE avoids scanning large tables twice, and persisting the
corresponding Property Setters ensures future bench migrations preserve them.
"""

from __future__ import annotations

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

INDEX_FIELDS = ("mobile_no", "email_id")


def execute():
	table = "tabCustomer"
	add_clauses = []
	for field in INDEX_FIELDS:
		index_name = f"{field}_index"
		if not frappe.db.has_index(table, index_name) and not frappe.db.has_index(table, field):
			add_clauses.append(f"ADD INDEX `{index_name}` (`{field}`)")

	if add_clauses:
		frappe.db.commit()
		frappe.db.sql(f"ALTER TABLE `{table}` {', '.join(add_clauses)}")

	for field in INDEX_FIELDS:
		if not frappe.db.exists(
			"Property Setter",
			{"doc_type": "Customer", "field_name": field, "property": "search_index"},
		):
			make_property_setter(
				"Customer",
				field,
				property="search_index",
				value="1",
				property_type="Check",
				for_doctype=False,
			)
