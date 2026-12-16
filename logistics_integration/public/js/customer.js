frappe.ui.form.on("Customer", {
	refresh(frm) {
		if (frm.is_new() || !frappe.model.can_create("Address")) return;
		frm.add_custom_button(
			__("Address by Kataho Code"),
			() =>
				logistics.pick_location({
					callback: (location) =>
						frappe.call({
							method: "logistics_integration.geo.locations.create_customer_address",
							args: { customer: frm.doc.name, location },
							freeze: true,
							callback: () => {
								frappe.show_alert({
									message: __("Address added"),
									indicator: "green",
								});
								frm.reload_doc();
							},
						}),
				}),
			__("Create")
		);
	},
});
