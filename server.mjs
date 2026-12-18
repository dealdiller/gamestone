import { readFile } from 'node:fs/promises';
import { createServer } from 'node:http';

const environment = process.env.APP_ENV ?? 'local';
const port = Number(process.env.PORT ?? 3000);
const address = process.env.BIND_ADDRESS ?? '127.0.0.1';
const page = new URL('./index.html', import.meta.url);

if (!['local', 'staging', 'production'].includes(environment)) {
  throw new Error('APP_ENV must be local, staging or production');
}
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error('Invalid PORT');
}

const server = createServer(async (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405, { Allow: 'GET, HEAD' }).end();
    return;
  }

  const path = req.url.split('?')[0];
  if (path === '/healthz') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ status: 'ok', environment }));
  } else if (path === '/') {
    try {
      const html = await readFile(page);
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(html);
    } catch (error) {
      console.error(error);
      res.writeHead(500).end();
    }
  } else {
    res.writeHead(404).end();
  }
});

server.listen(port, address, () => console.log(`Gamestone (${environment}) http://${address}:${port}`));
process.once('SIGTERM', () => server.close());
