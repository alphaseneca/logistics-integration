"""Locating addresses (map point or Kataho code) and matching them to carrier hubs."""

import math

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from logistics_integration.geo import admin_areas, kataho, nominatim, photon, plus_codes
from logistics_integration.geo.delivery_points import nearest_delivery_point


def _require_location_access():
	if frappe.session.user == "Guest":
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if frappe.db.get_value("User", frappe.session.user, "user_type") != "System User":
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not (
		frappe.has_permission("Address", "read")
		or frappe.has_permission("Address", "create")
		or frappe.has_permission("Logistics Delivery Point", "read")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _valid_coordinates(latitude, longitude) -> tuple[float, float]:
	try:
		lat, lon = float(latitude), float(longitude)
	except TypeError, ValueError:
		frappe.throw(_("Enter valid latitude and longitude coordinates."))
	if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
		frappe.throw(_("Enter valid latitude and longitude coordinates."))
	return lat, lon


def _company_country_code() -> str | None:
	company = frappe.defaults.get_user_default("company") or frappe.db.get_single_value(
		"Global Defaults", "default_company"
	)
	country = company and frappe.get_cached_value("Company", company, "country")
	return country and frappe.get_cached_value("Country", country, "code")


def describe(
	latitude: float,
	longitude: float,
	kataho_code: str | None = None,
	place_name: str | None = None,
	district: str | None = None,
	municipality: str | None = None,
	province: str | None = None,
) -> dict:
	"""Coordinates, Kataho code and the resolved hub for a location."""
	latitude, longitude = float(latitude), float(longitude)
	if not kataho_code and kataho.is_enabled():
		try:
			kataho_code = kataho.coordinates_to_code(latitude, longitude)
		except kataho.KatahoError:
			frappe.log_error(title="Kataho lookup failed")
	result = {"latitude": latitude, "longitude": longitude, "kataho_code": kataho_code}
	point = nearest_delivery_point(
		latitude=latitude,
		longitude=longitude,
		place_name=place_name,
		district=district,
		municipality=municipality,
		province=province,
	)
	if point:
		result.update(
			delivery_point=point.name,
			municipality=point.municipality,
			district=point.district,
			province=point.province,
		)
	return result


def with_address(location: dict, place_name: str | None = None) -> dict:
	"""A Nepali address for the point: "tole, local level-ward", district, province."""
	latitude, longitude = location["latitude"], location["longitude"]
	try:
		address = nominatim.lookup(latitude, longitude)
		area = admin_areas.area_of(address, latitude, longitude) if address else {}
	except nominatim.NominatimError:
		frappe.log_error(title="OpenStreetMap address lookup failed")
		address, area = {}, {}
	ward = area.get("ward")
	local_ward = f"{area['short_name']}-{ward}" if ward and area.get("short_name") else area.get("short_name")
	result = {
		# One line, as Nepali addresses are written: "Birendranagar, Rapti-7".
		"address_line1": ", ".join(
			part for part in (place_name or nominatim.tole(address), local_ward) if part
		)
		or None,
		"municipality": area.get("local_level"),
		"local_level_type": area.get("local_level_type"),
		"ward": ward,
		"district": area.get("district"),
		"province": area.get("province"),
		"postcode": address.get("postcode"),
		"plus_code": plus_codes.encode(latitude, longitude),
	}
	point = nearest_delivery_point(
		latitude=latitude,
		longitude=longitude,
		place_name=place_name or nominatim.tole(address),
		address_line1=result.get("address_line1"),
		municipality=area.get("local_level"),
		district=area.get("district"),
		province=area.get("province"),
	)
	if point:
		result.update(
			delivery_point=point.name,
			district=result.get("district") or point.district,
			province=result.get("province") or point.province,
		)
	return location | {key: value for key, value in result.items() if value}


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60, methods="POST", user_based=True)
def locate(
	kataho_code: str | None = None,
	latitude: float | None = None,
	longitude: float | None = None,
	place_name: str | None = None,
	plus_code: str | None = None,
	near_latitude: float | None = None,
	near_longitude: float | None = None,
) -> dict:
	"""Resolve a Kataho code, a plus code, a clicked map position or a chosen search result."""
	_require_location_access()
	if plus_code:
		settings = frappe.get_cached_doc("Logistics Integration Settings")
		ref_lat = near_latitude if near_latitude is not None else settings.default_map_lat
		ref_lng = near_longitude if near_longitude is not None else settings.default_map_lng
		ref_lat, ref_lng = _valid_coordinates(ref_lat, ref_lng)
		coordinates = plus_codes.decode(plus_code, ref_lat, ref_lng)
		if not coordinates:
			frappe.throw(_("{0} is not a plus code").format(plus_code))
		return with_address(describe(*coordinates))
	if kataho_code:
		coordinates = kataho.code_to_coordinates(kataho_code)
		if not coordinates:
			frappe.throw(_("Kataho code {0} could not be resolved").format(kataho_code))
		return with_address(describe(*coordinates, kataho_code=kataho_code.strip()))
	if latitude is None or longitude is None:
		frappe.throw(_("Enter a Kataho code or coordinates."))
	lat, lon = _valid_coordinates(latitude, longitude)
	clean_place = (place_name or "").strip()[:140] or None
	return with_address(describe(lat, lon, place_name=clean_place), place_name=clean_place)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=120, seconds=60, methods="POST", user_based=True)
def search_places(query: str) -> list[dict]:
	"""Lightweight place suggestions while typing; hub/Kataho lookup runs on selection."""
	_require_location_access()
	query = (query or "").strip()
	if len(query) < 3:
		return []
	try:
		places = photon.suggest(query[:200], country_code=_company_country_code())
	except photon.PhotonError:
		frappe.log_error(title="Place search failed")
		frappe.throw(_("Place search is not available right now. Click the map instead."))
	return [{key: value for key, value in place.items() if value} for place in places]


@frappe.whitelist(methods=["POST"])
def create_customer_address(customer: str, location: str | dict, address_line1: str | None = None) -> str:
	"""Add a shipping address to a customer from a resolved location."""
	frappe.has_permission("Address", "create", throw=True)
	frappe.has_permission("Customer", "read", doc=customer, throw=True)
	location = frappe.parse_json(location)
	if not isinstance(location, dict):
		frappe.throw(_("Invalid location data."))
	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": frappe.db.get_value("Customer", customer, "customer_name"),
			"address_type": "Shipping",
			"address_line1": address_line1
			or location.get("address_line1")
			or location.get("kataho_code")
			or location.get("municipality"),
			"city": location.get("municipality") or location.get("district"),
			"county": location.get("district"),
			"state": location.get("province"),
			"pincode": location.get("postcode"),
			"country": "Nepal",
			"is_shipping_address": 1,
			"kataho_code": location.get("kataho_code"),
			"logistics_latitude": location.get("latitude"),
			"logistics_longitude": location.get("longitude"),
			"logistics_delivery_point": location.get("delivery_point"),
			"logistics_plus_code": location.get("plus_code"),
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	address.insert()
	return address.name


def apply_picked_location(doc, method=None):
	"""Customer on_update: copy a picked location onto ERPNext's new primary address."""
	location = doc.flags.is_new_doc and doc.get("logistics_location")
	if not location or not doc.customer_primary_address:
		return
	location = frappe.parse_json(location)
	if not isinstance(location, dict):
		return
	address = frappe.get_doc("Address", doc.customer_primary_address)
	address.update(
		{
			"county": address.county or location.get("district"),
			"kataho_code": location.get("kataho_code"),
			"logistics_latitude": location.get("latitude"),
			"logistics_longitude": location.get("longitude"),
			"logistics_delivery_point": location.get("delivery_point"),
			"logistics_plus_code": location.get("plus_code"),
		}
	)
	address.save()


__all__ = [
	"apply_picked_location",
	"create_customer_address",
	"describe",
	"locate",
	"nearest_delivery_point",
	"search_places",
	"with_address",
]
