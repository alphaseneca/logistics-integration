"""Nepal Can Move (NCM) vendor API.

From NCM's own documents: "NCM API Documentation" (V20260116) and "NCM Webhook
Integration Documentation". Limits per vendor: 1,000 orders created and 20,000
order views (detail, comments, status) a day, so open orders are tracked with one
bulk status request rather than one request per order.
"""

import frappe
import requests

from logistics_integration.carriers.base import (
	Booking,
	CarrierDriver,
	CarrierError,
	ShipmentRequest,
	TrackingUpdate,
	normalise_status,
)
from logistics_integration.url_validation import validate_external_url

TIMEOUT = 15
DELIVERY_TYPES = {
	"Door to Door": "Door2Door",
	"Door to Branch": "Door2Branch",
	"Branch to Door": "Branch2Door",
	"Branch to Branch": "Branch2Branch",
}


class NCMDriver(CarrierDriver):
	# NCM identifies branches by name.
	location_field = "carrier_location_name"
	supports_booking = True
	supports_rates = True
	supports_tracking = True
	supports_cancellation = True
	supports_redirection = True
	supports_comments = True
	supports_bulk_tracking = True
	supports_webhook_registration = True
	# NCM issues one API token per vendor ("Authorization: Token <key>").
	credentials = ("api_token",)
	BULK_SIZE = 100  # NCM states no batch limit; requests are kept small

	def _request(self, method, path, **kwargs):
		if not self.base_url:
			raise CarrierError(f"Set an API Base URL on carrier account {self.account.name}")
		base_url = validate_external_url(
			self.base_url,
			require_https=True,
			block_private=True,
			label="API Base URL",
			exc=CarrierError,
		).rstrip("/")
		token = self.account.get_password("api_token", raise_exception=False)
		if not token:
			raise CarrierError(f"Set an API token on carrier account {self.account.name}")
		try:
			response = requests.request(
				method,
				f"{base_url}{path}",
				headers={"Authorization": f"Token {token}", "Accept": "application/json"},
				timeout=TIMEOUT,
				allow_redirects=False,
				**kwargs,
			)
			if isinstance(response.status_code, int) and 300 <= response.status_code < 400:
				raise CarrierError("NCM API redirects are not allowed.")
			if not response.ok:
				frappe.log_error(
					title=f"NCM API error ({response.status_code})",
					message=(response.text or "")[:1000],
				)
				raise CarrierError(f"NCM returned HTTP {response.status_code}. See Error Log for details.")
			return response.json()
		except (requests.RequestException, ValueError) as error:
			raise CarrierError(f"NCM request failed: {error}") from error

	def list_branches(self) -> list[dict]:
		data = self._request("GET", "/api/v2/branches")
		return data if isinstance(data, list) else data.get("data") or data.get("branches") or []

	def test_connection(self) -> str:
		return f"Connected to NCM: {len(self.list_branches())} branches available."

	def get_rate(self, origin_code, destination_code, delivery_mode) -> float:
		data = self._request(
			"GET",
			"/api/v1/shipping-rate",
			params={
				"creation": origin_code,
				"destination": destination_code,
				"type": DELIVERY_TYPES.get(delivery_mode, "Door2Door"),
			},
		)
		if "charge" not in data and "rate" not in data:
			raise CarrierError(f"NCM did not return a rate: {data}")
		return float(data.get("charge", data.get("rate")))

	def book(self, request: ShipmentRequest) -> Booking:
		if not (request.origin_code and request.destination_code):
			raise CarrierError("Set origin and destination delivery points mapped to NCM branches")
		data = self._request(
			"POST",
			"/api/v1/order/create",
			json={
				"name": request.receiver_name,
				"phone": request.receiver_phone,
				"phone2": request.receiver_phone_alt,
				"address": request.address,
				"fbranch": request.origin_code,
				"branch": request.destination_code,
				"cod_charge": request.cod_amount,
				"package": request.description,
				"vref_id": request.reference,
				"instruction": request.description,
				"delivery_type": DELIVERY_TYPES.get(request.delivery_mode, "Door2Door"),
				"weight": request.weight_kg,
			},
		)
		order_id = data.get("orderid") or data.get("order_id")
		if not order_id:
			raise CarrierError(f"NCM did not return an order id: {data}")
		return Booking(awb_number=str(order_id), raw=data)

	def track(self, awb_number: str) -> TrackingUpdate:
		"""Order Details: {orderid, cod_charge, delivery_charge, last_delivery_status, payment_status}."""
		status = (
			self._request("GET", "/api/v1/order", params={"id": awb_number}).get("last_delivery_status") or ""
		)
		return TrackingUpdate(carrier_status=status, tracking_status=normalise_status(status))

	def track_many(self, awb_numbers: list[str]) -> dict[str, TrackingUpdate]:
		"""Retrieve Order statuses: {"result": {order id: status}, "errors": [order ids]}."""
		updates = {}
		for start in range(0, len(awb_numbers), self.BULK_SIZE):
			batch = awb_numbers[start : start + self.BULK_SIZE]
			orders = [int(awb) if str(awb).isdigit() else awb for awb in batch]
			result = (self._request("POST", "/api/v1/orders/statuses", json={"orders": orders}) or {}).get(
				"result"
			) or {}
			for order_id, status in result.items():
				updates[str(order_id)] = TrackingUpdate(
					carrier_status=status, tracking_status=normalise_status(status)
				)
		return updates

	def register_webhook(self, url: str) -> None:
		"""Create/Update Webhook URLs."""
		self._request("POST", "/api/v2/vendor/webhook", json={"webhook_url": url})

	def test_webhook(self, url: str) -> None:
		"""Test Webhook URL: NCM sends a test payload to the address and reports how it went."""
		test = self._request("POST", "/api/v2/vendor/webhook/test", json={"webhook_url": url}) or {}
		if not test.get("success") or test.get("status_code") not in (None, 200):
			err = str(test.get("error") or test.get("response") or test)
			if "1010" in err:
				raise CarrierError(
					"NCM's test call failed with Cloudflare Error 1010: Access Denied. "
					"Cloudflare's Browser Integrity Check or Bot Fight Mode on your domain blocked NCM's test request. "
					"To resolve: In Cloudflare Dashboard, go to Security > WAF and allow requests to path '/api/method/logistics_integration.webhooks.ncm' "
					"(or disable 'Browser Integrity Check'). Alternatively, paste the Webhook URL below directly into NCM Vendor Portal under Settings > API / Webhooks."
				)
			raise CarrierError(f"NCM's test call failed: {err}")

	def cancel(self, awb_number: str, reason: str) -> None:
		pk = int(awb_number) if str(awb_number).isdigit() else awb_number
		payload = {"pk": pk}
		if reason:
			payload["comment"] = reason
		self._request("POST", "/api/v2/vendor/order/return", json=payload)

	def redirect_location_code(self, delivery_point: str | None) -> str | None:
		"""NCM redirect takes an integer branch ID when stored, otherwise the branch name."""
		row = self._lookup_delivery_point(delivery_point, ["carrier_location_code", "carrier_location_name"])
		if not row:
			return None
		code = row.get("carrier_location_code")
		if code and str(code).isdigit():
			return str(code)
		return row.get(self.location_field) or code

	def redirect(
		self,
		awb_number: str,
		destination_code: str,
		phone: str | None,
		name: str | None = None,
		address: str | None = None,
	) -> None:
		pk = int(awb_number) if str(awb_number).isdigit() else awb_number
		dest = int(destination_code) if str(destination_code).isdigit() else destination_code
		payload = {"pk": pk, "destination": dest}
		if phone:
			payload["phone"] = phone
		if name:
			payload["name"] = name
		if address:
			payload["address"] = address
		self._request("POST", "/api/v2/vendor/order/redirect", json=payload)

	def add_comment(self, awb_number: str, comment: str) -> None:
		self._request("POST", "/api/v1/comment", json={"orderid": awb_number, "comments": comment})

	def recent_comments(self) -> list[dict]:
		data = self._request("GET", "/api/v1/order/getbulkcomments")
		return data if isinstance(data, list) else data.get("data") or data.get("comments") or []
