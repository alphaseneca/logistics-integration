// A carrier account shows what its carrier uses: the API fields the carrier's
// driver declares (NCM: API Base URL and API Token), and the webhook only for
// carriers that send status updates to this site.

const CREDENTIALS = ["api_key", "api_token", "api_secret", "api_username", "api_password"];

frappe.ui.form.on("Logistics Carrier Account", {
	setup(frm) {
		setup_pickup_query(frm);
	},
	refresh(frm) {
		setup_pickup_query(frm);
		update_fields_for_carrier(frm);
		setup_secret_controls(frm);
	},
	carrier(frm) {
		if (frm.doc.default_pickup_point) {
			frm.set_value("default_pickup_point", "");
		}
		setup_pickup_query(frm);
		if (frm.doc.carrier === "Nepal Can Move" && !frm.doc.api_base_url) {
			frm.set_value("api_base_url", "https://nepalcanmove.com");
		}
		update_fields_for_carrier(frm);
	},
	is_default(frm) {
		if (frm.doc.is_default && frm.doc.carrier) {
			check_existing_default(frm);
		}
	},
});

function setup_pickup_query(frm) {
	frm.set_query("default_pickup_point", () => {
		return {
			query: "logistics_integration.shipping.pickup_point_query",
			filters: {
				carrier: frm.doc.carrier || "",
			},
		};
	});
}

function check_existing_default(frm) {
	frappe.db
		.get_value(
			"Logistics Carrier Account",
			{ carrier: frm.doc.carrier, is_default: 1, name: ["!=", frm.doc.name || ""] },
			"name"
		)
		.then((r) => {
			if (r && r.message && r.message.name) {
				frappe.msgprint({
					title: __("Default Account Already Exists"),
					indicator: "orange",
					message: __(
						"'{0}' is already the default account for {1}. Another account cannot overtake the default while it is active. Please uncheck 'Is Default Account' on '{0}' first.",
						[
							frappe.utils.escape_html(r.message.name || ""),
							frappe.utils.escape_html(frm.doc.carrier || ""),
						]
					),
				});
				frm.set_value("is_default", 0);
			}
		});
}

function update_fields_for_carrier(frm) {
	if (!frm.doc.carrier) {
		show_fields(frm, null);
		return;
	}
	frappe
		.xcall("logistics_integration.shipping.get_carrier_capabilities", {
			account: frm.is_new() ? null : frm.doc.name,
			carrier: frm.doc.carrier,
		})
		.then((capabilities) => {
			show_fields(frm, capabilities);
			if (!frm.is_new() && capabilities?.webhook_registration) {
				show_webhook_url(frm);
				add_buttons(frm, capabilities);
			}
		});
}

function show_fields(frm, capabilities) {
	const credentials = capabilities?.credentials || [];
	const has_api = Boolean(capabilities?.api);
	frm.toggle_display("api_section", has_api);
	frm.toggle_reqd("api_base_url", has_api);
	CREDENTIALS.forEach((field) => {
		const needed = credentials.includes(field);
		frm.toggle_display(field, needed);
		frm.toggle_reqd(field, needed);
	});
	// Webhook section is only for saved accounts with webhook capabilities
	frm.toggle_display(
		"webhook_section",
		!frm.is_new() && Boolean(capabilities?.webhook_registration)
	);
}

function add_buttons(frm, capabilities) {
	if (capabilities?.api) {
		frm.add_custom_button(__("Test Connection"), () =>
			frappe
				.xcall("logistics_integration.shipping.test_account_connection", {
					account: frm.doc.name,
				})
				.then((result) =>
					frappe.msgprint({
						title: result.success ? __("Connected") : __("Connection Failed"),
						indicator: result.success ? "green" : "red",
						message: frappe.utils.escape_html(result.message || ""),
					})
				)
		);
	}
	if (!capabilities?.webhook_registration) return;

	if (frm.doc.webhook_registered_on) {
		frm.add_custom_button(__("Test Webhook"), () => call_webhook(frm, "test_webhook"));
		frm.add_custom_button(__("Re-Register Webhook"), () =>
			frappe.confirm(
				__("The carrier will update the webhook address on file. Continue?"),
				() => call_webhook(frm, "register_webhook")
			)
		);
		return;
	}

	frm.add_custom_button(__("Register Webhook"), () =>
		frappe.confirm(
			__(
				"The carrier will send status updates to this site, replacing any webhook address set before. Continue?"
			),
			() => call_webhook(frm, "register_webhook")
		)
	);
}

function call_webhook(frm, method) {
	frappe
		.xcall("logistics_integration.shipping." + method, { account: frm.doc.name })
		.then((message) => {
			if (message) {
				frappe.show_alert(
					{ message: frappe.utils.escape_html(message), indicator: "green" },
					7
				);
			}
			frm.reload_doc();
		});
}

// Clean Webhook URL with only the Copy button on saved accounts
function show_webhook_url(frm) {
	if (frm.is_new()) return;
	const field = frm.get_field("webhook_url");
	if (!field || !field.$wrapper) return;
	const $wrapper = field.$wrapper;

	frappe
		.xcall("logistics_integration.shipping.get_webhook_url", { account: frm.doc.name })
		.then((raw_url) => {
			if (!raw_url) {
				$wrapper.html(`
					<div class="form-group" style="margin-bottom: 0;">
						<div class="clearfix">
							<label class="control-label" style="font-weight: var(--weight-medium, 500); font-size: var(--text-sm);">${__(
								"Webhook Endpoint URL"
							)}</label>
						</div>
						<div class="control-input-wrapper" style="margin-top: 4px;">
							<input type="text" class="form-control input-sm text-muted" readonly value="${__(
								"Set Webhook Secret and save to generate URL"
							)}" style="font-style: italic; background-color: var(--control-bg, #f4f5f7);">
						</div>
					</div>
				`);
				return;
			}

			$wrapper.html(`
				<div class="form-group" style="margin-bottom: 0;">
					<div class="clearfix">
						<label class="control-label" style="font-weight: var(--weight-medium, 500); font-size: var(--text-sm);">${__(
							"Webhook Endpoint URL"
						)}</label>
					</div>
					<div class="control-input-wrapper" style="margin-top: 4px;">
						<div class="d-flex align-items-center" style="gap: 6px;">
							<input type="text" class="form-control input-sm font-monospace text-truncate" readonly value="${frappe.utils.escape_html(
								raw_url
							)}" style="font-size: 11px; background-color: var(--control-bg, #f4f5f7); flex: 1;">
							<button class="btn btn-xs btn-default btn-copy-webhook" type="button" title="${__(
								"Copy URL"
							)}" style="height: 28px; padding: 0 10px; display: inline-flex; align-items: center; gap: 4px;">
								<svg class="icon icon-xs" style="width: 12px; height: 12px;"><use href="#icon-copy"></use></svg>
								<span>${__("Copy")}</span>
							</button>
						</div>
					</div>
				</div>
			`);

			$wrapper.find(".btn-copy-webhook").on("click", function () {
				frappe.utils.copy_to_clipboard(raw_url);
				const $btn = $(this);
				$btn.find("span").text(__("Copied!"));
				setTimeout(() => $btn.find("span").text(__("Copy")), 2000);
			});
		})
		.catch(() => $wrapper.empty());
}

function generate_passkey() {
	const bytes = new Uint8Array(32);
	window.crypto.getRandomValues(bytes);
	let binary = "";
	bytes.forEach((b) => {
		binary += String.fromCharCode(b);
	});
	return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// Prominent passkey generator button placed directly alongside input; native eye toggle left intact
function setup_secret_controls(frm) {
	if (frm.is_new()) return;
	const field = frm.get_field("webhook_secret");
	if (!field || !field.$wrapper) return;

	const $input_wrapper = field.$wrapper.find(".control-input-wrapper");
	if (!$input_wrapper.length || $input_wrapper.find(".btn-generate-passkey-prominent").length)
		return;

	const $control_input = $input_wrapper.find(".control-input");
	$control_input.css("flex", "1");

	// Wrap in flex row matching Webhook URL on the right
	$input_wrapper.css({
		display: "flex",
		"align-items": "center",
		gap: "6px",
	});

	const $btn = $(`
		<button class="btn btn-xs btn-default btn-generate-passkey-prominent" type="button" title="${__(
			"Generate new passkey"
		)}" style="height: 28px; width: 32px; flex-shrink: 0; display: inline-flex; align-items: center; justify-content: center; border-radius: var(--border-radius-sm); border: 1px solid var(--border-color); background: var(--control-bg, #f4f5f7);">
			<svg style="width: 14px; height: 14px; display: block;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
				<path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4"/>
			</svg>
		</button>
	`);

	$input_wrapper.append($btn);

	$btn.on("click", (e) => {
		e.preventDefault();
		e.stopPropagation();
		const action = () => {
			const passkey = generate_passkey();
			frm.set_value("webhook_secret", passkey);
			frappe.msgprint({
				title: __("New Secret Generated"),
				indicator: "green",
				message: __(
					"Generated Secret: <br><br><code style='font-size: 13px; font-weight: bold;'>{0}</code><br><br>Click <b>Save</b> to update your Webhook URL.",
					[frappe.utils.escape_html(passkey)]
				),
			});
		};

		if (frm.doc.webhook_secret) {
			frappe.confirm(__("Are you sure you want to generate a new Webhook Secret?"), action);
		} else {
			action();
		}
	});
}
