/** 检查首次清单的逐项完成和持久收起条件。 */
import { describe, expect, it } from 'vitest'
import { onboardingState } from './onboarding'

describe('开始清单', () => {
  it('按实际配置逐项打勾，全部完成时隐藏', () => {
    expect(onboardingState(false, 0, 0, false).done).toEqual({ model: false, project: false, task: false })
    expect(onboardingState(true, 0, 0, false).done).toEqual({ model: true, project: false, task: false })
    expect(onboardingState(true, 1, 0, false).done).toEqual({ model: true, project: true, task: false })
    expect(onboardingState(true, 1, 1, false)).toMatchObject({ show: false, complete: true })
  })

  it('收起后保持隐藏，重播清除收起记录后只在有未完成项时显示', () => {
    expect(onboardingState(false, 1, 0, true).show).toBe(false)
    expect(onboardingState(false, 1, 0, false).show).toBe(true)
    expect(onboardingState(true, 1, 1, false).show).toBe(false)
  })
})
