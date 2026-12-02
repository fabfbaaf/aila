/**
 * 自带的日和使用自己的眉眼、脸颊和嘴形幅度。其他 Live2D 形象继续用标准参数。
 * 参数范围来自随程序加载的 Hiyori.moc3，动作只引用安装脚本校验过的原始文件。
 */
import type { Emotion } from '../../../shared/chat'
import { live2dParams, type Live2DIds, type Live2DParams } from './live2dParams'
import type { AvatarGesture, Expressions, PoseState } from './types'

type FaceOffsets = Partial<Record<'eyes' | 'smile' | 'brow' | 'browAngle' | 'browForm' | 'cheek' | 'mouth', number>>

/** 每种情绪在自然表情上叠加的幅度。 */
const FACES: Record<Emotion, FaceOffsets> = {
  neutral: {},
  happy: { eyes: -0.28, smile: 0.88, brow: 0.16, browAngle: 0.24, browForm: 0.18, cheek: 0.78, mouth: 0.84 },
  sad: { eyes: -0.18, brow: -0.22, browAngle: -0.62, browForm: -0.28, mouth: -0.98 },
  surprised: { eyes: 0.24, brow: 0.64, browAngle: 0.38, browForm: 0.28, cheek: 0.12, mouth: -0.62 },
  relaxed: { eyes: -0.38, smile: 0.22, brow: -0.2, browForm: -0.1, cheek: 0.24, mouth: 0.32 }
}

const MOODS = ['happy', 'sad', 'surprised', 'relaxed'] as const
const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v))

export function hiyoriParams(pose: PoseState, expr: Expressions, look: { x: number; y: number }, ids: Live2DIds): Live2DParams {
  const out = live2dParams(pose, expr, look, ids)
  let eyes = 1
  let smile = 0
  let brow = 0
  let browAngle = 0
  let browForm = 0
  let cheek = 0
  let mouthForm = 0.16
  for (const mood of MOODS) {
    const face = FACES[mood]
    const amount = clamp(expr[mood] * 1.6, 0, 1)
    eyes += amount * (face.eyes ?? 0)
    smile += amount * (face.smile ?? 0)
    brow += amount * (face.brow ?? 0)
    browAngle += amount * (face.browAngle ?? 0)
    browForm += amount * (face.browForm ?? 0)
    cheek += amount * (face.cheek ?? 0)
    mouthForm += amount * (face.mouth ?? 0)
  }

  for (const side of ['L', 'R']) {
    out[`ParamEye${side}Smile`] = clamp(smile, 0, 1)
    out[`ParamBrow${side}Y`] = clamp(brow, -1, 1)
    out[`ParamBrow${side}Angle`] = clamp(browAngle, -1, 1)
    out[`ParamBrow${side}Form`] = clamp(browForm, -1, 1)
  }
  out.ParamCheek = clamp(cheek, 0, 1)
  out.ParamMouthForm = clamp(mouthForm + 0.4 * (expr.ih + expr.ee) - 0.55 * expr.ou - 0.25 * expr.oh, -2, 1)
  delete out.ParamMouthUp
  delete out.ParamMouthDown
  const blink = clamp(expr.blink, 0, 1)
  // 发声时五个口型共享一份音量，合起来才能保留轻声的音节。Behavior 已做过平滑，这里直接映射。
  const voice = expr.aa + 0.68 * expr.ih + 0.66 * expr.ou + 0.77 * expr.ee + 0.86 * expr.oh
  const open = 0.66 * Math.pow(clamp((voice - 0.045) / 0.77, 0, 1), 0.92)
  for (const id of ids.eyeBlink) out[id] = clamp(eyes, 0, 1.2) * (1 - blink)
  for (const id of ids.lipSync) out[id] = open
  return out
}

type MotionFile = { file: string; durationMs: number }

/** null：跟着 Behavior 的点头、摇头、歪头等姿态，不启动另一个模型动作。 */
const MOTIONS: Record<AvatarGesture, MotionFile | null> = {
  nod: null,
  shake: null,
  tilt: null,
  think: null,
  bow: null,
  happy: null,
  // m06 前两秒抬手转腕，后半段是与招呼无关的转身。
  wave: { file: 'motions/Hiyori_m06.motion3.json', durationMs: 2200 },
  stretch: { file: 'motions/Hiyori_m08.motion3.json', durationMs: 2100 }
}

export function hiyoriMotion(
  name: AvatarGesture,
  motions: Record<string, { File?: string }[]> | undefined
): { group: string; index: number; durationMs: number } | null {
  const motion = MOTIONS[name]
  if (!motion) return null
  for (const [group, files] of Object.entries(motions ?? {})) {
    const index = files.findIndex(({ File }) => File === motion.file)
    if (index !== -1) return { group, index, durationMs: motion.durationMs }
  }
  return null
}
