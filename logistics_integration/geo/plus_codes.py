"""Plus codes (Open Location Code), computed locally.

Open Location Code is an open standard (github.com/google/open-location-code,
Apache-2.0); a code is derived from coordinates by arithmetic, so no service is
called. Short codes ("HJP7+3M") are completed near a reference point, as the
standard specifies.
"""

from openlocationcode import openlocationcode as olc

# 10 digits: about 14 x 14 m, enough to find a building.
CODE_LENGTH = 10


def encode(latitude: float, longitude: float) -> str:
	return olc.encode(float(latitude), float(longitude), CODE_LENGTH)


def decode(code: str, near_latitude: float, near_longitude: float) -> tuple[float, float] | None:
	"""Centre of a full or short plus code, or None when it is not one."""
	code = (code or "").strip().upper()
	if not olc.isValid(code):
		return None
	if olc.isShort(code):
		code = olc.recoverNearest(code, float(near_latitude), float(near_longitude))
	area = olc.decode(code)
	return area.latitudeCenter, area.longitudeCenter
