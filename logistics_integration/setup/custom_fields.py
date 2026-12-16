"""Fields Logistics Integration adds to standard doctypes."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

DELIVERY_MODES = "Door to Door\nDoor to Branch\nBranch to Door\nBranch to Branch"


def _carrier_field(fieldname, label, fieldtype, insert_after, **extra):
	return {
		"fieldname": fieldname,
		"label": label,
		"fieldtype": fieldtype,
		"insert_after": insert_after,
		"allow_on_submit": 1,
		**extra,
	}


CUSTOM_FIELDS = {
	"Address": [
		{
			"fieldname": "logistics_section",
			"label": "Delivery Location",
			"fieldtype": "Section Break",
			"insert_after": "pincode",
			"collapsible": 1,
		},
		{
			"fieldname": "kataho_code",
			"label": "Kataho Code",
			"fieldtype": "Data",
			"insert_after": "logistics_section",
		},
		{
			"fieldname": "logistics_delivery_point",
			"label": "Delivery Point",
			"fieldtype": "Link",
			"options": "Logistics Delivery Point",
			"insert_after": "kataho_code",
		},
		{
			"fieldname": "logistics_column",
			"fieldtype": "Column Break",
			"insert_after": "logistics_delivery_point",
		},
		{
			"fieldname": "logistics_latitude",
			"label": "Latitude",
			"fieldtype": "Float",
			"precision": "6",
			"insert_after": "logistics_column",
		},
		{
			"fieldname": "logistics_longitude",
			"label": "Longitude",
			"fieldtype": "Float",
			"precision": "6",
			"insert_after": "logistics_latitude",
		},
		{
			"fieldname": "logistics_plus_code",
			"label": "Plus Code",
			"fieldtype": "Data",
			"insert_after": "logistics_longitude",
		},
	],
	"Shipment": [
		_carrier_field("logistics_section", "Carrier", "Section Break", "awb_number", collapsible=0),
		_carrier_field(
			"logistics_carrier_account",
			"Carrier Account",
			"Link",
			"logistics_section",
			options="Logistics Carrier Account",
			search_index=1,
		),
		_carrier_field(
			"logistics_carrier",
			"Carrier",
			"Link",
			"logistics_carrier_account",
			options="Logistics Carrier",
			fetch_from="logistics_carrier_account.carrier",
			read_only=1,
		),
		_carrier_field(
			"logistics_delivery_mode", "Delivery Mode", "Select", "logistics_carrier", options=DELIVERY_MODES
		),
		_carrier_field("logistics_cod_amount", "Cash on Delivery", "Currency", "logistics_delivery_mode"),
		_carrier_field(
			"logistics_cod_payment_entry",
			"Cash on Delivery Payment Entry",
			"Link",
			"logistics_cod_amount",
			options="Payment Entry",
			read_only=1,
			no_copy=1,
		),
		_carrier_field("logistics_column", None, "Column Break", "logistics_cod_payment_entry"),
		_carrier_field(
			"logistics_origin_point",
			"Origin Delivery Point",
			"Link",
			"logistics_column",
			options="Logistics Delivery Point",
		),
		_carrier_field(
			"logistics_destination_point",
			"Destination Delivery Point",
			"Link",
			"logistics_origin_point",
			options="Logistics Delivery Point",
		),
		_carrier_field("kataho_code", "Kataho Code", "Data", "logistics_destination_point"),
		_carrier_field(
			"logistics_carrier_status",
			"Carrier Status",
			"Data",
			"kataho_code",
			read_only=1,
			no_copy=1,
		),
		_carrier_field(
			"logistics_last_comment",
			"Last Carrier Comment",
			"Small Text",
			"logistics_carrier_status",
			read_only=1,
			no_copy=1,
		),
	],
}


def ensure_custom_fields():
	# Tagged with the module so that Frappe removes them when the app is uninstalled.
	fields = {
		dt: [{**df, "module": "Logistics Integration"} for df in dfs] for dt, dfs in CUSTOM_FIELDS.items()
	}
	create_custom_fields(fields, ignore_validate=True)
