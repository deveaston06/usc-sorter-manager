import frappe


def after_install():
	create_wip_stage_attribute()
	create_custom_page()
	frappe.db.commit()


def create_wip_stage_attribute():
	"""Creates the 'Work In Progress Stage' Item Attribute with numeric range 1 to 99."""


if not frappe.db.exists("Item Attribute", "Work In Progress Stage"):
	attribute = frappe.get_doc(
		{
			"doctype": "Item Attribute",
			"attribute_name": "Work In Progress Stage",
			"numeric_values": 1,
			"from_range": 1,
			"to_range": 99,
			"increment": 1,
		}
	)
	attribute.insert(ignore_permissions=True)
	frappe.db.commit()


def create_custom_page():
	"""Programmatically creates the Desk Page for USC Dashboard."""
	page_name = "usc-dashboard"
	if not frappe.db.exists("Page", page_name):
		page = frappe.get_doc(
			{
				"doctype": "Page",
				"page_name": page_name,
				"title": "USC Dashboard",
				"module": "USC Sorter Manager",
				"standard": "No",  # Set to "No" so database creation works without module files
				"roles": [{"role": "System Manager"}],
			}
		)
		page.insert(ignore_permissions=True)
		print(" Created 'usc-dashboard' Page.")


def before_uninstall():
	"""Cleans up created DocTypes and custom setup when the app is uninstalled."""

	if frappe.db.exists("DocType", "USC Sorter Dashboard"):
		frappe.delete_doc("DocType", "USC Sorter Dashboard", ignore_permissions=True)

	if frappe.db.exists("Page", "usc-dashboard"):
		frappe.delete_doc("Page", "usc-dashboard", ignore_permissions=True)
