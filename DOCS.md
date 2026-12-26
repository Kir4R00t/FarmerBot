# Docs
## Bot commands
### # poe2scout 
To retrieve data about current currency market prices I use 
[poe2scout.com's website free API](https://api.poe2scout.com/swagger/index.html) <br>

Custom emoji references can point to application-owned or server-owned emojis.
The older setup used extra servers for emoji storage; the mapping strings alone
do not identify where an emoji is hosted. Discord documents a limit of
[2,000 application-owned emojis](https://docs.discord.com/developers/resources/emoji#application-owned-emoji),
managed through the Developer Portal or API. A regular unboosted server has
[50 static and 50 animated slots](https://discord.com/blog/beginners-guide-to-custom-emojis).
These are separate quotas; do not apply the server limit to the application.

### # gibcat
It's just a simple call to a [free cat pic API](https://thecatapi.com)

## Emoji maintenance

The versioned audit and downloader let each contributor check emoji coverage.
Run these commands from the repository root after installing the project
requirements:

```bash
python tools/audit_item_emojis.py --league 'Runes of Aldur'
python tools/get_currency_icons.py emoji_audit/icons/missing-soul-cores --report emoji_audit/reports/missing-item-emojis.json --category ultimatum
```

The audit creates `emoji_audit/reports/missing-item-emojis.json`. This report,
local findings, saved catalogues, and downloaded icons stay in Git-ignored
`emoji_audit/`. Documentation contains instructions rather than a published
missing-item count or list. Contributors regenerate their own results locally.
The bot depends only on its runtime mapping and shared lookup code.

Only NPC currency-exchange categories in `bot/util/emoji_loader.py` are checked;
uniques, non-exchange categories, and separators are excluded. Review that
allowlist when upstream categories change. Use `--input path/to/items.json`
to audit a saved `/Items` response, or `--output path/to/report.json` to choose
a different destination; keep custom outputs in an ignored folder.

For an application upload plan, optionally supply `--application-emoji-count N`
with the current full Developer Portal inventory, including unused uploads.
The report deduplicates mapped IDs and estimates one new upload per missing key.
Without that inventory, capacity remains explicitly unverified. An over-limit
plan exits with code 2. Application and server quotas are separate; this tool
does not check server capacity or upload emojis.

The downloader also accepts a catalogue/category URL instead of `--report`.
It accepts PascalCase/camelCase fields, filters non-exchange entries even from
older reports, and saves lowercase filenames with underscores between words:
`soul-core-of-cholotl` becomes `soul_core_of_cholotl.png`. Accents are normalized
to ASCII (for example, `mórrigans-insight` becomes `morrigans_insight.png`).
These filenames follow the project's emoji naming convention and
[Discord's permitted emoji-name characters](https://support.discord.com/hc/en-us/articles/360036479811-How-to-Add-Custom-Emojis-on-Discord); the JSON mapping
keys retain their exact full API IDs, including hyphens and accents. Emoji names
inside `<:name:id>` use the actual name assigned in Discord.

Repeat `--category` to select several categories or omit it for all eligible
entries. Existing hyphenated downloads are renamed locally when the new filename
does not exist; existing destination files are preserved. Keys that normalize to
the same upload filename are rejected before any downloads. Missing URLs, HTTP
failures, and non-PNG responses produce a nonzero exit status while other downloads continue. Requests use timeouts. Category
URLs process only the supplied page; use a complete `/Items` catalogue or its
audit for full coverage.

Run `python tools/run_tests.py` to check runtime and maintenance behavior with
external services faked and network connections blocked.

### Exporting application emoji IDs from the browser

Open your application's **Emojis** page in the Discord Developer Portal, open
the browser developer tools **Console**, and paste the entire contents of
[`tools/export_application_emojis.js`](tools/export_application_emojis.js).
Switch to **General Information**, then back to **Emojis** without reloading the
page. The script watches the next successful full emoji-list response and
downloads `application-emojis-APPLICATION_ID.json`. This reads the Portal's
normal response; the script itself makes no requests, reads no credentials, and
does not upload, rename, or delete emojis. It restores its hooks after exporting
or after three minutes. To stop earlier, run `farmerEmojiExport.stop()`.

The JSON contains the application ID, export timestamp, distinct emoji count,
and all emoji names, exact string IDs, animation flags, and Discord references.
`references_by_name` contains references for unique Discord names; duplicate
names remain in the full `emojis` array and are flagged in `duplicate_names`.
No uploader/account data is included. Keep this generated file inside ignored
`emoji_audit/`.

Discord names are not automatically changed into API mapping keys: shortened
names and normalized accents cannot be reversed reliably. Use the export with
the local download manifest and existing mapping to match full API keys before
updating `bot/util/item_emojis.json`.

If tab switching does not issue a fresh request (for example, the Portal caches
the list), use the browser **Network** panel to copy the JSON response from the
application's full emoji-list GET request, then pass that object to
`farmerEmojiExport.fromResponse(PASTE_JSON_OBJECT_HERE)`. Do this while the
exporter is still active. The helper supports fetch and XHR responses; its live
behavior depends on the Portal's current request implementation.

If no file appears, check the browser's download history and run
`window.farmerEmojiExport?.status` in the same Console. `undefined` means the
helper is not installed in this page context; `waiting` means no valid list has
been captured; `stopped` means it timed out or was stopped without capturing a
list. Paste the script again if needed, then switch tabs without reloading.
`captured` means the JSON is available, even if the browser did not save a file.
Run `farmerEmojiExport.download()` to retry saving it. Alternatively, run
`copy(JSON.stringify(farmerEmojiExport.result, null, 2))` in the Developer Console
and paste the clipboard into a local JSON file under `emoji_audit/`.
The helper can request a download but cannot confirm that the browser saved it.

## Backfilling price history

`tools/backfill_snapshots.py` rebuilds hourly snapshots that R2 is missing, for
example when the collector is set up days after a league starts or was offline.
It uses PoE2Scout's per-item price history and writes the same
`exchange-snapshot.json` format as the collector, so the bot needs no changes.

### Before you start

1. Install the project requirements in a virtual environment (see the
   [README](README.md#local-setup)).
2. For a new league, point the collector at it and set `R2_SNAPSHOT_PREFIX` in
   `.env` to its folder, such as `curated/poe2scout/v1/league=new-league-name/`.
   Recreate the bot container afterwards so it reads the new value.
3. Let the collector store at least one snapshot if you can. The tool then has
   real prices to check its results against.

### 1. Build locally

```bash
python tools/backfill_snapshots.py build
```

This picks the current softcore league, looks back 30 days, and rebuilds only the
hours R2 does not have. Files go to the Git-ignored `backfill/<league>/` folder;
nothing is uploaded. Expect about 10 minutes for 1,150 items and roughly 1.4 MB
per snapshot. If downloads fail, run the same command again to resume.

Read the check results before continuing:

- **Currency prices** should match almost completely. Below 95%, the tool stops
  without writing any snapshots.
- **Unique prices** match less often (73% in the first run) and do not stop the
  build. PoE2Scout applies some of their updates an hour late.
- **No live snapshots overlap** means nothing could be checked. Compare a few
  prices with poe2scout.com yourself.

### 2. Add a write key

The bot's R2 key should stay read-only. Create a Cloudflare R2 token with
**Object Read & Write** for the snapshot bucket only, with a short expiry, and add
it to `.env`:

```dotenv
R2_UPLOAD_ACCESS_KEY_ID=your_temporary_key_id
R2_UPLOAD_SECRET_ACCESS_KEY=your_temporary_secret
```

Do not recreate the bot container while these lines are present: Compose passes
all of `.env` to it.

### 3. Upload

```bash
python tools/backfill_snapshots.py upload --dry-run
python tools/backfill_snapshots.py upload
```

The dry run shows the file count, size, and destination. The upload skips hours
already in R2 and never overwrites a file, so it is safe to run again if it stops.

### 4. Check and clean up

- Open a new `/market-menu` and view a 7D chart. The bot sees new files within
  about a minute, without a restart. The chart footer shows the dates covered.
- Remove the two `R2_UPLOAD_` lines from `.env` and revoke a temporary token.
  Do not revoke a key the collector uses.
- Delete the `backfill/` folder when you no longer need it.

### Options

| Option | Command | Purpose |
| --- | --- | --- |
| `--league "Name"` | both | Use another league, such as a hardcore or ended one |
| `--prefix path/` | both | Use another R2 folder; default is `curated/poe2scout/v1/league=<league>/` |
| `--output folder` | both | Use another local folder instead of `backfill/` |
| `--days N` | `build` | Look back further or less than 30 days |
| `--end 2026-12-25T20:00` | `build` | Stop before this UTC hour; needed for ended leagues. Such runs start over instead of resuming |
| `--rate N` | `build` | Requests per second (default 2) |
| `--dry-run` | `upload` | Show what would be uploaded |

Use the same `--league`, `--prefix`, and `--output` values for both commands.

### Troubleshooting

| Message | What to do |
| --- | --- |
| `Access Denied` during upload | The key cannot write. Add the `R2_UPLOAD_` settings above, then run `upload` again |
| `Warning: the bot reads ...` | `R2_SNAPSHOT_PREFIX` points to another league or folder, so the bot would not see these files |
| `Choose one league with --league` | The league was not recognized, or several are current. Pick a name from the printed list |
| `... histories failed` | PoE2Scout was unavailable or limiting requests. Run `build` again, with a lower `--rate` if it repeats |
| `Rebuilt prices do not match` | PoE2Scout may have changed its data. Do not upload; investigate first |

### What the data means

- As in live snapshots, an item without a new trade keeps its last known price.
  `price_observed_at` holds the real observation time.
- PoE2Scout records uniques only a few times a day. Between those times, their
  chaos and divine prices move only because exchange rates change.
- Prices from the first days of a league come from few trades and can spike.
- Rebuilt records have `"backfilled": true`. Only curated snapshots are created,
  not the collector's raw and normalized files.

## Item emojis
`bot/util/item_emojis.json` maps item API IDs (and indicators such as `green-up`)
to Discord emoji strings. Edit this JSON object to add or replace an emoji:

```json
{
  "exalted": "<:exalt:1355493424207237210>",
  "default-item": "📦"
}
```

Both market commands load this file through `bot/util/emoji_loader.py`.
Restart the bot after editing it. The JSON file is versioned and included in
the Docker image by the existing `COPY bot ./bot` instruction.

An unmapped exchange item uses `default-item`, with 📦 as the built-in fallback. It reserves
an emoji position before the monospace cells instead of a narrow text bullet.
You can replace `default-item` with a custom Discord emoji reference. Actual
spacing still depends on the Discord client, and long rows may wrap on small
screens. The legacy command also keeps missing items, cutting large results at
whole rows with a note directing users to `/market-menu`.

Unique and non-exchange item rows show their names/prices without an item emoji
or placeholder. Their price-reference currency markers and change indicators
remain available; the item rows and ranking headers start at the text column.

Mapping keys must retain the full currency API ID. The emoji name
inside `<:name:id>` can be shorter; copying that short name into the JSON key
can prevent lookup even when the emoji is already uploaded.

## Market menu price layout
`/market-menu` category pages use the original `/poe2scout` table style:
item emoji, a single monospace span with the name on the left and price on the
right, currency emoji, and a change indicator. Column widths are measured across
the category so they stay consistent between pages. Names longer than 40
characters are shortened with an ellipsis; line breaks and backticks are
normalized to keep each item on one row. Missing comparisons show `---`.
Existing currency selection, divine conversion, snapshot metadata, and
pagination remain available.

### Top gainers and top losers
Open `/market-menu`, then choose **Top Gainers** or **Top Losers**. Category
pages now show 15 category buttons to leave space for these two entry points.
Ranking pages show aligned **Item**, **Price**, **Change**, and **Qty** columns,
with item emojis for exchange currencies and green/red change indicators. Names are shortened to 28
characters in rankings, and column widths stay consistent between pages.

- Gainers rank the largest positive percentage first; losers rank the largest
  negative percentage first. Changes that round to zero are omitted.
- Buttons switch direction, currency items/uniques, and reference currency.
  Direction/type/reference changes return to the first ranking page. **Categories**
  returns to the previous category page with the selected reference preserved.
- Price and percentage always use the selected reference in these rankings;
  expensive items are not automatically converted to divines. A change in the
  selected currency's value can also affect the reported percentage.
- Comparisons use the newest two snapshots, matching realm, league, item kind,
  category, identity, and reference. Unique names bridge older snapshots that
  lacked stable IDs. Missing matches, ambiguous duplicates, invalid prices, and
  nonpositive previous prices are excluded. A current price of zero can show a
  100% loss. Missing or invalid quantity displays `—`.
- **Qty** is `current_quantity` from the newer snapshot. Its upstream meaning
  has not been verified; it is not labeled as traded volume. No arbitrary
  minimum quantity is imposed, so small-quantity outliers remain visible.
- Comparison timestamps, collection interval, snapshot age, and observation
  staleness are shown. No fixed one-hour interval is assumed. Two chronologically
  ordered snapshots are needed; the menu disables entry buttons with only one.

### Price charts
Category and ranking pages have a dropdown listing the items on the current page.
Choosing one replaces the table with a price chart; **Back to prices** returns to
the same page. Discord cannot make lines of embed text clickable, so the dropdown
stands in for per-row buttons.

- 24H, 3D, and 7D show one point per hourly snapshot. 30D is hourly until about a
  week of history exists, then every 2 and finally every 4 hours.
- 24H labels every hour; longer charts label every 6 hours, day, or 3 days.
  Times are UTC. Discord images are static, so charts have no hover values.
- Prices always use the selected reference currency, without divine conversion.
- Windows end at the menu's snapshot. The footer shows the dates covered,
  which can be shorter than the timeframe when snapshots are missing.
- Uncached timeframes download several R2 snapshots, so the first chart is
  slower. Prices are then kept in memory for all items until the bot restarts.

History loading lives in `bot/services/price_history.py` and drawing in
`bot/services/price_chart.py`.

Ranking calculations live in `bot/services/market_movers.py`, independent of
Discord. This feature does not implement arbitrage or change collection in R2.
