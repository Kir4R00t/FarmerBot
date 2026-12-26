from datetime import timedelta
from io import BytesIO
import threading
from typing import Sequence

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.dates import DayLocator, HourLocator, date2num, num2date
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from bot.services.price_history import PricePoint


SURFACE = "#2b2d31"
GRID = "#404249"
TEXT = "#b5bac1"
LINE = "#f0b232"

# Matplotlib is not thread-safe.
_render_lock = threading.Lock()


def _axis_price(value: float, _position: int | None = None) -> str:
    return f"{value:,.0f}" if abs(value) >= 1_000 else f"{value:.4g}"


def _axis_hour(value: float, _position: int | None = None) -> str:
    time = num2date(value)
    return f"{time:%b %d}" if time.hour == 0 else f"{time:%H:%M}"


def _time_ticks(span: timedelta):
    if span <= timedelta(hours=30):
        return HourLocator(), None
    if span <= timedelta(days=4):
        return HourLocator(byhour=range(0, 24, 6)), HourLocator()
    if span <= timedelta(days=9):
        return DayLocator(), HourLocator(byhour=range(0, 24, 6))
    return DayLocator(interval=3), DayLocator()


def render_price_chart(points: Sequence[PricePoint], reference_currency: str) -> bytes:
    times = [point.time for point in points]
    prices = [point.price for point in points]
    with _render_lock:
        figure = Figure(figsize=(10, 5), dpi=150, facecolor=SURFACE, layout="constrained")
        figure.get_layout_engine().set(w_pad=0.12, h_pad=0.12)
        FigureCanvasAgg(figure)
        axes = figure.add_subplot(facecolor=SURFACE)
        marker_size = 6 if len(points) <= 30 else 4 if len(points) <= 80 else 2.5
        axes.plot(times, prices, "o-", color=LINE, linewidth=2 if len(points) <= 80 else 1.5,
                  markersize=marker_size, solid_joinstyle="round")
        axes.plot(times[-1:], prices[-1:], "o", color=LINE, markersize=10,
                  markeredgecolor=SURFACE, markeredgewidth=2, clip_on=False)

        if min(prices) == max(prices):
            padding = abs(prices[0]) * 0.05 or 1
            axes.set_ylim(prices[0] - padding, prices[0] + padding)
        else:
            axes.margins(y=0.12)
        major, minor = _time_ticks(times[-1] - times[0])
        axes.xaxis.set_major_locator(major)
        axes.xaxis.set_major_formatter(FuncFormatter(_axis_hour))
        if minor is not None:
            axes.xaxis.set_minor_locator(minor)
        first, last = date2num(times[0]), date2num(times[-1])
        padding = (last - first) * 0.015 or 1 / 48
        axes.set_xlim(first - padding, last + padding)
        axes.yaxis.set_major_locator(MaxNLocator(nbins=8))
        axes.yaxis.set_major_formatter(FuncFormatter(_axis_price))
        axes.set_title(f"Price in {reference_currency.title()} (UTC)", color=TEXT, fontsize=11, loc="left")
        axes.grid(color=GRID, linewidth=0.8)
        axes.set_axisbelow(True)
        axes.tick_params(colors=TEXT, labelsize=10, length=0)
        axes.tick_params(axis="x", which="both", color=TEXT, length=5)
        axes.tick_params(axis="x", which="minor", length=3)
        axes.tick_params(axis="x", labelrotation=45, pad=4)
        axes.spines[:].set_visible(False)

        output = BytesIO()
        figure.savefig(output, format="png")
    return output.getvalue()
