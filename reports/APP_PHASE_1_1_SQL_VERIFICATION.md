# Phase 1.1 — SQL Server integration verification

## Status: awaiting setup and explicit connection approval

Source and setup instructions were inspected. No database was contacted, no
schema was created or changed, and no credentials or `.env` were accessed.
Actual SQL Server persistence and the Angular history screen remain
**unverified**. The steps below are instructions for the owner, not actions
performed during this assessment.

## Source review

- `app/backend/NiftyTrading.Domain/Prediction.cs` defines the record fields.
- `app/backend/NiftyTrading.Infrastructure/PredictionDbContext.cs` maps
  `PredictionHistory`, a GUID primary key, `datetimeoffset` timestamp,
  `decimal(18,2)` price, `decimal(9,6)` probabilities, non-null `varchar(8)`
  direction, non-null `varchar(32)` source, and a timestamp index.
- `app/backend/schema.sql` creates the corresponding `dbo.PredictionHistory`
  table and index. No automatic migration or schema creation occurs.
- `SqlPredictionHistory` inserts via `SaveChangesAsync` and returns the most
  recent 100 records, ordered by timestamp then ID. The API's mock POST writes a
  newly generated snapshot; the history GET reads the repository. The Angular
  screen displays the returned fields, with timestamps in IST.
- The mock generates a fresh GUID, a UTC timestamp, price 25000.00,
  probabilities 0.20/0.25/0.55, direction `UP`, and source `MOCK`.
- The existing tests substitute fake history and do not establish SQL Server
  connectivity or persistence.

## Configuration and schema requirements

1. An accessible SQL Server instance and a **dedicated** database are required;
   neither its presence nor its configuration has been checked.
2. The database must contain the table and index from `schema.sql`. The script is
   not idempotent and must not be rerun over an existing table. If the table
   already exists, inspect its definition rather than overwriting it.
3. Configure `ConnectionStrings:PredictionDatabase` for the API process.
   The application database principal needs `INSERT` and `SELECT` on
   `dbo.PredictionHistory`; creating the database and table requires separate
   appropriate administrative permissions.
4. The script specifies `dbo`, while EF configuration does not explicitly name
   a schema. Use a principal that resolves the unqualified table name to
   `dbo.PredictionHistory`, and ensure no same-named table in its default schema
   shadows it. A future hardening change could explicitly map
   `.ToTable("PredictionHistory", "dbo")`; no code or schema change is made or
   asserted necessary for a correctly configured dedicated database here.
5. A trusted server certificate matching the configured server name is needed
   with the secure example below. Do not silently disable certificate
   verification to work around TLS errors.
6. The existing README does not give concrete SQL commands, a sample connection
   configuration, or database permissions. These are supplied here; no README
   or application changes are made in this assessment.

## Owner setup: SQL commands

In SQL Server Management Studio or `sqlcmd`, connect yourself to the intended
local instance. Only use a new dedicated database; the first statement fails if
that name already exists. `GO` is a batch separator supported by those tools,
not a T-SQL statement.

```sql
USE [master];
GO
CREATE DATABASE [NiftyPredictionResearch];
GO
USE [NiftyPredictionResearch];
GO

CREATE TABLE dbo.PredictionHistory (
    Id uniqueidentifier NOT NULL CONSTRAINT PK_PredictionHistory PRIMARY KEY,
    PredictionTimestamp datetimeoffset NOT NULL,
    NiftyPrice decimal(18, 2) NOT NULL,
    DownProbability decimal(9, 6) NOT NULL,
    SidewaysProbability decimal(9, 6) NOT NULL,
    UpProbability decimal(9, 6) NOT NULL,
    PredictedDirection varchar(8) NOT NULL,
    Source varchar(32) NOT NULL
);
GO
CREATE INDEX IX_PredictionHistory_PredictionTimestamp
    ON dbo.PredictionHistory (PredictionTimestamp);
GO
```

These table/index statements are the contents of `app/backend/schema.sql`;
execute either the statements above **or** the existing file once, not both.
Have an administrator grant the application's database user only the required
permissions, substituting the actual existing database principal:

```sql
USE [NiftyPredictionResearch];
GO
GRANT SELECT, INSERT ON OBJECT::dbo.PredictionHistory TO [YOUR_DATABASE_USER];
GO
```

The owner may inspect the schema, without modifying it, using:

```sql
USE [NiftyPredictionResearch];
GO
SELECT c.name, TYPE_NAME(c.user_type_id) AS data_type,
       c.max_length, c.precision, c.scale, c.is_nullable
FROM sys.columns AS c
WHERE c.object_id = OBJECT_ID(N'dbo.PredictionHistory')
ORDER BY c.column_id;

SELECT name, is_primary_key
FROM sys.indexes
WHERE object_id = OBJECT_ID(N'dbo.PredictionHistory');
GO
```

## Owner setup: local application configuration

Use Windows integrated authentication; replace the instance placeholder with
the actual local SQL Server name and confirm that the certificate is trusted.
Run in the owner's API PowerShell terminal. This example includes no password;
do not send credentials, connection strings containing secrets, or `.env`
contents to the assistant.

```powershell
cd D:\Personal\Project_tut\NiftyLightGBM_App\app\backend
$env:ConnectionStrings__PredictionDatabase = 'Server=<YOUR_LOCAL_SQL_INSTANCE>;Database=NiftyPredictionResearch;Integrated Security=True;Encrypt=True;TrustServerCertificate=False;'
dotnet run --project NiftyTrading.Api --no-launch-profile --urls http://127.0.0.1:5180
```

In a second owner-controlled PowerShell terminal:

```powershell
cd D:\Personal\Project_tut\NiftyLightGBM_App\app\frontend
npm start -- --host 127.0.0.1 --port 4200
```

Starting the API does not itself verify the database. Its latest mock endpoint
does not use SQL Server; save and history do. The development proxy forwards
`/api` to `127.0.0.1:5180`. The unauthenticated API is for local use only.

## Verification plan after explicit approval

Approval must cover connecting to the identified dedicated database through the
running application, inserting one synthetic snapshot, and reading it back. The
record will remain in the database; no automatic deletion is planned.

1. POST `http://127.0.0.1:5180/api/predictions/mock`; require HTTP success and
   capture the returned ID, timestamp, fields, and `MOCK` source.
2. GET `http://127.0.0.1:5180/api/predictions/history`; require the same ID and
   fields. If the owner permits a separate SQL connection, query the exact ID:

   ```sql
   USE [NiftyPredictionResearch];
   GO
   SELECT Id, PredictionTimestamp, NiftyPrice, DownProbability,
          SidewaysProbability, UpProbability, PredictedDirection, Source
   FROM dbo.PredictionHistory
   WHERE Id = '<ID_RETURNED_BY_POST>';
   GO
   ```

3. Ask the owner to restart the API with the same configuration, then repeat
   the history GET and verify the saved ID remains.
4. Open Angular's History screen and compare time in IST, price, probabilities,
   direction and source to the saved response. The screen does not show the ID;
   if multiple rows have the same displayed timestamp and fields, the UI alone
   cannot uniquely establish which ID is shown.
5. Record observed results and failures in this report. Never substitute mocked
   storage for the actual SQL Server verification.

## Checks performed

- `dotnet build app\backend\NiftyTrading.sln --no-restore --no-incremental`:
  passed, zero warnings and errors; no database connection.
- `sqlcmd` and SSMS executables are present; no server or database availability
  was checked.
- No SQL integration test has been executed in this phase.
