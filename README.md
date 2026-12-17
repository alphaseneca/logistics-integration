# Logistics Integration

Courier integration for ERPNext v16 in Nepal. Carriers are booked, tracked and
labelled from ERPNext's own **Shipment** document; addresses are located by
Kataho code and matched to the nearest carrier hub.

## Features

- **Carriers on the standard Shipment**: book, track, rate, redirect, return and
  message the carrier from the Shipment form. AWB, tracking link and status are
  written to Shipment's own fields.
- **Carrier drivers**: Nepal Can Move (NCM) through its vendor API; Pathao and Upaya
  by recording the courier's own consignment number, until their official APIs are
  implemented. Other apps can add drivers. See [docs/carriers.md](docs/carriers.md).
- **Locations**: an address is placed by map pin or, with a Kataho API key, by
  Kataho code, and matched to the nearest **Logistics Delivery Point** (carrier hub).
  Its local level, type and district come from Nepal's official local level
  boundaries, synced into **Logistics Local Level**.
- **Logistics Delivery Points**: carrier hubs with carrier codes/names and internal
  pickup points, synced from NCM's branch API or entered by hand.
- **AWB label**: printable label with Code 128 barcode, navigation QR code and
  COD amount, in any page size.
- **Tracking**: scheduled status sync and a signed NCM webhook.

## Requirements

- Frappe and ERPNext `version-16`

Frappe installs these first when they are missing, and does not let them be uninstalled
while this app is installed.

## Install

```bash
bench get-app https://github.com/alphaseneca/logistics-integration.git --branch main
bench --site <site> install-app logistics_integration
```

Then follow [docs/configuration.md](docs/configuration.md).

## Documentation

- [Configuration](docs/configuration.md)
- [Carriers](docs/carriers.md)

## Development

```bash
pre-commit install
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app logistics_integration
```

## License

GNU General Public License v3.0. See [license.txt](license.txt).
