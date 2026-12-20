const { app, BrowserWindow, screen, globalShortcut, ipcMain, Tray, Menu, nativeImage } = require('electron');
const fs = require('fs');
const os = require('os');
const path = require('path');

let pillWindow;
let settingsWindow;
let tray;
let statusTimer;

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
  pillWindow.loadFile('pill.html');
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
    height: 540,
    title: 'Vekto Settings',
    resizable: false,
    webPreferences: createHardenedWebPreferences(),
  });
  settingsWindow.loadFile('settings.html');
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
  pollAgentStatus();

  globalShortcut.register('CommandOrControl+Space', () => {
    if (pillWindow) pillWindow.webContents.send('toggle-listening');
  });

  const iconPath = path.join(__dirname, 'icon.png');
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
});
