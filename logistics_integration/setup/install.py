import frappe

from logistics_integration.setup.carriers import ensure_carriers
from logistics_integration.setup.custom_fields import ensure_custom_fields


def after_install():
	after_migrate()


def after_migrate():
	ensure_custom_fields()
	ensure_carriers()
	frappe.get_single("Logistics Integration Settings").save(ignore_permissions=True)
	frappe.clear_cache()
	# Local level boundaries load in the background the first time.
	from logistics_integration.geo.local_levels import queue_sync

	queue_sync()
