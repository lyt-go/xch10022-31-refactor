<template>
  <section class="waybill-panel" :data-testid="`waybill-panel-${side}`">
    <header class="waybill-head">
      <h3>运单送检确认（{{ side === 'soil' ? '采样口' : '实验室口' }}）</h3>
      <span class="waybill-hint">
        同一运单两端核对，只有采样确认与实验室实际接收之后才算双端已确认。
      </span>
    </header>

    <form class="waybill-form" @submit.prevent>
      <label class="filter-item">
        <span>运单号</span>
        <input v-model="waybillNo" data-testid="waybill-no" placeholder="如 U31" />
      </label>
      <label class="filter-item">
        <span>样袋</span>
        <select v-model="sampleId" :data-testid="`waybill-sample-${side}`">
          <option value="">请选择</option>
          <option v-for="row in rows" :key="row.id" :value="String(row.id)">
            #{{ row.id }} · {{ labelOf(row) }}
          </option>
        </select>
      </label>
      <button
        v-for="action in sideActions"
        :key="action"
        class="btn"
        type="button"
        :data-testid="`waybill-action-${side}-${action}`"
        @click="submit(action)"
      >
        {{ action }}
      </button>
      <button class="btn ghost" type="button" data-testid="waybill-lookup" @click="lookup">
        按运单回查
      </button>
    </form>

    <p v-if="message" :class="ok ? 'waybill-ok' : 'error-text'" data-testid="waybill-message">
      {{ message }}
    </p>

    <div v-if="lookupResult" class="waybill-receipts" data-testid="waybill-receipts">
      <p>
        运单 {{ lookupResult.waybill_no }}：{{ lookupResult.found ? lookupResult.entry?.status : '无记录' }}
        <span v-if="lookupResult.found">
          ｜采样口 {{ lookupResult.entry?.采样口状态 }}｜实验室 {{ lookupResult.entry?.实验室状态 }}
        </span>
      </p>
      <p v-if="lookupResult.pending_sides.length" class="waybill-pending" data-testid="waybill-pending-sides">
        仍需补办确认：{{ lookupResult.pending_sides.join('、') }}
      </p>
      <table v-if="lookupResult.receipts.length" class="data-table">
        <thead>
          <tr><th>回执号</th><th>端口</th><th>动作</th><th>样袋</th><th>说明</th></tr>
        </thead>
        <tbody>
          <tr v-for="receipt in lookupResult.receipts" :key="receipt.id">
            <td>{{ receipt.id }}</td>
            <td>{{ receipt.side }}</td>
            <td>{{ receipt.action }}</td>
            <td>{{ receipt.sample_label }}</td>
            <td>{{ receipt.message }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="waybill-pending-list" data-testid="waybill-pending-list">
      <span>待补办确认运单：</span>
      <span v-if="!pendingList.length">无</span>
      <button
        v-for="item in pendingList"
        :key="item.waybill_no"
        class="link"
        type="button"
        @click="fill(item)"
      >
        {{ item.waybill_no }}（{{ item.sample_label }}，待{{ item.pending_sides.join('、') }}）
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { listPendingWaybills, lookupWaybill, submitWaybill } from '@/api/backend-service'
import type { EntryRow, PendingWaybill, WaybillLookup, WaybillSide } from '@/data/types'

const props = defineProps<{ side: WaybillSide; rows: EntryRow[] }>()

const waybillNo = ref('U31')
const sampleId = ref('')
const message = ref('')
const ok = ref(true)
const lookupResult = ref<WaybillLookup | null>(null)
const pendingList = ref<PendingWaybill[]>([])

const sideActions = computed(() =>
  props.side === 'soil'
    ? ['记录收到通知', '确认送检', '重送确认']
    : ['登记接收', '确认接收', '记录结果'],
)

function labelOf(row: EntryRow): string {
  return String(row['样品编号'] || row['送检样品'] || row.status)
}

function fill(item: PendingWaybill) {
  waybillNo.value = item.waybill_no
  sampleId.value = String(item.sample_id)
}

async function submit(action: string) {
  message.value = ''
  try {
    if (!waybillNo.value.trim()) throw new Error('请先填写运单号')
    if (!sampleId.value) throw new Error('请先选择样袋')
    const result = await submitWaybill({
      side: props.side,
      action,
      waybill_no: waybillNo.value.trim(),
      sample_id: Number(sampleId.value),
    })
    ok.value = result.ok
    message.value = result.message
    if (result.receipt) {
      lookupResult.value = await lookupWaybill(result.receipt.waybill_no)
    }
    await refreshPending()
  } catch (error) {
    ok.value = false
    message.value = error instanceof Error ? error.message : '运单确认失败'
  }
}

async function lookup() {
  message.value = ''
  try {
    lookupResult.value = await lookupWaybill(waybillNo.value.trim())
    if (!lookupResult.value.found) {
      message.value = `运单 ${lookupResult.value.waybill_no} 尚无确认记录`
    }
  } catch (error) {
    ok.value = false
    message.value = error instanceof Error ? error.message : '回执读取失败'
  }
}

async function refreshPending() {
  try {
    pendingList.value = await listPendingWaybills(props.side)
  } catch {
    pendingList.value = []
  }
}

watch(() => props.side, refreshPending)
onMounted(refreshPending)
</script>

<style scoped>
.waybill-panel { margin: 12px 0; padding: 12px; background: #fff; border: 1px solid var(--border); border-radius: 8px; }
.waybill-head { display: flex; gap: 12px; align-items: baseline; }
.waybill-head h3 { margin: 0; font-size: 14px; }
.waybill-hint { color: var(--muted); font-size: 12px; }
.waybill-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin: 10px 0; }
.waybill-form select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; }
.waybill-ok { color: #175849; font-size: 12px; }
.waybill-pending { color: #b42318; font-size: 12px; }
.waybill-pending-list { font-size: 12px; color: var(--muted); display: flex; gap: 8px; flex-wrap: wrap; }
</style>
