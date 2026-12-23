// A minimal static file server: node scripts/serve-static.mjs <dir> <port> [--app]
// For the Storybook build, and with `--app` for the web app's, as the host serves it: an unknown
// path is the app's page, text files are gzipped, and the hashed files never change.
import { createReadStream, statSync } from 'node:fs'
import { createServer } from 'node:http'
import { extname, join, normalize, resolve, sep } from 'node:path'
import { createGzip } from 'node:zlib'

const args = process.argv.slice(2)
const app = args.includes('--app')
const [dir = 'storybook-static', port = '6007'] = args.filter((a) => a !== '--app')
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

createServer((request, response) => {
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
}).listen(Number(port), '127.0.0.1')
