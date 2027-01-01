import {defineConfig} from 'vite';

// `npm run dev` forwards API calls to a running `python -m poi_node.dashboard_http`.
export default defineConfig({
  server: {proxy: {'/api': {target: 'http://127.0.0.1:8773', changeOrigin: true}}},
});
