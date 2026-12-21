import hashlib
import json
import uuid
from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.utils import now_datetime

# Registry array mapping 5th-8th hex chars from MSB -> container chip/type label
CONTAINER_TYPE_REGISTRY = {
	"0085": "ATtiny85",
}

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
        ).insert()

    if not frappe.db.exists("Workstation", device_name):
        ws = frappe.get_doc(
            {
                "doctype": "Workstation",
                "workstation_name": device_name,
                "workstation_type": host_type,
            }
        )
        ws.insert()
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
        doc.insert()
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


def _get_host_warehouse(host_name):
	if not host_name or not frappe.db.exists("USC Sorter Host", host_name):
		return None
	return frappe.db.get_value("USC Sorter Host", host_name, "warehouse")


def _upsert_container(udid, host_name, seen_at, warehouse=None):
	created = False

	if frappe.db.exists("USC Container", udid):
		doc = frappe.get_doc("USC Container", udid)
	else:
		doc = frappe.new_doc("USC Container")
		doc.udid = udid
		created = True

	if host_name:
		doc.current_host = host_name
		doc.warehouse = warehouse
	elif doc.meta.has_field("warehouse") and not doc.current_host:
		doc.warehouse = None

	doc.last_seen = seen_at

	if created:
		doc.label = build_container_label(udid)
		doc.insert()
	else:
		doc.save()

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
	host_warehouse = _get_host_warehouse(host_name) if (host_name and is_online) else None
	created_list = []
	updated_list = []
	detached_list = []
	previous_hosts = set()
	should_sync_shared = False

	if "containers" in attributes:
		should_sync_shared = True
		raw_containers = attributes.get("containers", "")
		if isinstance(raw_containers, list):
			udids = [str(x).strip() for x in raw_containers if str(x).strip()]
		elif isinstance(raw_containers, str):
			udids = [part.strip() for part in raw_containers.split(",") if part.strip()]
		else:
			udids = []

		reported_set = set(udids)
		active_host = host_name if is_online else None

		for udid in udids:
			prev_host = (
				frappe.db.get_value("USC Container", udid, "current_host")
				if frappe.db.exists("USC Container", udid)
				else None
			)
			if prev_host and prev_host != active_host:
				previous_hosts.add(prev_host)

			doc_name, was_created = _upsert_container(
				udid=udid,
				host_name=active_host,
				seen_at=seen_at,
				warehouse=host_warehouse,
			)
			if was_created:
				created_list.append(doc_name)
			else:
				updated_list.append(doc_name)

		if host_name and frappe.utils.sbool(detach_on_offline):
			host_containers = frappe.get_all(
				"USC Container",
				filters={"current_host": host_name},
				fields=["name", "udid"],
			)
			for row in host_containers:
				cname = row.get("name")
				udid = (row.get("udid") or cname or "").strip()
				if not is_online or udid not in reported_set:
					frappe.db.set_value(
						"USC Container",
						cname,
						{"current_host": None, "warehouse": None},
						update_modified=False,
					)
					detached_list.append(cname)

	frappe.db.commit()

	shared_sync = None
	if should_sync_shared and host_name:
		hosts_to_sync = [host_name] + [h for h in sorted(previous_hosts) if h != host_name]
		shared_sync = {}
		for target_host in hosts_to_sync:
			try:
				shared_sync[target_host] = sync_association_to_tb_shared_attributes(target_host)
			except Exception as exc:
				frappe.log_error(
					title="USC Sorter Telemetry Shared Sync Error",
					message=frappe.get_traceback(),
				)
				shared_sync[target_host] = {"error": str(exc)}

	return {
		"status": "ok",
		"deviceName": device_name,
		"event": event_type,
		"host": host_name,
		"host_status": host_status,
		"created": created_list,
		"updated": updated_list,
		"detached": detached_list,
		"shared_sync": shared_sync,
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
	auto_split=True,
):
	"""Serialized per-host RPC sender. Splits draft Stock Entry only when partial items remain."""
	if not host_name:
		frappe.throw(_("host_name is required."))

	if isinstance(params, str):
		params = frappe.parse_json(params)
	params = dict(params or {})

	attempt = int(_attempt or 0)
	max_retries = int(max_retries or 0)
	should_split = frappe.utils.sbool(auto_split)

	split_stock_entry = params.get("split_stock_entry")
	source_stock_entry = params.get("source_stock_entry")
	original_kept_as_draft = bool(params.get("original_kept_as_draft"))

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
			params=params,
			timeout=timeout,
			lock_ttl=lock_ttl,
			retry_delay=retry_delay,
			max_retries=max_retries,
			_attempt=attempt + 1,
			auto_split=False,
			at_front=False,
		)
		return {
			"status": "queued",
			"host": host_name,
			"method": method,
			"attempt": attempt + 1,
			"retry_in_seconds": delay,
			"stock_entry": params.get("stock_entry"),
			"split_stock_entry": split_stock_entry,
			"source_stock_entry": source_stock_entry,
			"original_kept_as_draft": original_kept_as_draft,
		}

	try:
		if (
			attempt == 0
			and should_split
			and (method or "").strip().lower() in ("pick", "place")
			and not params.get("_already_split")
		):
			source_name = (params.get("stock_entry") or "").strip()
			if source_name and frappe.db.exists("Stock Entry", source_name):
				host_wh = params.get("host_warehouse") or _get_host_warehouse(host_name)
				rpc_action = params.get("action") or method
				target_name, kept_source_name, kept_draft, did_split = _split_stock_entry_for_dispatch(
					source_name,
					params.get("list") or [],
					action=rpc_action,
					host_warehouse=host_wh,
				)
				source_stock_entry = kept_source_name or source_name
				split_stock_entry = target_name if did_split else None
				original_kept_as_draft = kept_draft
				params["source_stock_entry"] = source_stock_entry
				params["split_stock_entry"] = split_stock_entry
				params["original_kept_as_draft"] = original_kept_as_draft
				params["stock_entry"] = target_name
				params["_already_split"] = True

		result = _dispatch_sorter_rpc_now(
			host_name=host_name,
			method=method,
			params=params,
			timeout=int(timeout),
		)
		result["attempt"] = attempt
		result["stock_entry"] = params.get("stock_entry")
		result["split_stock_entry"] = split_stock_entry
		result["source_stock_entry"] = source_stock_entry
		result["original_kept_as_draft"] = original_kept_as_draft
		return result
	finally:
		_release_host_rpc_lock(host_name, token)

def _row_warehouse(se, row, action):
	if (action or "").strip().lower() == "place":
		return (row.t_warehouse or se.to_warehouse or "").strip()
	return (row.s_warehouse or se.from_warehouse or "").strip()


def _split_stock_entry_for_dispatch(source_stock_entry_name, items_list, action="pick", host_warehouse=None):
	"""Clone matching item+warehouse rows into a new Draft Stock Entry; keep mismatches in source."""
	source_se = frappe.get_doc("Stock Entry", source_stock_entry_name)
	if source_se.docstatus != 0:
		return source_se.name, source_se.name, False, False

	targeted_pairs = set()
	targeted_codes = set()
	allowed_warehouses = set()

	if host_warehouse and str(host_warehouse).strip():
		allowed_warehouses.add(str(host_warehouse).strip())

	for entry in items_list or []:
		if not isinstance(entry, dict):
			continue
		code = (entry.get("item_code") or "").strip()
		if not code:
			continue
		wh = (entry.get("warehouse") or "").strip()
		targeted_codes.add(code)
		if wh:
			allowed_warehouses.add(wh)
			targeted_pairs.add((code, wh))

	if not targeted_codes:
		return source_se.name, source_se.name, False, False

	def is_row_targeted(row):
		code = (row.item_code or "").strip()
		if code not in targeted_codes:
			return False
		row_wh = _row_warehouse(source_se, row, action)
		if targeted_pairs:
			return (code, row_wh) in targeted_pairs
		if allowed_warehouses and row_wh:
			return row_wh in allowed_warehouses
		return True

	split_rows = [row for row in source_se.items if is_row_targeted(row)]
	remaining_rows = [row for row in source_se.items if not is_row_targeted(row)]

	if not split_rows:
		return source_se.name, source_se.name, False, False

	if not remaining_rows:
		return source_se.name, source_se.name, True, False

	split_se = _clone_stock_entry_with_rows(source_se, split_rows, submit_doc=False)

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
	source_se.set("items", [])
	for row in remaining_rows:
		row_dict = row.as_dict() if hasattr(row, "as_dict") else dict(row)
		for field in strip_fields:
			row_dict.pop(field, None)
		source_se.append("items", row_dict)
	source_se.save(ignore_permissions=True)

	frappe.cache().set_value(
		f"usc_sorter:split_map:{source_stock_entry_name}",
		split_se.name,
		expires_in_sec=86400,
	)

	frappe.db.commit()
	return split_se.name, source_se.name, True, True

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
		doc.save()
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

			affected_names = list(
				dict.fromkeys(
					n
					for n in (
						result.get("source_stock_entry"),
						result.get("stock_entry"),
						result.get("submitted_stock_entry"),
						result.get("remaining_stock_entry"),
						params.get("stock_entry"),
					)
					if n
				)
			)

			event_payload = {
				"method": method,
				"status": result.get("status"),
				"stock_entry": result.get("stock_entry") or params.get("stock_entry"),
				"source_stock_entry": result.get("source_stock_entry"),
				"submitted_stock_entry": result.get("submitted_stock_entry"),
				"remaining_stock_entry": result.get("remaining_stock_entry"),
				"affected_stock_entries": affected_names,
			}

			# Doc room (works when client subscribes to Stock Entry doc updates)
			for se_name in affected_names:
				frappe.publish_realtime(
					event="usc_sorter_stock_rpc_updated",
					message={**event_payload, "target_stock_entry": se_name},
					doctype="Stock Entry",
					docname=se_name,
					after_commit=True,
				)

			# Site-wide fallback (catches users on the form even if ToDo/doc-room isn't joined)
			frappe.publish_realtime(
				event="usc_sorter_stock_rpc_updated",
				message=event_payload,
				after_commit=True,
			)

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
	)
	assoc = []
	for r in rows:
		udid = (r.get("udid") or r.get("name") or "").strip()
		item_code = (r.get("item_code") or "").strip()
		if udid and item_code:
			assoc.append({"udid": udid, "item_code": item_code})
	return assoc


SHARED_SYNC_ALLOWED_STATUSES = ("Online", "Offline")


def sync_association_to_tb_shared_attributes(host_name, previous_host=None):
	"""Push current associations to Online/Offline hosts, omitting Pending/Disabled."""
	hosts_to_sync = []
	for h in (host_name, previous_host):
		if h and h not in hosts_to_sync:
			hosts_to_sync.append(h)

	results = {}
	tb_url = None
	headers = None

	for target_host in hosts_to_sync:
		if not frappe.db.exists("USC Sorter Host", target_host):
			results[target_host] = {"skipped": True, "reason": "not_found"}
			continue

		host_status = (frappe.db.get_value("USC Sorter Host", target_host, "status") or "").strip()
		if host_status not in SHARED_SYNC_ALLOWED_STATUSES:
			results[target_host] = {
				"skipped": True,
				"reason": "status_not_allowed",
				"status": host_status,
			}
			continue

		if tb_url is None or headers is None:
			tb_url, headers = _tb_client_config()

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
			"status": host_status,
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
		doc.save()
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


def _copy_stock_entry_assignments(source_name, target_name):
	"""Copy open ToDo assignments from source Stock Entry to cloned Stock Entry."""
	todos = frappe.get_all(
		"ToDo",
		filters={
			"reference_type": "Stock Entry",
			"reference_name": source_name,
			"status": ("!=", "Cancelled"),
		},
		fields=["allocated_to", "assigned_by", "description", "priority", "date", "status"],
	)
	if not todos:
		return

	assignees = []
	seen = set()
	for t in todos:
		user = (t.get("allocated_to") or "").strip()
		if user and user not in seen:
			seen.add(user)
			assignees.append(user)

	if not assignees:
		return

	first = todos[0]
	try:
		from frappe.desk.form.assign_to import add as add_assignment

		add_assignment(
			{
				"doctype": "Stock Entry",
				"name": target_name,
				"assign_to": assignees,
				"assigned_by": first.get("assigned_by") or frappe.session.user,
				"description": first.get("description") or "",
				"priority": first.get("priority") or "Medium",
				"date": first.get("date"),
				"bulk_assign": True,
				"re_assign": True,
			}
		)
	except Exception:
		frappe.log_error(
			title="USC Sorter Assignment Copy Fallback",
			message=frappe.get_traceback(),
		)
		for t in todos:
			user = (t.get("allocated_to") or "").strip()
			if not user:
				continue
			exists = frappe.db.exists(
				"ToDo",
				{
					"reference_type": "Stock Entry",
					"reference_name": target_name,
					"allocated_to": user,
					"status": ("!=", "Cancelled"),
				},
			)
			if exists:
				continue
			frappe.get_doc(
				{
					"doctype": "ToDo",
					"allocated_to": user,
					"assigned_by": t.get("assigned_by") or frappe.session.user,
					"reference_type": "Stock Entry",
					"reference_name": target_name,
					"description": t.get("description") or f"Stock Entry {target_name}",
					"priority": t.get("priority") or "Medium",
					"date": t.get("date"),
					"status": "Open",
				}
			).insert(ignore_permissions=True)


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
		"_assign",
	}

	for row in rows:
		row_dict = row.as_dict() if hasattr(row, "as_dict") else dict(row)
		for field in strip_fields:
			row_dict.pop(field, None)
		new_se.append("items", row_dict)

	new_se.insert()
	_copy_stock_entry_assignments(source_se.name, new_se.name)

	if submit_doc:
		new_se.submit()
	return new_se


def _handle_stock_rpc(method, params):
	"""Reconcile picked/placed RPCs against the dispatched (split) Stock Entry and submit on match."""
	raw_name = (params.get("stock_entry") or "").strip()
	stock_entry_name = raw_name

	if not stock_entry_name or not frappe.db.exists("Stock Entry", stock_entry_name):
		mapped_name = (
			(params.get("split_stock_entry") or "").strip()
			or (frappe.cache().get_value(f"usc_sorter:split_map:{raw_name}") or "")
		)
		if isinstance(mapped_name, bytes):
			mapped_name = mapped_name.decode("utf-8", errors="replace")
		mapped_name = str(mapped_name).strip()

		if mapped_name and frappe.db.exists("Stock Entry", mapped_name):
			stock_entry_name = mapped_name
		else:
			frappe.throw(_("Unknown Stock Entry: {0}").format(raw_name))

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
		"requested_stock_entry": raw_name,
		"resolved_stock_entry": stock_entry_name,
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
			"requested_stock_entry": raw_name,
			"docstatus": se.docstatus,
			"missing_codes": missing_codes,
			"extra_codes": extra_codes,
		}

	if not confirmed or extra_codes:
		return {
			"status": "partial_hold",
			"stock_entry": stock_entry_name,
			"requested_stock_entry": raw_name,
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
			"requested_stock_entry": raw_name,
			"confirmed_count": len(confirmed),
		}

	confirmed_rows = [row for row in se.items if row.item_code in confirmed_codes]
	remaining_rows = [row for row in se.items if row.item_code not in confirmed_codes]

	if not confirmed_rows or not remaining_rows:
		return {
			"status": "partial_hold",
			"stock_entry": stock_entry_name,
			"requested_stock_entry": raw_name,
			"missing_codes": missing_codes,
			"extra_codes": extra_codes,
		}

	submitted_se = _clone_stock_entry_with_rows(se, confirmed_rows, submit_doc=True)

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
	se.set("items", [])
	for row in remaining_rows:
		row_dict = row.as_dict() if hasattr(row, "as_dict") else dict(row)
		for field in strip_fields:
			row_dict.pop(field, None)
		se.append("items", row_dict)
	se.save(ignore_permissions=True)

	snapshot.update(
		{
			"submitted_stock_entry": submitted_se.name,
			"remaining_stock_entry": se.name,
			"original_deleted": False,
		}
	)
	frappe.cache().set_value(cache_key, snapshot, expires_in_sec=86400)

	return {
		"status": "split_submitted",
		"source_stock_entry": stock_entry_name,
		"requested_stock_entry": raw_name,
		"submitted_stock_entry": submitted_se.name,
		"remaining_stock_entry": se.name,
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

	frappe.delete_doc("Stock Entry", se.name, force=True)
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
	"""Map item_code -> list of active USC Container UDIDs that currently sit on a host."""
	if isinstance(item_codes, str):
		item_codes = frappe.parse_json(item_codes)

	codes = [str(c).strip() for c in (item_codes or []) if str(c).strip()]
	if not codes:
		return {}

	filters = {
		"item_code": ["in", codes],
		"disabled": 0,
		"current_host": ["=", host_name] if host_name else ["is", "set"],
	}

	rows = frappe.get_all(
		"USC Container",
		filters=filters,
		fields=["name", "udid", "item_code", "current_host"],
		order_by="modified desc",
	)

	mapping = {}
	for r in rows:
		current_host = (r.get("current_host") or "").strip()
		if not current_host:
			continue
		code = (r.get("item_code") or "").strip()
		udid = (r.get("udid") or r.get("name") or "").strip()
		if code and udid:
			mapping.setdefault(code, []).append(udid)
	return mapping

def sync_host_warehouse_to_workstation_and_container(doc, method=None):
	"""Push USC Sorter Host.warehouse to the linked Workstation and active USC Containers."""
	if not doc.workstation:
		return

	ws_meta = frappe.get_meta("Workstation")
	if ws_meta.has_field("warehouse"):
		current_ws_wh = frappe.db.get_value("Workstation", doc.workstation, "warehouse")
		if current_ws_wh != doc.warehouse:
			frappe.db.set_value(
				"Workstation",
				doc.workstation,
				"warehouse",
				doc.warehouse,
				update_modified=False,
			)

	if frappe.db.exists("DocType", "USC Container"):
		container_meta = frappe.get_meta("USC Container")
		if container_meta.has_field("current_host") and container_meta.has_field("warehouse"):
			frappe.db.set_value(
				"USC Container",
				{"current_host": doc.name},
				"warehouse",
				doc.warehouse,
				update_modified=False,
			)

@frappe.whitelist()
def get_hosts_for_stock_entry_rpc(warehouses=None, item_codes=None):
	"""Return USC Sorter Hosts for the given warehouses with container match ratios."""
	if isinstance(warehouses, str):
		warehouses = frappe.parse_json(warehouses)
	if isinstance(item_codes, str):
		item_codes = frappe.parse_json(item_codes)

	wh_list = [str(w).strip() for w in (warehouses or []) if str(w).strip()]
	requested_items = {str(c).strip() for c in (item_codes or []) if str(c).strip()}

	host_filters = {}
	if wh_list:
		host_filters["warehouse"] = ["in", wh_list]

	hosts = frappe.get_all(
		"USC Sorter Host",
		filters=host_filters,
		fields=["name", "workstation", "status", "warehouse"],
		order_by="modified desc",
	)
	if not hosts:
		return []

	host_names = [h["name"] for h in hosts]
	containers = frappe.get_all(
		"USC Container",
		filters={
			"current_host": ["in", host_names],
			"disabled": 0,
		},
		fields=["name", "udid", "current_host", "item_code"],
		order_by="udid asc",
	)

	by_host_items = {name: set() for name in host_names}
	by_host_targets = {name: {} for name in host_names}
	by_host_assoc_count = {name: 0 for name in host_names}

	for c in containers:
		host_name = c.get("current_host")
		item_code = (c.get("item_code") or "").strip()
		udid = (c.get("udid") or c.get("name") or "").strip()
		if not host_name or not item_code:
			continue

		by_host_assoc_count[host_name] += 1
		by_host_items[host_name].add(item_code)
		if udid:
			by_host_targets[host_name].setdefault(item_code, []).append(udid)

	result = []
	for h in hosts:
		name = h["name"]
		host_items = by_host_items.get(name, set())
		matched_unique = len(host_items & requested_items) if requested_items else 0
		assoc_total = by_host_assoc_count.get(name, 0)

		result.append(
			{
				"host_name": name,
				"device_name": h.get("workstation") or name,
				"warehouse": h.get("warehouse"),
				"status": h.get("status"),
				"matched_unique_items": matched_unique,
				"associated_containers": assoc_total,
				"ratio_label": f"{matched_unique}/{assoc_total}",
				"targets_by_item": by_host_targets.get(name, {}),
			}
		)

	result.sort(
		key=lambda row: (
			-row["matched_unique_items"],
			0 if row["status"] == "Online" else 1,
			row["host_name"],
		)
	)
	return result

def build_container_label(udid: str) -> str:
	raw = (udid or "").strip()
	if not raw:
		return ""

	type_code = raw[4:8].upper() if len(raw) >= 8 else ""
	chip_type = CONTAINER_TYPE_REGISTRY.get(type_code, "Other")

	if len(raw) >= 10:
		suffix = raw[-10:-2] if len(raw) > 10 else raw[-8:]
	else:
		suffix = raw
	suffix = suffix.upper()

	return f"{chip_type} {suffix}".strip()

def sync_container_association_on_update(doc, method=None):
	"""Sync ThingsBoard shared attributes when a USC Container's item_code or host changes."""
	prev = doc.get_doc_before_save()
	prev_host = (prev.current_host or "").strip() if prev else None
	curr_host = (doc.current_host or "").strip() or None

	item_changed = not prev or (prev.item_code or "").strip() != (doc.item_code or "").strip()
	disabled_changed = (
		not prev
		or bool(getattr(prev, "disabled", 0)) != bool(getattr(doc, "disabled", 0))
	)
	host_changed = prev_host != curr_host

	if not (item_changed or disabled_changed or host_changed):
		return

	hosts_to_sync = []
	for h in (curr_host, prev_host):
		if h and h not in hosts_to_sync:
			hosts_to_sync.append(h)

	if not hosts_to_sync:
		return

	def _push_after_commit():
		for host_name in hosts_to_sync:
			try:
				sync_association_to_tb_shared_attributes(host_name)
			except Exception:
				frappe.log_error(
					title="USC Container Shared Attribute Sync Error",
					message=frappe.get_traceback(),
				)

	frappe.db.after_commit.add(_push_after_commit)

def _sync_hosts_for_item_codes(item_codes):
	codes = [str(c).strip() for c in (item_codes or []) if str(c).strip()]
	if not codes or not frappe.db.exists("DocType", "USC Container"):
		return

	rows = frappe.get_all(
		"USC Container",
		filters={
			"item_code": ["in", codes],
			"disabled": 0,
			"current_host": ["is", "set"],
		},
		fields=["current_host"],
		distinct=True,
	)
	hosts = []
	for r in rows:
		host_name = (r.get("current_host") or "").strip()
		if host_name and host_name not in hosts:
			hosts.append(host_name)

	if not hosts:
		return

	def _push_after_commit():
		for host_name in hosts:
			try:
				sync_association_to_tb_shared_attributes(host_name)
			except Exception:
				frappe.log_error(
					title="USC Item Shared Attribute Sync Error",
					message=frappe.get_traceback(),
				)

	frappe.db.after_commit.add(_push_after_commit)


def sync_item_association_on_update(doc, method=None):
	"""Sync ThingsBoard shared attributes for hosts holding containers of this Item."""
	prev = doc.get_doc_before_save()
	if not prev:
		return

	watched_fields = ("item_name", "disabled")
	changed = any(
		getattr(prev, f, None) != getattr(doc, f, None)
		for f in watched_fields
		if doc.meta.has_field(f)
	)
	if not changed:
		return

	_sync_hosts_for_item_codes([doc.name])


def sync_item_association_on_rename(doc, method=None, old_name=None, new_name=None, merge=False):
	"""Refresh shared attributes when an Item code is renamed/merged."""
	_sync_hosts_for_item_codes([old_name or doc.name, new_name or doc.name])