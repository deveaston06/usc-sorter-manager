import frappe


def after_install():
	create_wip_stage_attribute()


def create_wip_stage_attribute():
	"""Creates the 'Work In Progress Stage' Item Attribute with numeric range 1 to 99."""
	if not frappe.db.exists("Item Attribute", "Work In Progress Stage"):
		attribute = frappe.get_doc(
			{
				"doctype": "Item Attribute",
				"attribute_name": "Work In Progress Stage",
				"numeric_values": 1,
				"from_range": 1.0,
				"to_range": 99.0,
				"increment": 1.0,
			}
		)
		attribute.insert(ignore_permissions=True)
		frappe.db.commit()


def before_uninstall():
	"""Cleans up created DocTypes and custom setup when the app is uninstalled."""
	# Delete custom attribute if needed
	if frappe.db.exists("Item Attribute", "Work In Progress Stage"):
		frappe.delete_doc("Item Attribute", "Work In Progress Stage", ignore_permissions=True)

	# Delete custom DocType records and DocType definition created by this app
	if frappe.db.exists("DocType", "USC Sorter Dashboard"):
		frappe.delete_doc("DocType", "USC Sorter Dashboard", ignore_permissions=True)
