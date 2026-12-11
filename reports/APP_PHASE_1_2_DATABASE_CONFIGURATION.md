# Phase 1.2 — Existing database configuration

## Status

The owner reports that `NiftyPredictionResearch` already exists. Its existence,
table, index, permissions, and connection have **not** been checked by the
assistant. No database connection, record insertion, credential access, schema
change, migration, or application configuration change was made.

The API already reads the configuration key
`ConnectionStrings:PredictionDatabase`; its PowerShell environment-variable
equivalent is `ConnectionStrings__PredictionDatabase` (two underscores).
The EF Core SQL Server provider uses this value when a database-dependent
endpoint resolves the context. No source-code change is required to provide it.

## Owner: check the existing table and index

Connect yourself using your normal SQL Server tool, select the existing
database, and run this read-only query:

```sql
USE [NiftyPredictionResearch];
GO
SELECT OBJECT_ID(N'dbo.PredictionHistory', N'U') AS table_object_id;

SELECT c.name, TYPE_NAME(c.user_type_id) AS data_type,
       c.max_length, c.precision, c.scale, c.is_nullable
FROM sys.columns AS c
WHERE c.object_id = OBJECT_ID(N'dbo.PredictionHistory', N'U')
ORDER BY c.column_id;

SELECT i.name, i.type_desc, i.is_primary_key, i.is_disabled,
       i.has_filter, ic.key_ordinal, ic.is_included_column,
       c.name AS column_name
FROM sys.indexes AS i
LEFT JOIN sys.index_columns AS ic
    ON ic.object_id = i.object_id AND ic.index_id = i.index_id
LEFT JOIN sys.columns AS c
    ON c.object_id = ic.object_id AND c.column_id = ic.column_id
WHERE i.object_id = OBJECT_ID(N'dbo.PredictionHistory', N'U')
ORDER BY i.name, ic.key_ordinal, ic.index_column_id;
GO
```

Compare the columns, nullability, primary key, and enabled, unfiltered
`IX_PredictionHistory_PredictionTimestamp` index on `PredictionTimestamp`
with `app/backend/schema.sql`. A null object ID or missing metadata can mean
the object is absent **or** the querying principal lacks metadata visibility;
resolve permissions before concluding it is absent. Do not rerun the schema
script if the table already exists. If anything is missing or different,
report the results before applying schema changes.

The script uses schema `dbo`; EF does not explicitly name a schema. Ensure the
application principal resolves the unqualified table name to that table, with
no same-named table in its default schema shadowing it. It also needs `SELECT`
and `INSERT` on the table.

## Owner: configure and start the API

Run the following in a **new owner-controlled Windows PowerShell terminal**.
It prompts for the SQL instance, login and password; nothing is hardcoded in
source or this report. Use the existing instance and account. A trusted server
certificate matching the instance hostname is required. Do not share the
prompted values or the resulting environment variable.

```powershell
cd D:\Personal\Project_tut\NiftyLightGBM_App\app\backend

Remove-Item Env:\ConnectionStrings__PredictionDatabase -ErrorAction SilentlyContinue
$server = Read-Host 'SQL Server instance'
$login = Read-Host 'SQL login'
$secret = Read-Host 'SQL password' -AsSecureString
$bstr = [IntPtr]::Zero
$builder = New-Object System.Data.Common.DbConnectionStringBuilder
try {
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $builder['Data Source'] = $server
    $builder['Initial Catalog'] = 'NiftyPredictionResearch'
    $builder['User ID'] = $login
    $builder['Password'] = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    $builder['Encrypt'] = $true
    $builder['TrustServerCertificate'] = $false
    $env:ConnectionStrings__PredictionDatabase = $builder.ConnectionString
}
finally {
    if ($bstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
    $builder.Clear()
    Remove-Variable server, login, secret, bstr, builder -ErrorAction SilentlyContinue
}

dotnet run --project NiftyTrading.Api --no-launch-profile --urls http://127.0.0.1:5180
```

The environment value is process-scoped and inherited by the API. It contains
a secret in process memory and may be accessible to processes with sufficient
local permissions; do not print it or expose it to untrusted child processes.
After stopping the API, clear the variable or close the terminal:

```powershell
Remove-Item Env:\ConnectionStrings__PredictionDatabase -ErrorAction SilentlyContinue
```

If TLS validation fails, configure a trusted certificate and matching server
name; do not silently disable certificate validation. Starting the API does not
prove database access: the history and mock-save endpoints require it.

## Owner: start Angular

In another PowerShell terminal:

```powershell
cd D:\Personal\Project_tut\NiftyLightGBM_App\app\frontend
npm start -- --host 127.0.0.1 --port 4200
```

Open `http://127.0.0.1:4200/`. The dashboard uses synthetic data. Opening
history or saving a mock snapshot causes the API to connect to SQL Server; do
that only when you are ready. The API is unauthenticated and for local use.

## Build verification

`dotnet build app\backend\NiftyTrading.sln --no-restore` passed with zero
warnings and errors. This build did not connect to SQL Server and does not
verify database configuration or persistence.

Because a database password was shared in chat, rotate it and avoid sharing the
replacement.
