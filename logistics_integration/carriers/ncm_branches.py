"""Delivery Points from a carrier's own branch list."""

import frappe
from frappe import _

from logistics_integration.carriers import get_driver


def _coordinates(geocode):
	try:
		latitude, longitude = (float(part) for part in str(geocode).split(","))
		return latitude, longitude
	except TypeError, ValueError:
		return None, None


def _local_level_for_branch(name: str, district: str | None) -> tuple[float | None, float | None, str | None]:
	"""Look up local-level coordinates and municipality from local boundaries."""
	if not district:
		return None, None, None
	local_level = frappe.db.get_value(
		"Logistics Local Level",
		{"district": ("like", f"%{district}%"), "local_level_name": ("like", f"%{name}%")},
		[
			"min_latitude",
			"max_latitude",
			"min_longitude",
			"max_longitude",
			"local_level_name",
			"local_level_type",
		],
		as_dict=True,
	)
	if (
		local_level
		and local_level.min_latitude is not None
		and local_level.max_latitude is not None
		and local_level.min_longitude is not None
		and local_level.max_longitude is not None
	):
		lat = (local_level.min_latitude + local_level.max_latitude) / 2
		lon = (local_level.min_longitude + local_level.max_longitude) / 2
		municipality = (
			f"{local_level.local_level_name} {local_level.local_level_type}"
			if local_level.local_level_type
			else local_level.local_level_name
		)
		return lat, lon, municipality
	return None, None, None


def _geocode_branch(
	name: str, district: str | None, province: str | None
) -> tuple[float | None, float | None, str | None]:
	"""Attempt to enrich branch coordinates and municipality when NCM returns no geocode."""
	lat, lon, municipality = _local_level_for_branch(name, district)
	if lat and lon:
		return lat, lon, municipality

	try:
		from logistics_integration.geo import photon

		query = f"{name}, {district}" if district else name
		places = photon.suggest(query, country_code="NP", limit=1)
		if places:
			p = places[0]
			return p.get("latitude"), p.get("longitude"), None
	except Exception as error:
		frappe.log_error(title=f"Branch geocode enrichment failed for {name}", message=str(error))

	return None, None, None


def geocode_missing_branches(point_names: list[str] | None = None) -> int:
	"""Background job to enrich NCM branches lacking coordinates via Photon + boundaries."""
	from logistics_integration.geo.local_levels import containing

	filters = {"carrier": ("in", _ncm_carriers() or [""]), "latitude": 0, "longitude": 0}
	if point_names:
		filters["name"] = ("in", point_names)
	points = frappe.get_all(
		"Logistics Delivery Point",
		filters=filters,
		fields=["name", "point_name", "district", "province", "municipality"],
	)
	updated = 0
	for row in points:
		lat, lon, muni = _geocode_branch(row.point_name, row.district, row.province)
		if not (lat and lon):
			continue
		if not muni:
			loc = containing(lat, lon)
			muni = loc.get("local_level") if loc else None
		updates = {"latitude": lat, "longitude": lon}
		if muni and not row.municipality:
			updates["municipality"] = muni
		frappe.db.set_value("Logistics Delivery Point", row.name, updates, update_modified=False)
		updated += 1
	return updated


@frappe.whitelist(methods=["POST"])
def sync_ncm_branches(account: str | None = None) -> int:
	"""Create or update a Delivery Point for every branch NCM reports. Returns the count."""
	frappe.has_permission("Logistics Delivery Point", "create", throw=True)
	ncm_carriers = _ncm_carriers()
	account = account or frappe.db.get_value(
		"Logistics Carrier Account", {"carrier": ("in", ncm_carriers), "is_default": 1}
	)
	if not account:
		frappe.throw(_("Create a Nepal Can Move carrier account first."))
	driver = get_driver(account)
	branches = driver.list_branches()
	missing_coords = []
	for branch in branches:
		point_id, needs_geocode = _upsert(branch, driver.carrier)
		if needs_geocode and point_id:
			missing_coords.append(point_id)
	if missing_coords:
		frappe.enqueue(
			geocode_missing_branches,
			point_names=missing_coords,
			queue="long",
			job_id="logistics_integration_geocode_branches",
			deduplicate=True,
			enqueue_after_commit=True,
		)
	return len(branches)


@frappe.whitelist(methods=["POST"])
def enrich_delivery_points() -> int:
	"""Auto-enrich delivery points missing municipality using GeoJSON local level boundaries."""
	frappe.has_permission("Logistics Delivery Point", "write", throw=True)
	from logistics_integration.geo.local_levels import containing

	points = frappe.get_all(
		"Logistics Delivery Point",
		filters={"latitude": ("!=", 0), "longitude": ("!=", 0), "municipality": ("in", [None, ""])},
		fields=["name", "latitude", "longitude", "point_name", "district"],
	)

	count = 0
	for p in points:
		loc = containing(p.latitude, p.longitude)
		if loc and loc.get("local_level"):
			frappe.db.set_value(
				"Logistics Delivery Point", p.name, "municipality", loc["local_level"], update_modified=False
			)
			count += 1

	return count


def _ncm_carriers():
	return frappe.get_all("Logistics Carrier", filters={"driver": "ncm"}, pluck="name")


def _upsert(branch, carrier) -> tuple[str | None, bool]:
	clean_name = (branch.get("name") or "").strip().title()
	if not clean_name:
		return None, False

	point_id = f"NCM-{clean_name}"

	if frappe.db.exists("Logistics Delivery Point", point_id):
		point = frappe.get_doc("Logistics Delivery Point", point_id)
	else:
		point = frappe.new_doc("Logistics Delivery Point")
		point.name = point_id

	latitude, longitude = _coordinates(branch.get("geocode"))
	district = (branch.get("district_name") or "").title() or point.district
	province = (branch.get("province_name") or "").title() or point.province
	municipality = point.municipality

	# Auto-lookup municipality from GeoJSON local levels using coordinates
	if latitude and longitude and (latitude != 0 or longitude != 0):
		from logistics_integration.geo.local_levels import containing

		loc = containing(latitude, longitude)
		if loc:
			municipality = loc.get("local_level")
			if not district:
				district = loc.get("district")

	# Fast local-only fallback when coordinates or municipality are still missing; slow HTTP geocoding is queued.
	if not latitude or not longitude or (latitude == 0 and longitude == 0) or not municipality:
		geo_lat, geo_lon, muni = _local_level_for_branch(clean_name, district)
		latitude = latitude or geo_lat or point.latitude or 0.0
		longitude = longitude or geo_lon or point.longitude or 0.0
		municipality = municipality or muni or point.municipality
		if not municipality and latitude and longitude:
			from logistics_integration.geo.local_levels import containing

			loc = containing(latitude, longitude)
			if loc:
				municipality = loc.get("local_level")
				if not district:
					district = loc.get("district")

	branch_code = branch.get("code") or branch.get("id") or branch.get("name")

	point.update(
		{
			"point_name": clean_name,
			"point_type": "Branch / Station",
			"carrier": carrier,
			"carrier_location_code": branch_code,
			"carrier_location_name": branch.get("name"),
			"is_active": 1,
			"province": province,
			"district": district,
			"municipality": municipality or point.municipality,
			"area": branch.get("address") or point.area,
			"contact_phone": branch.get("phone") or point.contact_phone,
			"latitude": latitude,
			"longitude": longitude,
		}
	)
	point.flags.ignore_permissions = True
	point.save()
	needs_geocode = not (latitude and longitude and (latitude != 0 or longitude != 0))
	return point.name, needs_geocode
