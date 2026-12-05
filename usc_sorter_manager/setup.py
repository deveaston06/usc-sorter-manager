# apps/usc_sorter_manager/usc_sorter_manager/setup.py
import json

import frappe

from usc_sorter_manager.doctype_defs import DOCTYPES, MODULE

WORKSPACE = "USC Sorter Manager"
WORKSPACE_ICON = "boxes"  # change to e.g. "tool" if you prefer another look
HOST_WORKSTATION_TYPE = "USC Sorter Host"


# ---------------------------------------------------------------------------
# Hooks
# ---------------------------------------------------------------------------
def after_install():
	run_all()
	frappe.db.commit()


def after_migrate():
	# Every step below is idempotent, so running on each migrate is safe.
	run_all()


def before_uninstall():
	"""Removes what setup created. Deleting the doctypes deletes their data."""
	if frappe.db.exists("Workspace Sidebar", MODULE):
		frappe.delete_doc("Workspace Sidebar", MODULE, ignore_permissions=True, force=True)
	if frappe.db.exists("Workspace", WORKSPACE):
		frappe.delete_doc("Workspace", WORKSPACE, ignore_permissions=True, force=True)
	if frappe.db.exists("Page", "usc-dashboard"):
		frappe.delete_doc("Page", "usc-dashboard", ignore_permissions=True, force=True)
	for name in ("USC Container", "USC Sorter Host"):  # container first, it links to host
		if frappe.db.exists("DocType", name):
			frappe.delete_doc("DocType", name, ignore_permissions=True, force=True)
	if frappe.db.exists("Module Def", MODULE):
		frappe.delete_doc("Module Def", MODULE, ignore_permissions=True, force=True)


def run_all():
	"""Single entry point, also called by the dashboard's 'Run Setup' button."""
	fix_module_def_app()
	create_wip_stage_attribute()
	create_workstation_type()
	create_doctypes()
	create_workspace()
	create_workspace_sidebar()
	frappe.clear_cache()


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------
def create_wip_stage_attribute():
	"""Creates or corrects the numeric 'Work In Progress Stage' Item Attribute (1 to 99)."""
	name = "Work In Progress Stage"
	values = {"numeric_values": 1, "from_range": 1.0, "to_range": 99.0, "increment": 1.0}
	if frappe.db.exists("Item Attribute", name):
		attribute = frappe.get_doc("Item Attribute", name)
		attribute.update(values)
		attribute.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": "Item Attribute", "attribute_name": name, **values}).insert(
			ignore_permissions=True
		)


def create_workstation_type():
	"""Creates the 'USC Sorter Host' Workstation Type. Each host device is a Workstation of this type."""
	if frappe.db.exists("Workstation Type", HOST_WORKSTATION_TYPE):
		return
	doc = frappe.new_doc("Workstation Type")
	doc.name = HOST_WORKSTATION_TYPE  # used when the doctype is named by prompt
	if frappe.get_meta("Workstation Type").has_field("workstation_type"):
		doc.workstation_type = HOST_WORKSTATION_TYPE
	doc.insert(ignore_permissions=True)


def create_doctypes():
	"""Creates the custom DocTypes, or adds fields that are missing from existing ones."""
	for spec in DOCTYPES:
		name = spec["name"]
		if not frappe.db.exists("DocType", name):
			frappe.get_doc({"doctype": "DocType", **spec}).insert(ignore_permissions=True)
			continue

		doc = frappe.get_doc("DocType", name)
		if not doc.custom:
			continue  # never modify a standard doctype
		existing = {f.fieldname for f in doc.fields}
		missing = [f for f in spec["fields"] if f["fieldname"] not in existing]
		for field in missing:
			doc.append("fields", field)
		if missing:
			doc.save(ignore_permissions=True)


def create_workspace():
	"""Creates a public Workspace. On Frappe v16 the desktop screen shows an icon per public workspace."""
	if frappe.db.exists("Workspace", WORKSPACE):
		return
	try:
		shortcuts = [
			{"label": "USC Dashboard", "type": "Page", "link_to": "usc-dashboard", "color": "Blue"},
			{"label": "LED RPC Testing", "type": "Page", "link_to": "led-rpc-test", "color": "Blue"},
			{"label": "USC Device Claim", "type": "Page", "link_to": "device-claim", "color": "Blue"},
			{
				"label": "USC Sorter Hosts",
				"type": "DocType",
				"link_to": "USC Sorter Host",
				"doc_view": "List",
				"color": "Grey",
			},
			{
				"label": "USC Containers",
				"type": "DocType",
				"link_to": "USC Container",
				"doc_view": "List",
				"color": "Grey",
			},
		]
		content = [
			{
				"id": "usc_header",
				"type": "header",
				"data": {"text": '<span class="h4"><b>USC Sorter Manager</b></span>', "col": 12},
			}
		]
		for i, shortcut in enumerate(shortcuts):
			content.append(
				{
					"id": f"usc_sc_{i}",
					"type": "shortcut",
					"data": {"shortcut_name": shortcut["label"], "col": 4},
				}
			)

		frappe.get_doc(
			{
				"doctype": "Workspace",
				"name": WORKSPACE,
				"label": WORKSPACE,
				"title": WORKSPACE,
				"module": MODULE,
				"app": "erpnext",
				"public": 1,
				"is_hidden": 0,
				"icon": WORKSPACE_ICON,
				"content": json.dumps(content),
				"shortcuts": shortcuts,
			}
		).insert(ignore_permissions=True)
	except Exception:
		# The icon is cosmetic, so never let it break install or migrate.
		frappe.log_error(title="USC workspace creation failed", message=frappe.get_traceback())


def create_workspace_sidebar():
	if frappe.db.exists("Workspace Sidebar", MODULE):
		return
	frappe.get_doc(
		{
			"doctype": "Workspace Sidebar",
			"title": MODULE,
			"module": MODULE,
			"public": 1,
			"items": [
				{"type": "Link", "label": "USC Dashboard", "link_type": "Page", "link_to": "usc-dashboard"},
                {"label": "LED RPC Testing", "type": "Page", "link_to": "led-rpc-test", "color": "Blue"},
                {"label": "USC Device Claim", "type": "Page", "link_to": "device-claim", "color": "Blue"},
				{
					"type": "Link",
					"label": "USC Sorter Hosts",
					"link_type": "DocType",
					"link_to": "USC Sorter Host",
				},
				{
					"type": "Link",
					"label": "USC Containers",
					"link_type": "DocType",
					"link_to": "USC Container",
				},
			],
		}
	).insert(ignore_permissions=True)


def fix_module_def_app():
	if frappe.db.exists("Module Def", MODULE):
		frappe.db.set_value("Module Def", MODULE, "app_name", "erpnext")
