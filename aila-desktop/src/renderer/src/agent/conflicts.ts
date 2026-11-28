/** 冲突预警怎么念出来（纯函数，可以单测）：任务列表上一个小标签，右边栏「分支」里一行行说明 */
import type { ConflictWarning } from '../../../shared/conflicts'
import { t } from '../i18n'

function files(w: ConflictWarning): string {
  const shown = w.files.join('、')
  return w.count > w.files.length ? t('{files} 等 {n} 个文件', { files: shown, n: w.count }) : shown
}

export function conflictLine(w: ConflictWarning): string {
  if (w.kind === 'yours') return t('你的代码里 {files} 在开分支以后变了：现在合并会被拦下', { files: files(w) })
  return t('和「{title}」都改了 {files}：先合并的那个会让另一个合不进来', { title: w.title || w.with || '', files: files(w) })
}

/** 列表上的小标签鼠标停上去看到的 */
export function conflictTip(list: ConflictWarning[]): string {
  return list.map(conflictLine).join('\n')
}
