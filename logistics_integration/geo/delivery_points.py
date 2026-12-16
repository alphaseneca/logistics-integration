"""The delivery point of an address, among the points of the courier that is set up."""

import frappe

MUNICIPALITY_SUFFIXES = (
	"Metropolitan City",
	"Sub-Metropolitan City",
	"Rural Municipality",
	"Municipality",
	"Mahanagarpalika",
	"Upamahanagarpalika",
	"Nagarpalika",
	"Gaunpalika",
)


def _extract_search_tokens(place_name: str | None, address_line1: str | None) -> list[str]:
	tokens = []
	for text in (place_name, address_line1):
		if not text:
			continue
		parts = [p.strip().title() for p in text.replace("-", " ").replace("/", " ").split(",") if p.strip()]
		for part in parts:
			cleaned = " ".join(w for w in part.split() if not w.isdigit())
			if cleaned and len(cleaned) >= 3 and cleaned not in tokens:
				tokens.append(cleaned)
			if part not in tokens:
				tokens.append(part)
	return tokens


def _strip_municipality_suffix(municipality: str) -> str:
	clean = municipality.strip()
	for suffix in MUNICIPALITY_SUFFIXES:
		if clean.lower().endswith(suffix.lower()):
			return clean[: -len(suffix)].strip()
	return clean


def delivery_carrier() -> str | None:
	"""The courier of the default Carrier Account in Logistics Integration Settings."""
	account = frappe.db.get_single_value("Logistics Integration Settings", "default_carrier_account")
	return account and frappe.db.get_value("Logistics Carrier Account", account, "carrier")


def delivery_points(carrier: str | None = None) -> list[str]:
	"""Active delivery points of the courier, by default the one that is set up."""
	carrier = carrier or delivery_carrier()
	if not carrier:
		return []
	return frappe.get_all(
		"Logistics Delivery Point", filters={"carrier": carrier, "is_active": 1}, pluck="name"
	)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def delivery_point_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | str | None
):
	"""The Address's Delivery Point: active points of the courier that is set up."""
	frappe.has_permission("Logistics Delivery Point", "read", throw=True)
	return frappe.get_list(
		"Logistics Delivery Point",
		filters={"name": ("in", delivery_points() or [""])},
		or_filters={
			"name": ("like", f"%{txt}%"),
			"point_name": ("like", f"%{txt}%"),
			"municipality": ("like", f"%{txt}%"),
		},
		fields=["name", "point_name", "municipality"],
		start=start,
		limit=page_len,
		as_list=True,
	)


def _point_query(point_dt, candidates: list[str]):
	return (
		frappe.qb.from_(point_dt)
		.select(point_dt.name, point_dt.municipality, point_dt.district, point_dt.province)
		.where(point_dt.is_active == 1)
		.where(point_dt.name.isin(candidates))
	)


def _valid_coords(latitude, longitude) -> tuple[float, float] | None:
	if not (latitude and longitude):
		return None
	lat, lon = float(latitude), float(longitude)
	return (lat, lon) if (lat != 0 or lon != 0) else None


def _run_with_optional_proximity(query, point_dt, coords: tuple[float, float] | None):
	if coords:
		lat, lon = coords
		prox_q = (
			query.where(point_dt.latitude.isnotnull())
			.where(point_dt.latitude != 0)
			.orderby((point_dt.latitude - lat) ** 2 + (point_dt.longitude - lon) ** 2)
		)
		rows = prox_q.limit(1).run(as_dict=True)
		if rows:
			return frappe._dict(rows[0])
	rows = query.limit(1).run(as_dict=True)
	return frappe._dict(rows[0]) if rows else None


def nearest_delivery_point(
	latitude: float | None = None,
	longitude: float | None = None,
	place_name: str | None = None,
	address_line1: str | None = None,
	municipality: str | None = None,
	district: str | None = None,
	province: str | None = None,
	carrier: str | None = None,
) -> dict | None:
	"""The courier's delivery point nearest to the address, by default for the courier set up.

	Priority:
	1. Direct name / place token match.
	2. Municipality match within the same local level.
	3. Coordinate proximity match (prioritizing same district).
	4. District fallback.
	"""
	candidates = delivery_points(carrier)
	if not candidates:
		return None

	point_dt = frappe.qb.DocType("Logistics Delivery Point")
	district_clean = district.strip().title() if district else None
	coords = _valid_coords(latitude, longitude)

	# 1. Direct Name / Place Match (handles hubs even with 0 coords)
	for token in _extract_search_tokens(place_name, address_line1):
		q = _point_query(point_dt, candidates).where(
			(point_dt.name.like(f"%{token}%")) | (point_dt.point_name.like(f"%{token}%"))
		)
		if district_clean:
			q = q.where(point_dt.district.like(f"%{district_clean}%"))
		if rows := q.limit(1).run(as_dict=True):
			return frappe._dict(rows[0])

	# 2. Municipality Match
	if municipality:
		clean_muni = _strip_municipality_suffix(municipality)
		if len(clean_muni) >= 3:
			base_muni_q = _point_query(point_dt, candidates).where(
				(point_dt.municipality.like(f"%{clean_muni}%"))
				| (point_dt.name.like(f"%{clean_muni}%"))
				| (point_dt.point_name.like(f"%{clean_muni}%"))
			)
			if district_clean:
				dist_q = base_muni_q.where(point_dt.district.like(f"%{district_clean}%"))
				if match := _run_with_optional_proximity(dist_q, point_dt, coords):
					return match
			if match := _run_with_optional_proximity(base_muni_q, point_dt, coords):
				return match

	# 3. Coordinate Proximity Match (prioritize within district if provided)
	if coords:
		lat, lon = coords
		distance = (point_dt.latitude - lat) ** 2 + (point_dt.longitude - lon) ** 2
		if district_clean:
			rows = (
				_point_query(point_dt, candidates)
				.where(point_dt.district.like(f"%{district_clean}%"))
				.where(point_dt.latitude.isnotnull())
				.where(point_dt.latitude != 0)
				.orderby(distance)
				.limit(1)
				.run(as_dict=True)
			)
			if rows:
				return frappe._dict(rows[0])

		rows = (
			_point_query(point_dt, candidates)
			.where(point_dt.latitude.isnotnull())
			.where(point_dt.latitude != 0)
			.orderby(distance)
			.limit(1)
			.run(as_dict=True)
		)
		if rows:
			return frappe._dict(rows[0])

	# 4. District Fallback
	if district_clean:
		rows = (
			_point_query(point_dt, candidates)
			.where(point_dt.district.like(f"%{district_clean}%"))
			.limit(1)
			.run(as_dict=True)
		)
		if rows:
			return frappe._dict(rows[0])

	return None
