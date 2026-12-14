import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

import { readFileSync, existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const portFile = join(homedir(), '.gemvis', 'server-port')
const port = Number(process.env.BACKEND_PORT || (existsSync(portFile) && readFileSync(portFile, 'utf8')) || 8000)

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': `http://127.0.0.1:${port}`,
    },
  },
})
