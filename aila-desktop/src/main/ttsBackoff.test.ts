import { describe, expect, it } from 'vitest'
import { PAUSE_MS, TtsBackoff } from './ttsBackoff'

describe('语音合成用不了时先停一会儿', () => {
  it('服务说用不了：一分钟内不再去要，过了再试；成功了马上恢复', () => {
    let now = 1_000
    const b = new TtsBackoff(() => now)
    expect(b.paused()).toBe(false)
    b.unavailable()
    expect(b.paused()).toBe(true)
    now += PAUSE_MS - 1
    expect(b.paused()).toBe(true)
    now += 2
    expect(b.paused()).toBe(false)
    b.unavailable()
    b.ok()
    expect(b.paused()).toBe(false)
  })
})
