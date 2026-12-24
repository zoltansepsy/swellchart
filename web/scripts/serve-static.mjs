// A minimal static file server: node scripts/serve-static.mjs <dir> <port> [--app] [--h2]
// For the Storybook build, and with `--app` for the web app's, as the host serves it: an unknown
// path is the app's page, text files are gzipped, and the hashed files never change. `--h2` speaks
// HTTP/2 over TLS, as the host does, with a certificate made for this run (needs `openssl`); over
// HTTP/1.1 many small files wait for one of six connections, which no visitor's browser does.
import { execFileSync } from 'node:child_process'
import { createReadStream, mkdtempSync, readFileSync, rmSync, statSync } from 'node:fs'
import { createServer } from 'node:http'
import { createSecureServer } from 'node:http2'
import { tmpdir } from 'node:os'
import { extname, join, normalize, resolve, sep } from 'node:path'
import { createGzip } from 'node:zlib'

const args = process.argv.slice(2)
const app = args.includes('--app')
const h2 = args.includes('--h2')
const [dir = 'storybook-static', port = '6007'] = args.filter((a) => !a.startsWith('--'))
const root = resolve(dir)
const types = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript',
  '.mjs': 'text/javascript',
  '.css': 'text/css',
  '.json': 'application/json',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ico': 'image/x-icon',
  '.map': 'application/json',
  '.webmanifest': 'application/manifest+json',
}
const compressible = /^(text\/|application\/(json|manifest\+json)|image\/svg)/

function certificate() {
  const folder = mkdtempSync(join(tmpdir(), 'serve-static-'))
  try {
    const [key, cert] = [join(folder, 'key.pem'), join(folder, 'cert.pem')]
    execFileSync(
      'openssl',
      // prettier-ignore
      ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=127.0.0.1',
        '-keyout', key, '-out', cert],
      { stdio: 'ignore' },
    )
    return { key: readFileSync(key), cert: readFileSync(cert) }
  } finally {
    rmSync(folder, { recursive: true, force: true })
  }
}

function handle(request, response) {
  const { pathname } = new URL(request.url ?? '/', 'http://localhost')
  let file = resolve(join(root, normalize(decodeURIComponent(pathname))))
  if (file !== root && !file.startsWith(root + sep)) {
    response.writeHead(403).end('Forbidden')
    return
  }
  try {
    if (statSync(file).isDirectory()) file = join(file, 'index.html')
    statSync(file)
  } catch {
    if (!app || pathname.startsWith('/assets/')) {
      response.writeHead(404).end('Not found')
      return
    }
    file = join(root, 'index.html')
  }
  const type = types[extname(file)] ?? 'application/octet-stream'
  const headers = { 'Content-Type': type }
  if (app && pathname.startsWith('/assets/')) {
    headers['Cache-Control'] = 'public, max-age=31536000, immutable'
  }
  const gzip = app && compressible.test(type) && /\bgzip\b/.test(request.headers['accept-encoding'])
  if (gzip) headers['Content-Encoding'] = 'gzip'
  response.writeHead(200, headers)
  if (gzip) createReadStream(file).pipe(createGzip()).pipe(response)
  else createReadStream(file).pipe(response)
}

const server = h2 ? createSecureServer(certificate(), handle) : createServer(handle)
server.listen(Number(port), '127.0.0.1')
