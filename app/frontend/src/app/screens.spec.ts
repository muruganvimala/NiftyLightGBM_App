import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DashboardComponent } from './dashboard.component';
import { HistoryComponent } from './history.component';
import { Prediction, PredictionService } from './prediction.service';

const mock: Prediction = {
  id: 'one', predictionTimestamp: '2026-01-01T00:00:00Z', niftyPrice: 25000,
  downProbability: 0.2, sidewaysProbability: 0.25, upProbability: 0.55,
  predictedDirection: 'UP', source: 'MOCK'
};

describe('prediction screens', () => {
  const api = {
    latest: vi.fn(),
    saveMock: vi.fn(),
    history: vi.fn()
  };
  beforeEach(() => {
    vi.resetAllMocks();
    TestBed.configureTestingModule({
      imports: [DashboardComponent, HistoryComponent],
      providers: [{ provide: PredictionService, useValue: api }]
    });
  });

  it('shows mock probabilities and saves only when requested', () => {
    api.latest.mockReturnValue(of(mock));
    api.saveMock.mockReturnValue(of(mock));
    const fixture = TestBed.createComponent(DashboardComponent);
    fixture.detectChanges();
    const screen: HTMLElement = fixture.nativeElement;
    expect(screen.textContent).toContain('55%');
    expect(screen.textContent).toContain('MOCK');
    expect(api.saveMock).not.toHaveBeenCalled();
    screen.querySelector('button')!.click();
    fixture.detectChanges();
    expect(api.saveMock).toHaveBeenCalledOnce();
    expect(screen.textContent).toContain('saved to history');
  });

  it('shows an error rather than fake history when storage fails', () => {
    api.history.mockReturnValue(throwError(() => new Error('offline')));
    const fixture = TestBed.createComponent(HistoryComponent);
    fixture.detectChanges();
    const screen: HTMLElement = fixture.nativeElement;
    expect(screen.textContent).toContain('Could not load history');
    expect(screen.textContent).not.toContain('No saved predictions yet');
  });
});
