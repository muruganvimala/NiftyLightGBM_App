# Stage 1.8: Angel One NIFTY candle and CAS semantics audit

## Conclusion

**The NIFTY five-minute candle semantics needed for V2 remain unverified.**
Angel One publishes historical-candle and CAS documentation, but the
documentation inspected does not specify how SmartAPI constructs NIFTY index
candles during CAS, whether the timestamp is the beginning or end of the bar,
publication delay, or historical revision rules. In particular, it does not
identify the index series used for the candles. These are unanswered questions,
not evidence that the vendor behaves incorrectly.

V2 dataset generation and live use remain **not cleared**. Calendar coverage
ends 2026-01-02; later dates in these regimes are outside that coverage. This
is a read-only investigation and a policy recommendation, not an
implementation.

## Project request and data schema

* [HistoricalDataFetcher](../src/angel/historical_data.py) calls the SDK's
  `getCandleData` with `exchange`, `symboltoken`, `interval`, `fromdate` and
  `todate`. The published
  [Angel One SDK](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartConnect.py)
  maps this method to **POST**
  `https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1/getCandleData`.
  The [vendor historical documentation](https://smartapi.angelone.in/docs/Historical)
  also lists an IPv4/IPv6 `apiconnect-v2.angelone.in` alternative; the public
  SDK default shown is the first host. The installed SDK version and any
  runtime host override were not inspected, so the exact host used by a
  particular past run cannot be independently established.
* [Settings](../config/settings.py) defaults to exchange `NSE`, index name
  `NIFTY` and interval `FIVE_MINUTE`. Exchange and index name can be
  overridden through the environment; no environment values or `.env` were
  read. Requests default to local-clock 09:15 through 15:30 and format their
  date/time strings without an offset. Request windows are limited by the
  code to seven calendar days; the vendor documentation lists 100 days for
  `FIVE_MINUTE` per request.
* [InstrumentMaster](../src/angel/instrument_master.py) selects a unique
  current-master record matching the configured exchange and name and type
  `AMXIDX` or `INDEX`; it does not hardcode a token. The local default cache,
  last modified 2026-12-07, contains one matching record: exchange `NSE`,
  name `NIFTY`, symbol `Nifty 50`, type `AMXIDX`, token `99926000`. This is
  a cache observation, not proof that every historical run or a future
  refreshed master used this token. No master download was made.
* The vendor documentation specifies response rows
  `[timestamp, open, high, low, close, volume]`. The header of
  [nifty_5min.csv](../data/raw/nifty_5min.csv) was inspected and has exactly
  those six columns; no candle records or validation/test partitions were
  read. There is no recorded candle arrival or revision timestamp in that
  header.
* The fetcher parses the returned timestamp, localizes timezone-naive values
  to `Asia/Kolkata`, and converts timezone-aware values to that zone. It does
  not shift the timestamp. This is project behavior; it does not establish
  what a timezone-naive vendor timestamp means.
* [Prospective index collection](../src/angel/index_data.py) assumes each
  timestamp is a five-minute **start**, considers it completed at timestamp
  plus five minutes, and records the post-fetch local `retrieved_at` as
  `data_available_at`. That records when this collector obtained the returned
  row, not when Angel One first published it or whether it was final.
  Conflicting overlapping OHLCV rows are rejected rather than overwritten.

## Official documentation examined

| Source | What it establishes | What it does not establish |
|---|---|---|
| [SmartAPI Historical API](https://smartapi.angelone.in/docs/Historical) | Historical data for indices/instruments, endpoint, request fields, supported intervals and six response fields. Its example uses an offset-bearing timestamp. | A general start-versus-end timestamp rule, inclusive/exclusive boundaries, index OHLC aggregation, publication delay, revisions or CAS treatment. An example timestamp alone does not settle those meanings. |
| [SmartAPI CAS documentation](https://smartapi.angelone.in/docs/CASDoc) | Vendor description of the December 7 CAS trading-rule changes, eligible stocks, reference/equilibrium prices and derivative trading/settlement. | No explicit description of NIFTY historical or live candle aggregation, candle series, auction inclusion, availability, or revisions. |
| [Angel One SmartAPI index historical-data release note](https://smartapi.angelone.in/smartapi/forum/topic/4012/release-note-free-historical-data-access-for-indices-nse-nfo-bse-bfo-mcx-and-cds-with-smartapi) | An administrator's example uses `NSE`, NIFTY 50 token `99926000`, a historical index request and an offset-bearing response; it lists five-minute support. This is an example, not a current-token guarantee. | No definitive five-minute timestamp, CAS, latency or revision contract. |
| [Angel One public Python SDK](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartConnect.py) | Current public source maps `getCandleData` to the historical POST route. | It passes through the payload and does not define the server's candle construction. The repository's dependency is not pinned to this exact public revision. |
| [NSE/CMTR/73362](https://archives.nseindia.com/content/circulars/CMTR73362.pdf), [NSE/CMTR/74466](https://archives.nseindia.com/content/circulars/CMTR74466.zip), [NSE/CMTR/77355](https://archives.nseindia.com/content/circulars/CMTR77355.zip) | Exchange rules and distinction between actual and indicative index values; see the [Stage 1.7 investigation](STAGE_1_7_NSE_REVISION_CAS_INVESTIGATION.md) for document hashes and detailed schedules. | The series Angel One chooses, how it makes OHLC candles, or its data revisions. |

The official documentation site is a JavaScript application; its public
bundle was inspected without executing it or making a broker API request.
The bundle retrieved on 2026-12-10 was
[`main.dc3982d9.js`](https://smartapi.angelone.in/static/js/main.dc3982d9.js),
SHA-256 `13b59c1c084cf7b2e72918d9bbebc62db4de0a94fd63201ad820bd5c37eb64ad`.
The historical and CAS sections were inspected. Findings are limited to the
published sources located; they do not prove that no private vendor
specification exists.

An [Angel One forum thread](https://smartapi.angelone.in/smartapi/forum/topic/3548/delay-in-historical-data-api)
contains a **user's** observation of delay for a one-minute futures request,
not an official NIFTY five-minute latency guarantee. It cannot establish a
fixed delay or support inventing an availability timestamp.

## Regime comparison

Times below are IST. Bar labels in this table follow the **project's assumed
start-stamp convention**, not a verified Angel One convention.

| Regime | Exchange evidence | Angel One NIFTY candle status |
|---|---|---|
| Before 2026-08-03 | Before the announced initial CAS go-live. This does not rule out other auction or exceptional-session effects. | Timestamp, aggregation, historical revisions and arrival remain unverified; no inference that pre-CAS bars are inherently safe. |
| 2026-08-03 through 2026-12-04 | Initial CAS transition begins 15:15 for eligible stocks; auction order entry follows. NSE distinguishes actual index and indicative close values during CAS. | Whether bars stamped 15:15, 15:20 and 15:25 exist, which index series they reflect, and whether their values are revised is unknown. The underlying constituent trading regime changes; vendor candle behavior is not established by that fact. |
| 2026-12-07 through 2026-12-10 | Revised CAS transition begins 15:30; order entry follows. NSE identifies actual, indicative CTS VWAP and indicative close index values separately. | The 15:25 bar ends at the transition under the project assumption, but boundary inclusion, post-close adjustments and vendor values remain unknown. No basis was found to assert a changed or unchanged SmartAPI five-minute grid. |

These intervals are regulatory regimes, not a certification that every
included date was a live trading day. Muhurat, shortened sessions and dates
outside verified calendar coverage remain excluded by existing V2 policy.

## Model and availability impact

* [Decision alignment](../src/features/decision_alignment.py) treats `t` as
  the current bar start, requires the next same-session five-minute bar, and
  rejects decisions superseded by target close or known target availability.
  With the configured 15:30 close, a 15:20 decision can target the
  15:25-15:30 bar; a 15:25 decision has no valid same-session successor.
  This is implementation behavior, not proof that either vendor bar exists
  or contains information assumed by the code.
* [TargetGenerator](../src/labeling/target_generator.py) labels the next
  close relative to the current close. A change of underlying index series,
  delayed availability or later correction can change a target or its
  comparability; no actual label alteration is asserted here. Target close
  time and target availability are different concepts.
* [Session context](../src/features/session_context.py) requires a complete
  previous session and does not skip an unsupported one. The V2 builder uses
  the last close of prior sessions for overnight stitching and gap, and
  prior OHLC for reference features. If the last bar is CAS-affected or
  revised, prior close, high/low references, stitched indicators and
  downstream rows may be affected. A complete timestamp grid alone cannot
  prove the values' semantics or historical point-in-time availability.
* [AvailabilityPolicy](../src/features/availability.py) defaults to recorded
  availability. Historical mode explicitly assumes close plus a configured
  delay; the raw historical schema has no actual arrival times. Neither this
  assumption nor a prospective retrieval timestamp proves vendor finality
  or an upper bound on later corrections.

## Recommended fail-closed policy

1. **Do not generate or use V2 predictions or labels on the basis of the
   currently unverified vendor contract.** This is in addition to the
   existing calendar-coverage block, not a substitute for it. Require a
   documented, approved timestamp/series definition and point-in-time data
   policy before any period is cleared; do not treat even pre-August bars as
   proven merely because they precede the new CAS regime.
2. After those baseline facts are established, quarantine every bar whose
   interval or value might overlap an unverified auction transition or final
   close, and every decision/label or feature that depends on one. Under the
   **conditional** project start-stamp assumption, a deliberately conservative
   initial boundary is to require a bar to end strictly before the transition:
   before 15:15 in the initial regime, and before 15:30 in the revised regime.
   Thus the latest possible same-session decision/target pair would be
   15:00/15:05 in the initial regime and 15:15/15:20 in the revised regime.
   These cutoffs are risk controls, **not verified safe candles**; they
   cannot resolve unknown historical corrections or index-series choice.
3. If quarantining leaves a prior session incomplete or makes its closing
   reference unverified, fail the entire dependent session context and all
   rows using it. Do not silently substitute an earlier session, fill missing
   bars, or compute PDH/PDL/PDC from a truncated session. Existing context
   requires multiple complete previous sessions, so effects may extend beyond
   the immediately following session.
4. For live data, use the actual recorded retrieval/availability time of the
   exact candle version, apply existing freshness and successor checks, and
   handle later corrections as distinct revisions; do not claim first vendor
   publication or finality from a retrieval time. For history, preserve the
   explicit assumed-delay designation and do not manufacture observed
   arrivals. A fixed delay alone cannot establish point-in-time correctness.

These controls are recommendations only; no code or production policy was
changed.

## Questions requiring written vendor or authorized-feed confirmation

For `NSE` / NIFTY 50 / `FIVE_MINUTE`, ask Angel One to document, separately
for all three regimes:

1. Timestamp timezone, whether the stamp is bar start or end, exact interval
   inclusivity and how session boundaries are represented.
2. Source and field used for every OHLC value: actual index, indicative
   auction close, CTS VWAP index, final official close, or another series;
   tick sampling, aggregation, missing observations and volume treatment.
3. Exact treatment of 15:15, 15:20, 15:25 and 15:30 boundaries and
   indicative, auction, post-close and special-session data; whether and when
   any final official close replaces or changes an intraday bar.
4. Publication latency distribution or contractual bound, correction and
   historical backfill policy, whether earlier versions and publication times
   are retrievable, and how live observations relate to subsequently queried
   historical bars.
5. Whether the documented token and exchange mapping remained valid for each
   period, including whether any index or feed identifiers changed.

Request a versioned written specification or authorized point-in-time feed
evidence. Observed prices alone are not sufficient proof of these semantics.

## Verification and scope

No code tests were necessary: this stage only inspects source, a CSV header,
a local public instrument-master cache, and public documentation, and adds
this report. The Stage 1.7 offline suite passed 315 tests; it was not rerun
for this documentation-only audit and does not validate vendor behavior.
No broker API requests, credentials, `.env`, raw candle records, validation
or test partitions, dataset generation, model training or evaluation were
used. No calendar, raw candles, processed data, V1 artifact or source code
was modified.
