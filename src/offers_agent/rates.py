"""Rate normalization: any currency and period → PLN per hour (net B2B).

Exchange rates come from the National Bank of Poland (table A, public API) and are
cached in the `kv` table for a day.
"""

import json
import logging
import sqlite3
from datetime import UTC, datetime

import httpx

from offers_agent import db

log = logging.getLogger(__name__)

NBP_TABLE_A = "https://api.nbp.pl/api/exchangerates/tables/A/?format=json"
KV_KEY = "nbp_rates"

# Hours used to convert a rate for one period into an hourly rate.
HOURS_PER_UNIT = {"hour": 1, "day": 8, "month": 168, "year": 2016}

MIN_HOURLY_PLN = 80.0  # part time (and the pre-filter, which cannot know the workload)
FULL_TIME_MIN_HOURLY_PLN = 120.0


def fetch_nbp_rates() -> dict[str, float]:
    resp = httpx.get(NBP_TABLE_A, timeout=15)
    resp.raise_for_status()
    return {r["code"]: float(r["mid"]) for r in resp.json()[0]["rates"]}


def exchange_rates(conn: sqlite3.Connection) -> dict[str, float]:
    """PLN value of one unit of each currency; refreshed at most once a day."""
    today = datetime.now(UTC).date().isoformat()
    cached = db.kv_get(conn, KV_KEY)
    if cached:
        data = json.loads(cached)
        if data["date"] == today:
            return data["rates"]
    try:
        rates = fetch_nbp_rates()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("NBP rates unavailable (%s); using cached ones", exc)
        return json.loads(cached)["rates"] if cached else {}
    db.kv_set(conn, KV_KEY, json.dumps({"date": today, "rates": rates}))
    return rates


def hourly_pln(
    amount: float | None, currency: str | None, unit: str | None, rates: dict[str, float]
) -> float | None:
    """Convert an amount to PLN/h; None when currency or unit can't be interpreted."""
    if amount is None or not unit or unit not in HOURS_PER_UNIT:
        return None
    code = (currency or "PLN").upper()
    if code == "PLN":
        factor = 1.0
    elif code in rates:
        factor = rates[code]
    else:
        return None
    return amount * factor / HOURS_PER_UNIT[unit]
