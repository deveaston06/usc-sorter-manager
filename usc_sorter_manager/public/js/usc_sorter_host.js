frappe.ui.form.on("USC Sorter Host", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}

		// Clear previous custom buttons before re-adding on refresh
		frm.remove_custom_button(__("Claim"));
		frm.remove_custom_button(__("Unclaim"));
		frm.remove_custom_button(__("Disable"));
		frm.remove_custom_button(__("Cancel Disabled"));

		const status = frm.doc.status;

		if (status === "Pending Registration") {
			frm.add_custom_button(__("Claim"), () => {
				const device_name = frm.doc.workstation || frm.doc.name;
				frappe.route_options = { device_name };
				frappe.set_route("device-claim");
			});

			frm.add_custom_button(__("Disable"), () => {
				frappe.confirm(
					__("Disable host <b>{0}</b>?", [frm.doc.name]),
					async () => {
						await frm.set_value("status", "Disabled");
						await frm.save();
						frappe.show_alert({
							message: __("Host {0} disabled", [frm.doc.name]),
							indicator: "orange",
						});
					}
				);
			});
		} else if (status === "Online" || status === "Offline") {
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
		} else if (status === "Disabled") {
			frm.add_custom_button(__("Cancel Disabled"), () => {
				frappe.confirm(
					__("Re-enable host <b>{0}</b> back to Pending Registration?", [frm.doc.name]),
					async () => {
						await frm.set_value("status", "Pending Registration");
						await frm.save();
						frappe.show_alert({
							message: __("Host {0} set to Pending Registration", [frm.doc.name]),
							indicator: "green",
						});
					}
				);
			});
		}
	},
});