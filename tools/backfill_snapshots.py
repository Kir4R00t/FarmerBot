"""Rebuild missing hourly exchange snapshots from PoE2Scout price history."""

import argparse
from bisect import bisect_right
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from urllib.parse import quote
import uuid

from dotenv import load_dotenv
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.services.r2_snapshot_reader import (
    SNAPSHOT_FILENAME,
    R2SnapshotReader,
    SnapshotConfigurationError,
    SnapshotReaderError,
)


API = "https://api.poe2scout.com"
REALM = "poe2"
HOUR = timedelta(hours=1)
# A snapshot captured during 10:00-10:59 holds prices observed at 09:00.
PUBLISH_DELAY = HOUR
MIN_MATCH = 0.95
RETRIES = 5


class BackfillError(RuntimeError):
    pass


@dataclass(frozen=True)
class Item:
    item_id: int
    item_kind: str
    category: str
    api_id: str
    name: str


@dataclass(frozen=True)
class Observation:
    time: datetime
    price: float
    quantity: int | None


class ScoutClient:
    def __init__(self, rate=2.0, session=None):
        self._interval = 1 / rate
        self._session = session or requests.Session()
        self._session.headers.update({"User-Agent": "poe2scout-snapshot-backfill", "Accept": "application/json"})
        self._next_request = 0.0

    def get(self, path, **params):
        """Return the JSON response, or None for 404."""
        problem = ""
        for attempt in range(RETRIES):
            time.sleep(max(0.0, self._next_request - time.monotonic()))
            self._next_request = time.monotonic() + self._interval
            delay = 2 ** attempt
            try:
                response = self._session.get(f"{API}/{REALM}{path}", params=params, timeout=30)
                if response.status_code == 404:
                    return None
                if response.status_code == 200:
                    return response.json()
                problem = f"HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    break
                retry_after = response.headers.get("Retry-After", "")
                delay = max(delay, int(retry_after)) if retry_after.isdigit() else delay
            except (requests.RequestException, ValueError) as exc:
                problem = type(exc).__name__
            if attempt < RETRIES - 1:
                time.sleep(delay)
        raise BackfillError(f"PoE2Scout request failed ({problem}): {path}")


def parse_time(value):
    parsed = datetime.fromisoformat(value[:19])
    return parsed.replace(tzinfo=timezone.utc)


def floor_hour(value):
    return value.replace(minute=0, second=0, microsecond=0)


def league_slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def choose_league(leagues, name=None):
    if name:
        matches = [league for league in leagues if league["Value"].casefold() == name.casefold()]
    else:
        matches = [
            league for league in leagues
            if league.get("IsCurrent") and not league["Value"].startswith("HC ")
        ]
    if len(matches) != 1:
        options = ", ".join(league["Value"] for league in leagues)
        raise BackfillError(f"Choose one league with --league. Available: {options}")
    return matches[0]


def fetch_items(client, league_path, base):
    categories = client.get(f"{league_path}/Items/Categories") or {}
    items = {}
    for item_kind, group, endpoint in (
        ("currency", "CurrencyCategories", "Currencies"), ("unique", "UniqueCategories", "Uniques"),
    ):
        for category in categories.get(group, []):
            page = pages = 1
            while page <= pages:
                payload = client.get(
                    f"{league_path}/{endpoint}/ByCategory", category=category["ApiId"],
                    referenceCurrency=base, page=page, perPage=250,
                ) or {}
                pages = payload.get("Pages", 0)
                page += 1
                for entry in payload.get("Items", []):
                    # Snapshots store UniqueItemId, but history must be requested by ItemId.
                    api_id = str(entry["ApiId"] if item_kind == "currency" else entry["UniqueItemId"])
                    item = Item(entry["ItemId"], item_kind, entry["CategoryApiId"], api_id, entry["Text"])
                    items[item_kind, item.category, api_id] = item
    if not items:
        raise BackfillError("PoE2Scout returned no items for this league.")
    return list(items.values())


def fetch_history(client, league_path, item_id, base, end, hours):
    # Ending exactly on the hour makes PoE2Scout return real observation times.
    payload = client.get(
        f"{league_path}/Items/{item_id}/History", logCount=hours,
        referenceCurrency=base, endTime=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    observations = [
        Observation(parse_time(entry["Time"]), entry["Price"], entry.get("Quantity"))
        for entry in (payload or {}).get("PriceHistory", [])
        if entry and entry.get("Price") is not None
    ]
    return sorted(observations, key=lambda observation: observation.time)


def latest_before(history, moment):
    position = bisect_right(history, moment, key=lambda observation: observation.time)
    return history[position - 1] if position else None


def build_records(items, histories, references, hour, league, snapshot_id):
    # Like the live collector: repeat the last known price and convert it at the hour's rate.
    moment = hour - PUBLISH_DELAY
    by_api_id = {item.api_id: item for item in items if item.item_kind == "currency"}
    rates = {}
    for reference in references:
        known = latest_before(histories.get(by_api_id[reference].item_id, []), moment)
        if known and known.price > 0:
            rates[reference] = known.price

    records = []
    for item in items:
        known = latest_before(histories.get(item.item_id, []), moment)
        if known is None:
            continue
        for reference, rate in rates.items():
            records.append({
                "schema_version": 1,
                "snapshot_id": snapshot_id,
                "captured_at": hour.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "price_observed_at": known.time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "realm": REALM,
                "league": league,
                "item_kind": item.item_kind,
                "category": item.category,
                "api_id": item.api_id,
                "name": item.name,
                "reference_currency": reference,
                "current_price": float(f"{known.price / rate:.8g}"),
                "current_quantity": known.quantity,
                "source_page": None,
                "backfilled": True,
            })
    return records


def compare_with_snapshot(records, snapshot):
    def key(record):
        return record["item_kind"], record["category"], str(record["api_id"]), record["reference_currency"]

    expected = {key(record): record["current_price"] for record in records}
    counts = Counter()
    for record in snapshot.records:
        price = record.get("current_price")
        if price is None:
            continue
        kind = record["item_kind"]
        counts[kind, "total"] += 1
        rebuilt = expected.get(key(record))
        if rebuilt is None:
            counts[kind, "missing"] += 1
        elif abs(rebuilt - price) <= 0.002 * abs(price):
            counts[kind, "match"] += 1
    return counts


def check_against_live(build, reader, references, start, end):
    live = sorted(
        (ref for ref in references if ref.partition_time and start <= ref.partition_time < end),
        key=lambda ref: ref.partition_time, reverse=True,
    )
    counts = Counter()
    checked = 0
    for reference in live:
        snapshot = reader.download_snapshot(reference.key)
        if any(record.get("backfilled") for record in snapshot.records):
            continue
        counts += compare_with_snapshot(build(reference.partition_time), snapshot)
        checked += 1
        if checked == 24:
            break
    if not checked:
        print("No live snapshots overlap this period, so prices could not be cross-checked.")
        return
    for kind in ("currency", "unique"):
        total = counts[kind, "total"]
        if total:
            print(f"Checked {total} live {kind} prices from {checked} snapshots: "
                  f"{counts[kind, 'match'] / total:.1%} match, {counts[kind, 'missing']} missing.")
    total = counts["currency", "total"]
    if total and counts["currency", "match"] / total < MIN_MATCH:
        raise BackfillError("Rebuilt prices do not match the live snapshots; nothing was written.")


def snapshot_reader(prefix):
    return R2SnapshotReader.from_env(environ={**os.environ, "R2_SNAPSHOT_PREFIX": prefix})


def load_histories(client, league_path, items, base, end, hours, folder):
    folder.mkdir(parents=True, exist_ok=True)
    histories, failed = {}, []
    for number, item in enumerate(items, 1):
        path = folder / f"{item.item_id}.json"
        if path.exists():
            rows = json.loads(path.read_text(encoding="utf-8"))
            histories[item.item_id] = [Observation(parse_time(t), p, q) for t, p, q in rows]
        else:
            try:
                history = fetch_history(client, league_path, item.item_id, base, end, hours)
            except BackfillError as exc:
                print(exc, file=sys.stderr)
                failed.append(item.name)
                if len(failed) == 10:
                    break
                continue
            write_json(path, [(o.time.isoformat(), o.price, o.quantity) for o in history])
            histories[item.item_id] = history
        if number % 100 == 0 or number == len(items):
            print(f"  history {number}/{len(items)}", flush=True)
    if failed:
        raise BackfillError(f"{len(failed)} histories failed. Run the same command again to resume.")
    return histories


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def snapshot_path(hour, snapshot_id):
    return f"dt={hour:%Y-%m-%d}/hour={hour:%H}/snapshot_id={snapshot_id}/{SNAPSHOT_FILENAME}"


def build_command(args, client, league, prefix, folder):
    name, base = league["Value"], league["BaseCurrencyApiId"]
    league_path = f"/Leagues/{quote(name, safe='')}"
    state_path = folder / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    end = floor_hour(args.end or datetime.now(timezone.utc))
    if state and not state["complete"] and state["days"] == args.days and args.end is None:
        end = parse_time(state["end"])
        print("Resuming the unfinished run.")
    else:
        for stale in ("history", "snapshots", "items.json"):
            path = folder / stale
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
    start = end - timedelta(days=args.days)
    state = {"league": name, "prefix": prefix, "days": args.days, "end": end.isoformat(), "complete": False}
    write_json(state_path, state)

    reader, existing = None, ()
    try:
        reader = snapshot_reader(prefix)
        existing = reader.list_snapshot_references()
    except SnapshotConfigurationError as exc:
        print(f"R2 is not configured, so every hour will be built. {exc}")
    taken = {reference.partition_time for reference in existing}
    hours = [start + HOUR * i for i in range(args.days * 24) if start + HOUR * i not in taken]
    print(f"{name}: {start:%Y-%m-%d %H:00} to {end:%Y-%m-%d %H:00} UTC, {len(hours)} hours not in R2.")
    if not hours:
        write_json(state_path, {**state, "complete": True})
        return 0

    items_path = folder / "items.json"
    if items_path.exists():
        items = [Item(**entry) for entry in json.loads(items_path.read_text(encoding="utf-8"))]
    else:
        items = fetch_items(client, league_path, base)
        write_json(items_path, [asdict(item) for item in items])
    references = [entry["ApiId"] for entry in client.get(f"{league_path}/ReferenceCurrencies") or []]
    known = {item.api_id for item in items if item.item_kind == "currency"}
    if base not in references or not set(references) <= known:
        raise BackfillError(f"Unexpected reference currencies: {references}")
    print(f"Downloading history for {len(items)} items, about {len(items) / args.rate / 60:.0f} minutes.")
    histories = load_histories(
        client, league_path, items, base, end, args.days * 24 + 48, folder / "history",
    )

    def build(hour):
        snapshot_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{prefix}{hour.isoformat()}"))
        return build_records(items, histories, references, hour, name, snapshot_id)

    if reader is not None:
        check_against_live(build, reader, existing, start, end)
    written = []
    for hour in hours:
        records = build(hour)
        if records:
            write_json(folder / "snapshots" / snapshot_path(hour, records[0]["snapshot_id"]), records)
            written.append(hour)
    write_json(state_path, {**state, "complete": True})
    if not written:
        print("PoE2Scout has no prices for the missing hours.")
        return 0
    print(f"Wrote {len(written)} snapshots, {written[0]:%Y-%m-%d %H:00} to {written[-1]:%Y-%m-%d %H:00} UTC.")
    print(f"Files: {folder / 'snapshots'}\nNothing was uploaded. Review them, then run the upload command.")
    return 0


def upload_client():
    import boto3
    from botocore.config import Config

    def setting(name):
        return os.environ.get(f"R2_UPLOAD_{name}") or os.environ.get(f"R2_{name}")

    return boto3.client(
        "s3", endpoint_url=os.environ["R2_ENDPOINT"], region_name=os.environ.get("R2_REGION") or "auto",
        aws_access_key_id=setting("ACCESS_KEY_ID"), aws_secret_access_key=setting("SECRET_ACCESS_KEY"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def upload_command(args, prefix, folder):
    state_path = folder / "state.json"
    if not state_path.exists():
        raise BackfillError("Nothing to upload. Run the build command first.")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if not state["complete"] or state["prefix"] != prefix:
        raise BackfillError("The local build is unfinished or uses another prefix. Run build again.")

    reader = snapshot_reader(prefix)
    taken = {reference.partition_time for reference in reader.list_snapshot_references()}
    root = folder / "snapshots"
    pending = []
    for path in sorted(root.rglob(SNAPSHOT_FILENAME)):
        relative = path.relative_to(root).as_posix()
        if R2SnapshotReader._partition_time_from_key(relative) not in taken:
            pending.append((path, prefix + relative))
    size = sum(path.stat().st_size for path, _ in pending) / 1e6
    print(f"{len(pending)} snapshots ({size:.0f} MB) to upload to {reader.bucket}/{prefix}")
    if args.dry_run or not pending:
        return 0

    client = upload_client()
    for number, (path, key) in enumerate(pending, 1):
        try:
            client.put_object(
                Bucket=reader.bucket, Key=key, Body=path.read_bytes(),
                ContentType="application/json", IfNoneMatch="*",
            )
        except Exception as exc:
            raise BackfillError(
                f"Upload stopped after {number - 1} files: {exc}. The key needs write access "
                "(R2_UPLOAD_ACCESS_KEY_ID and R2_UPLOAD_SECRET_ACCESS_KEY). Run upload again to continue."
            ) from exc
        if number % 50 == 0 or number == len(pending):
            print(f"  uploaded {number}/{len(pending)}", flush=True)
    return 0


def utc_time(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use a UTC time such as 2026-12-25T20:00") from exc
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def positive(kind):
    def parse(value):
        number = kind(value)
        if number <= 0:
            raise argparse.ArgumentTypeError("must be greater than zero")
        return number
    return parse


def main(argv=None, client=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Create missing snapshots in a local folder")
    upload = commands.add_parser("upload", help="Upload the built snapshots to R2")
    for command in (build, upload):
        command.add_argument("--league", help="League name; default is the current softcore league")
        command.add_argument("--prefix", help="R2 folder; default is curated/poe2scout/v1/league=<league>/")
        command.add_argument("--output", type=Path, default=ROOT / "backfill")
    build.add_argument("--days", type=positive(int), default=30, help="How far back to look (default 30)")
    build.add_argument("--end", type=utc_time, help="Stop before this UTC hour (default: the current hour)")
    build.add_argument("--rate", type=positive(float), default=2.0, help="Requests per second (default 2)")
    upload.add_argument("--dry-run", action="store_true", help="Only show what would be uploaded")
    args = parser.parse_args(argv)

    load_dotenv(ROOT / ".env")
    try:
        client = client or ScoutClient(getattr(args, "rate", 2.0))
        league = choose_league(client.get("/Leagues") or [], args.league)
        slug = league_slug(league["Value"])
        prefix = (args.prefix or f"curated/poe2scout/v1/league={slug}").strip("/") + "/"
        bot_prefix = (os.environ.get("R2_SNAPSHOT_PREFIX") or "").strip().strip("/")
        if bot_prefix and not prefix.startswith(bot_prefix + "/"):
            print(f"Warning: the bot reads {bot_prefix}/, not {prefix}. Update R2_SNAPSHOT_PREFIX.")
        folder = args.output / slug
        if args.command == "build":
            return build_command(args, client, league, prefix, folder)
        return upload_command(args, prefix, folder)
    except (BackfillError, SnapshotReaderError, OSError) as exc:
        print(f"Backfill failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
