/**
 * Zero-dependency ZIP reader & writer for EPUB containers.
 * Uses native Web Streams CompressionStream / DecompressionStream ('deflate-raw').
 * Guarantees EPUB spec: `mimetype` is written first and stored uncompressed (method 0).
 */

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    t[i] = c >>> 0;
  }
  return t;
})();

function crc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  }
  return (c ^ 0xffffffff) >>> 0;
}

const enc = new TextEncoder();
const dec = new TextDecoder('utf-8', { fatal: false });

async function transformBytes(bytes, stream) {
  const writer = stream.writable.getWriter();
  const writePromise = writer.write(bytes).then(() => writer.close());
  const reader = stream.readable.getReader();
  const chunks = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    total += value.length;
  }
  await writePromise;
  const out = new Uint8Array(total);
  let off = 0;
  for (const ch of chunks) {
    out.set(ch, off);
    off += ch.length;
  }
  return out;
}

async function inflateRaw(bytes) {
  return transformBytes(bytes, new DecompressionStream('deflate-raw'));
}

async function deflateRaw(bytes) {
  return transformBytes(bytes, new CompressionStream('deflate-raw'));
}

/**
 * Read a ZIP (Uint8Array or ArrayBuffer) into a Map<string, Uint8Array>.
 */
export async function readZip(input) {
  const data = input instanceof Uint8Array ? input : new Uint8Array(input);
  const dv = new DataView(data.buffer, data.byteOffset, data.byteLength);

  // Locate End of Central Directory (EOCD) signature 0x06054b50
  let eocd = -1;
  const minPos = Math.max(0, data.length - 65557);
  for (let i = data.length - 22; i >= minPos; i--) {
    if (dv.getUint32(i, true) === 0x06054b50) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new Error('Invalid ZIP/EPUB: EOCD record not found');

  const totalEntries = dv.getUint16(eocd + 10, true);
  const cdOffset = dv.getUint32(eocd + 16, true);

  const files = new Map();
  let pos = cdOffset;
  for (let i = 0; i < totalEntries; i++) {
    if (dv.getUint32(pos, true) !== 0x02014b50) {
      throw new Error('Invalid ZIP central directory header');
    }
    const method = dv.getUint16(pos + 10, true);
    const compSize = dv.getUint32(pos + 20, true);
    const nameLen = dv.getUint16(pos + 28, true);
    const extraLen = dv.getUint16(pos + 30, true);
    const commentLen = dv.getUint16(pos + 32, true);
    const localOffset = dv.getUint32(pos + 42, true);

    const name = dec.decode(data.subarray(pos + 46, pos + 46 + nameLen));
    pos += 46 + nameLen + extraLen + commentLen;

    if (name.endsWith('/')) continue;

    // Read Local File Header to get exact data start
    if (dv.getUint32(localOffset, true) !== 0x04034b50) {
      throw new Error(`Invalid local file header for ${name}`);
    }
    const lhNameLen = dv.getUint16(localOffset + 26, true);
    const lhExtraLen = dv.getUint16(localOffset + 28, true);
    const dataStart = localOffset + 30 + lhNameLen + lhExtraLen;
    const raw = data.subarray(dataStart, dataStart + compSize);

    if (method === 0) {
      files.set(name, new Uint8Array(raw));
    } else if (method === 8) {
      files.set(name, await inflateRaw(raw));
    } else {
      throw new Error(`Unsupported ZIP compression method ${method} for ${name}`);
    }
  }
  return files;
}

/**
 * Write Map<string, Uint8Array> into an EPUB-compliant ZIP Uint8Array.
 * `mimetype` is always placed first and stored uncompressed.
 */
export async function writeZip(files) {
  const names = [...files.keys()];
  const mtIdx = names.indexOf('mimetype');
  if (mtIdx > 0) {
    names.splice(mtIdx, 1);
    names.unshift('mimetype');
  }

  const localParts = [];
  const centralParts = [];
  let offset = 0;

  for (const name of names) {
    const raw = files.get(name);
    const nameBytes = enc.encode(name);
    const crc = crc32(raw);
    const isMimetype = name === 'mimetype';
    const method = isMimetype ? 0 : 8;
    const payload = isMimetype ? raw : await deflateRaw(raw);

    // Local File Header (30 bytes + name)
    const lh = new Uint8Array(30 + nameBytes.length);
    const ldv = new DataView(lh.buffer);
    ldv.setUint32(0, 0x04034b50, true);
    ldv.setUint16(4, 20, true);       // version needed
    ldv.setUint16(6, 0x0800, true);   // UTF-8 filename flag
    ldv.setUint16(8, method, true);
    ldv.setUint16(10, 0, true);       // mod time
    ldv.setUint16(12, 0x2821, true);  // mod date (2000-01-01)
    ldv.setUint32(14, crc, true);
    ldv.setUint32(18, payload.length, true);
    ldv.setUint32(22, raw.length, true);
    ldv.setUint16(26, nameBytes.length, true);
    ldv.setUint16(28, 0, true);
    lh.set(nameBytes, 30);

    localParts.push(lh, payload);

    // Central Directory Header (46 bytes + name)
    const ch = new Uint8Array(46 + nameBytes.length);
    const cdv = new DataView(ch.buffer);
    cdv.setUint32(0, 0x02014b50, true);
    cdv.setUint16(4, 20, true);       // version made by
    cdv.setUint16(6, 20, true);       // version needed
    cdv.setUint16(8, 0x0800, true);   // UTF-8 flag
    cdv.setUint16(10, method, true);
    cdv.setUint16(12, 0, true);
    cdv.setUint16(14, 0x2821, true);
    cdv.setUint32(16, crc, true);
    cdv.setUint32(20, payload.length, true);
    cdv.setUint32(24, raw.length, true);
    cdv.setUint16(28, nameBytes.length, true);
    cdv.setUint16(30, 0, true);
    cdv.setUint16(32, 0, true);
    cdv.setUint16(34, 0, true);
    cdv.setUint16(36, 0, true);
    cdv.setUint32(38, 0, true);
    cdv.setUint32(42, offset, true);
    ch.set(nameBytes, 46);
    centralParts.push(ch);

    offset += lh.length + payload.length;
  }

  let cdSize = 0;
  for (const c of centralParts) cdSize += c.length;

  const eocd = new Uint8Array(22);
  const edv = new DataView(eocd.buffer);
  edv.setUint32(0, 0x06054b50, true);
  edv.setUint16(4, 0, true);
  edv.setUint16(6, 0, true);
  edv.setUint16(8, names.length, true);
  edv.setUint16(10, names.length, true);
  edv.setUint32(12, cdSize, true);
  edv.setUint32(16, offset, true);
  edv.setUint16(20, 0, true);

  const totalLen = offset + cdSize + 22;
  const out = new Uint8Array(totalLen);
  let p = 0;
  for (const part of localParts) { out.set(part, p); p += part.length; }
  for (const part of centralParts) { out.set(part, p); p += part.length; }
  out.set(eocd, p);
  return out;
}
