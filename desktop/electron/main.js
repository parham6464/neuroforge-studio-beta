'use strict';

const { app, BrowserWindow, Menu, Notification, dialog, ipcMain, nativeTheme, shell, session, webContents } = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const APP_NAME = 'NeuroForge Studio Beta';
const PROJECT_ROOT = path.resolve(__dirname, '..', '..');
const SMOKE = process.argv.includes('--smoke');
const smokeArg = process.argv.find((arg) => arg.startsWith('--smoke-output='));
const SMOKE_OUTPUT = smokeArg ? smokeArg.slice('--smoke-output='.length) : '';
const browserVerifyArg = process.argv.find((arg) => arg.startsWith('--verify-browser='));
const BROWSER_VERIFY_OUTPUT = browserVerifyArg ? browserVerifyArg.slice('--verify-browser='.length) : '';

// Beta uses its own profile root so stable Studio and Beta can run side by side.
app.setName(APP_NAME);
if (!process.env.STUDIO_USER_DATA_DIR && !SMOKE) {
  app.setPath('userData', path.join(app.getPath('appData'), 'NeuroForgeStudioBeta'));
}

// Optional isolated profile folder (used by automated verification and portable setups).
if (process.env.STUDIO_USER_DATA_DIR) {
  try {
    const customUserData = path.resolve(process.env.STUDIO_USER_DATA_DIR);
    fs.mkdirSync(customUserData, { recursive: true });
    app.setPath('userData', customUserData);
  } catch (error) {
    process.stderr.write(`Could not apply STUDIO_USER_DATA_DIR: ${error && error.message ? error.message : error}\n`);
  }
}
// --smoke must never touch the real user's profile or data folder.
if (SMOKE && !process.env.STUDIO_USER_DATA_DIR) {
  try {
    const smokeUserData = path.join(os.tmpdir(), `neuroforge-studio-beta-smoke-${process.pid}`);
    fs.mkdirSync(smokeUserData, { recursive: true });
    app.setPath('userData', smokeUserData);
  } catch (error) {
    process.stderr.write(`Could not isolate smoke profile: ${error && error.message ? error.message : error}\n`);
  }
}

let mainWindow = null;
let backendProcess = null;
let backendLog = null;
let runtimeInfo = null;
let backendPort = 0;
let token = '';

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function findFreePort(host = '127.0.0.1') {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on('error', reject);
    server.listen(0, host, () => {
      const address = server.address();
      const port = typeof address === 'object' && address ? address.port : 0;
      server.close(() => resolve(port));
    });
  });
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForHealth(port, timeoutMs = 45000) {
  const started = Date.now();
  let lastError = '';
  while (Date.now() - started < timeoutMs) {
    if (backendProcess && backendProcess.exitCode !== null) {
      throw new Error(`Local runtime exited early with code ${backendProcess.exitCode}. ${lastError}`);
    }
    try {
      const result = await new Promise((resolve, reject) => {
        const req = http.get({ host: '127.0.0.1', port, path: '/api/health', timeout: 1500 }, (res) => {
          let body = '';
          res.setEncoding('utf8');
          res.on('data', (chunk) => { body += chunk; });
          res.on('end', () => {
            if (res.statusCode === 200) {
              try { resolve(JSON.parse(body)); } catch { resolve({ status: 'ok' }); }
            } else reject(new Error(`HTTP ${res.statusCode}`));
          });
        });
        req.on('timeout', () => req.destroy(new Error('health timeout')));
        req.on('error', reject);
      });
      if (result && result.status === 'ok') return result;
    } catch (error) {
      lastError = error && error.message ? error.message : String(error);
    }
    await delay(220);
  }
  throw new Error(`Local runtime did not become ready within ${Math.round(timeoutMs / 1000)}s: ${lastError}`);
}

function resolveStaticDir() {
  if (process.env.STUDIO_STATIC_DIR) return process.env.STUDIO_STATIC_DIR;
  if (app.isPackaged) return path.join(process.resourcesPath, 'renderer');
  return path.join(PROJECT_ROOT, 'desktop', 'frontend', 'dist');
}

function resolveRuntimeTempDir() {
  if (process.env.STUDIO_RUNTIME_TEMP) {
    try {
      const dir = path.resolve(process.env.STUDIO_RUNTIME_TEMP);
      fs.mkdirSync(dir, { recursive: true });
      return dir;
    } catch { /* fall through */ }
  }
  // Keep PyInstaller's one-file extraction off the system drive when possible.
  const candidates = [
    path.join(path.dirname(process.execPath), 'runtime-tmp'),
    path.join(app.getPath('userData'), 'runtime-tmp'),
  ];
  for (const dir of candidates) {
    try {
      fs.mkdirSync(dir, { recursive: true });
      // Remove stale _MEI extraction directories left by forced kills/crashes.
      const now = Date.now();
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        if (!entry.isDirectory() || !entry.name.startsWith('_MEI')) continue;
        const full = path.join(dir, entry.name);
        try {
          if (now - fs.statSync(full).mtimeMs > 5 * 60 * 1000) fs.rmSync(full, { recursive: true, force: true });
        } catch { /* still in use */ }
      }
      return dir;
    } catch { /* try next location */ }
  }
  return os.tmpdir();
}

function runtimeEnv(baseEnv) {
  const tmpDir = resolveRuntimeTempDir();
  return { ...baseEnv, TEMP: tmpDir, TMP: tmpDir, TMPDIR: tmpDir };
}

function resolveRuntimeCommand({ port, dataDir, staticDir }) {
  const commonArgs = [
    'serve',
    '--host', '127.0.0.1',
    '--port', String(port),
    '--data-dir', dataDir,
    '--token', token,
    '--static-dir', staticDir,
  ];
  if (app.isPackaged) {
    const packaged = [
      path.join(process.resourcesPath, 'runtime', 'neuroforge-studio-runtime.exe'),
      path.join(process.resourcesPath, 'runtime', 'neuroforge-studio-runtime', 'neuroforge-studio-runtime.exe'),
    ];
    const exe = packaged.find((candidate) => fs.existsSync(candidate));
    if (!exe) throw new Error(`Bundled runtime is missing: ${packaged[0]}`);
    return { command: exe, args: commonArgs, env: runtimeEnv(process.env) };
  }
  const frozenCandidates = [
    process.env.STUDIO_RUNTIME_EXE || '',
    path.join(PROJECT_ROOT, 'runtime-dist', 'neuroforge-studio-runtime', 'neuroforge-studio-runtime.exe'),
    path.join(PROJECT_ROOT, 'runtime-dist', 'neuroforge-studio-runtime.exe'),
  ].filter(Boolean);
  const frozenExe = frozenCandidates.find((candidate) => fs.existsSync(candidate)) || '';
  if (!process.env.STUDIO_USE_SOURCE && frozenExe) {
    return { command: frozenExe, args: commonArgs, env: runtimeEnv(process.env), mode: 'bundled-runtime-dev' };
  }
  const venvPython = path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe');
  const python = fs.existsSync(venvPython) ? venvPython : 'python';
  const env = { ...process.env, PYTHONPATH: path.join(PROJECT_ROOT, 'backend'), PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' };
  const devNeuroforge = process.env.NEUROFORGE_SOURCE || path.resolve(PROJECT_ROOT, '..', 'NeuroForge-v2');
  if (fs.existsSync(devNeuroforge)) env.NEUROFORGE_SOURCE = devNeuroforge;
  return { command: python, args: ['-m', 'studio_backend', ...commonArgs], env, mode: 'source-python' };
}

async function startBackend() {
  const dataDir = path.join(app.getPath('userData'), 'data');
  const logsDir = path.join(app.getPath('userData'), 'logs');
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(logsDir, { recursive: true });
  const staticDir = resolveStaticDir();
  const devUrl = process.env.STUDIO_DEV_URL || '';
  backendPort = devUrl ? 8765 : await findFreePort();
  token = crypto.randomBytes(24).toString('hex');
  const plan = resolveRuntimeCommand({ port: backendPort, dataDir, staticDir });
  backendLog = fs.createWriteStream(path.join(logsDir, 'backend.log'), { flags: 'a' });
  backendLog.write(`\n[${new Date().toISOString()}] starting ${plan.mode || 'runtime'}: ${plan.command} ${plan.args.join(' ')}\n`);
  backendProcess = spawn(plan.command, plan.args, {
    cwd: app.getPath('userData'),
    env: plan.env,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  backendProcess.stdout.on('data', (chunk) => backendLog.write(chunk));
  backendProcess.stderr.on('data', (chunk) => backendLog.write(chunk));
  backendProcess.on('error', (error) => backendLog.write(`spawn error: ${error.message}\n`));
  const health = await waitForHealth(backendPort, app.isPackaged ? 60000 : 30000);
  runtimeInfo = {
    mode: plan.mode || (app.isPackaged ? 'bundled-runtime' : 'source-python'),
    port: backendPort,
    url: `http://127.0.0.1:${backendPort}`,
    data_dir: dataDir,
    log_file: path.join(logsDir, 'backend.log'),
    static_dir: staticDir,
    neuroforge_version: health.neuroforge_version,
    studio_version: app.getVersion(),
  };
  return runtimeInfo;
}

function stopBackend() {
  if (!backendProcess) return;
  const child = backendProcess;
  backendProcess = null;
  try {
    if (process.platform === 'win32' && child.pid) {
      spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
    } else {
      child.kill('SIGTERM');
    }
  } catch {
    try { child.kill(); } catch { /* already gone */ }
  }
  try { backendLog?.end(); } catch { /* noop */ }
}

const THEME_COLORS = {
  dark: { background: '#0b1220', symbol: '#e9f1ff', overlay: '#0b1322' },
  light: { background: '#f4f7fb', symbol: '#172033', overlay: '#f4f7fb' },
};
let currentTheme = 'dark';

function applyWindowTheme(theme) {
  currentTheme = theme === 'light' ? 'light' : 'dark';
  const colors = THEME_COLORS[currentTheme];
  try { nativeTheme.themeSource = currentTheme; } catch { /* older Electron */ }
  if (mainWindow && !mainWindow.isDestroyed()) {
    try {
      mainWindow.setBackgroundColor(colors.background);
      if (process.platform !== 'darwin' && typeof mainWindow.setTitleBarOverlay === 'function') {
        mainWindow.setTitleBarOverlay({ color: colors.overlay, symbolColor: colors.symbol, height: 36 });
      }
    } catch { /* titlebar overlay unsupported on this platform */ }
  }
}

function createWindow() {
  const overlayOptions = process.platform !== 'darwin' ? { titleBarOverlay: { color: THEME_COLORS[currentTheme].overlay, symbolColor: THEME_COLORS[currentTheme].symbol, height: 36 } } : {};
  mainWindow = new BrowserWindow({
    width: 1500,
    height: 940,
    minWidth: 900,
    minHeight: 640,
    show: !SMOKE,
    title: APP_NAME,
    backgroundColor: THEME_COLORS[currentTheme].background,
    titleBarStyle: 'hidden',
    autoHideMenuBar: true,
    ...overlayOptions,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
      webviewTag: true,
      backgroundThrottling: true,
    },
  });
  const devUrl = process.env.STUDIO_DEV_URL;
  const target = devUrl ? `${devUrl}/?token=${token}` : `http://127.0.0.1:${backendPort}/?token=${token}`;
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url).catch(() => undefined);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const allowed = url.startsWith(`http://127.0.0.1:${backendPort}`) || (devUrl && url.startsWith(devUrl));
    if (!allowed) {
      event.preventDefault();
      if (/^https?:\/\//i.test(url)) shell.openExternal(url).catch(() => undefined);
    }
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  mainWindow.on('focus', () => { try { mainWindow?.flashFrame(false); } catch { /* older Electron */ } });
  applyWindowTheme(currentTheme);
  mainWindow.loadURL(target).catch((error) => backendLog?.write(`loadURL error: ${error.message}\n`));
  return mainWindow;
}

function buildMenu() {
  const template = [
    {
      label: 'File',
      submenu: [
        {
          label: 'Open Project Folder…',
          accelerator: 'CmdOrCtrl+O',
          click: async () => {
            if (!mainWindow) return;
            const result = await dialog.showOpenDialog(mainWindow, { title: 'Open project folder', properties: ['openDirectory'] });
            if (!result.canceled && result.filePaths[0]) {
              mainWindow.webContents.send('studio:project-folder-picked', result.filePaths[0]);
            }
          },
        },
        { type: 'separator' },
        { role: 'quit' },
      ],
    },
    { label: 'Edit', submenu: [{ role: 'undo' }, { role: 'redo' }, { type: 'separator' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        { role: 'toggleDevTools' },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: 'Help',
      submenu: [
        {
          label: 'About NeuroForge Studio Beta',
          click: () => {
            dialog.showMessageBox(mainWindow, {
              type: 'info',
              title: 'About NeuroForge Studio Beta',
              message: `NeuroForge Studio Beta ${app.getVersion()}`,
              detail: `AI-First multi-agent engineering workspace.\nBundled NeuroForge engine: ${runtimeInfo?.neuroforge_version || '2.0.0-beta.1'}\nRuntime: ${runtimeInfo?.mode || 'n/a'}\nData folder: ${runtimeInfo?.data_dir || app.getPath('userData')}`,
            }).catch(() => undefined);
          },
        },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function registerIpc() {
  ipcMain.handle('studio:select-folder', async () => {
    const result = await dialog.showOpenDialog(mainWindow, { title: 'Choose a project folder', properties: ['openDirectory'] });
    return result.canceled ? null : result.filePaths[0] || null;
  });
  ipcMain.handle('studio:select-file', async (_event, filters) => {
    const result = await dialog.showOpenDialog(mainWindow, {
      title: 'Choose a file',
      properties: ['openFile'],
      filters: Array.isArray(filters) ? filters : [{ name: 'All files', extensions: ['*'] }],
    });
    return result.canceled ? null : result.filePaths[0] || null;
  });
  ipcMain.handle('studio:open-external', async (_event, url) => {
    if (typeof url === 'string' && /^https?:\/\//i.test(url)) await shell.openExternal(url);
    return true;
  });
  ipcMain.handle('studio:runtime-info', () => runtimeInfo || {});
  ipcMain.handle('studio:set-theme', (_event, theme) => {
    applyWindowTheme(theme);
    return { ok: true, theme: currentTheme };
  });
  ipcMain.handle('studio:notify-run-complete', (_event, payload) => {
    try {
      const data = payload && typeof payload === 'object' ? payload : {};
      const kind = String(data.kind || 'completed') === 'failed' ? 'failed' : 'completed';
      const title = String(data.title || (kind === 'failed' ? 'Work failed' : 'Work finished')).slice(0, 120);
      const body = String(data.body || '').slice(0, 320);
      if (!Notification.isSupported()) return { ok: false, supported: false };
      const notification = new Notification({
        title,
        body,
        silent: false,
        timeoutType: 'default',
      });
      notification.on('click', () => {
        try {
          if (mainWindow && !mainWindow.isDestroyed()) {
            if (mainWindow.isMinimized()) mainWindow.restore();
            if (!mainWindow.isVisible()) mainWindow.show();
            mainWindow.focus();
            mainWindow.webContents.send('studio:notification-clicked', {
              roomId: String(data.roomId || ''),
              projectId: String(data.projectId || ''),
            });
          }
        } catch { /* focus is best-effort */ }
      });
      notification.show();
      // Also flash the taskbar button when the window is not focused, so completion is visible at a glance.
      try {
        if (mainWindow && !mainWindow.isDestroyed() && !mainWindow.isFocused()) mainWindow.flashFrame(true);
      } catch { /* optional */ }
      return { ok: true, supported: true };
    } catch (error) {
      return { ok: false, supported: false, error: error && error.message ? String(error.message) : String(error) };
    }
  });
  ipcMain.handle('studio:browser-capture', async (_event, webContentsId) => {
    const id = Number(webContentsId);
    if (!Number.isInteger(id) || id <= 0) return null;
    const contents = webContents.fromId(id);
    if (!contents || contents.isDestroyed() || contents.getType() !== 'webview') return null;
    try {
      const image = await contents.capturePage();
      return image.isEmpty() ? null : image.toDataURL();
    } catch {
      return null;
    }
  });
}

function configurePermissions() {
  const localOrigins = new Set([`http://127.0.0.1:${backendPort}`, 'http://localhost:5173', 'http://127.0.0.1:5173']);
  const devUrl = process.env.STUDIO_DEV_URL || '';
  if (devUrl) {
    try { localOrigins.add(new URL(devUrl).origin); } catch { /* ignore */ }
  }
  const allowed = new Set(['media', 'notifications', 'clipboard-sanitized-write', 'fullscreen', 'pointerLock']);
  const check = (origin, permission) => allowed.has(permission) && (localOrigins.has(origin) || origin.startsWith(`http://127.0.0.1:${backendPort}`));
  try {
    session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback, details) => {
      const origin = (details && details.requestingUrl) ? details.requestingUrl : '';
      let originRoot = '';
      try { originRoot = new URL(origin).origin; } catch { originRoot = ''; }
      callback(check(originRoot, permission));
    });
    session.defaultSession.setPermissionCheckHandler((_webContents, permission, requestingOrigin) => check(requestingOrigin || '', permission));
  } catch { /* permission hardening is best-effort */ }
  app.on('web-contents-created', (_event, contents) => {
    if (contents.getType() === 'webview') {
      contents.setWindowOpenHandler(({ url }) => {
        // OAuth/login popups stay inside the embedded browser view instead of spawning stray windows.
        if (/^https?:\/\//i.test(url)) contents.loadURL(url).catch(() => undefined);
        return { action: 'deny' };
      });
    }
  });
}

function configureDownloads() {
  try {
    session.defaultSession.on('will-download', (_event, item) => {
      try {
        const folder = app.getPath('downloads');
        fs.mkdirSync(folder, { recursive: true });
        const raw = item.getFilename() || 'download';
        const ext = path.extname(raw);
        const base = ext ? raw.slice(0, -ext.length) : raw;
        let target = path.join(folder, raw);
        let counter = 1;
        while (fs.existsSync(target)) {
          target = path.join(folder, `${base} (${counter})${ext}`);
          counter += 1;
        }
        item.setSavePath(target);
      } catch {
        /* fall back to Electron's default save location */
      }
    });
  } catch {
    /* downloads remain best-effort */
  }
}

async function runSmoke() {
  try {
    const win = createWindow();
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Renderer did not finish loading within 20s')), 20000);
      win.webContents.once('did-finish-load', () => { clearTimeout(timer); resolve(); });
      win.webContents.once('did-fail-load', (_event, code, description) => { clearTimeout(timer); reject(new Error(`Load failed ${code}: ${description}`)); });
    });
    let heading = '';
    for (let attempt = 0; attempt < 60; attempt += 1) {
      heading = await win.webContents.executeJavaScript("(document.querySelector('h1') && document.querySelector('h1').textContent) || ''");
      if (heading) break;
      await sleep(250);
    }
    const bodyText = await win.webContents.executeJavaScript("document.body.innerText.slice(0, 400)");
    const result = {
      ok: Boolean(heading) && bodyText.includes('NeuroForge'),
      title: await win.webContents.getTitle(),
      heading,
      runtime: runtimeInfo,
      electron: process.versions.electron,
      platform: process.platform,
    };
    if (SMOKE_OUTPUT) fs.writeFileSync(SMOKE_OUTPUT, JSON.stringify(result, null, 2), 'utf8');
    process.stdout.write(`STUDIO_SMOKE_RESULT ${JSON.stringify(result)}\n`);
    return result.ok;
  } catch (error) {
    const result = { ok: false, error: error && error.message ? error.message : String(error), runtime: runtimeInfo };
    if (SMOKE_OUTPUT) {
      try { fs.writeFileSync(SMOKE_OUTPUT, JSON.stringify(result, null, 2), 'utf8'); } catch { /* noop */ }
    }
    process.stderr.write(`STUDIO_SMOKE_ERROR ${result.error}\n`);
    return false;
  }
}

async function runBrowserVerify(outputPath) {
  const report = { ok: false, checks: {}, errors: [], runtime: runtimeInfo, electron: process.versions.electron, platform: process.platform };
  let win = null;
  try {
    const targetUrl = process.env.STUDIO_VERIFY_BROWSER_URL || '';
    if (!targetUrl || !/^https?:\/\//i.test(targetUrl)) throw new Error('STUDIO_VERIFY_BROWSER_URL must be an http(s) URL');
    win = createWindow();
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Renderer did not finish loading within 25s')), 25000);
      win.webContents.once('did-finish-load', () => { clearTimeout(timer); resolve(); });
      win.webContents.once('did-fail-load', (_event, code, description) => { clearTimeout(timer); reject(new Error(`Load failed ${code}: ${description}`)); });
    });
    const script = `(async () => {
      const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
      const waitFor = async (fn, timeout, label) => {
        const started = Date.now();
        while (Date.now() - started < timeout) {
          try { const value = fn(); if (value) return value; } catch (error) { /* keep polling */ }
          await sleep(160);
        }
        throw new Error('Timed out waiting for: ' + label);
      };
      await waitFor(() => document.querySelector('.ws-welcome h1'), 30000, 'workspace welcome');
      // First-run language chooser: a returning user dismisses it with one click; do the same here so the
      // Browser verification exercises the real post-chooser UI (no blocking modal over fullscreen webview).
      await sleep(700);
      const langChoice = document.querySelector('[data-testid="lang-choice-fa"]');
      if (langChoice) {
        langChoice.click();
        await waitFor(() => !document.querySelector('[data-testid="lang-chooser"]'), 8000, 'first-run language chooser dismissed');
      }
      const rail = Array.from(document.querySelectorAll('.nf-rail button')).find((button) => (button.getAttribute('aria-label') || '').startsWith('Studio Browser'));
      if (!rail) throw new Error('Studio Browser nav button not found');
      rail.click();
      await waitFor(() => {
        const page = document.querySelector('.nf-browser-page');
        return page && page.innerText.includes('Embedded Chromium ready') ? page : null;
      }, 20000, 'embedded browser ready');
      const input = document.querySelector('#browser-url');
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(input, ${JSON.stringify(targetUrl)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await sleep(160);
      const go = document.querySelector('.nf-browser-page button[aria-label="Open address"]');
      if (!go) throw new Error('Open address button not found');
      go.click();
      const webview = await waitFor(() => document.querySelector('.nf-browser-page webview'), 15000, 'webview element');
      const guest = {
        url: () => { try { return webview.getURL(); } catch (error) { return ''; } },
        title: () => { try { return webview.getTitle(); } catch (error) { return ''; } },
      };
      const backButton = () => document.querySelector('.nf-browser-page button[aria-label="Back"]');
      const forwardButton = () => document.querySelector('.nf-browser-page button[aria-label="Forward"]');
      await waitFor(() => guest.url().includes('/browser-fixture.html') && guest.title() === 'NF Browser Fixture', 45000, 'webview fixture page');
      const pageText = (document.querySelector('.nf-browser-page') || {}).innerText || '';
      const cleanChrome = !document.querySelector('.nf-browser-meta') && !document.querySelector('.nf-browser-quick') && !pageText.includes('OpenCode docs') && !pageText.includes('DeepSeek Harness');
      const webviewTitle = await webview.executeJavaScript('document.title');
      const webviewHeading = await webview.executeJavaScript("(document.querySelector('h1') || {}).textContent || ''");
      await webview.executeJavaScript("(document.getElementById('next') || {}).click ? (document.getElementById('next').click(), true) : false");
      await waitFor(() => guest.url().includes('/browser-fixture-2.html') && guest.title() === 'NF Browser Fixture 2', 20000, 'second fixture page');
      const linkTitle = guest.title();
      await waitFor(() => backButton() && !backButton().disabled, 10000, 'back button enabled');
      backButton().click();
      await waitFor(() => guest.url().endsWith('/browser-fixture.html') && guest.title() === 'NF Browser Fixture', 20000, 'back navigation');
      const backUrl = guest.url();
      await waitFor(() => forwardButton() && !forwardButton().disabled, 10000, 'forward button enabled');
      forwardButton().click();
      await waitFor(() => guest.url().includes('/browser-fixture-2.html'), 20000, 'forward navigation');
      const forwardUrl = guest.url();
      await waitFor(() => backButton() && !backButton().disabled, 10000, 'back button enabled again');
      backButton().click();
      await waitFor(() => guest.url().endsWith('/browser-fixture.html') && guest.title() === 'NF Browser Fixture', 20000, 'second back navigation');
      const backAgainUrl = guest.url();
      const fsButton = document.querySelector('.nf-browser-page button[aria-label="Enter fullscreen"]');
      if (!fsButton) throw new Error('Fullscreen button not found');
      fsButton.click();
      await waitFor(() => document.querySelector('.nf-browser-page.nf-page-fullscreen'), 10000, 'browser fullscreen mode');
      await sleep(650);
      const viewportRect = document.querySelector('.nf-browser-viewport').getBoundingClientRect();
      const webviewRect = webview.getBoundingClientRect();
      const save = Array.from(document.querySelectorAll('.nf-browser-page button')).find((button) => (button.innerText || '').includes('Save screenshot'));
      if (!save) throw new Error('Save screenshot button not found');
      save.click();
      const saved = await waitFor(() => {
        const el = document.querySelector('.nf-browser-saved');
        return el && el.innerText.includes('Saved:') ? el : null;
      }, 30000, 'screenshot saved notice');
      return {
        webviewTitle,
        webviewHeading,
        savedText: saved.innerText,
        savedPath: saved.getAttribute('title') || '',
        browserBadge: (document.querySelector('.nf-browser-page') || {}).innerText || '',
        cleanChrome,
        linkTitle,
        linkUrl: forwardUrl,
        backUrl,
        forwardUrl,
        backAgainUrl,
        fullscreenActive: Boolean(document.querySelector('.nf-browser-page.nf-page-fullscreen')),
        viewportRect: { width: viewportRect.width, height: viewportRect.height, bottom: viewportRect.bottom },
        webviewRect: { width: webviewRect.width, height: webviewRect.height, bottom: webviewRect.bottom },
      };
    })()`;
    const details = await win.webContents.executeJavaScript(script, true);
    const savedPath = String(details.savedPath || '');
    let pngOk = false;
    let savedBytes = 0;
    try {
      const bytes = fs.readFileSync(savedPath);
      savedBytes = bytes.length;
      pngOk = savedBytes > 5000 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47;
    } catch (error) {
      report.errors.push(`Could not read captured screenshot: ${error && error.message ? error.message : error}`);
    }
    let fullscreenShot = null;
    let bottomBrightness = 0;
    try {
      const shot = await win.webContents.capturePage();
      if (!shot.isEmpty() && process.env.STUDIO_VERIFY_BROWSER_SHOT) {
        fs.writeFileSync(process.env.STUDIO_VERIFY_BROWSER_SHOT, shot.toPNG());
        const size = shot.getSize();
        const bitmap = shot.toBitmap();
        const x = Math.floor(size.width * 0.5);
        const y = Math.floor(size.height * 0.9);
        const offset = (y * size.width + x) * 4;
        bottomBrightness = Number(bitmap[offset]) + Number(bitmap[offset + 1]) + Number(bitmap[offset + 2]);
        fullscreenShot = { width: size.width, height: size.height, x, y, brightness: bottomBrightness, bytes: shot.toPNG().length };
      }
    } catch (error) {
      report.errors.push(`Could not capture fullscreen host screenshot: ${error && error.message ? error.message : error}`);
    }
    const viewportRect = details.viewportRect || {};
    const webviewRect = details.webviewRect || {};
    const fillsViewport = Boolean(
      details.fullscreenActive
      && Number(webviewRect.width) >= Number(viewportRect.width) - 2
      && Number(webviewRect.height) >= Number(viewportRect.height) - 2
      && Math.abs(Number(webviewRect.bottom) - Number(viewportRect.bottom)) <= 2
    );
    report.checks.electron_host_browser_ready = String(details.browserBadge || '').includes('Embedded Chromium ready');
    report.checks.webview_loaded_real_remote_page = details.webviewTitle === 'NF Browser Fixture';
    report.checks.webview_dom_reports_fixture_title = String(details.webviewHeading || '').includes('NeuroForge Browser Fixture') && String(details.savedText || '').includes('Saved:');
    report.checks.browser_clean_address_chrome = Boolean(details.cleanChrome);
    report.checks.browser_link_navigation_works = details.linkTitle === 'NF Browser Fixture 2' && String(details.linkUrl || '').includes('/browser-fixture-2.html');
    report.checks.browser_back_forward_buttons_work = String(details.backUrl || '').endsWith('/browser-fixture.html') && String(details.forwardUrl || '').includes('/browser-fixture-2.html') && String(details.backAgainUrl || '').endsWith('/browser-fixture.html');
    report.checks.browser_fullscreen_fills_viewport = fillsViewport;
    report.checks.browser_fullscreen_painted_to_bottom = bottomBrightness > 140;
    report.checks.capture_saved_real_png_via_ipc_and_api = pngOk;
    report.details = { webviewTitle: details.webviewTitle, webviewHeading: details.webviewHeading, savedText: details.savedText, savedPath, viewportRect, webviewRect, fullscreenShot, backUrl: details.backUrl, forwardUrl: details.forwardUrl, backAgainUrl: details.backAgainUrl };
    report.saved_bytes = savedBytes;
    report.fullscreen_screenshot_bytes = fullscreenShot ? fullscreenShot.bytes : 0;
    report.ok = report.checks.electron_host_browser_ready && report.checks.webview_loaded_real_remote_page && report.checks.webview_dom_reports_fixture_title && report.checks.browser_clean_address_chrome && report.checks.browser_link_navigation_works && report.checks.browser_back_forward_buttons_work && report.checks.browser_fullscreen_fills_viewport && report.checks.browser_fullscreen_painted_to_bottom && report.checks.capture_saved_real_png_via_ipc_and_api && report.errors.length === 0;
  } catch (error) {
    report.errors.push(`${error && error.name ? error.name : 'Error'}: ${error && error.message ? error.message : String(error)}`);
  }
  try { fs.writeFileSync(outputPath, JSON.stringify(report, null, 2), 'utf8'); } catch { /* ignore report write error */ }
  process.stdout.write(`STUDIO_BROWSER_VERIFY_RESULT ${JSON.stringify(report)}\n`);
  return report.ok;
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });
  app.whenReady().then(async () => {
    app.setAppUserModelId('ai.neuroforge.studio.beta');
    registerIpc();
    configurePermissions();
    configureDownloads();
    buildMenu();
    try {
      await startBackend();
    } catch (error) {
      const message = error && error.message ? error.message : String(error);
      if (SMOKE) {
        const result = { ok: false, error: `Backend startup failed: ${message}`, runtime: runtimeInfo };
        if (SMOKE_OUTPUT) {
          try { fs.writeFileSync(SMOKE_OUTPUT, JSON.stringify(result, null, 2), 'utf8'); } catch { /* noop */ }
        }
        process.stderr.write(`STUDIO_SMOKE_ERROR ${result.error}\n`);
        app.exit(1);
      } else {
        dialog.showErrorBox('NeuroForge Studio Beta could not start', `${message}\n\nLogs: ${path.join(app.getPath('userData'), 'logs', 'backend.log')}`);
        app.exit(1);
      }
      return;
    }
    if (SMOKE) {
      const ok = await runSmoke();
      stopBackend();
      app.exit(ok ? 0 : 1);
      return;
    }
    if (BROWSER_VERIFY_OUTPUT) {
      const ok = await runBrowserVerify(BROWSER_VERIFY_OUTPUT);
      stopBackend();
      app.exit(ok ? 0 : 1);
      return;
    }
    createWindow();
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });
  app.on('window-all-closed', () => {
    stopBackend();
    if (process.platform !== 'darwin') app.quit();
  });
  app.on('before-quit', () => stopBackend());
  process.on('exit', () => stopBackend());
}
