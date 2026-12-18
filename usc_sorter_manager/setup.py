# apps/usc_sorter_manager/usc_sorter_manager/setup.py
import json
import time

import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.utils import get_url
from frappe.utils.password import get_decrypted_password

from usc_sorter_manager.doctype_defs import DOCTYPES, MODULE, NAV_ITEMS, PAGES

WORKSPACE = "USC Sorter Manager"
WORKSPACE_ICON = "boxes"  # change to e.g. "tool" if you prefer another look
HOST_WORKSTATION_TYPE = "USC Sorter Host"
INGEST_USER_EMAIL = "tb-ingest@sorter.local"
INGEST_ROLE_NAME = "USC Sorter Ingest"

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
	cleanup_tb_ingest_user()

	if frappe.db.exists("DocType", "Sidebar") and frappe.db.exists("Sidebar", MODULE):
		frappe.delete_doc("Sidebar", MODULE, ignore_permissions=True, force=True)

	if frappe.db.exists("Workspace", WORKSPACE):
		frappe.delete_doc("Workspace", WORKSPACE, ignore_permissions=True, force=True)

	# Only attempt manual Page deletion in developer_mode; Frappe handles app pages on uninstall.
	if frappe.utils.cint(frappe.conf.get("developer_mode")):
		for spec in PAGES:
			page_name = spec["name"]
			if frappe.db.exists("Page", page_name):
				std = frappe.db.get_value("Page", page_name, "standard")
				if std != "Yes":
					frappe.delete_doc("Page", page_name, ignore_permissions=True, force=True)

	for spec in reversed(DOCTYPES):  # container first, it links to host
		name = spec["name"]
		if frappe.db.exists("DocType", name):
			frappe.delete_doc("DocType", name, ignore_permissions=True, force=True)

	if frappe.db.exists("Module Def", MODULE):
		frappe.delete_doc("Module Def", MODULE, ignore_permissions=True, force=True)

	frappe.db.commit()

def run_all():
	"""Single entry point, also called by the dashboard's 'Run Setup' button."""
	create_wip_stage_attribute()
	create_workstation_type()
	create_doctypes()
	create_workspace_and_sidebar()
	create_tb_ingest_user()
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

def create_workspace_and_sidebar():
	"""Creates or refreshes the Workspace and Sidebar from NAV_ITEMS."""
	if frappe.db.exists("DocType", "Sidebar"):
		try:
			if frappe.db.exists("Sidebar", MODULE):
				frappe.delete_doc("Sidebar", MODULE, ignore_permissions=True, force=True)

			sidebar_items = [
				{
					"type": "Link",
					"label": item["label"],
					"link_type": item["target_type"],
					"link_to": item["link_to"],
					"icon": item.get("icon"),
				}
				for item in NAV_ITEMS
			]

			frappe.get_doc(
				{
					"doctype": "Sidebar",
					"title": MODULE,
					"module": MODULE,
					"public": 1,
					"items": sidebar_items,
				}
			).insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(
				title="USC Sidebar creation failed",
				message=frappe.get_traceback(),
			)

	if frappe.db.exists("Workspace", WORKSPACE):
		frappe.delete_doc("Workspace", WORKSPACE, ignore_permissions=True, force=True)

	try:
		shortcuts = []
		content = [
			{
				"id": "usc_header",
				"type": "header",
				"data": {
					"text": '<span class="h4"><b>USC Sorter Manager</b></span>',
					"col": 12,
				},
			}
		]

		for idx, item in enumerate(NAV_ITEMS):
			shortcut = {
				"label": item["label"],
				"type": item["target_type"],
				"link_to": item["link_to"],
				"color": item.get("color", "Grey"),
			}
			if item["target_type"] == "DocType" and item.get("doc_view"):
				shortcut["doc_view"] = item["doc_view"]
			shortcuts.append(shortcut)

			content.append(
				{
					"id": f"usc_sc_{idx}",
					"type": "shortcut",
					"data": {"shortcut_name": item["label"], "col": 4},
				}
			)

		frappe.get_doc(
			{
				"doctype": "Workspace",
				"name": WORKSPACE,
				"label": WORKSPACE,
				"title": WORKSPACE,
				"module": MODULE,
				"app": "usc_sorter_manager",
				"public": 1,
				"is_hidden": 0,
				"icon": WORKSPACE_ICON,
				"content": json.dumps(content),
				"shortcuts": shortcuts,
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error( title="USC workspace creation failed", message=frappe.get_traceback())

def _sync_role_permissions(doctype, role, flags, permlevel=0):
	add_permission(doctype, role, permlevel=permlevel)
	for prop, val in flags.items():
		update_permission_property(doctype, role, permlevel, prop, val)
	frappe.clear_cache(doctype=doctype)


def create_tb_ingest_user():
	if not frappe.db.exists("Role", INGEST_ROLE_NAME):
		frappe.get_doc({"doctype": "Role", "role_name": INGEST_ROLE_NAME}).insert(ignore_permissions=True)

	if not frappe.db.exists("User", INGEST_USER_EMAIL):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": INGEST_USER_EMAIL,
				"first_name": "ThingsBoard",
				"last_name": "Ingest",
				"enabled": 1,
				"user_type": "System User",
				"send_welcome_email": 0,
				"roles": [{"role": INGEST_ROLE_NAME}],
			}
		)
		user.insert(ignore_permissions=True)
	else:
		user = frappe.get_doc("User", INGEST_USER_EMAIL)
		if not any(r.role == INGEST_ROLE_NAME for r in user.roles):
			user.append("roles", {"role": INGEST_ROLE_NAME})
			user.save(ignore_permissions=True)

	dirty = False
	if not user.api_key:
		user.api_key = frappe.generate_hash(length=15)
		dirty = True
	if not get_decrypted_password("User", INGEST_USER_EMAIL, "api_secret", raise_exception=False):
		api_secret = frappe.generate_hash(length=15)
		user.api_secret = api_secret
		dirty = True
	else:
		api_secret = get_decrypted_password("User", INGEST_USER_EMAIL, "api_secret")

	if dirty:
		user.save(ignore_permissions=True)

	# Keep USC Container locked to read/write only
	container_host_workstation_flags = {
		"read": 1,
		"write": 1,
		"create": 1,
		"delete": 0,
		"submit": 0,
		"cancel": 0,
		"amend": 0,
		"report": 0,
		"export": 0,
		"import": 0,
		"share": 0,
		"print": 0,
		"email": 0,
	}
	_sync_role_permissions("USC Container", INGEST_ROLE_NAME, container_host_workstation_flags)
	_sync_role_permissions("USC Sorter Host", INGEST_ROLE_NAME, container_host_workstation_flags)
	_sync_role_permissions("Workstation", INGEST_ROLE_NAME, container_host_workstation_flags)
	_sync_role_permissions("Workstation Type", INGEST_ROLE_NAME, container_host_workstation_flags)

	# Allow Stock Entry create, edit (write), and submit for partial split/submission
	stock_entry_flags = {
		"read": 1,
		"write": 1,
		"create": 1,
		"delete": 0,
		"submit": 1,
		"cancel": 0,
		"amend": 0,
		"report": 0,
		"export": 0,
		"import": 0,
		"share": 0,
		"print": 0,
		"email": 0,
	}
	_sync_role_permissions("Stock Entry", INGEST_ROLE_NAME, stock_entry_flags)

	if not user.api_key or not api_secret:
		frappe.throw("API Key or API Secret is missing.")

	frappe.db.set_single_value(
		"USC Sorter Settings",
		{
			"erpnext_url": _get_erpnext_site_url(),
			"erpnext_api_key": user.api_key,
			"erpnext_api_secret": api_secret,
		},
	)

	frappe.db.commit()

def cleanup_tb_ingest_user():
	"""Removes the ingest user, its role, and any permission entries for that role."""
	# 1. Remove the dedicated ingest user first so active API keys/sessions are revoked
	if frappe.db.exists("User", INGEST_USER_EMAIL):
		for attempt in range(3):
			try:
				frappe.delete_doc(
					"User", INGEST_USER_EMAIL, ignore_permissions=True, force=True
				)
				frappe.db.commit()
				break
			except frappe.QueryDeadlockError:
				frappe.db.rollback()
				if attempt == 2:
					raise
				time.sleep(0.2 * (attempt + 1))

	# 2. Clean up any remaining DocPerm / Custom DocPerm rows for the role before deleting it
	if frappe.db.exists("Role", INGEST_ROLE_NAME):
		frappe.db.delete("DocPerm", {"role": INGEST_ROLE_NAME})
		if frappe.db.exists("DocType", "Custom DocPerm"):
			frappe.db.delete("Custom DocPerm", {"role": INGEST_ROLE_NAME})
		frappe.delete_doc("Role", INGEST_ROLE_NAME, ignore_permissions=True, force=True)

	frappe.clear_cache()

def _get_erpnext_site_url():
	url = (get_url() or "").strip().rstrip("/")
	if url:
		return url
	site = getattr(frappe.local, "site", None)
	if site:
		return f"https://{site}"
	return ""