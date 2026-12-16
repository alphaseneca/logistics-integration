import re

import frappe
from frappe.model.document import Document

from logistics_integration.geo import kataho


class LogisticsDeliveryPoint(Document):
	def autoname(self):
		if not self.name:
			prefix = self.get("carrier_prefix")
			if not prefix and self.get("carrier"):
				driver = frappe.db.get_value("Logistics Carrier", self.carrier, "driver")
				prefix = (
					"NCM"
					if driver == "ncm" or "nepal can move" in str(self.carrier).lower()
					else re.sub(r"[^A-Z0-9]", "", str(self.carrier).upper())[:6]
				)
			clean_name = (self.point_name or "").strip().title()
			if prefix and not clean_name.startswith(f"{prefix}-"):
				self.name = f"{prefix}-{clean_name}"
			else:
				self.name = clean_name

	def validate(self):
		if not (self.kataho_code and self.has_value_changed("kataho_code") and kataho.is_enabled()):
			return
		try:
			coordinates = kataho.code_to_coordinates(self.kataho_code)
		except kataho.KatahoError as error:
			frappe.msgprint(str(error), indicator="orange", alert=True)
			return
		if coordinates:
			self.latitude, self.longitude = coordinates
