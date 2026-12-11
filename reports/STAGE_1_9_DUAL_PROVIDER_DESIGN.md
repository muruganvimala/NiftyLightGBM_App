# Stage 1.9: Angel One and Samco market-data comparison

## Decision

**Neither provider is cleared for production V2 use on the evidence reviewed.**
Angel One documents NIFTY historical data and a five-minute interval. Samco
documents NIFTY 50 intraday index candles and an interval parameter, but the
reviewed documentation does not specify a five-minute parameter value.
Neither establishes a complete, point-in-time NIFTY five-minute historical and
live candle contract, including timestamp boundaries and CAS behavior.

This is a design and documentation investigation, not an implementation.
Using two vendors does not itself establish that either is accurate, independent
or more reliable; they may share upstream sources.

## Classification and evidence scope

**VERIFIED** means the precise, limited claim is supported by an official
provider or exchange source or, for explicitly identified local behavior, by
project code. It does not mean independently tested or guaranteed. **UNKNOWN**
means the reviewed evidence does not establish the claim. **NOT SUPPORTED**
requires an explicit authoritative statement that a capability is unavailable;
silence is not such a statement. No requested NIFTY five-minute capability
below has been proven NOT SUPPORTED.

Public sources were examined on 2026-12-10; they can change. No account,
entitlement, broker endpoint response, or vendor SLA was tested. The existing
[Stage 1.8 audit](STAGE_1_8_ANGEL_ONE_CANDLE_CAS_AUDIT.md) and
[Stage 1.7 CAS investigation](STAGE_1_7_NSE_REVISION_CAS_INVESTIGATION.md)
contain additional source details, NSE circular hashes and caveats.

## Capability comparison

| Property | Angel One | Samco |
|---|---|---|
| Historical NIFTY five-minute candles | **VERIFIED:** official index release note gives a NIFTY 50 example and lists `FIVE_MINUTE` in the historical API intervals. It does not establish completeness for a particular account or date range. [A1, A2] | **UNKNOWN:** the current intraday endpoint explicitly lists `NIFTY 50` and has an optional `interval`, but does not enumerate its accepted values. Its one-minute default and the NIFTY name do not prove a native five-minute request works. [S1] |
| Historical NIFTY intraday candles | **VERIFIED:** index historical access is advertised and the release note gives an hourly NIFTY example. [A2] | **VERIFIED:** NIFTY 50 intraday OHLCV is documented, with date-time range parameters and one-minute default. Retention and historical completeness are **UNKNOWN**. [S1] |
| Separate index historical endpoint | **VERIFIED:** the same historical candle endpoint lists intervals, including five minutes. [A1, A2] | **VERIFIED:** `/history/indexCandleData` accepts `NIFTY 50` and dates, but has no documented interval parameter. It does not establish five-minute support. [S2] |
| Native live completed five-minute NIFTY candle stream | **UNKNOWN:** generic quote streaming is documented, not a NIFTY completed-bar stream contract. [A3] | **UNKNOWN:** generic quote streaming is documented; neither NIFTY stream mapping nor completed five-minute candle streaming is established in the reviewed page. [S3] |
| Live five-minute candles by polling | **UNKNOWN:** the project polls the historical API, but the reviewed official sources do not guarantee completed, current-session NIFTY bars or a timeliness/finality SLA. Local implementation is not proof of vendor availability. [A1, A2] | **UNKNOWN:** an intraday endpoint exists, but current-session completed five-minute behavior, allowed interval value and latency are not established. [S1] |
| Live quote stream | **VERIFIED:** SmartAPI advertises WebSocket live-price streaming across segments and exchanges. Precise NIFTY mapping, tick completeness, replay and delay guarantees remain **UNKNOWN**. [A3] | **VERIFIED:** authenticated WebSocket quote streaming is documented. NIFTY 50 stream identifier, completeness and replay guarantees remain **UNKNOWN**. Quote OHLC snapshot fields are not established as five-minute OHLC. [S3] |
| Locally derived five-minute candles | **UNKNOWN** for both: resampling could be designed, but neither a reproducible NIFTY constituent stream, valid bar boundaries, complete delivery, revision handling nor equivalence to native bars has been established. A local aggregation is a distinct product, not evidence of native support. |

## Detailed comparison

| Property | Angel One | Samco |
|---|---|---|
| Access and authentication | **VERIFIED:** SmartAPI uses account authentication; the existing project supplies API key, client code, PIN and TOTP to its Angel client. Actual entitlement, restrictions, account eligibility and applicable network rules are **UNKNOWN** without provider confirmation. [A3, A4] | **VERIFIED:** current Trade API documentation requires account/app activation and a session token for candle requests; it describes OAuth and direct session-token flows. At least one static IP is an app prerequisite; rejection of unregistered IPs is explicitly described for order-related APIs, not established here for every market-data request. Actual entitlement is **UNKNOWN**. [S4, S5] |
| Timestamp convention and zone | **VERIFIED:** the published example includes `+05:30`. **UNKNOWN:** general timezone rule, start versus end, and boundary inclusivity. An offset in an example is not a timestamp-semantics contract. [A1, A2] | **VERIFIED:** intraday examples use a `dateTime` string without an offset. **UNKNOWN:** its timezone, start versus end and boundary inclusivity. Do not silently interpret it as IST. [S1] |
| OHLC and index-series definition | **VERIFIED:** documented responses contain OHLC and volume. **UNKNOWN:** exact tick source, bar construction, missing updates, NIFTY actual versus indicative or closing-auction series, and treatment of index volume. [A1, A2] | **VERIFIED:** intraday response schema contains OHLC and volume. **UNKNOWN:** exact source/series, aggregation, missed updates, auction treatment and meaning of index volume. A zero in a sample is not a general volume contract. [S1] |
| Per-request range | **VERIFIED:** Angel One's release note lists up to 100 days per `FIVE_MINUTE` request; account or service restrictions and date-range completeness remain **UNKNOWN**. The project voluntarily chunks at seven calendar days. [A2] | **VERIFIED:** from/to dates are documented for both index endpoints. **UNKNOWN:** maximum five-minute or intraday history window and exact inclusive boundaries; the 30-year advertisement is not a per-request limit. [S1, S2, S6] |
| Retention and coverage | **VERIFIED:** Angel FAQ lists intraday availability from 2016 for the broad `NSE Equity` category. **UNKNOWN:** whether that table applies to NIFTY 50 five-minute candles and whether any particular period is complete. [A3] | **VERIFIED:** Samco advertises up to 30 years of adjusted market data. **UNKNOWN:** retention, completeness or adjustment of NIFTY 50 five-minute candles specifically. [S6] |
| Publication delay and revision | **UNKNOWN:** first publication delay, completeness/finality, later corrections and access to historical versions or their publication times. A retrieval timestamp is not a publication timestamp. [A1, A2] | **UNKNOWN:** first publication delay, completeness/finality, later corrections and point-in-time version history. [S1, S2] |
| CAS behavior | **UNKNOWN:** no reviewed vendor material establishes which NIFTY series is used in each CAS phase, boundary inclusion, or whether the intraday close is revised. Vendor CAS trading documentation is not a candle contract. [A5] | **UNKNOWN:** no reviewed Samco source establishes NIFTY candle construction or revisions during CAS. [S1-S3] |
| API pricing | **VERIFIED:** Angel FAQ and its index release note advertise free SmartAPI and historical data. Other account, brokerage, tax, exchange or data-entitlement charges and current individual terms are **UNKNOWN**. [A2, A3] | **VERIFIED:** Samco advertises zero API charges, with free live streaming and historical data. Other account, brokerage, tax, exchange or entitlement charges and individual terms are **UNKNOWN**. [S6] |
| Subscription | **VERIFIED:** an authenticated Angel account/session is used; current product-specific or exchange-data subscription requirements are **UNKNOWN**. [A3, A4] | **VERIFIED:** documentation describes account/app registration and activation. A separate NIFTY data subscription or account-specific eligibility is **UNKNOWN**. [S4, S5] |
| Limits | **VERIFIED:** project code limits historical windows to seven calendar days; Angel's published five-minute per-request limit is 100 days. Enforced live limits can change and remain account/service dependent. [A2] | **VERIFIED:** current overview lists `/intraday/indexCandleData` and `/history/indexCandleData` at 5 requests/second per session and 20 requests/second per IP. These are published limits, not availability or latency guarantees. [S5] |

Samco's older StockNote API 2.0 documentation states that version is deprecated.
The [older public SDK](https://github.com/samco-sdk/Python-SDK/blob/master/README.md)
shows one-minute Sensex index examples but does not establish a current v3.2
five-minute NIFTY contract. Do not use its login flow as the basis for new
integration. The current [official Postman collection](https://docs-tradeapi.samco.in/TradeApi.postman_collection.json)
contains an index intraday example whose optional `interval` is disabled and
has no value; it does not resolve the question.

## Existing project integration

* [historical_data.py](../src/angel/historical_data.py) calls
  `getCandleData`, mapped by the [official SDK](https://github.com/angel-one/smartapi-python/blob/main/SmartApi/smartConnect.py)
  to `POST /rest/secure/angelbroking/historical/v1/getCandleData`. Defaults
  are `NSE`, `NIFTY`, and `FIVE_MINUTE`. The instrument master resolves a
  unique matching current token; it is not hardcoded. An official
  `99926000` example is not proof of every past or future token.
* [index_data.py](../src/angel/index_data.py) polls the historical API,
  assumes the timestamp is the bar start, and records post-fetch
  `retrieved_at` as `data_available_at`. That is a local observation, not
  proof of first publication or finality. The fetcher localizes naive
  timestamps to `Asia/Kolkata`; this project assumption is not verified
  vendor documentation.
* [availability.py](../src/features/availability.py) distinguishes recorded
  availability from configured historical assumptions.
  [decision_alignment.py](../src/features/decision_alignment.py) enforces
  same-session successor and availability checks under the project's
  start-stamp assumption. Preserve this distinction in any future adapter.
* [resampler.py](../src/preprocessing/resampler.py) is a generic aggregator;
  its existence does not prove complete input minutes, a vendor timestamp
  convention or equivalence to either vendor's native five-minute bars. Do
  not use it as a provider-validation shortcut.
* The calendar remains
  `nse-verified-2024-12-09_2026-01-02-r2:c531174167a9`, with coverage
  ending 2026-01-02. Unknown dates remain fail-closed.

## CAS and decision implications

The following are exchange-regime descriptions, not claims about vendor
candles. Session labels below are conditional on the project's unverified
bar-start interpretation.

| Period | Exchange context | Provider impact |
|---|---|---|
| Before 2026-08-03 | Before initial CAS go-live; other auctions and exceptions are not ruled out. | Both providers' index series, timestamp, availability and revisions remain **UNKNOWN**. |
| 2026-08-03 through 2026-12-04 | Initial CAS transition begins 15:15; actual and indicative index values are distinct. | Both providers' treatment of 15:15, 15:20 and 15:25 bars is **UNKNOWN**. |
| 2026-12-07 through 2026-12-10 | Revised CAS transition begins 15:30; actual, indicative CTS VWAP and indicative close index values are distinct. | The assumed 15:25 bar ends at the transition. Boundary inclusion, source series and later revisions are **UNKNOWN** for both. |

Under the existing 15:30 close and start-stamp assumptions, the 15:20 current
bar can have a 15:25-15:30 target; 15:25 has no same-session successor.
Unverified CAS values or revisions can affect that target and later
previous-session closing references, overnight stitching and features. Do not
assume either provider's price observation establishes vendor semantics.
Calendar coverage and the no-skipping rule for unsupported prior sessions
continue independently of these vendor risks.

## Conceptual common interface

The following is a proposal only. No provider adapter or schema change is
authorized by this report.

```text
MarketDataProvider
    describe_capabilities(instrument, interval) -> CapabilityReport
    resolve_instrument(canonical_instrument, as_of) -> ProviderInstrument
    fetch_history(instrument, interval, start, end) -> HistoricalBatch
    poll_completed(instrument, interval, start, end) -> ObservedBatch
    subscribe_completed(instrument, interval) -> cancellable async stream
```

* Capability entries distinguish native historical candles, polling,
  native completed-bar streaming, quote streaming, and locally derived bars.
  Each is VERIFIED, UNKNOWN or NOT SUPPORTED with source, scope and
  effective date. Calling an unknown or unsupported capability returns a
  typed error; never assume one mode implies another. Quote subscriptions
  and derived bars, if later designed, must remain distinct interfaces and
  data products.
* The canonical identity identifies NIFTY 50, its venue and the exact index
  series. A provider instrument records the versioned vendor mapping and
  validity period. Resolve from authoritative master data; never hardcode a
  presumed Samco streaming token or infer historical identity solely from a
  current token.
* A historical batch exposes request scope, pagination/window completeness,
  provider status, raw-response provenance and per-candle records. Missing,
  partial, duplicate or conflicting observations are explicit results/errors,
  not silently successful complete batches.
* Optional live streams have cancellation and cleanup, explicit disconnect,
  gap and reconnect events, and no claim of lossless recovery without a
  documented guarantee. Authentication, rate limit, invalid mapping, calendar
  coverage, missing data, partial responses and conflicting versions have
  distinct typed errors. Do not log secrets or session tokens.

### Candle and provenance contract

Use immutable records containing:

1. Provider, canonical instrument and series, provider identifier and mapping
   version; native versus derived mode and historical versus live origin.
2. Interval, original timestamp string and explicitly documented zone and
   start/end convention. Normalized timezone-aware start/end are populated
   only when those meanings are established. Otherwise retain the raw record
   in quarantine and block its use; do not silently localize or shift it.
3. OHLC and volume with explicit missing/unknown state and units; validate
   finite, positive OHLC and relationships. Never fabricate missing bars or
   volume. Do not treat an index zero-volume field as evidence of trades.
4. Actual local first-observed/retrieved time of this exact version, raw
   response identifier/hash, request scope and a version/revision identifier
   where known. Preserve distinct conflicting observations with provenance;
   never overwrite them silently. A locally assigned revision identity is not
   a vendor revision timestamp.
5. Calendar ID, calendar verification/coverage status, source/availability
   policy version and any applicable decision-time policy. Historical
   assumed close-plus-delay readiness is explicitly tagged as an assumption,
   not an observed arrival or proof of historical point-in-time availability.

Apply the shared calendar to request/session selection and validation, with
unsupported or uncovered dates rejected. Validate expected grid and complete
sessions, apply the existing no-skipping policy for unsupported prior sessions,
and require the same-session five-minute successor and decision/target
availability rules. No forward-fill, synthetic candles, automatic cross-source
stitching or silent provider fallback. A derived bar requires all expected,
verified input intervals, proven alignment and source semantics; its observed
availability cannot precede receipt of its last required constituent. That
still does not establish vendor finality or equality to a native bar.

### Cross-provider comparison and gate

Compare only after establishing identical index/series, units, interval
boundaries, sessions, calendars and a common as-of cutoff, including the
availability of each exact version. Preserve each provider's raw and
normalized values separately; report missing bars, timing differences,
revisions and OHLC disagreements. No automatic winner, majority vote,
substitution, merged series or assertion of feed independence. Comparative
agreement does not prove exchange-level correctness.

Before any V2 use, obtain written vendor or authorized-feed evidence for
five-minute support and covered dates, exact timestamp and aggregation
semantics, actual NIFTY series, historical and live delay/revision policy,
each CAS regime, NIFTY mapping, entitlement, and permitted data usage.
Confirm point-in-time availability and how conflicts and revisions are
handled; separately resolve the incomplete calendar revision/coverage
investigation. Unknowns block the affected use rather than defaulting to a
second provider.

## Official sources

* **A1** [Angel One historical API](https://smartapi.angelone.in/docs/Historical).
* **A2** [Angel One index historical-data release note](https://smartapi.angelone.in/smartapi/forum/topic/4012/release-note-free-historical-data-access-for-indices-nse-nfo-bse-bfo-mcx-and-cds-with-smartapi).
* **A3** [Angel One SmartAPI FAQ](https://smartapi.angelone.in/faq).
  The public JavaScript bundle inspected is
  [`main.dc3982d9.js`](https://smartapi.angelone.in/static/js/main.dc3982d9.js),
  SHA-256 `13b59c1c084cf7b2e72918d9bbebc62db4de0a94fd63201ad820bd5c37eb64ad`.
* **A4** [Angel One login documentation](https://smartapi.angelone.in/docs/Login)
  and [project Angel client](../src/angel/angel_client.py).
* **A5** [Angel One CAS documentation](https://smartapi.angelone.in/docs/CASDoc);
  [NSE/CMTR/73362](https://archives.nseindia.com/content/circulars/CMTR73362.pdf),
  [NSE/CMTR/74466](https://archives.nseindia.com/content/circulars/CMTR74466.zip)
  and [NSE/CMTR/77355](https://archives.nseindia.com/content/circulars/CMTR77355.zip).
* **S1** [Samco index intraday candle data](https://docs-tradeapi.samco.in/intraday/index-intraday-candle-data.html).
* **S2** [Samco index historical candle data](https://docs-tradeapi.samco.in/historical/index-historical-candle-data.html).
* **S3** [Samco streaming quote data](https://docs-tradeapi.samco.in/streaming/streaming-quote-data.html).
* **S4** [Samco session token](https://docs-tradeapi.samco.in/session/generate-token.html).
* **S5** [Samco Trade API overview and rate limits](https://docs-tradeapi.samco.in/).
* **S6** [Samco Trade API pricing and product page](https://www.samco.in/tradeapi).
* [Samco legacy API 2.0 deprecation notice](https://developers.stocknote.com/api/).

Samco's current documentation identifies v3.2 as released 2026-06-08.
Documentation and marketing claims are not a guarantee of continued access
or a substitute for written terms and authorized point-in-time data.

## Verification and scope

Documentation-only change: no code tests were necessary or run. Project
source, previous reports and official public documentation were inspected;
no credentials, `.env`, broker APIs, validation/test data, historical candle
records, dataset generation, model training or evaluation were used. No
calendar, source code, raw data, processed dataset or V1/V2 artifact was
modified.
