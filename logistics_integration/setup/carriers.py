import frappe

NCM_CARRIER = "Nepal Can Move"
PATHAO_CARRIER = "Pathao"
UPAYA_CARRIER = "Upaya City Cargo"

CARRIERS = (
	{
		"carrier_name": NCM_CARRIER,
		"driver": "ncm",
		"website": "https://nepalcanmove.com",
		"tracking_url_template": "https://nepalcanmove.com/track/{awb}",
		"default_service_type": "Door2Door",
	},
	{"carrier_name": PATHAO_CARRIER, "driver": "pathao", "website": "https://pathao.com/np"},
	{"carrier_name": UPAYA_CARRIER, "driver": "upaya", "website": "https://upaya.com.np"},
)


def ensure_carriers():
	for carrier in CARRIERS:
		if not frappe.db.exists("Logistics Carrier", carrier["carrier_name"]):
			frappe.get_doc({"doctype": "Logistics Carrier", "is_active": 1, **carrier}).insert(
				ignore_permissions=True
			)
