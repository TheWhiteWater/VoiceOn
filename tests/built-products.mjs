// Exercise the same assembled products as the installer and store ZIPs.
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const root = new URL('../', import.meta.url);
execFileSync('python3', [fileURLToPath(new URL('scripts/package_extensions.py', root))]);
export function productDirectory(product, isPublic = false) {
  if (isPublic === 'preview') return new URL('extension/', root);
  if (isPublic === 'store') {
    execFileSync('python3', [fileURLToPath(new URL('scripts/package_extensions.py', root)), '--store']);
    return new URL('build/extensions/store/public/' + product + '/', root);
  }
  if (isPublic) {
    execFileSync('python3', [fileURLToPath(new URL('scripts/package_extensions.py', root)), '--product', product, '--public']);
    return new URL('build/extensions/public/' + product + '/', root);
  }
  return new URL('build/extensions/' + product + '/', root);
}
