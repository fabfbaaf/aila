/**
 * 下载语音模型：用 AI 服务同一个程序跑 --download-models（安装包里是 aila-ai.exe，开发时是 python -m app），
 * 环境变量也一样，所以模型正好下到服务读的 AILA_MODELS_DIR。按行解析进度推给主窗口，下完重启 AI 服务加载模型。
 *
 * 为什么不让 AI 服务自己下：下载要好几分钟，期间服务照常用；下完正好借重启把语音引擎重新加载一遍。
 * 导入别处下好的模型（--import-models 路径，路径是主进程弹窗选的）也走这里：进度行同一个格式，装完一样要重启。
 * 同一时间只跑一个下载或导入；关掉艾拉时一起结束。
 */
import { spawn, type ChildProcess } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { StringDecoder } from 'node:string_decoder'
import { applyDownloadLine, IDLE_DOWNLOAD, type ModelDownloadState } from '../shared/models'
import type { ServiceCommand } from './service'
import { tm } from './lang'

export interface ModelDownloaderDeps {
  command: () => ServiceCommand | null
  changed: (state: ModelDownloadState) => void
  /** 下完以后重启 AI 服务 */
  restart: () => Promise<unknown>
}

export class ModelDownloader {
  private state: ModelDownloadState = IDLE_DOWNLOAD
  private child: ChildProcess | null = null

  constructor(private readonly deps: ModelDownloaderDeps) {}

  status(): ModelDownloadState {
    return this.state
  }

  /** importFrom：导入这个路径（压缩包、文件夹或 .onnx）；不给就是下载 */
  start(importFrom?: string): { ok: boolean; error?: string } {
    if (this.child) return importFrom ? { ok: false, error: tm('还有一个下载或导入没做完，等它做完再导入') } : { ok: true }
    const command = this.deps.command()
    if (!command) return { ok: false, error: tm('找不到 AI 服务，没法下载') }
    mkdirSync(command.cwd, { recursive: true })
    const extra = importFrom ? ['--import-models', importFrom] : ['--download-models']
    const child = spawn(command.executable, [...command.args, ...extra], {
      cwd: command.cwd,
      env: { ...process.env, ...command.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe']
    })
    this.child = child
    this.set({ ...IDLE_DOWNLOAD, running: true, importing: !!importFrom })
    for (const stream of [child.stdout, child.stderr]) {
      const decoder = new StringDecoder('utf8') // 汉字可能跨数据块
      let rest = ''
      stream?.on('data', (chunk: Buffer) => {
        const lines = (rest + decoder.write(chunk)).split(/\r?\n/)
        rest = lines.pop() ?? ''
        let next = this.state
        for (const line of lines) next = applyDownloadLine(next, line)
        if (next !== this.state) this.set(next)
      })
    }
    child.once('error', (e) => this.finish(e.message))
    child.once('exit', (code) => this.finish(code === 0 ? null : this.state.error ?? `${importFrom ? '导入' : '下载'}程序退出了（${code}）`))
    return { ok: true }
  }

  stop(): void {
    this.child?.kill()
  }

  private async finish(error: string | null): Promise<void> {
    if (!this.child) return
    this.child = null
    if (error) {
      this.set({ ...this.state, running: false, error })
      return
    }
    this.set({ ...this.state, finished: true, running: true })
    await this.deps.restart().catch(() => undefined)
    this.set({ ...this.state, running: false })
  }

  private set(state: ModelDownloadState): void {
    this.state = state
    this.deps.changed(state)
  }
}
