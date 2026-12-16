"""Upaya City Cargo.

Upaya issues its API documentation to registered vendors only, so no API calls
are made yet. Shipments are recorded with the AWB from the Upaya dashboard.
Implement the methods of CarrierDriver here once the documentation is available.
"""

from logistics_integration.carriers.base import CarrierDriver, CarrierError


class UpayaDriver(CarrierDriver):
	def test_connection(self) -> str:
		raise CarrierError("The Upaya API integration is not available yet; record AWBs manually.")
