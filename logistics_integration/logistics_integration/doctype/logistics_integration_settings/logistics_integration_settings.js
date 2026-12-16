frappe.ui.form.on("Logistics Integration Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Sync Branches from NCM"), () =>
			frappe.call({
				method: "logistics_integration.carriers.ncm_branches.sync_ncm_branches",
				freeze: true,
				freeze_message: __("Syncing branches from NCM..."),
				callback: ({ message }) =>
					frappe.msgprint(__("{0} delivery points synced from NCM", [message])),
			})
		);
	},
});
