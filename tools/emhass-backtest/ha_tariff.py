"""Dump Electricity Billing NZ's rates per half-hour, as JSON lines on stdout.

Runs inside the Home Assistant container, not locally: export_tariff.py
pipes it in over SSH (`docker exec -i homeassistant python - SINCE [TITLE]`)
and it covers SINCE (a date, from NZ midnight) to three days from now.
It builds the tariff from the entry's stored config with the integration's
own code, so the backtest prices periods exactly as the integration does,
with the rates in force on each date. Read-only: it reads the config entries
file and imports the integration; it starts nothing.

Each line is one half-hour (period start in UTC) with the rate components
for two scenarios: "actual" (the band in force) and "winter" (the band the
same wall-clock time would have in July, with the rates in force on the day).
"""
import json
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, "/config")

from custom_components.electricity_billing_nz.const import DOMAIN  # noqa: E402
from custom_components.electricity_billing_nz.engine import build_tariff  # noqa: E402
from custom_components.electricity_billing_nz.networks import (  # noqa: E402
    load_networks,
    network_for_entry,
)
from custom_components.electricity_billing_nz.tariff import (  # noqa: E402
    NZ_TZ,
    rates_at,
    resolve_band,
)

start = datetime.combine(date.fromisoformat(sys.argv[1]), time(), NZ_TZ).astimezone(UTC)
end = datetime.combine(datetime.now(UTC).date() + timedelta(days=3), time(), UTC)
title = sys.argv[2] if len(sys.argv) > 2 else None
print(f"{start.isoformat()} to {end.isoformat()}", file=sys.stderr)

entries = json.loads(Path("/config/.storage/core.config_entries").read_text())["data"]["entries"]
entries = [e for e in entries if e["domain"] == DOMAIN and (title is None or e["title"] == title)]
if len(entries) != 1:
    sys.exit(f"Expected one {DOMAIN} entry{f' titled {title!r}' if title else ''}, found {len(entries)}")
entry = entries[0]
found = network_for_entry(load_networks(), entry["data"])
if found is None:
    sys.exit("The entry's network, price category or loss category isn't in the bundled data")
tariff = build_tariff(found.network, entry["data"], entry["options"])

t = start
while t < end:
    rates = rates_at(tariff, t)
    if rates is None:  # no rate data covers t: leave it out
        t += timedelta(minutes=30)
        continue
    network, loss, retailer, band = rates
    winter = resolve_band(network.bands, t.astimezone(NZ_TZ).replace(month=7))
    print(json.dumps({
        "t": t.isoformat(),
        "gst": tariff.gst,
        "loss": loss.factor,
        "imp_margin": retailer.import_margin,
        "exp_margin": retailer.export_margin,
        "transmission": retailer.transmission,
        "levy": retailer.levy,
        "export_floor": retailer.export_floor,
        "band_actual": band,
        "network_actual": network.import_rates[band],
        "credit_actual": network.export_credit.get(band, 0.0),
        "band_winter": winter,
        "network_winter": network.import_rates[winter],
        "credit_winter": network.export_credit.get(winter, 0.0),
    }))
    t += timedelta(minutes=30)
