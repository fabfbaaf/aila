/** 两条制作流程共用的传输结构。草稿只带内容，交付由 AI 服务的本机导出器负责。 */
import type { AgentEngine } from './agent'

export type CreationKind = 'proposal' | 'video'
export type CreationAction = 'approve' | 'revise' | 'stop' | 'preview'
export type CreationStatus = 'analyzing' | 'drafting' | 'review' | 'illustrating' | 'preparing-preview' | 'exporting' | 'done' | 'error'
export type SceneVisual = 'title' | 'steps' | 'tiles' | 'quote'
export type SceneCamera = 'push' | 'pull' | 'left' | 'right' | 'still'
export interface ImageAsset { id: string; name: string }
export interface SceneEdit {
  narration: string
  caption: string
  visual: SceneVisual
  labels: string[]
  asset: string
  image_prompt?: string
  camera?: SceneCamera
}
export interface VideoScene extends Partial<SceneEdit> { title: string; caption: string; seconds: number }
export const MAX_VIDEO_IMAGE_BYTES = 12 * 1024 * 1024

export interface CreationBrief {
  kind: CreationKind
  engine: AgentEngine | null
  model: string
  goal: string
  material: string
  frame: 'landscape' | 'portrait'
  research?: boolean
  narrated?: boolean
  target_seconds?: number
  assets?: ImageAsset[]
  illustrate?: boolean
  style_hint?: string
}

export interface ProposalDraft {
  title: string
  summary: string
  sections: { title: string; text: string }[]
  slides: { title: string; bullets: string[]; notes: string }[]
}

export interface StoryboardDraft {
  title: string
  scenes: VideoScene[]
}

export interface Creation {
  id: string
  brief: CreationBrief
  created: number
  status: CreationStatus
  draft: ProposalDraft | StoryboardDraft | null
  error: string
  references?: { title: string; url: string }[]
  preview?: string
  plan?: { angle: string; narrative: string; look: string; continuity: string } | null
  generated?: ImageAsset[]
}

export const CREATION_ID = /^[a-f0-9]{32}$/
export const CREATION_FILES = ['proposal.docx', 'presentation.pptx', 'demo.mp4', 'captions.srt', 'index.html', 'storyboard.json'] as const
export type CreationFile = (typeof CREATION_FILES)[number]
