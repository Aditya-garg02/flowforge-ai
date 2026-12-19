import { copyFile, mkdir } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const require = createRequire(import.meta.url)
const packageDirectory = dirname(require.resolve('swagger-ui-dist/package.json'))
const target = fileURLToPath(new URL('../public/swagger-ui/', import.meta.url))

await mkdir(target, { recursive: true })
for (const file of [
  'swagger-ui-bundle.js',
  'swagger-ui.css',
  'favicon-32x32.png',
  'LICENSE',
  'NOTICE',
  'swagger-ui-bundle.js.LICENSE.txt',
]) {
  await copyFile(join(packageDirectory, file), join(target, file))
}
