import frappe
from frappe import _
from frappe.model.document import Document

from logistics_integration.url_validation import validate_external_url


class LogisticsCarrier(Document):
	def validate(self):
		if not self.carrier_name:
			frappe.throw(_("Provider Name is mandatory"))
		for fieldname in ("website", "tracking_url_template"):
			if self.get(fieldname):
				validate_external_url(
					self.get(fieldname),
					label=self.meta.get_label(fieldname),
				)
