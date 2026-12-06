'use strict';
// CBOR (RFC 8949), as much of it as the Startup Advisor API's bodies need. The service speaks Smithy RPC v2 CBOR:
// a request's body is a CBOR map of the input's members, and so is an answer's, with an error's type under
// "__type". encode() writes maps, lists, text, bytes, whole numbers, other numbers (as 64-bit floats), true, false
// and null. decode() reads every CBOR type, and gives the value inside a tag: a date (tag 1) is the number of
// seconds it wraps.

const MAX_DEPTH = 32; // deeper than any answer of this service: a guard against a body built to exhaust the stack

function head(major, n) {
  const m = major << 5;
  if (n < 24) return Buffer.from([m | n]);
  if (n < 0x100) return Buffer.from([m | 24, n]);
  if (n < 0x10000) {
    const b = Buffer.alloc(3);
    b[0] = m | 25;
    b.writeUInt16BE(n, 1);
    return b;
  }
  if (n < 0x100000000) {
    const b = Buffer.alloc(5);
    b[0] = m | 26;
    b.writeUInt32BE(n, 1);
    return b;
  }
  const b = Buffer.alloc(9);
  b[0] = m | 27;
  b.writeBigUInt64BE(BigInt(n), 1);
  return b;
}

function parts(value, out, depth) {
  if (depth > MAX_DEPTH) throw new TypeError('CBOR: the value is nested too deeply');
  if (value === null) return void out.push(Buffer.from([0xf6]));
  if (value === true || value === false) return void out.push(Buffer.from([value ? 0xf5 : 0xf4]));
  if (typeof value === 'number') {
    if (Number.isSafeInteger(value)) return void out.push(value >= 0 ? head(0, value) : head(1, -1 - value));
    if (!Number.isFinite(value)) throw new TypeError('CBOR: not a finite number');
    const b = Buffer.alloc(9);
    b[0] = 0xfb;
    b.writeDoubleBE(value, 1);
    return void out.push(b);
  }
  if (typeof value === 'string') {
    const text = Buffer.from(value, 'utf8');
    return void out.push(head(3, text.length), text);
  }
  if (Buffer.isBuffer(value) || value instanceof Uint8Array) return void out.push(head(2, value.length), Buffer.from(value));
  if (Array.isArray(value)) {
    out.push(head(4, value.length));
    for (const item of value) parts(item, out, depth + 1);
    return undefined;
  }
  if (typeof value === 'object') {
    const keys = Object.keys(value).filter((key) => value[key] !== undefined); // a member that isn't set is left out
    out.push(head(5, keys.length));
    for (const key of keys) {
      parts(key, out, depth + 1);
      parts(value[key], out, depth + 1);
    }
    return undefined;
  }
  throw new TypeError(`CBOR: can't write a ${typeof value}`);
}

/**
 * @param {*} value
 * @returns {Buffer}
 * @throws {TypeError} for a value CBOR has no form for here (a function, a symbol, NaN)
 */
function encode(value) {
  const out = [];
  parts(value, out, 0);
  return Buffer.concat(out);
}

/**
 * @param {Buffer|Uint8Array} bytes one CBOR value, with nothing after it
 * @returns {*} maps as objects, byte strings as Buffers, and a tagged value as the value inside the tag
 * @throws {Error} when the bytes aren't one whole CBOR value
 */
function decode(bytes) {
  const buf = Buffer.isBuffer(bytes) ? bytes : Buffer.from(bytes);
  let at = 0;
  const need = (n) => {
    if (at + n > buf.length) throw new Error('CBOR: the body ends early');
  };

  function argument(info) {
    if (info < 24) return info;
    if (info === 24) { need(1); return buf[at++]; }
    if (info === 25) { need(2); at += 2; return buf.readUInt16BE(at - 2); }
    if (info === 26) { need(4); at += 4; return buf.readUInt32BE(at - 4); }
    if (info === 27) { need(8); at += 8; return Number(buf.readBigUInt64BE(at - 8)); }
    throw new Error('CBOR: not a valid length');
  }

  // A text or byte string: one piece, or pieces up to a break (an indefinite length).
  function string(major, info, depth) {
    if (info !== 31) {
      const n = argument(info);
      need(n);
      at += n;
      return buf.subarray(at - n, at);
    }
    const pieces = [];
    for (;;) {
      need(1);
      if (buf[at] === 0xff) { at++; break; }
      const b = buf[at++];
      if (b >> 5 !== major || (b & 31) === 31) throw new Error('CBOR: a string piece of the wrong type');
      pieces.push(string(major, b & 31, depth + 1));
    }
    return Buffer.concat(pieces);
  }

  function item(depth) {
    if (depth > MAX_DEPTH) throw new Error('CBOR: the body is nested too deeply');
    need(1);
    const b = buf[at++];
    const major = b >> 5;
    const info = b & 31;
    if (major === 0) return argument(info);
    if (major === 1) return -1 - argument(info);
    if (major === 2) return Buffer.from(string(2, info, depth));
    if (major === 3) return string(3, info, depth).toString('utf8');
    if (major === 4 || major === 5) {
      const out = major === 4 ? [] : {};
      const count = info === 31 ? Infinity : argument(info) * (major === 5 ? 2 : 1);
      let key;
      for (let i = 0; i < count; i++) {
        need(1);
        if (info === 31 && buf[at] === 0xff) { at++; break; }
        const value = item(depth + 1);
        if (major === 4) out.push(value);
        else if (i % 2 === 0) key = String(value);
        else if (key !== '__proto__') out[key] = value;
      }
      return out;
    }
    if (major === 6) {
      argument(info); // the tag's number: a date (1) is its seconds, and any other tag is the value it wraps
      return item(depth + 1);
    }
    if (info === 20) return false;
    if (info === 21) return true;
    if (info === 22) return null;
    if (info === 23) return undefined;
    if (info === 25) {
      need(2);
      at += 2;
      const h = buf.readUInt16BE(at - 2);
      const exp = (h >> 10) & 31;
      const frac = h & 1023;
      const sign = h & 0x8000 ? -1 : 1;
      if (exp === 0) return sign * 2 ** -14 * (frac / 1024);
      return exp === 31 ? (frac ? NaN : sign * Infinity) : sign * 2 ** (exp - 15) * (1 + frac / 1024);
    }
    if (info === 26) { need(4); at += 4; return buf.readFloatBE(at - 4); }
    if (info === 27) { need(8); at += 8; return buf.readDoubleBE(at - 8); }
    throw new Error('CBOR: a value of a type this reader has no form for');
  }

  const value = item(0);
  if (at !== buf.length) throw new Error('CBOR: bytes after the value');
  return value;
}

module.exports = { encode, decode };
