frappe.provide("usc_sorter.stock_entry");

const PICK_STOCK_ENTRY_TYPES = new Set([
	"Material Issue",
	"Material Transfer",
	"Material Transfer for Manufacture",
	"Repack",
	"Send to Subcontractor",
	"Return Raw Material to Customer",
]);

const PLACE_STOCK_ENTRY_TYPES = new Set([
	"Manufacture",
	"Disassemble",
	"Receive from Customer",
	"Material Receipt",
]);

function resolve_sorter_action(stock_entry_type) {
	if (!stock_entry_type) {
		return null;
	}
	if (PICK_STOCK_ENTRY_TYPES.has(stock_entry_type)) {
		return "pick";
	}
	if (PLACE_STOCK_ENTRY_TYPES.has(stock_entry_type)) {
		return "place";
	}
	return null;
}

function remove_sorter_action_buttons(frm) {
	if (!frm || !frm.page) {
		return;
	}
	const group = __("USC Sorter");
	frm.remove_custom_button(__("Pick"), group);
	frm.remove_custom_button(__("Place"), group);
}

function get_matching_warehouses(frm, action) {
	const items = frm.doc.items || [];
	const warehouses = new Set();

	for (const row of items) {
		const wh = action === "pick" ? row.s_warehouse : row.t_warehouse;
		if (wh) {
			warehouses.add(wh);
		}
	}

	if (!warehouses.size) {
		const fallback = action === "pick" ? frm.doc.from_warehouse : frm.doc.to_warehouse;
		if (fallback) {
			warehouses.add(fallback);
		}
	}

	return Array.from(warehouses);
}

function get_row_target_udid(row) {
	return (
		row.usc_container_udid ||
		row.container_udid ||
		row.tiny_udid ||
		row.target_udid ||
		row.target ||
		""
	);
}

async function fetch_container_targets(item_codes, host_name) {
	if (!item_codes.length) {
		return {};
	}
	try {
		const r = await frappe.call({
			method: "usc_sorter_manager.api.get_associated_targets",
			args: {
				item_codes: JSON.stringify(item_codes),
				host_name: host_name || null,
			},
		});
		return (r && r.message) || {};
	} catch (e) {
		return {};
	}
}

function build_sorter_list(frm, target_by_item) {
	const rows = (frm.doc.items || []).filter((row) => row.item_code);
	return rows.map((row) => {
		const item_code = String(row.item_code).trim();
		const direct_target = String(get_row_target_udid(row)).trim();
		const mapped = target_by_item[item_code];
		const resolved_target =
			direct_target || (Array.isArray(mapped) ? mapped[0] : mapped) || "";

		return {
			item_code,
			target: resolved_target,
			quantity: flt(row.qty),
		};
	});
}

frappe.ui.form.on("Stock Entry", {
	refresh(frm) {
		remove_sorter_action_buttons(frm);

		// Hidden when unsaved or submitted/cancelled; visible only on Draft (0)
		if (frm.is_new() || cint(frm.doc.docstatus) !== 0) {
			return;
		}

		const action = resolve_sorter_action(frm.doc.stock_entry_type);
		if (!action) {
			return;
		}

		const label = action === "pick" ? __("Pick") : __("Place");
		const group = __("USC Sorter");

		const btn = frm.add_custom_button(
			label,
			async () => {
				if (frm.is_dirty()) {
					await frm.save();
				}

				const rows = (frm.doc.items || []).filter((row) => row.item_code);
				if (!rows.length) {
					frappe.msgprint(__("Add at least one item before sending a {0} RPC.", [label]));
					return;
				}

				const missing_qty = rows.filter((row) => !flt(row.qty) || flt(row.qty) <= 0);
				if (missing_qty.length) {
					frappe.msgprint(
						__("Set a positive Qty on all items before sending {0}: {1}", [
							label,
							missing_qty.map((r) => r.item_code).join(", "),
						])
					);
					return;
				}

				const warehouses = get_matching_warehouses(frm, action);
				const host_field =
					frm.fields_dict.usc_sorter_host || frm.fields_dict.custom_sorter_host;
				const default_host =
					(host_field && frm.doc[host_field.df.fieldname]) ||
					frm.doc.custom_host ||
					"";

				const dialog = new frappe.ui.Dialog({
					title: __("Send {0} RPC", [label]),
					fields: [
						{
							fieldname: "host_name",
							fieldtype: "Link",
							label: __("USC Sorter Host"),
							options: "USC Sorter Host",
							reqd: 1,
							default: default_host,
							get_query() {
								if (!warehouses.length) {
									return {};
								}
								return {
									filters: {
										warehouse: ["in", warehouses],
									},
								};
							},
						},
					],
					primary_action_label: __("Send {0}", [label]),
					async primary_action(values) {
						const item_codes = [
							...new Set(rows.map((row) => String(row.item_code).trim())),
						];
						let target_by_item = await fetch_container_targets(
							item_codes,
							values.host_name
						);
						let sorter_list = build_sorter_list(frm, target_by_item);

						// Fallback to any associated container across hosts if none are on the selected host
						if (sorter_list.some((entry) => !entry.target)) {
							const global_targets = await fetch_container_targets(item_codes, null);
							target_by_item = Object.assign({}, global_targets, target_by_item);
							sorter_list = build_sorter_list(frm, target_by_item);
						}

						const missing_target = sorter_list.filter((entry) => !entry.target);
						if (missing_target.length) {
							frappe.msgprint(
								__("Missing container target UDID for: {0}", [
									missing_target.map((e) => e.item_code).join(", "),
								])
							);
							return;
						}

						dialog.hide();

						const payload_params = {
							stock_entry: frm.doc.name,
							list: sorter_list,
						};

						frappe.call({
							method: "usc_sorter_manager.api.send_sorter_rpc",
							args: {
								host_name: values.host_name,
								method: action,
								params: JSON.stringify(payload_params),
							},
							freeze: true,
							freeze_message: __("Sending {0} RPC...", [label]),
							callback(r) {
								const msg = r && r.message ? r.message : null;
								if (!msg) {
									frappe.msgprint({
										title: __("RPC Unconfirmed"),
										message: __(
											"No response payload returned from ThingsBoard RPC dispatcher."
										),
										indicator: "red",
									});
									return;
								}

								if (msg.status === "queued") {
									frappe.show_alert({
										message: __(
											"{0} RPC queued for {1} (attempt {2}, retry in {3}s) — not sent yet",
											[
												label,
												values.host_name,
												msg.attempt || 1,
												msg.retry_in_seconds || 3,
											]
										),
										indicator: "orange",
									});
									return;
								}

								if (msg.status === "sent") {
									frappe.show_alert({
										message: __("{0} RPC dispatched to {1} ({2})", [
											label,
											msg.device_name || values.host_name,
											frm.doc.name,
										]),
										indicator: "green",
									});
									frm.reload_doc();
									return;
								}

								frappe.msgprint({
									title: __("Unexpected RPC Status"),
									message: frappe.utils.escape_html(JSON.stringify(msg)),
									indicator: "orange",
								});
							},
							error(err) {
								frappe.msgprint({
									title: __("RPC Failed"),
									message:
										(err && err.message) ||
										__("Unable to dispatch sorter RPC."),
									indicator: "red",
								});
							},
						});
					},
				});

				dialog.show();
			},
			group
		);

		if (btn && btn.length) {
			btn.toggleClass("btn-primary", action === "pick");
		}
	},

	stock_entry_type(frm) {
		frm.trigger("refresh");
	},
});