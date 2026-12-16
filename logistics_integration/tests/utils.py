"""Test bootstrap and factories for Logistics Integration."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate, nowdate

from logistics_integration.setup.carriers import (
	NCM_CARRIER,
	PATHAO_CARRIER,
	UPAYA_CARRIER,
)

TEST_COMPANY = "_Test Logistics Company"
NCM_ACCOUNT = "_Test NCM Account"
PATHAO_ACCOUNT = "_Test Pathao Account"
UPAYA_ACCOUNT = "_Test Upaya Account"
ORIGIN = "NCM-Naya Thimi"
DESTINATION = "NCM-Nagarkot"


class LogisticsTestCase(IntegrationTestCase):
	# Outside lookups stay off unless a test turns one on with its requests mocked.
	LOOKUP_URLS = ("place_search_url", "reverse_geocoding_url")

	def setUp(self):
		super().setUp()
		for field in self.LOOKUP_URLS:
			frappe.db.set_single_value("Logistics Integration Settings", field, "")
		# Addresses get the delivery points of the default account's courier.
		frappe.db.set_single_value("Logistics Integration Settings", "default_carrier_account", NCM_ACCOUNT)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()


def before_tests():
	frappe.clear_cache()
	frappe.set_user("Administrator")
	ensure_company()
	ensure_delivery_points()
	ensure_accounts()
	frappe.db.commit()


def ensure_company():
	if frappe.db.get_single_value("Global Defaults", "default_company"):
		return
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	year = getdate().year
	setup_complete(
		{
			"language": "English",
			"country": "Nepal",
			"timezone": "Asia/Kathmandu",
			"currency": "NPR",
			"full_name": "Test Administrator",
			"email": "test@example.com",
			"password": "test",
			"company_name": TEST_COMPANY,
			"company_abbr": "_TLC",
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
		}
	)


def company():
	return frappe.db.get_single_value("Global Defaults", "default_company")


def ensure_accounts():
	from frappe.utils.password import set_encrypted_password

	accounts = (
		(NCM_ACCOUNT, NCM_CARRIER, "test-webhook-secret-ncm-00000001", {}),
		(
			PATHAO_ACCOUNT,
			PATHAO_CARRIER,
			"test-webhook-secret-pathao-00002",
			{"custom_config": '{"store_id": 7}'},
		),
		(UPAYA_ACCOUNT, UPAYA_CARRIER, "test-webhook-secret-upaya-000003", {}),
	)
	for name, carrier, secret, extra in accounts:
		if frappe.db.exists("Logistics Carrier Account", name):
			frappe.db.set_value("Logistics Carrier Account", name, "default_pickup_point", ORIGIN)
			set_encrypted_password("Logistics Carrier Account", name, secret, "webhook_secret")
			continue
		frappe.get_doc(
			{
				"doctype": "Logistics Carrier Account",
				"account_name": name,
				"carrier": carrier,
				"api_base_url": "https://carrier.example.test",
				"api_key": "client-id",
				"api_secret": "client-secret",
				"api_username": "merchant@example.com",
				"api_password": "merchant-password",
				"api_token": "test-token",
				"webhook_secret": secret,
				"default_pickup_point": ORIGIN,
				"is_default": 1,
				**extra,
			}
		).insert(ignore_permissions=True)


# Test hubs (fictional data). Real hubs come from "Sync Branches from NCM".
DELIVERY_POINTS = (
	(ORIGIN, "Naya Thimi", "NAYA THIMI", 27.6815, 85.3810),
	(DESTINATION, "Nagarkot", "NAGARKOT", 27.7179, 85.5181),
)


def ensure_delivery_points():
	for docname, clean_name, ncm_name, latitude, longitude in DELIVERY_POINTS:
		if frappe.db.exists("Logistics Delivery Point", docname):
			continue
		frappe.get_doc(
			{
				"doctype": "Logistics Delivery Point",
				"name": docname,
				"point_name": clean_name,
				"point_type": "Branch / Station",
				"is_active": 1,
				"district": "Bhaktapur",
				"municipality": f"{clean_name} Municipality",
				"latitude": latitude,
				"longitude": longitude,
				"carrier": NCM_CARRIER,
				"carrier_location_name": ncm_name,
				"carrier_location_code": ncm_name,
			}
		).insert(ignore_permissions=True)


def make_user(email, roles=()):
	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
	else:
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": 0})
	user.set("roles", [{"role": role} for role in roles])
	user.save(ignore_permissions=True)
	return user.name


def make_address(link_doctype, link_name, delivery_point=None, phone="9800000000"):
	return (
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": link_name,
				"address_type": "Shipping",
				"address_line1": "Ward 4",
				"city": "Bhaktapur",
				"country": "Nepal",
				"phone": phone,
				"logistics_delivery_point": delivery_point,
				"is_shipping_address": 1,
				"links": [{"link_doctype": link_doctype, "link_name": link_name}],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def make_customer(name="_Test Logistics Customer"):
	if not frappe.db.exists("Customer", name):
		frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_type": "Individual"}).insert(
			ignore_permissions=True
		)
	return name


def make_shipment(account=NCM_ACCOUNT, submit=True, **values):
	customer = make_customer()
	shipment = frappe.get_doc(
		{
			"doctype": "Shipment",
			"pickup_from_type": "Company",
			"pickup_company": company(),
			"pickup_address_name": make_address("Company", company()),
			"delivery_to_type": "Customer",
			"delivery_customer": customer,
			"delivery_address_name": make_address("Customer", customer, delivery_point=DESTINATION),
			"value_of_goods": 1000,
			"pickup_date": nowdate(),
			"pickup_from": "09:00",
			"pickup_to": "17:00",
			"description_of_content": "Serviced washing machine",
			"shipment_parcel": [{"length": 30, "width": 20, "height": 10, "weight": 2, "count": 1}],
			"logistics_carrier_account": account,
			**values,
		}
	)
	shipment.insert(ignore_permissions=True)
	if submit:
		shipment.submit()
	return shipment
