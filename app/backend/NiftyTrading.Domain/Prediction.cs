namespace NiftyTrading.Domain;

public sealed class Prediction
{
    public Guid Id { get; set; }
    public DateTimeOffset PredictionTimestamp { get; set; }
    public decimal NiftyPrice { get; set; }
    public decimal DownProbability { get; set; }
    public decimal SidewaysProbability { get; set; }
    public decimal UpProbability { get; set; }
    public string PredictedDirection { get; set; } = "";
    public string Source { get; set; } = "";
}
