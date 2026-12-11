using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;
using NiftyTrading.Domain;

namespace NiftyTrading.Infrastructure;

public sealed class PredictionDbContext(DbContextOptions<PredictionDbContext> options) : DbContext(options)
{
    public DbSet<Prediction> Predictions => Set<Prediction>();

    protected override void OnModelCreating(ModelBuilder modelBuilder) =>
        modelBuilder.ApplyConfiguration(new PredictionConfiguration());
}

public sealed class PredictionConfiguration : IEntityTypeConfiguration<Prediction>
{
    public void Configure(EntityTypeBuilder<Prediction> builder)
    {
        builder.ToTable("PredictionHistory", "dbo");
        builder.HasKey(p => p.Id);
        builder.Property(p => p.PredictionTimestamp).HasColumnType("datetimeoffset").IsRequired();
        builder.Property(p => p.NiftyPrice).HasPrecision(18, 2);
        builder.Property(p => p.DownProbability).HasPrecision(9, 6);
        builder.Property(p => p.SidewaysProbability).HasPrecision(9, 6);
        builder.Property(p => p.UpProbability).HasPrecision(9, 6);
        builder.Property(p => p.PredictedDirection).HasMaxLength(8).IsUnicode(false).IsRequired();
        builder.Property(p => p.Source).HasMaxLength(32).IsUnicode(false).IsRequired();
        builder.HasIndex(p => p.PredictionTimestamp);
    }
}
