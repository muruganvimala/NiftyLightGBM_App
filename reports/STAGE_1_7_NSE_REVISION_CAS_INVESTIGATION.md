# Stage 1.7: NSE revision and closing-auction investigation

## Decision

**Stage 1.6 is not cleared for reconsideration as an extension of calendar
coverage. V2 dataset generation remains NOT CLEARED.** The two previously
unavailable CAS circulars were found as ZIPs and inspected. They reveal
important changes to index dissemination and to the underlying stock trading
regime. However, the official circular index and holiday page timed out again,
so a complete revision and exception search for 2026-01-03 through
2026-12-10 is not established. The broker's five-minute NIFTY candle semantics
and availability around CAS also remain unverified.

The production calendar was not changed. Its loaded ID remains
`nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`, with verified coverage
2024-12-09 through 2026-01-02. Later dates remain outside coverage. Its file
SHA-256 recorded during this investigation was
`e3c8a785e229a6646960ed26693162c849edc6606a14159c11f317f63ea7ff91`.

## Research scope and completeness

The [official circular index](https://www.nseindia.com/resources/exchange-communication-circulars)
and [official holiday page](https://www.nseindia.com/resources/exchange-communication-holidays)
timed out. Official archive PDFs and ZIPs were retrieved directly, and their
contents inspected. Search-engine results were used only to discover leads,
not as evidence of a date, an actual session or completeness. This is a
bounded investigation, **not an exhaustive index of all amendments, special
sessions, shortened sessions or emergency closures**. The previously missing
January 15 holiday demonstrates why a list of known circulars is insufficient.

The findings below refer to the Capital Market segment, except where expressly
identified as an index, derivatives or SEBI rule. Dates of issuance are those
printed on the documents. Hashes are SHA-256 of the downloaded document bytes;
for ZIPs, both archive and relevant contained document hashes are recorded.
Documents were retrieved by 2026-12-10. All times are IST.

## Official evidence

| Document and official URL | Published / updated | SHA-256 | Finding |
|---|---|---|---|
| [NSE/CMTR/71775](https://archives.nseindia.com/content/circulars/CMTR71775.pdf) | 2025-12-12 | `aa97e0afc0ce394097f2fc62631c68e3c2e4c7c23541ed35f21d9fc06b0dcacb` | Original 2026 Capital Market holiday schedule, subsequently amended; announces November 8 Muhurat. |
| [NSE/CMTR/72260](https://archives.nseindia.com/content/circulars/CMTR72260.pdf) | 2026-01-12 | `c5d32a838b46d5044717b830a4793479a51a40f8e4e19d3896c65682d15b6ebc` | Partial modification of 71775: 2026-01-15 is a trading holiday. |
| [NSE/CMTR/72349](https://archives.nseindia.com/content/circulars/CMTR72349.pdf) | 2026-01-16 | `70458f7b8126f47584d4bc402a78dde357e42dbebaa5d53cfce0c70c82dabfc3` | Live Sunday Budget session 2026-02-01; normal market 09:15-15:30. |
| [NSE/CMTR/72347](https://archives.nseindia.com/content/circulars/CMTR72347.pdf) | 2026-01-16 | `53b03433ef071c4afc2b614b87602bfb06db70ee2765de383a6fce0b7c189dba` | 2026-01-17 is mock trading, not a live session. Printed internal reference says `10/2025` despite the 2026 issue date. |
| [NSE/CMTR/73362](https://archives.nseindia.com/content/circulars/CMTR73362.pdf) | 2026-03-18 | `c7da4fb3a74954903d9ac2106e16f22679654405774df7abe602f369fd1e8377` | Initial CAS operational guidance. Page 4, section 6.5 distinguishes actual index value, using last continuous-trading prices for CAS stocks, from an indicative index close using auction values. |
| [NSE/CMTR/74466 archive](https://archives.nseindia.com/content/circulars/CMTR74466.zip) | 2026-05-29 | ZIP `11bbe31123cfcb3e8fbd269cc0e2a9f2eed39ca198cb1ff6d41d6bf76b3e4b9d`; `CMTR74466.pdf` `50778523b491d582a7b367c7c7d64aabaefe0bc43eefba16b89364295c71fdbe` | Pages 1-2 and 6: initial CAS schedule, for eligible securities, from 15:15; live implementation scheduled 2026-08-03. PDF and included FAQ inspected. |
| [NSE/CMTR/75479](https://archives.nseindia.com/content/circulars/CMTR75479.pdf) | 2026-07-30 | `17e415f619be6a132f86a4edbc127412f44e90f87e838151d86484e2204022c1` | Page 1 announces CAS live from 2026-08-03. The 2026-08-01 sessions in this document are mock only; their timings are not evidence of live hours. |
| [NSE/CMTR/76170](https://archives.nseindia.com/content/circulars/CMTR76170.pdf) | 2026-09-03 | `0df3137e0dee76bfbe2dd8afda19e992a2bc84c100b95e5c22af72f7df8c86045` | From September 7, extends specified CAS-related futures reference-price and price-band rules to index futures as well as stock futures. This does not establish a NIFTY index candle schedule. |
| [NSE/CMTR/76963 archive](https://archives.nseindia.com/content/circulars/CMTR76963.zip) | NSE cover 2026-10-16; SEBI annex 2026-10-15 | ZIP `efca3ac6aee4bfb755cb3a4c7fab7c9271ed614f5d04df93fcbbac6bf63840f8`; `CMTR76963.pdf` `3bc710fad9fb245b2c7d29a33eaba8ae476bee710b3f1dad969252ef3ce02dd2`; `Annexure.pdf` `b2bd9c92fdc8bd0b0076792a64cc087dd921037085ff402065acafbe3590f244` | Cover forwards SEBI `HO/47/11/11(3)2025-MRD-POD2/I/23843/2026`. SEBI annex pages 2-3, 5-6 revise CAS, derivatives trading and expiry-settlement rules, primarily effective December 7. The cover itself prints department `FUTURES & OPTIONS` and internal circular reference `147/2024`, despite download reference CMTR and date 2026. |
| [NSE/CMTR/76941](https://archives.nseindia.com/content/circulars/CMTR76941.pdf) | 2026-10-19 | `ce94ee1c54d98eccdf3c30fa0673ae2b6a49ea4ed4a72fb83d826f4359f71d58` | Live 2026-11-08 Muhurat, with different CAS/non-CAS close times; excluded by current V2 policy. |
| [NSE/CMTR/77355 archive](https://archives.nseindia.com/content/circulars/CMTR77355.zip) | 2026-11-06 | ZIP `a14a7c6e32c7d08fd86aa94a96687a9dce1ee118d136c9d1455af0fd0b47bfb4`; `CMTR77355.pdf` `436f67ad210501b2500fee99425bc6c15f88e159bf8591ee88b956c50906a5df` | Revised CAS modalities from 2026-12-07; continuous trading for CAS securities to 15:30, followed by CAS. PDF, dissemination workbook and FAQ inspected. |
| 77355 archive, `Annexure A_Data Dissemination.xlsx` | 2026-11-06 circular | `ad9336a45b1047c03ff3ce2c832dee05270eaea7f6989fd17e1b1ad37316251f` | Rows 12-13 distinguish indicative index close (`IndicativeCloseValue`, revised transcode 9207) from indicative CTS VWAP index (`IndicativeCTSVWAPValue`, transcode 8207). The note distinguishes the old dissemination time from the table's nominal timing. This is exchange dissemination, not vendor candle aggregation. |
| [77355 FAQ annex](https://archives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf) | Updated 2026-11-06 | `b0f9ac15a0c1f0f0f7550e90203d140f276bfd63ee383f4406bb3dd608329aad` | Same bytes as ZIP FAQ. Page 4, Q10 differentiates actual index value, indicative CTS VWAP index and indicative index close during CAS. |
| [NSE/CMTR/77754](https://archives.nseindia.com/content/circulars/CMTR77754.pdf) | 2026-12-03 | `16b68026f1561bcbab2fe69beb0a73a7f1150c3a1bdc6c438a75e75308b7a440` | December 5 mock session; refers to 77355 and 76963. Mock timings do not establish live sessions. |
| [NSE Indices equity-index methodology](https://archives.nseindia.com/content/indices/Method_NIFTY_Equity_Indices.pdf) | June 2026, document cover | `0581adce02e07ddbf4b76ee1691f7d29a1218be4fda15c9d036fcc3ac7a3425a` | Describes NIFTY equity indices; it does not establish SmartAPI's intraday bar-construction or publication rules. |

The archive URLs ending in `.pdf` for 76963 and 77355 previously returned
404; that did not mean the circulars did not exist. The ZIP cover and annex
are now available and inspected. No inference is made that the above list is
the entire set of applicable circulars.

## Sessions and revisions established, not a complete calendar

* The original circular lists these weekday holidays within the requested
  interval: January 26; March 3, 26, 31; April 3, 14; May 1, 28; June 26;
  September 14; October 2, 20; November 10, 24. The January 15 election
  holiday was added by 72260. Weekend holidays listed are February 15,
  March 21 and August 15; November 8 has a live Muhurat exception.
* February 1 is an explicitly announced live full Budget session, not a mock
  or an ordinary inferred weekend session. January 17, August 1 and December 5
  are confirmed mocks, not live sessions.
* The November 8 Muhurat normal market opens 14:20; the circular specifies
  15:15 close for CAS securities and 15:30 for non-CAS securities, followed
  by the specified auction and post-close schedule. It is not a regular
  uniform full session; current V2 context excludes Muhurat and does not skip
  it to reach an older session.
* CAS guidance also provides for an index circuit break halting trading for
  the rest of the day. This is a **conditional rule**, not evidence that a
  particular unscheduled closure occurred. We did not establish the absence
  of other shortened live sessions, emergency closures, or later corrections.

The Stage 1.6 report contains the full November 8 schedule and further details
of these individually documented dates. None is added to the production
calendar in this stage. No regular session is certified from weekdays alone.

## CAS timeline and index impact

### Confirmed exchange rules

* From the announced live start of **2026-08-03**, 74466 describes the initial
  CAS for eligible securities: reference-price transition 15:15-15:20,
  auction order entry 15:20-15:30 with random close in its final two minutes,
  and matching/confirmation 15:30-15:35. Section 6.5 of 73362 says that,
  while CAS is in progress, an actual index value uses the last continuous
  trading price for CAS stocks and real-time LTP for non-CAS stocks; a
  separate indicative index close uses CAS indicative equilibrium prices.
  Consequently, the underlying component trading regime changes for the
  15:20 and 15:25 bars even if a vendor continues publishing index bars.
* From **2026-12-07**, 77355 specifies CTS until 15:30 for CAS securities,
  reference-price transition 15:30-15:31, order entry 15:31-15:40 with
  random closure in the last two minutes, matching/confirmation 15:40-15:45,
  transition 15:45-15:50 and post-close 15:50-16:00. Eligible security closing
  prices are auction equilibrium prices, or prescribed fallback prices.
* FAQ Q10 says the actual index uses constituent real-time LTP; a separate
  indicative CTS VWAP index is computed 15:00-15:30; and an indicative index
  close during CAS uses applicable auction prices or reference prices and
  non-CAS VWAPs. The workbook separately identifies dissemination fields.
  These series are **not interchangeable**.
* The enclosed SEBI circular says index derivatives continue until 15:45
  except expiring index derivatives on expiry days, which cease at 15:30;
  its expiry-settlement index is based on constituent VWAPs in the last
  30 minutes of CTS. Those are derivatives and settlement rules, **not proof
  of a NIFTY spot candle or a new spot-session grid**. Most changes take
  effect December 7; the specified unexecuted-order changes are deferred to
  February 8, 2027.

### Existing code and synthetic verification

The standard `SessionSpec` validation grid uses five-minute **start** stamps
09:15 through 15:25 for a 15:30 end; it validates observed candles and does
not create missing candles. The decision table requires a contiguous,
same-session successor and applies availability and supersession checks.

A synthetic three-row execution, with start stamps 15:20, 15:25 and 15:30,
positive closes and each availability one second after its end, produced:

| Decision candle start | Code result |
|---|---|
| 15:20 | `usable_index=True`; target start 15:25, target close 15:30. |
| 15:25 | `usable_index=False`; no valid target. |
| 15:30 | `outside_regular_session`; not usable. |

This proves only the current implementation's behavior under the stated
synthetic inputs, not that any provider supplied such observations in 2026.
Under the initial CAS rules, the 15:20 decision and its 15:25 target are in
the period when eligible constituent stocks use CAS instead of continuous
trading. Under revised rules they fall before the 15:30 transition. The
decision table does not encode this regime distinction or establish the
meaning of the provider's final intraday close.

### Unverified assumptions and risk

The official documents do **not** specify whether the project's NIFTY index
feed supplies every five-minute bar during CAS, whether it aggregates actual
index, indicative close, final official close or another value, whether the
15:25 candle is subsequently revised, or when that candle actually arrives.
They do not prove that the five-minute grid changed or stayed complete.
Actual versus indicative exchange index dissemination also cannot be equated
to the final vendor OHLC candle without vendor documentation or authorized
feed evidence. In particular, do not treat a 15:25 bar close as the auction
index close or assume historical `data_available_at` was observed.

This is a material potential change in feature and label meaning, including
previous-session closing references; it is **not** a demonstrated lookahead
defect in a particular candle. An exchange circular or authorized feed
specification must resolve which series is used, timestamps, completeness,
post-publication corrections and availability before a dataset policy is
approved. No unsupported modification to session hours, features or decision
alignment was made here.

## Remaining blockers and recommended follow-up

1. Obtain the official complete Capital Market circular/revision index for
   the full interval, including corrections, unscheduled closures, special
   live and shortened sessions. Inspect actual documents and archive hashes;
   verify mock sessions separately. The official index timeout remains an
   unresolved evidence gap, not proof of no additional events.
2. Obtain authoritative NIFTY index-feed and intended vendor bar-construction
   specifications for both CAS regimes, including publication and revision
   behavior. Reconcile this with the existing 15:25 target, session grid,
   previous-session references and recorded live availability. Decide
   explicitly whether regime-specific exclusion or other changes are needed;
   do not infer them from cash-equity or derivatives hours alone.
3. Only after the above, reconsider a versioned, fail-closed calendar
   extension and its policy. The Stage 1.5 dataset metadata writer remains a
   separate outstanding implementation, and historical availability remains
   an explicit assumption rather than a recorded arrival.

## Verification and safety

* Full offline suite: `python -m unittest discover -s tests -t .` --
  **315 tests passed** in 43.600 seconds.
* The synthetic decision example above was executed separately. Calendar
  identity, coverage and verified flag were read from the existing loader.
* Python commands disabled dotenv loading and bytecode generation. No
  validation/test partition, broker API or `.env` was accessed; no dataset
  was generated and no model was trained or evaluated. No packages were
  installed; the dissemination workbook was inspected using Python's
  standard-library ZIP/XML readers.
* This stage changes only this report. The production calendar, its coverage
  and ID, V1 artifacts, raw candles and processed data were not modified.
