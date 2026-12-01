import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  OverviewResult,
  PageResult,
  PendingWaybill,
  WaybillLookup,
  WaybillResult,
  WaybillSide,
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
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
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

export type WaybillRequest = {
  side: WaybillSide
  action: string
  waybill_no: string
  sample_id?: number | string
  sample_label?: string
  dating_id?: number
  values?: Record<string, string>
}

export async function submitWaybill(payload: WaybillRequest): Promise<WaybillResult> {
  const response = await request('/api/waybill', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function lookupWaybill(waybillNo: string): Promise<WaybillLookup> {
  const response = await request(`/api/waybill/${encodeURIComponent(waybillNo)}/receipts`)
  if (!response.ok) throw new Error('确认回执读取失败')
  return await response.json()
}

export async function listPendingWaybills(side?: WaybillSide): Promise<PendingWaybill[]> {
  const query = side ? `?side=${side}` : ''
  const response = await request(`/api/waybill/pending${query}`)
  if (!response.ok) throw new Error('待办确认读取失败')
  const payload: { items: PendingWaybill[] } = await response.json()
  return payload.items
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
