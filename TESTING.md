# Testing FarmerBot

Use Python 3.12 to match Docker. Install `requirements-dev.txt` in a virtual
environment and run `python tools/run_tests.py` from the project root. The
runner also accepts invocation by absolute path from another directory.

The suite uses Python's built-in `unittest` and `coverage.py` for reporting.
It needs no bot token, `.env` file, Discord server, or R2 account. Network
connections are blocked by the report runner: an accidentally unmocked network
call fails locally. Tests that construct the application replace `.env` loading
and supply fake environment values.

## Continuous integration

The `CI` GitHub Actions workflow runs on pull requests and on pushes to every
branch except `main`, where the `Deploy` workflow runs it instead. It can also be
started manually from the Actions tab. It installs `requirements-dev.txt`
on Python 3.12 and runs the same offline test runner used locally. Coverage
reports are uploaded as the `coverage-python-3.12` artifact for 14 days, including
when tests fail and reports are available. CI needs no repository secrets, so
fork pull requests can run it; GitHub may require maintainer approval for
first-time contributors' workflow runs.

The `main` branch ruleset requires a pull request, an up-to-date branch, and a
passing `Tests (Python 3.12)` check. On pushes to `main`, `Deploy` runs the same
tests first and skips deployment if they fail. It then deploys the tested commit,
building the new image before replacing the running bot. A successful deployment
does not confirm that the bot stayed online, so check it in Discord.

## What is tested

| Area | Behavior checked |
| --- | --- |
| Emoji JSON | Loading outside the project directory, mapping validation, valid emoji values, data shared with the market menu |
| Snapshot data and embeds | Categories, numeric validation, sorting, price formatting, divine conversion, comparisons using historical exchange rates, missing history, timestamps/staleness, pagination, table alignment across pages, safe/shortened names |
| Discord views | Owner checks, enabled/disabled controls, button callbacks, category/reference/item navigation, returning to categories |
| Snapshot command | Registration, lazy reader setup, reference fallback, empty categories, configuration/storage failures, sending a menu |
| Market movers | Signed ranking/order/ties, zero and invalid prices, matching scope, duplicate exclusion, missing/invalid quantity, fixed reference prices, aligned tables, all navigation controls, insufficient history, embed size limits |
| Price charts | Snapshot sampling, matching scope, download reuse, partial/total failures, PNG output, dropdown contents, timeframe and back navigation |
| Snapshot backfill | League choice, unique ID lookup, price conversion, missing hours only, live price check, resume, retries, upload without overwriting |
| R2 reader | Configuration, paginated listings, TTL/refresh/clear, LRU eviction, body cleanup, JSON and metadata validation, latest-N selection, capture/partition consistency, storage failures |
| Cat command | Image replies, empty API results, HTTP and network failures |
| Events and startup | Bot-message exclusion, developer ping, moderation in both pricecheck channels, ready/sync behavior including errors and no guilds, module registration, token forwarding |

Tests use real Discord command registration, embeds, and views where practical.
Interaction response methods are `AsyncMock` objects, HTTP responses are fakes,
and R2 uses a fake S3 client and in-memory object bodies. Command tests replace
`asyncio.to_thread` with an awaitable that executes the fake dependency inline;
they assert dispatch and responses without testing Python's thread pool.

## Reading the report

Open `reports/coverage/index.html` in your browser. Select a module to see
unexecuted lines and branch outcomes. The function index shows coverage grouped
by function. Coverage includes every Python module under `bot`, including the
namespace directory `bot/services`. No executable bot functions are omitted and
there are no custom coverage exclusions. Coverage.py's defaults exclude the
type-only `S3Client` Protocol declaration; the real reader implementation is
fully measured. The maintenance scripts and test tooling itself are outside the bot coverage
scope.

Line coverage asks whether a statement ran. Branch coverage asks whether each
control-flow outcome ran. The terminal's `Cover` column combines both; the XML
and JSON reports also expose separate totals. Neither metric proves correctness
or exhaustively covers all possible inputs. Assertions check expected results,
not just whether code executes.

Some defensive outcomes are deliberately left unexecuted and stay visible in
the report: buttons without an attached view, a repeated nonnumeric price check
in `create_category_embed`, R2 client creation errors, bodies without `close()`,
ordinary developer messages, and the `bot/main.py` entrypoint. No test invents
unlikely states just to reach 100%.

Live Discord permissions, network behavior, command synchronization against
Discord, and actual cloud credentials are not verified by these offline tests.
Those need a separate integration run with a dedicated test bot/server.

## Emoji maintenance tests

The versioned `tests/test_emoji_audit.py` and `tests/test_icon_downloader.py`
run with the normal `python tools/run_tests.py` suite. They use synthetic
catalogues and mocked downloads to check category exclusions, missing mappings,
capacity boundaries, report output, safe filenames, existing-file preservation,
and partial failures. No saved audit results or downloaded icons are needed;
the ignored `emoji_audit/` folder may be absent in a fresh clone.

The browser-console exporter has separate JavaScript fixtures:
`node tests/test_emoji_exporter.cjs` (Node.js, no npm packages). They check both
fetch and XHR capture, exact ID preservation, static/animated references,
duplicate names, invalid data, unrelated/paginated/failed requests, cleanup,
timeout, and JSON download contents. These tests simulate the browser and
Portal responses; they do not verify the live Developer Portal UI. They are
separate from the Python offline suite and bot coverage report.

The icon downloader and browser exporter live in `tools/get_currency_icons.py`
and `tools/export_application_emojis.js`; there is no separate local test runner
under `emoji_audit/`.
