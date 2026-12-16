import frappe
from frappe.tests import IntegrationTestCase

from logistics_integration import carriers, shipping
from logistics_integration.carriers import ncm_branches
from logistics_integration.geo import locations

# Methods that change data or call a paid carrier/Kataho API accept POST only (CSRF).
WRITE_METHODS = (
	shipping.book_shipment,
	shipping.refresh_tracking,
	shipping.get_shipping_rate,
	shipping.cancel_booking,
	shipping.redirect_shipment,
	shipping.add_carrier_comment,
	shipping.test_account_connection,
	shipping.register_webhook,
	shipping.test_webhook,
	shipping.get_webhook_url,
	locations.locate,
	locations.create_customer_address,
	locations.search_places,
	carriers.sync_all_delivery_points,
	ncm_branches.sync_ncm_branches,
	ncm_branches.enrich_delivery_points,
)


class TestApiMethods(IntegrationTestCase):
	def test_write_methods_are_post_only(self):
		for method in WRITE_METHODS:
			self.assertEqual(
				list(frappe.allowed_http_methods_for_whitelisted_func[method]), ["POST"], method.__name__
			)
