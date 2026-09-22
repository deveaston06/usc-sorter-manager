frappe.ui.form.on("USC Sorter Host", {
	onload(frm) {
		frm.set_query("workstation", () => ({
			filters: { workstation_type: "USC Sorter Host" },
		}));
	},
});
