/**
 * 工作台统一办理入口：登记、状态动作、动作后刷新与回执回查的唯一编排。
 *
 * 设计要点（对应收拢要求）：
 * - 所有模块共用同一套登记/动作/刷新写法，动作名称、接口路径与
 *   { ok, message, entry } 返回契约保持不变；
 * - 动作请求与动作后刷新是两个独立步骤：动作拿到真实回执即算办理成功，
 *   刷新失败只报刷新告警，绝不自动重发动作；
 * - 传输失败 / 响应丢失时轨道进入 unknown 并凭 requestId 回查服务端台账，
 *   业务 ok:false 才是拒绝，页脚与行内均显示服务端真实原因；
 * - 动作状态按 模块::记录号::动作 绑定在 actionRegistry 单例中，
 *   路由切换（App 用 :key=path 重挂载视图）不丢办理结果。
 */
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as postAction,
} from '@/api/backend-service'
import type { ActionTrack, ModuleNotice } from '@/state/actionRegistry'
import { actionRegistry, actionRegistryApi } from '@/state/actionRegistry'
import type { ActionResult, EntryRow, ModuleMeta } from '@/data/types'

export function useWorkbench(moduleKey: string) {
  const meta: ModuleMeta = moduleMeta(moduleKey)

  const rows = ref<EntryRow[]>([])
  const total = ref(0)
  const filters = ref<Record<string, string>>({})
  const filterFields = meta.fields.slice(0, 3)

  const showCreate = ref(false)
  const creating = ref(false)
  const createValues = ref<Record<string, string>>({})

  const receiptRow = ref<EntryRow | null>(null)
  const recheckingKey = ref('')

  // 页脚错误按模块隔离（来自全局登记册，切换页面再回来仍在）。
  const errorMessage = computed(() => actionRegistry.pageErrors[meta.key] ?? '')
  const notice = computed<ModuleNotice | null>(() => actionRegistry.notices[meta.key] ?? null)

  const stats = computed(() => [
    { label: meta.metrics[0], value: total.value },
    { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
    {
      label: meta.metrics[2],
      value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
    },
  ])

  const statusSummary = computed(() =>
    meta.statuses.map((status) => ({
      status,
      count: rows.value.filter((row) => String(row.status) === status).length,
    })),
  )

  // 列表请求序号：只有最后一次列表响应允许落表，防止过期刷新覆盖新数据。
  let listRequestNumber = 0

  async function fetchRows(): Promise<void> {
    const current = ++listRequestNumber
    const payload = await listEntries(meta.key, filters.value)
    if (current !== listRequestNumber) return
    rows.value = payload.items
    total.value = payload.total
  }

  /** 常规列表刷新（查询/重置/登记后/挂载）：失败写入本模块页脚错误。 */
  async function reload(): Promise<void> {
    actionRegistryApi.setPageError(meta.key, '')
    try {
      await fetchRows()
    } catch (error) {
      actionRegistryApi.setPageError(
        meta.key,
        error instanceof Error ? error.message : '业务列表读取失败',
      )
    }
  }

  function resetFilters(): void {
    filters.value = {}
    void reload()
  }

  async function exportRows(): Promise<void> {
    actionRegistryApi.setPageError(meta.key, '')
    try {
      await downloadEntries(meta.key, filters.value)
    } catch (error) {
      actionRegistryApi.setPageError(
        meta.key,
        error instanceof Error ? error.message : '导出失败',
      )
    }
  }

  function openCreate(): void {
    createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
    actionRegistryApi.setPageError(meta.key, '')
    showCreate.value = true
  }

  function closeCreate(): void {
    showCreate.value = false
  }

  async function submitCreate(): Promise<void> {
    creating.value = true
    actionRegistryApi.setPageError(meta.key, '')
    try {
      const result: ActionResult = await createEntry(meta.key, createValues.value)
      if (!result.ok) throw new Error(result.message)
      showCreate.value = false
      await reload()
    } catch (error) {
      actionRegistryApi.setPageError(
        meta.key,
        error instanceof Error ? error.message : '登记失败',
      )
    } finally {
      creating.value = false
    }
  }

  function findRow(id: number): EntryRow | undefined {
    return rows.value.find((row) => Number(row.id) === id)
  }

  function openReceipts(row: EntryRow): void {
    receiptRow.value = row
  }

  function openReceiptById(entryId: number): void {
    receiptRow.value = findRow(entryId) ?? ({ id: entryId, status: '', pending: false, abnormal: false } as EntryRow)
  }

  function closeReceipts(): void {
    receiptRow.value = null
  }

  function dismissNotice(): void {
    if (notice.value) actionRegistryApi.clearNotice(notice.value.module)
  }

  function tracksForRow(row: EntryRow): ActionTrack[] {
    return actionRegistryApi.tracksForRow(meta.key, Number(row.id))
  }

  function trackFor(rowId: number, action: string): ActionTrack | undefined {
    return actionRegistryApi.getTrack(meta.key, rowId, action)
  }

  function isActionRunning(rowId: number, action: string): boolean {
    return trackFor(rowId, action)?.phase === 'running'
  }

  function buildSuccessNotice(
    track: ActionTrack,
    message: string,
  ): ModuleNotice {
    const receiptPart = track.receiptId
      ? `；真实回执 ${track.receiptId}（台账序号 #${track.receiptSeq ?? '?'}）已留存，可在「办理回执」复查并向编目员交代实际结果`
      : ''
    return {
      module: meta.key,
      entryId: track.entryId,
      action: track.action,
      kind: 'success',
      text: `「${track.action}」办理成功：${message}${receiptPart}`,
      receiptId: track.receiptId,
    }
  }

  /**
   * 统一动作办理入口。
   * 流程：发起带 requestId 的动作 → 按结果收口轨道/回执 → 单独刷新列表。
   */
  async function runAction(action: string, row: EntryRow): Promise<void> {
    const entryId = Number(row.id)
    const track = actionRegistryApi.startNewTrack(meta.key, entryId, action)
    actionRegistryApi.setPageError(meta.key, '')
    actionRegistryApi.clearNotice(meta.key)

    let result: ActionResult
    try {
      result = await postAction(meta.key, entryId, action, track.requestId)
    } catch (error) {
      // 响应丢失 / 请求未送达：服务端可能已实际办理。状态置 unknown 并立即回查，
      // 绝不在这里把动作当成失败，也不自动重复提交。
      const detail = error instanceof Error ? error.message : '请求未送达'
      actionRegistryApi.markUnknown(track, detail)
      actionRegistryApi.setPageError(
        meta.key,
        `「${action}」的请求响应丢失（${detail}）。已按请求编号回查真实回执，` +
          '若确认已生效将保留原结果，请勿重复提交。',
      )
      const receipt = await actionRegistryApi.reconcileTrack(track)
      if (receipt) {
        if (receipt.ok) {
          actionRegistryApi.setNotice(buildSuccessNotice(track, receipt.message))
        } else {
          actionRegistryApi.setPageError(meta.key, receipt.message)
        }
        await reload()
      }
      return
    }

    if (!result.ok) {
      // 业务拒绝（校验 / 状态范围 / 跨模块核验等）：显示服务端真实原因。
      const reason = result.message || '操作失败'
      actionRegistryApi.markRejected(track, reason, result.receipt ?? null)
      actionRegistryApi.setPageError(meta.key, reason)
      return
    }

    // 动作已在服务端实际完成，回执是确认事实的凭据。
    const receipt = result.receipt ?? null
    actionRegistryApi.markSucceeded(track, result.message, receipt)

    // 用响应条目做即时呈现；序号保护：较早请求的迟到快照不得覆盖更新的记录事实。
    if (result.entry && actionRegistryApi.canApplyEntrySnapshot(meta.key, entryId, receipt?.seq)) {
      const target = findRow(entryId)
      if (target) Object.assign(target, result.entry)
    }

    actionRegistryApi.setNotice(buildSuccessNotice(track, result.message))

    // —— 刷新与动作分开：刷新失败不影响已确认的动作与回执 ——
    try {
      await fetchRows()
      actionRegistryApi.markRefreshResult(track, true)
    } catch (error) {
      const refreshMessage = error instanceof Error ? error.message : '列表刷新失败'
      actionRegistryApi.markRefreshResult(track, false, refreshMessage)
      const receiptPart = receipt ? `，回执 ${receipt.receipt_id}` : ''
      actionRegistryApi.setPageError(
        meta.key,
        `动作已成功办理（${result.message}${receiptPart}），但动作后列表刷新失败：${refreshMessage}。` +
          '确认结果已凭回执留存，请勿再次提交；可点击「办理回执」回查或手动查询刷新。',
      )
      actionRegistryApi.setNotice({
        module: meta.key,
        entryId,
        action,
        kind: 'refresh-warning',
        text: `动作已成功（${result.message}${receiptPart}），列表刷新失败：${refreshMessage}；回执不受影响。`,
        receiptId: receipt?.receipt_id,
      })
    }
  }

  /** 行内「回查回执」：对 unknown 轨道按 requestId 重新核对。 */
  async function recheckTrack(track: ActionTrack): Promise<void> {
    recheckingKey.value = track.key
    try {
      const receipt = await actionRegistryApi.reconcileTrack(track)
      if (receipt) {
        await reload()
        if (receipt.ok) {
          actionRegistryApi.setNotice(buildSuccessNotice(track, receipt.message))
        } else {
          actionRegistryApi.setPageError(meta.key, receipt.message)
        }
      }
    } finally {
      recheckingKey.value = ''
    }
  }

  onMounted(() => {
    void reload()
    // 恢复本模块未决意图（含路由切换前发出、响应丢失的动作）。
    void actionRegistryApi.reconcileModule(meta.key).then((receipts) => {
      if (receipts.length > 0) void reload()
    })
    // 顺带后台回查其他模块的未决请求（例如停在编目页时查清专家确认）。
    void actionRegistryApi.reconcileAllUnresolved()
  })

  return {
    meta,
    rows,
    total,
    filters,
    filterFields,
    showCreate,
    creating,
    createValues,
    receiptRow,
    recheckingKey,
    errorMessage,
    notice,
    stats,
    statusSummary,
    resetFilters,
    exportRows,
    openCreate,
    closeCreate,
    submitCreate,
    reload,
    runAction,
    openReceipts,
    openReceiptById,
    closeReceipts,
    dismissNotice,
    tracksForRow,
    trackFor,
    isActionRunning,
    recheckTrack,
  }
}
