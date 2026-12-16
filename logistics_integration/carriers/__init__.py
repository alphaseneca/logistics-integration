"""Carrier driver registry.

Apps can add carriers through the `logistics_carrier_drivers` hook:

	logistics_carrier_drivers = {"mycarrier": "my_app.carriers.MyCarrierDriver"}

and selecting that driver code on a Logistics Carrier.
"""

import frappe
from frappe import _

from logistics_integration.carriers.base import CarrierDriver

BUILTIN_DRIVERS = {
	"ncm": "logistics_integration.carriers.ncm.NCMDriver",
	"pathao": "logistics_integration.carriers.pathao.PathaoDriver",
	"upaya": "logistics_integration.carriers.upaya.UpayaDriver",
}


def driver_paths() -> dict:
	paths = dict(BUILTIN_DRIVERS)
	for code, path in (frappe.get_hooks("logistics_carrier_drivers") or {}).items():
		paths[code] = path[-1] if isinstance(path, list) else path
	return paths


def get_driver(account_name: str) -> CarrierDriver:
	account = frappe.get_doc("Logistics Carrier Account", account_name)
	code = frappe.db.get_value("Logistics Carrier", account.carrier, "driver")
	path = driver_paths().get(code)
	if not path:
		frappe.throw(_("No carrier integration is registered for {0}").format(code))
	return frappe.get_attr(path)(account)


@frappe.whitelist(methods=["POST"])
def sync_all_delivery_points() -> int:
	"""Sync delivery points from all configured active carriers without asking one-by-one."""
	frappe.has_permission("Logistics Delivery Point", "create", throw=True)
	total_synced = 0

	# 1. Sync NCM
	from logistics_integration.carriers.ncm_branches import (
		_ncm_carriers,
		enrich_delivery_points,
		sync_ncm_branches,
	)

	ncm_carriers = _ncm_carriers()
	if ncm_carriers:
		ncm_accounts = frappe.get_all(
			"Logistics Carrier Account",
			filters={"carrier": ("in", ncm_carriers)},
			pluck="name",
		)
		for acc in ncm_accounts:
			try:
				count = sync_ncm_branches(account=acc)
				total_synced += count
			except Exception as e:
				frappe.log_error(title=f"Failed syncing NCM branches for account {acc}", message=str(e))

	# 2. Enrich municipalities from local level GeoJSON boundaries
	try:
		enrich_delivery_points()
	except Exception as e:
		frappe.log_error(title="Failed auto-enriching delivery point municipalities", message=str(e))

	return total_synced
