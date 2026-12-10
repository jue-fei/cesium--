/**
 * 时间域 / 时间尺度 / A-B 循环 / 锚点栈（设计 v2 §3.3–3.4）
 */
import { describe, expect, it, vi } from 'vitest'

import { TwinClock } from '../clockService.js'

function provider(range, extra = {}) {
  const seeks = []
  return {
    seeks,
    getRange: () => range,
    seek: t => seeks.push(t),
    ...extra
  }
}

describe('时间域隔离', () => {
  it('设域后只取该域区间、只下发该域 provider', () => {
    const clock = new TwinClock()
    const blasting = provider([0, 10])
    const engineering = provider([1000, 2000], { domain: 'macro', unit: 'ms' })
    clock.registerProvider('blasting', blasting)
    clock.registerProvider('engineering', engineering)

    clock.setDomain('macro')
    expect(clock.getRange()).toEqual([1000, 2000])
    clock.seek(1500)
    expect(engineering.seeks.at(-1)).toBe(1500)
    expect(blasting.seeks).toEqual([])
  })

  it('域为空时恢复并集与广播（旧行为）', () => {
    const clock = new TwinClock()
    const a = provider([10, 20])
    const b = provider([0, 15])
    clock.registerProvider('a', a)
    clock.registerProvider('b', b)
    clock.setDomain('macro')
    clock.setDomain(null)
    expect(clock.getRange()).toEqual([0, 20])
    clock.seek(12)
    expect(a.seeks.at(-1)).toBe(12)
    expect(b.seeks.at(-1)).toBe(12)
  })

  it('进出域触发回调', () => {
    const enter = vi.fn()
    const leave = vi.fn()
    const clock = new TwinClock()
    clock.registerProvider('blasting', provider([0, 10], { domain: 'blasting' }))
    clock.registerProvider(
      'engineering',
      provider([0, 100], {
        domain: 'macro',
        unit: 'ms',
        onDomainEnter: enter,
        onDomainLeave: leave
      })
    )
    clock.setDomain('macro')
    clock.setDomain('blasting')
    expect(enter).toHaveBeenCalledTimes(1)
    expect(leave).toHaveBeenCalledTimes(1)
  })
})

describe('时间尺度与单位', () => {
  it('秒域的尺度：1 秒真实时间推进 3600 秒仿真', () => {
    const clock = new TwinClock()
    clock.registerProvider('blasting', provider([0, 100000]))
    clock.setTimeScale(3600)
    clock.play()
    clock.advance(1)
    expect(clock.t).toBeCloseTo(3600, 3)
  })

  it('毫秒域：1 秒真实时间推进 1000 毫秒', () => {
    const clock = new TwinClock()
    clock.registerProvider('engineering', provider([0, 1e9], { domain: 'macro', unit: 'ms' }))
    clock.setDomain('macro')
    clock.play()
    clock.advance(1)
    expect(clock.t).toBeCloseTo(1000, 3)
  })
})

describe('A-B 循环', () => {
  it('越过 B 点回绕到 A', () => {
    const clock = new TwinClock()
    clock.registerProvider('blasting', provider([0, 100]))
    clock.setLoop(10, 20)
    clock.play()
    clock.seek(19)
    clock.advance(2)
    expect(clock.t).toBeCloseTo(11, 3)
  })

  it('非法区间被拒绝', () => {
    const clock = new TwinClock()
    expect(clock.setLoop(20, 10)).toBe(false)
    expect(clock.loop).toBeNull()
  })
})

describe('锚点栈', () => {
  it('压栈后跳走，出栈恢复', () => {
    const clock = new TwinClock()
    clock.registerProvider('blasting', provider([0, 100]))
    clock.seek(50)
    clock.pushAnchor()
    clock.seek(80)
    expect(clock.popAnchor()).toBe(50)
    expect(clock.t).toBe(50)
  })

  it('空栈返回 null 且不改时间', () => {
    const clock = new TwinClock()
    clock.registerProvider('blasting', provider([0, 100]))
    clock.seek(30)
    expect(clock.popAnchor()).toBeNull()
    expect(clock.t).toBe(30)
  })
})
