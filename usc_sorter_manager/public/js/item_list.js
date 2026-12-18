frappe.provide("frappe.listview_settings");

const _existing_item_settings = frappe.listview_settings["Item"] || {};
const _prev_item_refresh = _existing_item_settings.refresh;

frappe.listview_settings["Item"] = Object.assign({}, _existing_item_settings, {
	refresh(listview) {
		if (typeof _prev_item_refresh === "function") {
			_prev_item_refresh.call(this, listview);
		}

		if (!listview || !listview.page) {
			return;
		}

		const group_label = __("USC Sorter");
		const associate_label = __("Associate Containers");
		const nav_label = __("Go to USC Containers/Association");

		const existing_labels = new Set(
			listview.page.inner_toolbar
				.find("button, a, .dropdown-item")
				.toArray()
				.map((el) => (el.textContent || "").trim())
		);

		if (!existing_labels.has(associate_label)) {
			listview.page.add_inner_button(associate_label, async () => {
				const checked = listview.get_checked_items(true);
				if (!checked.length) {
					frappe.msgprint(__("Select one or more Items first."));
					return;
				}

				const hosts_res = await frappe.call({
					method: "usc_sorter_manager.api.get_sorter_hosts",
				});
				const hosts = hosts_res.message || [];
				if (!hosts.length) {
					frappe.msgprint(__("No USC Sorter Host records found."));
					return;
				}

				const dialog = new frappe.ui.Dialog({
					title: __("Associate Items with Sorter Containers"),
					fields: [
						{
							fieldname: "host_name",
							fieldtype: "Select",
							label: __("USC Sorter Host"),
							reqd: 1,
							options: hosts.map((h) => ({
								label: `${h.host_name} (${h.device_name})`,
								value: h.host_name,
							})),
						},
						{
							fieldname: "items_preview",
							fieldtype: "Small Text",
							label: __("Selected Item Codes"),
							read_only: 1,
							default: checked.join(", "),
						},
					],
					primary_action_label: __("Send Associate RPC"),
					primary_action: async (values) => {
						dialog.hide();
						const res = await frappe.call({
							method: "usc_sorter_manager.api.request_associate",
							args: {
								host_name: values.host_name,
								item_codes: checked,
							},
						});
						frappe.show_alert({
							message: __("Sent associate RPC for {0} item(s)", [checked.length]),
							indicator: "green",
						});
						console.log("associate RPC result:", res.message);
					},
				});

				dialog.show();
			}, group_label);
		}

		if (!existing_labels.has(nav_label)) {
			listview.page.add_inner_button(nav_label, () => {
				frappe.set_route("List", "USC Container");
			}, group_label);
		}
	},
});