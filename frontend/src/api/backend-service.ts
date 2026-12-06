import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  LinkageResult,
  OverviewResult,
  PageResult,
  ReceiptListResult,
  ActionReceipt,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
  basisReceiptId?: string,
): Promise<ActionResult> {
  const body: Record<string, unknown> = { values }
  if (basisReceiptId) body.basis_receipt_id = basisReceiptId
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return await response.json()
}

/**
 * 统一动作请求：携带客户端生成的 request_id。
 * 响应丢失时调用方凭同一个 request_id 回查 /action-receipts/by-request，
 * 服务端对重复 request_id 返回原回执而不重复办理。
 */
export async function runAction(
  key: string,
  id: number,
  action: string,
  requestId?: string,
): Promise<ActionResult> {
  const payload: Record<string, string> = { action }
  if (requestId) payload.request_id = requestId
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function listActionReceipts(params: {
  module?: string
  entryId?: number
  action?: string
  requestId?: string
  limit?: number
}): Promise<ReceiptListResult> {
  const query = new URLSearchParams()
  if (params.module) query.set('module', params.module)
  if (params.entryId !== undefined) query.set('entry_id', String(params.entryId))
  if (params.action) query.set('action', params.action)
  if (params.requestId) query.set('request_id', params.requestId)
  query.set('limit', String(params.limit ?? 200))
  const response = await request(`/api/action-receipts?${query.toString()}`)
  if (!response.ok) throw new Error('动作回执读取失败')
  return (await response.json()) as ReceiptListResult
}

export async function getReceiptByRequest(requestId: string): Promise<ActionReceipt | null> {
  const response = await request(
    `/api/action-receipts/by-request/${encodeURIComponent(requestId)}`,
  )
  if (!response.ok) throw new Error('动作回执回查失败')
  return (await response.json()) as ActionReceipt | null
}

export async function getWorkbenchLinkage(
  moduleKey: string,
  entryId: number,
): Promise<LinkageResult> {
  const query = new URLSearchParams({ module: moduleKey, entry_id: String(entryId) })
  const response = await request(`/api/cross/linkage?${query.toString()}`)
  if (!response.ok) throw new Error('鉴定依据核对失败')
  return (await response.json()) as LinkageResult
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
