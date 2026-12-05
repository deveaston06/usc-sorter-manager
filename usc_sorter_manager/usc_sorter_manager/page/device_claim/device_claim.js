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
                label: "Device Name / Serial Number",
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
            {
                label: "Customer (Optional)",
                fieldname: "customer",
                fieldtype: "Link",
                options: "Customer",
            },
        ],
    });

    form.make();

    page.set_primary_action("Claim Device", function () {
        const values = form.get_values();
        if (!values) {
            return;
        }

        $("#claim-status-banner").html(
            `<div class="alert alert-info">Verifying claim code with ThingsBoard Cloud...</div>`
        );

        frappe.call({
            method: "usc_sorter_manager.api.claim_device_with_code",
            args: {
                device_name: values.device_name.trim(),
                secret_code: values.secret_code.trim(),
                customer: values.customer || "",
            },
            callback: function (r) {
                if (r.message) {
                    $("#claim-status-banner").html(
                        `<div class="alert alert-success">${frappe.utils.escape_html(r.message.message)}</div>`
                    );
                }
            },
            error: function (err) {
                $("#claim-status-banner").html(
                    `<div class="alert alert-danger">Claim failed. Check the code, device name, and claim window.</div>`
                );
            },
        });
    });
};