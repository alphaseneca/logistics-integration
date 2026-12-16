"""Helpers for the Logistics Shipping Label print format."""

import io
import re

import pyqrcode
from barcode import Code128
from barcode.writer import SVGWriter
from frappe.utils import escape_html, strip_html
from markupsafe import Markup


def code128_svg(text: str) -> Markup:
	if not text:
		return Markup("")
	buffer = io.BytesIO()
	Code128(str(text), writer=SVGWriter()).write(
		buffer, options={"module_width": 0.45, "module_height": 14, "write_text": False, "quiet_zone": 2}
	)
	svg = buffer.getvalue().decode()
	return Markup(svg[svg.index("<svg") :])


def qr_svg(text: str, scale: int = 3) -> Markup:
	if not text:
		return Markup("")
	buffer = io.BytesIO()
	pyqrcode.create(str(text), error="M").svg(buffer, scale=scale, xmldecl=False, svgns=True)
	return Markup(buffer.getvalue().decode())


def navigation_url(shipment) -> str:
	"""Link for the rider's phone: map coordinates of the delivery address, else tracking."""
	import frappe

	coordinates = (
		frappe.db.get_value(
			"Address", shipment.delivery_address_name, ["logistics_latitude", "logistics_longitude"]
		)
		if shipment.delivery_address_name
		else None
	)
	if coordinates and coordinates[0] and coordinates[1]:
		return f"https://www.google.com/maps/search/?api=1&query={coordinates[0]},{coordinates[1]}"
	return shipment.tracking_url or ""


PAGE_SIZES = {
	"4 x 6 in": "4in 6in",
	"100 x 150 mm": "100mm 150mm",
	"4 x 4 in": "4in 4in",
	"3 x 5 in": "3in 5in",
	"A6": "A6",
	"A5": "A5",
	"A4": "A4",
}


def safe_address_html(value: str | None) -> Markup:
	"""Strip untrusted HTML from ERPNext address display while keeping line breaks."""
	if not value:
		return Markup("")
	text = re.sub(r"<br\s*/?>", "\n", str(value), flags=re.IGNORECASE)
	cleaned = strip_html(text)
	lines = [escape_html(line.strip()) for line in cleaned.splitlines() if line.strip()]
	return Markup("<br>".join(lines))


def label_page_size(settings) -> str:
	if settings.label_size == "Custom" and settings.label_width and settings.label_height:
		return f"{settings.label_width:g}mm {settings.label_height:g}mm"
	return PAGE_SIZES.get(settings.label_size, "4in 6in")
