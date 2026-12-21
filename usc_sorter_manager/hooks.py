app_name = "usc_sorter_manager"
app_title = "USC Sorter Manager"
app_publisher = "deveaston06"
app_description = "Hosts API that synchronize ERPNext project tasks, user session, stock with USC Sorter Container association as well as registration of USC Sorter devices. Works with ERPNext mariadb to create tables for functionality"
app_email = "deveaston06@gmail.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "usc_sorter_manager",
		"logo": "/assets/usc_sorter_manager/usc-logo.png",
		"title": "USC Sorter Manager",
		"route": "/desk/usc-dashboard",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/usc_sorter_manager/css/usc_sorter_manager.css"
app_include_js = [
	"/assets/usc_sorter_manager/js/usc_sorter_host.js",
	"/assets/usc_sorter_manager/js/usc_sorter_host_list.js",
	"/assets/usc_sorter_manager/js/usc_sorter_container_list.js",
	"/assets/usc_sorter_manager/js/usc_sorter_settings.js",
	"/assets/usc_sorter_manager/js/item_list.js",
	"/assets/usc_sorter_manager/js/stock_entry.js",
]

# include js, css files in header of web template
# web_include_css = "/assets/usc_sorter_manager/css/usc_sorter_manager.css"
# web_include_js = "/assets/usc_sorter_manager/js/usc_sorter_manager.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "usc_sorter_manager/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
	"USC Sorter Settings": "public/js/usc_sorter_settings.js",
	"USC Sorter Host": "/public/js/usc_sorter_host.js",
	"USC Sorter Container": "/public/js/usc_sorter_container_list.js",
	"Item": "/public/js/item_list.js",
	"Stock Entry": "/public/js/stock_entry.js",
}
doctype_list_js = {
	"Item" : "public/js/item_list.js",
	"USC Sorter Host": "/public/js/usc_sorter_host_list.js",
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "usc_sorter_manager/public/icons.svg"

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

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "usc_sorter_manager.utils.jinja_methods",
# 	"filters": "usc_sorter_manager.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "usc_sorter_manager.setup.before_install"
after_install = "usc_sorter_manager.setup.after_install"

# Uninstallation
# ------------

before_uninstall = "usc_sorter_manager.setup.before_uninstall"
# after_uninstall = "usc_sorter_manager.setup.after_uninstall"

# Migrate
# ------------

after_migrate = "usc_sorter_manager.setup.after_migrate"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "usc_sorter_manager.utils.before_app_install"
# after_app_install = "usc_sorter_manager.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "usc_sorter_manager.utils.before_app_uninstall"
# after_app_uninstall = "usc_sorter_manager.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "usc_sorter_manager.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "usc_sorter_manager.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["usc_sorter_manager.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"USC Sorter Host": {
		"on_update": "usc_sorter_manager.api.sync_host_warehouse_to_workstation_and_container",
	},
	"USC Container": {
		"on_update": "usc_sorter_manager.api.sync_container_association_on_update",
	},
	"Item": {
		"on_update": "usc_sorter_manager.api.sync_item_association_on_update",
		"after_rename": "usc_sorter_manager.api.sync_item_association_on_rename",
	},
}

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"usc_sorter_manager.tasks.all"
# 	],
# 	"daily": [
# 		"usc_sorter_manager.tasks.daily"
# 	],
# 	"hourly": [
# 		"usc_sorter_manager.tasks.hourly"
# 	],
# 	"weekly": [
# 		"usc_sorter_manager.tasks.weekly"
# 	],
# 	"monthly": [
# 		"usc_sorter_manager.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "usc_sorter_manager.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "usc_sorter_manager.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "usc_sorter_manager.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "usc_sorter_manager.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["usc_sorter_manager.utils.before_request"]
# after_request = ["usc_sorter_manager.utils.after_request"]

# Job Events
# ----------
# before_job = ["usc_sorter_manager.utils.before_job"]
# after_job = ["usc_sorter_manager.utils.after_job"]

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

# auth_hooks = [
# 	"usc_sorter_manager.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
