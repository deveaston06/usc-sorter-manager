frappe.ui.form.on("USC Sorter Host", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		// Clear previous custom button before re-adding on refresh
		frm.remove_custom_button(__("Unclaim"));

		// Add "Unclaim" as a secondary button (leave primary Save button untouched)
		frm.add_custom_button(__("Unclaim"), () => {
			frappe.confirm(
				__("Unclaim device <b>{0}</b> from ThingsBoard?", [frm.doc.name]),
				() => {
					frappe.call({
						method: "usc_sorter_manager.api.unclaim_device",
						args: { device_name: frm.doc.name },
						freeze: true,
						freeze_message: __("Unclaiming device..."),
						callback: (r) => {
							if (!r.exc) {
								frappe.show_alert({
									message: __("Device {0} unclaimed", [frm.doc.name]),
									indicator: "green",
								});
								frm.reload_doc();
							}
						},
					});
				}
			);
		});
	},
});