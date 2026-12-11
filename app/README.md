# NIFTY research application foundation

This application is separate from the Python ML pipeline. All prices and
probabilities are synthetic; it does not connect to a model or broker, submit
orders, or produce trading signals. The API is unauthenticated and is intended
only for local development; it is not production-ready.

## Requirements

- .NET 8 runtime and a compatible SDK
- Node 22.12+ (or another version supported by Angular 20)
- SQL Server for saving and reading history

## Database setup

Use a dedicated database containing `dbo.PredictionHistory`. If the table does
not exist, run `backend/schema.sql` once against that database using your
normal SQL Server tooling. This script creates a table and index; it is not an
EF migration and must not be rerun against an existing table. No automatic
schema creation or migration is performed.

Provide `ConnectionStrings:PredictionDatabase` through your normal ASP.NET
Core configuration, such as the `ConnectionStrings__PredictionDatabase`
environment variable. Use your own trusted, secure connection settings and do
not commit credentials. The latest mock prediction works without a database;
save and history return an error until the connection and schema are ready.

## Run locally

In one PowerShell terminal:

```powershell
cd app\backend
dotnet run --project NiftyTrading.Api --no-launch-profile --urls http://127.0.0.1:5180
```

In another terminal:

```powershell
cd app\frontend
npm ci
npm start
```

Open the address printed by Angular. Its development proxy forwards `/api` to
the local API. This proxy is a development setup, not a deployment strategy.

`GET /api/predictions/latest` generates a mock without saving it.
`POST /api/predictions/mock` generates and saves a new mock snapshot.
`GET /api/predictions/history` returns up to 100 saved snapshots, newest first.
All timestamps are UTC in the API and displayed in IST. The mock price is not
a NIFTY quote. Replace the `IPredictionSource` implementation only as part of a
separately approved model integration; the mock-saving endpoint deliberately
remains bound to the mock implementation.

## Tests

```powershell
dotnet test app\backend\NiftyTrading.sln
cd app\frontend
npm test
npm run build
```

The backend tests use in-memory fake storage; they do not prove connectivity,
SQL Server schema application, or real database persistence.
