export {};

declare global {
  interface Window {
    studio?: {
      isElectron: boolean;
      platform: string;
      selectFolder: () => Promise<string | null>;
      selectFile: (filters?: Array<{ name: string; extensions: string[] }>) => Promise<string | null>;
      openExternal?: (url: string) => Promise<void>;
      captureBrowser?: (webContentsId: number) => Promise<string | null>;
  setTheme?: (theme: 'dark' | 'light') => Promise<{ ok: boolean; theme: string }>;
      runtime?: { version?: string };
      notifyRunComplete?: (payload: {
        runId: string;
        kind: 'completed' | 'failed';
        title: string;
        body: string;
        roomId?: string;
        projectId?: string;
      }) => Promise<{ ok: boolean; supported?: boolean }>;
      onNotificationClicked?: (callback: (payload: { roomId?: string; projectId?: string }) => void) => () => void;
      onProjectFolderPicked?: (callback: (folder: string) => void) => () => void;
    };
  }
}
