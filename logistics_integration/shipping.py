"""Carrier booking and tracking for ERPNext Shipments.

A Shipment is created and submitted the standard ERPNext way (for example from
a Delivery Note). Booking it with a carrier records the AWB, tracking link and
carrier status on the same Shipment; no parallel shipment record exists.
"""

import frappe
from frappe import _
from frappe.utils import flt, strip_html

from logistics_integration.account_actions import (
	get_carrier_capabilities,
	get_webhook_url,
	pickup_point_query,
	register_webhook,
	test_account_connection,
	test_webhook,
)
from logistics_integration.carriers import get_driver
from logistics_integration.carriers.base import (
	DELIVERED,
	IN_TRANSIT,
	LOST,
	RETURNED,
	CarrierError,
	ShipmentRequest,
)
from logistics_integration.cash_on_delivery import invoices_for_delivery_notes, record_cod_collection

BOOKED = "Booked"
TERMINAL_TRACKING_STATES = (DELIVERED, RETURNED, LOST)


def _settings():
	return frappe.get_cached_doc("Logistics Integration Settings")


def _address_value(address, field):
	return frappe.db.get_value("Address", address, field) if address else None


def _clean_delivery_address(shipment) -> str:
	return strip_html(shipment.delivery_address or "").replace("\n", ", ").strip(", ")


def _receiver_name(shipment, address=None) -> str | None:
	return (
		shipment.delivery_to
		or shipment.delivery_customer
		or (
			address.address_title
			if address
			else _address_value(shipment.delivery_address_name, "address_title")
		)
	)


def _receiver_phone(shipment) -> str:
	if shipment.delivery_contact_name:
		phone = frappe.db.get_value(
			"Contact", shipment.delivery_contact_name, ["mobile_no", "phone"], as_dict=True
		)
		if phone and (phone.mobile_no or phone.phone):
			return phone.mobile_no or phone.phone
	return _address_value(shipment.delivery_address_name, "phone") or ""


def _shipment_for(action: str, shipment_name: str, *, for_update: bool = False):
	shipment = frappe.get_doc("Shipment", shipment_name, for_update=for_update)
	shipment.check_permission("submit" if action == "book" else "write")
	if shipment.docstatus != 1:
		frappe.throw(_("Submit the Shipment first."))
	if not shipment.logistics_carrier_account:
		frappe.throw(_("Choose a carrier account on the Shipment."))
	if booked_elsewhere(shipment):
		frappe.throw(_("This Shipment is already handled by {0}.").format(shipment.service_provider))
	if action != "book" and not shipment.awb_number:
		frappe.throw(_("This Shipment has not been booked with a carrier yet."))
	return shipment, get_driver(shipment.logistics_carrier_account)


def _run(call, *args):
	try:
		return call(*args)
	except CarrierError as error:
		frappe.throw(str(error), title=_("Carrier Error"))
	except NotImplementedError:
		frappe.throw(_("This carrier does not support that action"))


def booked_elsewhere(doc) -> bool:
	"""Booked, but not by this app: ERPNext's service provider names another carrier."""
	booked = doc.awb_number or doc.shipment_id
	return bool(booked and doc.service_provider and doc.service_provider != doc.logistics_carrier)


def set_carrier_defaults(doc, method=None):
	"""Shipment validate hook: fill carrier details on shipments this app handles."""
	settings = _settings()
	if doc.is_new() and not (doc.awb_number or doc.shipment_id or doc.service_provider):
		doc.logistics_carrier_account = doc.logistics_carrier_account or settings.default_carrier_account
	if not doc.logistics_carrier_account or booked_elsewhere(doc):
		return

	if not doc.logistics_carrier:
		doc.logistics_carrier = frappe.db.get_value(
			"Logistics Carrier Account", doc.logistics_carrier_account, "carrier"
		)
	doc.logistics_delivery_mode = doc.logistics_delivery_mode or settings.default_delivery_mode
	doc.logistics_destination_point = doc.logistics_destination_point or _address_value(
		doc.delivery_address_name, "logistics_delivery_point"
	)
	doc.logistics_origin_point = (
		doc.logistics_origin_point
		or frappe.db.get_value(
			"Logistics Carrier Account", doc.logistics_carrier_account, "default_pickup_point"
		)
		or _address_value(doc.pickup_address_name, "logistics_delivery_point")
	)
	doc.kataho_code = doc.kataho_code or _address_value(doc.delivery_address_name, "kataho_code")
	if doc.is_new() and not doc.logistics_cod_amount and settings.collect_cod_from_invoice:
		doc.logistics_cod_amount = outstanding_for_delivery_notes(
			[row.delivery_note for row in doc.shipment_delivery_note]
		)


def outstanding_for_delivery_notes(delivery_notes) -> float:
	"""Unpaid amount of the Sales Invoices linked to these Delivery Notes, at most their value.

	An invoice is linked either way: made from the Delivery Note (invoice row names the
	note) or made first (note row names the invoice). The cap keeps an invoice that
	covers several Delivery Notes from being collected in full on each Shipment.
	"""
	delivery_notes = [name for name in delivery_notes if name]
	invoices = invoices_for_delivery_notes(delivery_notes)
	if not invoices:
		return 0
	outstanding = sum(
		frappe.get_all(
			"Sales Invoice",
			filters={"name": ("in", list(invoices)), "docstatus": 1},
			pluck="outstanding_amount",
		)
	)
	notes_value = sum(
		frappe.get_all("Delivery Note", filters={"name": ("in", delivery_notes)}, pluck="grand_total")
	)
	return flt(max(min(flt(outstanding), flt(notes_value)), 0))


def build_request(shipment, driver) -> ShipmentRequest:
	"""Build a carrier-agnostic ShipmentRequest from an ERPNext Shipment."""
	phone = _receiver_phone(shipment)
	if not phone:
		frappe.throw(_("Add a phone number to the delivery contact or address."))
	if not shipment.delivery_address_name:
		frappe.throw(_("Delivery address is required on the Shipment."))
	address = frappe.get_cached_doc("Address", shipment.delivery_address_name)
	return ShipmentRequest(
		reference=shipment.name,
		receiver_name=_receiver_name(shipment, address),
		receiver_phone=phone,
		address=_clean_delivery_address(shipment),
		origin_code=driver.location_code(shipment.logistics_origin_point),
		destination_code=driver.location_code(shipment.logistics_destination_point),
		delivery_mode=shipment.logistics_delivery_mode or _settings().default_delivery_mode,
		cod_amount=flt(shipment.logistics_cod_amount),
		weight_kg=flt(shipment.total_weight) or flt(_settings().default_parcel_weight) or 1,
		description=shipment.description_of_content or "",
		kataho_code=shipment.kataho_code,
		latitude=address.get("logistics_latitude"),
		longitude=address.get("logistics_longitude"),
	)


def tracking_url(carrier, awb_number):
	"""Format the carrier's tracking URL if it is an HTTP(S) template."""
	template = frappe.db.get_value("Logistics Carrier", carrier, "tracking_url_template")
	if not (template and awb_number):
		return None
	url = template.replace("{awb}", awb_number)
	return url if url.startswith(("http://", "https://")) else None


def apply_tracking_update(shipment, update) -> bool:
	"""Record a carrier status without regressing terminal states. Returns True if changed."""
	if (
		shipment.tracking_status in TERMINAL_TRACKING_STATES
		and update.tracking_status != shipment.tracking_status
	):
		return False
	if (
		update.carrier_status == shipment.logistics_carrier_status
		and update.tracking_status == shipment.tracking_status
	):
		return False
	values = {
		"logistics_carrier_status": update.carrier_status,
		"tracking_status": update.tracking_status,
		"tracking_status_info": update.location or shipment.tracking_status_info,
	}
	if update.tracking_status == DELIVERED:
		values["status"] = "Completed"
	if update.comment:
		values["logistics_last_comment"] = update.comment
	shipment.db_set(values)
	shipment.add_comment(
		"Info",
		_("{0}: {1}").format(shipment.logistics_carrier, update.carrier_status or update.tracking_status),
	)
	if update.tracking_status == DELIVERED:
		record_cod_collection(shipment)
	return True


@frappe.whitelist(methods=["POST"])
def book_shipment(shipment: str, awb_number: str | None = None) -> dict:
	"""Book with the carrier's API, or record the AWB of a carrier without one."""
	shipment, driver = _shipment_for("book", shipment, for_update=True)
	existing_awb = (shipment.awb_number or "").strip() or (shipment.shipment_id or "").strip()
	if existing_awb:
		frappe.throw(_("Shipment is already booked under {0}").format(existing_awb))

	manual_awb = (awb_number or "").strip()
	if awb_number is not None and not manual_awb:
		frappe.throw(_("Enter a valid AWB number."))

	if manual_awb:
		awb, charge = manual_awb, None
	elif driver.supports_booking:
		booking = _run(driver.book, build_request(shipment, driver))
		awb, charge = booking.awb_number, booking.charge
	else:
		frappe.throw(_("Enter the AWB number from the courier."))

	values = {
		"awb_number": awb,
		"shipment_id": awb,
		"carrier": shipment.logistics_carrier,
		"service_provider": shipment.logistics_carrier,
		"tracking_url": tracking_url(shipment.logistics_carrier, awb),
		"status": BOOKED,
		"tracking_status": IN_TRANSIT,
		"logistics_carrier_status": BOOKED,
	}
	if charge is not None:
		values["shipment_amount"] = charge
	shipment.db_set(values)
	shipment.add_comment("Info", _("Booked with {0}, AWB {1}").format(shipment.logistics_carrier, awb))
	return values


@frappe.whitelist(methods=["POST"])
def refresh_tracking(shipment: str) -> dict:
	"""Fetch and apply the latest tracking status for a booked shipment."""
	shipment, driver = _shipment_for("track", shipment)
	update = _run(driver.track, shipment.awb_number)
	apply_tracking_update(shipment, update)
	return {"carrier_status": update.carrier_status, "tracking_status": update.tracking_status}


@frappe.whitelist(methods=["POST"])
def get_shipping_rate(shipment: str) -> float:
	"""Query the carrier rate for a Shipment's origin, destination, and mode."""
	shipment = frappe.get_doc("Shipment", shipment)
	shipment.check_permission("read")
	if not shipment.logistics_carrier_account:
		frappe.throw(_("Choose a carrier account on the Shipment."))
	driver = get_driver(shipment.logistics_carrier_account)
	rate = _run(
		driver.get_rate,
		driver.location_code(shipment.logistics_origin_point),
		driver.location_code(shipment.logistics_destination_point),
		shipment.logistics_delivery_mode,
	)
	return flt(rate)


@frappe.whitelist(methods=["POST"])
def cancel_booking(shipment: str, reason: str) -> None:
	"""Request shipment cancellation / return from the carrier."""
	shipment, driver = _shipment_for("cancel", shipment)
	_run(driver.cancel, shipment.awb_number, reason)
	shipment.db_set("logistics_carrier_status", "Return Requested")
	shipment.add_comment("Info", _("Return requested: {0}").format(reason))


@frappe.whitelist(methods=["POST"])
def redirect_shipment(
	shipment: str,
	delivery_point: str,
	phone: str | None = None,
	receiver_name: str | None = None,
	address: str | None = None,
) -> None:
	"""Redirect a booked shipment to a new carrier delivery point."""
	shipment, driver = _shipment_for("redirect", shipment)
	code = driver.redirect_location_code(delivery_point)
	if not code:
		frappe.throw(
			_("Delivery Point {0} has no {1} mapping").format(delivery_point, shipment.logistics_carrier)
		)
	recipient_name = receiver_name or _receiver_name(shipment)
	dest_address = (
		address
		or _clean_delivery_address(shipment)
		or _address_value(shipment.delivery_address_name, "address_line1")
	)
	dest_phone = phone or _receiver_phone(shipment)
	if not recipient_name:
		frappe.throw(_("Recipient name is required to redirect shipment."))
	if not dest_address:
		frappe.throw(_("Destination address is required to redirect shipment."))
	if not dest_phone:
		frappe.throw(_("Destination phone is required to redirect shipment."))
	_run(driver.redirect, shipment.awb_number, code, dest_phone, recipient_name, dest_address)
	shipment.db_set("logistics_destination_point", delivery_point)
	shipment.add_comment("Info", _("Redirected to {0}").format(delivery_point))


@frappe.whitelist(methods=["POST"])
def add_carrier_comment(shipment: str, comment: str) -> None:
	"""Send a comment to the carrier and log it on the Shipment."""
	if not (comment or "").strip():
		frappe.throw(_("Enter a message for the carrier."))
	shipment, driver = _shipment_for("comment", shipment)
	_run(driver.add_comment, shipment.awb_number, comment)
	shipment.db_set("logistics_last_comment", comment)
	shipment.add_comment("Comment", comment)


__all__ = [
	"BOOKED",
	"add_carrier_comment",
	"apply_tracking_update",
	"book_shipment",
	"booked_elsewhere",
	"build_request",
	"cancel_booking",
	"get_carrier_capabilities",
	"get_shipping_rate",
	"get_webhook_url",
	"outstanding_for_delivery_notes",
	"pickup_point_query",
	"redirect_shipment",
	"refresh_tracking",
	"register_webhook",
	"set_carrier_defaults",
	"test_account_connection",
	"test_webhook",
	"tracking_url",
]
