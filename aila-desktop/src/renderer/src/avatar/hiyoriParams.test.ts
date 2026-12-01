/** 用独立于 Live2D 运行库的数据检查日和的标签和口型。 */
import { describe, expect, it } from 'vitest'
import { Behavior } from '../behavior/Behavior'
import { hiyoriMotion, hiyoriParams } from './hiyoriParams'
import { STANDARD_IDS } from './live2dParams'
import { closedMouth, emptyExpressions, type Expressions } from './types'

function frame(expr: Partial<Expressions> = {}, behavior = new Behavior()) {
  return hiyoriParams(behavior.pose, { ...emptyExpressions(), ...expr }, { x: 0, y: 0 }, STANDARD_IDS)
}

describe('日和的表情和说话', () => {
  it('分别用笑眼、皱眉、睁眼、放松的眼睛表示四种情绪', () => {
    const neutral = frame()
    const happy = frame({ happy: 0.55 })
    const sad = frame({ sad: 0.55 })
    const surprised = frame({ surprised: 0.6 })
    const relaxed = frame({ relaxed: 0.55 })
    expect(happy.ParamEyeLSmile).toBeGreaterThan(relaxed.ParamEyeLSmile)
    expect(happy.ParamCheek).toBeGreaterThan(neutral.ParamCheek)
    expect(sad.ParamBrowLAngle).toBeLessThan(neutral.ParamBrowLAngle)
    expect(sad.ParamMouthForm).toBeLessThan(neutral.ParamMouthForm)
    expect(surprised.ParamEyeLOpen).toBeGreaterThan(neutral.ParamEyeLOpen)
    expect(surprised.ParamBrowRY).toBeGreaterThan(neutral.ParamBrowRY)
    expect(relaxed.ParamEyeLOpen).toBeLessThan(happy.ParamEyeLOpen)
    expect(frame({ surprised: 1, blink: 1 }).ParamEyeROpen).toBe(0)
  })

  it('保留轻声的开度，限制响声峰值，停顿时闭合', () => {
    const quiet = frame({ aa: 0.13, ih: 0.11 })
    expect(quiet.ParamMouthOpenY).toBeGreaterThan(0.1)
    expect(frame({ aa: 1, oh: 1 }).ParamMouthOpenY).toBeCloseTo(0.66)
    expect(frame({ ih: 0.55 }).ParamMouthForm).toBeGreaterThan(frame({ ou: 0.55 }).ParamMouthForm)
    expect(frame({ surprised: 0.6, aa: 0.02, ee: 0.01 }).ParamMouthOpenY).toBe(0)
  })

  it('沿用语音现成的平滑，第一帧能动，停声后 100ms 内闭合', () => {
    const behavior = new Behavior()
    const currentMouth = () => frame(behavior.expr, behavior).ParamMouthOpenY
    behavior.setMouth({ ...closedMouth(), aa: 0.56, ou: 0.15 })
    behavior.update(1 / 60)
    expect(currentMouth()).toBeGreaterThan(0.15)
    behavior.update(0.1)
    behavior.setMouth(null)
    for (let i = 0; i < 6; i++) behavior.update(1 / 60)
    expect(currentMouth()).toBe(0)
  })
})

describe('日和的动作', () => {
  const motions = {
    Idle: [{ File: 'motions/Hiyori_m08.motion3.json' }, { File: 'motions/Hiyori_m06.motion3.json' }],
    TapBody: [{ File: 'motions/Hiyori_m04.motion3.json' }]
  }

  it('按文件选挥手和伸展，模型组里顺序变化也能找到', () => {
    expect(hiyoriMotion('wave', motions)).toEqual({ group: 'Idle', index: 1, durationMs: 2200 })
    expect(hiyoriMotion('stretch', motions)).toEqual({ group: 'Idle', index: 0, durationMs: 2100 })
    expect(hiyoriMotion('wave', { TapBody: motions.TapBody })).toBeNull()
  })

  it.each([
    ['nod', 'ParamAngleY'],
    ['shake', 'ParamAngleX'],
    ['tilt', 'ParamAngleZ'],
    ['think', 'ParamAngleZ'],
    ['bow', 'ParamBodyAngleY']
  ] as const)('%s 只用行为系统的姿态', (gesture, param) => {
    const behavior = new Behavior()
    behavior.gesture(gesture)
    behavior.update(0.1)
    expect(hiyoriMotion(gesture, motions)).toBeNull()
    expect(Math.abs(frame(behavior.expr, behavior)[param])).toBeGreaterThan(1)
  })
})
