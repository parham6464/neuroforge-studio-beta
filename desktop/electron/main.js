'use strict';

const { app, BrowserWindow, Menu, dialog, ipcMain, shell } = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');

const APP_NAME = 'NeuroForge Studio';
const PROJECT_ROOT = path.resolve(__dirname, '..', '..');
const SMOKE = process.argv.includes('--smoke');
const smokeArg = process.argv.find((arg) => arg.startsWith('--smoke-output='));
const SMOKE_OUTPUT = smokeArg ? smokeArg.slice('--smoke-output='.length) : '';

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
    const exe = path.join(process.resourcesPath, 'runtime', 'neuroforge-studio-runtime.exe');
    if (!fs.existsSync(exe)) throw new Error(`Bundled runtime is missing: ${exe}`);
    return { command: exe, args: commonArgs, env: { ...process.env } };
  }
  const frozenExe = process.env.STUDIO_RUNTIME_EXE || path.join(PROJECT_ROOT, 'runtime-dist', 'neuroforge-studio-runtime.exe');
  if (!process.env.STUDIO_USE_SOURCE && fs.existsSync(frozenExe)) {
    return { command: frozenExe, args: commonArgs, env: { ...process.env }, mode: 'bundled-runtime-dev' };
  }
  const venvPython = path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe');
  const python = fs.existsSync(venvPython) ? venvPython : 'python';
  const env = { ...process.env, PYTHONPATH: path.join(PROJECT_ROOT, 'backend'), PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' };
  if (fs.existsSync('D:\\neuroforge')) env.NEUROFORGE_SOURCE = 'D:\\neuroforge';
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

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1040,
    minHeight: 680,
    show: !SMOKE,
    title: APP_NAME,
    backgroundColor: '#f4f1ea',
    autoHideMenuBar: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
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
          label: 'About NeuroForge Studio',
          click: () => {
            dialog.showMessageBox(mainWindow, {
              type: 'info',
              title: 'About NeuroForge Studio',
              message: `NeuroForge Studio ${app.getVersion()}`,
              detail: `AI-First multi-agent engineering workspace.\nBundled NeuroForge engine: ${runtimeInfo?.neuroforge_version || '0.4.1'}\nRuntime: ${runtimeInfo?.mode || 'n/a'}\nData folder: ${runtimeInfo?.data_dir || app.getPath('userData')}`,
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
    app.setAppUserModelId('ai.neuroforge.studio');
    registerIpc();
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
        dialog.showErrorBox('NeuroForge Studio could not start', `${message}\n\nLogs: ${path.join(app.getPath('userData'), 'logs', 'backend.log')}`);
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
