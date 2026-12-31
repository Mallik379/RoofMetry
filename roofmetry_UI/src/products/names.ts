/** What customers can order, in the words of the UI. `drawing` is a roof from a file. */
export type Orderable = 'roof' | 'commercial' | 'gutter' | 'fascia' | 'siding' | 'drawing'

export const ORDERABLE: Record<Orderable, string> = {
  roof: 'Roof', gutter: 'Gutters', fascia: 'Fascia and soffit', siding: 'Siding',
  commercial: 'Commercial roof', drawing: 'Roof from a drawing or photo',
}

/** "Roof, gutters" */
export const productWords = (products: string[]) =>
  products
    .map((p) => ORDERABLE[p as Orderable] ?? p)
    .map((name, i) => (i === 0 ? name : name.toLowerCase()))
    .join(', ')
