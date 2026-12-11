# NIFTY AI Trading Application — Phase 1 Foundation

## Scope and outcome

Implemented a separate ASP.NET Core/.NET 8 and Angular application foundation.
The existing Python prediction pipeline remains unchanged and is not invoked.
All displayed prices and probabilities are **synthetic mock data**; they are
not market quotes, model predictions, or trading advice. There are no broker
connections or order operations.

The owner approved the proposed scope, dependency installation, and explicit
SQL Server persistence of mock snapshots before implementation.

## Files and responsibilities

- `app/backend/NiftyTrading.sln` and `NiftyTrading.Domain/`: solution and
  prediction history entity.
- `app/backend/NiftyTrading.Application/`: prediction-source and history
  interfaces, mock source, and save/history orchestration.
- `app/backend/NiftyTrading.Infrastructure/`: SQL Server EF Core context,
  entity configuration, and history repository.
- `app/backend/NiftyTrading.Api/`: mock and history endpoints, response contract,
  service registration, and standard application settings.
- `app/backend/schema.sql`: manually applied SQL Server table and index script.
  No migration is generated or applied and no schema is created automatically.
- `app/backend/NiftyTrading.Tests/`: in-process API and EF mapping tests.
- `app/frontend/`: Angular standalone dashboard, history view, service, routes,
  styles, build/test configuration, dependency manifest and lockfile, and
  frontend component/service tests.
- `app/README.md`: local setup and operating limitations.
- `.gitignore`: ignores the new application build outputs.
- `reports/APP_PHASE_1_FOUNDATION.md`: this report.

## Behavior and integration boundary

| Endpoint | Behavior |
| --- | --- |
| `GET /api/predictions/latest` | Returns a new mock prediction without database access or persistence. |
| `POST /api/predictions/mock` | Generates and explicitly saves a new mock snapshot. |
| `GET /api/predictions/history` | Returns up to 100 saved snapshots, newest first. |

Responses include an ID, UTC timestamp, synthetic price, DOWN/SIDEWAYS/UP
probabilities, direction, and `MOCK` source. The UI displays timestamps in IST.
History and save failures are reported rather than replaced with fake history.
`IPredictionSource` is the future integration boundary; changing it to a real
model requires a separate approved integration. The mock-save endpoint remains
specifically bound to the mock source.

The database connection is supplied by the user through ASP.NET Core
configuration. The database and `schema.sql` must be set up by the user; no
connection string, credentials, or database access were used in this phase.
The API has no authentication and is intended for local development only.

## Verification

| Check | Result |
| --- | --- |
| `dotnet test app\backend\NiftyTrading.sln --no-restore` | Passed: 4 tests. API tests use in-memory fake history; EF mapping is inspected without opening a connection. |
| `npm test` in `app\frontend` | Passed: 4 component/service tests. Angular reports its unit-test builder as experimental. |
| `npm run build` in `app\frontend` | Passed. |
| Local browser and API smoke test | Dashboard displayed the mock price, direction and probabilities through the Angular proxy. With database configuration deliberately blank, save and history displayed errors instead of fabricated success or history. Temporary servers were stopped. |
| SQL Server persistence | **Not tested**: no server was accessed and the schema was not applied. Manual setup and an authorized integration test are still required. |

Approved .NET and Angular dependencies were restored/installed. npm reported
deprecation warnings for transitive packages during installation; the Angular
test builder is experimental.

## Safety and limitations

No existing ML model, schema, datasets, raw candles, or calendar was modified.
No `.env` or credentials were accessed, no broker requests were made, no model
was trained, and no dataset was generated. The application is an offline mock
foundation, not a production or paper-trading system. Real SQL Server
persistence, authentication, deployment hardening, and real model integration
remain future work.
