#!/usr/bin/env node
// Check the npm packages published from this repository (publish-capabilities.yml):
// @tricc/lang (tricc_oo/lang/), @tricc/test-data (tests/) and @tricc/capabilities-* (capabilities/<id>/).
//
//   node scripts/check-npm-packages.mjs                    every packed file is tracked by git;
//                                                          tricc_oo/lang/VERSION = its package.json version
//   node scripts/check-npm-packages.mjs --base origin/develop
//                                                          and: a package whose packed files changed since
//                                                          the merge base with <base> has a higher version
//   node scripts/check-npm-packages.mjs --base origin/develop --worktree
//                                                          the same on the working tree instead of HEAD: run
//                                                          after scripts/gen-capabilities.py and gen-lang.py, so
//                                                          a generated change counts before it is committed
//
// The packed files are what `npm pack --dry-run --json` lists, so the `files` list of each
// package.json decides what counts. No dependencies; needs git and npm.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const git = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] })

function packages() {
  const dirs = ['tricc_oo/lang', 'tests']
  for (const id of fs.readdirSync(path.join(root, 'capabilities')).sort()) {
    if (fs.existsSync(path.join(root, 'capabilities', id, 'package.json'))) dirs.push(`capabilities/${id}`)
  }
  return dirs.map((dir) => ({ dir, pkg: JSON.parse(fs.readFileSync(path.join(root, dir, 'package.json'), 'utf8')) }))
}

/** Repository paths of the files `npm pack` would put in the tarball. */
function packed(dir) {
  const out = execFileSync('npm', ['pack', '--dry-run', '--json', '--ignore-scripts'], {
    cwd: path.join(root, dir),
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  return JSON.parse(out)[0].files.map((f) => `${dir}/${f.path}`)
}

/** a > b for x.y.z versions (prerelease tags compare as text). */
function greater(a, b) {
  const pa = a.split(/[.-]/)
  const pb = b.split(/[.-]/)
  for (let i = 0; i < 3; i++) {
    if (Number(pa[i]) !== Number(pb[i])) return Number(pa[i]) > Number(pb[i])
  }
  return a > b
}

const argv = process.argv.slice(2)
const baseIndex = argv.indexOf('--base')
const base = baseIndex >= 0 ? argv[baseIndex + 1] : undefined
const worktree = argv.includes('--worktree')

const tracked = new Set(git('ls-files', '-z').split('\0'))
let changed = new Set()
let deleted = []
let baseRef
if (base) {
  baseRef = git('merge-base', base, 'HEAD').trim()
  const against = worktree ? [baseRef] : [baseRef, 'HEAD']
  changed = new Set(git('diff', '--name-only', '-z', ...against).split('\0').filter(Boolean))
  deleted = git('diff', '--name-only', '-z', '--diff-filter=D', ...against).split('\0').filter(Boolean)
}

const errors = []
for (const { dir, pkg } of packages()) {
  const files = packed(dir)
  for (const f of files) {
    if (!tracked.has(f)) errors.push(`${pkg.name}: packs ${f}, which git does not track`)
  }
  if (dir === 'tricc_oo/lang') {
    const version = fs.readFileSync(path.join(root, dir, 'VERSION'), 'utf8').trim()
    if (version !== pkg.version) errors.push(`${pkg.name}: VERSION ${version} != package.json ${pkg.version}`)
  }
  if (!base) continue
  // a deleted file counts when it sat under one of the `files` entries
  const roots = (pkg.files || []).map((entry) => `${dir}/${entry.replace(/\*.*$/, '')}`)
  const touched = files
    .filter((f) => changed.has(f))
    .concat(deleted.filter((f) => roots.some((r) => f.startsWith(r))))
  if (touched.length === 0) continue
  let before
  try {
    before = JSON.parse(git('show', `${baseRef}:${dir}/package.json`)).version
  } catch {
    console.log(`${pkg.name}@${pkg.version}: new package`)
    continue
  }
  if (!greater(pkg.version, before)) {
    errors.push(
      `${pkg.name}: ${touched.length} packed file(s) changed (${touched.slice(0, 3).join(', ')}${
        touched.length > 3 ? ', …' : ''
      }) but the version stays ${before}; bump package.json${dir === 'tricc_oo/lang' ? ', VERSION' : ''} and CHANGELOG.md`,
    )
  } else {
    console.log(`${pkg.name}: ${before} -> ${pkg.version}`)
  }
}

if (errors.length) {
  for (const e of errors) console.error(`error: ${e}`)
  process.exit(1)
}
console.log('npm packages: ok')
