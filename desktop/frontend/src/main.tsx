import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
import { StudioProvider } from './state/StudioContext';
import { LanguageProvider } from './lib/i18n';
import './index.css';
import './v2.css';
import './v3.css';
import './theme.css';
import './avatars.css';
import './graph.css';

let initialTheme: 'dark' | 'light' = 'dark';
try {
  const savedTheme = window.localStorage.getItem('nf.studio.theme');
  initialTheme = savedTheme === 'light' ? 'light' : 'dark';
  document.documentElement.dataset.theme = initialTheme;
  if (window.studio?.isElectron) {
    document.documentElement.classList.add('electron-shell');
    void window.studio.setTheme?.(initialTheme);
  }
} catch {
  document.documentElement.dataset.theme = 'dark';
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary>
      <LanguageProvider>
        <StudioProvider>
          <App />
        </StudioProvider>
      </LanguageProvider>
    </ErrorBoundary>
  </StrictMode>,
);
