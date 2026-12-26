from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from bot.services.r2_snapshot_reader import R2SnapshotReader, SnapshotConfigurationError, SnapshotReference
from tests.support import record, snapshot
from tools import backfill_snapshots as backfill


END = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
PREFIX = "curated/poe2scout/v1/league=new-league/"
LEAGUES = [
    {"Value": "New League", "IsCurrent": True, "BaseCurrencyApiId": "exalted"},
    {"Value": "HC New League", "IsCurrent": True, "BaseCurrencyApiId": "exalted"},
    {"Value": "Old League", "IsCurrent": False, "BaseCurrencyApiId": "exalted"},
]


class FakeScout:
    def __init__(self):
        self.failing = set()
        self.history_calls = []
        self.histories = {1: {1: 1, 2: 1, 3: 1}, 2: {1: 10, 2: 10, 3: 5}, 900: {3: 300}}

    def get(self, path, **params):
        if path == "/Leagues":
            return LEAGUES
        if path.endswith("/Items/Categories"):
            return {"CurrencyCategories": [{"ApiId": "currency"}], "UniqueCategories": [{"ApiId": "armour"}]}
        if path.endswith("/ReferenceCurrencies"):
            return [{"ApiId": "exalted"}, {"ApiId": "chaos"}]
        if path.endswith("/Currencies/ByCategory"):
            entries = [{"ApiId": "exalted", "ItemId": 1, "Text": "Exalted Orb"},
                       {"ApiId": "chaos", "ItemId": 2, "Text": "Chaos Orb"}]
            entry = entries[params["page"] - 1]
            return {"Pages": 2, "Items": [{**entry, "CategoryApiId": "currency"}]}
        if path.endswith("/Uniques/ByCategory"):
            return {"Pages": 1, "Items": [{"UniqueItemId": 7, "ItemId": 900, "Text": "Cap", "CategoryApiId": "armour"}]}
        item_id = int(path.split("/")[-2])
        self.history_calls.append(item_id)
        if item_id in self.failing:
            raise backfill.BackfillError("offline")
        end = backfill.parse_time(params["endTime"])
        return {"PriceHistory": [None] + [
            {"Time": (end - timedelta(hours=ago)).strftime("%Y-%m-%dT%H:%M:%S.0000000Z"), "Price": price, "Quantity": ago}
            for ago, price in self.histories[item_id].items()
        ]}


def reference(hour, name="live"):
    key = f"{PREFIX}dt={hour:%Y-%m-%d}/hour={hour:%H}/snapshot_id={name}/exchange-snapshot.json"
    return SnapshotReference(key, hour, None, None)


class BackfillTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.scout = FakeScout()
        self.reader = Mock(bucket="bucket")
        self.reader.list_snapshot_references.return_value = ()
        for target in (patch.object(backfill, "load_dotenv"),
                       patch.dict("os.environ", {"R2_SNAPSHOT_PREFIX": PREFIX}, clear=True),
                       patch.object(backfill, "snapshot_reader", return_value=self.reader)):
            target.start()
            self.addCleanup(target.stop)

    def run_tool(self, *arguments):
        self.out, self.err = io.StringIO(), io.StringIO()
        with redirect_stdout(self.out), redirect_stderr(self.err):
            return backfill.main([*arguments, "--output", str(self.output)], client=self.scout)

    def build(self, *extra):
        return self.run_tool("build", "--days", "1", "--end", END.isoformat(), *extra)

    def files(self):
        return sorted(self.output.rglob("exchange-snapshot.json"))

    def test_build_repeats_last_price_and_converts_at_the_hourly_rate(self):
        self.assertEqual(self.build(), 0)
        files = self.files()
        self.assertEqual([path.parts[-3] for path in files], ["hour=10", "hour=11"])
        latest = {(r["name"], r["reference_currency"]): r for r in json.loads(files[-1].read_text())}
        self.assertEqual(latest["Chaos Orb", "exalted"]["current_price"], 10)
        self.assertEqual(latest["Exalted Orb", "chaos"]["current_price"], 0.1)
        self.assertEqual(latest["Cap", "chaos"]["current_price"], 30)
        self.assertEqual(latest["Cap", "exalted"]["price_observed_at"], "2026-12-20T09:00:00Z")
        self.assertEqual(latest["Cap", "exalted"]["api_id"], "7")
        self.assertTrue(all(r["backfilled"] for r in latest.values()))
        self.assertIn(900, self.scout.history_calls)
        self.assertNotIn(7, self.scout.history_calls)

    def test_built_files_are_accepted_by_the_bot_reader(self):
        self.build()
        contents = {PREFIX + p.relative_to(self.output / "new-league/snapshots").as_posix(): p.read_bytes() for p in self.files()}
        client = Mock()
        client.list_objects_v2.return_value = {"Contents": [{"Key": key} for key in contents]}
        client.get_object.side_effect = lambda Bucket, Key: {"Body": io.BytesIO(contents[Key])}
        loaded = R2SnapshotReader(client=client, bucket="b", prefix=PREFIX).load_latest_snapshots(2)
        self.assertEqual([s.captured_at.hour for s in loaded], [11, 10])

    def test_existing_hours_are_not_rebuilt_and_live_prices_are_checked(self):
        hour = END - backfill.HOUR
        self.reader.list_snapshot_references.return_value = (reference(hour),)
        self.reader.download_snapshot.return_value = snapshot(record(), captured_at=hour)
        self.assertEqual(self.build(), 0)
        self.assertEqual([path.parts[-3] for path in self.files()], ["hour=10"])
        self.assertIn("100.0% match", self.out.getvalue())
        self.reader.download_snapshot.return_value = snapshot(record(current_price=99), captured_at=hour)
        self.assertEqual(self.build(), 1)
        self.assertIn("do not match", self.err.getvalue())
        self.assertEqual(self.files(), [])

    def test_failed_run_resumes_without_repeating_downloads(self):
        self.scout.failing = {900}
        with patch.object(backfill, "datetime", wraps=datetime) as clock:
            clock.now.return_value = END + timedelta(minutes=50)
            self.assertEqual(self.run_tool("build", "--days", "1"), 1)
            self.assertIn("resume", self.err.getvalue())
            self.assertEqual(self.run_tool("upload"), 1)
            self.scout.failing, self.scout.history_calls = set(), []
            clock.now.return_value = END + timedelta(hours=3)
            self.assertEqual(self.run_tool("build", "--days", "1"), 0)
        self.assertEqual(self.scout.history_calls, [900])
        self.assertEqual(len(self.files()), 2)

    def test_builds_without_r2_and_reports_when_nothing_is_missing(self):
        with patch.object(backfill, "snapshot_reader", side_effect=SnapshotConfigurationError("no R2")):
            self.assertEqual(self.build(), 0)
        self.assertEqual(len(self.files()), 2)
        self.reader.list_snapshot_references.return_value = tuple(
            reference(END - backfill.HOUR * ago) for ago in range(1, 25))
        self.assertEqual(self.build(), 0)
        self.assertEqual(self.files(), [])

    def test_upload_skips_existing_hours_and_never_overwrites(self):
        self.assertEqual(self.run_tool("upload"), 1)
        self.build()
        self.reader.list_snapshot_references.return_value = (reference(END - backfill.HOUR),)
        client = Mock()
        with patch.object(backfill, "upload_client", return_value=client):
            self.assertEqual(self.run_tool("upload", "--dry-run"), 0)
            client.put_object.assert_not_called()
            self.assertEqual(self.run_tool("upload"), 0)
            client.put_object.assert_called_once()
            sent = client.put_object.call_args.kwargs
            self.assertTrue(sent["Key"].startswith(f"{PREFIX}dt=2026-12-20/hour=10/snapshot_id="))
            self.assertEqual(sent["IfNoneMatch"], "*")
            client.put_object.side_effect = RuntimeError("AccessDenied")
            self.assertEqual(self.run_tool("upload"), 1)
        self.assertIn("write access", self.err.getvalue())

    def test_league_choice_and_prefix_warning(self):
        self.assertEqual(backfill.choose_league(LEAGUES)["Value"], "New League")
        self.assertEqual(backfill.choose_league(LEAGUES, "old league")["Value"], "Old League")
        with self.assertRaises(backfill.BackfillError):
            backfill.choose_league(LEAGUES, "missing")
        with patch.dict("os.environ", {"R2_SNAPSHOT_PREFIX": "curated/other"}):
            self.build()
        self.assertIn("Update R2_SNAPSHOT_PREFIX", self.out.getvalue())


class ScoutClientTests(unittest.TestCase):
    def setUp(self):
        sleep = patch.object(backfill.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)
        self.session = Mock(headers={})
        self.client = backfill.ScoutClient(1000, self.session)

    def test_retries_temporary_errors_and_honours_retry_after(self):
        self.session.get.side_effect = [
            Mock(status_code=429, headers={"Retry-After": "7"}), requests.Timeout(),
            Mock(status_code=200, json=Mock(return_value=[1])),
        ]
        self.assertEqual(self.client.get("/Leagues"), [1])
        self.assertIn(7, [call.args[0] for call in self.sleep.call_args_list])

    def test_missing_items_return_none_and_other_errors_raise(self):
        self.session.get.return_value = Mock(status_code=404)
        self.assertIsNone(self.client.get("/x"))
        for status, calls in ((400, 1), (503, backfill.RETRIES)):
            self.session.get.reset_mock()
            self.session.get.return_value = Mock(status_code=status, headers={})
            with self.subTest(status=status), self.assertRaises(backfill.BackfillError):
                self.client.get("/x")
            self.assertEqual(self.session.get.call_count, calls)


if __name__ == "__main__":
    unittest.main()
