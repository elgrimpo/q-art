// Exercise Next's client/server boundary with the actual signing module.
import { mkdtempSync, mkdirSync, copyFileSync, writeFileSync, rmSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { resolve } from 'node:path'

const dir = mkdtempSync('.signing-test-')
try {
  mkdirSync(dir + '/app')
  writeFileSync(dir + '/next.config.mjs', 'export default {}')
  copyFileSync('src/_utils/tokenSigning.js', dir + '/app/tokenSigning.js')
  writeFileSync(dir + '/app/layout.js', 'export default function Layout({children}) {return <html><body>{children}</body></html>}')
  writeFileSync(dir + '/app/page.js', `
    'use client'
    import { getServiceToken } from './tokenSigning'
    export default function Page() { return <button onClick={getServiceToken}>Test</button> }
  `)
  const run = spawnSync(process.execPath, [resolve('node_modules/next/dist/bin/next'), 'build'], {
    cwd: dir, encoding: 'utf8', env: { ...process.env, NEXT_TELEMETRY_DISABLED: '1' },
  })
  const output = run.stdout + run.stderr
  if (run.status !== 1 || !output.includes('server-only') || !output.includes('tokenSigning.js')) {
    throw new Error('Expected Next to reject a client import of tokenSigning.js.\n' + output)
  }
  console.log('Client import of tokenSigning.js rejected by Next')
} finally {
  rmSync(dir, { recursive: true, force: true })
}
