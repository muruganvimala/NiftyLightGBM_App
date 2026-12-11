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
