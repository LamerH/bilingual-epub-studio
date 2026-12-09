/**
 * Minimal EPUB container helper (mirrors src/bilingual_epub_studio/epubio.py).
 */

import { readZip, writeZip } from './zip.js';
import { parseXml, strictCheckBytes } from './xmlfix.js';

const XML_LIKE_RE = /\.(xhtml|html|htm|opf|ncx|xml|svg)$/i;

export function posixDirname(p) {
  const idx = p.lastIndexOf('/');
  return idx < 0 ? '' : p.slice(0, idx);
}

export function posixBasename(p) {
  const idx = p.lastIndexOf('/');
  return idx < 0 ? p : p.slice(idx + 1);
}

export function posixNorm(p) {
  const parts = p.split('/');
  const out = [];
  for (const part of parts) {
    if (!part || part === '.') continue;
    if (part === '..') out.pop();
    else out.push(part);
  }
  return out.join('/');
}

export function posixJoin(a, b) {
  if (!a) return posixNorm(b);
  return posixNorm(`${a}/${b}`);
}

export function posixRelpath(target, fromDir) {
  const t = posixNorm(target).split('/').filter(Boolean);
  const f = posixNorm(fromDir).split('/').filter(Boolean);
  let i = 0;
  while (i < t.length && i < f.length && t[i] === f[i]) i++;
  const ups = new Array(f.length - i).fill('..');
  return [...ups, ...t.slice(i)].join('/') || '.';
}

export class Epub {
  constructor(files) {
    this.files = files; // Map<string, Uint8Array>
  }

  static async read(arrayBufferOrBytes) {
    const files = await readZip(arrayBufferOrBytes);
    return new Epub(files);
  }

  async toBytes() {
    return writeZip(this.files);
  }

  get opfPath() {
    const containerBytes = this.files.get('META-INF/container.xml');
    if (!containerBytes) throw new Error('EPUB missing META-INF/container.xml');
    const doc = parseXml(containerBytes);
    const rf = doc.getElementsByTagNameNS('*', 'rootfile')[0] || doc.getElementsByTagName('rootfile')[0];
    if (!rf) throw new Error('container.xml missing <rootfile>');
    return rf.getAttribute('full-path');
  }

  opfDoc() {
    return parseXml(this.files.get(this.opfPath));
  }

  spinePaths() {
    const opf = this.opfDoc();
    const base = posixDirname(this.opfPath);
    const manifest = new Map();
    for (const item of opf.getElementsByTagNameNS('*', 'item')) {
      manifest.set(item.getAttribute('id'), item.getAttribute('href'));
    }
    const out = [];
    for (const ref of opf.getElementsByTagNameNS('*', 'itemref')) {
      const href = manifest.get(ref.getAttribute('idref'));
      if (href) out.push(posixJoin(base, decodeURIComponent(href)));
    }
    return out;
  }
}

export function validateEpub(epub) {
  const errors = [];
  for (const [name, data] of epub.files.entries()) {
    if (XML_LIKE_RE.test(name)) {
      const err = strictCheckBytes(data);
      if (err) errors.push({ file: name, error: err });
    }
  }
  return errors;
}
