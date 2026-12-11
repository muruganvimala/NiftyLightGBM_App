using NiftyTrading.Domain;

namespace NiftyTrading.Application;

public sealed class MockPredictionSource(TimeProvider clock) : IPredictionSource
{
    public Prediction Create() => new()
    {
        Id = Guid.NewGuid(),
        PredictionTimestamp = clock.GetUtcNow(),
        NiftyPrice = 25000m,
        DownProbability = 0.20m,
        SidewaysProbability = 0.25m,
        UpProbability = 0.55m,
        PredictedDirection = "UP",
        Source = "MOCK"
    };
}
