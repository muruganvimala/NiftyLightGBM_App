import { DatePipe, DecimalPipe, PercentPipe } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { finalize } from 'rxjs';
import { Prediction, PredictionService } from './prediction.service';

@Component({
  standalone: true,
  imports: [DatePipe, DecimalPipe, PercentPipe],
  template: `
    <h1>Next candle prediction</h1>
    <p class="muted">Demonstration only &middot; no model or broker connection</p>
    @if (error()) { <p class="error" role="alert">{{ error() }}</p> }
    @if (message()) { <p class="success" role="status">{{ message() }}</p> }
    @if (prediction(); as p) {
      <section class="card">
        <div class="row"><span class="muted">NIFTY price (synthetic)</span><span class="badge">{{ p.source }}</span></div>
        <p class="price">{{ p.niftyPrice | number:'1.2-2' }}</p>
        <p>Predicted direction: <strong>{{ p.predictedDirection }}</strong></p>
        <p class="muted">Prediction time: {{ p.predictionTimestamp | date:'medium':'+0530' }} IST</p>
      </section>
      <section class="card">
        <h2>Probabilities</h2>
        <div class="probabilities">
          <div>DOWN<strong>{{ p.downProbability | percent:'1.0-2' }}</strong></div>
          <div>SIDEWAYS<strong>{{ p.sidewaysProbability | percent:'1.0-2' }}</strong></div>
          <div>UP<strong>{{ p.upProbability | percent:'1.0-2' }}</strong></div>
        </div>
      </section>
      <button type="button" (click)="save()" [disabled]="saving()">Save mock prediction</button>
    } @else if (!error()) {
      <p>Loading mock prediction...</p>
    }
  `
})
export class DashboardComponent implements OnInit {
  private readonly api = inject(PredictionService);
  readonly prediction = signal<Prediction | null>(null);
  readonly error = signal('');
  readonly message = signal('');
  readonly saving = signal(false);

  ngOnInit(): void {
    this.api.latest().subscribe({
      next: prediction => this.prediction.set(prediction),
      error: () => this.error.set('Could not load the mock prediction. Check that the API is running.')
    });
  }

  save(): void {
    if (this.saving()) return;
    this.error.set('');
    this.message.set('');
    this.saving.set(true);
    this.api.saveMock().pipe(finalize(() => this.saving.set(false))).subscribe({
      next: prediction => {
        this.prediction.set(prediction);
        this.message.set('Mock prediction saved to history.');
      },
      error: () => this.error.set('Could not save history. Check the API and SQL Server configuration.')
    });
  }
}
