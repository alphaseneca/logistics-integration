"""Search-as-you-type place suggestions from Photon (komoot), over OpenStreetMap data.

Built from Photon's API documentation (github.com/komoot/photon, docs/api-v1.md).
The public server at photon.komoot.io offers typeahead for fair use ("extensive
usage will be throttled"): the desk waits for a pause in typing before asking,
results are cached here, and requests identify the application. The server URL
is a setting, so a self-hosted Photon can take over; empty turns search off.
"""

import frappe
import requests

from logistics_integration.url_validation import validate_external_url

DEFAULT_URL = "https://photon.komoot.io"
TIMEOUT = 8
CACHE_DAYS = 30
# Photon translates names into these languages; otherwise it returns local names.
LANGUAGES = ("en", "de", "fr")
# Named places first, then roads and stops, then everything else (shops, banks,
# landmarks), which stays in the list: in Nepal a landmark is often the address.
TAG_ORDER = ("place", "boundary", "highway")


class PhotonError(Exception):
	pass


def base_url() -> str:
	return (frappe.db.get_single_value("Logistics Integration Settings", "place_search_url") or "").rstrip(
		"/"
	)


def suggest(query: str, country_code: str | None = None, limit: int = 6) -> list[dict]:
	"""Places whose name matches what has been typed so far."""
	url = base_url()
	if not url:
		return []
	lang = frappe.local.lang if frappe.local.lang in LANGUAGES else None
	key = f"logistics_integration:photon:{country_code}:{lang}:{limit}:{query.lower()}"
	cached = frappe.cache.get_value(key)
	if cached is not None:
		return cached
	params = {"q": query, "limit": limit}
	if country_code:
		params["countrycode"] = country_code.upper()
	if lang:
		params["lang"] = lang
	places = [place for feature in _get(url, params).get("features") or [] if (place := _place(feature))]
	places.sort(
		key=lambda place: TAG_ORDER.index(place["kind"]) if place["kind"] in TAG_ORDER else len(TAG_ORDER)
	)
	frappe.cache.set_value(key, places, expires_in_sec=CACHE_DAYS * 24 * 3600)
	return places


def _get(url, params) -> dict:
	url = validate_external_url(url, block_private=True, label="Place Search URL", exc=PhotonError).rstrip(
		"/"
	)
	try:
		response = requests.get(
			f"{url}/api",
			params=params,
			headers={"User-Agent": f"Frappe Logistics Integration ({frappe.utils.get_url()})"},
			timeout=TIMEOUT,
			allow_redirects=False,
		)
		if isinstance(response.status_code, int) and 300 <= response.status_code < 400:
			raise PhotonError("Redirects are not allowed")
		response.raise_for_status()
		data = response.json()
	except (requests.RequestException, ValueError) as error:
		raise PhotonError(str(error)) from error
	return data if isinstance(data, dict) else {}


def _place(feature: dict) -> dict | None:
	"""A suggestion: its point, its name, and a label with district and province.

	The address itself is resolved when a suggestion is chosen (locations.locate),
	from the boundaries containing its point; Photon's "city" is the nearest town
	marker and can lie in another local level, so it is not used.
	"""
	coordinates = (feature.get("geometry") or {}).get("coordinates") or []
	if len(coordinates) != 2:
		return None
	p = feature.get("properties") or {}
	name = p.get("name") or p.get("street")
	parts = [name, p.get("county"), p.get("state")]
	return {
		"longitude": float(coordinates[0]),
		"latitude": float(coordinates[1]),
		"name": name,
		"district": p.get("county"),
		"state": p.get("state"),
		"label": ", ".join(part for i, part in enumerate(parts) if part and part not in parts[:i]),
		"kind": p.get("osm_key"),
	}
