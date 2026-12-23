const params = new URLSearchParams(window.location.search);
const urlToken = params.get('token');
if (urlToken) {
  try {
    window.sessionStorage.setItem('nf.studio.token', urlToken);
  } catch {
    // session storage is optional
  }
}

export const TOKEN =
  urlToken ||
  (() => {
    try {
      return window.sessionStorage.getItem('nf.studio.token');
    } catch {
      return null;
    }
  })() ||
  (import.meta.env.VITE_STUDIO_TOKEN as string | undefined) ||
  'dev-token';

export class ApiError extends Error {
  status: number;
  payload: any;
  constructor(message: string, status: number, payload?: any) {
    super(message);
    this.status = status;
    this.payload = payload;
  }
}

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  headers.set('X-Studio-Token', TOKEN);
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  let response: Response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch (err: any) {
    throw new ApiError(`Cannot reach the Studio backend: ${err?.message || 'network error'}`, 0);
  }
  const text = await response.text();
  let payload: any = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!response.ok) {
    const message =
      (payload && typeof payload === 'object' && (payload.error || payload.detail || payload.message)) ||
      `Request failed with HTTP ${response.status}`;
    throw new ApiError(typeof message === 'string' ? message : JSON.stringify(message), response.status, payload);
  }
  return payload as T;
}

export const get = <T = any>(path: string) => api<T>(path);
export const post = <T = any>(path: string, body: any = {}) =>
  api<T>(path, { method: 'POST', body: body instanceof FormData ? body : JSON.stringify(body) });
export const patch = <T = any>(path: string, body: any = {}) =>
  api<T>(path, { method: 'PATCH', body: JSON.stringify(body) });
export const put = <T = any>(path: string, body: any = {}) =>
  api<T>(path, { method: 'PUT', body: JSON.stringify(body) });
export const del = <T = any>(path: string) => api<T>(path, { method: 'DELETE' });

export function withToken(url: string): string {
  if (!url) return url;
  if (url.startsWith('blob:') || url.startsWith('data:')) return url;
  const separator = url.includes('?') ? '&' : '?';
  return `${url}${separator}token=${encodeURIComponent(TOKEN)}`;
}

export async function fetchBlobUrl(path: string): Promise<string> {
  const response = await fetch(path, { headers: { 'X-Studio-Token': TOKEN } });
  if (!response.ok) throw new ApiError(`Download failed with HTTP ${response.status}`, response.status);
  const blob = await response.blob();
  return URL.createObjectURL(blob);
}

export async function fetchTextFile(path: string): Promise<string> {
  const response = await fetch(path, { headers: { 'X-Studio-Token': TOKEN } });
  if (!response.ok) throw new ApiError(`Could not open file (HTTP ${response.status})`, response.status);
  return response.text();
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const response = await fetch(path, { headers: { 'X-Studio-Token': TOKEN } });
  if (!response.ok) throw new ApiError(`Download failed with HTTP ${response.status}`, response.status);
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename || 'download';
  link.rel = 'noopener';
  link.style.display = 'none';
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
}

export function wsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${proto}://${window.location.host}/ws?token=${encodeURIComponent(TOKEN)}`;
}

export function downloadJson(filename: string, data: unknown): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function formatError(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return String(err);
}
