import hmac
import secrets

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.password import get_decrypted_password

from logistics_integration.carriers import driver_paths
from logistics_integration.url_validation import validate_external_url

MIN_WEBHOOK_SECRET_LENGTH = 24

API_FEATURES = (
	"supports_booking",
	"supports_rates",
	"supports_tracking",
	"supports_cancellation",
	"supports_redirection",
	"supports_comments",
)


class LogisticsCarrierAccount(Document):
	def validate(self):
		if not self.webhook_secret and self.uses_api():
			self.webhook_secret = secrets.token_urlsafe(32)
		self._validate_webhook_secret()
		if not self.api_base_url and self.uses_api():
			frappe.throw(_("Enter the API Base URL for {0}.").format(self.carrier))
		if self.api_base_url:
			validate_external_url(
				self.api_base_url,
				require_https=True,
				block_private=True,
				allow_unresolved=True,
				label=_("API Base URL"),
			)
		if self.is_default:
			existing_default = frappe.db.get_value(
				"Logistics Carrier Account",
				{"carrier": self.carrier, "is_default": 1, "name": ("!=", self.name)},
				"name",
			)
			if existing_default:
				frappe.throw(
					_(
						"'{0}' is already the default account for {1}. Another account cannot overtake the default while it is active. Please uncheck 'Is Default Account' on '{0}' first."
					).format(existing_default, self.carrier)
				)

	def _validate_webhook_secret(self):
		secret = self.get_password("webhook_secret", raise_exception=False)
		if not secret:
			return
		if len(secret) < MIN_WEBHOOK_SECRET_LENGTH:
			frappe.throw(
				_("Webhook Secret must be at least {0} characters long.").format(MIN_WEBHOOK_SECRET_LENGTH)
			)
		other_accounts = frappe.get_all(
			"Logistics Carrier Account",
			filters={"name": ("!=", self.name or "")},
			pluck="name",
		)
		for account in other_accounts:
			existing = get_decrypted_password(
				"Logistics Carrier Account", account, "webhook_secret", raise_exception=False
			)
			if isinstance(existing, str) and existing and hmac.compare_digest(existing, secret):
				frappe.throw(_("Webhook Secret must be unique across carrier accounts."))

	def uses_api(self) -> bool:
		"""Carriers without an API need no connection details."""
		code = frappe.db.get_value("Logistics Carrier", self.carrier, "driver")
		path = driver_paths().get(code)
		return bool(path) and any(getattr(frappe.get_attr(path), feature, False) for feature in API_FEATURES)
