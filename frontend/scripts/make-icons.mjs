// Generates the PWA icons into public/: a navy square with a cream "M".
// Run with: node scripts/make-icons.mjs
// The M stays inside the central 60% of the canvas, so one design serves both
// the normal and the maskable icons.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { crc32, deflateSync } from 'node:zlib';

const NAVY = [0x0b, 0x0b, 0x45];
const CREAM = [0xff, 0xf4, 0xcf];

function distanceToSegment(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function chunk(type, data) {
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  const out = Buffer.alloc(body.length + 8);
  out.writeUInt32BE(data.length, 0);
  body.copy(out, 4);
  out.writeUInt32BE(crc32(body), body.length + 4);
  return out;
}

function renderPng(size) {
  const left = size * 0.2;
  const right = size * 0.8;
  const top = size * 0.25;
  const bottom = size * 0.75;
  const mid = (left + right) / 2;
  const valley = top + (bottom - top) * 0.6;
  const half = size * 0.045; // half the stroke width
  const strokes = [
    [left, bottom, left, top],
    [left, top, mid, valley],
    [mid, valley, right, top],
    [right, top, right, bottom],
  ];

  const raw = Buffer.alloc(size * (size * 3 + 1));
  let offset = 0;
  for (let y = 0; y < size; y += 1) {
    raw[offset++] = 0; // filter: none
    for (let x = 0; x < size; x += 1) {
      const onStroke = strokes.some(([ax, ay, bx, by]) => distanceToSegment(x + 0.5, y + 0.5, ax, ay, bx, by) <= half);
      const [r, g, b] = onStroke ? CREAM : NAVY;
      raw[offset++] = r;
      raw[offset++] = g;
      raw[offset++] = b;
    }
  }

  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header[8] = 8; // bit depth
  header[9] = 2; // colour type: RGB
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header),
    chunk('IDAT', deflateSync(raw)),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

const publicDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'public');
mkdirSync(publicDir, { recursive: true });
const files = {
  'pwa-192.png': 192,
  'pwa-512.png': 512,
  'pwa-maskable-512.png': 512,
  'apple-touch-icon.png': 180,
};
for (const [name, size] of Object.entries(files)) {
  writeFileSync(join(publicDir, name), renderPng(size));
  console.log(`wrote public/${name}`);
}
