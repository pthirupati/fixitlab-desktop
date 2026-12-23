// Builds the React pages into site/ (Vercel has no build command, so the output is committed).
// Uses the dependencies already installed in frontend/node_modules.
//
//     node site-src/build.mjs
import { createRequire } from 'node:module'
import { rmSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
import path from 'node:path'

const src = path.dirname(fileURLToPath(import.meta.url))
const root = path.dirname(src)
const site = path.join(root, 'site')
const frontendPkg = path.join(root, 'frontend', 'package.json')
const require = createRequire(frontendPkg)
const load = async (name) => {
  const mod = await import(pathToFileURL(require.resolve(name)).href)
  return mod.default?.default ?? mod.default ?? mod
}

process.chdir(root) // tailwind content paths are relative to the repo root
const { build } = await import(pathToFileURL(path.join(path.dirname(require.resolve('vite/package.json')), 'dist/node/index.js')).href)
const [react, tailwind, autoprefixer] = await Promise.all(['@vitejs/plugin-react', 'tailwindcss', 'autoprefixer'].map(load))

rmSync(path.join(site, 'assets'), { recursive: true, force: true })
await build({
  configFile: false,
  root: src,
  publicDir: path.join(src, 'public'),
  plugins: [
    {
      name: 'deps-from-frontend',
      enforce: 'pre',
      resolveId(id, importer) {
        if (/^(react|react-dom|framer-motion|lucide-react)(\/|$)/.test(id) && !importer?.includes('node_modules')) {
          return this.resolve(id, frontendPkg, { skipSelf: true })
        }
        return null
      },
    },
    react(),
  ],
  css: { postcss: { plugins: [tailwind(path.join(src, 'tailwind.config.js')), autoprefixer()] } },
  build: {
    outDir: site,
    emptyOutDir: false,
    cssCodeSplit: false,
    modulePreload: { polyfill: false },
    rollupOptions: {
      input: Object.fromEntries(['index', 'about', 'faq', 'contact'].map((n) => [n, path.join(src, `${n}.html`)])),
      // Stable names: the static pages (tools/build_site_pages.py) link /assets/site.css.
      output: { entryFileNames: 'assets/app.js', chunkFileNames: 'assets/[name].js', assetFileNames: (a) => (a.names?.[0]?.endsWith('.css') ? 'assets/site.css' : 'assets/[name][extname]') },
    },
  },
})
