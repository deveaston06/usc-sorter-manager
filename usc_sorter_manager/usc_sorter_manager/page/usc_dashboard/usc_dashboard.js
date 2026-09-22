frappe.pages["usc-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "USC Sorter Manager",
		single_column: true,
	});

	page.add_inner_button("Create WIP Variants", () => {
		frappe.call({
			method: "usc_sorter_manager.api.create_variants_demo",
			freeze: true,
			freeze_message: __("Creating Variants..."),
			callback: (r) => r.message && frappe.msgprint(r.message),
		});
	});

	page.add_inner_button("Create Variant BOMs", () => {
		frappe.call({
			method: "usc_sorter_manager.api.create_boms_demo",
			freeze: true,
			freeze_message: __("Generating BOMs..."),
			callback: (r) => r.message && frappe.msgprint(r.message),
		});
	});

	page.add_inner_button("Go to Hosts", () => frappe.set_route("List", "USC Sorter Host"));
	page.add_inner_button("Go to Containers", () => frappe.set_route("List", "USC Container"));

	const $body = $(`
		<div class="usc-dashboard" style="padding:16px;">
			<div class="row usc-summary" style="margin-bottom:20px;">
				<div class="col-sm-6"><div class="usc-card" id="usc-host-summary"></div></div>
				<div class="col-sm-6"><div class="usc-card" id="usc-container-summary"></div></div>
			</div>
			<div class="row">
				<div class="col-sm-6">
					<h5>${__("Recent Hosts")}</h5>
					<div id="usc-host-list"></div>
				</div>
				<div class="col-sm-6">
					<h5>${__("Recent Containers")}</h5>
					<div id="usc-container-list"></div>
				</div>
			</div>
		</div>
	`).appendTo(page.body);

	function render_summary(el, online, total, label) {
		$(el).html(`
			<div style="padding:12px;border:1px solid var(--border-color);border-radius:6px;">
				<div style="font-size:1.4em;font-weight:600;">${online} / ${total}</div>
				<div class="text-muted">${label}</div>
			</div>
		`);
	}

	function render_rows(el, doctype, rows, route_field) {
		if (!rows.length) {
			$(el).html(`<div class="text-muted">${__("None yet")}</div>`);
			return;
		}
		const html = rows
			.map(
				(r) => `
				<div class="usc-row" data-name="${
					r.name
				}" style="padding:6px 0;border-bottom:1px solid var(--border-color);cursor:pointer;">
					<b>${r.name}</b>
					<span class="text-muted" style="float:right;">${r.status || r.item_code || ""}</span>
				</div>`
			)
			.join("");
		$(el).html(html);
		$(el)
			.find(".usc-row")
			.on("click", function () {
				frappe.set_route(route_field, $(this).data("name"));
			});
	}

	function refresh() {
		frappe.db
			.get_list("USC Sorter Host", {
				fields: ["name", "status", "last_seen"],
				limit: 10,
				order_by: "modified desc",
			})
			.then((hosts) => {
				const online = hosts.filter((h) => h.status === "Online").length;
				render_summary("#usc-host-summary", online, hosts.length, __("Hosts Online"));
				render_rows("#usc-host-list", "USC Sorter Host", hosts, "Form");
			});

		frappe.db
			.get_list("USC Container", {
				fields: ["name", "item_code", "current_host"],
				limit: 10,
				order_by: "modified desc",
			})
			.then((containers) => {
				const assigned = containers.filter((c) => c.current_host).length;
				render_summary(
					"#usc-container-summary",
					assigned,
					containers.length,
					__("Containers Assigned")
				);
				render_rows("#usc-container-list", "USC Container", containers, "Form");
			});
	}

	refresh();
	setInterval(refresh, 30000);
};
