frappe.pages["led-rpc-test"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: "ESP32 setLed RPC Dummy Tester",
        single_column: true,
    });

    const $container = $(`
        <div class="p-4" style="max-width: 600px;">
            <div id="rpc-form-area"></div>
            <hr>
            <h5>RPC Response</h5>
            <pre id="rpc-result-box" class="p-3 bg-light border rounded">Waiting for test run...</pre>
        </div>
    `).appendTo(page.body);

    const field_group = new frappe.ui.FieldGroup({
        parent: $container.find("#rpc-form-area"),
        fields: [
            {
                label: "ThingsBoard Device ID (UUID)",
                fieldname: "device_id",
                fieldtype: "Data",
                reqd: 1,
                placeholder: "e.g. 123e4567-e89b-12d3-a456-426614174000",
            },
            {
                label: "Drawer Address",
                fieldname: "drawer",
                fieldtype: "Int",
                reqd: 1,
                default: 16,
            },
            {
                label: "ATtiny Address",
                fieldname: "tiny",
                fieldtype: "Int",
                reqd: 1,
                default: 64,
            },
            {
                label: "LED Color",
                fieldname: "color",
                fieldtype: "Select",
                options: ["green", "red", "blue"],
                reqd: 1,
                default: "green",
            },
        ],
    });

    field_group.make();

    page.set_primary_action("Send setLed RPC", function () {
        const values = field_group.get_values();
        if (!values) {
            return;
        }

        $("#rpc-result-box").text("Sending RPC to ThingsBoard Cloud...");

        frappe.call({
            method: "usc_sorter_manager.api.test_set_led",
            args: {
                device_id: values.device_id.trim(),
                drawer: values.drawer,
                tiny: values.tiny,
                color: values.color,
            },
            callback: function (r) {
                if (r.message) {
                    $("#rpc-result-box").text(JSON.stringify(r.message, null, 2));
                }
            },
            error: function (err) {
                $("#rpc-result-box").text(
                    "Error:\n" + JSON.stringify(err, null, 2)
                );
            },
        });
    });
};