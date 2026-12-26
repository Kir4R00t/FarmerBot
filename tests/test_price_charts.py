from datetime import timedelta
import unittest
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

from matplotlib.dates import date2num

from bot.commands import pagination as market
from bot.services import price_chart, price_history
from bot.services.price_chart import render_price_chart
from bot.services.price_history import PriceHistory, PricePoint, select_references
from bot.services.r2_snapshot_reader import SnapshotReference, SnapshotStorageError
from tests.support import NOW, interaction, record, run_in_test_thread, snapshot


PNG = b"\x89PNG\r\n\x1a\n"


def reference(hours_ago, name=""):
    time = NOW - timedelta(hours=hours_ago)
    return SnapshotReference(f"{time:%Y%m%d%H}{name}", time, None, None)


def points(*prices):
    return tuple(PricePoint(NOW - timedelta(hours=len(prices) - 1 - i), price) for i, price in enumerate(prices))


class ReferenceSelectionTests(unittest.TestCase):
    def test_window_excludes_old_newer_and_unpartitioned_snapshots(self):
        inside = [reference(24), reference(0)]
        others = [reference(25), reference(-1), SnapshotReference("exact", None, None, None)]
        selected = select_references(tuple(inside + others), NOW + timedelta(minutes=20), 24)
        self.assertEqual(selected, tuple(inside))

    def test_up_to_a_week_is_hourly_and_a_month_is_every_four_hours(self):
        hourly = tuple(reference(hours) for hours in range(24 * 40))
        for name, step in (("24H", 1), ("3D", 1), ("7D", 1), ("30D", 4)):
            with self.subTest(name=name):
                hours = price_history.TIMEFRAMES[name]
                selected = select_references(hourly, NOW, hours)
                self.assertIn(len(selected), (hours // step + 1, hours // step + 2))
                self.assertEqual(selected[-1], hourly[0])

    def test_month_stays_hourly_while_little_history_exists(self):
        self.assertEqual(len(select_references(tuple(reference(h) for h in range(14)), NOW, 720)), 14)
        self.assertEqual(select_references((), NOW, 720), ())

    def test_one_snapshot_is_used_per_hour(self):
        self.assertEqual(select_references((reference(0, "b"), reference(0, "a")), NOW, 24), (reference(0, "b"),))


class PriceHistoryTests(unittest.TestCase):
    def setUp(self):
        self.snapshots = {}
        self.reader = Mock()
        self.reader.download_snapshot.side_effect = self.download
        self.history = PriceHistory(self.reader)

    def download(self, key):
        result = self.snapshots[key]
        if isinstance(result, Exception):
            raise result
        return result

    def store(self, *entries):
        references = []
        for hours_ago, content in entries:
            item = reference(hours_ago)
            references.append(item)
            self.snapshots[item.key] = (
                content if isinstance(content, Exception)
                else snapshot(*content, captured_at=NOW - timedelta(hours=hours_ago))
            )
        self.reader.list_snapshot_references.return_value = tuple(references)

    def test_points_are_chronological_and_downloads_are_reused(self):
        self.store((0, [record(current_price=12)]), (2, [record(current_price=8)]), (1, [record(current_price=10)]))
        loaded = self.history.load(record(), "24H", NOW)
        self.assertEqual([point.price for point in loaded], [8, 10, 12])
        self.assertEqual(self.history.load(record(), "24H", NOW), loaded)
        self.assertEqual(self.reader.download_snapshot.call_count, 3)

    def test_other_leagues_references_duplicates_and_bad_prices_are_ignored(self):
        self.store(
            (0, [record(current_price=12), record(reference_currency="divine", current_price=99),
                 record(league="other", current_price=77)]),
            (1, [record(current_price=1), record(current_price=2)]),
            (2, [record(current_price=None)]),
            (3, [record(current_price=-1)]),
        )
        self.assertEqual([point.price for point in self.history.load(record(), "24H", NOW)], [12])
        self.assertEqual(self.history.load({}, "24H", NOW), ())

    def test_failed_snapshot_is_skipped_and_retried_but_total_failure_raises(self):
        self.store((0, [record()]), (1, SnapshotStorageError("offline")))
        with self.assertLogs(price_history.logger, level="WARNING"):
            self.assertEqual(len(self.history.load(record(), "24H", NOW)), 1)
        self.store((0, [record()]), (1, [record()]))
        self.assertEqual(len(self.history.load(record(), "24H", NOW)), 2)
        self.store((5, SnapshotStorageError("offline")))
        with self.assertLogs(price_history.logger, level="WARNING"), self.assertRaises(SnapshotStorageError):
            self.history.load(record(), "24H", NOW)

    def test_cache_is_bounded(self):
        self.history = PriceHistory(self.reader, max_cached=1)
        self.store((0, [record()]), (1, [record()]))
        self.assertEqual(len(self.history.load(record(), "24H", NOW)), 2)
        self.assertEqual(len(self.history._cache), 1)


class ChartOutputTests(unittest.TestCase):
    def test_renders_png_for_changing_flat_zero_and_large_prices(self):
        for prices in ((1, 2, 3), (5, 5), (0, 0), (12_000, 1_500_000)):
            with self.subTest(prices=prices):
                self.assertTrue(render_price_chart(points(*prices), "exalted").startswith(PNG))

    def test_renders_png_for_long_timeframes(self):
        for hours in (24, 72, 168, 720):
            with self.subTest(hours=hours):
                prices = tuple(range(1, hours + 2))
                self.assertTrue(render_price_chart(points(*prices), "divine").startswith(PNG))

    def test_axis_labels_show_hours_and_the_date_at_midnight(self):
        self.assertEqual(price_chart._axis_hour(date2num(NOW)), "12:00")
        self.assertEqual(price_chart._axis_hour(date2num(NOW.replace(hour=0))), "Oct 16")

    def test_embed_summarises_the_period(self):
        embed = market.create_chart_embed(record(), "exalted", "24H", points(10, 5, 20))
        self.assertIn("Chaos Orb • 24H", embed.title)
        self.assertEqual(embed.fields[1].value, "+100.00%")
        self.assertIn("5 / 20", embed.fields[2].value)
        self.assertEqual(embed.image.url, f"attachment://{market.CHART_FILENAME}")
        self.assertIn("3 snapshots", embed.footer.text)

    def test_zero_start_has_no_percentage_and_short_history_has_no_image(self):
        self.assertEqual(market.create_chart_embed(record(), "exalted", "24H", points(0, 5)).fields[1].value, "—")
        short = market.create_chart_embed(record(item_kind="unique"), "exalted", "24H", points(5))
        self.assertIn("Not enough", short.description)
        self.assertIsNone(short.image.url)
        self.assertEqual(short.title, "Chaos Orb • 24H")


class ChartViewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        offload = patch.object(market.asyncio, "to_thread", side_effect=run_in_test_thread)
        offload.start()
        self.addCleanup(offload.stop)
        self.history = Mock()
        self.history.load.return_value = points(10, 20)
        self.inter = interaction()
        self.inter.edit_original_response = AsyncMock()
        items = [record(api_id=f"item-{i}", name=f"Item {i:02}", current_price=100 - i) for i in range(16)]
        older = [dict(item, current_price=1) for item in items]
        self.data = [snapshot(*items), snapshot(*older, captured_at=NOW - timedelta(hours=1))]
        self.group = market.CategoryGroup("currency", "currency", "Currency")

    def page(self, **kwargs):
        view = market.MarketPageView(42, self.data, self.group, "exalted", category_page=0, **kwargs)
        self.addCleanup(view.stop)
        return view

    @staticmethod
    def find(view, kind):
        return next((child for child in view.children if isinstance(child, kind)), None)

    async def choose(self, view, value):
        select = self.find(view, market.ItemChartSelect)
        with patch.object(market.ItemChartSelect, "values", new_callable=PropertyMock, return_value=[value]):
            await select.callback(self.inter)
        chart = self.inter.edit_original_response.call_args.kwargs["view"]
        self.addCleanup(chart.stop)
        return chart

    async def test_dropdown_lists_only_the_visible_page(self):
        first = self.find(self.page(history=self.history), market.ItemChartSelect)
        self.assertEqual([option.label for option in first.options], [f"Item {i:02}" for i in range(15)])
        second = self.find(self.page(history=self.history, item_page=1), market.ItemChartSelect)
        self.assertEqual([option.label for option in second.options], ["Item 15"])
        self.assertIsNone(self.find(self.page(), market.ItemChartSelect))

    async def test_select_change_timeframe_and_return_to_same_page(self):
        page = self.page(history=self.history, item_page=1)
        chart = await self.choose(page, "0")
        self.assertTrue(page.is_finished())
        self.assertIsNone(self.inter.response.edit_message.call_args.kwargs["view"])
        chosen, timeframe, until = self.history.load.call_args.args
        self.assertEqual((chosen["name"], timeframe, until), ("Item 15", "24H", NOW))
        sent = self.inter.edit_original_response.call_args.kwargs
        self.assertEqual(sent["attachments"][0].filename, market.CHART_FILENAME)
        self.assertTrue(sent["attachments"][0].fp.read().startswith(PNG))

        buttons = {b.timeframe: b for b in chart.children if isinstance(b, market.TimeframeButton)}
        self.assertEqual(list(buttons), ["24H", "3D", "7D", "30D"])
        self.assertTrue(buttons["24H"].disabled)
        await buttons["7D"].callback(self.inter)
        self.assertEqual(self.history.load.call_args.args[1], "7D")
        chart = self.inter.edit_original_response.call_args.kwargs["view"]
        await self.find(chart, market.ChartBackButton).callback(self.inter)
        sent = self.inter.response.edit_message.call_args.kwargs
        self.addCleanup(sent["view"].stop)
        self.assertEqual(sent["attachments"], [])
        self.assertIsInstance(sent["view"], market.MarketPageView)
        self.assertEqual(sent["view"].item_page, 1)
        self.assertIsNotNone(self.find(sent["view"], market.ItemChartSelect))

    async def test_movers_chart_returns_to_the_same_ranking(self):
        view = market.MarketMoversView(42, self.data, "exalted", item_page=1, history=self.history)
        chart = await self.choose(view, "0")
        await chart.go_back(self.inter)
        returned = self.inter.response.edit_message.call_args.kwargs["view"]
        self.addCleanup(returned.stop)
        self.assertIsInstance(returned, market.MarketMoversView)
        self.assertEqual((returned.direction, returned.item_page), ("gainers", 1))

    async def test_failure_and_short_history_keep_navigation(self):
        self.history.load.side_effect = SnapshotStorageError("offline")
        with self.assertLogs(market.logger, level="ERROR"):
            chart = await self.choose(self.page(history=self.history), "0")
        sent = self.inter.edit_original_response.call_args.kwargs
        self.assertEqual((sent["embed"].title, sent["attachments"]), ("Price chart unavailable", []))
        self.history.load.side_effect = None
        self.history.load.return_value = points(10)
        await chart.show(self.inter)
        sent = self.inter.edit_original_response.call_args.kwargs
        self.assertIn("Not enough", sent["embed"].description)
        self.assertEqual(sent["attachments"], [])

    async def test_history_survives_every_navigation_path(self):
        menu = market.CategoryMenuView(42, self.data, "exalted", history=self.history)
        movers = market.MarketMoversView(42, self.data, "exalted", history=self.history)
        page = self.page(history=self.history)
        for action in (
            lambda: menu.change_category_page(self.inter, 1), lambda: menu.change_reference(self.inter, "exalted"),
            lambda: menu.show_category(self.inter, self.group), lambda: menu.show_movers(self.inter, "losers"),
            lambda: movers.navigate(self.inter, "back", ""), lambda: movers.navigate(self.inter, "direction", "losers"),
            lambda: page.change_item_page(self.inter, 1), lambda: page.back_to_categories(self.inter),
        ):
            await action()
            view = self.inter.response.edit_message.call_args.kwargs["view"]
            self.addCleanup(view.stop)
            self.assertIs(view.history, self.history)

    async def test_detached_controls_do_nothing(self):
        for control in (market.ItemChartSelect([record()], row=1), market.TimeframeButton("7D", selected=False),
                        market.ChartBackButton()):
            await control.callback(self.inter)
        self.inter.response.edit_message.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
