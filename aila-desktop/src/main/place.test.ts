import { describe, expect, it, vi } from 'vitest'
import { placeWindow } from './place'

describe('placeWindow', () => {
  it('挪的时候带上原来的大小，坐标取整', () => {
    const w = { setBounds: vi.fn() }
    placeWindow(w, 10.4, 20.6, { width: 300, height: 480 })
    expect(w.setBounds).toHaveBeenCalledWith({ x: 10, y: 21, width: 300, height: 480 })
  })
})
