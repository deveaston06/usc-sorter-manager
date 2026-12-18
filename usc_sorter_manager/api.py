import hashlib
import json
import uuid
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


def _resolve_host_status(event_type, attributes):
	ev = (event_type or "").upper()
	if ev in ("ACTIVITY_EVENT", "CONNECT_EVENT"):
		return "Online", True
	if ev in ("INACTIVITY_EVENT", "DISCONNECT_EVENT"):
		return "Offline", False

	if "active" in attributes:
		active_val = attributes.get("active")
		if isinstance(active_val, str):
			is_active = active_val.strip().lower() in ("1", "true", "yes", "online")
		else:
			is_active = bool(active_val)
		return ("Online" if is_active else "Offline"), is_active

	if attributes.get("status") in ("Online", "Offline"):
		status = attributes["status"]
		return status, (status == "Online")

	# Telemetry or attribute sync implies the device just communicated
	return "Online", True


@frappe.whitelist()
def sync_tb_attributes(detach_on_offline=True):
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
	event_type = payload.get("event") or payload.get("msgType") or form_data.get("event") or ""
	attributes = payload.get("attributes")

	if isinstance(attributes, str):
		try:
			attributes = frappe.parse_json(attributes)
		except Exception:
			attributes = None

	if not isinstance(attributes, dict):
		frappe.throw(_("Invalid attributes payload."))

	seen_at = now_datetime()
	host_name = _resolve_sorter_host(device_name)
	host_status, is_online = _resolve_host_status(event_type, attributes)

	detached_list = []
	if host_name:
		host_doc = frappe.get_doc("USC Sorter Host", host_name)
		# Respect manually Disabled hosts unless explicitly re-enabled
		if host_doc.status != "Disabled":
			host_doc.status = host_status
		if is_online:
			host_doc.last_seen = seen_at
		host_doc.save(ignore_permissions=True)

		if not is_online and frappe.utils.sbool(detach_on_offline):
			stale_containers = frappe.get_all(
				"USC Container",
				filters={"current_host": host_name},
				pluck="name",
			)
			for cname in stale_containers:
				frappe.db.set_value(
					"USC Container",
					cname,
					"current_host",
					None,
					update_modified=False,
				)
				detached_list.append(cname)

	created_list = []
	updated_list = []

	if "containers" in attributes:
		raw_containers = attributes.get("containers", "")
		if isinstance(raw_containers, list):
			udids = [str(x).strip() for x in raw_containers if str(x).strip()]
		elif isinstance(raw_containers, str):
			udids = [part.strip() for part in raw_containers.split(",") if part.strip()]
		else:
			udids = []

		for udid in udids:
			doc_name, was_created = _upsert_container(
				udid=udid,
				host_name=host_name if is_online else None,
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
		"event": event_type,
		"host": host_name,
		"host_status": host_status,
		"created": created_list,
		"updated": updated_list,
		"detached": detached_list,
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

_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
	return redis.call("del", KEYS[1])
end
return 0
"""


def _rpc_lock_key(host_name):
	site = getattr(frappe.local, "site", "default")
	return f"{site}:usc_sorter:rpc_lock:{host_name}"


def _acquire_host_rpc_lock(host_name, ttl_seconds=25):
	cache = frappe.cache()
	token = str(uuid.uuid4())
	key = _rpc_lock_key(host_name)

	# Frappe v16 RedisWrapper exposes Redis commands directly (no .client attribute)
	try:
		acquired = cache.set(key, token, nx=True, ex=int(ttl_seconds))
		return token if acquired else None
	except TypeError:
		# Fallback if a custom wrapper does not accept nx/ex kwargs
		if cache.get_value(key):
			return None
		cache.set_value(key, token, expires_in_sec=int(ttl_seconds))
		return token if cache.get_value(key) == token else None


def _release_host_rpc_lock(host_name, token):
	if not token:
		return
	cache = frappe.cache()
	key = _rpc_lock_key(host_name)

	try:
		cache.eval(_RELEASE_LOCK_LUA, 1, key, token)
		return
	except Exception:
		pass

	if cache.get_value(key) == token:
		cache.delete_value(key)


def _dispatch_sorter_rpc_now(host_name, method, params, timeout=10):
	"""Existing ThingsBoard one-way RPC POST implementation."""
	device_name = _resolve_tb_device_name(host_name)
	tb_url, headers = _tb_client_config()
	tb_device_id = _lookup_tb_device_id(tb_url, headers, device_name)

	url = f"{tb_url}/api/plugins/rpc/oneway/{tb_device_id}"
	resp = requests.post(
		url,
		headers=headers,
		data=json.dumps({"method": method, "params": params or {}}),
		timeout=timeout,
	)
	if not resp.ok:
		frappe.throw(
			_("ThingsBoard RPC failed ({0}): {1}").format(resp.status_code, resp.text[:300])
		)

	return {
		"status": "sent",
		"host": host_name,
		"device_name": device_name,
		"tb_device_id": tb_device_id,
		"method": method,
	}

@frappe.whitelist()
def send_sorter_rpc(
	host_name,
	method,
	params=None,
	timeout=10,
	lock_ttl=25,
	retry_delay=3,
	max_retries=10,
	_attempt=0,
):
	"""Serialized per-host RPC sender. Queues bursts instead of overlapping on one ESP32."""
	if not host_name:
		frappe.throw(_("host_name is required."))

	if isinstance(params, str):
		params = frappe.parse_json(params)

	attempt = int(_attempt or 0)
	max_retries = int(max_retries or 0)
	token = _acquire_host_rpc_lock(host_name, ttl_seconds=int(lock_ttl))

	if not token:
		if attempt >= max_retries:
			frappe.throw(
				_("Sorter host {0} remained busy after {1} retries.").format(host_name, max_retries)
			)

		delay = min(int(retry_delay) * (attempt + 1), 30)
		frappe.enqueue(
			"usc_sorter_manager.api.send_sorter_rpc",
			queue="short",
			enqueue_after_commit=True,
			job_name=f"usc-rpc-{host_name}-{method}-{attempt + 1}",
			host_name=host_name,
			method=method,
			params=params or {},
			timeout=timeout,
			lock_ttl=lock_ttl,
			retry_delay=retry_delay,
			max_retries=max_retries,
			_attempt=attempt + 1,
			at_front=False,
		)
		return {
			"status": "queued",
			"host": host_name,
			"method": method,
			"attempt": attempt + 1,
			"retry_in_seconds": delay,
		}

	try:
		result = _dispatch_sorter_rpc_now(
			host_name=host_name,
			method=method,
			params=params or {},
			timeout=int(timeout),
		)
		result["attempt"] = attempt
		return result
	finally:
		_release_host_rpc_lock(host_name, token)

@frappe.whitelist()
def request_associate(host_name, item_codes):
	"""Send outgoing `associate` RPC to the target USC Sorter Host."""
	if isinstance(item_codes, str):
		item_codes = frappe.parse_json(item_codes)

	codes = [str(c).strip() for c in (item_codes or []) if str(c).strip()]
	if not codes:
		frappe.throw(_("Select at least one Item to associate."))

	# Reuses your existing ThingsBoard device lookup + one-way RPC dispatcher
	return send_sorter_rpc(
		host_name=host_name,
		method="associate",
		params={"item_code": codes},
	)


def _apply_associated_list(items_list):
	"""Apply incoming `associated` payload: [{"item_code": "...", "target": "<udid>"}]"""
	seen_at = now_datetime()
	applied = []
	skipped = []

	for entry in items_list or []:
		if not isinstance(entry, dict):
			continue
		item_code = (entry.get("item_code") or "").strip()
		udid = (entry.get("target") or entry.get("udid") or "").strip()

		if not udid or not item_code:
			skipped.append({"entry": entry, "reason": "missing_item_or_target"})
			continue

		if not frappe.db.exists("Item", item_code):
			skipped.append({"entry": entry, "reason": "unknown_item_code"})
			continue

		if frappe.db.exists("USC Container", udid):
			doc = frappe.get_doc("USC Container", udid)
		else:
			doc = frappe.new_doc("USC Container")
			doc.udid = udid

		doc.item_code = item_code
		doc.last_seen = seen_at
		doc.save(ignore_permissions=True)
		applied.append({"udid": udid, "item_code": item_code})

	return applied, skipped

def _rpc_dedup_key(device_name, method, params):
	site = getattr(frappe.local, "site", "default")
	canonical = json.dumps(
		{
			"device_name": (device_name or "").strip(),
			"method": (method or "").strip(),
			"params": params or {},
		},
		sort_keys=True,
		separators=(",", ":"),
	)
	digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
	return f"{site}:usc_sorter:rpc_dedup:{digest}"


def _claim_rpc_dedup(device_name, method, params, ttl_seconds=120):
	"""Return True if this payload has not been seen within ttl_seconds."""
	cache = frappe.cache()
	key = _rpc_dedup_key(device_name, method, params)
	marker = {"status": "in_flight"}

	try:
		return bool(cache.set(key, json.dumps(marker), nx=True, ex=int(ttl_seconds)))
	except TypeError:
		if cache.get_value(key):
			return False
		cache.set_value(key, json.dumps(marker), expires_in_sec=int(ttl_seconds))
		return True


def _store_rpc_dedup_result(device_name, method, params, result, ttl_seconds=300):
	cache = frappe.cache()
	key = _rpc_dedup_key(device_name, method, params)
	cache.set_value(key, json.dumps(result), expires_in_sec=int(ttl_seconds))


def _release_rpc_dedup(device_name, method, params):
	"""Release the key only if processing failed before commit so retries can recover."""
	cache = frappe.cache()
	key = _rpc_dedup_key(device_name, method, params)
	cache.delete_value(key)


@frappe.whitelist()
def handle_tb_rpc():
	"""Entry point for incoming ESP32 RPCs routed from ThingsBoard Rule Chain."""
	payload = frappe.request.get_json(silent=True) or {}
	if not isinstance(payload, dict) or not payload:
		payload = {k: v for k, v in dict(frappe.form_dict or {}).items() if k != "cmd"}

	device_name = (payload.get("device_name") or payload.get("deviceName") or "").strip()
	method = (payload.get("method") or "").strip()
	params = payload.get("params") or {}
	if isinstance(params, str):
		params = frappe.parse_json(params)

	if method not in ("associated", "picked", "placed"):
		frappe.throw(_("Unsupported incoming RPC method: {0}").format(method))

	dedup_key = _rpc_dedup_key(device_name, method, params)
	if not _claim_rpc_dedup(device_name, method, params, ttl_seconds=120):
		cached = frappe.cache().get_value(dedup_key)
		cached_result = frappe.parse_json(cached) if isinstance(cached, str) else cached
		return {
			"status": "duplicate_ignored",
			"method": method,
			"host": _resolve_sorter_host(device_name),
			"previous_result": cached_result,
		}

	try:
		if method == "associated":
			items_list = params.get("list") or []
			applied, skipped = _apply_associated_list(items_list)
			host_name = _resolve_sorter_host(device_name)
			shared_sync = (
				sync_association_to_tb_shared_attributes(host_name) if host_name else None
			)
			frappe.db.commit()
			result = {
				"status": "empty" if not items_list else "ok",
				"method": "associated",
				"host": host_name,
				"applied": applied,
				"skipped": skipped,
				"shared_sync": shared_sync,
			}
		else:
			result = _handle_stock_rpc(method, params)
			frappe.db.commit()

		_store_rpc_dedup_result(device_name, method, params, result, ttl_seconds=300)
		return result
	except Exception:
		frappe.db.rollback()
		_release_rpc_dedup(device_name, method, params)
		raise


def _get_host_association_list(host_name):
	"""Return [{"udid": "...", "item_code": "..."}] for containers seen on host_name."""
	rows = frappe.get_all(
		"USC Container",
		filters={"current_host": host_name, "disabled": 0},
		fields=["name", "udid", "item_code"],
		order_by="udid asc",
		ignore_permissions=True,
	)
	assoc = []
	for r in rows:
		udid = (r.get("udid") or r.get("name") or "").strip()
		item_code = (r.get("item_code") or "").strip()
		if udid and item_code:
			assoc.append({"udid": udid, "item_code": item_code})
	return assoc


def sync_association_to_tb_shared_attributes(host_name, previous_host=None):
	"""Push current associations to host_name, and refresh previous_host if a container moved."""
	hosts_to_sync = []
	for h in (host_name, previous_host):
		if h and h not in hosts_to_sync:
			hosts_to_sync.append(h)

	results = {}
	tb_url, headers = _tb_client_config()

	for target_host in hosts_to_sync:
		device_name = _resolve_tb_device_name(target_host)
		tb_device_id = _lookup_tb_device_id(tb_url, headers, device_name)
		association = _get_host_association_list(target_host)

		resp = requests.post(
			f"{tb_url}/api/plugins/telemetry/DEVICE/{tb_device_id}/SHARED_SCOPE",
			headers=headers,
			data=json.dumps({"association": association}),
			timeout=10,
		)
		if not resp.ok:
			frappe.throw(
				_("ThingsBoard shared attribute sync failed for {0} ({1}): {2}").format(
					target_host, resp.status_code, resp.text[:300]
				)
			)

		results[target_host] = {
			"device_name": device_name,
			"tb_device_id": tb_device_id,
			"count": len(association),
		}

	return results

@frappe.whitelist()
def unassociate_containers(udids):
	"""Clear item_code on selected USC Container records and sync TB shared attributes."""
	if isinstance(udids, str):
		udids = frappe.parse_json(udids)

	container_ids = [str(u).strip() for u in (udids or []) if str(u).strip()]
	if not container_ids:
		frappe.throw(_("Select at least one USC Container to unassociate."))

	affected_hosts = []
	updated = []
	skipped = []

	for udid in container_ids:
		if not frappe.db.exists("USC Container", udid):
			skipped.append({"udid": udid, "reason": "not_found"})
			continue

		doc = frappe.get_doc("USC Container", udid)
		host_name = doc.current_host
		if host_name and host_name not in affected_hosts:
			affected_hosts.append(host_name)

		doc.item_code = None
		if doc.meta.has_field("item_name"):
			doc.item_name = None
		doc.save(ignore_permissions=True)
		updated.append(udid)

	frappe.db.commit()

	shared_sync = {}
	for host_name in affected_hosts:
		shared_sync[host_name] = sync_association_to_tb_shared_attributes(host_name)

	return {
		"status": "ok",
		"updated": updated,
		"skipped": skipped,
		"shared_sync": shared_sync,
	}

def _normalize_confirmed_list(items_list):
	"""Deduplicate confirmed {item_code, target, quantity?} entries while preserving order."""
	confirmed = []
	seen = set()

	for entry in items_list or []:
		if not isinstance(entry, dict):
			continue
		item_code = (entry.get("item_code") or "").strip()
		udid = (entry.get("target") or entry.get("udid") or "").strip()
		if not item_code:
			continue

		key = (item_code, udid)
		if key in seen:
			continue
		seen.add(key)

		normalized = {"item_code": item_code, "target": udid}
		if entry.get("quantity") is not None:
			normalized["quantity"] = frappe.utils.flt(entry.get("quantity"))
		confirmed.append(normalized)

	return confirmed


def _clone_stock_entry_with_rows(source_se, rows, submit_doc=False):
	"""Create a new Stock Entry from source_se containing only the specified item rows."""
	if not rows:
		frappe.throw(_("Cannot create Stock Entry {0} with zero items.").format(source_se.name))

	new_se = frappe.copy_doc(source_se)
	new_se.set("items", [])

	strip_fields = {
		"name",
		"owner",
		"creation",
		"modified",
		"modified_by",
		"docstatus",
		"parent",
		"parentfield",
		"parenttype",
		"idx",
	}

	for row in rows:
		row_dict = row.as_dict() if hasattr(row, "as_dict") else dict(row)
		for field in strip_fields:
			row_dict.pop(field, None)
		new_se.append("items", row_dict)

	new_se.insert(ignore_permissions=True)
	if submit_doc:
		new_se.submit()
	return new_se


def _handle_stock_rpc(method, params):
	"""Reconcile picked/placed RPCs; full match submits, partial splits into submitted + draft."""
	stock_entry_name = (params.get("stock_entry") or "").strip()
	if not stock_entry_name or not frappe.db.exists("Stock Entry", stock_entry_name):
		frappe.throw(_("Unknown Stock Entry: {0}").format(stock_entry_name))

	se = frappe.get_doc("Stock Entry", stock_entry_name)
	confirmed = _normalize_confirmed_list(params.get("list") or [])
	confirmed_codes = {row["item_code"] for row in confirmed}

	requested_codes = [row.item_code for row in se.items if row.item_code]
	requested_set = set(requested_codes)

	missing_codes = [code for code in requested_codes if code not in confirmed_codes]
	extra_codes = sorted(confirmed_codes - requested_set)

	cache_key = f"usc_sorter:rpc_ack:{method}:{stock_entry_name}"
	snapshot = {
		"method": method,
		"confirmed": confirmed,
		"confirmed_codes": sorted(confirmed_codes),
		"missing_codes": missing_codes,
		"extra_codes": extra_codes,
	}
	frappe.cache().set_value(cache_key, snapshot, expires_in_sec=86400)

	if se.docstatus != 0:
		return {
			"status": "already_processed",
			"stock_entry": stock_entry_name,
			"docstatus": se.docstatus,
			"missing_codes": missing_codes,
			"extra_codes": extra_codes,
		}

	if not confirmed or extra_codes:
		return {
			"status": "partial_hold",
			"stock_entry": stock_entry_name,
			"confirmed_count": len(confirmed),
			"missing_codes": missing_codes,
			"extra_codes": extra_codes,
			"action_required": "Empty confirmation or unexpected items; review in Desk.",
		}

	if not missing_codes:
		se.submit()
		return {
			"status": "submitted",
			"stock_entry": stock_entry_name,
			"confirmed_count": len(confirmed),
		}

	confirmed_rows = [row for row in se.items if row.item_code in confirmed_codes]
	remaining_rows = [row for row in se.items if row.item_code not in confirmed_codes]

	if not confirmed_rows or not remaining_rows:
		return {
			"status": "partial_hold",
			"stock_entry": stock_entry_name,
			"missing_codes": missing_codes,
			"extra_codes": extra_codes,
		}

	submitted_se = _clone_stock_entry_with_rows(se, confirmed_rows, submit_doc=True)
	remaining_se = _clone_stock_entry_with_rows(se, remaining_rows, submit_doc=False)

	frappe.delete_doc("Stock Entry", se.name, ignore_permissions=True, force=True)

	snapshot.update(
		{
			"submitted_stock_entry": submitted_se.name,
			"remaining_stock_entry": remaining_se.name,
			"original_deleted": stock_entry_name,
		}
	)
	frappe.cache().set_value(cache_key, snapshot, expires_in_sec=86400)

	return {
		"status": "split_submitted",
		"source_stock_entry": stock_entry_name,
		"submitted_stock_entry": submitted_se.name,
		"remaining_stock_entry": remaining_se.name,
		"confirmed_count": len(confirmed_rows),
		"remaining_count": len(remaining_rows),
		"missing_codes": missing_codes,
	}


@frappe.whitelist()
def submit_partial_stock_entry(
	stock_entry_name,
	confirmed_item_codes=None,
	mode="split_new",
):
	"""Default to splitting a draft Stock Entry into (1) submitted confirmed and (2) draft remainder."""
	if not stock_entry_name or not frappe.db.exists("Stock Entry", stock_entry_name):
		frappe.throw(_("Unknown Stock Entry: {0}").format(stock_entry_name))

	se = frappe.get_doc("Stock Entry", stock_entry_name)
	if se.docstatus != 0:
		frappe.throw(_("Stock Entry {0} is not in Draft state.").format(stock_entry_name))

	if isinstance(confirmed_item_codes, str):
		confirmed_item_codes = frappe.parse_json(confirmed_item_codes)

	confirmed_set = {str(c).strip() for c in (confirmed_item_codes or []) if str(c).strip()}
	if not confirmed_set:
		frappe.throw(_("At least one confirmed item_code is required to submit."))

	confirmed_rows = [row for row in se.items if row.item_code in confirmed_set]
	remaining_rows = [row for row in se.items if row.item_code not in confirmed_set]

	if not confirmed_rows:
		frappe.throw(
			_("None of the confirmed items match rows in {0}.").format(stock_entry_name)
		)

	if mode == "trim_and_submit":
		se.set("items", [])
		for row in confirmed_rows:
			se.append("items", row.as_dict())
		se.save()
		se.submit()
		frappe.db.commit()
		return {
			"status": "submitted_partial",
			"stock_entry": se.name,
			"submitted_count": len(confirmed_rows),
		}

	submitted_se = _clone_stock_entry_with_rows(se, confirmed_rows, submit_doc=True)

	remaining_name = None
	if remaining_rows:
		remaining_se = _clone_stock_entry_with_rows(se, remaining_rows, submit_doc=False)
		remaining_name = remaining_se.name

	frappe.delete_doc("Stock Entry", se.name, ignore_permissions=True, force=True)
	frappe.db.commit()

	return {
		"status": "split_submitted",
		"source_stock_entry": stock_entry_name,
		"submitted_stock_entry": submitted_se.name,
		"remaining_stock_entry": remaining_name,
		"submitted_count": len(confirmed_rows),
		"remaining_count": len(remaining_rows),
	}


@frappe.whitelist()
def get_associated_targets(item_codes, host_name=None):
	"""Map item_code -> list of active USC Container UDIDs from doctype_defs schema."""
	if isinstance(item_codes, str):
		item_codes = frappe.parse_json(item_codes)

	codes = [str(c).strip() for c in (item_codes or []) if str(c).strip()]
	if not codes:
		return {}

	filters = {"item_code": ["in", codes], "disabled": 0}
	if host_name:
		filters["current_host"] = host_name

	rows = frappe.get_all(
		"USC Container",
		filters=filters,
		fields=["name", "udid", "item_code", "current_host"],
		order_by="modified desc",
		ignore_permissions=True,
	)

	mapping = {}
	for r in rows:
		code = (r.get("item_code") or "").strip()
		udid = (r.get("udid") or r.get("name") or "").strip()
		if code and udid:
			mapping.setdefault(code, []).append(udid)
	return mapping