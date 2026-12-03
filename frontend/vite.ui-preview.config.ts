import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [vue(), tailwindcss(), {
    name: 'workbench-preview-entry',
    configureServer(server) {
      server.middlewares.use((request, _response, next) => {
        if (request.url === '/' || request.url?.startsWith('/?')) request.url = `/ui-preview.html${request.url.slice(1)}`
        next()
      })
    },
  }],
  resolve: { alias: [{
    find: /^(\.\/|\.\.\/)auth$/,
    replacement: fileURLToPath(new URL('./src/ui-preview/auth.ts', import.meta.url)),
  }] },
  build: {
    outDir: 'dist/ui-preview',
    rollupOptions: {
      input: fileURLToPath(new URL('./ui-preview.html', import.meta.url)),
    },
  },
})
