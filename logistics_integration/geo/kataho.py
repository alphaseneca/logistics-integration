"""Kataho digital address API (https://kataho.app/developer-apis).

Kataho codes only ever come from the API or from records that already hold a
real code; none are generated locally.
"""

import re

import frappe
import requests

from logistics_integration.url_validation import validate_external_url

TIMEOUT = 5
CODE_TO_COORDINATES = "/api/convert/katahocode-to-latlong"
COORDINATES_TO_CODE = "/api/convert/latlong-to-katahocode"


class KatahoError(frappe.ValidationError):
	pass


def _settings():
	return frappe.get_cached_doc("Logistics Integration Settings")


def is_enabled() -> bool:
	settings = _settings()
	return bool(
		settings.enable_kataho
		and settings.kataho_base_url
		and settings.get_password("kataho_api_key", raise_exception=False)
	)


def _sanitize_error(message: str, api_key: str | None) -> str:
	sanitized = re.sub(r"([?&]api_key=)[^&\s'\"]+", r"\1[REDACTED]", message or "")
	if api_key:
		sanitized = sanitized.replace(api_key, "[REDACTED]")
	return sanitized


def _get(path: str, **params) -> dict:
	if not is_enabled():
		raise KatahoError(frappe._("Set up Kataho in Logistics Integration Settings."))
	settings = _settings()
	base_url = validate_external_url(
		settings.kataho_base_url,
		require_https=True,
		block_private=True,
		label="Kataho API URL",
		exc=KatahoError,
	).rstrip("/")
	api_key = settings.get_password("kataho_api_key")
	params["api_key"] = api_key
	try:
		response = requests.get(f"{base_url}{path}", params=params, timeout=TIMEOUT, allow_redirects=False)
		if isinstance(response.status_code, int) and 300 <= response.status_code < 400:
			raise requests.HTTPError("Redirects are not allowed")
		response.raise_for_status()
		data = response.json()
	except (requests.RequestException, ValueError) as error:
		frappe.log_error(title="Kataho API error", message=_sanitize_error(str(error), api_key))
		raise KatahoError(
			frappe._("Kataho API request failed. Please check network connectivity and credentials.")
		) from None
	return data.get("data", data) if isinstance(data, dict) else {}


def code_to_coordinates(code: str) -> tuple[float, float] | None:
	code = (code or "").strip()
	if not code:
		return None
	known = frappe.db.get_value("Logistics Delivery Point", {"kataho_code": code}, ["latitude", "longitude"])
	if known and known[0] and known[1]:
		return float(known[0]), float(known[1])
	data = _get(CODE_TO_COORDINATES, kataho_code=code)
	latitude, longitude = data.get("latitude") or data.get("lat"), data.get("longitude") or data.get("lng")
	return (float(latitude), float(longitude)) if latitude and longitude else None


def coordinates_to_code(latitude: float, longitude: float) -> str | None:
	data = _get(COORDINATES_TO_CODE, latitude=latitude, longitude=longitude)
	return data.get("kataho_code") or data.get("katahoCode")
