app_name = "logistics_integration"
app_title = "Logistics Integration"
app_publisher = "alphaseneca"
app_description = "Nepal courier integration and address resolution on ERPNext Shipment"
app_email = "87013161+alphaseneca@users.noreply.github.com"
app_license = "gpl-3.0"
# Frappe installs these first and refuses to uninstall them while this app is installed.
required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": "logistics_integration",
		"logo": "/assets/logistics_integration/images/logistics.svg",
		"title": "Logistics",
		"route": "/desk/logistics",
		"has_permission": "logistics_integration.apps_screen.has_app_permission",
	}
]

app_include_js = "logistics.bundle.js"

doctype_js = {
	"Address": "public/js/address.js",
	"Customer": "public/js/customer.js",
	"Shipment": "public/js/shipment.js",
}

extend_bootinfo = "logistics_integration.boot.extend_bootinfo"

after_install = "logistics_integration.setup.install.after_install"
after_migrate = "logistics_integration.setup.install.after_migrate"
before_uninstall = "logistics_integration.setup.uninstall.before_uninstall"
before_tests = "logistics_integration.tests.utils.before_tests"

doc_events = {
	"Address": {"validate": "logistics_integration.address.locate_address"},
	"Customer": {"on_update": "logistics_integration.geo.locations.apply_picked_location"},
	"Shipment": {"validate": "logistics_integration.shipping.set_carrier_defaults"},
}

scheduler_events = {
	"cron": {"*/5 * * * *": ["logistics_integration.tasks.sync_open_shipments"]},
	"monthly": ["logistics_integration.geo.local_levels.refresh"],
}

# Other apps can register carrier integrations:
# logistics_carrier_drivers = {"code": "dotted.path.to.DriverClass"}

jinja = {
	"methods": [
		"logistics_integration.labels.code128_svg",
		"logistics_integration.labels.qr_svg",
		"logistics_integration.labels.navigation_url",
		"logistics_integration.labels.label_page_size",
		"logistics_integration.labels.safe_address_html",
	]
}
