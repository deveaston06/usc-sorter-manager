import frappe
from frappe import _

from usc_sorter_manager.setup import create_wip_stage_attribute


@frappe.whitelist()
def create_variants_demo():
	"""Button 1: Create template item USC-CON-WIP and generate variants."""
	template_code = "USC-CON-WIP"
	create_wip_stage_attribute()

	# 1. Create Template Item if missing
	if not frappe.db.exists("Item", template_code):
		template = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": template_code,
				"item_name": "USC-CON-WIP",
				"item_group": "Sub Assemblies",
				"has_variants": 1,
				"variant_based_on": "Item Attribute",
				"attributes": [
					{
						"attribute": "Work In Progress Stage",
						"numeric_values": 1,
						"from_range": 1.0,
						"to_range": 99.0,
						"increment": 1.0,
					}
				],
			}
		)
		template.insert(ignore_permissions=True)
		frappe.db.commit()

	# 2. Trigger Enqueue Variant Creation (similar to log trace)
	from erpnext.controllers.item_variant import enqueue_multiple_variant_creation

	args = {"Work In Progress Stage": ["1", "2", "3"]}
	try:
		count = enqueue_multiple_variant_creation(template_code, args)
		return _("Variant creation finished: {0}").format(count)
	except Exception as e:
		frappe.log_error(title="Variant Creation Failed", message=frappe.get_traceback())
		raise e


@frappe.whitelist()
def create_boms_demo():
	"""Button 2: Create sample BOMs for the variants created."""
	variants = ["USC-CON-WIP-1", "USC-CON-WIP-2", "USC-CON-WIP-3"]
	created_boms = []

	for variant in variants:
		if not frappe.db.exists("Item", variant):
			continue

		bom_name = f"BOM-{variant}-001"
		if frappe.db.exists("BOM", bom_name):
			continue

		# Create BOM as seen in log traces (requires Workstation or Workstation Type for operations)
		bom = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": variant,
				"is_active": 1,
				"is_default": 1,
				"quantity": 1.0,
				"uom": "Nos",
				"with_operations": 1,
				"operations": [
					{
						"operation": "Assembly",
						"workstation_type": "Soldering Station",  # Resolves log error: Row 1: Workstation/Type mandatory
						"time_in_mins": 10,
						"hour_rate": 15,
					}
				],
				"items": [{"item_code": "EL-CER-CAP", "qty": 2, "uom": "Nos"}],
			}
		)
		bom.insert(ignore_permissions=True)
		created_boms.append(bom.name)

	return _("Created BOMs: {0}").format(", ".join(created_boms) if created_boms else "None (already exist)")


def validate_host_workstation_type(doc, method=None):
	wtype = frappe.db.get_value("Workstation", doc.workstation, "workstation_type")
	if wtype != "USC Sorter Host":
		frappe.throw(
			_("Workstation {0} must have Workstation Type 'USC Sorter Host'").format(doc.workstation)
		)
