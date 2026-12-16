from unittest.mock import MagicMock, patch

import frappe
import requests

from logistics_integration.carriers import sync_all_delivery_points
from logistics_integration.carriers.ncm_branches import enrich_delivery_points, sync_ncm_branches
from logistics_integration.geo import kataho
from logistics_integration.geo.delivery_points import delivery_point_query, nearest_delivery_point
from logistics_integration.geo.locations import (
	create_customer_address,
	locate,
	search_places,
)
from logistics_integration.shipping import pickup_point_query
from logistics_integration.tests.utils import (
	DESTINATION,
	NCM_ACCOUNT,
	LogisticsTestCase,
	make_customer,
	make_user,
)

NAGARKOT = (27.7179, 85.5181)


def kataho_response(payload):
	response = MagicMock()
	response.json.return_value = payload
	return response


class KatahoTestCase(LogisticsTestCase):
	def enable_kataho(self, api_key="k"):
		settings = frappe.get_single("Logistics Integration Settings")
		settings.update(
			{"enable_kataho": 1, "kataho_base_url": "https://kataho.example.test", "kataho_api_key": api_key}
		)
		settings.save()
		frappe.clear_document_cache("Logistics Integration Settings")


class TestDeliveryPoints(LogisticsTestCase):
	def _point_without_ncm(self):
		return frappe.get_doc(
			{
				"doctype": "Logistics Delivery Point",
				"point_name": "_Test Own Rider Hub",
				"point_type": "Branch / Station",
				"is_active": 1,
				"latitude": NAGARKOT[0],
				"longitude": NAGARKOT[1],
			}
		).insert(ignore_permissions=True)

	def test_ncm_branches_sync_and_nearest_hub(self):
		non_ncm_same_name = frappe.get_doc(
			{
				"doctype": "Logistics Delivery Point",
				"point_name": "Banepa",
				"point_type": "Pickup Point",
				"is_active": 1,
			}
		).insert(ignore_permissions=True)
		branches = [
			{
				"name": "BANEPA",
				"code": "BANE1",
				"district_name": "KAVREPALANCHOK",
				"province_name": "BAGMATI",
				"address": "Banepa Chowk",
				"phone": "9801000000",
				"geocode": "27.6298,85.5214",
			},
			{"name": "NO COORDS BRANCH", "code": "NCB1", "district_name": "KASKI"},
		]
		response = MagicMock(ok=True, status_code=200)
		response.json.return_value = branches
		with (
			patch("logistics_integration.carriers.ncm.requests.request", return_value=response) as request,
			patch("frappe.enqueue") as enqueue,
		):
			self.assertEqual(sync_ncm_branches(NCM_ACCOUNT), 2)
			self.assertEqual(sync_ncm_branches(NCM_ACCOUNT), 2)
		self.assertTrue(request.call_args.args[1].endswith("/api/v2/branches"))
		self.assertTrue(enqueue.called)
		self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
		self.assertTrue(frappe.db.exists("Logistics Delivery Point", non_ncm_same_name.name))
		self.assertIsNone(frappe.db.get_value("Logistics Delivery Point", non_ncm_same_name.name, "carrier"))
		point = frappe.get_doc("Logistics Delivery Point", "NCM-Banepa")
		self.assertEqual(
			(point.latitude, point.district, point.carrier), (27.6298, "Kavrepalanchok", "Nepal Can Move")
		)

		non_ncm = self._point_without_ncm()
		self.assertEqual(nearest_delivery_point(*NAGARKOT)["name"], DESTINATION)
		names = [
			row[0] for row in delivery_point_query("Logistics Delivery Point", DESTINATION, "name", 0, 20, {})
		]
		self.assertIn(DESTINATION, names)
		self.assertNotIn(non_ncm.name, names)

		bad_addr = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "_Test NCM Point",
				"address_line1": "Nagarkot",
				"city": "Nagarkot",
				"country": "Nepal",
				"logistics_delivery_point": non_ncm.name,
			}
		)
		self.assertRaises(frappe.ValidationError, bad_addr.insert)

	def test_delivery_and_pickup_point_permissions_and_sqli(self):
		internal = frappe.get_doc(
			{
				"doctype": "Logistics Delivery Point",
				"point_name": "_Test Warehouse Pickup",
				"point_type": "Pickup Point",
				"is_active": 1,
			}
		).insert(ignore_permissions=True)
		dest_names = [
			row[0]
			for row in pickup_point_query(
				"Logistics Delivery Point", DESTINATION, "name", 0, 20, {"carrier": "Nepal Can Move"}
			)
		]
		self.assertIn(DESTINATION, dest_names)
		internal_names = [
			row[0]
			for row in pickup_point_query(
				"Logistics Delivery Point", internal.name, "name", 0, 20, {"carrier": "Nepal Can Move"}
			)
		]
		self.assertIn(internal.name, internal_names)
		sqli = pickup_point_query("Logistics Delivery Point", "", "name", 0, 20, {"carrier": "' OR 1=1 --"})
		self.assertNotIn(DESTINATION, [row[0] for row in sqli])

		# Any desk user may read Delivery Points (Desk User); only stock and delivery roles change them.
		frappe.set_user(make_user("outsider.query@example.com", roles=["Sales User"]))
		self.assertRaises(frappe.PermissionError, enrich_delivery_points)
		self.assertRaises(frappe.PermissionError, sync_all_delivery_points)

		frappe.set_user(make_user("outsider.website@example.com", roles=["Customer"]))
		self.assertRaises(
			frappe.PermissionError, delivery_point_query, "Logistics Delivery Point", "", "name", 0, 20, {}
		)
		self.assertRaises(
			frappe.PermissionError, pickup_point_query, "Logistics Delivery Point", "", "name", 0, 20, {}
		)


class TestAddressDeliveryPoint(LogisticsTestCase):
	def test_deactivated_hub_does_not_block_saving_the_address(self):
		from logistics_integration.tests.utils import make_address, make_customer

		address = frappe.get_doc(
			"Address", make_address("Customer", make_customer(), delivery_point=DESTINATION)
		)
		frappe.db.set_value("Logistics Delivery Point", DESTINATION, "is_active", 0)
		address.address_line2 = "Near the temple"
		address.save(ignore_permissions=True)

		other = frappe.get_doc("Address", make_address("Customer", make_customer()))
		other.logistics_delivery_point = DESTINATION
		self.assertRaises(frappe.ValidationError, other.save, ignore_permissions=True)


class TestKataho(KatahoTestCase):
	def test_kataho_resolution_and_secret_redaction(self):
		self.assertFalse(kataho.is_enabled())
		with patch("logistics_integration.geo.kataho.requests.get") as get:
			self.assertIsNone(locate(latitude=27.7, longitude=85.3)["kataho_code"])
		get.assert_not_called()

		self.enable_kataho()
		customer = make_customer()
		with patch(
			"logistics_integration.geo.kataho.requests.get",
			return_value=kataho_response({"latitude": NAGARKOT[0], "longitude": NAGARKOT[1]}),
		) as get:
			result = locate(kataho_code="KTH-123")
			address = frappe.get_doc(
				{
					"doctype": "Address",
					"address_title": customer,
					"address_type": "Shipping",
					"address_line1": "Bus Park",
					"country": "Nepal",
					"kataho_code": "KTH-123",
					"links": [{"link_doctype": "Customer", "link_name": customer}],
				}
			).insert()
		self.assertTrue(get.call_args_list[0].args[0].endswith("/api/convert/katahocode-to-latlong"))
		self.assertEqual((result["delivery_point"], result["kataho_code"]), (DESTINATION, "KTH-123"))
		self.assertEqual(address.logistics_delivery_point, DESTINATION)

		with patch("logistics_integration.geo.kataho.requests.get", return_value=kataho_response({})):
			self.assertRaises(frappe.ValidationError, locate, kataho_code="NOPE")

		secret_key = "super-secret-kataho-token"
		self.enable_kataho(api_key=secret_key)
		err = requests.HTTPError(
			f"401 Client Error for url: https://kataho.example.test/api/convert/katahocode-to-latlong?kataho_code=KTH-1&api_key={secret_key}"
		)
		with patch("logistics_integration.geo.kataho.requests.get", side_effect=err):
			with self.assertRaises(frappe.ValidationError) as ctx:
				locate(kataho_code="KTH-1")
		self.assertNotIn(secret_key, str(ctx.exception))
		logs = frappe.get_all("Error Log", filters={"method": "Kataho API error"}, pluck="error", limit=5)
		self.assertTrue(logs)
		self.assertNotIn(secret_key, "\n".join(logs))

	def test_location_endpoints_reject_guest_and_website_users(self):
		website_user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "website.map.user@example.com",
				"first_name": "Web",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		for user in ("Guest", website_user.name):
			frappe.set_user(user)
			self.assertRaises(frappe.PermissionError, locate, latitude=NAGARKOT[0], longitude=NAGARKOT[1])
			self.assertRaises(frappe.PermissionError, search_places, "Kathmandu")

	def test_settings_rejects_ssrf_and_insecure_urls(self):
		settings = frappe.get_single("Logistics Integration Settings")
		for field, value in (
			("kataho_base_url", "http://kataho.example.test"),
			("kataho_base_url", "https://169.254.169.254/latest/meta-data"),
			("local_levels_url", "http://boundaries.example.test/nepal.geojson"),
			("local_levels_url", "file:///etc/passwd"),
			("place_search_url", "https://localhost:2322"),
			("place_search_url", "https://2130706433"),
			("place_search_url", "https://10.0.0.5:2322"),
			("reverse_geocoding_url", "https://192.168.1.20/reverse"),
			("map_tile_url", "javascript:alert(1)"),
		):
			original = settings.get(field)
			settings.set(field, value)
			self.assertRaises(frappe.ValidationError, settings.validate)
			settings.set(field, original)

		with patch(
			"logistics_integration.url_validation.socket.getaddrinfo",
			return_value=[(2, 1, 6, "", ("169.254.169.254", 0))],
		):
			settings.kataho_base_url = "https://rebind.example.test"
			self.assertRaises(frappe.ValidationError, settings.validate)

	def test_lookups_refuse_a_private_address_when_called(self):
		# A name that resolves to an internal host later (DNS rebinding) is refused on each call.
		from logistics_integration.geo import nominatim, photon

		with (
			patch(
				"logistics_integration.url_validation.socket.getaddrinfo",
				return_value=[(2, 1, 6, "", ("10.0.0.5", 0))],
			),
			patch("requests.get") as get,
		):
			self.assertRaises(
				nominatim.NominatimError, nominatim._get, "https://lookup.example.test", "reverse", {}
			)
			self.assertRaises(photon.PhotonError, photon._get, "https://lookup.example.test", {})
		get.assert_not_called()


class TestCustomerAddress(LogisticsTestCase):
	def test_customer_address_new_dialog_and_boot(self):
		from logistics_integration.boot import extend_bootinfo

		bootinfo = frappe._dict()
		extend_bootinfo(bootinfo)
		self.assertEqual(set(bootinfo.logistics), {"kataho", "map"})
		self.assertTrue(bootinfo.logistics["map"]["tile_url"])

		customer = make_customer()
		location = locate(latitude=NAGARKOT[0], longitude=NAGARKOT[1])
		name = create_customer_address(customer, location, address_line1="Bus Park")
		address = frappe.get_doc("Address", name)
		self.assertEqual((address.logistics_delivery_point, address.address_line1), (DESTINATION, "Bus Park"))

		dialog_customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test Picked Location",
				"customer_type": "Individual",
				"address_line1": "Bus Park",
				"city": "Bhaktapur",
				"country": "Nepal",
				"logistics_location": frappe.as_json(
					{"latitude": NAGARKOT[0], "longitude": NAGARKOT[1], "delivery_point": DESTINATION}
				),
			}
		).insert()
		primary = frappe.get_doc("Address", dialog_customer.customer_primary_address)
		self.assertEqual(
			(primary.logistics_latitude, primary.logistics_longitude, primary.logistics_delivery_point),
			(NAGARKOT[0], NAGARKOT[1], DESTINATION),
		)
