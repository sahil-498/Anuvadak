import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'
export default defineConfig({
  plugins: [react()],
  base: '/static/web/react/',
  build: {
    outDir: resolve(import.meta.dirname, '../static/web/react'),
    emptyOutDir: false,
    cssCodeSplit: false,
    rollupOptions: { input: resolve(import.meta.dirname, 'src/main.tsx'), output: { entryFileNames: 'portal.js', assetFileNames: 'portal.[ext]', inlineDynamicImports: true } },
  },
})
