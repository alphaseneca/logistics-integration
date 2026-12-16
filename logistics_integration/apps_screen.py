import frappe


def has_app_permission() -> bool:
	"""Show Logistics on the apps screen to users who may read Shipments."""
	return bool(frappe.has_permission("Shipment", "read"))
