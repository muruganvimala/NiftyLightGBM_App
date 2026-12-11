import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { Prediction, PredictionService } from './prediction.service';

const mock: Prediction = {
  id: 'one', predictionTimestamp: '2026-01-01T00:00:00Z', niftyPrice: 25000,
  downProbability: 0.2, sidewaysProbability: 0.25, upProbability: 0.55,
  predictedDirection: 'UP', source: 'MOCK'
};

describe('PredictionService', () => {
  let service: PredictionService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    service = TestBed.inject(PredictionService);
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());

  it('loads the latest prediction without saving', () => {
    service.latest().subscribe(result => expect(result).toEqual(mock));
    const request = http.expectOne('/api/predictions/latest');
    expect(request.request.method).toBe('GET');
    request.flush(mock);
  });

  it('saves explicitly and loads history', () => {
    service.saveMock().subscribe(result => expect(result.source).toBe('MOCK'));
    const save = http.expectOne('/api/predictions/mock');
    expect(save.request.method).toBe('POST');
    save.flush(mock);
    service.history().subscribe(rows => expect(rows).toEqual([mock]));
    http.expectOne('/api/predictions/history').flush([mock]);
  });
});
