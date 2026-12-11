using NiftyTrading.Domain;

namespace NiftyTrading.Application;

public interface IPredictionSource
{
    Prediction Create();
}

public interface IPredictionHistory
{
    Task SaveAsync(Prediction prediction, CancellationToken cancellationToken);
    Task<IReadOnlyList<Prediction>> ReadRecentAsync(CancellationToken cancellationToken);
}

public sealed class PredictionService(MockPredictionSource source, IPredictionHistory history)
{
    public async Task<Prediction> SaveMockAsync(CancellationToken cancellationToken)
    {
        var prediction = source.Create();
        await history.SaveAsync(prediction, cancellationToken);
        return prediction;
    }

    public Task<IReadOnlyList<Prediction>> HistoryAsync(CancellationToken cancellationToken) =>
        history.ReadRecentAsync(cancellationToken);
}
