const CARRIER_METHOD = "logistics_integration.shipping.";

frappe.ui.form.on("Shipment", {
	setup(frm) {
		frm.set_query("logistics_origin_point", () => ({ filters: { is_active: 1 } }));
		frm.set_query("logistics_destination_point", () => ({ filters: { is_active: 1 } }));
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1 || !frm.doc.logistics_carrier_account) return;
		// Booked through another shipping app: its own buttons apply.
		const booked_elsewhere =
			(frm.doc.awb_number || frm.doc.shipment_id) &&
			frm.doc.service_provider &&
			frm.doc.service_provider !== frm.doc.logistics_carrier;
		if (booked_elsewhere) return;

		frappe.call({
			method: CARRIER_METHOD + "get_carrier_capabilities",
			args: { account: frm.doc.logistics_carrier_account },
			callback: ({ message: can }) => add_carrier_buttons(frm, can || {}),
		});
	},
});

function carrier_call(frm, method, args, message) {
	return frappe.call({
		method: CARRIER_METHOD + method,
		args: Object.assign({ shipment: frm.doc.name }, args),
		freeze: true,
		callback: () => {
			if (message) frappe.show_alert({ message, indicator: "green" });
			frm.reload_doc();
		},
	});
}

function add_carrier_buttons(frm, can) {
	const group = __("Carrier");
	const booked = Boolean(frm.doc.awb_number);

	if (!booked) {
		if (can.booking) {
			frm.add_custom_button(
				__("Book with {0}", [frm.doc.logistics_carrier]),
				() => carrier_call(frm, "book_shipment", {}, __("Booked")),
				group
			);
		} else {
			frm.add_custom_button(
				__("Record AWB"),
				() =>
					frappe.prompt(
						{
							fieldname: "awb_number",
							fieldtype: "Data",
							label: __("AWB Number"),
							reqd: 1,
						},
						({ awb_number }) =>
							carrier_call(frm, "book_shipment", { awb_number }, __("AWB recorded")),
						__("Record AWB")
					),
				group
			);
		}
		if (can.rates) {
			frm.add_custom_button(
				__("Get Rate"),
				() =>
					frappe.call({
						method: CARRIER_METHOD + "get_shipping_rate",
						args: { shipment: frm.doc.name },
						callback: ({ message }) =>
							frappe.msgprint(
								__("Delivery charge: {0}", [format_currency(message)])
							),
					}),
				group
			);
		}
		return;
	}

	if (frm.doc.tracking_url && /^https?:\/\//i.test(frm.doc.tracking_url)) {
		frm.add_custom_button(
			__("Open Tracking"),
			() => window.open(frm.doc.tracking_url, "_blank", "noopener,noreferrer"),
			group
		);
	}
	frm.add_custom_button(
		__("Print Label"),
		() => frappe.utils.print("Shipment", frm.doc.name, "Logistics Shipping Label"),
		group
	);
	if (can.tracking) {
		frm.add_custom_button(
			__("Refresh Status"),
			() => carrier_call(frm, "refresh_tracking", {}),
			group
		);
	}
	if (can.comments) {
		frm.add_custom_button(
			__("Message Carrier"),
			() =>
				frappe.prompt(
					{
						fieldname: "comment",
						fieldtype: "Small Text",
						label: __("Message"),
						reqd: 1,
					},
					({ comment }) =>
						carrier_call(frm, "add_carrier_comment", { comment }, __("Sent")),
					__("Message Carrier")
				),
			group
		);
	}
	if (can.redirection) {
		frm.add_custom_button(
			__("Redirect"),
			() =>
				frappe.prompt(
					[
						{
							fieldname: "delivery_point",
							fieldtype: "Link",
							options: "Logistics Delivery Point",
							label: __("New Delivery Point"),
							get_query: () => ({
								filters: { is_active: 1, carrier: frm.doc.logistics_carrier },
							}),
							reqd: 1,
						},
						{ fieldname: "phone", fieldtype: "Data", label: __("New Phone") },
						{
							fieldname: "receiver_name",
							fieldtype: "Data",
							label: __("Recipient Name"),
						},
						{
							fieldname: "address",
							fieldtype: "Small Text",
							label: __("New Delivery Address"),
						},
					],
					(values) =>
						carrier_call(frm, "redirect_shipment", values, __("Redirect requested")),
					__("Redirect Shipment")
				),
			group
		);
	}
	if (can.cancellation) {
		frm.add_custom_button(
			__("Request Return"),
			() =>
				frappe.prompt(
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
					({ reason }) =>
						carrier_call(frm, "cancel_booking", { reason }, __("Return requested")),
					__("Request Return")
				),
			group
		);
	}
}
