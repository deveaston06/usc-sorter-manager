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

function get_row_warehouse(frm, row, action) {
	if (action === "pick") {
		return String(row.s_warehouse || frm.doc.from_warehouse || "").trim();
	}
	return String(row.t_warehouse || frm.doc.to_warehouse || "").trim();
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

function get_stock_entry_warehouses(frm, action) {
	const whs = new Set(get_matching_warehouses(frm, action));
	for (const row of frm.doc.items || []) {
		const wh = get_row_warehouse(frm, row, action);
		if (wh) {
			whs.add(wh);
		}
	}
	return Array.from(whs);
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

function build_sorter_list(
	frm,
	target_by_item,
	{ include_missing_target = true, action = null, host_warehouse = "" } = {}
) {
	const resolved_action = action || resolve_sorter_action(frm.doc.stock_entry_type) || "pick";
	const expected_wh = String(host_warehouse || "").trim();
	const rows = (frm.doc.items || []).filter((row) => row.item_code);

	const built = rows.map((row, idx) => {
		const item_code = String(row.item_code).trim();
		const row_warehouse = get_row_warehouse(frm, row, resolved_action);
		const warehouse_matches = !expected_wh || !row_warehouse || row_warehouse === expected_wh;
		const direct_target = String(get_row_target_udid(row)).trim();
		const mapped = target_by_item[item_code];
		const resolved_target =
			direct_target || (Array.isArray(mapped) ? mapped[0] : mapped) || "";

		return {
			row_idx: idx,
			row_name: row.name || "",
			item_code,
			target: resolved_target,
			quantity: flt(row.qty),
			warehouse: row_warehouse,
			warehouse_matches,
		};
	});

	return include_missing_target
		? built
		: built.filter((entry) => Boolean(entry.target) && entry.warehouse_matches);
}

function extract_split_entry_from_error(err) {
	const raw =
		(err && (err.exc || err._server_messages || err.message)) || "";
	const text = typeof raw === "string" ? raw : JSON.stringify(raw);
	const match = text.match(/MAT-STE-[A-Z0-9-]+/);
	return match ? match[0] : null;
}

function compute_dispatch_plan(frm, hosts, host_map, selected_hosts, action = null) {
	const resolved_action = action || resolve_sorter_action(frm.doc.stock_entry_type) || "pick";
	const rows = (frm.doc.items || []).filter((row) => row.item_code);
	const all_item_codes = new Set(rows.map((r) => String(r.item_code || "").trim()));

	const all_associated_container_udids = new Set();
	for (const h of hosts) {
		const targets_by_item = h.targets_by_item || {};
		for (const code of all_item_codes) {
			for (const udid of targets_by_item[code] || []) {
				if (udid) {
					all_associated_container_udids.add(String(udid).trim());
				}
			}
		}
	}

	const host_payloads = [];
	const skipped_hosts = [];
	const combined_list_by_key = new Map();
	const selected_container_udids = new Set();
	const covered_row_keys = new Set();
	const warehouse_mismatched_rows = [];

	for (const host_name of selected_hosts) {
		const h_info = host_map[host_name] || {};
		const host_wh = String(h_info.warehouse || "").trim();
		const host_targets = h_info.targets_by_item || {};

		const all_entries = rows.map((row, idx) => {
			const item_code = String(row.item_code).trim();
			const row_warehouse = get_row_warehouse(frm, row, resolved_action);
			const warehouse_matches = Boolean(host_wh) && row_warehouse === host_wh;
			const direct_target = String(get_row_target_udid(row)).trim();
			const mapped = host_targets[item_code];
			const resolved_target =
				direct_target || (Array.isArray(mapped) ? mapped[0] : mapped) || "";

			return {
				row_idx: idx,
				row_name: row.name || "",
				item_code,
				target: resolved_target,
				quantity: flt(row.qty),
				warehouse: row_warehouse,
				warehouse_matches,
			};
		});

		const mismatched = all_entries.filter((entry) => !entry.warehouse_matches);
		for (const m of mismatched) {
			warehouse_mismatched_rows.push({
				host_name,
				host_warehouse: host_wh,
				...m,
			});
		}

		const covered_entries = all_entries.filter(
			(entry) => Boolean(entry.target) && entry.warehouse_matches
		);
		const ignored_items = all_entries
			.filter((entry) => entry.warehouse_matches && !entry.target)
			.map((entry) => entry.item_code);

		if (!covered_entries.length) {
			skipped_hosts.push({
				host_name,
				ignored_items,
				mismatched_count: mismatched.length,
			});
			continue;
		}

		for (const entry of covered_entries) {
			const row_key = entry.row_name || `idx:${entry.row_idx}`;
			covered_row_keys.add(row_key);
			selected_container_udids.add(String(entry.target).trim());

			const payload_key = `${entry.item_code}::${entry.warehouse}::${entry.target}`;
			const existing = combined_list_by_key.get(payload_key);
			if (existing) {
				existing.quantity = flt(existing.quantity) + flt(entry.quantity);
			} else {
				combined_list_by_key.set(payload_key, {
					item_code: entry.item_code,
					target: entry.target,
					quantity: flt(entry.quantity),
					warehouse: entry.warehouse,
				});
			}
		}

		host_payloads.push({
			host_name,
			ignored_items,
			mismatched_entries: mismatched,
			list: covered_entries.map((entry) => ({
				item_code: entry.item_code,
				target: entry.target,
				quantity: entry.quantity,
				warehouse: entry.warehouse,
			})),
		});
	}

	const combined_list = Array.from(combined_list_by_key.values());
	const covered_codes = new Set(combined_list.map((e) => e.item_code));

	const covered_rows = rows.filter((r, idx) =>
		covered_row_keys.has(r.name || `idx:${idx}`)
	);
	const split_count = covered_rows.length;
	const remaining_count = Math.max(0, rows.length - split_count);

	const covers_all_items = [...all_item_codes].every((code) => covered_codes.has(code));
	const covers_all_containers = [...all_associated_container_udids].every((udid) =>
		selected_container_udids.has(udid)
	);
	const is_full_coverage =
		host_payloads.length > 0 &&
		covers_all_items &&
		covers_all_containers &&
		remaining_count === 0 &&
		warehouse_mismatched_rows.length === 0 &&
		skipped_hosts.length === 0;

	return {
		rows,
		all_item_codes,
		host_payloads,
		skipped_hosts,
		warehouse_mismatched_rows,
		combined_list,
		target_codes: covered_codes,
		split_count,
		remaining_count,
		is_full_coverage,
	};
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
			const unique_count = cint(h.matched_unique_items || 0);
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
						"Number of unique Stock Entry items on this host"
					)}" style="font-size:12px;padding:5px 9px;">
						${__("{0} items", [unique_count])}
					</span>
				</label>
			`;
		})
		.join("");

	return `
		<div style="margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;">
			<small class="text-muted">${__("# of unique Stock Entry items on host")}</small>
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

function render_confirm_dispatch_html(frm, hosts, host_map, selected_hosts, label, action) {
	const plan = compute_dispatch_plan(frm, hosts, host_map, selected_hosts, action);
	const total_rows = plan.rows.length;
	const unique_covered_count = plan.target_codes.size;
	const unique_total_count = plan.all_item_codes.size;

	const host_cards = selected_hosts
		.map((host_name) => {
			const h_info = host_map[host_name] || {};
			const host_wh = String(h_info.warehouse || "").trim();
			const host_targets = h_info.targets_by_item || {};

			const covered_entries = plan.rows
				.map((row) => {
					const item_code = String(row.item_code).trim();
					const row_wh = get_row_warehouse(frm, row, action);
					if (!host_wh || row_wh !== host_wh) {
						return null;
					}
					const direct_target = String(get_row_target_udid(row)).trim();
					const mapped = host_targets[item_code];
					const target =
						direct_target || (Array.isArray(mapped) ? mapped[0] : mapped) || "";
					if (!target) {
						return null;
					}
					return {
						item_code,
						quantity: flt(row.qty),
						target,
						warehouse: row_wh,
					};
				})
				.filter(Boolean);

			const status_color = h_info.status === "Online" ? "green" : "gray";

			const covered_html = covered_entries.length
				? `<ul style="margin:8px 0 0 0;padding-left:18px;">
						${covered_entries
							.map(
								(entry) => `
									<li style="margin-bottom:4px;">
										<strong>${frappe.utils.escape_html(entry.item_code)}</strong>
										<span class="text-muted">× ${frappe.utils.escape_html(
											String(entry.quantity)
										)}</span>
										<code style="margin-left:6px;font-size:11px;">${frappe.utils.escape_html(
											entry.target
										)}</code>
										<span class="badge badge-light" style="margin-left:6px;font-size:10px;">
											${frappe.utils.escape_html(entry.warehouse || __("No WH"))}
										</span>
									</li>
								`
							)
							.join("")}
					</ul>`
				: `<div class="text-muted small" style="margin-top:6px;">${__(
						"No warehouse-matched Stock Entry items covered on this host."
				  )}</div>`;

			return `
				<div class="usc-confirm-host-card" data-host="${frappe.utils.escape_html(
					host_name
				)}" style="border:1px solid var(--border-color);border-radius:8px;padding:10px 12px;margin-bottom:10px;background:var(--fg-color);">
					<label style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0;cursor:pointer;">
						<span style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
							<input type="checkbox" class="usc-confirm-host-checkbox" value="${frappe.utils.escape_html(
								host_name
							)}" checked />
							<strong>${frappe.utils.escape_html(host_name)}</strong>
							<span class="indicator-pill ${status_color}">${frappe.utils.escape_html(
								h_info.status || __("Unknown")
							)}</span>
							<span class="text-muted small">${frappe.utils.escape_html(
								host_wh || __("No Warehouse")
							)}</span>
						</span>
						<span class="badge badge-info">
							${__("{0} covered", [covered_entries.length])}
						</span>
					</label>
					${covered_html}
				</div>
			`;
		})
		.join("");

	const mode_banner = plan.is_full_coverage
		? `<div class="alert alert-success py-2 px-3 mb-2" style="font-size:12px;">
				${__("Full coverage — existing Stock Entry <b>{0}</b> will be used (no split).", [
					frappe.utils.escape_html(frm.doc.name),
				])}
			</div>`
		: `<div class="alert alert-warning py-2 px-3 mb-2" style="font-size:12px;">
				${__(
					"Partial / warehouse-filtered coverage — will split <b>{0}</b> covered row(s) into a new Draft Stock Entry (<b>{1}</b> remaining in <b>{2}</b>).",
					[plan.split_count, plan.remaining_count, frappe.utils.escape_html(frm.doc.name)]
				)}
			</div>`;

	return `
		<div class="usc-confirm-summary" style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;border-radius:8px;background:var(--subtle-fg);margin-bottom:10px;">
			<div>
				<div style="font-weight:600;">
					${__("Total items covered: {0} / {1} row(s)", [plan.split_count, total_rows])}
				</div>
				<small class="text-muted">
					${__("Unique item codes covered: {0} / {1} • Action: {2}", [
						unique_covered_count,
						unique_total_count,
						frappe.utils.escape_html(label),
					])}
				</small>
			</div>
			<span class="badge ${plan.is_full_coverage ? "badge-success" : "badge-warning"}">
				${plan.is_full_coverage ? __("No Split") : __("Split")}
			</span>
		</div>
		${mode_banner}
		<div class="usc-confirm-host-list">${host_cards}</div>
	`;
}

function open_confirm_dispatch_dialog(frm, hosts, host_map, initial_hosts, label, action, on_confirm) {
	let active_hosts = [...initial_hosts];

	const confirm_dialog = new frappe.ui.Dialog({
		title: __("Confirm {0} RPC", [label]),
		size: "large",
		fields: [
			{
				fieldname: "confirm_body",
				fieldtype: "HTML",
				options: render_confirm_dispatch_html(
					frm,
					hosts,
					host_map,
					active_hosts,
					label,
					action
				),
			},
		],
		primary_action_label: compute_dispatch_plan(frm, hosts, host_map, active_hosts, action)
			.is_full_coverage
			? __("Send {0} RPC", [label])
			: __("Split & Send {0}", [label]),
		async primary_action() {
			const plan = compute_dispatch_plan(frm, hosts, host_map, active_hosts, action);
			if (!plan.host_payloads.length) {
				frappe.msgprint(
					__(
						"Select at least one USC Sorter Host with warehouse-matched covered items before sending."
					)
				);
				return;
			}
			confirm_dialog.hide();
			await on_confirm(plan);
		},
	});

	const refresh_confirm_ui = () => {
		const plan = compute_dispatch_plan(frm, hosts, host_map, active_hosts, action);
		confirm_dialog
			.get_field("confirm_body")
			.$wrapper.html(
				render_confirm_dispatch_html(frm, hosts, host_map, active_hosts, label, action)
			);
		confirm_dialog.set_primary_action_label(
			plan.is_full_coverage ? __("Send {0} RPC", [label]) : __("Split & Send {0}", [label])
		);
		confirm_dialog.get_primary_btn().prop("disabled", plan.host_payloads.length === 0);
	};

	confirm_dialog.$wrapper.on("change", ".usc-confirm-host-checkbox", function () {
		const val = $(this).val();
		const checked = $(this).is(":checked");
		if (checked) {
			if (!active_hosts.includes(val)) {
				active_hosts.push(val);
			}
		} else {
			active_hosts = active_hosts.filter((h) => h !== val);
		}
		refresh_confirm_ui();
	});

	confirm_dialog.show();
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

frappe.ui.form.on("Stock Entry", {
	refresh(frm) {
		remove_sorter_action_buttons(frm);

		// Hide when unsaved (new or dirty) or submitted/cancelled; visible only on saved Draft (0)
		if (frm.is_new() || frm.is_dirty() || cint(frm.doc.docstatus) !== 0) {
			stop_stock_entry_poll_fallback(frm);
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
					primary_action_label: __("Review & Confirm"),
					primary_action() {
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

						const preview_plan = compute_dispatch_plan(
							frm,
							hosts,
							host_map,
							selected_hosts,
							action
						);
						if (!preview_plan.host_payloads.length) {
							frappe.msgprint(
								__(
									"None of the selected hosts have any warehouse-matched container UDIDs for this Stock Entry's items."
								)
							);
							return;
						}

						dialog.hide();

						open_confirm_dispatch_dialog(
							frm,
							hosts,
							host_map,
							selected_hosts,
							label,
							action,
							async (plan) => {
								if (plan.skipped_hosts.length) {
									frappe.show_alert({
										message: __(
											"Skipped host(s) with no warehouse-matched UDIDs: {0}",
											[plan.skipped_hosts.map((x) => x.host_name).join(", ")]
										),
										indicator: "orange",
									});
								}

								const hosts_with_ignored = plan.host_payloads.filter(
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

								frappe.dom.freeze(
									plan.is_full_coverage
										? __("Sending {0} RPC...", [label])
										: __("Splitting Stock Entry and sending {0} RPC...", [label])
								);

								const results = [];
								let split_stock_entry = null;
								let split_failed = false;

								try {
									for (let i = 0; i < plan.host_payloads.length; i++) {
										const hp = plan.host_payloads[i];
										const is_first = i === 0;
										const target_se =
											!is_first && split_stock_entry
												? split_stock_entry
												: frm.doc.name;

										const params = {
											stock_entry: target_se,
											action,
											host_warehouse: host_map[hp.host_name]?.warehouse || "",
											list: is_first ? plan.combined_list : hp.list,
										};

										try {
											const r = await frappe.call({
												method: "usc_sorter_manager.api.send_sorter_rpc",
												args: {
													host_name: hp.host_name,
													method: action,
													params: JSON.stringify(params),
													auto_split: !plan.is_full_coverage && is_first ? 1 : 0,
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

								const sent = results.filter(
									(x) => x.ok && x.message?.status === "sent"
								);
								const queued = results.filter(
									(x) => x.ok && x.message?.status === "queued"
								);
								const failed = results.filter(
									(x) =>
										!x.ok ||
										!["sent", "queued"].includes(x.message?.status)
								);

								if (sent.length) {
									frappe.show_alert({
										message: plan.is_full_coverage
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
										message: plan.is_full_coverage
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
										title: plan.is_full_coverage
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
														x.error ||
															JSON.stringify(x.message || {})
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
							}
						);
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