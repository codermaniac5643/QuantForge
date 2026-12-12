// The QuantForge app: React with Astryx, built into dist/ and served by
// `quantforge serve` at /app/. `npm run ui:dev` proxies /api to a running
// `quantforge serve`; `npm run ui:preview` serves saved API answers instead
// (QF_FIXTURES names their folder) so the screens can be looked at offline.
import {readFileSync, existsSync} from 'node:fs';
import {join} from 'node:path';
import {defineConfig, type Plugin} from 'vite';

function savedAnswers(folder: string): Plugin {
  return {
    name: 'qf-saved-answers',
    configureServer(server) {
      server.middlewares.use('/api/', (req, res) => {
        const route = (req.url ?? '').split('?')[0].replace(/^\/+|\/+$/g, '').replace(/\//g, '_');
        const file = join(folder, `${route || 'index'}.json`);
        res.setHeader('Content-Type', 'application/json');
        if (req.method === 'GET' && existsSync(file)) {
          res.end(readFileSync(file));
        } else {
          res.statusCode = 404;
          res.end(JSON.stringify({detail: 'not in the saved answers'}));
        }
      });
    },
  };
}

const fixtures = process.env.QF_FIXTURES;

export default defineConfig({
  base: '/app/',
  esbuild: {jsx: 'automatic'},
  plugins: fixtures ? [savedAnswers(fixtures)] : [],
  server: {
    host: '127.0.0.1',
    port: 5199,
    strictPort: true,
    proxy: fixtures ? undefined : {'/api': 'http://127.0.0.1:8765', '/auth': 'http://127.0.0.1:8765'},
  },
  // Never inline files as data: URLs: the server's security policy only loads fonts and files from itself.
  build: {outDir: 'dist', emptyOutDir: true, assetsInlineLimit: 0},
});
