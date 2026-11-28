// 把 Codex ACP 和 npm 放在 asar 外，再只用自带的 Electron 检查两者。
const { execFileSync } = require('node:child_process')
const { cpSync, readdirSync, readFileSync } = require('node:fs')
const { join } = require('node:path')
const { dependencies } = require('../packaging/agent-runtime/package.json')

module.exports = ({ appOutDir, packager }) => {
  const resources = join(appOutDir, 'resources')
  // electron-builder 默认过滤嵌套的 node_modules。npm 自带的依赖必须一起复制。
  const source = join(__dirname, '..', 'packaging', 'agent-runtime', 'node_modules')
  for (const name of readdirSync(source)) {
    if (name.startsWith('.')) continue
    const target = name === 'npm' ? join(resources, 'npm') : join(resources, 'acp', 'node_modules', name)
    cpSync(join(source, name), target, { recursive: true })
  }

  const node = join(appOutDir, `${packager.appInfo.productFilename}.exe`)
  const npm = join(resources, 'npm', 'bin', 'npm-cli.js')
  const acp = join(resources, 'acp', 'node_modules', '@agentclientprotocol', 'codex-acp')
  const version = JSON.parse(readFileSync(join(acp, 'package.json'), 'utf8')).version
  if (version !== dependencies['@agentclientprotocol/codex-acp']) {
    throw new Error(`内置 Codex 适配器版本不对：${version}`)
  }

  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
    !['PATH', 'NODE_PATH', 'NODE_OPTIONS'].includes(key.toUpperCase())))
  env.Path = join(process.env.SystemRoot ?? 'C:\\Windows', 'System32')
  env.ELECTRON_RUN_AS_NODE = '1'
  const options = { env, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true, timeout: 20_000 }
  const npmVersion = execFileSync(node, [npm, '--version'], options).trim()
  if (npmVersion !== dependencies.npm) throw new Error(`内置 npm 版本不对：${npmVersion}`)
  execFileSync(node, ['--check', join(acp, 'dist', 'index.js')], options)
  console.log(`安装包自检通过：Codex ACP ${version}、npm ${npmVersion}`)
}
