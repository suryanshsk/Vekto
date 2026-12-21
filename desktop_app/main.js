const { app, BrowserWindow, screen, globalShortcut, ipcMain, Tray, Menu, nativeImage } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

let pillWindow;
let settingsWindow;
let tray;
let statusTimer;
let coreProcess;
let coreStartPromise;
const smokeTestMode = process.argv.includes('--smoke-test');

const VEKTO_DIR = path.join(os.homedir(), '.vekto');
const TOKEN_PATH = path.join(VEKTO_DIR, 'session.token');
const CONFIG_PATH = path.join(VEKTO_DIR, 'config.json');

function getCoreBaseUrl() {
  if (process.env.VEKTO_PORT) {
    return `http://127.0.0.1:${process.env.VEKTO_PORT}`;
  }
  try {
    const configText = fs.readFileSync(CONFIG_PATH, 'utf8').replace(/^\uFEFF/, '');
    const cfg = JSON.parse(configText);
    return `http://${cfg.server_host || '127.0.0.1'}:${cfg.server_port || 8000}`;
  } catch {
    return 'http://127.0.0.1:8000';
  }
}

function getCoreLaunchSpec() {
  if (app.isPackaged) {
    const executable = path.join(
      process.resourcesPath,
      'backend',
      'vekto-core',
      process.platform === 'win32' ? 'vekto-core.exe' : 'vekto-core'
    );
    if (!fs.existsSync(executable)) return null;
    return { command: executable, args: [], cwd: path.dirname(executable), packaged: true };
  }

  const projectRoot = path.resolve(__dirname, '..');
  const pythonCandidates = process.platform === 'win32'
    ? [path.join(projectRoot, '.venv', 'Scripts', 'python.exe')]
    : [path.join(projectRoot, '.venv', 'bin', 'python3'), path.join(projectRoot, '.venv', 'bin', 'python')];
  const python = process.env.VEKTO_PYTHON || pythonCandidates.find((candidate) => fs.existsSync(candidate));
  return {
    command: python || (process.platform === 'win32' ? 'python' : 'python3'),
    args: ['-m', 'core.server'],
    cwd: projectRoot,
    packaged: false,
  };
}

async function coreIsHealthy() {
  try {
    const response = await fetch(`${getCoreBaseUrl()}/health`, { signal: AbortSignal.timeout(700) });
    return response.ok;
  } catch {
    return false;
  }
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function ensureCoreRunning() {
  if (coreStartPromise) return coreStartPromise;
  coreStartPromise = (async () => {
    if (await coreIsHealthy()) {
      console.info('[Vekto] Connected to an existing Core Hub.');
      return true;
    }

    const launch = getCoreLaunchSpec();
    if (!launch) {
      console.error('[Vekto] Bundled Core Hub is missing. Reinstall Vekto or run the Core Hub from source.');
      return false;
    }

    const env = { ...process.env, PYTHONUNBUFFERED: '1' };
    console.info(`[Vekto] Starting Core Hub (${launch.packaged ? 'bundled' : 'development'}).`);
    coreProcess = spawn(launch.command, launch.args, {
      cwd: launch.cwd,
      env,
      shell: false,
      windowsHide: true,
      stdio: 'ignore',
    });
    coreProcess.once('error', (error) => {
      console.error(`[Vekto] Could not start Core Hub: ${error.message}`);
      coreProcess = null;
    });
    coreProcess.once('exit', (code, signal) => {
      console.info(`[Vekto] Core Hub exited (code=${code}, signal=${signal}).`);
      coreProcess = null;
    });

    for (let attempt = 0; attempt < 50; attempt += 1) {
      if (await coreIsHealthy()) {
        console.info('[Vekto] Core Hub is ready.');
        return true;
      }
      if (!coreProcess) return false;
      await delay(300);
    }
    console.error('[Vekto] Core Hub did not become ready within 15 seconds.');
    return false;
  })().finally(() => {
    coreStartPromise = null;
  });
  return coreStartPromise;
}

function readSessionToken() {
  try {
    return fs.readFileSync(TOKEN_PATH, 'utf8').trim();
  } catch {
    return '';
  }
}

async function callCore(endpoint, method = 'GET', body = null) {
  const token = readSessionToken();
  const headers = { 'X-Vekto-Token': token };
  const options = { method, headers };
  if (body) {
    headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const res = await fetch(`${getCoreBaseUrl()}${endpoint}`, options);
  if (!res.ok) {
    throw new Error(`Core HTTP ${res.status}`);
  }
  return res.json();
}

function createHardenedWebPreferences() {
  return {
    preload: path.join(__dirname, 'preload.js'),
    contextIsolation: true,
    nodeIntegration: false,
    sandbox: true,
  };
}

function createPillWindow() {
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;
  const pillWidth = 420;
  const pillHeight = 112;

  pillWindow = new BrowserWindow({
    width: pillWidth,
    height: pillHeight,
    x: Math.round((width - pillWidth) / 2),
    y: height - pillHeight - 14,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    resizable: false,
    skipTaskbar: true,
    hasShadow: false,
    webPreferences: createHardenedWebPreferences(),
  });

  pillWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  pillWindow.loadFile(path.join(__dirname, 'pill.html'));
  pillWindow.webContents.on('will-navigate', (e) => e.preventDefault());
  pillWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
}

function createSettingsWindow() {
  if (settingsWindow) {
    settingsWindow.focus();
    return;
  }
  settingsWindow = new BrowserWindow({
    width: 460,
    height: 740,
    title: 'Vekto Settings',
    resizable: false,
    webPreferences: createHardenedWebPreferences(),
  });
  settingsWindow.loadFile(path.join(__dirname, 'settings.html'));
  settingsWindow.webContents.on('will-navigate', (e) => e.preventDefault());
  settingsWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  settingsWindow.on('closed', () => { settingsWindow = null; });
}

ipcMain.handle('vekto:wake', () => callCore('/wake', 'POST'));
ipcMain.handle('vekto:stop', () => callCore('/stop', 'POST'));
ipcMain.handle('vekto:get-config', () => callCore('/config', 'GET'));
ipcMain.handle('vekto:get-status', () => callCore('/status', 'GET'));
ipcMain.handle('vekto:save-config', (_event, payload) => callCore('/config', 'POST', payload));
ipcMain.on('vekto:open-settings', createSettingsWindow);

async function pollAgentStatus() {
  if (!pillWindow || pillWindow.isDestroyed()) return;
  try {
    const status = await callCore('/status', 'GET');
    pillWindow.webContents.send('agent-status', status);
  } catch {
    pillWindow.webContents.send('agent-status', { state: 'offline', always_listen: false });
  } finally {
    if (pillWindow && !pillWindow.isDestroyed()) statusTimer = setTimeout(pollAgentStatus, 150);
  }
}

app.whenReady().then(() => {
  createPillWindow();
  if (smokeTestMode) {
    pillWindow.webContents.once('did-finish-load', () => app.quit());
    pillWindow.webContents.once('did-fail-load', (_event, errorCode, errorDescription) => {
      console.error(`[Vekto] Smoke test renderer failed to load (${errorCode}): ${errorDescription}`);
      app.exit(1);
    });
    return;
  }

  pollAgentStatus();
  ensureCoreRunning().catch((error) => {
    console.error(`[Vekto] Core Hub startup failed: ${error.message}`);
  });

  globalShortcut.register('CommandOrControl+Space', () => {
    if (pillWindow) pillWindow.webContents.send('toggle-listening');
  });

  const iconPath = app.isPackaged
    ? path.join(process.resourcesPath, 'vekto.png')
    : path.join(__dirname, 'assets', 'vekto.png');
  const trayIcon = fs.existsSync(iconPath) ? iconPath : nativeImage.createEmpty();
  tray = new Tray(trayIcon);
  tray.setToolTip('Vekto Voice Agent');
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Settings (Providers, Models & Wake Word)', click: createSettingsWindow },
    { label: 'Emergency Stop', click: () => callCore('/stop', 'POST').catch(() => {}) },
    { type: 'separator' },
    { label: 'Quit Vekto', click: () => app.quit() },
  ]));
});

app.on('will-quit', () => {
  if (statusTimer) clearTimeout(statusTimer);
  globalShortcut.unregisterAll();
  if (coreProcess && !coreProcess.killed) coreProcess.kill();
});
