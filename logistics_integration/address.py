"""Address hook: locate the address by Kataho code and pick its delivery hub."""

import frappe

from logistics_integration.geo import kataho
from logistics_integration.geo.delivery_points import (
	delivery_carrier,
	delivery_points,
	nearest_delivery_point,
)


def locate_address(doc, method=None):
	if doc.get("kataho_code") and doc.has_value_changed("kataho_code") and kataho.is_enabled():
		try:
			coordinates = kataho.code_to_coordinates(doc.kataho_code)
		except kataho.KatahoError as error:
			frappe.msgprint(str(error), indicator="orange", alert=True)
			coordinates = None
		if coordinates:
			doc.logistics_latitude, doc.logistics_longitude = coordinates

	if not doc.get("logistics_delivery_point"):
		point = nearest_delivery_point(
			latitude=doc.get("logistics_latitude"),
			longitude=doc.get("logistics_longitude"),
			address_line1=doc.get("address_line1"),
			municipality=doc.get("city"),
			district=doc.get("county"),
			province=doc.get("state"),
		)
		if point:
			doc.logistics_delivery_point = point["name"]
			if not doc.city and point.get("municipality"):
				doc.city = point["municipality"]
			if not doc.county and point.get("district"):
				doc.county = point["district"]
			if not doc.state and point.get("province"):
				doc.state = point["province"]

	# Checked only when a hub is chosen: a hub deactivated later must not block saving the Address.
	if doc.get("logistics_delivery_point") and doc.has_value_changed("logistics_delivery_point"):
		if doc.logistics_delivery_point not in delivery_points():
			frappe.throw(
				frappe._("{0} is not an active delivery point of {1}").format(
					doc.logistics_delivery_point,
					delivery_carrier() or frappe._("the default Carrier Account's courier"),
				),
				title=frappe._("Delivery Point"),
			)

	if doc.get("logistics_delivery_point") and not doc.city:
		doc.city = frappe.db.get_value(
			"Logistics Delivery Point", doc.logistics_delivery_point, "municipality"
		)
