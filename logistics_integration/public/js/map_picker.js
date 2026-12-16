// Location picker. Search by place name (suggestions as you type), plus code, or
// (when Kataho is set up) Kataho code; or click the map. The chosen point is
// resolved on the server: tole, local level and ward, district and province from
// the administrative boundaries around it, its plus code, and the nearest hub.
// The resolved location is passed to `callback`.

frappe.provide("logistics");

logistics.pick_location = function ({ kataho_code, latitude, longitude, callback } = {}) {
	const boot = frappe.boot.logistics || {};
	const settings = boot.map || {};
	const modes = [
		{
			value: "place",
			label: __("Place"),
			placeholder: __("Search a village, tole, city or landmark"),
			hint: __(
				"Type the name of a village, tole, city or landmark and choose it from the list. Add the district to narrow the results."
			),
		},
		{
			value: "plus_code",
			label: __("Plus Code"),
			placeholder: __("Enter a plus code, e.g. 7MV6JJ47+9F or JJ47+9F"),
			hint: __(
				"Enter a full or short plus code and press Enter. A short code is found near the area shown on the map."
			),
		},
		boot.kataho && {
			value: "kataho_code",
			label: __("Kataho Code"),
			placeholder: __("Enter a Kataho code"),
			hint: __("Enter the Kataho code and press Enter."),
		},
	].filter(Boolean);
	let mode = modes[0];
	let location = null;
	let map = null;
	let marker = null;
	let suggestions = [];
	let pending = null;
	let request = 0;

	const dialog = new frappe.ui.Dialog({
		title: __("Pick Location"),
		fields: [
			{ fieldname: "search", fieldtype: "HTML" },
			{ fieldname: "map", fieldtype: "HTML" },
			{ fieldname: "summary", fieldtype: "HTML" },
		],
		primary_action_label: __("Use Location"),
		primary_action() {
			if (!location) {
				frappe.msgprint(__("Search for the place or click it on the map."));
				return;
			}
			dialog.hide();
			callback && callback(location);
		},
	});

	const $search = $(`
		<div class="logistics-map-search mb-3">
			<div class="d-flex flex-wrap mb-2" style="gap: var(--margin-xs);"></div>
			<div style="position: relative;">
				<span class="text-muted" style="position: absolute; left: 10px; top: 50%; transform: translateY(-50%); pointer-events: none; z-index: 2; display: flex;">
					${frappe.utils.icon("search", "sm")}
				</span>
				<input type="search" class="form-control" autocomplete="off" style="padding-left: 32px;">
			</div>
			<div class="logistics-map-results mt-2"></div>
		</div>
	`).appendTo(dialog.fields_dict.search.$wrapper);
	const $modes = $search.children().first();
	const $query = $search.find("input");
	const $results = $search.find(".logistics-map-results");

	modes.forEach((m) =>
		$(`<button type="button" class="btn btn-xs"></button>`)
			.text(m.label)
			.attr("data-mode", m.value)
			.on("click", () => set_mode(m))
			.appendTo($modes)
	);

	function set_mode(m) {
		mode = m;
		$modes.find("button").each((_, button) =>
			$(button)
				.toggleClass("btn-primary", button.dataset.mode === m.value)
				.toggleClass("btn-default", button.dataset.mode !== m.value)
		);
		$query.attr("placeholder", m.placeholder).val("").trigger("focus");
		if (!location) render_hint();
		show_results([]);
	}

	$query.on("input", () => {
		if (mode.value !== "place") return;
		clearTimeout(pending);
		pending = setTimeout(search, 350);
	});
	$query.on("keydown", (e) => {
		if (e.key !== "Enter") return;
		e.preventDefault();
		const value = ($query.val() || "").trim();
		if (mode.value === "place") {
			if (suggestions.length) pick(suggestions[0]);
		} else if (mode.value === "plus_code" && value) {
			const centre = map && map.getCenter();
			locate({
				plus_code: value,
				near_latitude: centre ? centre.lat : settings.lat,
				near_longitude: centre ? centre.lng : settings.lng,
			});
		} else if (mode.value === "kataho_code" && value) {
			locate({ kataho_code: value });
		}
	});

	function search() {
		const query = ($query.val() || "").trim();
		if (query.length < 3) return show_results([]);
		// Answers can arrive out of order; only the latest one is shown.
		const current = ++request;
		frappe
			.xcall("logistics_integration.geo.locations.search_places", { query })
			.then((places) => current === request && show_results(places || [], query));
	}

	function show_results(places, query) {
		suggestions = places;
		$results.empty();
		if (!places.length) {
			if (query)
				$results.html(
					`<p class="text-muted small mb-0">${__(
						"No places found. Try other words or click the map."
					)}</p>`
				);
			return;
		}
		const $list = $(`<div class="list-group"></div>`).appendTo($results);
		places.forEach((place) =>
			$(
				`<button type="button" class="list-group-item list-group-item-action small"></button>`
			)
				.text(place.label)
				.on("click", () => pick(place))
				.appendTo($list)
		);
	}

	function pick(place) {
		show_results([]);
		$query.val(place.label);
		// The address comes from the boundaries around the chosen point.
		locate({ latitude: place.latitude, longitude: place.longitude, place_name: place.name });
	}

	function locate(args) {
		frappe.call({
			method: "logistics_integration.geo.locations.locate",
			args,
			freeze: true,
			callback: ({ message }) => message && show(message),
		});
	}

	function show(result) {
		location = result;
		render_summary(result);
		const point = [result.latitude, result.longitude];
		marker ? marker.setLatLng(point) : (marker = L.marker(point).addTo(map));
		map.setView(point, Math.max(map.getZoom(), 16));
	}

	function render_hint() {
		dialog.fields_dict.summary.$wrapper.html(
			`<p class="text-muted small mt-3 mb-0">${frappe.utils.escape_html(mode.hint)}</p>`
		);
	}

	function render_summary(result) {
		const area = [result.municipality, result.district, result.province].filter(Boolean);
		const codes = [
			[__("Plus Code"), result.plus_code],
			boot.kataho && [__("Kataho Code"), result.kataho_code],
			[__("Delivery Point"), result.delivery_point],
		].filter((row) => row && row[1]);
		const e = frappe.utils.escape_html;
		dialog.fields_dict.summary.$wrapper.html(`
			<div class="logistics-map-summary mt-3">
				<div class="text-base font-weight-bold">${e(result.address_line1 || __("Selected point"))}</div>
				<div class="text-muted small">${area.map(e).join(" · ") || "-"}</div>
				<div class="d-flex flex-wrap small mt-1" style="gap: var(--margin-md);">${codes
					.map(
						([label, value]) =>
							`<span class="text-muted">${label} <span class="text-body">${e(
								value
							)}</span></span>`
					)
					.join("")}</div>
			</div>
		`);
	}

	function make_map() {
		const el = $(`<div class="logistics-map"></div>`)
			.css({ height: "260px", borderRadius: "var(--border-radius-md)" })
			.appendTo(dialog.fields_dict.map.$wrapper)[0];
		map = L.map(el).setView(
			[latitude || settings.lat, longitude || settings.lng],
			settings.zoom || 13
		);
		L.tileLayer(settings.tile_url, {
			attribution: frappe.utils.escape_html(settings.attribution || ""),
		}).addTo(map);
		map.on("click", (e) => locate({ latitude: e.latlng.lat, longitude: e.latlng.lng }));
		// The dialog animates open; the map measures its size once it is visible.
		setTimeout(() => map.invalidateSize(), 300);
		if (kataho_code && boot.kataho) locate({ kataho_code });
		else if (latitude && longitude) locate({ latitude, longitude });
	}

	// Both this dialog and the one it opens over reserve the scrollbar's space, so
	// they centre alike whether or not either scrolls (macOS "always show scroll bars").
	dialog.$wrapper.css("scrollbar-gutter", "stable");
	dialog.show();
	set_mode(mode);
	// Leaflet is loaded on demand, as Frappe's own Geolocation field does.
	Promise.all([frappe.require("leaflet.bundle.js"), frappe.require("leaflet.bundle.css")]).then(
		make_map
	);
};
