# Phase 1.4 — Database connectivity

## Status

The owner reports that `NiftyPredictionResearch.dbo.PredictionHistory` exists.
No database connection was made, so the actual table definition, index,
permissions, connectivity, and persistence remain **unverified**. No SQL
schema or migration was changed.

## Configuration and mapping

- The API reads `ConnectionStrings:PredictionDatabase` through ASP.NET Core
  configuration. Its PowerShell environment-variable name is
  `ConnectionStrings__PredictionDatabase`.
- EF previously left the table schema implicit. The mapping now explicitly
  targets `dbo.PredictionHistory`; an offline test confirms both EF metadata
  and the generated SELECT use that schema-qualified name. This changes the
  application mapping, not the database schema.
- The entity and configuration match the columns, SQL types, primary key, and
  timestamp index in the reviewed `app/backend/schema.sql` and the Phase 1.3
  creation script. This is a source comparison, not a check of the actual
  database. The repository saves with `SaveChangesAsync` and reads the latest
  100 records by timestamp and ID.
- A database connection value has **not** been set by the assistant. The owner
  must configure it for the API process. The database principal needs `SELECT`
  and `INSERT`; certificate trust and server-name matching must be configured.

## Owner: configure locally with PowerShell

In an owner-controlled PowerShell terminal, follow the prompted SQL
authentication procedure in
[Phase 1.2 database configuration](./APP_PHASE_1_2_DATABASE_CONFIGURATION.md#owner-configure-and-start-the-api).
It builds the value locally, reads the password using a masked prompt, and sets
`ConnectionStrings__PredictionDatabase` only for that terminal and its child
processes. Do not send the value or credentials to the assistant. Configure
TLS with a trusted certificate and matching server name.

From that same terminal, start the API:

```powershell
cd D:\Personal\Project_tut\NiftyLightGBM_App\app\backend
dotnet run --project NiftyTrading.Api --no-launch-profile --no-restore --urls http://127.0.0.1:5180
```

After stopping it, remove the process-scoped variable or close the terminal:

```powershell
Remove-Item Env:\ConnectionStrings__PredictionDatabase -ErrorAction SilentlyContinue
```

The environment value contains a secret in process memory and can be inherited
by child processes. Starting the API and loading the latest mock prediction do
not verify SQL connectivity; the history and mock-save endpoints use SQL.

## Changes and verification

- `app/backend/NiftyTrading.Infrastructure/PredictionDbContext.cs`: explicit
  `dbo` mapping.
- `app/backend/NiftyTrading.Tests/PredictionApiTests.cs`: offline assertions for
  the schema and generated SQL.
- `app/README.md`: clarified use of an existing table.
- `dotnet test app\backend\NiftyTrading.Tests\NiftyTrading.Tests.csproj --no-restore`:
  **4 passed**. Tests use fake history or inspect SQL generation without
  opening a connection.
- `dotnet build app\backend\NiftyTrading.sln --no-restore`: **passed**, zero
  warnings and errors.

No `.env` or credentials were accessed. No database connection, SQL execution,
record insertion, schema change, migration, or ML/data modification occurred.
