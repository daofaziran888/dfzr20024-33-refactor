/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

/** 服务端动作回执：与后端 action_receipts 台账一一对应，seq 为真实生效次序。 */
export type ActionReceipt = {
  seq: number
  receipt_id: string
  request_id: string | null
  module: string
  entry_id: number
  action: string
  ok: boolean
  message: string
  status_before: string | null
  status_after: string | null
  entry?: Record<string, string | number | boolean | null> | null
  created_at: string
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  receipt?: ActionReceipt | null
  /** 命中相同 request_id 的原回执重放，未重复办理。 */
  replayed?: boolean
}

export type ReceiptListResult = {
  items: ActionReceipt[]
  total: number
}

export type LinkageCheckItem = {
  key: string
  status: 'verified' | 'attention' | 'pending' | 'blocked' | string
  label: string
  receipt_id?: string
  entry_id?: number
}

export type ExpertOrderBrief = {
  id: number
  status: string
  鉴定领域: string
  指派专家: string
  鉴定结论: string
  完成日期: string
  协调员: string
  basis_receipt_id?: string | null
}

export type CatalogAuditBrief = {
  entry_id: number
  分类号: string
  主题词: string
  编目员: string
  审核人: string
  status: string
  audit_label: string
  audit_accepted: boolean
  audit_confirmed: boolean
  receipt_count: number
}

export type LinkageAssessment = {
  first_confirmation_effective: boolean
  basis_verified: boolean
  withdrawn_after_first: boolean
  current_expert_statuses: string[]
  can_continue_on_original_basis: boolean
  need_supplementary_appraisal: boolean
  continuation_check_required: boolean
  recommendation: 'continue' | 'continue_with_checks' | 'wait_supplementary' | string
  conclusion: string
}

export type LinkageResult = {
  source: {
    module: string
    entry_id: number
    status?: string
    entry: EntryRow
  }
  book_no: string
  expert_orders: ExpertOrderBrief[]
  catalog_entries: CatalogAuditBrief[]
  expert_receipts: ActionReceipt[]
  catalog_receipts: ActionReceipt[]
  first_confirmation: ActionReceipt | null
  final_confirmation: ActionReceipt | null
  withdrawal: ActionReceipt | null
  explicit_basis: { catalog_entry_id: number; receipt: ActionReceipt } | null
  assessment: LinkageAssessment
  check_items: LinkageCheckItem[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
