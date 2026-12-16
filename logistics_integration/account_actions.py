"""Carrier account capability, webhook registration, and pickup point endpoints."""

import secrets
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import cint
from pypika import Case

from logistics_integration.carriers import driver_paths, get_driver
from logistics_integration.carriers.base import CarrierError


def _webhook_account(account):
	frappe.has_permission("Logistics Carrier Account", "write", doc=account, throw=True)
	doc = frappe.get_doc("Logistics Carrier Account", account)
	driver = get_driver(account)
	if not driver.supports_webhook_registration:
		frappe.throw(_("{0} does not take webhook addresses through its API").format(doc.carrier))
	return doc, driver


def _webhook_url(doc, secret) -> str:
	code = frappe.db.get_value("Logistics Carrier", doc.carrier, "driver")
	path = f"/api/method/logistics_integration.webhooks.{code}"
	return frappe.utils.get_url(path) + "?" + urlencode({"secret": secret})


@frappe.whitelist(methods=["GET", "POST"])
def get_carrier_capabilities(account: str | None = None, carrier: str | None = None) -> dict:
	"""Return feature flags and required credential fields for an account or carrier."""
	if account and frappe.db.exists("Logistics Carrier Account", account):
		frappe.has_permission("Logistics Carrier Account", "read", doc=account, throw=True)
		return get_driver(account).capabilities()

	if carrier:
		frappe.has_permission("Logistics Carrier", "read", throw=True)
		code = frappe.db.get_value("Logistics Carrier", carrier, "driver")
		path = driver_paths().get(code)
		if path:
			driver_cls = frappe.get_attr(path)
			if hasattr(driver_cls, "get_capabilities"):
				return driver_cls.get_capabilities()
			dummy = frappe._dict(carrier=carrier, api_base_url="")
			return driver_cls(dummy).capabilities()

	return {
		"booking": False,
		"rates": False,
		"tracking": False,
		"cancellation": False,
		"redirection": False,
		"comments": False,
		"webhook_registration": False,
		"api": False,
		"credentials": [],
	}


@frappe.whitelist(methods=["POST"])
def register_webhook(account: str) -> str:
	"""Give the carrier this site's webhook address, with the account's secret, and test it."""
	doc, driver = _webhook_account(account)
	secret = doc.get_password("webhook_secret", raise_exception=False)
	if not secret:
		secret = secrets.token_urlsafe(32)
		doc.webhook_secret = secret
		doc.save()
		# Commit before driver.test_webhook so another worker handling the callback sees __Auth.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
	url = _webhook_url(doc, secret)
	try:
		driver.register_webhook(url)
		driver.test_webhook(url)
	except CarrierError as error:
		frappe.throw(str(error), title=_("Webhook Not Registered"))
	doc.db_set("webhook_registered_on", frappe.utils.now_datetime())
	return _("{0} now sends status updates to this site; its test call succeeded.").format(doc.carrier)


@frappe.whitelist(methods=["POST"])
def test_webhook(account: str) -> str:
	"""Ask the carrier to send a test update to the registered address."""
	doc, driver = _webhook_account(account)
	try:
		driver.test_webhook(_webhook_url(doc, doc.get_password("webhook_secret")))
	except CarrierError as error:
		frappe.throw(str(error), title=_("Webhook Test Failed"))
	return _("{0} reached this site; status updates will arrive.").format(doc.carrier)


@frappe.whitelist(methods=["POST"])
def get_webhook_url(account: str) -> str | None:
	"""This site's webhook address for the account, with its secret (managers only)."""
	doc, _driver = _webhook_account(account)
	secret = doc.get_password("webhook_secret", raise_exception=False)
	return _webhook_url(doc, secret) if secret else None


@frappe.whitelist(methods=["POST"])
def test_account_connection(account: str) -> dict:
	"""Verify credentials and connectivity for a saved carrier account."""
	frappe.has_permission("Logistics Carrier Account", "write", doc=account, throw=True)
	try:
		return {"success": True, "message": get_driver(account).test_connection()}
	except (CarrierError, NotImplementedError) as error:
		return {"success": False, "message": str(error) or _("Not supported by this carrier")}


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def pickup_point_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | str | None
):
	"""Return active carrier or internal pickup points valid for a carrier account."""
	frappe.has_permission("Logistics Delivery Point", "read", throw=True)
	if isinstance(filters, str):
		try:
			filters = frappe.parse_json(filters) or {}
		except Exception:
			filters = {}
	carrier = filters.get("carrier") if isinstance(filters, dict) else None
	point = frappe.qb.DocType("Logistics Delivery Point")
	internal_pickup = (point.carrier.isnull() | (point.carrier == "")) & (point.point_type == "Pickup Point")
	carrier_cond = (point.carrier == carrier) | internal_pickup if carrier else internal_pickup
	txt_pattern = f"%{txt or ''}%"

	return (
		frappe.qb.from_(point)
		.select(point.name, point.point_name, point.municipality)
		.where(point.is_active == 1)
		.where(carrier_cond)
		.where(
			point.name.like(txt_pattern)
			| point.point_name.like(txt_pattern)
			| point.municipality.like(txt_pattern)
		)
		.orderby(Case().when(point.point_type == "Pickup Point", 0).else_(1))
		.orderby(point.name)
		.limit(min(max(1, cint(page_len) or 20), 100))
		.offset(max(0, cint(start)))
		.run(as_list=True)
	)
