"""
Installation and Migration hooks for POS Next

This module relies on Frappe's fixture system for:
- Custom fields (custom_field.json)
- Roles (role.json)
- Custom DocPerm (custom_docperm.json)
- Print formats (print_format.json)

The fixtures are defined in hooks.py and synced automatically during install/migrate.
This module handles post-fixture tasks like setting defaults and clearing cache.
"""

import json
import logging

import frappe
from frappe.permissions import setup_custom_perms

# Configure logger
logger = logging.getLogger(__name__)


def preserve_standard_permissions():
	"""Copy each fixture DocType's standard permissions into Custom DocPerm first.

	Any Custom DocPerm row for a DocType replaces all of its DocType permissions,
	and the custom_docperm fixture only carries POS Next's own roles (hooks.py
	filter). Without this, syncing it would leave e.g. Sales Invoice to the
	POSNext Cashier alone and take it from Accounts User. Runs before the fixture
	sync (after_install and before_migrate); a DocType that already has Custom
	DocPerm rows is left as the site has it.
	"""
	from frappe.permissions import setup_custom_perms

	path = frappe.get_app_path("pos_next", "fixtures", "custom_docperm.json")
	for doctype in sorted({row["parent"] for row in frappe.get_file_json(path)}):
		if frappe.db.exists("DocType", doctype):
			setup_custom_perms(doctype)


def unlock_fixture_role_profiles():
	"""Clear any queued-job lock left on Role Profile fixtures before sync_fixtures.

	``RoleProfile.on_update`` locks the document while ``update_all_users`` is
	queued in the background (except during install/test). When ``bench migrate``
	runs twice without a worker running between runs (e.g., CI or maintenance
	deployments), the second ``sync_fixtures`` would otherwise fail with
	``DocumentLockedError``.
	"""
	path = frappe.get_app_path("pos_next", "fixtures", "role_profile.json")
	try:
		rows = frappe.get_file_json(path) or []
	except FileNotFoundError:
		return
	for row in rows:
		name = row.get("name") or row.get("role_profile")
		if name and frappe.db.exists("Role Profile", name):
			doc = frappe.get_doc("Role Profile", name)
			if doc.is_locked:
				doc.unlock()


def after_install():
	"""Hook that runs after app installation"""
	try:
		log_message("POS Next: Running post-install setup", level="info")

		# Before sync_fixtures (it runs after this hook)
		keep_standard_permissions()

		# Setup default print format for POS Profiles
		setup_default_print_format()

		# Clear cache to ensure changes take effect
		frappe.clear_cache()
		frappe.db.commit()

		log_message("POS Next: Installation completed successfully", level="success")
	except Exception as e:
		frappe.db.rollback()
		frappe.log_error(title="POS Next Installation Error", message=frappe.get_traceback())
		log_message(f"POS Next: Installation error - {e!s}", level="error")
		raise


def after_migrate():
	"""Hook that runs after bench migrate"""
	try:
		# Reclaim POS Settings if ERPNext re-imported its Single on top of ours.
		# Must run in after_migrate (not as a one-shot patch) because ERPNext's
		# doctype sync runs after pos_next's and would overwrite anything we did
		# during pre/post-model-sync.
		reclaim_pos_settings_doctype(quiet=True)

		# Setup default print format
		setup_default_print_format(quiet=True)

		# Clear cache
		frappe.clear_cache()
		frappe.db.commit()

		log_message("POS Next: Migration completed successfully", level="success")
	except Exception as e:
		frappe.db.rollback()
		frappe.log_error(title="POS Next Migration Error", message=frappe.get_traceback())
		log_message(f"POS Next: Migration error - {e!s}", level="error")
		raise


def fixture_permission_rows() -> list[dict]:
	"""The rules of the Custom DocPerm fixture."""
	path = frappe.get_app_path("pos_next", "fixtures", "custom_docperm.json")
	with open(path) as fixture:
		return json.load(fixture)


def keep_standard_permissions():
	"""Copy ERPNext's own permissions into Custom DocPerm for every doctype the fixture covers.

	Frappe uses a doctype's Custom DocPerm rows instead of its standard ones, so on a site with no
	custom permissions for one of them, a fixture row (the cashier's ``select`` on Batch, say) would
	take the access away from every ERPNext role. Runs before the fixtures on install and on every
	migrate. A doctype that already has custom permissions is left alone. A fixture row takes the
	place of the standard rule of the same role and level, as Frappe allows only one of them.
	"""
	rows = fixture_permission_rows()
	for doctype in sorted({row["parent"] for row in rows}):
		if not setup_custom_perms(doctype):
			continue
		for row in rows:
			if row["parent"] == doctype:
				frappe.db.delete(
					"Custom DocPerm",
					{
						"parent": doctype,
						"role": row["role"],
						"permlevel": row["permlevel"],
						"if_owner": row["if_owner"],
					},
				)


def setup_default_print_format(quiet=False):
	"""
	Set POS Next Receipt as default print format for POS Profiles if not already set.

	Args:
		quiet (bool): If True, suppress detailed logs
	"""
	try:
		# Check if the print format exists
		if not frappe.db.exists("Print Format", "POS Next Receipt"):
			if not quiet:
				log_message(
					"POS Next Receipt print format not found, skipping default setup", level="warning"
				)
			return

		# Get all POS Profiles without a print format
		pos_profiles = frappe.get_all(
			"POS Profile", filters={"print_format": ["in", ["", None]]}, fields=["name"]
		)

		if pos_profiles:
			updated_count = 0
			for profile in pos_profiles:
				try:
					frappe.db.set_value(
						"POS Profile", profile.name, "print_format", "POS Next Receipt", update_modified=False
					)
					if not quiet:
						log_message(f"Set default print format for: {profile.name}", level="info", indent=1)
					updated_count += 1
				except Exception as e:
					log_message(f"Error updating POS Profile {profile.name}: {e!s}", level="error", indent=1)

			if updated_count > 0 and not quiet:
				log_message(
					f"Updated {updated_count} POS Profile(s) with default print format", level="success"
				)

	except Exception as e:
		log_message(f"Error setting up default print format: {e!s}", level="error")
		frappe.log_error(title="Default Print Format Setup Error", message=frappe.get_traceback())


def log_message(message, level="info", indent=0):
	"""
	Standardized logging function with consistent formatting.

	Args:
		message (str): The message to log
		level (str): Log level - info, success, warning, error
		indent (int): Indentation level (0, 1, 2, etc.)
	"""
	indent_str = "  " * indent

	prefixes = {
		"info": "[INFO]",
		"success": "[SUCCESS]",
		"warning": "[WARNING]",
		"error": "[ERROR]",
	}

	prefix = prefixes.get(level, "[INFO]")
	formatted_message = f"{indent_str}{prefix} {message}"

	# Print to console
	print(formatted_message)

	# Also log to frappe logger
	if level == "error":
		logger.error(message)
	elif level == "warning":
		logger.warning(message)
	else:
		logger.info(message)


def reclaim_pos_settings_doctype(quiet=False):
	"""Reclaim the `POS Settings` DocType from ERPNext.

	ERPNext ships a Single `POS Settings` (module Accounts) with only
	`invoice_fields` and `pos_search_fields`. POS Next ships its own
	non-Single `POS Settings` (module POS Next) with per-profile config
	and a `barcode_rules` child table. Because ERPNext is in our
	`required_apps` its doctype sync runs after ours during `bench
	migrate`, so its JSON wins on disk unless we re-install our version
	after both apps have finished syncing.

	Runs from `after_migrate`. Idempotent: if the live doctype already
	belongs to POS Next (module == 'POS Next' and not Single), exits
	without touching anything.
	"""
	if not frappe.db.exists("DocType", "POS Settings"):
		if not quiet:
			log_message("POS Settings DocType missing, skipping reclaim", level="warning")
		return

	row = frappe.db.get_value("DocType", "POS Settings", ["module", "issingle"], as_dict=True)
	if row and row.module == "POS Next" and not row.issingle:
		if not quiet:
			log_message("POS Settings already owned by POS Next, nothing to reclaim", level="info")
		return

	if not quiet:
		log_message(
			f"Reclaiming POS Settings DocType (was module={row.module if row else '?'}, "
			f"issingle={row.issingle if row else '?'})",
			level="warning",
		)

	try:
		# Commit any open transaction first — DROP TABLE is DDL and would
		# otherwise trigger ImplicitCommitError under Frappe's safety check.
		frappe.db.commit()
		frappe.db.sql("DROP TABLE IF EXISTS `tabPOS Settings`")
		frappe.db.commit()
		frappe.db.sql("DELETE FROM `tabSingles` WHERE doctype = 'POS Settings'")
		frappe.db.sql("DELETE FROM `tabDocField` WHERE parent = 'POS Settings'")
		frappe.db.sql("DELETE FROM `tabDocPerm` WHERE parent = 'POS Settings'")
		frappe.db.sql("DELETE FROM `tabDocType` WHERE name = 'POS Settings'")
		frappe.db.commit()
		log_message("Dropped legacy POS Settings meta + table", level="info", indent=1)
	except Exception:
		frappe.log_error(
			title="POS Settings Reclaim Error",
			message="Failed to drop legacy POS Settings\n\n" + frappe.get_traceback(),
		)
		raise

	try:
		frappe.reload_doc("pos_next", "doctype", "pos_settings", force=True)
		frappe.reload_doc("pos_next", "doctype", "pos_barcode_rules", force=True)
		frappe.reload_doc("pos_next", "doctype", "pos_allowed_locale", force=True)
		frappe.db.commit()
	except Exception:
		frappe.log_error(
			title="POS Settings Reclaim Error",
			message="Failed to reload pos_next doctypes\n\n" + frappe.get_traceback(),
		)
		raise

	after = frappe.db.get_value("DocType", "POS Settings", ["module", "issingle"], as_dict=True)
	if not after or after.module != "POS Next" or after.issingle:
		frappe.log_error(
			title="POS Settings Reclaim Error",
			message=(
				f"Reclaim ran but doctype still wrong: {after}. "
				"ERPNext may be re-importing POS Settings later in the migration."
			),
		)
		log_message(f"Reclaim verification FAILED — doctype is now {after}", level="error")
		return

	if not quiet:
		log_message(
			f"POS Settings reclaimed (module={after.module}, issingle={after.issingle})",
			level="success",
		)
