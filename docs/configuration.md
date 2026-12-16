# Configuration

## 1. Carrier accounts

Create a **Logistics Carrier Account** for each carrier contract.

| Carrier | API Base URL | Credentials |
|---|---|---|
| Nepal Can Move | The API base URL from the NCM portal (production or demo) | API Token from the NCM portal |
| Pathao, Upaya, others | - | None. Consignment numbers are recorded by hand. |

The form shows only what the carrier uses: for NCM, API Base URL and API Token,
plus a **Webhook** section. Set **Pickup Point** to the Delivery Point you hand
parcels over at. Mark one account per carrier as **Default**. Use **Test
Connection** to check credentials.

## 2. Logistics Integration Settings

| Tab | Field | Purpose |
|---|---|---|
| Shipping | Default Carrier Account | Used when a Shipment names none. |
| | Default Delivery Mode, Default Parcel Weight | Fallbacks for bookings. |
| | Collect Outstanding Invoice Amount as COD | Pre-fill COD on a new Shipment with the unpaid amount of the Sales Invoices linked to its Delivery Notes (invoice made from the note, or note made from the invoice), at most the notes' value. Check it when one invoice is split over several Shipments. |
| | Tracking Sync Interval | Minutes between status refreshes. `0` turns polling off. |
| Locations | Enable Kataho Codes, Kataho API URL, Kataho API Key | Kataho is a paid API, off by default: tick it once you have a key. Without a key, locations come from the map pin and the nearest Delivery Point; no Kataho codes are generated. |
| | Default Map Latitude/Longitude/Zoom, Map Tile URL, Attribution | Map picker defaults and tile server. |
| | Place Search URL | Photon server for search-as-you-type in the location picker. Empty turns it off. Must be a public address: servers on a private network are refused. |
| | Address Lookup URL | Nominatim server for the tole, ward, province and postcode of a chosen point. Empty turns it off. Must be a public address: servers on a private network are refused. |
| | Local Level Boundaries URL, Local Level Types URL | Nepal's local level boundaries: a chosen point's local level, its type and district come from the boundary that contains it. Boundaries, current names and P-codes default to [OCHA's Nepal administrative boundaries](https://data.humdata.org/dataset/cod-ab-npl) from the Survey Department of Nepal (CC BY-IGO); each boundary's type is that of the [LocalBoundaries](https://localboundries.oknp.org) local level (Open Knowledge Nepal, CC BY 4.0) containing the boundary's own interior point, so spellings never have to match. Parks and reserves are left out. The boundaries load by themselves in the background after install, again every month, and whenever either URL changes; Last Synced shows when. |
| Logistics Shipping Label | Label Size | 4 x 6 in, 100 x 150 mm, 4 x 4 in, 3 x 5 in, A6, A5, A4 or Custom (mm). |
| | Show Sender / Navigation QR / Contents, Footer Text | Label content. |

## 3. Logistics Delivery Points

Logistics Delivery Points are your carriers' hubs and internal pickup points. Fetch NCM's
branches with **Sync Delivery Points** in the **Logistics Delivery Point** list view (it
calls NCM's branch API with your account token), or create hubs by hand. For each hub:

- set its **Kataho Code**; coordinates are filled from the Kataho API;
- set **Carrier**, **Carrier Branch Code**, and **Carrier Location Name** for carrier
  hubs (filled automatically by the NCM sync), or leave **Carrier** empty with Point Type
  **Pickup Point** for your own warehouse/store pickup locations.

## 4. Addresses

Use **Pick Location**, like a maps app:

- **Place**: type a village, tole, city or landmark and choose a suggestion.
- **Plus Code**: enter a full code (7MV6JJ47+9F) or a short one (JJ47+9F, found
  near the area on the map).
- **Kataho Code**: shown once Kataho is set up with its API key.
- Or click the point on the map.

The address follows Nepal's structure. The local level, its type (Metropolitan
City, Sub-Metropolitan City, Municipality, Rural Municipality) and the district
come from the synced local level boundary that contains the point; province, ward
and tole come from OpenStreetMap, and OpenStreetMap's ward is kept only when it
belongs to that local level. Address Line 1 is the tole or place with the local
level and ward, as Nepali addresses are written ("Birendranagar, Rapti-7"); City
is the local level with its type, then District and Province. Without synced
boundaries the local level is read from OpenStreetMap's boundaries instead.
The address also
keeps the coordinates, the plus code (computed locally from the open Open
Location Code standard) and its **Delivery Point**: the nearest active Delivery Point
of the courier of the **Default Carrier Account** in Logistics Integration Settings,
found from the address or the coordinates. Only that courier's active points can be
chosen, and the point is checked when it is chosen. Without a Default Carrier Account
no point is filled in. The button is on
the Address form and in ERPNext's **New Customer** dialog.
Customers also have an **Address by Kataho Code** action.

The lookups use OpenStreetMap data through public servers: Photon
(photon.komoot.io, typed search, fair-use terms) and Nominatim (address and
the chosen point, OSM Foundation usage policy, at most one request per second).
Local level boundaries are checked on this site, with no outside request. Suggestions are requested after a
short pause in typing, every answer is cached, and nothing is looked up in bulk.
What is typed and the chosen coordinates are sent to those servers. For heavy use,
run your own Photon or Nominatim and set its URL in Settings.

## 5. Shipping

1. Create a Shipment, for example *Delivery Note > Create > Shipment*.
2. Choose the **Carrier Account**; hubs, delivery mode and COD fill in.
3. Submit, then **Carrier > Book** (or **Record AWB** for couriers without API).
4. **Print Label** prints the AWB label.

## 6. Cash on delivery

The courier collects the cash at the door and pays it out later, less its
charges. Until then the money is owed by the courier, not by the customer. To
record it that way, for each courier:

1. Create an Account under **Cash In Hand** with Account Type **Cash**, for
   example *NCM Cash on Delivery*.
2. Create a **Mode of Payment** with the same name and set that account for
   the company.
3. Set it as **Cash on Delivery Mode of Payment** on the courier's Carrier Account.

When the courier reports a Shipment as Delivered (tracking or webhook), a
Payment Entry pays the Shipment's Sales Invoices with the COD amount into that
account and is shown as **Cash on Delivery Payment Entry** on the Shipment. A second
"Delivered" report records nothing more. If the entry cannot be made, the
Shipment is still marked Delivered, a comment says so, and the error is in the
Error Log; record the payment by hand.

When the courier settles, make a Journal Entry (or an Internal Transfer Payment
Entry): the bank receives the amount paid, the courier's charges go to an
expense account, and the courier's cash account is credited with the total.
Carriers recorded by hand (no tracking) and accounts without a Cash on Delivery
Mode of Payment record nothing; collect the payment the usual ERPNext way.

## 7. Webhooks

NCM: on the NCM Carrier Account, click **Register Webhook**. It gives NCM this
site's address with the account's **Webhook Secret** (made if empty) and asks NCM
to send a test call, which must succeed. To set it by hand instead, enter
`https://<site>/api/method/logistics_integration.webhooks.ncm?secret=<Webhook Secret>`
in the NCM vendor portal (API > Webhook/API Callback URLs). The secret may also be
sent as the `X-Webhook-Secret` header. Updates without the secret are refused.

## Roles

Logistics Integration creates no roles and adds no permissions to ERPNext's
doctypes. Its own doctypes are open to ERPNext's stock and delivery roles:

| Role | Logistics Carrier, Carrier Account, Delivery Point, Local Level, Settings |
|---|---|
| Stock Manager, Delivery Manager | Full access, including carrier credentials |
| Stock User, Delivery User | Read; Delivery Points also create and edit |
| Desk User | Read Delivery Points |

Shipments keep ERPNext's own permissions (Stock Manager). To let other roles
book Shipments, give them access in **Role Permissions Manager**.
