frappe.listview_settings["Logistics Delivery Point"] = {
	onload(listview) {
		if (!frappe.model.can_create("Logistics Delivery Point")) return;
		listview.page.add_inner_button(__("Sync Delivery Points"), () => {
			frappe.call({
				method: "logistics_integration.carriers.sync_all_delivery_points",
				freeze: true,
				freeze_message: __("Syncing delivery points from all configured carriers..."),
				callback(r) {
					if (!r.exc) {
						frappe.show_alert({
							message: __("Synced {0} delivery points from active carriers.", [
								r.message || 0,
							]),
							indicator: "green",
						});
						listview.refresh();
					}
				},
			});
		});
	},
};
