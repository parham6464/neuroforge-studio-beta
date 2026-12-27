// Build the desktop renderer and the mobile PWA, then copy the mobile build into the renderer's
// /mobile folder so the packaged app serves it (same layout scripts/verify.ps1 used to do by hand).
import { execSync } from 'node:child_process';
import { cpSync, existsSync, rmSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const run = (command) => execSync(command, { cwd: root, stdio: 'inherit' });

run('npm --prefix desktop/frontend run build');
run('npm --prefix desktop/mobile run build');
const source = resolve(root, 'desktop/mobile/dist');
const destination = resolve(root, 'desktop/frontend/dist/mobile');
if (!existsSync(resolve(source, 'index.html'))) {
  throw new Error(`mobile build missing: ${source}`);
}
rmSync(destination, { recursive: true, force: true });
cpSync(source, destination, { recursive: true });
console.log(`[build_frontend] mobile PWA copied to ${destination}`);
