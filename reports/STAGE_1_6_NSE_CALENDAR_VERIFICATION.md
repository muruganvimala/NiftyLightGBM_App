# Stage 1.6: NSE calendar verification

## Decision: NOT CLEARED

The official documents establish several important individual dates, including
a holiday amendment missed in Stage 1.5. They do **not** establish a complete
set of regular and exceptional sessions, cancellations and revisions through
2026-12-10. The official NSE holiday and circular search pages and the holiday
API timed out; a complete revision search therefore remains outstanding.
Indexing by a general search engine is not proof that no other circular exists.
The calendar was not extended.

* Verified production coverage remains **2024-12-09 through 2026-01-02**.
* Old and current ID: `nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`.
* New ID: **none**. Every date from 2026-01-03 through 2026-12-10 remains
  `calendar_not_covered`, even when a particular date is individually supported
  by an official document below.
* This decision concerns dataset readiness as a whole; the independent
  metadata-writer and availability assumptions in Stage 1.5 also remain open.

## Evidence inspected

All document hashes below are SHA-256 over the downloaded PDF bytes, retrieved
from the linked official NSE archive on 2026-12-10. The original 2026 holiday
PDF hash matches the copy used by the existing calendar. Publication dates
are those printed in the circulars, not PDF metadata or search snippets.

| Official Capital Market document | Publication | SHA-256 | Relevance / verification status |
|---|---|---|---|
| [NSE/CMTR/71775](https://archives.nseindia.com/content/circulars/CMTR71775.pdf) | 2025-12-12 | `aa97e0afc0ce394097f2fc62631c68e3c2e4c7c23541ed35f21d9fc06b0dcacb` | Original 2026 holiday list and announcement of Nov 8 Muhurat; later amended. PDF inspected. |
| [NSE/CMTR/72260](https://archives.nseindia.com/content/circulars/CMTR72260.pdf) | 2026-01-12 | `c5d32a838b46d5044717b830a4793479a51a40f8e4e19d3896c65682d15b6ebc` | **Adds 2026-01-15 as a Capital Market trading holiday** for the Maharashtra Municipal Corporation election, partially modifying 71775. PDF inspected. |
| [NSE/CMTR/72349](https://archives.nseindia.com/content/circulars/CMTR72349.pdf) | 2026-01-16 | `70458f7b8126f47584d4bc402a78dde357e42dbebaa5d53cfce0c70c82dabfc3` | 2026-02-01 live budget session; PDF inspected. |
| [NSE/CMTR/76941](https://archives.nseindia.com/content/circulars/CMTR76941.pdf) | 2026-10-19 | `ce94ee1c54d98eccdf3c30fa0673ae2b6a49ea4ed4a72fb83d826f4359f71d58` | 2026-11-08 live Muhurat schedule; PDF inspected. |
| [NSE/CMTR/72347](https://archives.nseindia.com/content/circulars/CMTR72347.pdf) | 2026-01-16 | `53b03433ef071c4afc2b614b87602bfb06db70ee2765de383a6fce0b7c189dba` | 2026-01-17 is a **mock**, not a live session. PDF inspected; its printed internal circular number says `10/2025` despite the 2026 publication date. |
| [NSE/CMTR/77754](https://archives.nseindia.com/content/circulars/CMTR77754.pdf) | 2026-12-03 | `16b68026f1561bcbab2fe69beb0a73a7f1150c3a1bdc6c438a75e75308b7a440` | 2026-12-05 is a **mock**; the circular also announces live closing-auction modality changes effective 2026-12-07. PDF inspected. |

The [official NSE holiday page](https://www.nseindia.com/resources/exchange-communication-holidays),
official circular search page and holiday API could not be retrieved: each
timed out. The two linked documents identified by 77754 as NSE/CMTR/77355 and
NSE/CMTR/76963 returned HTTP 404 at their corresponding
`archives.nseindia.com/content/circulars/CMTR*.pdf` URLs. Their contents and
the implications for NIFTY index candle availability remain unverified. No
hash or publication claim is assigned to those unavailable documents.

## Holidays and session classification for the requested period

All times are IST. These are **individually documented findings**, not a
complete verified exchange calendar or an authorization to use these dates in
production. In particular, no regular 2026 session dates were certified solely
by their weekday. The current calendar implements regular sessions as
non-holiday weekdays within its verified coverage, so extending its coverage
without an exhaustive exception/revision check would incorrectly certify
unknown dates.

### Exchange holidays

Circular 71775 lists the following Capital Market weekday holidays within the
requested interval: **Jan 26; Mar 3, 26, 31; Apr 3, 14; May 1, 28; Jun 26;
Sep 14; Oct 2, 20; Nov 10, 24**. Circular 72260 additionally establishes
**Jan 15** as a trading holiday. These are non-trading Capital Market dates;
market-session hours do not apply. This explicitly corrects the incomplete
Stage 1.5 evidence summary, which did not include the Jan 15 amendment.

Circular 71775 also lists **Feb 15, Mar 21 and Aug 15** as holidays falling
on weekends. It lists **Nov 8** for Diwali Laxmi Pujan with an explicit
Muhurat-session exception; see below. Its Dec 25 holiday is beyond this task's
requested end date. No claim is made that the above list contains every
subsequently declared closure.

### Individually documented special and mock sessions

| Date | Official classification and scheduled hours | Treatment under existing V2 policy |
|---|---|---|
| 2026-02-01, Sunday | 72349: live Union Budget session, pre-open 09:00-09:08, normal market **09:15-15:30**; T+0 session not scheduled. | `special_full` is compatible with the standard grid **if** later included in a verified complete calendar. Still uncovered in production. |
| 2026-11-08, Sunday | 76941: live Muhurat session; detailed schedule follows. | `muhurat` is unsupported for collection and V2 context. The prior-session chain must not skip it to use an older session. Still uncovered in production. |
| 2026-01-17, Saturday | 72347: **mock**, primary normal market 10:15-13:00; disaster-recovery mock 14:00-14:30. | Not a live session and not a candidate `special_full` session. |
| 2026-12-05, Saturday | 77754: **mock**, first normal-market phase 08:45-10:00; second 13:45-15:30. | Not a live session and not a candidate `special_full` session. |

The two inspected mock circulars are examples, not an exhaustive listing of
all mock or live exceptional sessions. No separate shortened live session was
verified during this investigation. This is not evidence that none existed.

### November 8 Muhurat: complete circular schedule

Circular 76941 gives the following schedule:

* Main pre-open order entry: 14:05-14:10 for limit and market orders;
  14:10-14:15 for limit orders, with random closure during the final two
  minutes. Order matching and trade confirmation 14:15-14:17; buffer
  14:17-14:20.
* Continuous normal market opens 14:20. For Closing Auction Session (CAS)
  securities, normal market closes 15:15; reference-price calculation and
  transition run 15:15-15:20. CAS order entry is 15:20-15:25 for limit and
  market orders, then 15:25-15:30 for limit orders with random closure during
  the last two minutes; matching and confirmation 15:30-15:35; transition
  15:35-15:50; post-close 15:50-16:00.
* For non-CAS securities, normal market closes **15:30**. The different CAS
  and non-CAS close times cannot be represented faithfully as one uniform
  normal-market close without qualification. This does not change the existing
  policy to exclude the entire Muhurat session from V2 context.
* Other sessions: block deal 13:50-14:05; special pre-open for IPO/relisted
  securities 14:05-14:50 with random closure in the last ten minutes; normal
  market for those stocks 15:05-15:30; illiquid call auction 14:25-15:10 with
  random closure in the last minute; trade modification cut-off window
  14:20-16:15.

## Remaining verification needed

1. Obtain the official Capital Market circular/revision index and holiday
   information for the full relevant period, including later corrections,
   unexpected closures and every live exceptional session. Check any results
   against the actual PDFs and record hashes. The 2026-01-15 amendment
   demonstrates why the initial holiday list alone is insufficient.
2. Obtain and inspect the CAS documents referenced by 77754, verify their
   applicability to NIFTY index candles and the 15:25 candle, and reconcile
   any affected session grids. The December 5 test schedule itself is mock
   data and must not be used to infer live market hours.
3. Once evidence is complete, make an explicit calendar update for the
   supported interval, include each applicable holiday and session with
   evidence, bump the version and compute a new content-derived ID. Preserve
   exclusion and strict previous-session handling for Muhurat/short sessions,
   and leave any dates beyond verified coverage unknown.

## Code and offline verification

`config/nse_calendar.json` and production calendar code were not changed.
`tests/test_trading_calendar.py` adds synthetic candidate-calendar tests:
the Jan 15 holiday, Feb 1 Sunday session and Nov 8 Muhurat are modeled only
in a synthetic fixture; the fixture verifies session ordering, unsupported
Muhurat and non-skipping context behavior. Separate assertions prove the real
calendar still refuses representative 2026 dates, the production ID stays
unchanged, and the synthetic candidate has a different content-derived ID.
These fixtures do not certify complete 2026 coverage.

* Focused calendar tests: **33 passed**.
* Full offline `python -m unittest discover -s tests -t .`: **315 passed**.
  Dotenv loading and bytecode generation were disabled.
* No V2 dataset was generated; no model was trained or evaluated; no actual
  candle, validation or test partition, `.env`, or broker API was accessed.
  No packages or V1 artifacts were changed.
