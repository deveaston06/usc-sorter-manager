import json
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

    if not api_key:
        frappe.throw(_("Please configure the ThingsBoard API Key in USC Sorter Settings."))

    return {
        "tb_url": tb_url,
        "api_key": api_key.strip(),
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

def _resolve_sorter_host(device_name):
	if not device_name:
		return None

	if frappe.db.exists("USC Sorter Host", device_name):
		return device_name

	return frappe.db.get_value("USC Sorter Host", {"workstation": device_name}, "name")


def _upsert_container(udid, host_name, seen_at):
	created = False

	if frappe.db.exists("USC Container", udid):
		doc = frappe.get_doc("USC Container", udid)
	else:
		doc = frappe.new_doc("USC Container")
		doc.udid = udid
		created = True

	if host_name:
		doc.current_host = host_name

	doc.last_seen = seen_at

	if created:
		doc.insert(ignore_permissions=True)
	else:
		doc.save(ignore_permissions=True)

	return doc.name, created


@frappe.whitelist()
def sync_tb_attributes():
	raw_bytes = getattr(frappe.request, "data", b"") or b""
	raw_text = (
		raw_bytes.decode("utf-8", errors="replace").strip()
		if isinstance(raw_bytes, bytes)
		else str(raw_bytes).strip()
	)

	payload = frappe.request.get_json(silent=True)
	if not isinstance(payload, dict) and raw_text:
		try:
			parsed = frappe.parse_json(raw_text)
			if isinstance(parsed, dict):
				payload = parsed
		except Exception:
			pass

	form_data = {k: v for k, v in dict(frappe.form_dict or {}).items() if k != "cmd"}
	if not isinstance(payload, dict) or not payload:
		payload = form_data or {}

	device_name = (
		payload.get("device_name")
		or payload.get("deviceName")
		or form_data.get("device_name")
		or form_data.get("deviceName")
	)
	attributes = payload.get("attributes")

	if isinstance(attributes, str):
		try:
			attributes = frappe.parse_json(attributes)
		except Exception:
			attributes = None

	if not isinstance(attributes, dict) or not attributes:
		frappe.throw(_("Invalid attributes payload."))

	seen_at = now_datetime()
	host_name = _resolve_sorter_host(device_name)

	# Keep USC Sorter Host activity fresh when matched
	if host_name:
		frappe.db.set_value(
			"USC Sorter Host",
			host_name,
			{"last_seen": seen_at, "status": "Online"},
			update_modified=False,
		)

	raw_containers = attributes.get("containers", "")
	if isinstance(raw_containers, list):
		udids = [str(x).strip() for x in raw_containers if str(x).strip()]
	elif isinstance(raw_containers, str):
		udids = [part.strip() for part in raw_containers.split(",") if part.strip()]
	else:
		udids = []

	created_list = []
	updated_list = []

	for udid in udids:
		doc_name, was_created = _upsert_container(
			udid=udid,
			host_name=host_name,
			seen_at=seen_at,
		)
		if was_created:
			created_list.append(doc_name)
		else:
			updated_list.append(doc_name)

	frappe.db.commit()

	return {
		"status": "ok",
		"deviceName": device_name,
		"host": host_name,
		"created": created_list,
		"updated": updated_list,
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
def _resolve_tb_device_name(host_name):
	if not host_name:
		frappe.throw(_("Please select a USC Sorter Host."))

	host_doc = frappe.get_doc("USC Sorter Host", host_name)
	meta = frappe.get_meta("USC Sorter Host")
	fieldnames = {f.fieldname for f in meta.fields}

	for candidate in ("tb_device_name", "device_name", "workstation"):
		if candidate in fieldnames and getattr(host_doc, candidate, None):
			return getattr(host_doc, candidate)

	return host_doc.name


@frappe.whitelist()
def get_sorter_hosts():
	if not frappe.db.exists("DocType", "USC Sorter Host"):
		return []

	rows = frappe.get_all(
		"USC Sorter Host",
		fields=["name", "workstation", "status", "warehouse"],
		order_by="modified desc",
		ignore_permissions=True,
	)

	return [
		{
			"host_name": r.get("name"),
			"device_name": r.get("workstation") or r.get("name"),
			"warehouse": r.get("warehouse"),
			"status": r.get("status"),
		}
		for r in rows
	]

@frappe.whitelist()
def get_containers_for_host(host_name):
	if not host_name:
		return []

	containers = frappe.get_all(
		"USC Container",
		filters={"current_host": host_name},
		fields=["name", "udid", "item_code", "item_name", "current_host", "warehouse", "last_seen"],
		order_by="udid asc",
		ignore_permissions=True,
	)
	for row in containers:
		if not row.get("udid"):
			row["udid"] = row.get("name")
	return containers

def _lookup_tb_device_id(tb_url: str, headers: dict, device_name: str) -> str:
	dev_resp = requests.get(
		f"{tb_url}/api/tenant/devices",
		params={"deviceName": device_name},
		headers=headers,
		timeout=10,
	)

	if dev_resp.status_code == 403:
		user_resp = requests.get(
			f"{tb_url}/api/auth/user",
			headers=headers,
			timeout=10,
		)
		if not user_resp.ok:
			frappe.throw(
				_("ThingsBoard user lookup failed ({0}): {1}").format(
					user_resp.status_code, user_resp.text[:300]
				)
			)

		user_data = user_resp.json()
		customer_id = (user_data.get("customerId") or {}).get("id")
		if not customer_id:
			frappe.throw(
				_("ThingsBoard API key user is not linked to a Customer and lacks tenant device access.")
			)

		cust_resp = requests.get(
			f"{tb_url}/api/customer/{customer_id}/devices",
			params={"pageSize": 100, "page": 0, "textSearch": device_name},
			headers=headers,
			timeout=10,
		)
		if not cust_resp.ok:
			frappe.throw(
				_("ThingsBoard customer device lookup failed ({0}): {1}").format(
					cust_resp.status_code, cust_resp.text[:300]
				)
			)

		devices = (cust_resp.json() or {}).get("data") or []
		match = next((d for d in devices if d.get("name") == device_name), None) or (
			devices[0] if devices else None
		)
		tb_device_id = (match or {}).get("id", {}).get("id")
		if not tb_device_id:
			frappe.throw(
				_("Device '{0}' not found under Customer '{1}' in ThingsBoard.").format(
					device_name, customer_id
				)
			)
		return tb_device_id

	if not dev_resp.ok:
		frappe.throw(
			_("ThingsBoard device lookup failed ({0}): {1}").format(
				dev_resp.status_code, dev_resp.text[:300]
			)
		)

	dev_data = dev_resp.json()
	tb_device_id = (dev_data.get("id") or {}).get("id")
	if not tb_device_id:
		frappe.throw(_("Device '{0}' not found in ThingsBoard.").format(device_name))
	return tb_device_id

@frappe.whitelist()
def send_sorter_rpc(host_name, method, params=None):
	if isinstance(params, str):
		params = frappe.parse_json(params)
	params = dict(params or {})

	device_name = _resolve_tb_device_name(host_name)

	# Always use alltinypsa for all-PSA commands
	rpc_method = "alltinypsa" if method in ("alltinypsa", "toggleallpsa") else method
	params.pop("state", None)

	rpc_payload = {
		"method": rpc_method,
		"params": params,
	}

	tb_url, headers = _tb_client_config()
	tb_device_id = _lookup_tb_device_id(tb_url, headers, device_name)

	rpc_resp = requests.post(
		f"{tb_url}/api/plugins/rpc/oneway/{tb_device_id}",
		headers=headers,
		data=json.dumps(rpc_payload),
		timeout=10,
	)
	if not rpc_resp.ok:
		frappe.throw(
			_("ThingsBoard RPC call failed ({0}): {1}").format(
				rpc_resp.status_code, rpc_resp.text[:300]
			)
		)

	return {
		"status": "sent",
		"host_name": host_name,
		"device_name": device_name,
		"tb_device_id": tb_device_id,
		"payload": rpc_payload,
	}