/**
 * Minimal EPUB container helper (mirrors src/bilingual_epub_studio/epubio.py).
 */

import { readZip, writeZip } from './zip.js';
import { XHTML_NS, parseXhtml, parseXml, strictCheckBytes } from './xmlfix.js';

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

  tocStarts() {
    const starts = new Set();
    const opf = this.opfDoc();
    const opfDir = posixDirname(this.opfPath);
    const items = [...opf.getElementsByTagNameNS('*', 'item')];

    for (const item of items) {
      const props = (item.getAttribute('properties') || '').split(/\s+/);
      const href = item.getAttribute('href');
      if (props.includes('nav') && href) {
        const npath = posixJoin(opfDir, decodeURIComponent(href));
        if (this.files.has(npath)) {
          try {
            const { doc } = parseXhtml(this.files.get(npath));
            const ndir = posixDirname(npath);
            for (const a of doc.getElementsByTagNameNS(XHTML_NS, 'a')) {
              const h = (a.getAttribute('href') || '').split('#')[0];
              if (h && !/^(https?:|mailto:)/i.test(h)) {
                starts.add(posixJoin(ndir, decodeURIComponent(h)));
              }
            }
          } catch {}
        }
      }
    }

    if (!starts.size) {
      for (const item of items) {
        const href = item.getAttribute('href');
        if (item.getAttribute('media-type') === 'application/x-dtbncx+xml' && href) {
          const cpath = posixJoin(opfDir, decodeURIComponent(href));
          if (this.files.has(cpath)) {
            try {
              const ncx = parseXml(this.files.get(cpath));
              const cdir = posixDirname(cpath);
              for (const c of ncx.getElementsByTagNameNS('*', 'content')) {
                const src = (c.getAttribute('src') || '').split('#')[0];
                if (src) starts.add(posixJoin(cdir, decodeURIComponent(src)));
              }
            } catch {}
          }
        }
      }
    }
    return starts;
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
