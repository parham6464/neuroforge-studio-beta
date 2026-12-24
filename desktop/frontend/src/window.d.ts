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
      onProjectFolderPicked?: (callback: (folder: string) => void) => () => void;
    };
  }
}
