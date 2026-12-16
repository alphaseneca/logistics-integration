import frappe

from logistics_integration.geo import kataho


def extend_bootinfo(bootinfo):
	if frappe.session.user == "Guest":
		return
	settings = frappe.get_cached_doc("Logistics Integration Settings")
	bootinfo.logistics = {
		# Only whether codes can be looked up (enabled, URL and key); never the key itself.
		"kataho": kataho.is_enabled(),
		"map": {
			"lat": settings.default_map_lat,
			"lng": settings.default_map_lng,
			"zoom": settings.default_map_zoom,
			"tile_url": settings.map_tile_url,
			"attribution": settings.map_attribution,
		},
	}
