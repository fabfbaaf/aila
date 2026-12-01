// 装 Live2D 运行库（Cubism Core for Web）和她默认的 Live2D 形象「日和」：npm run setup:live2d -- --accept-license
//
// 为什么不放进仓库：Cubism Core 是 Live2D 公司的专有软件，示例模型「日和」是 Live2D 公司的免费素材，
// 都要同意它们的许可才能用、随应用分发，不能放进开源仓库。这个脚本先把许可的地址给你看，
// 你加上 --accept-license（表示你读过并同意）才下载。
// 下载到 src/renderer/public/live2d/（不进 Git）；npm run dist 打安装包时一起带上（发布用的 CI 也跑这一步）。
//
// - 运行库：Live2D 官网的地址（他们会更新版本，所以不固定哈希，只看内容像不像运行库）
// - 日和：Live2D 官方仓库 CubismWebSamples 里固定的那一版，每个文件都校验 sha256，对不上就不装
import { spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const URL_CORE = 'https://cubism.live2d.com/sdk-web/cubismcore/live2dcubismcore.min.js'
const LICENSE = 'https://www.live2d.com/eula/live2d-proprietary-software-license-agreement_en.html'
const PUBLICATION = 'https://www.live2d.com/en/sdk/license/'
const SAMPLE_LICENSE = 'https://www.live2d.com/eula/live2d-free-material-license-agreement_en.html'
const SAMPLE_TERMS = 'https://www.live2d.com/en/learn/sample/model-terms/'
// Live2D/CubismWebSamples 里日和最后一次修改的提交（2021-12-09）
const HIYORI_BASE = 'https://raw.githubusercontent.com/Live2D/CubismWebSamples/b032ce27e111a228138b9363be408ff24bc7eaa6/Samples/Resources/Hiyori/'
const HIYORI = [
  ['Hiyori.model3.json', '973cb3392f7b01f5f73e9d3fedc495a81a0f3ee8014e5df72ef943311c56ee12'],
  ['Hiyori.moc3', '0323f5f377b9afef54318be09e9b4eea2a8cb266190ff9d2f843f95ecb77716c'],
  ['Hiyori.physics3.json', 'c7a6d641893519c0bbc615545887f03f6c5b8031b4096873740b618370452fc1'],
  ['Hiyori.pose3.json', 'ff1cc242790f196c87a7379dc1340b608723db60af1b2825e00da8f351ffc1bf'],
  ['Hiyori.cdi3.json', '0fc3fc76b7a68136056c8832c930c8af9f93899f359eded7349b481ea2342d03'],
  ['Hiyori.userdata3.json', '75fe50a89ea695b46c98dce8991c2f3d67e3d7a479786e6310460289b552d29b'],
  ['Hiyori.2048/texture_00.png', '560aea0d910dc04950d669640b2ef17c0d817969e9909f477f166bb5cbd8ffbe'],
  ['Hiyori.2048/texture_01.png', '87fe9ab7db81ab3025e0407229e449233581e00fa92c8e911923bc6c7d98ce84'],
  ['motions/Hiyori_m01.motion3.json', 'c4f0d982c685b81c1af0ced96c8f6bd5118b8a3fa972c3a12a46652b8d78461d'],
  ['motions/Hiyori_m02.motion3.json', '858c582874a0c4badfec38d4caf19e232fea5ba714f5a2ac6a282c617910c154'],
  ['motions/Hiyori_m03.motion3.json', 'de33a8ce78226a5ff80cfa941fb5a4c50b6c1c4b346031ed44b384f772b62cf9'],
  ['motions/Hiyori_m04.motion3.json', '54ddb94d0494772e10355429c547bb7e29601f38d663087804b0c793b29cc51f'],
  ['motions/Hiyori_m05.motion3.json', '7f71061c9207ac1da6e06098ede9318307a7e75715a3ef97c82646acd9ee8620'],
  ['motions/Hiyori_m06.motion3.json', '55c007646febe4cb76d20cbb0623086986dbb55c7ef82212693a5e26636a32ef'],
  ['motions/Hiyori_m07.motion3.json', '3f06cb70f5654eed3389978885e4dff151b6cf9e8d59248680addcd267ff793a'],
  ['motions/Hiyori_m08.motion3.json', '66022fff5cff3c30b7fc1295bf92e4975e3ab9980d5cb296b5e24a2a8acc6daf'],
  ['motions/Hiyori_m09.motion3.json', '9edbd6a88e977221fa90625b5f94c9fd27212e1183288105584be8272543ade7'],
  ['motions/Hiyori_m10.motion3.json', 'ba0ba6764a80459432ffd48d6bd5ba261fd25f196208ade3016be74efb9d3dfc']
]
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const outDir = join(root, 'src', 'renderer', 'public', 'live2d')

console.log(`Live2D 运行库（Cubism Core for Web）是 Live2D 公司的专有软件，用之前要同意它的许可协议：
  ${LICENSE}
用在商业产品里（年收入超过一定规模）还要和 Live2D 签出版许可：
  ${PUBLICATION}
默认形象「日和」是 Live2D 公司的免费素材（个人和小规模企业可以用，中大型企业只能内部试用；不许改动她的设计）：
  ${SAMPLE_LICENSE}
  ${SAMPLE_TERMS}
`)

if (!process.argv.includes('--accept-license')) {
  console.log('读过并同意的话，运行：npm run setup:live2d -- --accept-license')
  process.exit(1)
}

// Node 自带的 fetch 不看 HTTPS_PROXY：连不上时（比如要走代理）改用系统的 curl，它认代理的环境变量
async function get(url) {
  try {
    const res = await fetch(url)
    if (!res.ok) throw new Error(`下载失败（HTTP ${res.status}）：${url}`)
    return Buffer.from(await res.arrayBuffer())
  } catch (err) {
    const r = spawnSync('curl', ['-fsSL', '--max-time', '120', url], { maxBuffer: 64 * 1024 * 1024 })
    if (r.status === 0 && r.stdout?.length) return r.stdout
    throw new Error(`下载失败：${url}（${err instanceof Error ? err.message : err}）`)
  }
}
const sha256 = (data) => createHash('sha256').update(data).digest('hex')

try {
  const core = await get(URL_CORE)
  if (!core.toString('utf8', 0, 4000).includes('Live2DCubismCore')) throw new Error('下载下来的不像是 Cubism Core，没保存。')
  // 日和：先全部下载、校验完再写，免得装了一半
  const files = []
  for (const [name, hash] of HIYORI) {
    const data = await get(HIYORI_BASE + name)
    if (sha256(data) !== hash) throw new Error(`日和的 ${name} 和固定的版本对不上（sha256 不同），没装。`)
    files.push([name, data])
  }
  mkdirSync(outDir, { recursive: true })
  writeFileSync(join(outDir, 'live2dcubismcore.min.js'), core)
  for (const [name, data] of files) {
    const out = join(outDir, 'hiyori', name)
    mkdirSync(dirname(out), { recursive: true })
    writeFileSync(out, data)
  }
  writeFileSync(join(outDir, 'NOTICE.txt'), `艾拉安装包里带的 Live2D 文件

- Live2D Cubism Core（live2dcubismcore.min.js）：Live2D Inc. 的专有软件
  许可：${LICENSE}
- 示例模型「桃濑日和」（hiyori/）：Live2D 原创角色，插画、模型 © Live2D Inc.，按 Live2D 免费素材许可和示例数据使用条件使用，设计没有任何改动
  许可：${SAMPLE_LICENSE}
  使用条件：https://www.live2d.com/en/learn/sample/model-terms/
  来源：https://github.com/Live2D/CubismWebSamples（提交 b032ce2）

This content uses sample data owned and copyrighted by Live2D Inc. The sample data are utilized in accordance with terms and conditions set by Live2D Inc. This content itself is created at the author’s sole discretion.

这些文件不属于艾拉的开源代码，不按艾拉的开源许可分发。
`, 'utf8')
  const kb = (n) => (n / 1024).toFixed(0)
  console.log(`装好了：运行库 ${kb(core.length)}KB（sha256 ${sha256(core).slice(0, 16)}…），日和 ${files.length} 个文件 ${kb(files.reduce((n, [, d]) => n + d.length, 0))}KB，都在 ${outDir}`)
  console.log('没选过形象时她就是日和；在设置 →「形象」里能换回艾拉的原创形象，或者选别的 Live2D 模型（.model3.json）。')
} catch (err) {
  console.error(err instanceof Error ? err.message : err)
  process.exit(1)
}
