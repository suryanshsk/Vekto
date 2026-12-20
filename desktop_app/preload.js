const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('vekto', {
  onToggleListening: (cb) => ipcRenderer.on('toggle-listening', cb),
  onAgentStatus: (cb) => ipcRenderer.on('agent-status', (_event, status) => cb(status)),
  openSettings: () => ipcRenderer.send('vekto:open-settings'),
  wake: () => ipcRenderer.invoke('vekto:wake'),
  stop: () => ipcRenderer.invoke('vekto:stop'),
  getConfig: () => ipcRenderer.invoke('vekto:get-config'),
  getStatus: () => ipcRenderer.invoke('vekto:get-status'),
  saveConfig: (payload) => ipcRenderer.invoke('vekto:save-config', payload),
});
