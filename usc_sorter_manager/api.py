import frappe
import requests
from frappe import _

from usc_sorter_manager.setup import create_wip_stage_attribute

TB_CLOUD_URL = "https://eu.thingsboard.cloud"

def get_sorter_settings():
    doc = frappe.get_single("USC Sorter Settings")
    tb_url = (doc.thingsboard_url or "https://eu.thingsboard.cloud").strip().rstrip("/")
    api_key = doc.get_password("api_key", raise_exception=False)
    owner_email = (doc.owner_email or "").strip()

    if not api_key:
        frappe.throw(_("Please configure the ThingsBoard API Key in USC Sorter Settings."))

    return {
        "tb_url": tb_url,
        "api_key": api_key.strip(),
        "owner_email": owner_email,
    }

def _tb_client_config(tb_url=None):
    cfg = get_sorter_settings()
    base_url = (tb_url or cfg["tb_url"]).strip().rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "X-Authorization": f"ApiKey {cfg['api_key']}",
    }
    return base_url, headers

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


def _tb_headers():
    # Store tb_api_key in site_config.json or a restricted Settings DocType
    api_key = frappe.conf.get("tb_api_key")
    if not api_key:
        frappe.throw(_("Missing tb_api_key in site configuration."))

    return {
        "Content-Type": "application/json",
        "X-Authorization": f"ApiKey {api_key.strip()}",
    }

@frappe.whitelist()
def test_set_led(device_id, drawer, tiny, color):
    """Sends two-way setLed RPC to ESP32 via ThingsBoard Cloud."""
    drawer_int = int(drawer)
    tiny_int = int(tiny)
    color_str = (color or "").strip().lower()

    if color_str not in ("green", "red", "blue"):
        frappe.throw(_("Color must be one of: green, red, blue."))

    base_url, headers = _tb_client_config()
    payload = {
        "method": "setLed",
        "params": {
            "drawer": drawer_int,
            "tiny": tiny_int,
            "color": color_str,
        },
        "timeout": 5000,
    }

    url = f"{base_url}/api/plugins/rpc/twoway/{device_id}"

    try:
        res = requests.post(url, json=payload, headers=headers, timeout=10)
    except requests.exceptions.RequestException as exc:
        frappe.log_error(title="ThingsBoard setLed RPC Error", message=str(exc))
        frappe.throw(_("Failed to reach ThingsBoard Cloud RPC endpoint."))

    if res.status_code != 200:
        frappe.throw(
            _("ThingsBoard RPC failed ({0}): {1}").format(res.status_code, res.text)
        )

    return res.json()

@frappe.whitelist()
def claim_device_with_code(device_name, secret_code, customer=None):
    device_name = (device_name or "").strip()
    secret_code = (secret_code or "").strip()

    if not device_name or not secret_code:
        frappe.throw(_("Device name and secret code are required."))

    base_url, headers = _tb_client_config()
    payload = {
        "deviceName": device_name,
        "claimData": {
            "secretKey": secret_code,
        },
    }

    try:
        res = requests.post(
            f"{base_url}/api/customer/device/claim",
            json=payload,
            headers=headers,
            timeout=10,
        )
    except requests.exceptions.RequestException as exc:
        frappe.log_error(title="ThingsBoard Claim Request Error", message=str(exc))
        frappe.throw(_("Unable to reach ThingsBoard Cloud."))

    if res.status_code == 429:
        frappe.throw(_("Too many claim attempts. Please wait a moment and try again."))

    if res.status_code != 200:
        frappe.throw(_("Claim failed ({0}): {1}").format(res.status_code, res.text))

    tb_data = res.json()
    tb_device_id = (tb_data.get("id") or {}).get("id")

    if not frappe.db.exists("Serial No", device_name):
        doc = frappe.get_doc({
            "doctype": "Serial No",
            "serial_no": device_name,
            "item_code": "USC-CON-WIP",
            "status": "Active",
            "custom_tb_device_id": tb_device_id,
            "custom_customer": customer,
        })
        doc.insert(ignore_permissions=True)
    else:
        updates = {"custom_tb_device_id": tb_device_id}
        if customer:
            updates["custom_customer"] = customer
        frappe.db.set_value("Serial No", device_name, updates)

    frappe.db.commit()

    return {
        "status": "ok",
        "device_id": tb_device_id,
        "message": _("Device {0} claimed successfully.").format(device_name),
    }

@frappe.whitelist()
def test_tb_settings(tb_url=None):
    base_url, headers = _tb_client_config(tb_url=tb_url)

    res = requests.get(
        f"{base_url}/api/auth/user",
        headers=headers,
        timeout=10,
    )
    if res.status_code != 200:
        frappe.throw(
            _("ThingsBoard authentication failed ({0}): {1}").format(res.status_code, res.text)
        )

    user_info = res.json()
    return {
        "ok": True,
        "detail": _("Authenticated as {0} (authority: {1})").format(
            user_info.get("email") or "API Key User",
            user_info.get("authority") or "Unknown",
        ),
    }

@frappe.whitelist()
def sync_tb_attributes():
	payload = frappe.request.get_json(silent=True) or frappe.form_dict
	tb_device_id = payload.get("tb_device_id")
	device_name = payload.get("device_name")
	attributes = payload.get("attributes")

	if isinstance(attributes, str):
		attributes = frappe.parse_json(attributes)

	if not isinstance(attributes, dict):
		frappe.throw(_("Invalid attributes payload."))

	frappe.logger("usc_sorter").info(
		f"TB attrs for {device_name or tb_device_id}: {attributes}"
	)
	return {"status": "ok", "received_keys": list(attributes.keys())}