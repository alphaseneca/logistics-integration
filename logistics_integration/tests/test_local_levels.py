"""Local levels from boundary data and geo lookup basics."""

import io
import json
import zipfile
from unittest.mock import MagicMock, patch

import frappe

from logistics_integration.geo import admin_areas, local_levels, locations
from logistics_integration.tests.utils import LogisticsTestCase

BOUNDARY_GET = "logistics_integration.geo.local_levels.requests.Session.get"
MAP_GET = "logistics_integration.geo.nominatim.requests.get"
POINT = (27.6059111, 84.6137175)


def square(west, south, east, north):
	return [[[west, south], [east, south], [east, north], [west, north], [west, south]]]


BOUNDARIES = {
	"type": "FeatureCollection",
	"features": [
		{
			"properties": {
				"GaPa_NaPa": "Rapti",
				"Type_GN": "Nagarpalika",
				"DISTRICT": "CHITAWAN",
				"STATE_CODE": 3,
			},
			"geometry": {"type": "Polygon", "coordinates": square(84.5, 27.5, 84.7, 27.7)},
		},
		{
			"properties": {"GaPa_NaPa": "Ichchhakamana", "Type_GN": "Gaunpalika", "DISTRICT": "CHITAWAN"},
			"geometry": {
				"type": "MultiPolygon",
				"coordinates": [[*square(84.7, 27.5, 84.9, 27.7), square(84.75, 27.55, 84.8, 27.6)[0]]],
			},
		},
		{
			"properties": {
				"GaPa_NaPa": "Chitwan National Park",
				"Type_GN": "National Park",
				"DISTRICT": "CHITAWAN",
			},
			"geometry": {"type": "Polygon", "coordinates": square(84.0, 27.3, 84.5, 27.5)},
		},
	],
}

OCHA = {
	"type": "FeatureCollection",
	"features": [
		{
			"properties": {
				"adm3_name": "Rapti",
				"adm2_name": "Chitawan",
				"adm1_name": "Bagmati",
				"adm3_pcode": "NP0335007",
				"center_lat": 27.6,
				"center_lon": 84.6,
			},
			"geometry": {"type": "Polygon", "coordinates": square(84.5, 27.5, 84.7, 27.7)},
		},
		{
			"properties": {
				"adm3_name": "Chitawan Reserve",
				"adm2_name": "Chitawan",
				"adm1_name": "Bagmati",
				"adm3_pcode": "NP0335099",
				"center_lat": 27.4,
				"center_lon": 84.2,
			},
			"geometry": {"type": "Polygon", "coordinates": square(84.0, 27.3, 84.5, 27.5)},
		},
	],
}


def geo_reply(payload, *, headers=None, status_code=200):
	raw = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
	response = MagicMock(status_code=status_code, headers=headers or {})
	response.content = raw
	response.iter_content.return_value = [raw]
	response.__enter__.return_value = response
	response.__exit__.return_value = False
	return response


def zipped(payload, member="npl_admin_boundaries/npl_admin3.geojson"):
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		archive.writestr("npl_admin_boundaries/npl_admin3_em.geojson", "{}")
		archive.writestr(member, json.dumps(payload))
	raw = buffer.getvalue()
	response = MagicMock(status_code=200, headers={})
	response.content = raw
	response.iter_content.return_value = [raw]
	response.__enter__.return_value = response
	response.__exit__.return_value = False
	return response


def map_reply(payload):
	response = MagicMock(status_code=200)
	response.json.return_value = payload
	return response


class TestLocalLevels(LogisticsTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(
			"Logistics Integration Settings",
			"local_levels_url",
			"https://boundaries.example.test/nepal.geojson",
		)
		with patch(BOUNDARY_GET, return_value=geo_reply(BOUNDARIES)):
			self.count = local_levels.sync_local_levels()

	def test_boundary_sync_containment_and_ward_validation(self):
		self.assertEqual(self.count, 2, "the national park is not a local level")
		self.assertEqual(local_levels.containing(27.6, 84.6)["local_level"], "Rapti Municipality")
		self.assertEqual(
			local_levels.containing(27.65, 84.85)["local_level"], "Ichchhakamana Rural Municipality"
		)
		self.assertIsNone(local_levels.containing(27.575, 84.775))
		self.assertIsNone(local_levels.containing(27.4, 84.2))
		self.assertIsNone(local_levels.containing(28.5, 81.0))

		osm = {"city_district": "Rapti-07", "county": "Chitwan", "state": "Bagamati Province"}
		with patch("logistics_integration.geo.admin_areas.nominatim.boundary_at") as reverse:
			area = admin_areas.area_of(osm, 27.6, 84.6)
			elsewhere = admin_areas.area_of(dict(osm, city_district="Khairahani-09"), 27.6, 84.6)
		reverse.assert_not_called()
		self.assertEqual((area["local_level"], area["ward"]), ("Rapti Municipality", "7"))
		self.assertNotIn("ward", elsewhere)

		settings = "Logistics Integration Settings"
		frappe.db.set_single_value(settings, "local_levels_url", "https://ocha.example.test/npl.geojson.zip")
		frappe.db.set_single_value(
			settings, "local_level_types_url", "https://types.example.test/nepal.geojson"
		)
		answers = {
			"https://ocha.example.test/npl.geojson.zip": zipped(OCHA),
			"https://types.example.test/nepal.geojson": geo_reply(BOUNDARIES),
		}
		with patch(BOUNDARY_GET, side_effect=lambda self, url, **kwargs: answers[url], autospec=True):
			self.assertEqual(local_levels.sync_local_levels(), 1)
		row = frappe.get_all(
			"Logistics Local Level",
			fields=["local_level_name", "local_level_type", "district", "province", "pcode"],
		)[0]
		self.assertEqual(
			(row.local_level_name, row.local_level_type, row.district, row.province, row.pcode),
			("Rapti", "Municipality", "Chitawan", "Bagmati", "NP0335007"),
		)

		self.assertRaises(
			frappe.ValidationError, local_levels._features, "http://boundaries.example.test/a.geojson"
		)
		redirect = geo_reply(b"", status_code=302, headers={"Location": "https://169.254.169.254/latest"})
		with patch(BOUNDARY_GET, return_value=redirect):
			self.assertRaises(
				frappe.ValidationError, local_levels._features, "https://boundaries.example.test/a.geojson"
			)
		with (
			patch.object(local_levels, "MAX_DOWNLOAD_BYTES", 10),
			patch(BOUNDARY_GET, return_value=geo_reply(BOUNDARIES)),
		):
			self.assertRaises(
				frappe.ValidationError, local_levels._features, "https://boundaries.example.test/a.geojson"
			)

	def test_sync_scheduling_and_not_whitelisted(self):
		self.assertNotIn(local_levels.sync_local_levels, frappe.whitelisted)
		with patch("frappe.enqueue") as enqueue:
			local_levels.queue_sync()
		enqueue.assert_not_called()
		frappe.db.delete("Logistics Local Level")
		with patch("frappe.enqueue") as enqueue:
			local_levels.queue_sync()
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

	def test_osm_fallback_and_place_search(self):
		frappe.db.delete("Logistics Local Level")
		frappe.db.set_single_value(
			"Logistics Integration Settings", "reverse_geocoding_url", "https://nominatim.example.test"
		)
		frappe.db.set_single_value(
			"Logistics Integration Settings", "place_search_url", "https://photon.example.test"
		)
		frappe.cache.delete_keys("logistics_integration:")
		answers = {
			18: {
				"address": {
					"neighbourhood": "Birendranagar Tole",
					"city_district": "Rapti-07",
					"municipality": "Rapti",
					"county": "Chitwan",
					"state": "Bagamati Province",
					"postcode": "44203",
				}
			},
			10: {
				"name": "Rapti",
				"namedetails": {"name:ne": "राप्ती नगरपालिका"},
				"extratags": {"admin_level": "7"},
			},
		}
		photon = {
			"features": [
				{
					"geometry": {"coordinates": [POINT[1], POINT[0]]},
					"properties": {
						"name": "Birendranagar",
						"osm_key": "highway",
						"city": "Khairhani",
						"county": "Chitwan",
						"state": "Bagmati Province",
					},
				}
			]
		}
		with (
			patch("logistics_integration.geo.nominatim.time.sleep"),
			patch(MAP_GET, side_effect=lambda url, params=None, **kwargs: map_reply(answers[params["zoom"]])),
		):
			located = locations.locate(latitude=POINT[0], longitude=POINT[1], place_name="Birendranagar")
		self.assertEqual(
			(located["address_line1"], located["municipality"], located["district"]),
			("Birendranagar, Rapti-7", "Rapti Municipality", "Chitwan"),
		)
		with (
			patch(MAP_GET, return_value=map_reply(photon)) as photon_get,
			patch("logistics_integration.geo.kataho.coordinates_to_code") as to_kataho,
			patch("logistics_integration.geo.locations.nearest_delivery_point") as resolve_hub,
		):
			place = locations.search_places("Birendranagar Chitwan")[0]
			from logistics_integration.geo import photon as photon_mod

			photon_mod.suggest("Birendranagar Chitwan", country_code="NP", limit=1)
		self.assertEqual(place["label"], "Birendranagar, Chitwan, Bagmati Province")
		to_kataho.assert_not_called()
		resolve_hub.assert_not_called()
		self.assertEqual(photon_get.call_count, 2)

	def test_plus_code_resolution_and_validation(self):
		located = locations.locate(latitude=POINT[0], longitude=POINT[1])
		self.assertEqual(located["plus_code"], "7MV6JJ47+9F")
		short = locations.locate(plus_code="jj47+9f", near_latitude=27.6, near_longitude=84.6)
		self.assertAlmostEqual(short["latitude"], POINT[0], places=3)
		self.assertAlmostEqual(short["longitude"], POINT[1], places=3)
		self.assertRaises(frappe.ValidationError, locations.locate, plus_code="Birendranagar")
