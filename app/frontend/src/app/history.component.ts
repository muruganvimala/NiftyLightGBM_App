import { DatePipe, DecimalPipe, PercentPipe } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { Prediction, PredictionService } from './prediction.service';

@Component({
  standalone: true,
  imports: [DatePipe, DecimalPipe, PercentPipe],
  template: `
    <h1>Prediction history</h1>
    <p class="muted">Most recent 100 saved snapshots &middot; times shown in IST</p>
    @if (error()) {
      <p class="error" role="alert">{{ error() }}</p>
    } @else if (predictions(); as rows) {
      @if (rows.length === 0) {
        <p>No saved predictions yet.</p>
      } @else {
        <div class="card table-wrap">
          <table>
            <thead><tr><th>Time (IST)</th><th>Price</th><th>DOWN</th><th>SIDEWAYS</th><th>UP</th><th>Direction</th><th>Source</th></tr></thead>
            <tbody>
              @for (p of rows; track p.id) {
                <tr>
                  <td>{{ p.predictionTimestamp | date:'medium':'+0530' }}</td>
                  <td>{{ p.niftyPrice | number:'1.2-2' }}</td>
                  <td>{{ p.downProbability | percent:'1.0-2' }}</td>
                  <td>{{ p.sidewaysProbability | percent:'1.0-2' }}</td>
                  <td>{{ p.upProbability | percent:'1.0-2' }}</td>
                  <td>{{ p.predictedDirection }}</td><td>{{ p.source }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    } @else {
      <p>Loading history...</p>
    }
  `
})
export class HistoryComponent implements OnInit {
  private readonly api = inject(PredictionService);
  readonly predictions = signal<Prediction[] | null>(null);
  readonly error = signal('');

  ngOnInit(): void {
    this.api.history().subscribe({
      next: rows => this.predictions.set(rows),
      error: () => this.error.set('Could not load history. Check the API and SQL Server configuration.')
    });
  }
}
