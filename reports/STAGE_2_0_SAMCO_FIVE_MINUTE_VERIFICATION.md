# Stage 2.0: Samco NIFTY five-minute capability verification

## Decision: NOT_CONFIRMED

Samco documents `NIFTY 50` intraday index candles and an optional `interval`
parameter. It does **not** enumerate accepted parameter values on the
reviewed v3.2 index intraday page or provide a five-minute example in the
published Postman collection. Native NIFTY five-minute historical candles
therefore remain **UNKNOWN**, not proven unsupported. Do not assume `5`,
`FIVE_MINUTE`, or any other value works.

The only documented interval duration is the **one-minute default when
`interval` is omitted**. The reviewed materials give **no exact accepted
string values** for that parameter, including for one minute.

## Evidence and scope

Public documentation and the static Postman collection were inspected on
2026-12-10; no Samco API was called. Samco's
[v3.2.0 release notes](https://docs-tradeapi.samco.in/release-notes/v3.2.0.html)
identify the release date as 2026-06-08. The
[current documentation overview](https://docs-tradeapi.samco.in/) links the
collection and identifies v3.2. The
[legacy Trade API 2.0 documentation](https://developers.stocknote.com/api/)
is explicitly deprecated and was not used to establish v3.2 capabilities.

| Official source | Relevant evidence |
|---|---|
| [Index intraday candle data](https://docs-tradeapi.samco.in/intraday/index-intraday-candle-data.html) | `NIFTY 50` is listed; optional string `interval` defaults to one minute; no accepted values are enumerated. The example uses `SENSEX` without an interval. |
| [Index historical candle data](https://docs-tradeapi.samco.in/historical/index-historical-candle-data.html) | `NIFTY 50` is listed; date-only request fields and date-stamped response; no interval parameter is documented. |
| [Published Postman collection](https://docs-tradeapi.samco.in/TradeApi.postman_collection.json) | Index intraday example uses `SENSEX`; `interval` is disabled and its value is `null`. The index historical example has no interval parameter. Neither example includes a stored response. SHA-256 of the downloaded collection: `c87c013855569799c5e9f279970152bf4836bd18a82e272b21883af5109e07a3`. |
| [Trade API overview and rate limits](https://docs-tradeapi.samco.in/) | Both candle endpoints require a session token under the documented general rule. The published April 2026 table lists 5 requests/second per session and 20 per IP for each index candle endpoint. |
| [Samco product page](https://www.samco.in/tradeapi) | Advertises 30 years of adjusted market data, without establishing NIFTY intraday or five-minute coverage. |

These are documentation findings, not a test of entitlements, endpoint
behavior, response completeness or service-level guarantees.

## Endpoint comparison

| Property | Index intraday | Index historical |
|---|---|---|
| Documented method/path | `GET /intraday/indexCandleData` | `GET /history/indexCandleData` |
| Documented index | `NIFTY 50` is in the supported index list. | `NIFTY 50` is in the supported index list. |
| Request fields | Required string `indexName`, required string `fromDate`, optional string `toDate`, optional string `interval`. Dates are described as `yyyy-MM-dd hh:mm:ss`. | Required string `indexName`, required string `fromDate`, optional string `toDate`. Dates are described as `yyyy-MM-dd`; `toDate` defaults to today. |
| Documented interval | Default duration is one minute. Accepted string values, other supported durations and five-minute support are **UNKNOWN**. | No interval argument is documented; date-stamped rows are shown. Five-minute support is **UNKNOWN**, not an inferred capability. |
| Documented row container | `indexIntraDayCandleData` | `indexCandleData` |
| Time/date field | `dateTime`, string | `date`, string |
| Other row fields | String `open`, `high`, `low`, `close`, `volume` | String `open`, `high`, `low`, `close`, `ltp`, `volume` |
| Example | `SENSEX`, no explicit interval; not a NIFTY five-minute example. | `SENSEX`, date-only response; not a five-minute example. |

The separate historical endpoint must not be confused with the intraday
endpoint's ability to accept date-time ranges. The documented dates do not
establish which past NIFTY sessions are retained, complete or available to
any particular account.

## Range, retention and NIFTY availability

* **VERIFIED:** the intraday endpoint describes index OHLCV for a specified
  time period, lists NIFTY 50, requires `fromDate` and accepts `toDate`.
  The one-minute default is documented.
* **UNKNOWN:** maximum range per intraday request; maximum rows, pagination,
  truncation, inclusive/exclusive boundaries, earliest or latest NIFTY
  intraday date, coverage gaps, five-minute retention and account-specific
  entitlement.
* **VERIFIED:** the historical endpoint accepts date-only ranges and defaults
  its optional end date to today. **UNKNOWN:** its maximum range, retention
  and whether any undocumented intraday interval is available.
* The advertised 30 years of adjusted market data is **not** evidence of
  30 years of NIFTY 50 one-minute or five-minute bars. Adjustments to this
  specific index series also remain **UNKNOWN**.

## Timestamp, OHLC and volume

The intraday documentation's example uses a timezone-naive string such as
`2019-11-11 10:01:00` for `dateTime`; its envelope also contains string
`serverTime`, `msgId`, `status` and `statusMessage`. The response schema
describes `dateTime` only as the date for which the candle is shown. It
does not identify a timezone field or offset, nor say whether the timestamp
marks the beginning or end of the bar. The sample alone does not establish
timezone, inclusivity, session-grid anchoring, or `serverTime` semantics.

The documented OHLC and volume fields are strings. The schema describes OHLC
as market-snapshot values and `volume` as the volume of a security traded
on the specific day, rather than specifying how NIFTY index candle volume
is derived. Do not assume a zero is missing, a missing value is zero, or that
the field is five-minute traded volume. The precise underlying index series,
OHLC aggregation, market-close/auction handling, publication delay, finality
and revision behavior are **UNKNOWN**. The endpoint's `status` must be
checked separately from the HTTP status.

## Capability status

| Claim | Status |
|---|---|
| NIFTY 50 is a documented index name on both endpoints. | **VERIFIED** |
| Omitting the intraday `interval` is documented to default to one minute. | **VERIFIED** |
| A literal interval string for one minute or five minutes is specified. | **UNKNOWN** |
| Native historical five-minute NIFTY bars are supported and complete. | **UNKNOWN** |
| The separate date-only historical endpoint provides five-minute bars. | **UNKNOWN** |
| An exact timezone, start/end convention and index OHLC/volume construction are specified. | **UNKNOWN** |
| NIFTY intraday date limits, retention and point-in-time revision policy are specified. | **UNKNOWN** |
| Native live completed five-minute candles or their CAS behavior are guaranteed. | **UNKNOWN** |

**VERIFIED** applies only to the stated documentation, not a live endpoint
test. **UNKNOWN** means insufficient evidence; it does not mean
**NOT SUPPORTED**.

## Offline validation plan for a future authorized connection

This plan uses synthetic fixtures and mocked transport only. It is not a
test execution and cannot establish actual vendor support.

1. Capture the official schemas in test fixtures for both endpoint shapes.
   Verify that an omitted interval is represented as an omitted parameter,
   not an invented one-minute string. Reject a proposed five-minute
   capability until a versioned official specification identifies the
   actual accepted value and scope.
2. With a synthetic five-minute response explicitly labeled hypothetical,
   validate parsing of the envelope, decimal OHLC and volume strings;
   preserve the raw timestamp and provider identity. Do not normalize
   timezone-naive times or assign start/end semantics without an approved
   documented rule. Reject invalid or non-finite/non-positive OHLC and
   inconsistent high/low relationships; distinguish missing volume from zero.
3. Use fixtures for failure `status` with HTTP 200, HTTP errors including
   429, empty and partial batches, invalid rows, duplicates, out-of-order
   rows, gaps and conflicting revisions. Require explicit errors or
   incomplete status; do not fill gaps, overwrite conflicts, or leak tokens.
4. Once boundaries and session semantics are documented, test expected
   five-minute cadence, request-range inclusivity, session start/end,
   holidays, special sessions and uncovered calendar dates with synthetic
   data. Ensure the shared calendar remains fail-closed and no shortened or
   Muhurat session is silently substituted as V2 context.
5. Test historical assumed availability separately from actual future
   collection time. An observation timestamp applies to the received version,
   not its first publication or finality. Synthetic CAS transition and
   revision cases must remain quarantined when the source series or boundary
   semantics are unknown.
6. Only after separate authorization and written Samco confirmation of
   interval value, terms, timezone, series, retention and limits, an
   independently approved future connection may test a small permitted
   date window, preserving sanitized request/response provenance and
   respecting current rate limits. Compare with an authorized reference
   only when series and boundaries are equivalent. A successful response or
   five-minute spacing is observational evidence, not proof of complete
   retention, historical point-in-time correctness, CAS semantics or an SLA.
   Do not access validation/test partitions or alter production data.

## Verification and restrictions

No code tests were necessary or run for this documentation-only report.
No broker API requests, credentials, `.env`, account registration, package
installation, dataset generation or model training were performed. The
calendar, Angel One implementation and existing datasets were not modified.
