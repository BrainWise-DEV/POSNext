# Copyright (c) 2025, Youssef Restom and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from pos_next.api.security import ensure_desk_user, ensure_pos_user, is_pos_supervisor


class POSSettings(Document):
	def onload(self):
		from pos_next.integrations.otp import can_manage_verification

		# The form lists providers (with admin-only health text) only for these users.
		self.set_onload("can_manage_verification", can_manage_verification())

	def validate(self):
		"""Validate POS Settings"""
		# Guard against None values and validate discount percentage
		max_discount = flt(self.max_discount_allowed)
		if max_discount < 0 or max_discount > 100:
			frappe.throw("Max Discount Allowed must be between 0 and 100")

		# Guard against None values and validate search limit
		if self.use_limit_search:
			search_limit = cint(self.search_limit)
			if search_limit <= 0:
				frappe.throw("Search Limit must be greater than 0")

		# Validate use_exact_amount cannot be enabled with credit sale or partial payment
		if cint(self.use_exact_amount):
			if cint(self.allow_credit_sale):
				frappe.throw(
					"'Use Exact Amount for Non-Cash' cannot be enabled together with 'Allow Credit Sale'. "
					"Please disable Credit Sale first."
				)
			if cint(self.allow_partial_payment):
				frappe.throw(
					"'Use Exact Amount for Non-Cash' cannot be enabled together with 'Allow Partial Payment'. "
					"Please disable Partial Payment first."
				)

		self.validate_verification_provider()

		# 0 would read as "never expire" or "never apply offline": neither is what the POS
		# does, so at least an hour (None before the column is migrated: nothing to check)
		hours = self.get("offline_offer_validity_hours")
		if hours is not None and cint(hours) < 1:
			frappe.throw(_("Offline Offer Validity must be at least 1 hour"))

	def validate_verification_provider(self):
		"""A set provider must be registered; blank means the built-in frappe_email."""
		if not self.verification_provider:
			return
		from pos_next.integrations.otp import get_providers

		if self.verification_provider not in get_providers():
			frappe.throw(
				_("Unknown verification provider: {0}").format(self.verification_provider),
				title=_("Invalid Verification Provider"),
			)

	def on_update(self):
		"""Sync allow_negative_stock with Stock Settings"""
		self.sync_negative_stock_setting()

	def sync_negative_stock_setting(self):
		"""
		Synchronize allow_negative_stock with Stock Settings.

		When enabled in POS Settings, it enables the global Stock Settings.
		When disabled, it only disables global Stock Settings if no other
		POS Settings have it enabled.

		Note: Runs in the same transaction as the save, no manual commits.
		"""
		current_stock_setting = cint(
			frappe.db.get_single_value("Stock Settings", "allow_negative_stock") or 0
		)

		if cint(self.allow_negative_stock):
			# Enable Stock Settings if not already enabled
			if not current_stock_setting:
				frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1, update_modified=False)
				frappe.msgprint(
					"Stock Settings 'Allow Negative Stock' has been automatically enabled.",
					indicator="green",
					alert=True,
				)
		else:
			# Only disable if no other enabled POS Settings have it enabled
			if current_stock_setting:
				# Use count for better performance and clarity
				other_enabled_count = frappe.db.count(
					"POS Settings",
					{
						"allow_negative_stock": 1,
						"enabled": 1,  # Only check enabled POS Settings
						"name": ["!=", self.name],
					},
				)

				if other_enabled_count == 0:
					frappe.db.set_single_value(
						"Stock Settings", "allow_negative_stock", 0, update_modified=False
					)
					frappe.msgprint(
						"Stock Settings 'Allow Negative Stock' has been automatically disabled.",
						indicator="orange",
						alert=True,
					)


_PROTECTED_KEYS = frozenset(
	{"name", "doctype", "modified", "modified_by", "owner", "creation", "docstatus", "idx", "pos_profile"}
)


def has_permission(doc, ptype=None, user=None, debug=False) -> bool:
	"""``has_permission`` hook: write only on rows of profiles the user works in.

	Users who can write POS Profile, verification admins (permlevel-1 write,
	who already manage every profile's settings) and Administrator are not
	restricted. Other permission types are left to the role permissions.
	"""
	from pos_next.integrations.otp import can_manage_verification

	user = user or frappe.session.user
	if ptype not in ("write", "submit", "cancel", "delete") or user == "Administrator":
		return True
	if frappe.has_permission("POS Profile", "write", user=user) or can_manage_verification(user):
		return True
	if not doc:
		return False
	if isinstance(doc, str):
		doc = frappe.get_doc("POS Settings", doc)
	# The in-memory doc may carry a new pos_profile (e.g. set_value moving the row
	# to the user's profile): the user must work in the stored profile too.
	profiles = {doc.get("pos_profile")}
	if not doc.is_new():
		profiles.add(frappe.db.get_value("POS Settings", doc.name, "pos_profile"))
	return all(
		profile and frappe.db.exists("POS Profile User", {"parent": profile, "user": user})
		for profile in profiles
	)


@frappe.whitelist()
def get_pos_settings(pos_profile: str | None = None) -> dict | None:
	"""
	Get POS Settings for a specific POS Profile.

	Also injects the current global Stock Settings value to show the actual
	source of truth, preventing confusion when the checkbox appears enabled
	but the global setting was changed elsewhere.
	"""
	ensure_desk_user()
	if not pos_profile:
		return None

	ensure_pos_user(pos_profile)

	from pos_next.api.constants import merge_pos_settings

	row = frappe.db.get_value("POS Settings", {"pos_profile": pos_profile}, "*", as_dict=True)

	# If no settings exist, create default settings
	if not row:
		row = create_default_settings(pos_profile)

	# Runtime flags (magento_loyalty_available) are not columns
	settings = merge_pos_settings(row)

	# Inject the current global Stock Settings value for transparency
	# This helps UI reflect the actual state even if multiple POS Settings exist
	settings["_global_allow_negative_stock"] = cint(
		frappe.db.get_single_value("Stock Settings", "allow_negative_stock") or 0
	)

	from pos_next.integrations.registry import extend_bootstrap_settings

	extend_bootstrap_settings(settings, pos_profile)

	return settings


def create_default_settings(pos_profile):
	"""Create default POS Settings for a POS Profile"""
	doc = frappe.new_doc("POS Settings")
	doc.pos_profile = pos_profile
	doc.enabled = 1
	doc.insert()

	return doc.as_dict()


@frappe.whitelist()
def update_pos_settings(pos_profile: str, settings: str | dict) -> dict:
	"""Update POS Settings for a POS Profile.

	Needs write on the row, and (unless the user is a supervisor or manages
	verification) to be a user of that POS Profile. Fields above permlevel 0
	(Customer Verification) are reset by ``Document.save`` for users without
	write at that level.
	"""
	ensure_desk_user()
	import json

	from frappe import _

	from pos_next.integrations.otp import can_manage_verification

	if isinstance(settings, str):
		settings = json.loads(settings)
	if not isinstance(settings, dict):
		frappe.throw(_("Invalid settings"))
	# Identity and audit fields are never taken from the client.
	settings = {k: v for k, v in settings.items() if k not in _PROTECTED_KEYS}
	if not pos_profile:
		frappe.throw(_("POS Profile is required."), frappe.PermissionError)

	# Only supervisors or users with POS Settings write permission may update settings
	if not is_pos_supervisor() and not frappe.has_permission("POS Settings", "write"):
		frappe.throw(_("You don't have permission to update POS Settings"), frappe.PermissionError)

	if not is_pos_supervisor() and not can_manage_verification():
		is_profile_user = frappe.db.exists(
			"POS Profile User", {"parent": pos_profile, "user": frappe.session.user}
		)
		if not is_profile_user:
			frappe.throw(_("You don't have permission to update this POS Profile"), frappe.PermissionError)

	# Check if settings exist
	existing = frappe.db.exists("POS Settings", {"pos_profile": pos_profile})

	if existing:
		doc = frappe.get_doc("POS Settings", existing)
		if not doc.has_permission("write"):
			frappe.throw(_("You don't have permission to update these POS Settings"), frappe.PermissionError)
		doc.update(settings)
		# A payload cannot move the row to another profile.
		doc.pos_profile = pos_profile
		doc.save()
	else:
		doc = frappe.new_doc("POS Settings")
		doc.update(settings)
		doc.pos_profile = pos_profile
		doc.insert()

	return doc.as_dict()
