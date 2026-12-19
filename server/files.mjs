// Files of the site folder for the picture step: the same rules as resolve_static in design_lab_server.py.
import fs from 'node:fs';
import path from 'node:path';

const TYPES = { '.html': 'text/html; charset=utf-8', '.htm': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp', '.avif': 'image/avif',
  '.ico': 'image/x-icon', '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.otf': 'font/otf',
  '.txt': 'text/plain; charset=utf-8', '.mp4': 'video/mp4', '.webm': 'video/webm' };

/** A URL path -> a regular file inside dir, or null. A folder serves its index.html. No '..', no hidden names, no backslash
 *  or NUL, and no symlink that leaves the folder or leads to a hidden name inside it. */
export function resolveFile(dir, urlPath) {
  let p;
  try { p = decodeURIComponent(String(urlPath).split('?')[0].split('#')[0]); } catch { return null; }
  if (!p.startsWith('/') || p.includes('\0') || p.includes('\\') || p.includes('//')) return null;
  const parts = p.split('/').filter(Boolean);
  if (parts.some((s) => s.startsWith('.'))) return null;
  let base;
  try { base = fs.realpathSync(path.resolve(dir)); } catch { return null; }
  let f = path.join(base, ...parts);
  try { if (fs.statSync(f).isDirectory()) f = path.join(f, 'index.html'); } catch { return null; }
  try {
    const real = fs.realpathSync(f);
    if (!real.startsWith(base + path.sep)) return null;
    if (path.relative(base, real).split(path.sep).some((s) => s.startsWith('.'))) return null;   // a symlink to a hidden name is hidden too
    return fs.statSync(real).isFile() ? real : null;
  } catch { return null; }
}

export function typeOf(f) { return TYPES[path.extname(f).toLowerCase()] || 'application/octet-stream'; }
