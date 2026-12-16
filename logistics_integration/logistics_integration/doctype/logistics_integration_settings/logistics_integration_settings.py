import frappe
from frappe.model.document import Document

from logistics_integration.url_validation import validate_external_url


class LogisticsIntegrationSettings(Document):
	def validate(self):
		url_rules = (
			# The server calls these: no private network addresses (SSRF).
			("place_search_url", False, True, False),
			("reverse_geocoding_url", False, True, False),
			("local_levels_url", True, True, False),
			("local_level_types_url", True, True, False),
			("kataho_base_url", True, True, False),
			("map_tile_url", False, False, True),
		)
		for field, require_https, block_private, allow_placeholders in url_rules:
			val = self.get(field)
			if val:
				validate_external_url(
					val,
					require_https=require_https,
					block_private=block_private,
					allow_placeholders=allow_placeholders,
					allow_unresolved=True,
					label=self.meta.get_label(field),
				)

	def on_update(self):
		# A new boundary source is loaded in the background.
		if self.has_value_changed("local_levels_url") or self.has_value_changed("local_level_types_url"):
			from logistics_integration.geo.local_levels import queue_sync

			queue_sync(force=True)
