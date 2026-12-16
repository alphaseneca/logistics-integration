"""Remove what Frappe's uninstall leaves. Custom fields carry the module, so Frappe deletes them."""

import frappe


def before_uninstall():
	# Frappe's uninstall leaves scheduled jobs until the next sync.
	frappe.db.delete("Scheduled Job Type", {"method": ("like", "logistics_integration.%")})
	frappe.db.delete("Singles", {"doctype": "Logistics Integration Settings"})
	frappe.db.delete(
		"__Auth", {"doctype": ("in", ("Logistics Integration Settings", "Logistics Carrier Account"))}
	)
	frappe.clear_cache()
