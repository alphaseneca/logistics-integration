"""Carrier driver interface.

A driver talks to one carrier's API. It receives a ShipmentRequest built from
an ERPNext Shipment and returns plain results; it never writes documents.
"""

from dataclasses import dataclass, field

import frappe


class CarrierError(frappe.ValidationError):
	"""Raised when a carrier rejects a request or cannot be reached."""


# Normalised tracking states, mapped onto Shipment.tracking_status.
IN_TRANSIT = "In Progress"
DELIVERED = "Delivered"
RETURNED = "Returned"
LOST = "Lost"


def normalise_status(status: str) -> str:
	"""Map a carrier's free-text status onto Shipment.tracking_status."""
	text = " ".join((status or "").lower().replace("_", " ").split())
	# Only a status that starts with "delivered" is final: NCM also reports "Sent for Delivery".
	if text == "delivered" or text.startswith("delivered "):
		return DELIVERED
	if "return" in text or "rto" in text:
		return RETURNED
	if "lost" in text or "damage" in text:
		return LOST
	return IN_TRANSIT


@dataclass
class ShipmentRequest:
	reference: str
	receiver_name: str
	receiver_phone: str
	address: str
	origin_code: str | None
	destination_code: str | None
	delivery_mode: str
	cod_amount: float
	weight_kg: float
	description: str = ""
	receiver_phone_alt: str = ""
	kataho_code: str | None = None
	latitude: float | None = None
	longitude: float | None = None


@dataclass
class Booking:
	awb_number: str
	raw: dict = field(default_factory=dict)
	charge: float | None = None


@dataclass
class TrackingUpdate:
	carrier_status: str
	tracking_status: str = IN_TRANSIT
	location: str = ""
	comment: str = ""


class CarrierDriver:
	supports_booking = False
	supports_rates = False
	supports_tracking = False
	supports_cancellation = False
	supports_redirection = False
	supports_comments = False
	supports_bulk_tracking = False
	supports_webhook_registration = False
	# The Carrier Account fields this carrier's API needs, from api_key, api_token,
	# api_secret, api_username and api_password; the form shows only these.
	credentials: tuple[str, ...] = ()

	def __init__(self, account):
		self.account = account
		self.carrier = account.carrier
		self.base_url = (account.api_base_url or "").rstrip("/")

	# Which column of Logistics Delivery Point the carrier's API expects.
	location_field = "carrier_location_code"

	def _lookup_delivery_point(self, delivery_point: str | None, fields: list[str]) -> dict | None:
		"""Fetch carrier mapping fields for a Delivery Point by name or point_name."""
		if not delivery_point:
			return None
		for filters in (
			{"name": delivery_point, "carrier": self.carrier},
			{"point_name": delivery_point, "carrier": self.carrier},
		):
			row = frappe.db.get_value("Logistics Delivery Point", filters, fields, as_dict=True)
			if row:
				return row
		return None

	def location_code(self, delivery_point: str | None) -> str | None:
		"""This carrier's id for a Delivery Point, from its direct fields."""
		fields = (
			[self.location_field]
			if self.location_field == "carrier_location_code"
			else [self.location_field, "carrier_location_code"]
		)
		row = self._lookup_delivery_point(delivery_point, fields)
		if not row:
			return None
		for fieldname in fields:
			if row.get(fieldname):
				return row[fieldname]
		return None

	def redirect_location_code(self, delivery_point: str | None) -> str | None:
		"""Location identifier used when redirecting a shipment."""
		return self.location_code(delivery_point)

	@classmethod
	def get_capabilities(cls) -> dict:
		return {
			"booking": cls.supports_booking,
			"rates": cls.supports_rates,
			"tracking": cls.supports_tracking,
			"cancellation": cls.supports_cancellation,
			"redirection": cls.supports_redirection,
			"comments": cls.supports_comments,
			"webhook_registration": cls.supports_webhook_registration,
			"api": any(
				(
					cls.supports_booking,
					cls.supports_rates,
					cls.supports_tracking,
					cls.supports_cancellation,
					cls.supports_redirection,
					cls.supports_comments,
				)
			),
			"credentials": list(cls.credentials),
		}

	def capabilities(self) -> dict:
		return self.get_capabilities()

	def test_connection(self) -> str:
		raise NotImplementedError

	def get_rate(self, origin_code, destination_code, delivery_mode) -> float:
		raise NotImplementedError

	def book(self, request: ShipmentRequest) -> Booking:
		raise NotImplementedError

	def track(self, awb_number: str) -> TrackingUpdate:
		raise NotImplementedError

	def track_many(self, awb_numbers: list[str]) -> dict[str, TrackingUpdate]:
		"""{awb number: update} for carriers that report many orders in one request."""
		raise NotImplementedError

	def register_webhook(self, url: str) -> None:
		"""Tell the carrier where to send status updates."""
		raise NotImplementedError

	def test_webhook(self, url: str) -> None:
		"""Ask the carrier to send a test update to the address."""
		raise NotImplementedError

	def cancel(self, awb_number: str, reason: str) -> None:
		raise NotImplementedError

	def redirect(
		self,
		awb_number: str,
		destination_code: str,
		phone: str | None,
		name: str | None = None,
		address: str | None = None,
	) -> None:
		raise NotImplementedError

	def add_comment(self, awb_number: str, comment: str) -> None:
		raise NotImplementedError
