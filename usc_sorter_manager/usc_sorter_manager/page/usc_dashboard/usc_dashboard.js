frappe.pages["usc-dashboard"].on_page_load = function (wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "USC Sorter Manager",
		single_column: true,
	});

	// Add Button 1: Create Item Variants
	page.set_primary_action(
		"Create WIP Variants",
		function () {
			frappe.call({
				method: "usc_sorter_manager.api.create_variants_demo",
				freeze: true,
				freeze_message: __("Creating Variants..."),
				callback: function (r) {
					if (r.message) frappe.msgprint(r.message);
				},
			});
		},
		"add"
	);

	// Add Button 2: Create BOMs
	page.add_inner_button("Create Variant BOMs", function () {
		frappe.call({
			method: "usc_sorter_manager.api.create_boms_demo",
			freeze: true,
			freeze_message: __("Generating BOMs..."),
			callback: function (r) {
				if (r.message) frappe.msgprint(r.message);
			},
		});
	});
};
