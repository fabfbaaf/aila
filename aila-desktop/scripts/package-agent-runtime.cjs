// 把 Codex ACP 和 npm 放在 asar 外，再只用自带的 Electron 检查两者。
// 顺便看该带的大件都在：extraResources 的来源不在时 electron-builder 不报错，直接跳过，
// 打出来的包就少了 AI 服务或语音模型（装好不能说话）；Live2D 没装就没有默认形象日和。
const { execFileSync } = require('node:child_process')
const { cpSync, existsSync, readdirSync, readFileSync, statSync } = require('node:fs')
const { join } = require('node:path')
const { dependencies } = require('../packaging/agent-runtime/package.json')

/** 文件在、不是空的 */
function filled(path) {
  return existsSync(path) && statSync(path).size > 0
}

function checkBundled(resources) {
  const missing = []
  if (!filled(join(resources, 'aila-ai', 'aila-ai.exe'))) missing.push('AI 服务（先跑 aila-ai/scripts/build_service.py）')
  const melo = join(resources, 'models', 'vits-melo-tts-zh_en')
  if (!existsSync(melo) || !readdirSync(melo).some((f) => f.endsWith('.onnx') && filled(join(melo, f)))) {
    missing.push('语音合成模型 MeloTTS（先在 aila-ai 里跑 .venv/Scripts/python -m app --download-models tts）')
  }
  const hiyori = join(__dirname, '..', 'out', 'renderer', 'live2d', 'hiyori', 'Hiyori.model3.json')
  if (!filled(hiyori)) missing.push('Live2D 运行库和日和（先跑 npm run setup:live2d -- --accept-license）')
  if (missing.length) throw new Error(`安装包缺东西：${missing.join('；')}`)
}

module.exports = ({ appOutDir, packager }) => {
  const resources = join(appOutDir, 'resources')
  checkBundled(resources)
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
  console.log(`安装包自检通过：Codex ACP ${version}、npm ${npmVersion}，AI 服务、MeloTTS、Live2D 日和都在`)
}
