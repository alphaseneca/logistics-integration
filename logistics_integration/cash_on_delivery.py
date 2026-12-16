"""Cash collected by a courier on delivery.

The courier holds the cash until it settles, often weeks later and net of its
charges. So a confirmed delivery pays the customer's invoices into a clearing
account for that courier (the account of the carrier account's Cash on Delivery
Mode of Payment). The settlement is then one Payment Entry or Journal Entry from that
account to the bank, with the courier's charges as an expense.
"""

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import flt, nowdate


def record_cod_collection(shipment) -> str | None:
	"""Record the cash the courier collected for a delivered Shipment. Returns the Payment Entry."""
	mode_of_payment = _cod_mode_of_payment(shipment)
	if not mode_of_payment or flt(shipment.logistics_cod_amount) <= 0:
		return None
	# Webhook and tracking job can both report the delivery: lock, then check again.
	if frappe.db.get_value("Shipment", shipment.name, "logistics_cod_payment_entry", for_update=True):
		return None

	frappe.db.savepoint("cod_collection")
	try:
		payment_entry = _make_payment_entry(shipment, mode_of_payment)
	except Exception:
		frappe.db.rollback(save_point="cod_collection")
		frappe.log_error(title=f"COD payment not recorded for {shipment.name}")
		shipment.add_comment("Info", _("Cash on delivery was not recorded; see the Error Log."))
		return None
	shipment.db_set("logistics_cod_payment_entry", payment_entry)
	shipment.add_comment("Info", _("Cash on delivery recorded in {0}").format(payment_entry))
	return payment_entry


def invoices_for_delivery_notes(delivery_notes: list[str]) -> set[str]:
	"""Sales Invoices linked to these Delivery Notes, made from them or before them."""
	if not delivery_notes:
		return set()
	invoices = set(
		frappe.get_all(
			"Sales Invoice Item",
			filters={"delivery_note": ("in", delivery_notes), "docstatus": 1},
			pluck="parent",
		)
	)
	invoices.update(
		frappe.get_all(
			"Delivery Note Item",
			filters={"parent": ("in", delivery_notes), "against_sales_invoice": ("is", "set")},
			pluck="against_sales_invoice",
		)
	)
	return invoices


def _cod_mode_of_payment(shipment) -> str | None:
	if not shipment.logistics_carrier_account:
		return None
	return frappe.db.get_value(
		"Logistics Carrier Account", shipment.logistics_carrier_account, "cod_mode_of_payment"
	)


def _make_payment_entry(shipment, mode_of_payment: str) -> str:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

	invoices = _open_invoices(
		invoices_for_delivery_notes(
			[row.delivery_note for row in shipment.shipment_delivery_note if row.delivery_note]
		),
		shipment.delivery_customer,
	)
	if not invoices:
		frappe.throw(
			_("No unpaid Sales Invoice of {0} is linked to this Shipment.").format(shipment.delivery_customer)
		)
	company = invoices[0].company

	amount = flt(shipment.logistics_cod_amount)
	payment = frappe.new_doc("Payment Entry")
	payment.update(
		{
			"payment_type": "Receive",
			"company": company,
			"posting_date": nowdate(),
			"mode_of_payment": mode_of_payment,
			"party_type": "Customer",
			"party": shipment.delivery_customer,
			"paid_from": invoices[0].debit_to,
			"paid_to": get_bank_cash_account(mode_of_payment, company)["account"],
			"paid_amount": amount,
			"received_amount": amount,
			"reference_no": shipment.awb_number or shipment.name,
			"reference_date": nowdate(),
			"remarks": _("Cash on delivery collected by {0} for Shipment {1}").format(
				shipment.logistics_carrier, shipment.name
			),
		}
	)
	for invoice, allocated in _allocate(invoices, amount):
		payment.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": invoice.name,
				"allocated_amount": allocated,
			},
		)
	payment.owner = shipment.owner
	# Made by the carrier's confirmed delivery (secret-checked webhook as Guest, tracking job,
	# or a Stock user refreshing status), not by the session user. ERPNext's Payment Entry
	# checks the session user's access to accounts while validating, so it runs as Administrator.
	with _as_administrator():
		payment.insert()
		payment.submit()
	return payment.name


@contextmanager
def _as_administrator():
	"""Swap only ``session.user``, as Frappe's web forms do: ``frappe.set_user`` would end the session."""
	user = frappe.session.user
	frappe.session.user = "Administrator"
	frappe.local.user_perms = None
	frappe.local.role_permissions = {}
	try:
		yield
	finally:
		frappe.session.user = user
		frappe.local.user_perms = None
		frappe.local.role_permissions = {}


def _open_invoices(names: set[str], customer: str | None) -> list:
	"""Unpaid invoices of the Shipment's customer, oldest first.

	Only one company and only invoices in its currency: one Payment Entry cannot hold more.
	"""
	if not (names and customer):
		return []
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={
			"name": ("in", list(names)),
			"docstatus": 1,
			"customer": customer,
			"outstanding_amount": (">", 0),
		},
		fields=["name", "company", "currency", "debit_to", "outstanding_amount"],
		order_by="posting_date asc, name asc",
	)
	if not invoices:
		return []
	company = invoices[0].company
	currency = frappe.get_cached_value("Company", company, "default_currency")
	return [row for row in invoices if row.company == company and row.currency == currency]


def _allocate(invoices: list, amount: float) -> list[tuple]:
	"""Spread the collected amount over the invoices; any rest stays unallocated (an advance)."""
	allocations = []
	for invoice in invoices:
		if amount <= 0:
			break
		allocated = min(flt(invoice.outstanding_amount), amount)
		allocations.append((invoice, allocated))
		amount -= allocated
	return allocations
