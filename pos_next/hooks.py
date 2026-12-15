from pos_next.utils import get_build_version

app_name = "pos_next"
app_title = "POS Next"
app_publisher = "BrainWise"
app_description = "POS built on ERPNext that brings together real-time billing, stock management, multi-user access, offline mode, and direct ERP integration. Run your store or restaurant with confidence and control, while staying 100% open source."
app_email = "support@brainwise.me"
app_license = "agpl-3.0"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "pos_next",
# 		"logo": "/assets/pos_next/logo.png",
# 		"title": "POS Next",
# 		"route": "/pos_next",
# 		"has_permission": "pos_next.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# Get unique build version for cache busting
_asset_version = get_build_version()

# include js, css files in header of desk.html
# app_include_css = f"/assets/pos_next/css/pos_next.css?v={_asset_version}"
# app_include_js = f"/assets/pos_next/js/pos_next.js?v={_asset_version}"

# include js, css files in header of web template
# web_include_css = "/assets/pos_next/css/pos_next.css"
# web_include_js = "/assets/pos_next/js/pos_next.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "pos_next/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"Customer": "public/js/customer.js",
	"User": "public/js/user.js",
	"POS Profile": "public/js/pos_profile.js",
	"Pricing Rule": "public/js/pricing_rule.js",
	"Promotional Scheme": "public/js/promotional_scheme.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "pos_next/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
jinja = {
	"methods": [
		"pos_next.pos_next.utils.pos_closing_print.get_items_sold",
	]
}

# Fixtures
# --------
fixtures = [
	{"dt": "Role", "filters": [["role_name", "in", ["POSNext Cashier", "Nexus POS Manager"]]]},
	{
		"dt": "Custom DocPerm",
		"filters": [["role", "in", ["POSNext Cashier", "Nexus POS Manager", "Customer", "POS User"]]],
	},
	{"dt": "Role Profile", "filters": [["role_profile", "in", ["POSNext Cashier"]]]},
]

# Installation
# ------------

# before_install = "pos_next.install.before_install"
after_install = "pos_next.install.after_install"
# Version gate: stops a migrate when a companion app is too old (runs on every migrate).
before_migrate = [
	"pos_next.integrations.contract_gate.before_migrate",
	# Before sync_fixtures: the Custom DocPerm fixture must not drop standard roles.
	"pos_next.install.keep_standard_permissions",
	"pos_next.install.preserve_standard_permissions",
	# Clear any queued Role Profile lock left by an earlier migrate without workers running.
	"pos_next.install.unlock_fixture_role_profiles",
]
after_migrate = "pos_next.install.after_migrate"

# Uninstallation
# ------------

before_uninstall = "pos_next.uninstall.before_uninstall"
# after_uninstall = "pos_next.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "pos_next.utils.before_app_install"
# after_app_install = "pos_next.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "pos_next.utils.before_app_uninstall"
# after_app_uninstall = "pos_next.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "pos_next.notifications.get_notification_config"

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {"Sales Invoice": "pos_next.overrides.sales_invoice.CustomSalesInvoice"}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Customer": {
		"after_insert": [
			"pos_next.api.customers.auto_assign_loyalty_program",
			"pos_next.realtime_events.emit_customer_event",
			"pos_next.api.wallet.create_wallet_on_customer_insert",
		],
		"validate": "pos_next.api.email_verification.protect_email_verification_fields",
		"on_update": [
			"pos_next.api.email_verification.reset_email_verification_on_email_change",
			"pos_next.realtime_events.emit_customer_event",
		],
		"on_trash": "pos_next.realtime_events.emit_customer_event",
	},
	"Sales Invoice": {
		"validate": [
			"pos_next.api.sales_invoice_hooks.validate",
			"pos_next.api.wallet.validate_wallet_payment",
		],
		"before_submit": [
			"pos_next.authorization.gate.enforce_document",
			"pos_next.api.sales_invoice_hooks.check_one_time_offers",
		],
		"before_cancel": "pos_next.api.sales_invoice_hooks.before_cancel",
		"on_submit": [
			"pos_next.realtime_events.emit_stock_update_event",
			"pos_next.api.wallet.process_loyalty_to_wallet",
			"pos_next.api.sales_invoice_hooks.record_one_time_offer_usage",
			"pos_next.pos_next.doctype.pos_coupon.pos_coupon.count_usage_on_submit",
		],
		"on_cancel": [
			"pos_next.realtime_events.emit_stock_update_event",
			"pos_next.api.sales_invoice_hooks.release_one_time_offer_usage",
			"pos_next.pos_next.doctype.pos_coupon.pos_coupon.release_usage_on_cancel",
		],
		"after_insert": "pos_next.realtime_events.emit_invoice_created_event",
	},
	"POS Profile": {"on_update": "pos_next.realtime_events.emit_pos_profile_updated_event"},
	"Sales Person": {
		"validate": "pos_next.pos_next.utils.sales_person_commission.validate_sales_person_commission_tables"
	},
	"Mode of Payment": {
		"after_insert": "pos_next.api.wallet.clear_wallet_payment_modes_cache",
		"on_update": "pos_next.api.wallet.clear_wallet_payment_modes_cache",
		"on_trash": "pos_next.api.wallet.clear_wallet_payment_modes_cache",
	},
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"hourly": [
		"pos_next.tasks.branding_monitor.monitor_branding_integrity",
	],
	"daily": [
		"pos_next.tasks.cleanup_expired_promotions.cleanup_expired_promotions",
		"pos_next.tasks.branding_monitor.validate_all_active_sessions",
	],
	"monthly": [
		"pos_next.tasks.branding_monitor.reset_tampering_counter",
	],
}

# Testing
# -------

# before_tests = "pos_next.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "pos_next.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "pos_next.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["pos_next.utils.before_request"]
# after_request = ["pos_next.utils.after_request"]

# Job Events
# ----------
# before_job = ["pos_next.utils.before_job"]
# after_job = ["pos_next.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# Restrict Nexus POS Manager Journal Entry desk/report access to POS expenses only.
# Broader accounting roles are left unrestricted (see get_journal_entry_permission_query_conditions).
permission_query_conditions = {
	"Journal Entry": "pos_next.api.expenses.get_journal_entry_permission_query_conditions",
}

# POS Settings rows are per POS Profile: write only on the profiles a user works in.
has_permission = {
	"POS Settings": "pos_next.pos_next.doctype.pos_settings.pos_settings.has_permission",
}

# auth_hooks = [
# 	"pos_next.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }


# Extension points consumed by POS Next, implemented by optional apps
pos_next_loyalty_provider = []
pos_next_bootstrap_settings = []
pos_next_customer_validators = []
pos_next_customer_prepare = []
pos_next_customer_after_insert = []
pos_next_customer_after_update = []
pos_next_customer_resolve_existing = []
pos_next_email_otp_providers = ["pos_next.integrations.otp_frappe_email.get_provider"]
pos_next_customer_benefit_providers = []


website_route_rules = [
	{"from_route": "/pos/<path:app_path>", "to_route": "pos"},
]

# /pos is not the Desk: expose optional-app install flags to the Vue app.
update_website_context = ["pos_next.optional_apps.update_pos_page_context"]
