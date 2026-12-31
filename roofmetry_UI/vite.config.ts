import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { passOn } from './proxy.ts'
import { PRODUCT_NAME } from './src/product.ts'

// The browser talks only to this address; /api and the request pages /r/… are passed on to
// the backend.
const target = process.env.API_URL ?? 'http://127.0.0.1:8000'
const proxy = { '/api': passOn(target), '/r/': passOn(target) }

export default defineConfig({
  plugins: [
    react(),
    {
      name: 'product-name',
      transformIndexHtml: (html) => html.replaceAll('%PRODUCT_NAME%', PRODUCT_NAME),
    },
  ],
  server: { port: 5173, proxy },
  preview: { port: 4173, proxy },
  test: { isolate: false, include: ['src/**/*.test.{ts,tsx}'] },
})
