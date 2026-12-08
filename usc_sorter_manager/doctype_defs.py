"""Declarative definitions of the custom DocTypes created by setup.create_doctypes()."""

from frappe import _

MODULE = "USC Sorter Manager"


def _perms():
	full = {"read": 1, "write": 1, "create": 1, "delete": 1, "report": 1, "export": 1, "share": 1}
	staff = {"read": 1, "write": 1, "create": 1, "report": 1}
	return [
		{"role": "System Manager", **full},
		{"role": "Manufacturing Manager", **staff},
		{"role": "Stock Manager", **staff},
	]


USC_SORTER_HOST = {
	"name": "USC Sorter Host",
	"module": MODULE,
	"custom": 1,
	"autoname": "field:workstation",
	"track_changes": 1,
	"sort_field": "modified",
	"sort_order": "DESC",
	"fields": [
		# Identity
		{
			"fieldname": "workstation",
			"label": "Workstation",
			"fieldtype": "Link",
			"options": "Workstation",
			"reqd": 1,
			"unique": 1,
			"set_only_once": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"description": _('Must be a Workstation with Workstation Type "USC Sorter Host".'),
			"link_filters": '[["Workstation", "workstation_type", "=" , "USC Sorter Host"]]',
		},
		{
			"fieldname": "host_udid",
			"label": "Host UDID",
			"fieldtype": "Data",
			"unique": 1,
			"read_only": 1,
			"in_list_view": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "status",
			"label": "Status",
			"fieldtype": "Select",
			"options": "Pending Registration\nOnline\nOffline\nDisabled",
			"default": "Pending Registration",
			"in_list_view": 1,
			"in_standard_filter": 1,
		},
		{"fieldname": "session_user", "label": "Session User", "fieldtype": "Link", "options": "User"},
		{
			"fieldname": "warehouse",
			"label": "Warehouse",
			"fieldtype": "Link",
			"options": "Warehouse",
			"fetch_from": "current_host.warehouse",
			"read_only": 1,
		},
		# Connection info (written by the device API)
		{"fieldname": "connection_section", "label": "Connection", "fieldtype": "Section Break"},
		{
			"fieldname": "last_seen",
			"label": "Last Seen",
			"fieldtype": "Datetime",
			"read_only": 1,
			"no_copy": 1,
		},
		{"fieldname": "last_ip", "label": "Last IP", "fieldtype": "Data", "read_only": 1, "no_copy": 1},
		{
			"fieldname": "firmware_version",
			"label": "Firmware Version",
			"fieldtype": "Data",
			"read_only": 1,
			"no_copy": 1,
		},
		# Security (only hashes are stored, never the plain token or code)
		{
			"fieldname": "security_section",
			"label": "Security",
			"fieldtype": "Section Break",
			"collapsible": 1,
		},
		{
			"fieldname": "token_issued_on",
			"label": "Token Issued On",
			"fieldtype": "Datetime",
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "token_hash",
			"label": "Token Hash",
			"fieldtype": "Data",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
		},
		{
			"fieldname": "registration_code_hash",
			"label": "Registration Code Hash",
			"fieldtype": "Data",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
			"print_hide": 1,
		},
		{
			"fieldname": "registration_code_expiry",
			"label": "Registration Code Expiry",
			"fieldtype": "Datetime",
			"hidden": 1,
			"read_only": 1,
			"no_copy": 1,
		},
	],
	"permissions": _perms(),
}

USC_CONTAINER = {
	"name": "USC Container",
	"module": MODULE,
	"custom": 1,
	"autoname": "field:udid",
	"title_field": "container_label",
	"show_title_field_in_link": 1,
	"search_fields": "container_label,item_code",
	"track_changes": 1,
	"sort_field": "modified",
	"sort_order": "DESC",
	"fields": [
		{
			"fieldname": "udid",
			"label": "UDID",
			"fieldtype": "Data",
			"reqd": 1,
			"unique": 1,
			"set_only_once": 1,
			"in_list_view": 1,
		},
		{"fieldname": "container_label", "label": "Label", "fieldtype": "Data", "in_list_view": 1},
		{
			"fieldname": "item_code",
			"label": "Item",
			"fieldtype": "Link",
			"options": "Item",
			"in_list_view": 1,
			"in_standard_filter": 1,
		},
		{
			"fieldname": "item_name",
			"label": "Item Name",
			"fieldtype": "Data",
			"fetch_from": "item_code.item_name",
			"read_only": 1,
			"in_list_view": 1,
		},
		{
			"fieldname": "warehouse",
			"label": "Warehouse",
			"fieldtype": "Link",
			"options": "Warehouse",
			"fetch_from": "current_host.warehouse",
			"read_only": 1,
		},
		{"fieldname": "location_section", "label": "Location", "fieldtype": "Section Break"},
		# Containers are hot-pluggable, so this is only "where it was last seen", not ownership.
		{
			"fieldname": "current_host",
			"label": "Current Host",
			"fieldtype": "Link",
			"options": "USC Sorter Host",
			"read_only": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
		},
		{
			"fieldname": "last_seen",
			"label": "Last Seen",
			"fieldtype": "Datetime",
			"read_only": 1,
			"no_copy": 1,
		},
		{"fieldname": "pick_section", "label": "Pick To Light", "fieldtype": "Section Break"},
		{
			"fieldname": "led_state",
			"label": "LED State",
			"fieldtype": "Select",
			"options": "Off\nOn\nBlink",
			"default": "Off",
		},
		{"fieldname": "disabled", "label": "Disabled", "fieldtype": "Check"},
	],
	"permissions": _perms(),
}

USC_SORTER_SETTINGS = {
	"name": "USC Sorter Settings",
	"module": MODULE,
	"custom": 1,
	"issingle": 1,
	"fields": [
		{
			"fieldname": "thingsboard_url",
			"label": "ThingsBoard URL",
			"fieldtype": "Data",
			"default": "https://eu.thingsboard.cloud",
			"reqd": 1,
		},
		{
			"fieldname": "api_key",
			"label": "Thingsboard User API Key",
			"fieldtype": "Password",
			"reqd": 1,
			"description": "Insert an API Key from your Thingsboard User Details",
		},
		{
			"fieldname": "erpnext_url",
			"label": "ERPNext URL",
			"fieldtype": "Data",
			"read_only": 1,
			"description": "This should be your ERPNext Website URL. Copy and paste this into your Thingsboard User Server Attributes, naming it \"ERPNext URL\".",
		},
		{
			"fieldname": "erpnext_api_key",
			"label": "ERPNext API Key",
			"fieldtype": "Data",
			"read_only": 1,
			"description": "Read-only generated API Key for USC Sorter Ingest. Copy and paste this into your Thingsboard User Server Attributes, naming it \"ERPNext API Key\".",
		},
		{
			"fieldname": "erpnext_api_secret",
			"label": "ERPNext API Secret",
			"fieldtype": "Data",
			"read_only": 1,
			"description": "Read-only generated API Secret for USC Sorter Ingest. Copy and paste this into your Thingsboard User Server Attributes, naming it \"ERPNext API Secret\".",
		},
	],
	"permissions": [
		{
			"role": "System Manager",
			"read": 1,
			"write": 1,
			"create": 1,
			"delete": 1,
		}
	],
}

# Order matters: USC Container links to USC Sorter Host.
DOCTYPES = [USC_SORTER_SETTINGS, USC_SORTER_HOST, USC_CONTAINER]

PAGES = [
	{
		"name": "usc-dashboard",
		"page_name": "usc-dashboard",
		"title": "USC Sorter Dashboard",
		"module": MODULE,
		"standard": "No",
		"roles": [{"role": "System Manager"}, {"role": "Manufacturing Manager"}, {"role": "Stock Manager"}],
	},
	{
		"name": "led-rpc-test",
		"page_name": "led-rpc-test",
		"title": "LED RPC Testing",
		"module": MODULE,
		"standard": "No",
		"roles": [{"role": "System Manager"}, {"role": "Manufacturing Manager"}],
	},
	{
		"name": "device-claim",
		"page_name": "device-claim",
		"title": "USC Device Claim",
		"module": MODULE,
		"standard": "No",
		"roles": [{"role": "System Manager"}, {"role": "Manufacturing Manager"}, {"role": "Stock Manager"}],
	},
]

NAV_ITEMS = [
	{"label": "USC Dashboard", "target_type": "Page", "link_to": "usc-dashboard", "color": "Blue"},
	{"label": "LED RPC Testing", "target_type": "Page", "link_to": "led-rpc-test", "color": "Blue"},
	{"label": "USC Device Claim", "target_type": "Page", "link_to": "device-claim", "color": "Blue"},
	{
		"label": "USC Sorter Hosts",
		"target_type": "DocType",
		"link_to": "USC Sorter Host",
		"doc_view": "List",
		"color": "Grey",
	},
	{
		"label": "USC Containers",
		"target_type": "DocType",
		"link_to": "USC Container",
		"doc_view": "List",
		"color": "Grey",
	},
	{
		"label": "USC Sorter Settings",
		"target_type": "DocType",
		"link_to": "USC Sorter Settings",
		"color": "Grey",
	},
]