"""Nepal's local levels from boundary data: which local level contains a point.

Two sources, both synced into Logistics Local Level:

- Boundaries (Local Levels GeoJSON URL): default OCHA's Common Operational Dataset
  for Nepal, sourced from the Survey Department of Nepal (CC BY-IGO). Its admin
  level 3 gives each local level's polygon, current name, P-code, district and
  province; the dataset also holds national parks and reserves at that level.
- Types (Local Level Types GeoJSON URL): default LocalBoundaries by Open Knowledge
  Nepal (CC BY 4.0), whose features carry the official type (Type_GN: Gaunpalika,
  Nagarpalika, Upamahanagarpalika, Mahanagarpalika).

A boundary's type is that of the typed local level containing the boundary's own
interior point, so spellings never have to match; a boundary inside no typed local
level (a park or reserve) is not a local level and is left out. A file with both
names and types (LocalBoundaries alone) also works as the only source. A point's
local level is the polygon that contains it; nothing is inferred from names.
"""

import io
import json
import zipfile
from urllib.parse import urljoin

import frappe
import requests
from frappe import _
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from logistics_integration.url_validation import validate_external_url

SETTINGS = "Logistics Integration Settings"
TIMEOUT = 300
MAX_REDIRECTS = 5
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
TYPES = {
	"Mahanagarpalika": "Metropolitan City",
	"Upamahanagarpalika": "Sub-Metropolitan City",
	"Nagarpalika": "Municipality",
	"Gaunpalika": "Rural Municipality",
}
# OCHA's archive holds every level; local levels are admin level 3 (not the edge-matched copy).
ADMIN3 = "admin3.geojson"


JOB_ID = "logistics_integration_local_levels"


def queue_sync(force: bool = False):
	"""Load the boundaries in the background: always when forced (a source changed,
	the monthly refresh), otherwise only when none are loaded yet (install, migrate)."""
	if not force and frappe.db.count("Logistics Local Level"):
		return
	if not frappe.db.get_single_value(SETTINGS, "local_levels_url"):
		return
	frappe.enqueue(
		sync_local_levels,
		queue="long",
		timeout=3600,
		job_id=JOB_ID,
		deduplicate=True,
		enqueue_after_commit=True,
	)


def refresh():
	"""Scheduled monthly: the sources are updated a few times a year."""
	queue_sync(force=True)


def sync_local_levels() -> int:
	"""Replace the stored local levels with the boundary data's. Returns the count."""
	settings = frappe.get_single(SETTINGS)
	if not settings.local_levels_url:
		frappe.throw(_("Set the Local Levels GeoJSON URL first."))
	boundaries = _features(settings.local_levels_url)
	typed = _typed(_features(settings.local_level_types_url)) if settings.local_level_types_url else []
	rows = [row for feature in boundaries if (row := _row(feature, typed))]
	if not rows:
		frappe.throw(_("No local levels were found in the boundary data."))
	frappe.db.delete("Logistics Local Level")
	now = frappe.utils.now_datetime()
	fields = ["name", "creation", "modified", "owner", "modified_by", *rows[0]]
	frappe.db.bulk_insert(
		"Logistics Local Level",
		fields,
		[
			(
				frappe.generate_hash(length=10),
				now,
				now,
				frappe.session.user or "Administrator",
				frappe.session.user or "Administrator",
				*row.values(),
			)
			for row in rows
		],
		# Detailed boundaries run to tens of KB each; small batches stay within the
		# database's packet limit.
		chunk_size=50,
	)
	frappe.db.set_single_value(SETTINGS, "local_levels_synced_on", now)
	return len(rows)


def _read_bounded_response(response, limit: int) -> bytes:
	content_length = response.headers.get("Content-Length") if isinstance(response.headers, dict) else None
	if content_length is not None:
		try:
			if int(content_length) > limit:
				raise ValueError("Boundary download exceeds maximum allowed size")
		except (TypeError, ValueError) as exc:
			if "maximum allowed size" in str(exc):
				raise
	chunks = bytearray()
	for chunk in response.iter_content(chunk_size=65536):
		if not chunk:
			continue
		chunks.extend(chunk)
		if len(chunks) > limit:
			raise ValueError("Boundary download exceeds maximum allowed size")
	return bytes(chunks)


def _read_bounded_zip_member(archive: zipfile.ZipFile, member: str, limit: int) -> bytes:
	info = archive.getinfo(member)
	if info.file_size > limit:
		raise ValueError("Boundary archive member exceeds maximum allowed size")
	chunks = bytearray()
	with archive.open(info) as fp:
		while True:
			chunk = fp.read(65536)
			if not chunk:
				break
			chunks.extend(chunk)
			if len(chunks) > limit:
				raise ValueError("Boundary archive member exceeds maximum allowed size")
	return bytes(chunks)


def _features(url: str) -> list[dict]:
	"""Features of a GeoJSON file, or of the admin level 3 file in a zip archive (OCHA)."""
	current_url = validate_external_url(
		url, require_https=True, block_private=True, label=_("Local Level Boundaries URL")
	)
	try:
		# HDX's gateway answers 504 at busy times; its file store is reached only through it.
		session = requests.Session()
		retries = Retry(total=3, backoff_factor=5, status_forcelist=(502, 503, 504), allowed_methods=("GET",))
		session.mount("https://", HTTPAdapter(max_retries=retries))
		headers = {"User-Agent": f"Frappe Logistics Integration ({frappe.utils.get_url()})"}
		content = b""
		for _hop in range(MAX_REDIRECTS + 1):
			with session.get(
				current_url,
				headers=headers,
				timeout=TIMEOUT,
				allow_redirects=False,
				stream=True,
			) as response:
				if isinstance(response.status_code, int) and response.status_code in (
					301,
					302,
					303,
					307,
					308,
				):
					location = response.headers.get("Location")
					if not location:
						raise ValueError("Redirect missing Location header")
					current_url = validate_external_url(
						urljoin(current_url, location),
						require_https=True,
						block_private=True,
						label=_("Local Level Boundaries URL"),
					)
					continue
				response.raise_for_status()
				content = _read_bounded_response(response, MAX_DOWNLOAD_BYTES)
				break
		else:
			raise ValueError("Too many redirects while fetching boundary data")

		if content[:2] == b"PK":
			with zipfile.ZipFile(io.BytesIO(content)) as archive:
				member = next(
					name for name in archive.namelist() if name.endswith(ADMIN3) and "_em" not in name
				)
				content = _read_bounded_zip_member(archive, member, MAX_UNCOMPRESSED_BYTES)
		return json.loads(content).get("features") or []
	except (
		requests.RequestException,
		ValueError,
		AttributeError,
		StopIteration,
		zipfile.BadZipFile,
		frappe.ValidationError,
	):
		frappe.log_error(title=f"Local level boundaries could not be read from {url}")
		frappe.throw(_("The local level boundaries could not be read. See the Error Log for details."))


def _row(feature: dict, typed: list[dict]) -> dict | None:
	properties = feature.get("properties") or {}
	geometry = feature.get("geometry") or {}
	if geometry.get("type") not in ("Polygon", "MultiPolygon"):
		return None
	if properties.get("GaPa_NaPa"):  # LocalBoundaries alone: name and type in one feature
		name, kind = properties["GaPa_NaPa"], TYPES.get(properties.get("Type_GN"))
		district, province, pcode = properties.get("DISTRICT"), None, None
	else:  # OCHA admin level 3
		name, district = properties.get("adm3_name"), properties.get("adm2_name")
		province, pcode = properties.get("adm1_name"), properties.get("adm3_pcode")
		kind = _type_at(typed, properties.get("center_lon"), properties.get("center_lat"))
	if not (name and kind):
		return None
	points = [point for polygon in _polygons(geometry) for ring in polygon for point in ring]
	return {
		"local_level_name": name.strip(),
		"local_level_type": kind,
		"district": (district or "").strip().title(),
		"province": (province or "").strip() or None,
		"pcode": pcode,
		"min_latitude": min(point[1] for point in points),
		"max_latitude": max(point[1] for point in points),
		"min_longitude": min(point[0] for point in points),
		"max_longitude": max(point[0] for point in points),
		"geometry": json.dumps(geometry, separators=(",", ":")),
	}


def _typed(features: list[dict]) -> list[tuple]:
	"""(bounds, type, geometry) of each typed local level."""
	typed = []
	for feature in features:
		kind = TYPES.get((feature.get("properties") or {}).get("Type_GN"))
		geometry = feature.get("geometry") or {}
		if kind and geometry.get("type") in ("Polygon", "MultiPolygon"):
			points = [point for polygon in _polygons(geometry) for ring in polygon for point in ring]
			xs, ys = [point[0] for point in points], [point[1] for point in points]
			typed.append(((min(xs), min(ys), max(xs), max(ys)), kind, geometry))
	return typed


def _type_at(typed: list[tuple], longitude, latitude) -> str | None:
	"""The type of the typed local level containing the point, if exactly one does."""
	if longitude is None or latitude is None:
		return None
	x, y = float(longitude), float(latitude)
	kinds = [
		kind
		for (west, south, east, north), kind, geometry in typed
		if west <= x <= east and south <= y <= north and _contains(geometry, x, y)
	]
	return kinds[0] if len(kinds) == 1 else None


def containing(latitude: float, longitude: float) -> dict | None:
	"""The local level whose boundary contains the point, or None (no data, or outside)."""
	candidates = frappe.get_all(
		"Logistics Local Level",
		filters={
			"min_latitude": ("<=", latitude),
			"max_latitude": (">=", latitude),
			"min_longitude": ("<=", longitude),
			"max_longitude": (">=", longitude),
		},
		fields=["local_level_name", "local_level_type", "district", "geometry"],
	)
	for candidate in candidates:
		if _contains(json.loads(candidate.geometry), longitude, latitude):
			return {
				"local_level": f"{candidate.local_level_name} {candidate.local_level_type}",
				"local_level_type": candidate.local_level_type,
				"short_name": candidate.local_level_name,
				"district": candidate.district,
			}
	return None


def _polygons(geometry: dict) -> list:
	return [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]


def _contains(geometry: dict, x: float, y: float) -> bool:
	"""Inside the outer ring of a polygon and outside its holes (even-odd rule)."""
	return any(
		_in_ring(polygon[0], x, y) and not any(_in_ring(hole, x, y) for hole in polygon[1:])
		for polygon in _polygons(geometry)
	)


def _in_ring(ring: list, x: float, y: float) -> bool:
	inside = False
	previous = ring[-1]
	for point in ring:
		(x1, y1), (x2, y2) = point[:2], previous[:2]
		if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
			inside = not inside
		previous = point
	return inside
