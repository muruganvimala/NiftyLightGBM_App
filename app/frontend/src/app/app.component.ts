import { Component } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterLink, RouterLinkActive, RouterOutlet],
  template: `
    <header>
      <div class="shell header">
        <div><strong>NIFTY Research</strong><span class="badge">MOCK DATA</span></div>
        <nav aria-label="Main navigation">
          <a routerLink="/" routerLinkActive="active" [routerLinkActiveOptions]="{exact: true}">Dashboard</a>
          <a routerLink="/history" routerLinkActive="active">History</a>
        </nav>
      </div>
    </header>
    <main class="shell">
      <p class="notice">Synthetic values only. Not market data, a trading signal, or investment advice.</p>
      <router-outlet />
    </main>
  `
})
export class AppComponent {}
