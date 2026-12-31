/** Small test files, made in memory. */
import { crc32, deflateSync } from 'node:zlib'

export type Rgb = [number, number, number]

/** A PNG whose colours come from a function of the pixel. */
export function png(width: number, height: number, color: (x: number, y: number) => Rgb): Buffer {
  const rows = Buffer.alloc((width * 3 + 1) * height)
  let at = 0
  for (let y = 0; y < height; y++) {
    rows[at++] = 0
    for (let x = 0; x < width; x++) for (const part of color(x, y)) rows[at++] = part
  }
  const chunk = (type: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(type, 'latin1'), data])
    const out = Buffer.alloc(body.length + 8)
    out.writeUInt32BE(data.length, 0)
    body.copy(out, 4)
    out.writeUInt32BE(crc32(body), body.length + 4)
    return out
  }
  const head = Buffer.alloc(13)
  head.writeUInt32BE(width, 0)
  head.writeUInt32BE(height, 4)
  head.set([8, 2, 0, 0, 0], 8)
  return Buffer.concat([
    Buffer.from('\x89PNG\r\n\x1a\n', 'latin1'),
    chunk('IHDR', head),
    chunk('IDAT', deflateSync(rows, { level: 1 })),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

/** A PDF with one empty page per given size, in points. */
export function pdf(sizes: [number, number][]): Buffer {
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    `<< /Type /Pages /Count ${sizes.length} /Kids [${sizes.map((_, i) => `${i + 3} 0 R`).join(' ')}] >>`,
    ...sizes.map(([w, h]) => `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${w} ${h}] >>`),
  ]
  let text = '%PDF-1.4\n'
  const places = objects.map((body, i) => {
    const place = text.length
    text += `${i + 1} 0 obj\n${body}\nendobj\n`
    return place
  })
  const start = text.length
  text += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`
  text += places.map((p) => `${String(p).padStart(10, '0')} 00000 n \n`).join('')
  text += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`
  return Buffer.from(text, 'latin1')
}

/** A roof plan with real lines and words: a hip roof of 12 × 8 m at 1/8" = 1'-0", with 6/12
 * written in two of its four faces, and a title block. Its area at 6/12 is 107.33 m². */
export function planPdf({ scale = 'SCALE: 1/8" = 1\'-0"', printed = 1 } = {}): Buffer {
  const m = 72 / 0.0254 / 96
  const at = (x: number, y: number): [number, number] => [300 + x * m, 560 - y * m]
  const roof: Record<string, [number, number]> = {
    a: at(0, 0), b: at(12, 0), c: at(12, 8), d: at(0, 8), r1: at(4, 4), r2: at(8, 4),
  }
  const lines = ['ab', 'bc', 'cd', 'da'].map((k) => [roof[k[0]!]!, roof[k[1]!]!])
  lines.push([roof.a!, roof.r1!], [roof.d!, roof.r1!], [roof.b!, roof.r2!], [roof.c!, roof.r2!], [roof.r1!, roof.r2!])
  lines.push([at(0, 9), at(12, 9)], [at(-1, 0), at(-1, 8)]) // the measured lengths
  lines.push([[1000, 20], [1200, 20]], [[1200, 20], [1200, 110]], [[1200, 110], [1000, 110]], [[1000, 110], [1000, 20]])
  const words: [string, [number, number]][] = [
    ['6/12', at(5.7, 2)], ['6/12', at(5.7, 6)], ['39\'-4"', at(5.6, 9.4)], ['26\'-3"', at(-2.2, 4)], [scale, [1010, 34]],
  ]
  const text = [
    `${printed} 0 0 ${printed} 0 0 cm`,
    ...lines.map(([p, q]) => `${p![0].toFixed(2)} ${p![1].toFixed(2)} m ${q![0].toFixed(2)} ${q![1].toFixed(2)} l S`),
    ...words.map(([w, [x, y]]) => `BT /F1 9 Tf ${x.toFixed(2)} ${y.toFixed(2)} Td (${w}) Tj ET`),
  ].join('\n')
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1224 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${text.length} >>\nstream\n${text}\nendstream`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
  ]
  let out = '%PDF-1.4\n'
  const places = objects.map((body, i) => {
    const place = out.length
    out += `${i + 1} 0 obj\n${body}\nendobj\n`
    return place
  })
  const start = out.length
  out += `xref\n0 6\n0000000000 65535 f \n${places.map((p) => `${String(p).padStart(10, '0')} 00000 n \n`).join('')}`
  out += `trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`
  return Buffer.from(out, 'latin1')
}

/** The same roof as a DXF file in metres. */
export function planDxf(): Buffer {
  const p: Record<string, [number, number]> = { a: [0, 0], b: [12, 0], c: [12, -8], d: [0, -8], r: [4, -4], s: [8, -4] }
  const line = (k: string) => {
    const [[x, y], [u, v]] = [p[k[0]!]!, p[k[1]!]!]
    return ['0', 'LINE', '8', '0', '10', x, '20', y, '30', 0, '11', u, '21', v, '31', 0]
  }
  const tags = [
    '0', 'SECTION', '2', 'HEADER', '9', '$ACADVER', '1', 'AC1009', '9', '$INSUNITS', '70', 6, '0', 'ENDSEC',
    '0', 'SECTION', '2', 'ENTITIES', ...['ab', 'bc', 'cd', 'da', 'ar', 'dr', 'bs', 'cs', 'rs'].flatMap(line),
    '0', 'ENDSEC', '0', 'EOF',
  ]
  return Buffer.from(tags.join('\n') + '\n')
}
