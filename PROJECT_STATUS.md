# Project status

Updated: 2026-12-27

## Current decisions
- Changelog updates are required for every PR merged into `main`, including documentation-only changes and hotfixes. Keep the upcoming entry current on `dev` across sessions, with a new release version and matching final PR title; follow [the full changelog and versioning rules](AGENTS.md#changelog-and-versions).
- Work on `dev`. The pagination module is `bot/commands/pagination.py`, its class is `Pagination`, and startup/exports/tests use the new names. The rename preserves command behavior; the user confirmed `/market-menu` works in Discord.
- Release `0.2.0` (PR #14, price charts) was merged and deployed on 2026-12-26; `main` is at `c708789`. Pending work on `dev` is recorded under `0.3.0` with draft PR title `Remove the poe2scout command`.
- The old `/poe2scout` command was removed on 2026-12-27; `/market-menu` is the only price command. PoE2Scout remains the upstream data source, so its name still appears in tools, R2 paths, and attribution.
- Price charts open from a dropdown under category and movers tables, using sampled R2 snapshots (24H/3D/7D/30D). Dropdown options omit item emojis because one invalid emoji ID in a component makes Discord reject the whole message.
- The user wants no long comments or docstrings: only short one-liners where code is hard to follow.
- Runtime item emojis apply only to the shared NPC currency-exchange category allowlist. Unique/non-exchange rows have no item emoji or placeholder; reference markers and change indicators remain. Exact full API IDs stay mapping keys; fallback is configurable `default-item` (📦).
- Supported commands are consolidated under `tools/`; tests/docs use the new paths. The user wants current documentation and active assets, without archived investigations, old audit runs, or session-review notes. The snapshot investigation, local archive, and superseded review/cleanup reports have been removed along with their references.
- Current DEV PNGs remain in ignored `icons/missing_exchange/`, with `icons/farmerbot_dev_emojis.zip`. Active manifests/catalogues and the inventory export remain under ignored `emoji_audit/`. Runtime mappings are unchanged; DEV uploads need their own IDs.
- Architecture docs describe implemented bot-side movers and planned warehouse/arbitrage work. `.dockerignore` limits the build context to runtime inputs.
- The user considers the table alignment sufficient with Unicode `heavy-equals-sign` (🟰) for neutral changes and has decided against adding percentage padding for now. The neutral branch emits fixed `+0.00%`, preventing `+-0.00%` for tiny negative changes. Keep the current row spacing; no padding work is pending.

## Verification
- All 113 offline tests pass on Python 3.12 (98.67% bot coverage) after dropping 7 low-value tests on 2026-12-27 and replacing hardcoded emoji ID checks with a format check for every mapping value. Sample chart PNGs were inspected visually. Comment cleanup was checked to leave the Python syntax trees unchanged apart from docstrings and `pass`.
- The user confirmed the first chart version works in live Discord from the local Docker build. On 2026-12-26 R2 held only 14 hours of snapshots (about 1.35 MB each), loading in 0.6s. The denser hourly charts were not yet tried in Discord, and week/month load times are unmeasured. The Node exporter tests were not run.

- `tools/backfill_snapshots.py build` was run on 2026-12-26 for Conquerors of Wraeclast: 334 local snapshots (462 MB) in ignored `backfill/`, 2026-12-11 23:00 to 2026-12-25 20:00 UTC, no gaps before live data. Against 14 live snapshots, 100% of currency prices matched; uniques matched 73%, or 97% allowing for PoE2Scout applying some updates an hour late.
- The 334 backfilled snapshots were uploaded to R2 on 2026-12-26 and verified by key and size; the bot's read-only key loads them. Uploads used a separate temporary write key, which should be removed from `.env`.

## Remaining work
- First chart loads from R2 in the bot container took 7.5s for 7D and 4.2s for 30D (with 7D cached), peaking at 220 MB in a test process. Recheck on the VPS.
- The new deploy workflow (tests first, tested commit, build before replace) is untested until the next merge to `main`; check the run and the bot in Discord afterwards.
- Before releasing `0.3.0`, merge `main` into `dev` (the `main` ruleset requires an up-to-date branch), ensure the heading matches the final PR title, and let Python 3.12 CI pass.
- Known bug, not yet fixed: `/gibcat` does not defer and can miss Discord's 3-second limit.
- Before further emoji upload planning, confirm the actual target application's current quota and complete inventory, including unused uploads; local mapping counts are not a live inventory check.
- `/market-menu` reads R2 snapshots. Restart after a separately authorized runtime deployment. Movers retain **Qty**; upstream volume semantics and current collector freshness remain unresolved.
- Confirm operator contact and hosting practices before publishing privacy/terms documents.
