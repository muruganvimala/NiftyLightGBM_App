using System.Net;
using System.Net.Http.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using NiftyTrading.Application;
using NiftyTrading.Domain;
using NiftyTrading.Infrastructure;

namespace NiftyTrading.Tests;

public sealed class PredictionApiTests
{
    [Fact]
    public async Task Latest_is_synthetic_and_does_not_save_history()
    {
        var history = new FakeHistory();
        await using var factory = CreateFactory(history);
        using var client = factory.CreateClient();

        var response = await client.GetFromJsonAsync<PredictionResponse>("/api/predictions/latest");

        Assert.NotNull(response);
        Assert.Equal("MOCK", response.Source);
        Assert.Equal("UP", response.PredictedDirection);
        Assert.Equal(1m, response.DownProbability + response.SidewaysProbability + response.UpProbability);
        Assert.Equal(TimeSpan.Zero, response.PredictionTimestamp.Offset);
        Assert.Empty(history.Items);
    }

    [Fact]
    public async Task Explicit_save_is_returned_by_history()
    {
        var history = new FakeHistory();
        await using var factory = CreateFactory(history);
        using var client = factory.CreateClient();

        var savedResponse = await client.PostAsync("/api/predictions/mock", null);
        savedResponse.EnsureSuccessStatusCode();
        var saved = await savedResponse.Content.ReadFromJsonAsync<PredictionResponse>();
        var rows = await client.GetFromJsonAsync<List<PredictionResponse>>("/api/predictions/history");

        Assert.NotNull(saved);
        Assert.NotNull(rows);
        Assert.Equal(saved.Id, Assert.Single(rows).Id);
        Assert.Equal("MOCK", saved.Source);
    }

    [Fact]
    public async Task Storage_failure_is_not_reported_as_success()
    {
        var history = new FakeHistory { Fail = true };
        await using var factory = CreateFactory(history);
        using var client = factory.CreateClient();

        var save = await client.PostAsync("/api/predictions/mock", null);
        var read = await client.GetAsync("/api/predictions/history");

        Assert.Equal(HttpStatusCode.InternalServerError, save.StatusCode);
        Assert.Equal(HttpStatusCode.InternalServerError, read.StatusCode);
        Assert.Empty(history.Items);
    }

    [Fact]
    public void Sql_server_mapping_preserves_time_price_and_probabilities()
    {
        var options = new DbContextOptionsBuilder<PredictionDbContext>()
            .UseSqlServer("Server=localhost;Database=NotConnected;Integrated Security=true;TrustServerCertificate=true")
            .Options;
        using var db = new PredictionDbContext(options);
        var entity = db.Model.FindEntityType(typeof(Prediction));
        Assert.NotNull(entity);
        Assert.Equal("PredictionHistory", entity.GetTableName());
        Assert.Equal("dbo", entity.GetSchema());
        Assert.Contains("[dbo].[PredictionHistory]", db.Predictions.ToQueryString());
        Assert.Equal("datetimeoffset", entity.FindProperty(nameof(Prediction.PredictionTimestamp))!.GetColumnType());
        Assert.Equal(18, entity.FindProperty(nameof(Prediction.NiftyPrice))!.GetPrecision());
        Assert.Equal(6, entity.FindProperty(nameof(Prediction.UpProbability))!.GetScale());
    }

    private static WebApplicationFactory<Program> CreateFactory(FakeHistory history) =>
        new WebApplicationFactory<Program>().WithWebHostBuilder(builder =>
            builder.ConfigureServices(services =>
            {
                services.RemoveAll<IPredictionHistory>();
                services.AddSingleton<IPredictionHistory>(history);
            }));

    private sealed class FakeHistory : IPredictionHistory
    {
        public List<Prediction> Items { get; } = [];
        public bool Fail { get; init; }

        public Task SaveAsync(Prediction prediction, CancellationToken cancellationToken)
        {
            if (Fail) throw new InvalidOperationException("Synthetic storage failure.");
            Items.Add(prediction);
            return Task.CompletedTask;
        }

        public Task<IReadOnlyList<Prediction>> ReadRecentAsync(CancellationToken cancellationToken)
        {
            if (Fail) throw new InvalidOperationException("Synthetic storage failure.");
            return Task.FromResult<IReadOnlyList<Prediction>>(Items);
        }
    }
}
