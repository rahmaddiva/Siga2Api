import path from 'node:path'
import { existsSync } from 'node:fs'
import { spawn, type ChildProcess } from 'node:child_process'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

/**
 * Dev-only: `POST /api/snapshot` menjalankan `scripts/refresh.sh`, `GET` mengembalikan
 * status + ekor log. Tidak ada padanannya di build produksi — situs statis tidak punya
 * backend, jadi tombol di sidebar disembunyikan saat `import.meta.env.DEV` false.
 *
 * Bash yang dipakai harus bash POSIX (Git Bash), bukan `C:\Windows\System32\bash.exe`
 * (WSL) yang tidak punya `python` dan tidak bisa `cd` ke path Windows — itulah sebab
 * tombol refresh dulu diam saja di Windows.
 */
function bashExe(): string {
  const candidates = [
    process.env.SIGA_BASH,
    'C:\\Program Files\\Git\\bin\\bash.exe',
    'C:\\Program Files (x86)\\Git\\bin\\bash.exe',
    '/bin/bash',
  ]
  return candidates.find((p) => p && (p === '/bin/bash' || existsSync(p))) ?? 'bash'
}

function snapshotRunner(): Plugin {
  const cwd = import.meta.dirname
  let child: ChildProcess | null = null
  let log = ''
  let exit: number | null = null
  let startedAt: number | null = null

  return {
    name: 'siga-snapshot',
    configureServer(server) {
      server.middlewares.use('/api/snapshot', (req, res) => {
        const send = (code: number, body: unknown) => {
          res.statusCode = code
          res.setHeader('content-type', 'application/json')
          res.end(JSON.stringify(body))
        }

        if (req.method === 'POST') {
          if (child) return send(409, { running: true, log, exit, startedAt })

          let body = ''
          req.on('data', (c) => (body += c))
          req.on('end', () => {
            // Argumen opsional diteruskan ke refresh.sh (mis. `{"args":["--max","3"]}`).
            let args: string[] = []
            try {
              const parsed = JSON.parse(body || '{}') as { args?: unknown }
              if (Array.isArray(parsed.args)) {
                args = parsed.args.filter((a): a is string => typeof a === 'string' && /^[\w=,.-]+$/.test(a))
              }
            } catch {
              return send(400, { error: 'body harus JSON' })
            }

            log = ''
            exit = null
            startedAt = Date.now()
            const append = (d: Buffer | string) => {
              log = (log + d.toString()).slice(-20000)
            }
            const proc = spawn(bashExe(), ['scripts/refresh.sh', ...args], { cwd })
            child = proc
            proc.stdout?.on('data', append)
            proc.stderr?.on('data', append)
            proc.on('error', (e) => {
              append(`\nspawn gagal (${bashExe()}): ${e.message}\n`)
              exit = -1
              child = null
            })
            proc.on('close', (code) => {
              append(`\n[refresh selesai, exit ${code}]\n`)
              exit = code ?? -1
              child = null
            })
            send(202, { running: true, startedAt })
          })
          return
        }

        send(200, { running: Boolean(child), log, exit, startedAt })
      })
    },
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), snapshotRunner()],
  resolve: {
    alias: { '@': path.resolve(import.meta.dirname, './src') },
    // Satu instance React saja: kalau Radix memuat salinan kedua, hook-nya
    // membaca dispatcher null ("Cannot read properties of null (reading 'useMemo')").
    dedupe: ['react', 'react-dom'],
  },
  server: { port: 5173 },
  build: { outDir: 'dist', chunkSizeWarningLimit: 900 },
})
