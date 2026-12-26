'use strict';

/**
 * afterPack hook: apply icon + version metadata to the packaged Windows executable.
 *
 * electron-builder's own resource-edit step intermittently failed here with
 * "UNKNOWN: unknown error, open ...NeuroForge Studio Beta.exe" right after the 210 MB executable was written
 * (something else briefly held the file). This hook runs the same app-builder-lib routine a little later and
 * retries, so the packaged app keeps its icon and version info without the flaky step.
 */

const path = require('node:path');
const { editWindowsResources } = require('app-builder-lib/out/util/resEdit');

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== 'win32') return;
  const packager = context.packager;
  const appInfo = packager.appInfo;
  const exeName = `${appInfo.productFilename}.exe`;
  const file = path.join(context.appOutDir, exeName);
  const versionStrings = {
    FileDescription: appInfo.productName,
    ProductName: appInfo.productName,
    LegalCopyright: appInfo.copyright,
    InternalName: path.basename(exeName, '.exe'),
    OriginalFilename: '',
  };
  if (appInfo.companyName != null) versionStrings.CompanyName = appInfo.companyName;
  const opts = {
    file,
    versionStrings,
    fileVersion: appInfo.shortVersion || appInfo.buildVersion,
    productVersion: appInfo.shortVersionWindows || appInfo.getVersionInWeirdWindowsForm(),
    requestedExecutionLevel: packager.platformSpecificBuildOptions.requestedExecutionLevel,
    iconPath: await packager.getIconPath(),
  };
  let lastError = null;
  for (let attempt = 1; attempt <= 6; attempt += 1) {
    try {
      await editWindowsResources(opts);
      console.log(`[after_pack] executable resources applied to ${exeName} (attempt ${attempt})`);
      return;
    } catch (error) {
      lastError = error;
      console.warn(`[after_pack] resource edit attempt ${attempt} failed: ${error && error.message}`);
      await sleep(2000 * attempt);
    }
  }
  throw lastError;
};
