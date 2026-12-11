import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';

export interface Prediction {
  id: string;
  predictionTimestamp: string;
  niftyPrice: number;
  downProbability: number;
  sidewaysProbability: number;
  upProbability: number;
  predictedDirection: string;
  source: string;
}

@Injectable({ providedIn: 'root' })
export class PredictionService {
  private readonly http = inject(HttpClient);

  latest() { return this.http.get<Prediction>('/api/predictions/latest'); }
  saveMock() { return this.http.post<Prediction>('/api/predictions/mock', {}); }
  history() { return this.http.get<Prediction[]>('/api/predictions/history'); }
}
