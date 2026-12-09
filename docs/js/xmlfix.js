/**
 * Fault-tolerant XHTML parsing, repair, normalisation, and strict XML validation.
 * Mirrors src/bilingual_epub_studio/xmlfix.py.
 */

export const XHTML_NS = 'http://www.w3.org/1999/xhtml';

const VOID_TAGS = new Set([
  'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
  'meta', 'param', 'source', 'track', 'wbr',
]);

const HTML_ENTITIES = [
  [/&nbsp;/g, '&#160;', '&nbsp;'],
  [/&copy;/g, '&#169;', '&copy;'],
  [/&hellip;/g, '&#8230;', '&hellip;'],
  [/&mdash;/g, '&#8212;', '&mdash;'],
  [/&ndash;/g, '&#8211;', '&ndash;'],
];

const RE_CLOSE_BR = /<\/br\s*>/gi;
const RE_OPEN_BR = /<br((?:\s[^<>]*?)?)(?<!\/)>/gi;
const RE_BAD_AMP = /&(?!(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);)/g;

const dec = new TextDecoder('utf-8', { fatal: false });
const enc = new TextEncoder();

function getParserError(doc) {
  const err = doc.getElementsByTagName('parsererror')[0];
  if (!err) return null;
  return (err.textContent || 'XML parse error').trim().slice(0, 240);
}

export function strictCheckText(xmlStr) {
  const parser = new DOMParser();
  const doc = parser.parseFromString(xmlStr, 'application/xhtml+xml');
  return getParserError(doc);
}

export function strictCheckBytes(bytes) {
  return strictCheckText(dec.decode(bytes));
}

export function repairXmlString(str) {
  const notes = [];
  let fixed = str;

  const closeBrs = fixed.match(RE_CLOSE_BR);
  if (closeBrs) {
    fixed = fixed.replace(RE_CLOSE_BR, '');
    notes.push(`removed ${closeBrs.length} stray </br>`);
  }
  const openBrs = fixed.match(RE_OPEN_BR);
  if (openBrs) {
    fixed = fixed.replace(RE_OPEN_BR, '<br$1/>');
    notes.push(`self-closed ${openBrs.length} unclosed <br>`);
  }
  for (const [re, rep, label] of HTML_ENTITIES) {
    if (re.test(fixed)) {
      fixed = fixed.replace(re, rep);
      notes.push(`replaced HTML entity ${label}`);
    }
  }
  if (RE_BAD_AMP.test(fixed)) {
    fixed = fixed.replace(RE_BAD_AMP, '&amp;');
    notes.push("escaped bare '&'");
  }
  return { fixed, notes };
}

export function parseXhtml(bytes) {
  const raw = typeof bytes === 'string' ? bytes : dec.decode(bytes);
  const parser = new DOMParser();

  // 1. Strict parse first
  let doc = parser.parseFromString(raw, 'application/xhtml+xml');
  if (!getParserError(doc)) {
    return { doc, notes: [] };
  }

  // 2. Apply known byte/text repairs and re-parse strictly
  const { fixed, notes } = repairXmlString(raw);
  doc = parser.parseFromString(fixed, 'application/xhtml+xml');
  if (!getParserError(doc)) {
    return { doc, notes };
  }

  // 3. Fallback: parse as HTML5 and import into a clean XHTML document
  const htmlDoc = parser.parseFromString(fixed, 'text/html');
  const xhtmlDoc = document.implementation.createDocument(XHTML_NS, 'html', null);
  const srcHtml = htmlDoc.documentElement;
  for (const attr of [...srcHtml.attributes]) {
    try { xhtmlDoc.documentElement.setAttribute(attr.name, attr.value); } catch {}
  }
  for (const child of [...srcHtml.childNodes]) {
    xhtmlDoc.documentElement.appendChild(xhtmlDoc.importNode(child, true));
  }
  notes.push('recovered via HTML5 parser');
  return { doc: xhtmlDoc, notes };
}

function normaliseEmptyElements(root) {
  const all = root.getElementsByTagName('*');
  for (let i = 0; i < all.length; i++) {
    const el = all[i];
    const local = (el.localName || '').toLowerCase();
    if (!VOID_TAGS.has(local) && el.childNodes.length === 0) {
      el.appendChild(root.ownerDocument.createTextNode(''));
    }
  }
}

export function serializeXhtml(doc) {
  normaliseEmptyElements(doc.documentElement);
  const ser = new XMLSerializer();
  let body = ser.serializeToString(doc.documentElement);
  // Strip any stray xml declaration if serializer emitted one
  body = body.replace(/^<\?xml[^?]*\?>\s*/i, '');
  const full = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n' + body + '\n';
  return enc.encode(full);
}

export function parseXml(bytes) {
  const str = typeof bytes === 'string' ? bytes : dec.decode(bytes);
  const parser = new DOMParser();
  const doc = parser.parseFromString(str, 'application/xml');
  const err = getParserError(doc);
  if (err) throw new Error(`XML parse error: ${err}`);
  return doc;
}

export function serializeXml(doc) {
  const ser = new XMLSerializer();
  let body = ser.serializeToString(doc.documentElement);
  body = body.replace(/^<\?xml[^?]*\?>\s*/i, '');
  return enc.encode('<?xml version="1.0" encoding="UTF-8"?>\n' + body + '\n');
}
