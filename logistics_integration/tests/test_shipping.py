from unittest.mock import MagicMock, patch

import frappe

from logistics_integration import shipping, tasks, webhooks
from logistics_integration.carriers import get_driver
from logistics_integration.carriers.base import DELIVERED, IN_TRANSIT, TrackingUpdate, normalise_status
from logistics_integration.labels import code128_svg, label_page_size, qr_svg
from logistics_integration.tests.utils import (
	DESTINATION,
	NCM_ACCOUNT,
	ORIGIN,
	PATHAO_ACCOUNT,
	LogisticsTestCase,
	company,
	make_customer,
	make_shipment,
	make_user,
)


def api_response(payload, status=200):
	response = MagicMock(ok=status < 400, status_code=status, text=str(payload))
	response.json.return_value = payload
	return response


class TestNCM(LogisticsTestCase):
	def test_ncm_documented_statuses(self):
		# The statuses in NCM's API and webhook documents; only "Delivered" ends a shipment.
		for status in (
			"Pickup Order Created",
			"Sent for Pickup",
			"Pickup Complete",
			"Dispatched",
			"Arrived",
			"Sent for Delivery",
			"Not Delivered",
		):
			self.assertEqual(normalise_status(status), IN_TRANSIT, status)
		self.assertEqual(normalise_status("Delivered"), DELIVERED)
		self.assertEqual(normalise_status("delivered"), DELIVERED)

	def test_ncm_booking_and_guards(self):
		draft = make_shipment(submit=False)
		self.assertEqual(
			(draft.logistics_carrier, draft.logistics_origin_point, draft.logistics_destination_point),
			("Nepal Can Move", ORIGIN, DESTINATION),
		)
		self.assertRaises(frappe.ValidationError, shipping.book_shipment, draft.name)

		shipment = make_shipment(logistics_cod_amount=2500)
		with patch(
			"logistics_integration.carriers.ncm.requests.request",
			return_value=api_response({"Message": "Order Successfully Created", "orderid": 747}),
		) as request:
			shipping.book_shipment(shipment.name)

		payload = request.call_args.kwargs["json"]
		self.assertEqual((payload["fbranch"], payload["branch"]), ("NAYA THIMI", "NAGARKOT"))
		self.assertEqual((payload["cod_charge"], payload["phone"]), (2500, "9800000000"))
		shipment.reload()
		self.assertEqual((shipment.awb_number, shipment.status), ("747", "Booked"))
		self.assertEqual(shipment.tracking_url, "https://nepalcanmove.com/track/747")
		self.assertRaises(frappe.ValidationError, shipping.book_shipment, shipment.name)

		unbooked = make_shipment()
		with patch(
			"logistics_integration.carriers.ncm.requests.request",
			return_value=api_response({"detail": "Invalid token"}, status=401),
		):
			with self.assertRaises(frappe.ValidationError) as err_ctx:
				shipping.book_shipment(unbooked.name)
			self.assertNotIn("Invalid token", str(err_ctx.exception))
		self.assertFalse(frappe.db.get_value("Shipment", unbooked.name, "awb_number"))

		bad_json = MagicMock(ok=True, status_code=200, text="<html>bad</html>")
		bad_json.json.side_effect = ValueError("No JSON")
		with patch("logistics_integration.carriers.ncm.requests.request", return_value=bad_json):
			self.assertRaises(frappe.ValidationError, shipping.book_shipment, unbooked.name)

		redirect_resp = MagicMock(ok=False, status_code=302, text="")
		with patch("logistics_integration.carriers.ncm.requests.request", return_value=redirect_resp):
			self.assertRaises(frappe.ValidationError, shipping.book_shipment, unbooked.name)

		self.assertRaises(frappe.ValidationError, shipping.book_shipment, unbooked.name, awb_number="   ")

		elsewhere = make_shipment()
		elsewhere.db_set({"awb_number": "EXT-1", "service_provider": "Other Courier"})
		self.assertRaises(frappe.ValidationError, shipping.refresh_tracking, elsewhere.name)

		no_account = make_shipment(account=None)
		no_account.db_set("logistics_carrier_account", None)
		self.assertRaises(frappe.ValidationError, shipping.get_shipping_rate, no_account.name)

	def test_ncm_tracking_and_batch_sync_job(self):
		first, second = make_shipment(), make_shipment()
		for shipment, awb in ((first, "4041"), (second, "3841")):
			shipment.db_set(
				{
					"awb_number": awb,
					"tracking_status": "In Progress",
					"service_provider": shipment.logistics_carrier,
				}
			)
		frappe.db.set_single_value("Logistics Integration Settings", "tracking_sync_interval", 1)
		frappe.cache.delete_value(tasks.LAST_SYNC_KEY)
		statuses = {"result": {"4041": "Pickup Order Created", "3841": "Delivered"}, "errors": [4042]}
		with (
			patch(
				"logistics_integration.carriers.ncm.requests.request", return_value=api_response(statuses)
			) as request,
			patch("frappe.db.commit"),
		):
			tasks.sync_open_shipments()
		self.assertEqual(sorted(request.call_args.kwargs["json"]["orders"]), [3841, 4041])
		self.assertEqual(frappe.db.get_value("Shipment", second.name, "status"), "Completed")
		self.assertEqual(
			frappe.db.get_value("Shipment", first.name, "logistics_carrier_status"), "Pickup Order Created"
		)

		details = {
			"orderid": 4041,
			"last_delivery_status": "Delivered",
			"payment_status": "Completed",
		}
		with patch("logistics_integration.carriers.ncm.requests.request", return_value=api_response(details)):
			self.assertEqual(shipping.refresh_tracking(first.name)["tracking_status"], DELIVERED)
		self.assertEqual(frappe.db.get_value("Shipment", first.name, "status"), "Completed")

		first.reload()
		self.assertFalse(
			shipping.apply_tracking_update(
				first,
				TrackingUpdate(carrier_status="In Transit", tracking_status="In Progress"),
			)
			if hasattr(shipping, "TrackingUpdate")
			else shipping.apply_tracking_update(
				first,
				__import__("logistics_integration.carriers.base", fromlist=["TrackingUpdate"]).TrackingUpdate(
					carrier_status="In Transit", tracking_status="In Progress"
				),
			)
		)
		self.assertEqual(frappe.db.get_value("Shipment", first.name, "tracking_status"), DELIVERED)

		with patch(
			"logistics_integration.tasks.get_driver", side_effect=frappe.ValidationError("bad driver")
		):
			frappe.cache.delete_value(tasks.LAST_SYNC_KEY)
			tasks.sync_open_shipments()

	def test_ncm_redirect_and_cancel_booking(self):
		shipment = make_shipment()
		shipment.db_set({"awb_number": "747", "tracking_status": "In Progress"})
		point = frappe.get_doc(
			{
				"doctype": "Logistics Delivery Point",
				"point_name": "_Test Pokhara Redirect",
				"point_type": "Branch / Station",
				"is_active": 1,
				"carrier": "Nepal Can Move",
				"carrier_location_code": "5",
				"carrier_location_name": "POKHARA",
			}
		).insert(ignore_permissions=True)
		with patch(
			"logistics_integration.carriers.ncm.requests.request",
			return_value=api_response({"message": "Order redirected successfully", "order": 747}),
		) as request:
			shipping.redirect_shipment(shipment.name, point.name, phone="9841234567")
		self.assertEqual(
			(request.call_args.kwargs["json"]["pk"], request.call_args.kwargs["json"]["destination"]),
			(747, 5),
		)

		with patch(
			"logistics_integration.carriers.ncm.requests.request",
			return_value=api_response({"message": "Order marked for return successfully", "order": 747}),
		) as request:
			shipping.cancel_booking(shipment.name, "Customer refused")
		self.assertEqual(request.call_args.kwargs["json"], {"pk": 747, "comment": "Customer refused"})
		comment = frappe.db.get_value(
			"Comment",
			{"reference_doctype": "Shipment", "reference_name": shipment.name, "comment_type": "Info"},
			"content",
		)
		self.assertIn("Return requested: Customer refused", comment)

		shipment.db_set({"delivery_to": "", "delivery_customer": "", "delivery_address_name": ""})
		self.assertRaises(frappe.ValidationError, shipping.redirect_shipment, shipment.name, DESTINATION)


class CashOnDeliveryTestCase(LogisticsTestCase):
	def _item(self):
		code = "_Test Logistics COD Item"
		if not frappe.db.exists("Item", code):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_group": "All Item Groups",
					"stock_uom": "Nos",
					"is_stock_item": 0,
				}
			).insert(ignore_permissions=True)
		return code

	def _invoice(self, qty=1):
		invoice = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": make_customer(),
				"company": company(),
				"items": [{"item_code": self._item(), "qty": qty, "rate": 500}],
			}
		)
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		return invoice

	def _note_from_invoice(self, invoice, qty):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_delivery_note

		note = make_delivery_note(invoice.name)
		note.items[0].qty = qty
		note.insert(ignore_permissions=True)
		note.submit()
		return note.name


class TestCashOnDelivery(CashOnDeliveryTestCase):
	def test_invoice_first_delivery_note_is_collected(self):
		invoice = self._invoice()
		note = self._note_from_invoice(invoice, 1)
		self.assertEqual(shipping.outstanding_for_delivery_notes([note]), 500)

	def test_invoice_split_over_shipments_is_capped_per_shipment(self):
		invoice = self._invoice(qty=2)
		first = self._note_from_invoice(invoice, 1)
		self.assertEqual(invoice.outstanding_amount, 1000)
		self.assertEqual(shipping.outstanding_for_delivery_notes([first]), 500)

	def test_delivery_note_first_is_collected(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		note = frappe.get_doc(
			{
				"doctype": "Delivery Note",
				"customer": make_customer(),
				"company": company(),
				"items": [{"item_code": self._item(), "qty": 1, "rate": 500}],
			}
		)
		note.insert(ignore_permissions=True)
		note.submit()
		invoice = make_sales_invoice(note.name)
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		self.assertEqual(shipping.outstanding_for_delivery_notes([note.name]), 500)


class TestCashOnDeliveryCollection(CashOnDeliveryTestCase):
	"""A confirmed delivery pays the invoices into the courier's clearing account."""

	def _clearing_mode(self):
		abbr = frappe.get_cached_value("Company", company(), "abbr")
		account = f"_Test Cash with Courier - {abbr}"
		if not frappe.db.exists("Account", account):
			parent = frappe.db.get_value(
				"Account", {"company": company(), "account_name": "Current Assets", "is_group": 1}
			)
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test Cash with Courier",
					"company": company(),
					"parent_account": parent,
					"account_type": "Cash",
				}
			).insert(ignore_permissions=True)
		mode = "_Test Courier COD"
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": mode,
					"type": "Cash",
					"accounts": [{"company": company(), "default_account": account}],
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Logistics Carrier Account", NCM_ACCOUNT, "cod_mode_of_payment", mode)
		return mode, account

	def _delivered_shipment(self, invoice, qty=1):
		note = self._note_from_invoice(invoice, qty)
		shipment = make_shipment(
			delivery_customer=invoice.customer,
			shipment_delivery_note=[{"delivery_note": note}],
			awb_number="COD-1",
		)
		update = TrackingUpdate(carrier_status="Delivered", tracking_status=DELIVERED)
		shipping.apply_tracking_update(shipment, update)
		return shipment

	def test_confirmed_delivery_pays_invoice_into_clearing_account(self):
		mode, account = self._clearing_mode()
		invoice = self._invoice()
		shipment = self._delivered_shipment(invoice)

		payment_entry = frappe.db.get_value("Shipment", shipment.name, "logistics_cod_payment_entry")
		payment = frappe.get_doc("Payment Entry", payment_entry)
		self.assertEqual(payment.docstatus, 1)
		self.assertEqual((payment.mode_of_payment, payment.paid_to), (mode, account))
		self.assertEqual(payment.paid_amount, 500)
		self.assertEqual(payment.references[0].reference_name, invoice.name)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount"), 0)

	def test_delivery_reported_by_guest_webhook_is_recorded(self):
		# The courier's webhook runs as Guest, who has no access to accounts.
		self._clearing_mode()
		invoice = self._invoice()
		note = self._note_from_invoice(invoice, 1)
		shipment = make_shipment(
			delivery_customer=invoice.customer, shipment_delivery_note=[{"delivery_note": note}]
		)
		frappe.set_user("Guest")
		update = TrackingUpdate(carrier_status="Delivered", tracking_status=DELIVERED)
		shipping.apply_tracking_update(shipment, update)
		self.assertEqual(frappe.session.user, "Guest")
		frappe.set_user("Administrator")
		payment_entry = frappe.db.get_value("Shipment", shipment.name, "logistics_cod_payment_entry")
		self.assertTrue(payment_entry)
		self.assertEqual(frappe.db.get_value("Payment Entry", payment_entry, "owner"), shipment.owner)

	def test_second_delivered_report_records_nothing_more(self):
		self._clearing_mode()
		shipment = self._delivered_shipment(self._invoice())
		shipment.reload()
		from logistics_integration.cash_on_delivery import record_cod_collection

		self.assertIsNone(record_cod_collection(shipment))
		self.assertEqual(frappe.db.count("Payment Entry", {"reference_no": "COD-1", "docstatus": 1}), 1)

	def test_without_cod_mode_of_payment_nothing_is_recorded(self):
		frappe.db.set_value("Logistics Carrier Account", NCM_ACCOUNT, "cod_mode_of_payment", None)
		invoice = self._invoice()
		shipment = self._delivered_shipment(invoice)
		self.assertFalse(frappe.db.get_value("Shipment", shipment.name, "logistics_cod_payment_entry"))
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount"), 500)

	def test_status_before_delivery_records_nothing(self):
		self._clearing_mode()
		invoice = self._invoice()
		note = self._note_from_invoice(invoice, 1)
		shipment = make_shipment(
			delivery_customer=invoice.customer, shipment_delivery_note=[{"delivery_note": note}]
		)
		update = TrackingUpdate(carrier_status="Sent for Delivery", tracking_status=IN_TRANSIT)
		shipping.apply_tracking_update(shipment, update)
		self.assertFalse(frappe.db.get_value("Shipment", shipment.name, "logistics_cod_payment_entry"))
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount"), 500)

	def test_failed_payment_keeps_the_delivered_status(self):
		# A mode of payment without an account for the company: the Payment Entry cannot be made.
		mode = "_Test Courier COD Without Account"
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mode, "type": "Cash"}).insert(
				ignore_permissions=True
			)
		frappe.db.set_value("Logistics Carrier Account", NCM_ACCOUNT, "cod_mode_of_payment", mode)
		shipment = self._delivered_shipment(self._invoice())
		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "tracking_status"), DELIVERED)
		self.assertFalse(frappe.db.get_value("Shipment", shipment.name, "logistics_cod_payment_entry"))


class TestCarrierGuardsAndSecurity(LogisticsTestCase):
	def test_manual_carrier_awb_without_api_calls(self):
		shipment = make_shipment(account=PATHAO_ACCOUNT)
		self.assertRaises(frappe.ValidationError, shipping.book_shipment, shipment.name)
		with patch("requests.request") as request, patch("requests.post") as post:
			shipping.book_shipment(shipment.name, awb_number=" P-1001 ")
			self.assertFalse(shipping.test_account_connection(PATHAO_ACCOUNT)["success"])
		request.assert_not_called()
		post.assert_not_called()
		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "awb_number"), "P-1001")

		ncm_no_url = frappe.get_doc(
			{
				"doctype": "Logistics Carrier Account",
				"account_name": "_Test NCM no URL",
				"carrier": "Nepal Can Move",
			}
		)
		self.assertRaises(frappe.ValidationError, ncm_no_url.insert)

	def test_carrier_account_ssrf_and_tracking_url_xss(self):
		for bad_url in (
			"http://carrier.example.test",
			"file:///etc/passwd",
			"https://169.254.169.254",
			"https://127.0.0.1:8000",
		):
			account = frappe.get_doc(
				{
					"doctype": "Logistics Carrier Account",
					"account_name": f"_Test Bad URL {bad_url}",
					"carrier": "Nepal Can Move",
					"api_base_url": bad_url,
				}
			)
			self.assertRaises(frappe.ValidationError, account.insert)

		driver = get_driver(NCM_ACCOUNT)
		driver.base_url = "http://169.254.169.254"
		with patch("logistics_integration.carriers.ncm.requests.request") as req:
			self.assertRaises(frappe.ValidationError, driver.list_branches)
		req.assert_not_called()

		carrier = frappe.get_doc("Logistics Carrier", "Nepal Can Move")
		carrier.tracking_url_template = "javascript:alert(1)//{awb}"
		self.assertRaises(frappe.ValidationError, carrier.validate)

		short_secret_acc = frappe.get_doc(
			{
				"doctype": "Logistics Carrier Account",
				"account_name": "_Test Short Secret Account",
				"carrier": "Nepal Can Move",
				"api_base_url": "https://carrier.example.test",
				"webhook_secret": "too-short",
			}
		)
		self.assertRaises(frappe.ValidationError, short_secret_acc.insert)

		existing_secret = frappe.get_doc("Logistics Carrier Account", NCM_ACCOUNT).get_password(
			"webhook_secret"
		)
		dup_secret_acc = frappe.get_doc(
			{
				"doctype": "Logistics Carrier Account",
				"account_name": "_Test Dup Secret Account",
				"carrier": "Nepal Can Move",
				"api_base_url": "https://carrier.example.test",
				"webhook_secret": existing_secret,
			}
		)
		self.assertRaises(frappe.ValidationError, dup_secret_acc.insert)

	def test_shipping_permissions_follow_erpnext_stock_roles(self):
		shipment = make_shipment()
		frappe.set_user(make_user("logistics.outsider@example.com", roles=["Sales User"]))
		self.assertRaises(frappe.PermissionError, shipping.book_shipment, shipment.name)
		self.assertRaises(frappe.PermissionError, shipping.get_carrier_capabilities, carrier="Nepal Can Move")

		frappe.set_user(make_user("logistics.stock.user@example.com", roles=["Stock User"]))
		self.assertTrue(frappe.has_permission("Logistics Carrier Account", "read"))
		self.assertFalse(frappe.has_permission("Logistics Carrier Account", "write"))

		frappe.set_user(make_user("logistics.stock.manager@example.com", roles=["Stock Manager"]))
		self.assertTrue(frappe.has_permission("Shipment", "submit"))
		self.assertTrue(frappe.has_permission("Logistics Carrier Account", "write"))
		meta = frappe.get_meta("Logistics Carrier Account")
		self.assertEqual(meta.get_field("api_key").permlevel, 1)
		self.assertEqual(meta.get_field("api_username").permlevel, 1)


class TestLabelAndWebhook(LogisticsTestCase):
	def _call(self, secret, payload):
		frappe.local.form_dict = frappe._dict(payload, secret=secret)
		with patch("frappe.get_request_header", return_value=None):
			return webhooks.ncm()

	def test_label_svg_size_and_xss_escaping(self):
		self.assertIn("<svg", code128_svg("747"))
		self.assertIn("<svg", qr_svg("https://example.com"))
		settings = frappe.get_single("Logistics Integration Settings")
		settings.update({"label_size": "Custom", "label_width": 80, "label_height": 120})
		self.assertEqual(label_page_size(settings), "80mm 120mm")

		shipment = make_shipment(logistics_cod_amount=100)
		xss = "<script>alert(1)</script>"
		shipment.db_set(
			{
				"awb_number": f"747{xss}",
				"delivery_to": f"Alice{xss}",
				"description_of_content": f"Phone{xss}",
				"kataho_code": f"KTH{xss}",
				"delivery_address": f"Ward 4<br>Bhaktapur{xss}",
				"tracking_url": "https://nepalcanmove.com/track/747",
			}
		)
		frappe.db.set_single_value("Logistics Integration Settings", "label_footer", f"Thanks{xss}")
		html = frappe.get_print("Shipment", shipment.name, "Logistics Shipping Label")
		self.assertNotIn(xss, html)
		self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
		self.assertIn("Ward 4<br>Bhaktapur", html)
		pf_json = frappe.read_file(
			frappe.get_app_path(
				"logistics_integration",
				"logistics_integration",
				"print_format",
				"logistics_shipping_label",
				"logistics_shipping_label.json",
			)
		)
		pf_html = frappe.read_file(
			frappe.get_app_path(
				"logistics_integration",
				"logistics_integration",
				"print_format",
				"logistics_shipping_label",
				"logistics_shipping_label.html",
			)
		)
		self.assertEqual(frappe.parse_json(pf_json)["html"].strip(), pf_html.strip())

	def test_webhook_registration_and_test(self):
		from frappe.utils.password import remove_encrypted_password

		remove_encrypted_password("Logistics Carrier Account", NCM_ACCOUNT, "webhook_secret")
		saved = api_response({"success": True, "message": "Webhook URLs updated successfully!"})
		tested = api_response({"success": True, "status_code": 200, "response": "OK"})
		with (
			patch("logistics_integration.carriers.ncm.requests.request", side_effect=[saved, tested]) as req,
			patch("frappe.db.commit") as commit,
		):
			shipping.register_webhook(NCM_ACCOUNT)
		commit.assert_called_once()
		register, _test = req.call_args_list
		secret = frappe.get_doc("Logistics Carrier Account", NCM_ACCOUNT).get_password("webhook_secret")
		self.assertGreaterEqual(len(secret), 32)
		self.assertTrue(register.kwargs["json"]["webhook_url"].endswith(f"?secret={secret}"))
		self.assertTrue(
			frappe.db.get_value("Logistics Carrier Account", NCM_ACCOUNT, "webhook_registered_on")
		)

		failed = api_response({"success": False, "error": "Request timed out."})
		with patch("logistics_integration.carriers.ncm.requests.request", side_effect=[saved, failed]):
			self.assertRaises(frappe.ValidationError, shipping.register_webhook, NCM_ACCOUNT)
		self.assertRaises(frappe.ValidationError, shipping.register_webhook, PATHAO_ACCOUNT)

	def test_webhook_auth_scoping_and_updates(self):
		from frappe.utils.password import get_decrypted_password

		ncm_secret = get_decrypted_password("Logistics Carrier Account", NCM_ACCOUNT, "webhook_secret")
		self.assertRaises(frappe.AuthenticationError, self._call, "wrong", {"order_id": "1"})

		shipment = make_shipment()
		shipment.db_set({"awb_number": "9002", "tracking_status": "In Progress"})
		frappe.set_user("Guest")
		res = self._call(ncm_secret, {"order_ids": "9002", "status": "Delivered"})
		self.assertEqual(res["updated"], 1)
		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "tracking_status"), "Delivered")
		self.assertRaises(
			frappe.ValidationError, self._call, ncm_secret, {"order_ids": {"bad": 1}, "status": "Delivered"}
		)

		frappe.set_user("Administrator")
		other_account = frappe.get_doc(
			{
				"doctype": "Logistics Carrier Account",
				"account_name": "_Test Second NCM Account",
				"carrier": "Nepal Can Move",
				"api_base_url": "https://carrier.example.test",
				"webhook_secret": "test-webhook-secret-second-ncm-00099",
			}
		).insert(ignore_permissions=True)
		other_shipment = make_shipment(account=other_account.name)
		other_shipment.db_set({"awb_number": "9003", "tracking_status": "In Progress"})
		res = self._call(ncm_secret, {"order_id": "9003", "status": "Delivered"})
		self.assertEqual(res["updated"], 0)
		self.assertEqual(
			frappe.db.get_value("Shipment", other_shipment.name, "tracking_status"), "In Progress"
		)
