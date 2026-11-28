/** 两条制作流程共用的传输结构。草稿只带内容，交付由 AI 服务的本机导出器负责。 */
import type { AgentEngine } from './agent'

export type CreationKind = 'proposal' | 'video'
export type CreationAction = 'approve' | 'revise' | 'stop'
export type CreationStatus = 'drafting' | 'review' | 'exporting' | 'done' | 'error'

export interface CreationBrief {
  kind: CreationKind
  engine: AgentEngine | null
  model: string
  goal: string
  material: string
  frame: 'landscape' | 'portrait'
}

export interface ProposalDraft {
  title: string
  summary: string
  sections: { title: string; text: string }[]
  slides: { title: string; bullets: string[]; notes: string }[]
}

export interface StoryboardDraft {
  title: string
  scenes: { title: string; caption: string; seconds: number }[]
}

export interface Creation {
  id: string
  brief: CreationBrief
  created: number
  status: CreationStatus
  draft: ProposalDraft | StoryboardDraft | null
  error: string
}

export const CREATION_ID = /^[a-f0-9]{32}$/
export const CREATION_FILES = ['proposal.docx', 'presentation.pptx', 'demo.mp4', 'captions.srt', 'index.html', 'storyboard.json'] as const
export type CreationFile = (typeof CREATION_FILES)[number]
