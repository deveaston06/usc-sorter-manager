frappe.provide("frappe.listview_settings");

frappe.listview_settings["USC Sorter Host"] = {
	refresh(listview) {
		if (!listview || !listview.page) {
			return;
		}
		listview.page.set_primary_action(__("Go to Claim Device"), () => {
			frappe.set_route("device-claim");
		});

		listview.page.add_menu_item(__("New USC Sorter Host"), () => {
			frappe.new_doc("USC Sorter Host")
		});
	},
};