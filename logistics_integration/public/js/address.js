frappe.ui.form.on("Address", {
	setup(frm) {
		frm.set_query("logistics_delivery_point", () => ({
			query: "logistics_integration.geo.delivery_points.delivery_point_query",
		}));
	},
	refresh(frm) {
		frm.add_custom_button(__("Pick Location"), () =>
			logistics.pick_location({
				kataho_code: frm.doc.kataho_code,
				latitude: frm.doc.logistics_latitude,
				longitude: frm.doc.logistics_longitude,
				callback: (location) => {
					// A picked location replaces the address; it can be edited afterwards.
					const values = {
						kataho_code: location.kataho_code,
						logistics_latitude: location.latitude,
						logistics_longitude: location.longitude,
						logistics_delivery_point: location.delivery_point,
						logistics_plus_code: location.plus_code || "",
						address_line1: location.address_line1,
						city: location.municipality,
						county: location.district,
						state: location.province,
						pincode: location.postcode,
					};
					frm.set_value(
						Object.fromEntries(
							Object.entries(values).filter(([, value]) => value != null)
						)
					);
				},
			})
		);
	},
});
