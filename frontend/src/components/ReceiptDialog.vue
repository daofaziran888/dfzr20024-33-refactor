<template>
  <div class="modal-backdrop" data-testid="receipt-modal" @click.self="emit('close')">
    <div class="modal receipt-modal" role="dialog" aria-modal="true" :aria-label="`${meta.name}办理回执`">
      <header class="receipt-head">
        <div>
          <h3>
            {{ meta.entity }}办理回执
            <span class="receipt-record-id" data-testid="receipt-record-id">#{{ row.id }}</span>
          </h3>
          <p class="receipt-sub">
            原请求模块：<code>{{ meta.key }}</code> · 实际记录编号：<code>{{ row.id }}</code>
            <span class="receipt-current" data-testid="receipt-current-status">当前状态：{{ row.status || '—' }}</span>
          </p>
        </div>
        <button class="btn" type="button" data-testid="receipt-close" @click="emit('close')">关闭</button>
      </header>

      <div class="receipt-toolbar">
        <button class="btn" type="button" data-testid="receipt-refresh" :disabled="loading" @click="loadAll">
          {{ loading ? '回查中…' : '重新回查回执' }}
        </button>
        <span v-if="lastCheckedAt" class="receipt-checked-at">最近回查 {{ lastCheckedAt }}</span>
      </div>

      <p v-if="error" class="error-text receipt-error" data-testid="receipt-error" role="alert">{{ error }}</p>

      <div v-if="loading && !receipts.length" class="receipt-loading" data-testid="receipt-loading">正在回查服务端动作台账…</div>

      <section v-if="receipts.length" class="receipt-timeline" aria-label="动作时间线">
        <article
          v-for="receipt in receipts"
          :key="receipt.seq"
          class="receipt-card"
          :class="{ 'receipt-ok': receipt.ok, 'receipt-bad': !receipt.ok }"
          :data-testid="`receipt-item-${receipt.seq}`"
          :data-ok="String(receipt.ok)"
        >
          <div class="receipt-card-head">
            <span class="receipt-seq">#{{ receipt.seq }}</span>
            <span class="receipt-action" :data-testid="`receipt-action-${receipt.seq}`">{{ receipt.action }}</span>
            <span class="receipt-badge" :class="receipt.ok ? 'badge-ok' : 'badge-bad'" data-testid="receipt-result">
              {{ receipt.ok ? '实际生效' : '业务拒绝' }}
            </span>
            <span class="receipt-time">{{ receipt.created_at }}</span>
          </div>
          <p class="receipt-message">{{ receipt.message }}</p>
          <p class="receipt-transition" :data-testid="`receipt-transition-${receipt.seq}`">
            状态：{{ receipt.status_before || '—' }} → <strong>{{ receipt.status_after || '—' }}</strong>
          </p>
          <p class="receipt-meta">
            回执号 <code data-testid="receipt-id">{{ receipt.receipt_id }}</code>
            <template v-if="receipt.request_id"> · 请求号 <code>{{ receipt.request_id }}</code></template>
          </p>
        </article>
      </section>
      <p v-else-if="!loading && !error" class="receipt-empty" data-testid="receipt-empty">
        该记录暂无动作回执。若刚发起的请求响应丢失，请稍候点「重新回查回执」。
      </p>

      <section v-if="showLinkage" class="linkage-panel" data-testid="linkage-panel">
        <h4>专家鉴定 ↔ 编目依据核对</h4>
        <p v-if="linkageError" class="error-text" data-testid="linkage-error">{{ linkageError }}</p>
        <template v-else-if="linkage">
          <p class="linkage-conclusion" :class="`rec-${linkage.assessment.recommendation}`" data-testid="linkage-conclusion">
            {{ linkage.assessment.conclusion }}
          </p>
          <div class="linkage-flags">
            <span :class="linkage.assessment.first_confirmation_effective ? 'flag-ok' : 'flag-bad'" data-testid="flag-first-confirm">
              第一次确认{{ linkage.assessment.first_confirmation_effective ? '已生效（有回执）' : '未查到生效回执' }}
            </span>
            <span :class="linkage.assessment.withdrawn_after_first ? 'flag-warn' : 'flag-muted'" data-testid="flag-withdrawal">
              {{ linkage.assessment.withdrawn_after_first ? '撤回晚于第一次确认' : '无撤回在后冲突' }}
            </span>
            <span :class="linkage.assessment.can_continue_on_original_basis ? 'flag-ok' : 'flag-bad'" data-testid="flag-continue">
              {{ linkage.assessment.can_continue_on_original_basis ? '可按原依据接续' : '须等补充鉴定' }}
            </span>
          </div>

          <div v-if="linkage.expert_receipts.length" class="linkage-receipts" data-testid="expert-receipt-list">
            <h5>可复查的鉴定动作回执（台账真实记录）</h5>
            <ul class="linkage-receipt-list">
              <li
                v-for="receipt in linkage.expert_receipts"
                :key="`expert-${receipt.seq}`"
                class="linkage-receipt-row"
                :class="{ 'receipt-ok': receipt.ok, 'receipt-bad': !receipt.ok }"
                :data-testid="`expert-receipt-item-${receipt.seq}`"
              >
                <span class="receipt-seq">#{{ receipt.seq }}</span>
                <span class="receipt-action">{{ receipt.action }}</span>
                <span class="receipt-badge" :class="receipt.ok ? 'badge-ok' : 'badge-bad'">
                  {{ receipt.ok ? '实际生效' : '业务拒绝' }}
                </span>
                <span class="receipt-transition">{{ receipt.status_before || '—' }} → {{ receipt.status_after || '—' }}</span>
                <code class="linkage-receipt-id">{{ receipt.receipt_id }}</code>
                <span class="receipt-time">{{ receipt.created_at }}</span>
              </li>
            </ul>
          </div>

          <ul class="check-item-list">
            <li
              v-for="item in linkage.check_items"
              :key="item.key"
              class="check-item"
              :class="`check-${item.status}`"
              :data-testid="`check-item-${item.key}`"
              :data-status="item.status"
            >
              <span class="check-dot" aria-hidden="true">{{ checkMark(item.status) }}</span>
              <span>{{ item.label }}</span>
            </li>
          </ul>

          <div v-if="linkage.expert_orders.length" class="linkage-records">
            <h5>关联鉴定单（古籍编号 {{ linkage.book_no || '—' }}）</h5>
            <table class="linkage-table">
              <thead>
                <tr><th>编号</th><th>领域</th><th>专家</th><th>鉴定结论</th><th>当前状态</th></tr>
              </thead>
              <tbody>
                <tr v-for="order in linkage.expert_orders" :key="order.id" :data-testid="`linkage-expert-${order.id}`">
                  <td>{{ order.id }}</td>
                  <td>{{ order.鉴定领域 || '—' }}</td>
                  <td>{{ order.指派专家 || '—' }}</td>
                  <td>{{ order.鉴定结论 || '待鉴定' }}</td>
                  <td>{{ order.status }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="linkage.catalog_entries.length" class="linkage-records">
            <h5>关联编目条目（古籍编号 {{ linkage.book_no || '—' }}）</h5>
            <table class="linkage-table">
              <thead>
                <tr><th>编号</th><th>分类号</th><th>主题词</th><th>编目员</th><th>审核状态</th></tr>
              </thead>
              <tbody>
                <tr v-for="entry in linkage.catalog_entries" :key="entry.entry_id" :data-testid="`linkage-catalog-${entry.entry_id}`">
                  <td>{{ entry.entry_id }}</td>
                  <td>{{ entry.分类号 || '—' }}</td>
                  <td>{{ entry.主题词 || '—' }}</td>
                  <td>{{ entry.编目员 || '—' }}</td>
                  <td>
                    {{ entry.status }} · {{ entry.audit_label }}
                    <span v-if="entry.audit_confirmed" class="badge-ok">已确认</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <p v-else class="receipt-loading">正在核对鉴定确认回执与接续项…</p>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import { getWorkbenchLinkage, listActionReceipts, moduleMeta } from '@/api/backend-service'
import type { ActionReceipt, EntryRow, LinkageResult, LinkageCheckItem } from '@/data/types'

const props = defineProps<{
  moduleKey: string
  row: EntryRow
}>()

const emit = defineEmits<{ close: [] }>()

const meta = moduleMeta(props.moduleKey)
const showLinkage = props.moduleKey === 'expert' || props.moduleKey === 'catalog'

const receipts = ref<ActionReceipt[]>([])
const linkage = ref<LinkageResult | null>(null)
const loading = ref(false)
const error = ref('')
const linkageError = ref('')
const lastCheckedAt = ref('')

function checkMark(status: LinkageCheckItem['status']): string {
  if (status === 'verified') return '✓'
  if (status === 'blocked') return '✕'
  if (status === 'attention') return '!'
  return '…'
}

async function loadAll(): Promise<void> {
  loading.value = true
  error.value = ''
  linkageError.value = ''
  try {
    const result = await listActionReceipts({ module: props.moduleKey, entryId: Number(props.row.id) })
    receipts.value = result.items
  } catch (err) {
    error.value = err instanceof Error ? err.message : '动作回执读取失败'
  } finally {
    loading.value = false
    lastCheckedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  }

  if (showLinkage) {
    try {
      linkage.value = await getWorkbenchLinkage(props.moduleKey, Number(props.row.id))
    } catch (err) {
      linkageError.value = err instanceof Error ? err.message : '鉴定依据核对失败'
    }
  }
}

void loadAll()
</script>
