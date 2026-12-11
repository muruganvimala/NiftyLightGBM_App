using Microsoft.EntityFrameworkCore;
using NiftyTrading.Application;
using NiftyTrading.Domain;

namespace NiftyTrading.Infrastructure;

public sealed class SqlPredictionHistory(PredictionDbContext db) : IPredictionHistory
{
    public async Task SaveAsync(Prediction prediction, CancellationToken cancellationToken)
    {
        db.Predictions.Add(prediction);
        await db.SaveChangesAsync(cancellationToken);
    }

    public async Task<IReadOnlyList<Prediction>> ReadRecentAsync(CancellationToken cancellationToken) =>
        await db.Predictions.AsNoTracking().OrderByDescending(p => p.PredictionTimestamp)
            .ThenByDescending(p => p.Id).Take(100).ToListAsync(cancellationToken);
}
