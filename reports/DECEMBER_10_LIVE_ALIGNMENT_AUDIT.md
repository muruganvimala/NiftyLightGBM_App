# December 10 Live Alignment Audit

Read-only analysis of the stored files. No broker access, collector/scheduler run, training, or edits to datasets/models. Scripts: session `files/audit_dec10.py`, `audit_dec10b.py`. The decision table was built with the configured defaults (index/futures/OI delay ≤ 120 s, options age ≤ 300 s, options wait ≤ 30 s).

## Files and schemas
| Source | File | Rows (total / Dec 10) |
|---|---|---|
| Index (prospective) | `data/raw/index/nifty_5min_prospective.csv` (timestamp, OHLCV, retrieved_at, data_available_at) | 32 / 32 |
| Futures price | `data/raw/futures/nifty_futures_5min.csv` (+ contract_token, symbol, expiry) | 410 / 32 |
| Futures OI | `data/raw/futures/nifty_futures_oi_5min.csv` | 410 / 32 |
| Options | `data/raw/options/nifty_options_snapshots.csv` (20 columns) | 1,544 rows, 6 snapshots / 236 (2 snapshots on Dec 10 → 472 rows) |

## Saved records (Dec 10)
- Index: 32 candles 09:15–11:50 IST, no duplicates, no nulls, 0 invalid OHLC, contiguous 5-minute spacing (31 gaps of exactly 5 min), volume = 0 for all rows (index feed has no volume; not usable as a volume feature).
- Futures `NIFTY29DEC26FUT` (token 58875, expiry 2026-12-29): 32 price + 32 OI rows, 09:15–11:50. No post-session rows. Timestamps are identical to the index timestamps (0 missing either way) → step 2 confirmed.
- Options snapshot `bcaac28f-…` (11:58): 236/236 contracts, 118 CE + 118 PE, single expiry 2026-12-15, 118 strikes, no null OI/underlying. Feed timestamps 11:56:30–11:58:18; capture completed/available 11:58:18.69.

## Retrieval / availability (step 3–4: batch assessment)
- **Index**: all 32 rows share one `retrieved_at` = `data_available_at` = 11:58:00.96. Availability lag after candle end ranges from 3 min 1 s (11:50 candle) to 2 h 38 min (09:15 candle). → Entire day retrieved retrospectively in one batch.
- **Futures price**: 3 rows (09:15–09:25) retrieved 09:34:36; 29 rows (09:30–11:50) retrieved 11:58:03. Lag 3 min–2 h 23 min.
- **Futures OI**: same split (3 at 09:34:37, 29 at 11:58:04). 
- Honest `data_available_at` was kept (not backdated), but only the latest candle of each source was fetched promptly.
- Cause: only two collection cycles ran on Dec 10 (09:34 and 11:58); the 09:34 index fetch failed, and the 11:58 cycle was a manual off-slot run (a scheduled slot would be ≈12:00:xx, giving 10–30 s lag).

## Decision-time results (steps 5–7, 11–12)
Candidate index timestamps: 32.

| Tier | Usable samples |
|---|---|
| Index only | **0** |
| Index + futures | **0** |
| Index + futures + OI | **0** |
| Index + futures + OI + options | **0** |

Exclusion reasons (counts of 32): `index_stale` 32, `futures_stale` 32, `oi_stale` 32, `options_missing` 32 (the options snapshot is later than every decision window). 
- Even the newest candle (11:50, ends 11:55) was available 180.96 s after completion, over the 120 s limit, because collection ran 3 min after the candle ended.
- Sensitivity (diagnostic only, delay limits relaxed to 4 h, not a recommended policy): `usable_*` is still **0**. 31 of 32 candles are `superseded` (the next candle was already available at the same instant, so they are not the latest candle at the decision), and the only non-superseded candle (11:50) has no target because the 11:55 candle is not yet collected. This confirms the policy correctly rejects retroactive batches.
- `assert_no_lookahead` passed.
- Decision time for the 11:50 candle, if limits were ignored, would be 11:58:18.69 (latest availability, options). Not used.
- Target/session rules: 31 labels computed (DOWN 12, SIDEWAYS 9, UP 10 — counts are 0/1/2 = 12/9/10); the last candle (11:50) has no label; no label crosses a gap (no gaps) or session boundary.

Accepted observations (policy-valid in isolation): futures and OI rows for 11:50 matched the index candle and were complete; the options snapshot was complete (236/236) and fresh by feed (oldest feed 108.7 s old at capture < 300 s). Rejected: all index/futures/OI delays > 120 s, as above; the 09:34 options snapshot (9:34:51) precedes none of the candles' decision windows other than candles ending ≈09:20–09:35, which were all superseded/stale.

## Options OI change eligibility (steps 8–10)
- Snapshot `bcaac28f` is complete and fresh; its token set and expiry equal those of the previous complete snapshot (`7522a0d3`, 09:34:51).
- Stored `oi_change_interval_minutes` = 143.455 min (constant for all 236 rows), matching the time gap between the two snapshots. Valid previous snapshot, but the interval is far outside the 4–6 min tolerance.
- Feature builder output for that snapshot: `option_call_oi_change` and `option_put_oi_change` = **NaN**. So the 143-minute delta is **not** treated as a five-minute change. Confirmed.
- The earlier 09:34 snapshot has no OI change (previous snapshot was Dec 7, a different session). Likewise NaN.
- OI **levels** (call/put OI totals, PCR, OI walls, top-3 shares, underlying price) are independent of the interval and valid for the 11:58 snapshot (PCR 0.771; call/put totals 182.8M/141.0M; walls 26000 CE / 25900 PE). They can safely be used as level features once the snapshot is causally available at a decision. The 143-minute delta itself could only be a separate, explicitly named long-interval feature, never a 5-min OI change.

## Remaining issues
1. **0 valid aligned samples** — Dec 10 data were collected too late and in batches; they are historical-quality, not prospective samples.
2. Only one prompt (on-time) cycle is needed per 5-minute slot; continuous scheduled collection at slot + ~10–30 s is required to produce usable samples. Prior data (Dec 1–7) is also retroactive.
3. Options OI-change features need two consecutive snapshots 4–6 min apart; the current cadence of manual runs never provides that.
4. The 09:34 index failure left no prospective index data for 09:15–09:30 at the time; the first index availability time is 11:58.
5. Index volume is always 0, so index-volume features are unavailable (futures volume is available).
6. Futures premium vs. spot can be checked once usable samples exist (11:50 futures close 25,978.4 vs index 25,859.4); this single point should not be treated as a feature sample.
7. Single futures contract, no rollover handling; expiry 2026-12-29 is the near contract for the whole window.
8. The decision-time policy stays unchanged and unvalidated on genuinely prompt live data.

## Readiness
Dec 10 data validates collection mechanics (saving, schemas, timestamps, no duplicates, OI-interval protection) but contributes **0 usable causal training samples**. Status: collection works; sample accumulation requires a continuous scheduled run.
