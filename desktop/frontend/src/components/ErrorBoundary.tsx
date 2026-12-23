import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/** Keeps the whole window usable if one panel throws while rendering. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Studio UI render error', error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div className="nf-error-screen" role="alert">
        <div className="nf-error-card">
          <div className="nf-error-badge">NeuroForge Studio</div>
          <h1>یک بخش از نمایشگر خطا داد؛ کارهای در حال اجرا در پس‌زمینه متوقف نشده‌اند.</h1>
          <p>صفحه را دوباره بارگذاری کن تا ادامهٔ کار را ببینی. اگر تکرار شد، این متن کوتاه را نگه دار:</p>
          <code>{this.state.error.message || 'Unknown render error'}</code>
          <button type="button" className="btn btn-accent" onClick={() => window.location.reload()}>
            بارگذاری مجدد
          </button>
        </div>
      </div>
    );
  }
}
