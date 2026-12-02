/**
 * 语音合成暂时用不了（AI 服务返回 503：语音模型没下载、没装好）时，先别每句都去要。
 *
 * 不然一段话十几句，每句都发一次注定失败的请求、记一条错误日志。停一会儿（PAUSE_MS）期间直接当「这句不念」，
 * 文字照常显示；过了这段时间再试一次——你可能刚在设置里把语音模型下好了。
 */
export const PAUSE_MS = 60_000

export class TtsBackoff {
  private until = 0

  constructor(private now: () => number = Date.now) {}

  /** 现在要不要跳过合成 */
  paused(): boolean {
    return this.now() < this.until
  }

  /** 服务说合成用不了：停一会儿 */
  unavailable(): void {
    this.until = this.now() + PAUSE_MS
  }

  /** 合成成功了：马上恢复 */
  ok(): void {
    this.until = 0
  }
}
