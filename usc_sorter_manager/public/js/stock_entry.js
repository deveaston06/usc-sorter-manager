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

async function fetch_hosts_for_dialog(warehouses, item_codes) {
	const r = await frappe.call({
		method: "usc_sorter_manager.api.get_hosts_for_stock_entry_rpc",
		args: {
			warehouses: JSON.stringify(warehouses || []),
			item_codes: JSON.stringify(item_codes || []),
		},
	});
	return (r && r.message) || [];
}

function build_sorter_list(frm, target_by_item, { include_missing_target = true } = {}) {
	const rows = (frm.doc.items || []).filter((row) => row.item_code);
	const built = rows.map((row) => {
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

	return include_missing_target ? built : built.filter((entry) => Boolean(entry.target));
}

function extract_split_entry_from_error(err) {
	const raw =
		(err && (err.exc || err._server_messages || err.message)) || "";
	const text = typeof raw === "string" ? raw : JSON.stringify(raw);
	const match = text.match(/MAT-STE-[A-Z0-9-]+/);
	return match ? match[0] : null;
}

function render_host_checklist_html(hosts, default_host) {
	if (!hosts.length) {
		return `<div class="text-muted" style="padding:10px 0;">${__(
			"No USC Sorter Hosts match the Stock Entry warehouse(s)."
		)}</div>`;
	}

	const rows_html = hosts
		.map((h) => {
			const checked =
				h.matched_unique_items > 0 || (default_host && h.host_name === default_host)
					? "checked"
					: "";
			const status_color = h.status === "Online" ? "green" : "gray";
			return `
				<label class="usc-host-pick-row" style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 12px;border:1px solid var(--border-color);border-radius:8px;margin-bottom:8px;cursor:pointer;">
					<span style="display:flex;align-items:center;gap:10px;min-width:0;">
						<input type="checkbox" class="usc-host-checkbox" value="${frappe.utils.escape_html(
							h.host_name
						)}" ${checked} />
						<span>
							<strong style="display:block;">${frappe.utils.escape_html(h.host_name)}</strong>
							<small class="text-muted">
								<span class="indicator-pill ${status_color}" style="margin-right:6px;">${frappe.utils.escape_html(
									h.status || __("Unknown")
								)}</span>
								${frappe.utils.escape_html(h.warehouse || __("No Warehouse"))}
							</small>
						</span>
					</span>
					<span class="badge badge-info" title="${__(
						"Unique Stock Entry items matched on this host / Total associated containers on this host"
					)}" style="font-size:12px;padding:5px 9px;">
						${frappe.utils.escape_html(h.ratio_label || "0/0")}
					</span>
				</label>
			`;
		})
		.join("");

	return `
		<div style="margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;">
			<small class="text-muted">${__(
				"Ratio = unique Stock Entry items on host / total associated containers on host"
			)}</small>
			<span>
				<a href="#" class="usc-select-all" style="font-size:12px;margin-right:8px;">${__(
					"Select All"
				)}</a>
				<a href="#" class="usc-clear-all" style="font-size:12px;">${__("Clear")}</a>
			</span>
		</div>
		<div class="usc-host-checklist">${rows_html}</div>
	`;
}

function stop_stock_entry_poll_fallback(frm) {
	if (frm && frm._usc_poll_timer) {
		clearInterval(frm._usc_poll_timer);
		frm._usc_poll_timer = null;
	}
}

function start_stock_entry_poll_fallback(frm, interval_ms = 4000) {
	stop_stock_entry_poll_fallback(frm);

	if (!frm || !frm.doc || !frm.doc.name || cint(frm.doc.docstatus) !== 0) {
		return;
	}

	const docname = frm.doc.name;
	let last_modified = frm.doc.modified;
	let last_docstatus = cint(frm.doc.docstatus);

	frm._usc_poll_timer = setInterval(async () => {
		if (!frm || frm.doctype !== "Stock Entry" || !frm.doc || frm.doc.name !== docname) {
			stop_stock_entry_poll_fallback(frm);
			return;
		}
		if (document.hidden || frm.is_dirty()) {
			return;
		}

		try {
			const r = await frappe.db.get_value("Stock Entry", docname, [
				"docstatus",
				"modified",
			]);
			const msg = r && r.message;
			if (!msg) {
				return;
			}

			const next_docstatus = cint(msg.docstatus);
			const next_modified = msg.modified;

			if (next_docstatus !== last_docstatus || next_modified !== last_modified) {
				last_docstatus = next_docstatus;
				last_modified = next_modified;
				await frm.reload_doc();
				if (cint(frm.doc.docstatus) !== 0) {
					stop_stock_entry_poll_fallback(frm);
				}
			}
		} catch (e) {
			// Ignore transient network errors during background polling
		}
	}, interval_ms);
}

function stop_stock_entry_poll_fallback(frm) {
	if (frm && frm._usc_poll_timer) {
		clearInterval(frm._usc_poll_timer);
		frm._usc_poll_timer = null;
	}
}

frappe.ui.form.on("Stock Entry", {
	refresh(frm) {
		remove_sorter_action_buttons(frm);

		// Hide when unsaved (new or dirty) or submitted/cancelled; visible only on saved Draft (0)
		if (frm.is_new() || frm.is_dirty() || cint(frm.doc.docstatus) !== 0) {
			stop_stock_entry_poll_fallback(frm)
			return;
		}
		start_stock_entry_poll_fallback(frm);

		const action = resolve_sorter_action(frm.doc.stock_entry_type);
		if (!action) {
			return;
		}

		const label = action === "pick" ? __("Pick") : __("Place");
		const group = __("USC Sorter");

		const btn = frm.add_custom_button(
			label,
			async () => {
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
				const item_codes = [
					...new Set(rows.map((row) => String(row.item_code).trim())),
				];

				const host_field =
					frm.fields_dict.usc_sorter_host || frm.fields_dict.custom_sorter_host;
				const default_host =
					(host_field && frm.doc[host_field.df.fieldname]) ||
					frm.doc.custom_host ||
					"";

				frappe.dom.freeze(__("Loading matching USC Sorter Hosts..."));
				let hosts = [];
				try {
					hosts = await fetch_hosts_for_dialog(warehouses, item_codes);
				} finally {
					frappe.dom.unfreeze();
				}

				const host_map = Object.fromEntries(hosts.map((h) => [h.host_name, h]));

				const dialog = new frappe.ui.Dialog({
					title: __("Send {0} RPC", [label]),
					fields: [
						{
							fieldname: "warehouse_info",
							fieldtype: "HTML",
							options: `<div class="text-muted" style="margin-bottom:8px;">${__(
								"Warehouse filter ({0}): {1}",
								[
									action === "pick" ? __("Source") : __("Target"),
									warehouses.length
										? frappe.utils.escape_html(warehouses.join(", "))
										: __("All"),
								]
							)}</div>`,
						},
						{
							fieldname: "host_list_html",
							fieldtype: "HTML",
							options: render_host_checklist_html(hosts, default_host),
						},
					],
					primary_action_label: __("Send {0} RPC", [label]),
					async primary_action() {
						const selected_hosts = [];
						dialog.$wrapper.find(".usc-host-checkbox:checked").each(function () {
							selected_hosts.push($(this).val());
						});

						if (!selected_hosts.length) {
							frappe.msgprint(
								__("Select at least one USC Sorter Host before sending {0}.", [
									label,
								])
							);
							return;
						}

						const host_payloads = [];
						const skipped_hosts = [];
						const combined_list_by_code = new Map();
						const selected_container_udids = new Set();
						const all_associated_container_udids = new Set();

						for (const h of hosts) {
							const targets_by_item = h.targets_by_item || {};
							for (const code of item_codes) {
								for (const udid of targets_by_item[code] || []) {
									if (udid) {
										all_associated_container_udids.add(String(udid).trim());
									}
								}
							}
						}

						for (const host_name of selected_hosts) {
							const h_info = host_map[host_name] || {};
							const host_targets = h_info.targets_by_item || {};
							const all_entries = build_sorter_list(frm, host_targets, {
								include_missing_target: true,
							});
							const sorter_list = all_entries.filter((entry) => Boolean(entry.target));
							const ignored_items = all_entries
								.filter((entry) => !entry.target)
								.map((entry) => entry.item_code);

							if (!sorter_list.length) {
								skipped_hosts.push({ host_name, ignored_items });
								continue;
							}

							for (const entry of sorter_list) {
								selected_container_udids.add(String(entry.target).trim());
								if (!combined_list_by_code.has(entry.item_code)) {
									combined_list_by_code.set(entry.item_code, entry);
								}
							}

							host_payloads.push({
								host_name,
								ignored_items,
								list: sorter_list,
							});
						}

						if (!host_payloads.length) {
							frappe.msgprint(
								__(
									"None of the selected hosts have any associated container UDIDs for this Stock Entry's items."
								)
							);
							return;
						}

						if (skipped_hosts.length) {
							frappe.show_alert({
								message: __(
									"Skipped host(s) with no matching UDIDs: {0}",
									[skipped_hosts.map((x) => x.host_name).join(", ")]
								),
								indicator: "orange",
							});
						}

						const hosts_with_ignored = host_payloads.filter(
							(h) => h.ignored_items.length
						);
						if (hosts_with_ignored.length) {
							frappe.show_alert({
								message: __(
									"Ignored items without UDID during partial dispatch: {0}",
									[
										hosts_with_ignored
											.map(
												(h) =>
													`${h.host_name} (${h.ignored_items.join(", ")})`
											)
											.join("; "),
									]
								),
								indicator: "blue",
							});
						}

						const combined_list = Array.from(combined_list_by_code.values());
						const target_codes = new Set(combined_list.map((e) => e.item_code));
						const all_item_codes = new Set(
							rows.map((r) => String(r.item_code || "").trim())
						);
						const covers_all_items = [...all_item_codes].every((code) =>
							target_codes.has(code)
						);
						const covers_all_containers = [...all_associated_container_udids].every(
							(udid) => selected_container_udids.has(udid)
						);
						const split_count = rows.filter((r) =>
							target_codes.has(String(r.item_code || "").trim())
						).length;
						const remaining_count = Math.max(0, rows.length - split_count);
						const is_full_coverage =
							covers_all_items &&
							covers_all_containers &&
							remaining_count === 0 &&
							skipped_hosts.length === 0;
						const host_names_text = host_payloads
							.map((h) => h.host_name)
							.join(", ");

						dialog.hide();

						const confirm_message = is_full_coverage
							? __(
									"Selected host(s) cover all items and containers for <b>{0}</b>. Send the <b>{1}</b> RPC to <b>{2}</b>?",
									[
										frappe.utils.escape_html(frm.doc.name),
										label,
										frappe.utils.escape_html(host_names_text),
									]
							  )
							: __(
									"This will split <b>{0}</b> item row(s) into a new Draft Stock Entry (<b>{1}</b> remaining in <b>{2}</b>), send the <b>{3}</b> RPC referencing the new split entry to <b>{4}</b>, and open the new split Stock Entry. Continue?",
									[
										split_count,
										remaining_count,
										frappe.utils.escape_html(frm.doc.name),
										label,
										frappe.utils.escape_html(host_names_text),
									]
							  );

						frappe.confirm(confirm_message, async () => {
							frappe.dom.freeze(
								is_full_coverage
									? __("Sending {0} RPC...", [label])
									: __("Splitting Stock Entry and sending {0} RPC...", [label])
							);

							const results = [];
							let split_stock_entry = null;
							let split_failed = false;

							try {
								for (let i = 0; i < host_payloads.length; i++) {
									const hp = host_payloads[i];
									const is_first = i === 0;
									const target_se =
										!is_first && split_stock_entry
											? split_stock_entry
											: frm.doc.name;

									const params = {
										stock_entry: target_se,
										list: is_first ? combined_list : hp.list,
									};

									try {
										const r = await frappe.call({
											method: "usc_sorter_manager.api.send_sorter_rpc",
											args: {
												host_name: hp.host_name,
												method: action,
												params: JSON.stringify(params),
												auto_split: !is_full_coverage && is_first ? 1 : 0,
											},
										});
										const msg = r && r.message;
										if (is_first && msg && msg.split_stock_entry) {
											split_stock_entry = msg.split_stock_entry;
										}
										results.push({
											host_name: hp.host_name,
											ok: true,
											message: msg,
										});
									} catch (err) {
										const recovered_split =
											extract_split_entry_from_error(err);
										if (is_first && recovered_split) {
											split_stock_entry = recovered_split;
										}
										if (is_first) {
											split_failed = true;
										}
										results.push({
											host_name: hp.host_name,
											ok: false,
											error: (err && err.message) || __("RPC failed"),
										});
										if (is_first) {
											break;
										}
									}
								}
							} finally {
								frappe.dom.unfreeze();
							}

							const sent = results.filter((x) => x.ok && x.message?.status === "sent");
							const queued = results.filter(
								(x) => x.ok && x.message?.status === "queued"
							);
							const failed = results.filter(
								(x) => !x.ok || !["sent", "queued"].includes(x.message?.status)
							);

							if (sent.length) {
								frappe.show_alert({
									message: is_full_coverage
										? __("{0} RPC sent to {1}", [
												label,
												sent.map((x) => x.host_name).join(", "),
										  ])
										: __("Split into {0}; {1} RPC sent to {2}", [
												split_stock_entry || frm.doc.name,
												label,
												sent.map((x) => x.host_name).join(", "),
										  ]),
									indicator: "green",
								});
							}
							if (queued.length) {
								frappe.show_alert({
									message: is_full_coverage
										? __("{0} RPC queued for {1}", [
												label,
												queued.map((x) => x.host_name).join(", "),
										  ])
										: __("Split into {0}; {1} RPC queued for {2}", [
												split_stock_entry || frm.doc.name,
												label,
												queued.map((x) => x.host_name).join(", "),
										  ]),
									indicator: "orange",
								});
							}
							if (failed.length) {
								frappe.msgprint({
									title: is_full_coverage
										? __("RPC Failed")
										: split_failed
										? __("Split / RPC Failed")
										: __("Split Created, Some RPCs Failed"),
									message: failed
										.map(
											(x) =>
												`<b>${frappe.utils.escape_html(
													x.host_name
												)}</b>: ${frappe.utils.escape_html(
													x.error || JSON.stringify(x.message || {})
												)}`
										)
										.join("<br>"),
									indicator: "red",
								});
							}

							if (split_stock_entry && split_stock_entry !== frm.doc.name) {
								frappe.set_route("Form", "Stock Entry", split_stock_entry);
							} else {
								frm.reload_doc();
							}
						});
					},
				});

				dialog.$wrapper.on("click", ".usc-select-all", (e) => {
					e.preventDefault();
					dialog.$wrapper.find(".usc-host-checkbox").prop("checked", true);
				});
				dialog.$wrapper.on("click", ".usc-clear-all", (e) => {
					e.preventDefault();
					dialog.$wrapper.find(".usc-host-checkbox").prop("checked", false);
				});

				dialog.show();
			},
			group
		);

		if (btn && btn.length) {
			btn.toggleClass("btn-primary", action === "pick");
		}
	},

	onload(frm) {
		start_stock_entry_poll_fallback(frm);
	},

	after_save(frm) {
		frm.trigger("refresh");
	},

	stock_entry_type(frm) {
		frm.trigger("refresh");
	},

	unload(frm) {
		stop_stock_entry_poll_fallback(frm);
	},
});