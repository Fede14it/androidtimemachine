import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': new URL('./src', import.meta.url).pathname } },
  build: { rolldownOptions: { input: ['index.html', 'api-docs.html'] } },
  server: {
    proxy: { '/api': { target: process.env.ATM_API ?? 'http://localhost:8000', ws: true } },
  },
})
