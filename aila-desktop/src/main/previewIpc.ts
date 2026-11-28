/** 任务页「做出来的」：只认主窗口；界面只交第几个，真地址、真路径问 AI 服务要，再检查一遍才打开。 */
import type { IpcMain, WebContents } from 'electron'
import type { AgentRelay } from './agent'
import { kindOf, type ResolvedPreview } from '../shared/preview'
import { tm } from './lang'

export function registerPreviewIpc(
  ipc: Pick<IpcMain, 'handle'>,
  relay: Pick<AgentRelay, 'previews' | 'resolvePreview'>,
  fromMain: (event: { sender: WebContents }) => boolean,
  sidOk: (sid: unknown) => sid is string,
  open: (target: ResolvedPreview) => Promise<{ ok: boolean; error?: string }>,
  openPath: (path: string) => Promise<string>
): void {
  ipc.handle('agent:previews', (event, sid: unknown) => {
    if (!fromMain(event) || !sidOk(sid)) return { ok: false, error: tm('只有主窗口能用') }
    return relay.previews(sid)
  })
  ipc.handle('agent:open-preview', async (event, sid: unknown, kind: unknown, index: unknown) => {
    if (!fromMain(event) || !sidOk(sid)) return { ok: false, error: tm('只有主窗口能用') }
    if ((kind !== 'url' && kind !== 'file') || !Number.isSafeInteger(index) || (index as number) < 0 || (index as number) > 100) {
      return { ok: false, error: tm('打不开这个。') }
    }
    const found = await relay.resolvePreview(sid, kind, index as number)
    if (!found.ok || !found.data) return { ok: false, error: found.error ?? tm('打不开这个。') }
    const target = found.data
    if (target.kind === 'office') {
      // Office 文档用系统里的程序打开：只认这三种扩展名
      if (kindOf(target.path) !== 'office') return { ok: false, error: tm('打不开这个。') }
      const err = await openPath(target.path)
      return err ? { ok: false, error: err } : { ok: true }
    }
    return open(target)
  })
}
