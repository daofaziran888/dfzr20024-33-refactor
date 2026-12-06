<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div
      v-if="notice"
      class="notice-bar"
      :class="`notice-${notice.kind}`"
      data-testid="action-notice"
      :data-kind="notice.kind"
      role="status"
    >
      <span class="notice-text" data-testid="action-notice-text">{{ notice.text }}</span>
      <button
        class="link"
        type="button"
        data-testid="notice-view-receipt"
        @click="openReceiptById(notice.entryId)"
      >
        查看办理回执
      </button>
      <button class="link notice-close" type="button" data-testid="notice-dismiss" @click="dismissNotice">
        知道了
      </button>
    </div>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            <span class="status-pill" :data-testid="`row-status-${row.id}`">{{ row.status }}</span>
          </td>
          <td class="row-actions">
            <div class="action-buttons">
              <button
                v-for="action in meta.actions"
                :key="action"
                class="link action-btn"
                type="button"
                :data-testid="`action-${row.id}-${action}`"
                :disabled="isActionRunning(Number(row.id), action)"
                @click="runAction(action, row)"
              >
                {{ action }}
              </button>
            </div>
            <button
              class="link receipt-link"
              type="button"
              :data-testid="`receipts-${row.id}`"
              @click="openReceipts(row)"
            >
              办理回执 / 回查
            </button>
            <div class="track-list" :data-testid="`action-tracks-${row.id}`">
              <p
                v-for="track in tracksForRow(row)"
                :key="track.key"
                class="track-line"
                :class="`track-${track.phase}`"
                :data-testid="`action-track-${row.id}-${track.action}`"
                :data-phase="track.phase"
              >
                <span class="track-action">{{ track.action }}</span>
                <span class="track-body">
                  <span class="track-message">{{ track.message || track.transportError || '处理中…' }}</span>
                  <span v-if="track.receiptId" class="track-receipt-id">回执 {{ track.receiptId }}</span>
                  <span v-if="track.phase === 'unknown' && track.reconcileError" class="track-reconcile-error">{{ track.reconcileError }}</span>
                  <span v-if="track.refreshOk === false && track.refreshMessage" class="track-refresh-warn">
                    刷新未完成：{{ track.refreshMessage }}（动作已生效，无需重办）
                  </span>
                </span>
                <button
                  v-if="track.phase === 'unknown'"
                  class="link track-recheck"
                  type="button"
                  :data-testid="`recheck-${row.id}-${track.action}`"
                  :disabled="recheckingKey === track.key"
                  @click="recheckTrack(track)"
                >
                  {{ recheckingKey === track.key ? '回查中…' : '回查回执' }}
                </button>
              </p>
            </div>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="create-cancel" @click="closeCreate">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <ReceiptDialog
      v-if="receiptRow"
      :module-key="meta.key"
      :row="receiptRow"
      @close="closeReceipts"
    />

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text" data-testid="page-error">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import ReceiptDialog from '@/components/ReceiptDialog.vue'
import { useWorkbench } from '@/composables/useWorkbench'

const props = defineProps<{ moduleKey: string }>()

const {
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
  isActionRunning,
  recheckTrack,
} = useWorkbench(props.moduleKey)
</script>
