import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      output: {
        // Charts and the markdown pipeline are heavy and only used on two
        // pages each — splitting them keeps the initial payload small.
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          charts: ['recharts'],
          markdown: ['react-markdown', 'remark-gfm'],
          motion: ['framer-motion'],
        },
      },
    },
  },
  server: {
    // Bind IPv4 explicitly. Vite's default ("localhost") resolves to ::1 only
    // on Windows, so http://127.0.0.1:5173 is refused while localhost works —
    // a confusing split. Binding here keeps both reachable without exposing
    // the dev server on the LAN.
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      // Everything under /api goes to FastAPI. `configure` disables buffering so
      // server-sent events (agent progress, chat streaming) arrive immediately.
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('proxyRes', (proxyRes) => {
            if (proxyRes.headers['content-type']?.includes('text/event-stream')) {
              proxyRes.headers['cache-control'] = 'no-cache, no-transform'
            }
          })
        },
      },
    },
  },
})
