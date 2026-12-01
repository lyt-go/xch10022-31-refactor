/** 工作台的记录、分页结果与操作回执，以及运单送检确认的请求/回执。 */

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

export type ActionResult = {
  ok: boolean
  message: string
}

export type WaybillSide = 'soil' | 'lab'

export type WaybillReceipt = {
  id: number
  运单号: string
  waybill_no: string
  side: WaybillSide
  action: string
  sample_id: number
  sample_label: string | null
  status: string
  message: string
  created_at: string
}

export type WaybillEntry = {
  运单号: string
  waybill_no: string
  样袋: string
  sample_id: number
  采样口状态: string
  实验室状态: string
  soil_confirmed: boolean
  lab_received: boolean
  lab_confirmed: boolean
  双端已确认: boolean
  pending_sides: WaybillSide[]
  status: string
  pending: boolean
}

export type WaybillResult = {
  ok: boolean
  message: string
  entry: WaybillEntry | null
  receipt: WaybillReceipt | null
  replayed?: boolean
  dating?: EntryRow | null
}

export type WaybillLookup = {
  ok: boolean
  waybill_no: string
  found: boolean
  entry: WaybillEntry | null
  receipts: WaybillReceipt[]
  pending_sides: WaybillSide[]
  sample: EntryRow | null
  dating: EntryRow | null
}

export type PendingWaybill = {
  运单号: string
  waybill_no: string
  sample_id: number
  sample_label: string | null
  status: string
  pending_sides: WaybillSide[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
