# Electricity Pricing — Design Notes

## Purpose

Turns Dan's actual electricity bill structure into live Home Assistant sensors:
landed import/export price per kWh, a fixed daily charge, cost/earnings
accumulators, billing-cycle utility meters, and a battery grid-charge
advisory system. Built incrementally in chat; this file captures the *why*
behind decisions that aren't obvious from the YAML alone.

Retailer/network: Vector (Auckland), wholesale pass-through plan
("ecoWHOLESALE" on the bill). Price node: ROS0221.

## Bill structure this models

From the source bill (Vector network charges + ecoWHOLESALE energy + other charges):

- **Network (import):** peak $0.1504/kWh, off-peak $0.0457/kWh, transmission
  $0.0302/kWh, daily $0.90/day
- **Network (export credit):** $0.0524/kWh, peak periods only
- **Energy (wholesale):** spot price with an 8.93/187.68 = **4.76% loss
  factor** applied on import only (export has 0 losses per the bill), plus
  a retailer margin: **+2.80c/kWh on import, -1.90c/kWh on export** (see
  below)
- **Other:** EA levy $0.002/kWh, metering $0.35/day, admin/climate $0.15/day
  (admin fee confirmed by Ecotricity 2026-11-12)
- **GST:** 15%, applied last, multiplicatively (`* 1.15`) — the bill totals
  are GST-inclusive

Electricity Billing NZ now applies all of this to the live and forecast
prices and to the nightly actuals (its `price_at` action prices any
period), and the EMHASS request payload reads its live and forecast sensors.
The billing-cycle rate sensors and the backtest still hardcode it as
constants. **Those will go stale** — Vector's rates
changed once already (1 Apr 2026) during this build. No mechanism currently
alerts on rate changes; revisit periodically against a real bill.

### Retailer margin on ecoWHOLESALE energy

The bill's "Low ecoWHOLESALE" and "ecoWHOLESALE Export" rates aren't plain
spot. Checked 2026-11-12 against 15 bills (Aug 2025 - Oct 2026): each
month's rate was set against ROS0221 final prices (EMI dataset) weighted by
the half-hourly grid flow from InfluxDB. In the 11 months where InfluxDB's
kWh match the bill's within about 5%, the gap is steady:

- import rate = weighted spot + 2.74 to 2.98c (median **2.86c**), charged on
  kWh including losses
- export rate = weighted spot - 1.79 to 2.10c (median **1.90c**)

All ex GST. It's a flat amount per kWh, not a percentage: it holds from
0.7c to 16c spot. The months left out (Oct 2025, Dec 2025, Feb 2026) have
gaps in grid power history, and Jan 2026 has none in InfluxDB. The margins
live in Electricity Billing NZ, and still as `import_margin` /
`export_margin` in the billing-cycle rate sensors
(`packages/electricity_pricing.yaml`) and `IMP_MARGIN` / `EXP_MARGIN` in
`tools/emhass-backtest/backtest.py`.

Ecotricity confirmed the margins on 2026-11-19 (see
[ecotricity-margin-reply-2026-11-19.md](ecotricity-margin-reply-2026-11-19.md)):
**+2.80c import, -1.90c export** for Low User customers, flat per kWh, not
varying with time, season or volume. The config uses their 2.80c, not the
measured 2.86c; the 0.06c difference is inside the month-to-month spread.
Their reply didn't settle whether the margin is applied before or after
losses. The bills fit "before" (margin × 1.0476, as in the templates):
applying it after losses would show up as spot + 2.67c per billed kWh, below
every month measured. They also don't know yet what the margins will be once
the Low User classification ends in April 2027, so check the first bill
after that.

A grid-charge-then-export round trip costs about 5.6c/kWh more incl GST
than spot alone suggested, so arbitrage clears its threshold less often.

### Network price category: ARHLC, though the house has no ripple control

Checked 2026-11-11 against the EA registry (ICP `<ICP>`) and
Vector's 1 Apr 2026 pricing schedule. The registry confirms POC ROS0221
and loss category VECA1 (factor 1.0476 on customer-meter kWh, which is the
4.76% above). The price category is **ARHLC** (residential low user, time of
use, *controlled*), and the network rates above are ARHLC's.

Vector's "controlled" categories require an electric hot water cylinder on
Vector's load control. The house has no ripple control, and the meter only
has `UN` (import) and `EG` (export) channels, with no `CN` controlled
channel. Strictly, the ICP fits **ARHLU** (uncontrolled): off-peak $0.0466,
peak $0.1513, so +$0.0009/kWh, about $1-2/year. The config follows what the
bill charges (ARHLC). If a bill ever shows the ARHLU rates, update
the integration's network rates, and `peak_rate` and `offpeak_rate` in the
billing-cycle import rate in `packages/electricity_pricing.yaml` and the
backtest.

The DER category (ARHLD: $0.0393 / $0.1440) needs a device of 1.2 kW or
more that the retailer can turn off remotely, and the retailer must have
signed Vector's Load Management Protocol. Without ripple control that would
need another controllable device. Not pursued: it would save about $5-15/year.

## Peak window definition (Vector TOU, effective 1 Apr 2026)

- May & September: 17:00–22:00 daily
- June–August: 07:00–11:00 and 17:00–22:00 daily
- October–April: **no peak period at all** — off-peak rate applies all day,
  and the export credit doesn't apply (no peak = no credit)

This means the arbitrage and peak-export logic (below) is a winter-only
feature. Outside May–Sept it will correctly evaluate to "no opportunity"
rather than misfire — this was verified, not assumed.

## Price source: why settled, not live or forecast

The electricityinfo integration (ROS0221 node) exposes several price
sensors:
- `*_c_kwh_day_ahead_forecast` — forecast, made ahead of time
- `*_c_kwh_live_price` — updates through the day, closest to the actual
  current-period price
- `*_c_kwh_settled_price` — the **final** price for a trading period, but
  runs **one period behind** real time (confirmed via its `history`
  attribute showing period N-1 while N is in progress)

Decision: bill charges are calculated from *final* prices, so settled is
the correct source for anything that should match the bill
(`electricity_spot_price` → `electricity_import_price` / `electricity_export_price`
→ the cost/earnings accumulators). This means these sensors reflect the
last completed 30-min period, not the exact current instant — a deliberate
accuracy-over-recency tradeoff, acceptable for cost accounting since every
kWh still eventually gets its own correct settled price attributed to it
(see "Known lag in the cost accumulator" below for the current limitation
there).

Verified (2026-09-23, via the settled price sensor's `history` attribute):
at 20:47, 17 minutes into trading period 42 (20:30–21:00), the sensor's
*current state* still equalled trading period 41's settled price — the
period that had just finished. So the lag isn't just "slightly stale," it's
a full hold at the previous period's price for the entire duration of the
current period, jumping only at the boundary. Rotation itself is clean —
48 distinct periods/day, sequential `trading_period` values, correct
midnight wraparound, no repeats — so the mechanism works as documented,
it's just genuinely a period behind by design.

That lag makes settled price wrong for a live on/off decision (deciding
"should the battery charge *right now*" using a price already up to 30
minutes stale means reacting late to price swings — and today's real data
showed swings as large as 0.8 to 19.3 c/kWh between adjacent periods).
So the battery grid-charge advisory's live decision inputs
(`battery_grid_charge_recommended`'s `self_use_triggered` price check,
`battery_arbitrage_margin`'s `charge_price`) use a separate
**`electricity_import_price_live`** sensor sourced from
`sensor.ros0221_c_kwh_live_price` instead — closest-to-live, not settled. The
settled-price-based `electricity_import_price` is kept as-is and still
used everywhere cost accounting needs to match the bill.

The day-ahead forecast is used separately for the battery advisory's
window-average and arbitrage sensors, since those need to know what's
coming, not what already happened. Its `forecast` attribute is a list of
`{period_start, trading_period, price}` covering roughly the next 24h.

## Grid import meter: why it's a sum

The Alpha ESS integration exposes import as two separate meters:
`grid_to_load` and `grid_to_battery`. The bill's import kWh is everything
crossing the physical meter, so `sensor.grid_import_energy` sums both.
Export is a single sensor (`solar_to_grid`), no summing needed. A possible
`battery_to_grid` export path exists on the Alpha ESS integration but isn't
wired in — not currently in the Energy dashboard config, so left out
deliberately; revisit if the battery ever exports.

Export now also goes through a wrapper, `sensor.grid_export_energy`, and
both wrappers guard against a frozen integration. On 2026-10-19 the
Alpha ESS integration stopped refreshing from 17:21 the day before until
17:34. `solar_to_grid` kept yesterday's 19.2 kWh past midnight, then
dropped straight to today's 14.4. Utility meters treat a drop as a reset
and add nothing, so the day's export was lost from the daily, billing and
earnings totals (the billing meters were recalibrated by hand). The
wrappers now count a reading as 0 unless `daily_energy_date` is today and
the source has updated since midnight. A frozen day then reads 0 and the
recovery reads as a normal increase from 0. If the date sensor itself is
unavailable, the wrappers go unavailable rather than 0, so a short outage
during the day can't add the whole day's total again on recovery.

## Known lag in the cost accumulator

The cost and earnings totals price each kWh increment at the price
showing when the increment arrives. That price is off in two ways:

- The settled price is one trading period behind (see "Price source").
- The Alpha ESS energy counters update in lumps, 0.1 kWh at best and
  sometimes hours apart. On 2026-11-03 `grid_to_load` went from 0.0 to
  1.2 kWh at 03:11 after three hours of import.

So a kWh can be priced several periods away from when it crossed the
meter. Buffering per period would only fix the first part.

Measured 2026-11-03 over 35 days (22 Sep–2 Nov, 19 Oct stall excluded).
The reference spread each day's billing-meter kWh across periods by
integrated `instantaneous_grid_i_o_total`, then priced each period at its
own settled price from the sensor's `history` attribute:

| | Accumulator | Correctly timed | Difference |
| --- | --- | --- | --- |
| Import cost | $21.34 | $21.81 | −$0.46 (−2.1%) |
| Export earnings | $9.89 | $10.43 | −$0.54 (−5.1%) |

Daily errors average 4c on import and 2.5c on export, with a worst day of
18c. Most of the error cancels within a day. Both totals read slightly
low, roughly $1/month combined. That isn't worth timing kWh from grid
power in templates, so the accumulators stay as they are. Re-measure if
winter peak pricing makes adjacent periods differ more.

The same comparison found import kWh about 35% above integrated grid
power, while export agreed within 2%: issue #2, to settle against a bill.

## Battery grid-charge advisory

Goal (per Dan, verbatim intent): **minimize energy costs** — not just "avoid
overcharging," which was the original framing before it was corrected
mid-build. This matters because it's why the logic ended up with two
independent trigger paths rather than one.

### Two trigger paths, OR'd together

**Self-use case:** charge if the live import price is cheap AND the solar
forecast for the coming daylight (see below) won't cover the battery need
anyway. Point is
to avoid buying grid power on a night that's about to be followed by a
sunny day that would've filled the battery for free.

**Arbitrage case:** charge if forecast peak export price tomorrow, net of
round-trip efficiency, exceeds the live charge cost by more than a minimum
margin. Point is deliberately buying cheap overnight power to resell at a
profit during the next peak export window — independent of self-use need.

"Coming daylight" and "next peak" mean the day the charge window serves.
The window opens after midnight, so until it ends that is *today*, and
from then on *tomorrow* (`sensor.solar_forecast_next_daylight`, and the
date logic in `sensor.forecast_peak_export_price`). The 23:56 snapshots
therefore still capture tomorrow's forecasts.

Both paths are gated by `battery_charge_window_active` (see below) and
require more than 0.5 kWh of need, measured against that case's target cap
(overnight cap for self-use, normal cap for arbitrage).

### Why "minimum of three forecasts"

Three independent solar forecast integrations are running (Solcast, Helios,
Forecast.Solar) and they disagree substantially — seen values on the same
night: 45.2 / 16.2 / 12.4 kWh for "tomorrow." Rather than average (which
hides disagreement) or trust one arbitrarily, the self-use case takes the
**minimum** of all three. Rationale: the cost of charging on a day that
turns out sunny anyway is small (a bit of wasted cheap overnight power);
the cost of *not* charging on a day that turns out cloudy is larger (paying
peak rates later). Minimum is the conservative/safe choice given that
asymmetry.

This is a judgment call, not a proven-optimal strategy — the accuracy
tracking (below) exists partly to eventually revisit whether one source
consistently outperforms and deserves more weight.

### Why "battery_charge_window_active" exists as its own sensor

Originally the window check was inline inside the recommendation sensor's
`overnight_charge_window_price` calculation, which only fired based on
*other* sensors changing state — no guarantee it re-evaluated exactly at
the window boundary. Split into its own sensor with a `time_pattern: /5`
trigger specifically so the window opens/closes within 5 minutes of the
actual boundary, independent of whether prices happen to be changing at
that moment.

### Bug history worth knowing about (already fixed, but explains some
design choices)

1. **Wrong price source for the live decision.** Originally the
   recommendation compared *tomorrow's forecast average* price
   (`overnight_charge_window_price`) against threshold — meaning during
   the actual overnight window, the sensor was silently evaluating a
   forecast for the *next* night, not the price actually happening right
   now. Fixed by switching the live decision to `electricity_import_price`
   (which resolves to the settled price). The forecast-average sensor is
   kept and renamed "Forecast overnight window price" — it's now only
   used for the nightly accuracy comparison, not the live decision.
   **Refined again (2026-09-23):** settled price turned out to lag real
   time by up to a full trading period (see "Price source" above), so the
   live decision now uses `electricity_import_price_live`
   (`ros0221_c_kwh_live_price`-based) instead — settled remains correct for cost
   accounting, just not for a live on/off decision.
2. **Switch/recommendation could desync after a restart.** The automation
   that syncs `switch.al2002118050331_grid_charge_enabled` to the
   recommendation sensor only triggered on *state change* of the
   recommendation. If the sensor's value was unchanged across a restart,
   the switch never got told to catch up. Fixed by adding a
   `homeassistant: event: start` trigger, same pattern already used on the
   tariff-select automation.
3. **Charging to 100% every triggered night, even for self-use.** Once the
   self-use case decided to charge, it charged all the way to
   `number.al2002118050331_bathighcap` (100%), which can crowd out
   tomorrow's free solar if the forecast was simply wrong, or just isn't
   worth it if only a small top-up was needed. **Fixed** (2026-09-23): two
   new `input_number` helpers, `battery_overnight_charge_cap` (default 50%)
   and `battery_normal_charge_cap` (default 100%). The
   "Battery grid charge - follow recommendation" automation now writes to
   `number.al2002118050331_bathighcap` on start (using the
   `arbitrage_triggered` attribute on `binary_sensor.battery_grid_charge_recommended`
   to pick which cap — arbitrage nights get the normal/full cap, self-use
   nights get the overnight cap) and restores the normal cap on stop. A
   separate "Battery charge cap - daily backstop restore" automation force-
   restores the normal cap at 08:00 every day regardless of state, in case
   the follow-recommendation automation fails mid-window (crash, network
   blip) after lowering the cap.
4. **Grid charge switch left on during the day.** (2026-09-30) The
   recommendation's `need > 0.5` check used `battery_energy_needed`, which
   is measured against the live `bathighcap`. Lowering the cap to the
   overnight cap on start zeroed the need (with SOC near the cap) and
   flipped the recommendation straight back off - while the automation,
   in default `single` mode, was still running, so the "off" trigger was
   dropped and the switch stayed on. **Fixed**: the recommendation now
   measures need against each case's target cap (overnight cap for
   self-use, normal cap for arbitrage), the follow automation runs in
   `queued` mode, and the 08:00 backstop also turns the switch off when
   the charge window isn't active.
5. **Grid charge switch left on after a restart.** (2026-09-30) The
   `homeassistant: start` run could fire before the recommendation sensor
   had rendered (`unknown`, so neither branch matched) or before the
   Alpha ESS cloud switch had loaded (`unavailable`, so `turn_off`
   failed), leaving the switch in whatever state the inverter held.
   **Fixed**: the start-triggered run now waits (up to 10 min) for both
   entities to report `on`/`off` before syncing.
6. **Charged to 100% on a self-use night, switch still on all day.**
   (2026-10-01) Three things, confirmed from recorder history and the
   Alpha ESS integration source (v0.8.5):
   - *Write order.* The integration sends the whole charge config
     (`updateChargeConfigInfo`: cap + grid-charge flag + times) on every
     write, filling the field it isn't changing from its last poll. A cap
     write refreshes that poll afterwards; a switch write doesn't. The
     "off" branch did switch-off then cap-restore, so the cap write
     re-sent the stale `gridCharge=1` and turned grid charging back on,
     now at the normal (100%) cap. History showed every switch-off
     reverting to on 5-15 s later, including the 08:00 backstop's.
     **Fixed**: cap first, switch last, in both branches and the backstop.
   - *No hysteresis on need.* Start and stop both used `need > 0.5 kWh`
     (4.4% of 11.4 kWh), so charging started at 45.6% SOC and the
     recommendation turned off 87 s later at 46.0% - which ran the broken
     "off" branch above. **Fixed**: 0.5 kWh to start, but once on it stays
     on until the target cap is reached (`this.state`).
   - *Trigger fired on attribute changes.* The state trigger had no
     `to:`, so every price/forecast attribute update re-ran the
     automation (~370 off/on write pairs in 34 h). **Fixed**: `to: ~`.

   This also means fix 4 never worked as intended: its "switch first"
   backstop order was itself the failing order.

7. **Decisions used the wrong day's forecasts.** (2026-10-05, from a
   Copilot review) Two date mistakes, both from treating "tomorrow" as
   the day the charge window serves:
   - *After midnight.* The window runs 00:00-04:00, when the "tomorrow"
     forecasts already describe the day after the coming daylight. The
     self-use case read the wrong day's solar, and the arbitrage case
     looked for tomorrow's peak - outside the ~24 h day-ahead horizon in
     winter, so it found nothing and arbitrage could never trigger.
   - *Helios day numbering.* Helios counts from today (`energy_day_1` =
     today, `energy_day_2` = tomorrow), but `day_1` was used as tomorrow
     alongside Solcast and Forecast.Solar, both in the minimum and in the
     23:56 accuracy snapshot.

   **Fixed**: `sensor.solar_forecast_next_daylight` picks today's or
   tomorrow's forecasts by whether the charge window has ended, the peak
   export price uses the same rule, and the Helios snapshot uses `day_2`.

8. **No peak read as a zero export price.** (2026-10-06, from a Copilot
   review) With no peak periods on the target day (October-April, or the
   day not yet published), `sensor.forecast_peak_export_price` reported
   0, so the arbitrage margin became `-live_price`. A live import price
   below -0.02 NZD/kWh would then trigger arbitrage and charge to the
   normal cap with no peak to export into. **Fixed**: the sensor is
   unknown in that case, which makes the margin unavailable and keeps
   the arbitrage path off.

   `sensor.overnight_charge_window_price` had the same 0 fallback, and
   always looked at tomorrow, so during the window it showed $0.00 for a
   day not yet published. It now uses the same today/tomorrow rule and is
   unknown without data. The 23:56 snapshot skips an unknown forecast
   instead of storing 0, and the overnight accuracy sensor is unavailable
   when the snapshot is more than a day old.

### Legacy automations, now retired

Two older automations ("Battery Charge - Low Spot Price" /
"Battery Charge - High Spot Price Stop") predate all of the above. They
read `sensor.em6_energy_price` directly (no landed-cost markup, no solar
forecast, no window gating) and used separate on/off thresholds via
`input_number.spot_price_charging_threshold` /
`spot_price_stop_threshold` / `grid_charging_threshold`. Both are now
**disabled** (not deleted) in favor of the single
"Battery grid charge - follow recommendation" automation. The old
`input_number` helpers are still present but unused — safe to delete once
confident in the new system, kept for now as a comparison reference.

## EMHASS (advisory, runs alongside the above)

`emhass/config.json` + `packages/emhass.yaml` set up the EMHASS add-on to
optimise the battery schedule against the same landed prices. It only
publishes a plan (`sensor.p_batt_forecast`, `sensor.soc_batt_forecast`,
`sensor.p_grid_forecast`, `sensor.total_cost_fun_value`, ...); nothing acts
on it yet, the grid-charge advisory above still controls the inverter.

- **Prices and PV are passed per run, not configured.** EMHASS's static
  config only knows peak/off-peak tariffs, so the `naive-mpc-optim` call
  carries the half-hourly landed import price, export price and Helios PV
  forecast (the `forecast` attribute of `sensor.helios_forecast_power_now`).
  The prices are Electricity Billing NZ's: `sensor.home_import_price_live` /
  `sensor.home_export_price_live` for the current period and the `forecast`
  attribute of `sensor.home_import_price_forecast` /
  `sensor.home_export_price_forecast` for later ones, rounded to 4 dp as the
  hardcoded build-up was (identical on all 49 periods when switched,
  2026-12-06).
  The price constants in `config.json` are a fallback only.
- **Helios, not Solcast, for PV.** Over the first 8 tracked days
  (2026-09-23 to 09-30) the mean absolute daily error was Helios 7.0 kWh,
  Forecast.Solar 12.5 kWh, Solcast 17.5 kWh. Solcast over-forecast every
  day (actual was 36-73% of forecast) and Forecast.Solar under-forecast
  every day, which looks like site setup rather than weather. Helios still
  missed by 12-15 kWh on three of the eight days. Small sample - revisit.
  **Caveat:** these came from the accuracy sensors, whose Helios snapshot
  was the wrong day until 2026-10-05 (bug 7), so the Helios figure
  compared each day's forecast with the next day's actual. Redo the
  comparison before relying on it.
- **Rate constants are duplicated** in the `rest_command` payload - update
  them there too when Vector's rates change.
- **Plant values are measured, not from a datasheet:** 11.4 kWh installed,
  ±4.8 kW battery (largest seen in a week of history), 5 kW hybrid
  inverter, 12% minimum SOC (the inverter's current discharge floor).
  Battery power needs no sign flip (Alpha ESS reports discharge positive).
- **No battery export** (`set_nodischarge_to_grid: true`), matching how the
  system runs today. In the 10 Aug-17 Oct replay (below), allowing export
  saved $16.28 over 68 days but discharged 261 kWh more, so it pays only
  if battery wear costs under ~6c/kWh. In late October, with no peak
  periods, it lost money. Price the wear before enabling it.
- **End-of-horizon energy is valued, not penalised**
  (`battery_soc_final_reward_factor: 0.3`, new in v0.18.5). With the
  factor at 0, ending above `soc_final` was penalised as heavily as
  ending below it, and since `soc_final` is the 12% floor every plan
  drained the battery by the end of the 24 h horizon. Now each kWh left
  over is worth 0.3 x the import price of the last period in the
  horizon. A replay of 5-13 Oct (EMHASS 0.18.5, each run's real
  forecasts, scored at settled prices) gave the same cost at 0 and 0.3,
  but 0.9 cost $0.17 more over the 9 days ($0.46 with winter peak
  tariffs applied): it grid-charged overnight to hold energy the next
  day's sun would have supplied. In the same replay, battery export
  lost money at October prices and was roughly break-even after battery
  wear under winter tariffs.
  A longer replay on 2026-10-25 (EMHASS 0.18.7, 10 Aug-17 Oct, 68 days,
  calibrated battery model; the replayed automation came within $0.40 of
  the measured $35.11) confirms 0.3: $26.42, against $26.51 at 0 and
  $26.92 at 0.9. That is $8.29 (~$3.70/month) better than the current
  grid-charge automation ($34.71). 20-24 Oct showed no difference between
  strategies (sunny, no peak periods). The backtest tool and its result
  log are in `tools/emhass-backtest` on the `emhass-backtest` branch.
- **PV module/tilt/azimuth in `config.json` are still EMHASS defaults.**
  They only matter if a run is made without the Helios forecast, which the
  automation's condition prevents.
- Deploy `config.json` to `/addon_configs/5b918bf2_emhass/config.json` and
  restart the add-on; the package goes next to `electricity_pricing.yaml`.

## Forecast accuracy tracking

Two independent accuracy systems, same pattern: snapshot tonight's
forecast at 23:56, compare to tomorrow night's actual at 23:55.

- **Solar** (3 sources): forecast kWh vs `daily_pv_generation` actual,
  reported as % error. Feeds intuition about which of the three solar
  integrations to eventually trust more.
- **Price** (2 windows — overnight charge window, peak export window):
  forecast NZD/kWh vs actual settled NZD/kWh for the same window, reported
  as absolute NZD/kWh error (not %, because prices sit near zero often
  enough that % error would be misleading/spiky). This directly bears on
  whether the arbitrage case can be trusted, since it decides based on a
  day-ahead *forecast* of tomorrow's peak export price.

Known fragility: the settled-price `history` attribute only covers
roughly 24h of periods. If the 23:55 job is delayed (restart, network
blip) past that window, the relevant periods can age out before the
comparison runs. Same theoretical risk exists for the solar accuracy job
but is more forgiving since daily kWh totals drift less over a few minutes
than half-hourly prices do.

## Known limitations / things not yet done

- **Rate constants will drift.** No alerting if Vector's rates or the
  loss factor change again.
- **`offset:` for utility meters** is commented out — bill cycle start day
  (1st of month) is assumed; adjust if the actual billing cycle differs.
- **Charge window is read to the hour.** The overnight price sensors and
  `battery_charge_window_active` use only the hour of the inverter's
  charge start/end times, don't handle a window that crosses midnight
  (e.g. 22:00-04:00), and fall back to 00:00-04:00 when the times are
  unavailable. Fine for the current 00:00-04:00 window.
- **Cap isn't re-applied mid-charge.** If the arbitrage case starts while
  a self-use charge is already running (or a cap helper is edited), the
  follow automation doesn't re-run, so the 50% self-use cap stays.
- **"EMHASS grid charge planned" can go stale.** It reads
  `p_batt_forecast` / `p_grid_forecast`, which only advance when the
  :01/:31 publish runs (`continual_publish: false`). If a run is skipped,
  the indicator keeps the previous period's plan. Advisory only, nothing
  acts on it.
- **GST toggle exists but untested at 1.0** — set `gst = 1.0` in the three
  price sensor templates for ex-GST figures if ever needed; not verified
  end-to-end.

## File/deploy notes

- Lives at `/config/integrations/electricity_pricing.yaml` on the HA Pi
  (a `packages` directory, loaded via
  `homeassistant: packages: !include_dir_named integrations` in
  `configuration.yaml`).
- **Utility meters and new template entities only load on a full
  `ha core restart`** — a Developer Tools → YAML → reload of "Template
  entities" is not sufficient and will leave new sensors/meters missing
  with no error.
- Always run `ha core check` before restarting.
- Past truncation incident: pasting the full file through a terminal
  heredoc silently cut it off mid-template once, causing a cascade of
  missing entities that took several turns to diagnose (the error only
  showed up as a Jinja `TemplateSyntaxError` at the truncation point in
  the HA log — `ha core logs` is the fastest way to catch this class of
  problem). Always edit via the File Editor or Studio Code Server add-on,
  not `cat >> file <<EOF` for large pastes.
- Dashboard is a separate `sections`-type Lovelace dashboard (not part of
  this package file), tracked separately in `dashboards/`.