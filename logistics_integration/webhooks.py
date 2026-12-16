"""Carrier status webhooks.

NCM: https://<site>/api/method/logistics_integration.webhooks.ncm?secret=<webhook secret>
The secret may also be sent in the X-Webhook-Secret header.
"""

import hmac

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils.password import get_decrypted_password

from logistics_integration.carriers.base import TrackingUpdate, normalise_status
from logistics_integration.shipping import apply_tracking_update, booked_elsewhere


def _verify_secret(driver_code):
	header_secret = frappe.get_request_header("X-Webhook-Secret")
	form_secret = frappe.form_dict.get("secret")
	supplied = header_secret if isinstance(header_secret, str) and header_secret else form_secret
	if not isinstance(supplied, str):
		supplied = ""
	carriers = frappe.get_all("Logistics Carrier", {"driver": driver_code}, pluck="name")
	if not carriers:
		raise frappe.AuthenticationError(_("Invalid webhook secret"))
	accounts = frappe.get_all(
		"Logistics Carrier Account",
		filters={"carrier": ("in", carriers)},
		pluck="name",
	)
	matches = []
	for account in accounts:
		expected = get_decrypted_password(
			"Logistics Carrier Account", account, "webhook_secret", raise_exception=False
		)
		if isinstance(expected, str) and expected and supplied and hmac.compare_digest(expected, supplied):
			matches.append(account)
	if len(matches) == 1:
		return matches[0]
	raise frappe.AuthenticationError(_("Invalid webhook secret"))


def _extract_order_ids(payload) -> list[str]:
	raw_ids = payload.get("order_ids")
	if raw_ids is None or raw_ids == []:
		single = payload.get("order_id")
		raw_ids = [single] if single is not None else []
	elif isinstance(raw_ids, str):
		stripped = raw_ids.strip()
		if stripped.startswith("["):
			try:
				parsed = frappe.parse_json(stripped)
			except Exception:
				frappe.throw(_("Invalid order_ids payload"))
			if not isinstance(parsed, list):
				frappe.throw(_("Invalid order_ids payload"))
			raw_ids = parsed
		else:
			raw_ids = [stripped] if stripped else []
	elif isinstance(raw_ids, int | float) and not isinstance(raw_ids, bool):
		raw_ids = [raw_ids]
	elif not isinstance(raw_ids, list):
		frappe.throw(_("Invalid order_ids payload"))

	order_ids = []
	for oid in raw_ids[:200]:
		if not isinstance(oid, str | int) or isinstance(oid, bool):
			frappe.throw(_("Invalid order_ids payload"))
		value = str(oid).strip()
		if value:
			order_ids.append(value)
	return order_ids


def _scalar_text(value) -> str:
	if isinstance(value, str | int | float) and not isinstance(value, bool):
		return str(value)
	return ""


# Called by NCM without a session; the shared webhook secret is verified first.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
@rate_limit(limit=120, seconds=60, methods="POST")
def ncm():
	account = _verify_secret("ncm")
	payload = frappe.form_dict
	if payload.get("test") or payload.get("event") == "test":
		return {"status": "ok"}

	order_ids = _extract_order_ids(payload)
	status = _scalar_text(payload.get("status"))
	comment = _scalar_text(payload.get("comment"))
	updated = 0
	for order_id in order_ids:
		name = frappe.db.get_value(
			"Shipment",
			{"awb_number": order_id, "logistics_carrier_account": account, "docstatus": 1},
		)
		if not name:
			continue
		shipment = frappe.get_doc("Shipment", name)
		if booked_elsewhere(shipment):
			continue
		update = TrackingUpdate(
			carrier_status=status,
			tracking_status=normalise_status(status),
			comment=comment,
		)
		if apply_tracking_update(shipment, update):
			updated += 1
	return {"status": "ok", "updated": updated}
