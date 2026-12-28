'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('studio', {
  isElectron: true,
  platform: process.platform,
  selectFolder: () => ipcRenderer.invoke('studio:select-folder'),
  selectFile: (filters) => ipcRenderer.invoke('studio:select-file', filters),
  openExternal: (url) => ipcRenderer.invoke('studio:open-external', url),
  captureBrowser: (webContentsId) => ipcRenderer.invoke('studio:browser-capture', webContentsId),
  setTheme: (theme) => ipcRenderer.invoke('studio:set-theme', theme),
  notifyRunComplete: (payload) => ipcRenderer.invoke('studio:notify-run-complete', payload),
  onNotificationClicked: (callback) => {
    const listener = (_event, payload) => callback(payload || {});
    ipcRenderer.on('studio:notification-clicked', listener);
    return () => ipcRenderer.removeListener('studio:notification-clicked', listener);
  },
  runtime: {
    version: process.env.npm_package_version || '2.0.0-beta.1',
  },
  onProjectFolderPicked: (callback) => {
    const listener = (_event, folder) => callback(folder);
    ipcRenderer.on('studio:project-folder-picked', listener);
    return () => ipcRenderer.removeListener('studio:project-folder-picked', listener);
  },
});
