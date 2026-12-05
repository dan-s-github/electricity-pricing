# Electricity Pricing

Home Assistant configuration that turns a New Zealand wholesale electricity
bill (Vector network, spot-price energy, node ROS0221) into live sensors, and
uses them to decide when an Alpha ESS battery should charge from the grid.

It is written for one specific house. The rates, price node and inverter
serial are hardcoded, so treat it as a worked example rather than something
to install unchanged.

## What it does

- **Landed prices.** Import and export price per kWh, built from the spot
  price plus network, transmission, levy, losses and GST. A settled-price
  version matches the bill; a live version drives decisions.
- **Cost tracking.** Import cost and export earnings accumulators, with
  daily and billing-cycle utility meters split by peak and off-peak.
- **Battery grid-charge control.** Turns the inverter's grid charging on
  during the overnight window when power is cheap and tomorrow's solar
  won't fill the battery, or when buying now to export at tomorrow's peak
  is profitable. Self-use nights charge to a lower cap.
- **Forecast accuracy.** Nightly snapshots of three solar forecasts and the
  price forecast, compared with what actually happened.
- **EMHASS schedule (advisory).** Runs the EMHASS optimiser every half hour
  against the same prices and publishes a 24-hour battery plan. Nothing
  acts on the plan yet.

## Layout

| Path | Contents |
|---|---|
| `packages/electricity_pricing.yaml` | Price sensors, cost meters, grid-charge recommendation and automations |
| `packages/emhass.yaml` | REST commands and automation that run EMHASS and publish its plan |
| `emhass/config.json` | EMHASS add-on configuration (sensors, battery and inverter limits) |
| `dashboards/electricity-pricing.yaml` | Dashboard export: Overview, Pricing, Pricing v2 and EMHASS views |
| `dashboards/electricity-pricing-apexcharts.yaml` | The same dashboard with apexcharts-card charts (the earlier version) |
| `dashboards/electricity-pricing-sgcc.yaml` | The same dashboard with Statistics Graph Chart Card charts |
| `docs/design-notes.md` | Why things are the way they are, including the bug history |

## Requirements

Custom integrations:

- [Alpha ESS](https://github.com/CharlesGillanders/homeassistant-alphaESS)
  (tested on v0.8.5) for the inverter sensors, charge cap and grid-charge switch
- [electricityinfo](https://github.com/dan-s-github/ha-electricityinfo-nz)
  for the ROS0221 settled, live and day-ahead prices
- [Electricity Billing NZ](https://github.com/dan-s-github/ha-electricity-billing-nz)
  for the landed prices, daily charge and peak flag. Name its config entry
  "Home": the package reads `sensor.home_*` and `binary_sensor.home_peak`.
- [Helios Forecast](https://github.com/ReikanYsora/Helios-Forecast),
  Solcast and Forecast.Solar for solar forecasts
- [Plotly Graph Card](https://github.com/dbuezas/lovelace-plotly-graph-card)
  for the dashboard charts, or
  [apexcharts-card](https://github.com/RomRider/apexcharts-card) /
  [Statistics Graph Chart Card](https://github.com/cataseven/Statistics-Graph-Chart-Card)
  for the alternative dashboard files

Optional: the [EMHASS add-on](https://github.com/davidusb-geek/emhass-add-on)
(tested on v0.19.0; 0.18.10 and later need the API token secret
described under [EMHASS](#emhass) below).

## Install

1. Enable packages in `configuration.yaml`:

   ```yaml
   homeassistant:
     packages: !include_dir_named integrations
   ```

2. Copy `packages/electricity_pricing.yaml` into `/config/integrations/`.
   Add `packages/emhass.yaml` only if you also install the EMHASS add-on
   (below); without it, its automation calls a missing endpoint twice an
   hour.
3. Run `ha core check`, then restart Home Assistant. A template reload is
   not enough for new entities or utility meters.
4. Set the helpers, which have no defaults and start at their minimum:

   | Helper | Suggested value |
   |---|---|
   | Battery normal charge cap | 100% |
   | Battery overnight (self-use) charge cap | 50% |
   | Battery grid charge price threshold | your call, in NZD/kWh |
   | Battery grid charge solar threshold | your call, in kWh |
   | Battery round-trip efficiency | about 90% |
   | Battery arbitrage minimum margin | your call, in NZD/kWh |

5. Paste `dashboards/electricity-pricing.yaml` into a dashboard's raw
   configuration editor. Keep the quotes on the Plotly charts' `"y"` keys
   and `overlaying: "y"`: the editor reads a bare `y` as `true`.

### EMHASS

1. Copy `emhass/config.json` to `/addon_configs/5b918bf2_emhass/config.json`
   and restart the add-on.
2. Add the add-on's API token to `secrets.yaml`, as the whole
   `Authorization` header value. The token is shown in the EMHASS web UI
   (or is whatever you set as the add-on's `emhass_api_token` option):

   ```yaml
   emhass_api_authorization: "Bearer <emhass_api_token>"
   ```

   EMHASS 0.18.10 and later reject calls without it, and `ha core check`
   fails on `packages/emhass.yaml` until the secret exists.
3. Copy `packages/emhass.yaml` into `/config/integrations/` next to the
   pricing package, then run `ha core check` and restart. It
   runs at :01 and :31 past each hour and publishes `sensor.p_batt_forecast`,
   `sensor.soc_batt_forecast`, `sensor.p_grid_forecast` and related sensors.

### Trying it on a dev instance

`tools/deploy-dev.sh` installs the package on ha-dev next to the
integration, for comparing the two. It maps the Alpha ESS entity ids to
ha-dev's longer ones and leaves out the battery automations, so ha-dev
never writes to the real inverter:

```sh
# once: keep the ha-dev token in the Keychain
security add-generic-password -U -a "$USER" -s ha-dev-claude-code -w "$(op read 'op://Private/ha-dev-claude-code/credential')"
tools/deploy-dev.sh --restart
```

Add `--emhass` to install `packages/emhass.yaml` too. The add-on's config
folder isn't reachable over ssh, so the script writes the add-on config with
ha-dev's ids to `emhass/config.dev.json` for pasting in. ha-dev has no
Helios forecast, so EMHASS gets no PV forecast there.

## Things that will go stale

- **Some rates are still constants.** The live, forecast and nightly actual
  prices come from Electricity Billing NZ. The EMHASS request payload and the
  billing-cycle rate sensors still hardcode network, transmission, levy, loss
  factor, margins and GST. Update them with the integration when Vector or
  Ecotricity changes its pricing.
- **The EMHASS payload's peak windows are hardcoded** to Vector's time-of-use
  schedule: May and September evenings, June to August mornings and evenings,
  none otherwise.
- **Write order to the inverter matters.** The Alpha ESS integration sends
  the whole charge config on every write, so the automations always set
  the cap first and the switch last. See `docs/design-notes.md` before
  changing them.
