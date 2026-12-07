frappe.ui.form.on("USC Sorter Settings", {
    refresh(frm) {
        frm.add_custom_button(__("Test ThingsBoard Connection"), () => {
            if (!frm.doc.thingsboard_url) {
                frappe.msgprint(__("Please enter a ThingsBoard URL first."));
                return;
            }
            frappe.call({
                method: "usc_sorter_manager.api.test_tb_settings",
                args: {
                    tb_url: frm.doc.thingsboard_url,
                },
                freeze: true,
                freeze_message: __("Checking ThingsBoard API key..."),
                callback(r) {
                    if (r.message && r.message.ok) {
                        frappe.msgprint({
                            title: __("Connection OK"),
                            message: r.message.detail,
                            indicator: "green",
                        });
                    }
                },
            });
        });
    },
});