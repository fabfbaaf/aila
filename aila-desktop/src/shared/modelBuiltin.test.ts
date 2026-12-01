import { describe, expect, it } from 'vitest'
import { BUILTIN_AILA, builtinChoice, live2dReferences } from './model'

describe('自带的形象', () => {
  it('没选过是默认（日和），选了艾拉是 aila，自己选的文件不算自带', () => {
    expect(builtinChoice(undefined)).toBe('default')
    expect(builtinChoice(null)).toBe('default')
    expect(builtinChoice('')).toBe('default')
    expect(builtinChoice(BUILTIN_AILA)).toBe('aila')
    expect(builtinChoice('D:/models/x.vrm')).toBeNull()
  })

  it('model3.json 里引用的文件：去重，跑出文件夹的不要，乱写的不出错', () => {
    const model3 = {
      FileReferences: {
        Moc: 'Hiyori.moc3',
        Textures: ['Hiyori.2048/texture_00.png', 'Hiyori.2048/texture_01.png'],
        Physics: 'Hiyori.physics3.json',
        Pose: 'Hiyori.pose3.json',
        UserData: 'Hiyori.userdata3.json',
        DisplayInfo: 'Hiyori.cdi3.json',
        Expressions: [{ Name: 'f01', File: 'exp/f01.exp3.json' }],
        Motions: {
          Idle: [{ File: 'motions/Hiyori_m01.motion3.json' }, { File: 'motions/Hiyori_m01.motion3.json' }],
          TapBody: [{ File: 'motions/Hiyori_m04.motion3.json', Sound: 'sounds/hi.wav' }, { File: '../../secret.txt' }]
        }
      }
    }
    expect(live2dReferences(model3)).toEqual([
      'Hiyori.moc3', 'Hiyori.physics3.json', 'Hiyori.pose3.json', 'Hiyori.userdata3.json', 'Hiyori.cdi3.json',
      'Hiyori.2048/texture_00.png', 'Hiyori.2048/texture_01.png', 'exp/f01.exp3.json',
      'motions/Hiyori_m01.motion3.json', 'motions/Hiyori_m04.motion3.json', 'sounds/hi.wav'
    ])
    expect(live2dReferences(null)).toEqual([])
    expect(live2dReferences({ FileReferences: 'x' })).toEqual([])
  })
})
