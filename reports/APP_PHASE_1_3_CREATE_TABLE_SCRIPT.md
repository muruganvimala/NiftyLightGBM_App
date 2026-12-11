# Phase 1.3 — Prediction history creation script

The owner reports that the database exists and the table does not. This has not
been verified by a connection. The script below matches the current entity,
EF Core configuration, and `app/backend/schema.sql`. It is for review only and
has not been executed.

```sql
USE [NiftyPredictionResearch];
GO

IF DB_NAME() <> N'NiftyPredictionResearch'
BEGIN
    ;THROW 51000, 'Unexpected database; no changes made.', 1;
END;

IF @@TRANCOUNT <> 0
BEGIN
    ;THROW 51001, 'Run this script outside an existing transaction.', 1;
END;

IF OBJECT_ID(N'dbo.PredictionHistory', N'U') IS NOT NULL
BEGIN
    ;THROW 51002, 'dbo.PredictionHistory already exists; no changes made.', 1;
END;

BEGIN TRY
    BEGIN TRANSACTION;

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

    CREATE INDEX IX_PredictionHistory_PredictionTimestamp
        ON dbo.PredictionHistory (PredictionTimestamp);

    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0
        ROLLBACK TRANSACTION;
    THROW;
END CATCH;
GO
```

The script refuses to alter an existing table; it does not validate or repair
an existing schema. SQL Server metadata visibility can affect `OBJECT_ID`;
use a principal with appropriate metadata visibility and DDL permissions.
If another object occupies the name or a concurrent creation conflicts, SQL
Server should report an error rather than overwrite it. `GO` is an SSMS/sqlcmd
batch separator.

The application supplies the GUID; no database-generated default is required.
EF does not explicitly configure a schema, whereas this script creates the
table in `dbo`; the application principal must resolve the unqualified name to
that table.

No SQL commands were executed, no database was accessed, no migrations were
created, and `schema.sql` and the ML project were not modified.
