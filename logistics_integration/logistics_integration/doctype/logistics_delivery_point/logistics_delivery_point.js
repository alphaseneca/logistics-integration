frappe.ui.form.on("Logistics Delivery Point", {
	refresh(frm) {
		frm.add_custom_button(__("Pick on Map"), () =>
			logistics.pick_location({
				latitude: frm.doc.latitude,
				longitude: frm.doc.longitude,
				kataho_code: frm.doc.kataho_code,
				callback: (place) => {
					frm.set_value("latitude", place.latitude);
					frm.set_value("longitude", place.longitude);
					if (place.kataho_code) frm.set_value("kataho_code", place.kataho_code);
				},
			})
		);
		render_map(frm);
	},
});

function render_map(frm) {
	const { latitude: lat, longitude: lng } = frm.doc;
	if (!lat || !lng || !window.L) return;
	const wrapper = frm.fields_dict.map_html.$wrapper.empty();
	const el = $(
		`<div style="height: 240px; border-radius: var(--border-radius-md);"></div>`
	).appendTo(wrapper)[0];
	const settings = (frappe.boot.logistics || {}).map || {};
	const map = L.map(el).setView([lat, lng], 15);
	L.tileLayer(settings.tile_url, {
		attribution: frappe.utils.escape_html(settings.attribution || ""),
	}).addTo(map);
	L.marker([lat, lng]).addTo(map);
}
