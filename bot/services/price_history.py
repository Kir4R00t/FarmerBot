from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import threading
from typing import Any, Mapping

from bot.services.market_movers import parse_number, record_identity
from bot.services.r2_snapshot_reader import (
    ExchangeSnapshot,
    R2SnapshotReader,
    SnapshotReaderError,
    SnapshotReference,
    SnapshotStorageError,
)


logger = logging.getLogger(__name__)

# Hours covered by each chart.
TIMEFRAMES: dict[str, int] = {"24H": 24, "3D": 72, "7D": 168, "30D": 720}
SAMPLE_STEPS = (1, 2, 4)
MAX_POINTS = 185
DOWNLOAD_WORKERS = 8


@dataclass(frozen=True, slots=True)
class PricePoint:
    time: datetime
    price: float


@dataclass(frozen=True, slots=True)
class _SnapshotPrices:
    captured_at: datetime
    prices: dict[tuple[str, ...], float]


class PriceHistory:
    def __init__(self, reader: R2SnapshotReader, *, max_cached: int = 400) -> None:
        self._reader = reader
        self._max_cached = max_cached
        self._cache: OrderedDict[str, _SnapshotPrices] = OrderedDict()
        self._identities: dict[tuple[str, ...], tuple[str, ...]] = {}
        self._lock = threading.Lock()

    def load(
        self, record: Mapping[str, Any], timeframe: str, until: datetime,
    ) -> tuple[PricePoint, ...]:
        identity = record_identity(record)
        if identity is None:
            return ()
        references = select_references(
            self._reader.list_snapshot_references(), until, TIMEFRAMES[timeframe],
        )
        # One load at a time, so simultaneous users reuse the same downloads.
        with self._lock:
            snapshots = self._load_prices([reference.key for reference in references])
        return tuple(sorted(
            (
                PricePoint(snapshot.captured_at, snapshot.prices[identity])
                for snapshot in snapshots
                if identity in snapshot.prices
            ),
            key=lambda point: point.time,
        ))

    def _load_prices(self, keys: list[str]) -> list[_SnapshotPrices]:
        found = {}
        for key in keys:
            if key in self._cache:
                self._cache.move_to_end(key)
                found[key] = self._cache[key]

        missing = [key for key in keys if key not in found]
        if missing:
            with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
                for key, prices in zip(missing, pool.map(self._download, missing)):
                    if prices is None:
                        continue
                    found[key] = self._cache[key] = prices
            while len(self._cache) > self._max_cached:
                self._cache.popitem(last=False)
        if keys and not found:
            raise SnapshotStorageError("No snapshot in the selected timeframe could be loaded.")
        return list(found.values())

    def _download(self, key: str) -> _SnapshotPrices | None:
        try:
            snapshot = self._reader.download_snapshot(key)
        except SnapshotReaderError as exc:
            logger.warning("Skipping snapshot %s in price history: %s", key, exc)
            return None
        return self._extract_prices(snapshot)

    def _extract_prices(self, snapshot: ExchangeSnapshot) -> _SnapshotPrices:
        prices: dict[tuple[str, ...], float] = {}
        duplicates = set()
        for record in snapshot.records:
            identity = record_identity(record)
            price = parse_number(record.get("current_price"))
            if identity is None or price is None or price < 0:
                continue
            # Share identity tuples between snapshots to keep the cache small.
            identity = self._identities.setdefault(identity, identity)
            if identity in prices:
                duplicates.add(identity)
            prices[identity] = price
        for identity in duplicates:
            del prices[identity]
        return _SnapshotPrices(snapshot.captured_at, prices)


def select_references(
    references: tuple[SnapshotReference, ...], until: datetime, hours: int,
) -> tuple[SnapshotReference, ...]:
    end = until.replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=hours)
    in_window = [
        reference for reference in references
        if reference.partition_time is not None and start <= reference.partition_time <= end
    ]
    if not in_window:
        return ()
    oldest = min(reference.partition_time for reference in in_window)
    span = (end - oldest).total_seconds() / 3600
    step = next((step for step in SAMPLE_STEPS if span / step < MAX_POINTS), SAMPLE_STEPS[-1])

    # Fixed clock slots (not relative to now) keep picking the same, cached snapshots.
    slots: dict[int, SnapshotReference] = {}
    for reference in in_window:
        time = reference.partition_time
        slot = int(time.timestamp()) // (step * 3600)
        current = slots.get(slot)
        if current is None or (time, reference.key) > (current.partition_time, current.key):
            slots[slot] = reference
    return tuple(slots[slot] for slot in sorted(slots))
