# [0.3.0]/Remove the poe2scout command

- Removed `/poe2scout`; use `/market-menu` for prices instead.
- Removed low-value tests and replaced hardcoded emoji ID checks with a format check for the whole mapping.
- Changed deployment to run the tests first and build the new image before replacing the running bot.

# [0.2.0]/Add price charts to the market menu

- Added price charts to `/market-menu`: pick an item from the dropdown under a price or movers table.
- Added 24H, 3D, 7D, and 30D timeframe buttons under each chart.
- Added `tools/backfill_snapshots.py` to rebuild missing hourly snapshots from PoE2Scout history.
- Added the `matplotlib` dependency; rebuild the Docker image or reinstall requirements.
- Removed long comments and docstrings across the codebase.

# [0.1.1]/Rename pagination module and organize project tools

- Changed the market menu module and class names to `pagination.py` and `Pagination`.
- Changed the neutral price-change indicator to 🟰 and fixed tiny negative changes displaying `+-0.00%`.
- Changed emoji helper paths to `tools/`; update saved helper commands to the new paths.
- Updated pipeline architecture documentation and removed obsolete investigation notes.
- Added Docker build context filtering for runtime files.

# [0.1.0]/Fix market emoji rendering and add emoji maintenance tools

- Added `/market-menu` with snapshot prices, gainers, losers, and pagination.
- Added `/poe2scout`, `/gibcat`, and price-check moderation.
- Added emoji audit, icon download, and application emoji export tools.
- Added offline tests, coverage reports, and Python 3.12 CI.
- Expanded emoji mappings and limited item emojis to exchange categories.
- Fixed missing-emoji items disappearing and oversized legacy market results.
- Fixed price-change calculations and handling of empty results and request failures.
