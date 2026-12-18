frappe.provide("frappe.listview_settings");

const _existing_container_settings = frappe.listview_settings["USC Container"] || {};
const _prev_container_refresh = _existing_container_settings.refresh;

frappe.listview_settings["USC Container"] = Object.assign({}, _existing_container_settings, {
	refresh(listview) {
		if (typeof _prev_container_refresh === "function") {
			_prev_container_refresh.call(this, listview);
		}

		if (!listview || !listview.page) {
			return;
		}

		const group_label = __("USC Sorter");
		const button_label = __("Unassociate with Item");

		const already_exists = listview.page.inner_toolbar
			.find("button, a, .dropdown-item")
			.toArray()
			.some((el) => (el.textContent || "").trim() === button_label);

		if (already_exists) {
			return;
		}

		listview.page.add_inner_button(button_label, () => {
			const checked = listview.get_checked_items(true);
			if (!checked.length) {
				frappe.msgprint(__("Select one or more USC Containers first."));
				return;
			}

			frappe.confirm(
				__("Remove item associations from {0} selected container(s)?", [checked.length]),
				async () => {
					const res = await frappe.call({
						method: "usc_sorter_manager.api.unassociate_containers",
						args: { udids: checked },
					});
					frappe.show_alert({
						message: __("Unassociated {0} container(s)", [
							(res.message && res.message.updated && res.message.updated.length) || checked.length,
						]),
						indicator: "green",
					});
					listview.refresh();
				}
			);
		}, group_label);
	},
});