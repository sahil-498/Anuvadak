import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'
export default defineConfig({plugins:[react()],base:'/static/web/marketing/',build:{outDir:resolve(import.meta.dirname,'../static/web/marketing'),emptyOutDir:false,cssCodeSplit:false,rollupOptions:{input:resolve(import.meta.dirname,'src/marketing/main.tsx'),output:{entryFileNames:'marketing.js',assetFileNames:'marketing.[ext]',inlineDynamicImports:true}}}})
