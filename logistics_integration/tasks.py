import frappe
from frappe.utils import cint, now_datetime

from logistics_integration.carriers import get_driver
from logistics_integration.carriers.base import CarrierError
from logistics_integration.shipping import apply_tracking_update

LAST_SYNC_KEY = "logistics_integration:last_tracking_sync"
OPEN_STATES = ("", "In Progress")


def sync_open_shipments():
	"""Scheduled every five minutes; runs at the interval set in Logistics Integration Settings."""
	interval = cint(frappe.db.get_single_value("Logistics Integration Settings", "tracking_sync_interval"))
	if interval <= 0:
		return
	last = frappe.cache.get_value(LAST_SYNC_KEY)
	if last and (now_datetime() - frappe.utils.get_datetime(last)).total_seconds() < interval * 60:
		return
	frappe.cache.set_value(LAST_SYNC_KEY, str(now_datetime()))

	shipments = frappe.get_all(
		"Shipment",
		filters={
			"docstatus": 1,
			"awb_number": ("is", "set"),
			"logistics_carrier_account": ("is", "set"),
			"tracking_status": ("in", OPEN_STATES),
		},
		fields=["name", "logistics_carrier_account", "logistics_carrier", "service_provider", "awb_number"],
	)
	by_account = {}
	for row in shipments:
		# Only shipments this app booked; another shipping app tracks its own.
		if row.service_provider == row.logistics_carrier:
			by_account.setdefault(row.logistics_carrier_account, []).append(row)
	for account, rows in by_account.items():
		try:
			driver = get_driver(account)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Tracking sync failed for carrier account {account}")
			continue
		if driver.supports_bulk_tracking:
			_track_together(driver, account, rows)
		elif driver.supports_tracking:
			for row in rows:
				_apply(row.name, lambda row=row, driver=driver: driver.track(row.awb_number))


def _track_together(driver, account, rows):
	"""One request for all of an account's open shipments (carrier API limits)."""
	try:
		updates = driver.track_many([row.awb_number for row in rows])
	except CarrierError:
		frappe.db.rollback()
		frappe.log_error(title=f"Tracking sync failed for carrier account {account}")
		return
	for row in rows:
		if row.awb_number in updates:
			_apply(row.name, lambda row=row: updates[row.awb_number])


def _apply(shipment, get_update):
	try:
		apply_tracking_update(frappe.get_doc("Shipment", shipment), get_update())
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"Tracking sync failed for {shipment}")
