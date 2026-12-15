from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.utils import now_datetime

from usc_sorter_manager.setup import create_wip_stage_attribute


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
def claim_device_with_code(device_name, secret_code):
    device_name = (device_name or "").strip()
    secret_code = (secret_code or "").strip()

    if not device_name or not secret_code:
        frappe.throw(_("Device name and secret code are required."))

    host_type = "USC Sorter Host"
    if not frappe.db.exists("Workstation Type", host_type):
        frappe.get_doc(
            {
                "doctype": "Workstation Type",
                "workstation_type": host_type,
            }
        ).insert(ignore_permissions=True)

    if not frappe.db.exists("Workstation", device_name):
        ws = frappe.get_doc(
            {
                "doctype": "Workstation",
                "workstation_name": device_name,
                "workstation_type": host_type,
            }
        )
        ws.insert(ignore_permissions=True)
        workstation_name = ws.name
    else:
        workstation_name = device_name
        if not frappe.db.get_value("Workstation", workstation_name, "workstation_type"):
            frappe.db.set_value("Workstation", workstation_name, "workstation_type", host_type)

    base_url, headers = _tb_client_config()
    base_url = (base_url or "").rstrip("/")
    encoded_name = quote(device_name, safe="")
    payload = {
        "secretKey": secret_code,
    }

    try:
        res = requests.post(
            f"{base_url}/api/customer/device/{encoded_name}/claim",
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
    seen_at = now_datetime()

    if not frappe.db.exists("USC Sorter Host", workstation_name):
        doc = frappe.get_doc(
            {
                "doctype": "USC Sorter Host",
                "workstation": workstation_name,
                "status": "Online",
                "last_seen": seen_at,
            }
        )
        doc.insert(ignore_permissions=True)
    else:
        frappe.db.set_value(
            "USC Sorter Host",
            workstation_name,
            {
                "status": "Online",
                "last_seen": seen_at,
            },
        )

    frappe.db.commit()

    return {
        "status": "ok",
        "device_id": tb_device_id,
        "host": device_name,
        "message": _("Host {0} claimed successfully.").format(device_name),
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
	payload = frappe.request.get_json(silent=True)
	if not isinstance(payload, dict):
		raw_bytes = getattr(frappe.request, "data", b"") or b""
		raw_text = raw_bytes.decode("utf-8", errors="replace").strip() if isinstance(raw_bytes, bytes) else str(raw_bytes).strip()
		if raw_text:
			try:
				parsed = frappe.parse_json(raw_text)
				if isinstance(parsed, dict):
					payload = parsed
			except Exception:
				pass

	form_data = {k: v for k, v in dict(frappe.form_dict or {}).items() if k != "cmd"}
	query_data = dict(frappe.request.args or {})

	if not isinstance(payload, dict) or not payload:
		payload = form_data or query_data or {}

	device_name = (
		payload.get("device_name")
		or payload.get("deviceName")
		or form_data.get("device_name")
		or form_data.get("deviceName")
		or query_data.get("device_name")
		or query_data.get("deviceName")
	)

	attributes = payload.get("attributes")
	if isinstance(attributes, str):
		try:
			attributes = frappe.parse_json(attributes)
		except Exception:
			attributes = None

	if not isinstance(attributes, dict):
		ignored = {"cmd", "device_name", "deviceName", "tb_device_id", "attributes", "ts", "mqttTopic"}
		inferred = {k: v for k, v in payload.items() if k not in ignored}
		if inferred:
			attributes = inferred

	if not isinstance(attributes, dict) or not attributes:
		frappe.throw(
			_("Invalid attributes payload. ct={0} form_keys={1} query_keys={2} raw_len={3}").format(
				frappe.request.headers.get("Content-Type"),
				list(form_data.keys()),
				list(query_data.keys()),
				len(getattr(frappe.request, "data", b"") or b""),
			)
		)

	frappe.logger("usc_sorter").info(f"TB attrs for {device_name}: {attributes}")
	return {
		"status": "ok",
		"device_name": device_name,
		"received_keys": list(attributes.keys()),
	}

def _tb_reclaim_device(device_name: str, tb_url=None):
	"""Call ThingsBoard's reclaim endpoint by device name."""
	base_url, headers = _tb_client_config(tb_url=tb_url)
	encoded_name = quote(str(device_name).strip(), safe="")
	url = f"{base_url}/api/customer/device/{encoded_name}/claim"

	try:
		resp = requests.delete(url, headers=headers, timeout=15)
	except requests.RequestException as exc:
		frappe.throw(_("Failed to reach ThingsBoard to unclaim '{0}': {1}").format(device_name, exc))

	if resp.status_code not in (200, 204):
		frappe.throw(
			_("ThingsBoard rejected unclaim for '{0}' (HTTP {1}): {2}").format(
				device_name, resp.status_code, resp.text
			)
		)


@frappe.whitelist()
def unclaim_device(device_name: str):
	"""Unclaim a USC Sorter Host in ThingsBoard and reset its ERPNext record."""
	if not device_name:
		frappe.throw(_("Device name is required."))

	doc_name = device_name
	if not frappe.db.exists("USC Sorter Host", doc_name):
		meta = frappe.get_meta("USC Sorter Host")
		for candidate_field in ("workstation", "device_name"):
			if meta.has_field(candidate_field):
				found = frappe.db.get_value("USC Sorter Host", {candidate_field: device_name}, "name")
				if found:
					doc_name = found
					break

	if not frappe.db.exists("USC Sorter Host", doc_name):
		frappe.throw(_("USC Sorter Host '{0}' was not found.").format(device_name))

	doc = frappe.get_doc("USC Sorter Host", doc_name)
	doc.check_permission("write")

	# Determine the ThingsBoard device name (custom field if present, else doc.name)
	meta = frappe.get_meta("USC Sorter Host")
	tb_device_name = getattr(doc, "device_name", None) or doc.name

	_tb_reclaim_device(tb_device_name)

	if meta.has_field("status"):
		doc.status = "Pending Registration"

	for optional_field, cleared_value in (
		("claimed_by", None),
		("claimed_on", None),
		("device_id", None),
		("thingsboard_device_id", None),
		("access_token", None),
	):
		if meta.has_field(optional_field):
			setattr(doc, optional_field, cleared_value)

	if meta.has_field("last_seen"):
		doc.last_seen = now_datetime()

	doc.save()

	if frappe.db.exists("DocType", "USC Container"):
		container_meta = frappe.get_meta("USC Container")
		if container_meta.has_field("current_host"):
			frappe.db.set_value(
				"USC Container",
				{"current_host": doc.name},
				"current_host",
				None,
			)

	return {
		"status": "unclaimed",
		"name": doc.name,
		"tb_device_name": tb_device_name,
		"host_status": getattr(doc, "status", None),
	}