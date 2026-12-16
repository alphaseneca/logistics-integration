"""Province, district, local level and ward of a point, from OpenStreetMap boundaries.

Nepal's administrative boundaries are mapped in OpenStreetMap as
boundary=administrative with admin_level 4 (province), 6 (district), 7 (local
level: metropolitan city, sub-metropolitan city, municipality, rural municipality)
and 9 (ward), per the OSM wiki (WikiProject Nepal). Nominatim returns those
boundaries for a point: the address at the point names its ward boundary
("Kathmandu-03"), district and province, and a reverse lookup at zoom 10 returns
the local level boundary itself, with its official names. The local level is read
from that boundary, never from Nominatim's address keys: those name it "city" for
some local levels and "municipality" for others, and "town" is only the nearest
place marker, which can lie in another local level.
"""

import re
from difflib import SequenceMatcher

import frappe

from logistics_integration.geo import local_levels, nominatim

CACHE_DAYS = 90
LOCAL_LEVEL = "7"
# The four kinds of local level (Local Government Operation Act), as their official
# Nepali names end. Longer endings first: उपमहानगरपालिका also ends in महानगरपालिका.
LOCAL_LEVEL_TYPES = (
	("उपमहानगरपालिका", "Sub-Metropolitan City"),
	("महानगरपालिका", "Metropolitan City"),
	("गाउँपालिका", "Rural Municipality"),
	("नगरपालिका", "Municipality"),
)
# The same, from OSM's name:suffix and name:suffix:en tags on boundaries without a
# Nepali name (Kushma: name:suffix=Nagarpalika, name:suffix:en=Urban Municipality).
SUFFIX_TYPES = {
	"upamahanagarpalika": "Sub-Metropolitan City",
	"mahanagarpalika": "Metropolitan City",
	"gaunpalika": "Rural Municipality",
	"nagarpalika": "Municipality",
	"sub-metropolitan city": "Sub-Metropolitan City",
	"metropolitan city": "Metropolitan City",
	"rural municipality": "Rural Municipality",
	"urban municipality": "Municipality",
	"municipality": "Municipality",
}


def area_of(address: dict, latitude: float, longitude: float) -> dict:
	"""{"province", "district", "local_level", "local_level_type", "short_name", "ward"}.

	The local level, its type and district come from the boundary that contains the
	point (local_levels.py). OpenStreetMap gives the province and the ward; its ward
	is kept only when it belongs to that local level. Without synced boundaries the
	local level is read from OpenStreetMap's boundaries instead.
	`address` is Nominatim's address at the point (see nominatim.lookup).
	"""
	area = {
		"province": address.get("state"),
		"district": address.get("county") or address.get("state_district"),
	}
	short_name, ward = _ward(address.get("city_district"))
	official = local_levels.containing(latitude, longitude)
	if official:
		area.update(official)
		area["ward"] = ward if short_name and same_name(short_name, official["short_name"]) else None
		return {key: value for key, value in area.items() if value}
	local_level = _local_level(area["district"], short_name, latitude, longitude)
	area.update(local_level)
	area["ward"] = ward
	area["short_name"] = short_name or local_level.get("short_name")
	return {key: value for key, value in area.items() if value}


def same_name(first: str, second: str) -> bool:
	"""The same place under two romanisations ("Tilottama", "Tillotama") or a longer
	official name ("Pokhara", "Pokhara Lekhnath"); "Rapti" is not "Raptisonari"."""
	words = [name.lower().split() for name in (first, second)]
	shorter, longer = sorted(words, key=len)
	if shorter and longer[: len(shorter)] == shorter:
		return True
	plain = [re.sub(r"[^a-z]", "", name.lower()) for name in (first, second)]
	return plain[0] == plain[1] or SequenceMatcher(None, *plain).ratio() >= 0.8


def _ward(name: str | None) -> tuple[str | None, str | None]:
	"""Ward boundaries are named after their local level: "Kathmandu-03" -> ("Kathmandu", "3")."""
	base, dash, number = (name or "").rpartition("-")
	if not dash or not number.strip().isdigit():
		return None, None
	return base.strip(), str(int(number))


def _local_level(district, short_name, latitude, longitude) -> dict:
	key = f"logistics_integration:local_level:{district}:{short_name}"
	cached = frappe.cache.get_value(key) if short_name else None
	if cached is not None:
		return cached
	boundary = nominatim.boundary_at(latitude, longitude, zoom=10)
	if not _is_local_level(boundary) and short_name:
		# Where a city's place marker outranks its boundary (Bharatpur, Butwal), reverse
		# lookup never returns the boundary; it is found by name and checked to contain
		# the point.
		boundary = _find_local_level(short_name, district, latitude, longitude)
	if not _is_local_level(boundary):
		return {}
	names = boundary.get("namedetails") or {}
	name = names.get("name:en") or boundary.get("name") or names.get("name")
	kind = local_level_type(names.get("name:ne") or names.get("name") or "") or suffix_type(
		boundary.get("extratags") or {}
	)
	local_level = {
		"local_level": name if not kind or name.endswith(kind.split()[-1]) else f"{name} {kind}",
		"local_level_type": kind,
		"short_name": short_name or _strip_kind(name, kind),
	}
	if short_name:
		frappe.cache.set_value(key, local_level, expires_in_sec=CACHE_DAYS * 24 * 3600)
	return local_level


def _is_local_level(place: dict | None) -> bool:
	return bool(place) and (place.get("extratags") or {}).get("admin_level") == LOCAL_LEVEL


def _find_local_level(short_name, district, latitude, longitude) -> dict:
	query = ", ".join(part for part in (short_name, district) if part)
	for place in nominatim.search_boundaries(query):
		if _is_local_level(place) and _contains(place.get("boundingbox"), latitude, longitude):
			return place
	return {}


def _contains(box, latitude, longitude) -> bool:
	"""Nominatim's boundingbox: [min latitude, max latitude, min longitude, max longitude]."""
	try:
		south, north, west, east = (float(value) for value in box)
	except TypeError, ValueError:
		return False
	return south <= latitude <= north and west <= longitude <= east


def suffix_type(tags: dict) -> str | None:
	for tag in ("name:suffix", "name:suffix:en"):
		kind = SUFFIX_TYPES.get((tags.get(tag) or "").strip().lower())
		if kind:
			return kind
	return None


def _strip_kind(name: str, kind: str | None) -> str:
	if kind and name.endswith(kind):
		return name[: -len(kind)].strip()
	return name


def local_level_type(nepali_name: str) -> str | None:
	for ending, kind in LOCAL_LEVEL_TYPES:
		if nepali_name.strip().endswith(ending):
			return kind
	return None
