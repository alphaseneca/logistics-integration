"""Reverse geocoding from OpenStreetMap's Nominatim: the address and boundaries at a point.

Built from the Nominatim API reference (nominatim.org, "Reverse") and the OSM
Foundation's usage policy for the public server: lookups only for a point a user
chose, never in bulk or on a schedule, at most one request per second, an
identifying User-Agent, and cached results. Typed search uses Photon
(geo/photon.py), since Nominatim's policy does not allow autocomplete. The server
URL is a setting; leave it empty to turn lookups off.
"""

import time

import frappe
import requests

from logistics_integration.url_validation import validate_external_url

DEFAULT_URL = "https://nominatim.openstreetmap.org"
TIMEOUT = 10
CACHE_DAYS = 30


class NominatimError(Exception):
	pass


def base_url() -> str:
	return (
		frappe.db.get_single_value("Logistics Integration Settings", "reverse_geocoding_url") or ""
	).rstrip("/")


def lookup(latitude: float, longitude: float) -> dict:
	"""Nominatim's address at a point (building level), or {}; cached per point."""
	url = base_url()
	if not url:
		return {}
	key = f"logistics_integration:nominatim:{round(latitude, 5)}:{round(longitude, 5)}:{frappe.local.lang}"
	cached = frappe.cache.get_value(key)
	if cached is not None:
		return cached
	data = _get(url, "reverse", {"lat": latitude, "lon": longitude, "zoom": 18, "addressdetails": 1})
	address = (data.get("address") or {}) if isinstance(data, dict) and not data.get("error") else {}
	frappe.cache.set_value(key, address, expires_in_sec=CACHE_DAYS * 24 * 3600)
	return address


def boundary_at(latitude: float, longitude: float, zoom: int) -> dict:
	"""The object Nominatim returns at a zoom level, with its names and tags (10: local level)."""
	url = base_url()
	if not url:
		return {}
	params = {"lat": latitude, "lon": longitude, "zoom": zoom, "namedetails": 1, "extratags": 1}
	data = _get(url, "reverse", params)
	return data if isinstance(data, dict) and not data.get("error") else {}


def search_boundaries(query: str, country_code: str = "np") -> list[dict]:
	"""Places matching a name ("Bharatpur, Chitwan"), with names and tags; for a single
	lookup of a local level whose reverse answer was its place marker, not its boundary."""
	url = base_url()
	if not url:
		return []
	params = {"q": query, "countrycodes": country_code, "namedetails": 1, "extratags": 1, "limit": 5}
	data = _get(url, "search", params)
	return data if isinstance(data, list) else []


def tole(address: dict) -> str | None:
	"""The locality at a point: neighbourhood, hamlet, quarter or suburb."""
	return (
		address.get("neighbourhood")
		or address.get("hamlet")
		or address.get("quarter")
		or address.get("suburb")
		or address.get("isolated_dwelling")
	)


def _get(url, endpoint, params):
	url = validate_external_url(
		url, block_private=True, label="Address Lookup URL", exc=NominatimError
	).rstrip("/")
	_wait_for_turn()
	try:
		response = requests.get(
			f"{url}/{endpoint}",
			params={**params, "format": "jsonv2", "accept-language": frappe.local.lang or "en"},
			# The usage policy requires an identifying User-Agent, not a library default.
			headers={"User-Agent": f"Frappe Logistics Integration ({frappe.utils.get_url()})"},
			timeout=TIMEOUT,
			allow_redirects=False,
		)
		if isinstance(response.status_code, int) and 300 <= response.status_code < 400:
			raise NominatimError("Redirects are not allowed")
		response.raise_for_status()
		return response.json()
	except (requests.RequestException, ValueError) as error:
		raise NominatimError(str(error)) from error


def _wait_for_turn():
	"""At most one request per second from this site, as the usage policy requires."""
	key = "logistics_integration:nominatim:last_request"
	lock_key = "logistics_integration:nominatim:lock"
	with frappe.cache.lock(lock_key, timeout=15):
		last = frappe.cache.get_value(key)
		if last:
			wait = 1.05 - (time.time() - float(last))
			if wait > 0:
				time.sleep(wait)
		frappe.cache.set_value(key, time.time(), expires_in_sec=60)
