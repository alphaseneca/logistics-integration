// "Pick Location" in ERPNext's New Customer dialog. ERPNext looks the dialog class
// up by name (frappe.ui.form.CustomerQuickEntryForm); this extends that class.
// Picking fills the primary address; the Kataho code, coordinates and delivery
// point are put on that address when the customer is saved.

frappe.provide("frappe.ui.form");

const ERPNextCustomerQuickEntry = frappe.ui.form.CustomerQuickEntryForm;

if (ERPNextCustomerQuickEntry) {
	frappe.ui.form.CustomerQuickEntryForm = class extends ERPNextCustomerQuickEntry {
		get_variant_fields() {
			const fields = super.get_variant_fields();
			const at = fields.findIndex((df) => df.fieldname === "address_line1");
			if (at === -1) return fields;
			fields.splice(
				at,
				0,
				{
					fieldname: "logistics_pick_location",
					fieldtype: "Button",
					label: __("Pick Location"),
					click: () => this.pick_location(),
				},
				{ fieldname: "logistics_location", fieldtype: "Data", hidden: 1 }
			);
			return fields;
		}

		render_dialog() {
			super.render_dialog();
			// Lines up with the location picker opened over it (see map_picker.js).
			this.dialog.$wrapper.css("scrollbar-gutter", "stable");
		}

		pick_location() {
			logistics.pick_location({
				callback: (location) =>
					this.dialog.set_values({
						// A picked location replaces the address; it can be edited afterwards.
						address_line1:
							location.address_line1 ||
							location.kataho_code ||
							location.municipality,
						city: location.municipality || location.district,
						state: location.province,
						pincode: location.postcode || "",
						country_address: "Nepal",
						logistics_location: JSON.stringify(location),
					}),
			});
		}
	};
}
