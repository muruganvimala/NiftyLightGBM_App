using Microsoft.EntityFrameworkCore;
using NiftyTrading.Application;
using NiftyTrading.Infrastructure;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddProblemDetails();
builder.Services.AddSingleton(TimeProvider.System);
builder.Services.AddSingleton<MockPredictionSource>();
builder.Services.AddSingleton<IPredictionSource>(services => services.GetRequiredService<MockPredictionSource>());
builder.Services.AddScoped<PredictionService>();
builder.Services.AddDbContext<PredictionDbContext>((services, options) =>
{
    var configuration = services.GetRequiredService<IConfiguration>();
    var connection = configuration.GetConnectionString("PredictionDatabase");
    if (string.IsNullOrWhiteSpace(connection))
        throw new InvalidOperationException("ConnectionStrings:PredictionDatabase is not configured.");
    options.UseSqlServer(connection, sql => sql.MigrationsAssembly(typeof(PredictionDbContext).Assembly.FullName));
});
builder.Services.AddScoped<IPredictionHistory, SqlPredictionHistory>();

var app = builder.Build();
app.UseExceptionHandler();

app.MapGet("/api/predictions/latest", (IPredictionSource source) =>
    Results.Ok(PredictionResponse.From(source.Create())));

app.MapPost("/api/predictions/mock", async (PredictionService service, CancellationToken cancellationToken) =>
    Results.Ok(PredictionResponse.From(await service.SaveMockAsync(cancellationToken))));

app.MapGet("/api/predictions/history", async (PredictionService service, CancellationToken cancellationToken) =>
    Results.Ok((await service.HistoryAsync(cancellationToken)).Select(PredictionResponse.From)));

app.Run();

public partial class Program;
