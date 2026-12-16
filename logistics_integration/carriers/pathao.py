"""Pathao Courier.

Pathao publishes its merchant API only through the merchant developer portal,
so no API calls are made until it is implemented from that documentation.
Shipments are recorded with the consignment id from the Pathao dashboard.
"""

from logistics_integration.carriers.base import CarrierDriver, CarrierError


class PathaoDriver(CarrierDriver):
	def test_connection(self) -> str:
		raise CarrierError(
			"The Pathao API integration is not available yet; record consignment ids manually."
		)
