using NiftyTrading.Domain;

public sealed record PredictionResponse(
    Guid Id,
    DateTimeOffset PredictionTimestamp,
    decimal NiftyPrice,
    decimal DownProbability,
    decimal SidewaysProbability,
    decimal UpProbability,
    string PredictedDirection,
    string Source)
{
    public static PredictionResponse From(Prediction p) =>
        new(p.Id, p.PredictionTimestamp, p.NiftyPrice, p.DownProbability,
            p.SidewaysProbability, p.UpProbability, p.PredictedDirection, p.Source);
}
