# Carriers

| Carrier | Driver | Book | Track | Rate | Redirect | Return | Message | Webhook |
|---|---|---|---|---|---|---|---|---|
| Nepal Can Move | `ncm` | yes | yes | yes | yes | yes | yes | yes |
| Pathao | `pathao` | manual | - | - | - | - | - | - |
| Upaya City Cargo | `upaya` | manual | - | - | - | - | - | - |

"Manual" means the consignment or AWB number from the courier's own dashboard
is recorded on the Shipment; no API calls are made.

## API sources

Integrations are built only from a provider's own documentation.

| Integration | Source | Status |
|---|---|---|
| NCM | NCM's "NCM API Documentation" (V20260116) and "NCM Webhook Integration Documentation" | In use. Tracking reads `last_delivery_status`; open orders are checked with one bulk status request per account (NCM allows 20,000 order views a day); the webhook address is registered and tested through NCM's API |
| Pathao | Pathao merchant developer portal (login required) | Not implemented until built from that documentation |
| Upaya | Issued by Upaya to registered vendors | Not implemented until built from that documentation |
| Kataho | [kataho.app/developer-apis](https://kataho.app/developer-apis) | Endpoints and `api_key` from the official page; paid API, disabled without a key |

## Adding a carrier

1. Subclass `logistics_integration.carriers.base.CarrierDriver`, set the
   `supports_*` flags and implement the matching methods (`book`, `track`,
   `get_rate`, `cancel`, `redirect`, `add_comment`, `test_connection`, and
   optionally `track_many` and `register_webhook`). Raise
   `CarrierError` for carrier-side failures.
2. Register it from any app's `hooks.py`:

   ```python
   logistics_carrier_drivers = {"mycarrier": "my_app.carriers.MyCarrierDriver"}
   ```

3. Create a **Logistics Carrier** with driver `mycarrier` and an optional
   tracking URL template such as `https://mycarrier.example/track/{awb}`.

Drivers receive a `ShipmentRequest` built from the Shipment and return plain
results; the app writes them back to the Shipment.

## Other shipping apps on the same site

Other apps also book through ERPNext's **Shipment**, for example ERPNext
Shipping (SendCloud, LetMeShip), ClickPost or eShipz. This app keeps to its own
shipments:

- Every doctype and every generic field it adds to Shipment and Address starts
  with `Logistics` / `logistics_`, so names cannot collide with another app's
  (`kataho_code` names a specific product and keeps its name).
- The default Carrier Account is filled in only on a new Shipment that no other
  app has booked (no AWB, shipment ID or service provider yet).
- A Shipment counts as booked here only when its **Service Provider** is the
  Carrier of its Carrier Account. Buttons, tracking and webhooks ignore all
  others.

What other apps do to Shipments is up to them. Known behaviour, from their code:

| App | Behaviour on every Shipment |
|---|---|
| ERPNext Shipping | Its validate hook requires the pickup contact's phone in the form `+<digits>`. |
| ClickPost | Its tracking job and cancel hook act on any Shipment with an AWB and shipment ID, including ones booked here; cancelling one also sends a cancel to ClickPost. |
| eShipz | Uses its own Custom Shipment doctype; it adds buttons to Shipment and Delivery Note only. |
