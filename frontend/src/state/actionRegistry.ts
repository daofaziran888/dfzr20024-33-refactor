/**
 * 工作台动作登记册（模块级单例）。
 *
 * 关键约束：
 * 1. 每条动作状态绑定「原请求模块 + 实际记录编号 + 动作名称」三元组，
 *    expert 与 catalog 即使存在相同 id 的记录也各自独立，不共享状态、错误或回执；
 * 2. 动作意图（含 requestId）持久化到 localStorage，路由切换 / 组件重挂载 /
 *    整页刷新后仍能凭 requestId 回查服务端真实回执；
 * 3. 服务端回执带单调 seq（真实生效次序），较早请求的迟到结果不得覆盖更新的事实；
 * 4. 本登记册只记录动作本身的办理结果；列表刷新由调用方单独处理，
 *    刷新失败不会把已成功的动作改回「未办」。
 */
import { reactive } from 'vue'

import { getReceiptByRequest } from '@/api/backend-service'
import type { ActionReceipt } from '@/data/types'

export type TrackPhase = 'running' | 'succeeded' | 'rejected' | 'unknown'

export interface ActionTrack {
  /** `${module}::${entryId}::${action}` */
  key: string
  module: string
  entryId: number
  action: string
  /** 一次动作意图的幂等编号，跨页面切换与重挂载保持不变。 */
  requestId: string
  phase: TrackPhase
  /** 服务端返回的原始 message（业务拒绝时即真实拒绝原因）。 */
  message: string
  receiptId?: string
  receiptSeq?: number
  receipt?: ActionReceipt | null
  /** 传输层错误（请求未送达 / 响应丢失）。 */
  transportError?: string
  /** 动作成功后的独立刷新步骤结果。 */
  refreshOk?: boolean
  refreshMessage?: string
  /** 是否仍需回查（running/unknown 为 true；恢复出的 orphan running 也按 unknown 处理）。 */
  unresolved: boolean
  updatedAt: number
  reconcileError?: string
}

export interface ModuleNotice {
  module: string
  entryId: number
  action: string
  kind: 'success' | 'refresh-warning' | 'rejected'
  text: string
  receiptId?: string
}

interface PersistedState {
  version: 1
  tracks: ActionTrack[]
  recordSeq: Record<string, number>
}

const STORAGE_KEY = 'guji-workbench-action-registry-v1'

export function actionKey(module: string, entryId: number | string, action: string): string {
  return `${module}::${Number(entryId)}::${action}`
}

export function recordKey(module: string, entryId: number | string): string {
  return `${module}::${Number(entryId)}`
}

function newRequestId(): string {
  const random =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `r-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
  return `act-${random}`
}

function loadPersisted(): PersistedState | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<PersistedState>
    if (!parsed || parsed.version !== 1 || !Array.isArray(parsed.tracks)) return null
    return {
      version: 1,
      tracks: parsed.tracks.filter(
        (track): track is ActionTrack =>
          !!track &&
          typeof track.key === 'string' &&
          typeof track.module === 'string' &&
          typeof track.entryId === 'number' &&
          typeof track.action === 'string' &&
          typeof track.requestId === 'string',
      ),
      recordSeq:
        parsed.recordSeq && typeof parsed.recordSeq === 'object' ? parsed.recordSeq : {},
    }
  } catch {
    return null
  }
}

const persisted = loadPersisted()

export const actionRegistry = reactive({
  tracks: {} as Record<string, ActionTrack>,
  /** 每个模块页面自己的页脚错误（模块隔离，不跨页面共用）。 */
  pageErrors: {} as Record<string, string>,
  /** 每个模块页面最近一条动作通知（成功回执 / 刷新告警）。 */
  notices: {} as Record<string, ModuleNotice | null>,
  /** 每条记录已采纳回执的最大 seq，用于迟到结果的次序保护。 */
  recordSeq: { ...(persisted?.recordSeq ?? {}) } as Record<string, number>,
  hydrated: false,
})

function hydrate(): void {
  if (actionRegistry.hydrated) return
  for (const track of persisted?.tracks ?? []) {
    // 上一个页面生命周期里仍在飞行的请求，其 Promise 已随组件卸载失去 UI 归属，
    // 但 requestId 仍在；恢复为「结果待回查」而不是直接当作失败或成功。
    if (track.phase === 'running') {
      track.phase = 'unknown'
      track.unresolved = true
      track.transportError = track.transportError || '页面切换时请求尚未结束'
    }
    track.receipt = track.receipt ?? null
    actionRegistry.tracks[track.key] = track
  }
  actionRegistry.hydrated = true
}

hydrate()

let persistTimer: ReturnType<typeof setTimeout> | null = null

function persist(): void {
  try {
    const state: PersistedState = {
      version: 1,
      tracks: Object.values(actionRegistry.tracks),
      recordSeq: { ...actionRegistry.recordSeq },
    }
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
  } catch {
    // 隐私模式 / 存储满时降级为仅内存登记，不影响本次办理。
  }
}

function schedulePersist(): void {
  if (persistTimer !== null) clearTimeout(persistTimer)
  persistTimer = setTimeout(persist, 120)
}

/** 立即落盘（关键状态变更后调用，避免切换页面丢意图）。 */
export function flushActionRegistry(): void {
  if (persistTimer !== null) {
    clearTimeout(persistTimer)
    persistTimer = null
  }
  persist()
}

function now(): number {
  return Date.now()
}

export const actionRegistryApi = {
  /** 取得（或新建）某模块/记录/动作的办理轨道；未决意图复用原 requestId。 */
  touchTrack(module: string, entryId: number, action: string): ActionTrack {
    const key = actionKey(module, entryId, action)
    const existing = actionRegistry.tracks[key]
    if (existing) return existing
    const track: ActionTrack = {
      key,
      module,
      entryId,
      action,
      requestId: newRequestId(),
      phase: 'running',
      message: '',
      unresolved: true,
      updatedAt: now(),
      receipt: null,
    }
    actionRegistry.tracks[key] = track
    schedulePersist()
    // 返回 reactive 代理：后续通过轨道对象的状态变更才能触发视图更新。
    return actionRegistry.tracks[key]
  },

  /** 用户显式发起一次新办理：总是生成新的 requestId（不同于未决意图的回查）。 */
  startNewTrack(module: string, entryId: number, action: string): ActionTrack {
    const key = actionKey(module, entryId, action)
    const track: ActionTrack = {
      key,
      module,
      entryId,
      action,
      requestId: newRequestId(),
      phase: 'running',
      message: '',
      unresolved: true,
      updatedAt: now(),
      receipt: null,
      transportError: undefined,
      reconcileError: undefined,
      refreshOk: undefined,
      refreshMessage: undefined,
      receiptId: undefined,
      receiptSeq: undefined,
    }
    actionRegistry.tracks[key] = track
    schedulePersist()
    return actionRegistry.tracks[key]
  },

  getTrack(module: string, entryId: number | string, action: string): ActionTrack | undefined {
    return actionRegistry.tracks[actionKey(module, entryId, action)]
  },

  tracksForRow(module: string, entryId: number | string): ActionTrack[] {
    const id = Number(entryId)
    return Object.values(actionRegistry.tracks)
      .filter((track) => track.module === module && track.entryId === id)
      .sort((a, b) => a.updatedAt - b.updatedAt)
  },

  tracksForModule(module: string): ActionTrack[] {
    return Object.values(actionRegistry.tracks).filter((track) => track.module === module)
  },

  setPageError(module: string, message: string): void {
    if (message) actionRegistry.pageErrors[module] = message
    else delete actionRegistry.pageErrors[module]
  },

  setNotice(notice: ModuleNotice | null): void {
    if (!notice) return
    actionRegistry.notices[notice.module] = notice
    schedulePersist()
  },

  clearNotice(module: string): void {
    delete actionRegistry.notices[module]
  },

  markRunning(track: ActionTrack): void {
    track.phase = 'running'
    track.unresolved = true
    track.updatedAt = now()
    schedulePersist()
  },

  markSucceeded(track: ActionTrack, message: string, receipt: ActionReceipt | null): void {
    track.phase = 'succeeded'
    track.unresolved = false
    track.message = message
    track.transportError = undefined
    track.reconcileError = undefined
    track.receipt = receipt
    if (receipt) {
      track.receiptId = receipt.receipt_id
      track.receiptSeq = receipt.seq
      this.noteReceiptSeq(receipt.module, receipt.entry_id, receipt.seq)
    }
    track.updatedAt = now()
    schedulePersist()
    flushActionRegistry()
  },

  markRejected(track: ActionTrack, message: string, receipt: ActionReceipt | null): void {
    track.phase = 'rejected'
    track.unresolved = false
    track.message = message
    track.transportError = undefined
    track.reconcileError = undefined
    track.receipt = receipt
    if (receipt) {
      track.receiptId = receipt.receipt_id
      track.receiptSeq = receipt.seq
      this.noteReceiptSeq(receipt.module, receipt.entry_id, receipt.seq)
    }
    track.updatedAt = now()
    schedulePersist()
    flushActionRegistry()
  },

  /** 请求本身失败 / 响应丢失：结果未知，绝不标记为业务失败，也不自动重办。 */
  markUnknown(track: ActionTrack, transportError: string): void {
    track.phase = 'unknown'
    track.unresolved = true
    track.transportError = transportError
    track.updatedAt = now()
    schedulePersist()
    flushActionRegistry()
  },

  markRefreshResult(track: ActionTrack, ok: boolean, message = ''): void {
    track.refreshOk = ok
    track.refreshMessage = message
    track.updatedAt = now()
    schedulePersist()
  },

  noteReceiptSeq(module: string, entryId: number, seq: number): void {
    const key = recordKey(module, entryId)
    if (seq > (actionRegistry.recordSeq[key] ?? 0)) {
      actionRegistry.recordSeq[key] = seq
      schedulePersist()
    }
  },

  /** 迟到响应的条目快照是否仍可用于即时刷新（序号不得旧于已采纳事实）。 */
  canApplyEntrySnapshot(module: string, entryId: number, seq?: number): boolean {
    if (seq === undefined) return true
    return seq >= (actionRegistry.recordSeq[recordKey(module, entryId)] ?? 0)
  },

  /** 凭 requestId 回查单条未决意图；找到回执则按真实结果收口轨道。 */
  async reconcileTrack(track: ActionTrack): Promise<ActionReceipt | null> {
    try {
      const receipt = await getReceiptByRequest(track.requestId)
      if (!receipt) {
        track.reconcileError = '服务端暂无该请求回执：请求可能未到达，可重新办理'
        track.updatedAt = now()
        schedulePersist()
        return null
      }
      if (receipt.ok) {
        this.markSucceeded(track, receipt.message, receipt)
      } else {
        this.markRejected(track, receipt.message, receipt)
      }
      return receipt
    } catch (error) {
      track.reconcileError = error instanceof Error ? error.message : '回执回查失败'
      track.updatedAt = now()
      schedulePersist()
      return null
    }
  },

  /** 回查某模块全部未决意图（页面挂载时调用）。 */
  async reconcileModule(module: string): Promise<ActionReceipt[]> {
    const pending = Object.values(actionRegistry.tracks).filter(
      (track) => track.module === module && track.unresolved,
    )
    const results = await Promise.all(pending.map((track) => this.reconcileTrack(track)))
    return results.filter((receipt): receipt is ActionReceipt => receipt !== null)
  },

  /** 跨模块后台回查：例如停留在编目页时，把专家页丢失响应的确认也查清。 */
  async reconcileAllUnresolved(): Promise<void> {
    const pending = Object.values(actionRegistry.tracks).filter((track) => track.unresolved)
    await Promise.all(pending.map((track) => this.reconcileTrack(track)))
  },
}

export type ActionRegistryApi = typeof actionRegistryApi
