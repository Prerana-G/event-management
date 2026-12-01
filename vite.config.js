import { defineConfig } from 'vite';
import { isIP } from 'node:net';

const host = process.env.HOST || '127.0.0.1';
const proxyHost = host === '0.0.0.0' ? '127.0.0.1' : host === '::' ? '::1' : host;
const authority = isIP(proxyHost) === 6 ? `[${proxyHost}]` : proxyHost;
const apiOrigin = process.env.API_ORIGIN || `http://${authority}:${process.env.PORT || 3001}`;

export default defineConfig({
  esbuild: { jsx: 'automatic' },
  server: {
    host,
    port: 5173,
    proxy: { '/api': apiOrigin },
  },
});
