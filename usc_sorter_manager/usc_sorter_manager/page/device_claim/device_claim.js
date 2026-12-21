frappe.pages["device-claim"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Claim USC Sorter Device",
		single_column: true,
	});

	const $box = $(`
		<div class="p-4" style="max-width: 560px;">
			<p class="text-muted">
				Press the physical claim button on the ESP32, read the secret code shown,
				and submit it here while the claim window is active.
			</p>
			<div id="claim-form-container"></div>
			<div id="claim-status-banner" class="mt-3"></div>
		</div>
	`).appendTo(page.body);

	const form = new frappe.ui.FieldGroup({
		parent: $box.find("#claim-form-container"),
		fields: [
			{
				label: "Device Name / Workstation",
				fieldname: "device_name",
				fieldtype: "Data",
				reqd: 1,
				placeholder: "e.g. USC-RACK-01",
			},
			{
				label: "Secret Claim Code",
				fieldname: "secret_code",
				fieldtype: "Data",
				reqd: 1,
				placeholder: "Enter code shown after button press",
			},
		],
	});

	form.make();
	wrapper._claim_form = form;
	wrapper._claim_banner = $box.find("#claim-status-banner");

	let redirect_timer = null;

	page.set_primary_action("Claim Device", function () {
		const values = form.get_values();
		if (!values) {
			return;
		}

		if (redirect_timer) {
			clearTimeout(redirect_timer);
			redirect_timer = null;
		}

		const device_name = values.device_name.trim();
		const secret_code = values.secret_code.trim();

		page.btn_primary.text("Claiming...");
		wrapper._claim_banner.html(
			`<div class="alert alert-info">Verifying claim code with ThingsBoard Cloud...</div>`
		);

		frappe.call({
			method: "usc_sorter_manager.api.claim_device_with_code",
			args: {
				device_name,
				secret_code,
			},
			callback: function (r) {
				const msg = r && r.message;
				if (!msg) {
					return;
				}

				const host_doc_name = msg.host || msg.host_name || device_name;
				wrapper._claim_banner.html(
					`<div class="alert alert-success">
						${frappe.utils.escape_html(msg.message || __("Host claimed successfully."))}
						<div class="small text-muted mt-1">
							${__("Opening USC Sorter Host {0}...", [
								frappe.utils.escape_html(host_doc_name),
							])}
						</div>
					</div>`
				);

				redirect_timer = setTimeout(function () {
					frappe.set_route("Form", "USC Sorter Host", host_doc_name);
				}, 1000);
			},
			error: function () {
				page.btn_primary.text("Claim Device");
				wrapper._claim_banner.html(
					`<div class="alert alert-danger">Claim failed. Check the code, device name, and claim window.</div>`
				);
			},
		});
	});
};

frappe.pages["device-claim"].on_page_show = function (wrapper) {
	const form = wrapper._claim_form;
	if (!form) {
		return;
	}

	// Reset button and banner when returning to this page
	if (wrapper.page && wrapper.page.btn_primary) {
		wrapper.page.btn_primary.text("Claim Device");
	}
	if (wrapper._claim_banner) {
		wrapper._claim_banner.empty();
	}

	if (frappe.route_options && frappe.route_options.device_name) {
		const device_name = frappe.route_options.device_name;
		delete frappe.route_options.device_name;
		form.set_value("device_name", device_name);
		form.set_value("secret_code", "");
		const secret_field = form.get_field("secret_code");
		if (secret_field && secret_field.$input) {
			secret_field.$input.focus();
		}
	}
};