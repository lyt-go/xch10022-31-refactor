"""运单送检确认：把土样采集口与测年实验室口的双端确认收拢为同一笔事务。

一张运单（waybill_no）只绑定一个样袋，两端各自确认：

* 采样口（soil）：`记录收到通知`、`确认送检`（重送确认是同一动作的幂等重放）。
* 实验室口（lab）：`登记接收`、`确认接收`、`记录结果`。

运单确认不能落到另一个样袋；实验室没有实际登记接收时不会签出双端已确认；
每一笔确认都落一条可按运单号回查的回执。运单账本、两侧模块记录和回执写在
同一个 SQLite 事务里，应答丢失或服务重启后重复请求只做幂等重放，不重复推进状态。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.store import store

LEDGER = "_waybill_ledger"
RECEIPTS = "_waybill_receipts"

SOIL = "soil_sample_tag"
DATING = "dating_test"

SOIL_SIDE = "soil"
LAB_SIDE = "lab"
SIDES = (SOIL_SIDE, LAB_SIDE)

SOIL_ACTIONS = ("记录收到通知", "登记送检", "确认送检", "重送确认")
LAB_ACTIONS = ("登记接收", "确认接收", "记录结果")

STATUS_NOTIFIED = "采样口已收到通知"
STATUS_SENT = "采样口已登记送检"
STATUS_SOIL_CONFIRMED = "采样口已确认"
STATUS_LAB_RECEIVED = "实验室已接收"
STATUS_LAB_CONFIRMED = "实验室已确认"
STATUS_BOTH_CONFIRMED = "双端已确认"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _find(rows: list[dict[str, Any]], **match: Any) -> dict[str, Any] | None:
    return next(
        (row for row in rows
         if all(row.get(field) == value for field, value in match.items())),
        None,
    )


class _Refused(Exception):
    """事务内的业务拒绝：抛出后整笔回滚，由调用方转成 ok=False 的应答。"""

    def __init__(self, message: str, *, entry: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.entry = entry


def _label(entry: dict[str, Any] | None, sample_id: int) -> str:
    if entry is None:
        return f"#{sample_id}"
    return str(entry.get("样品编号") or f"#{entry['id']}")


def _waybill_entry(waybill: dict[str, Any]) -> dict[str, Any]:
    """运单业务对象，状态字段与工作台记录保持同一种读法。"""
    pending = pending_sides(waybill)
    return {
        "运单号": waybill["waybill_no"],
        "waybill_no": waybill["waybill_no"],
        "样袋": waybill.get("sample_label") or f"#{waybill['sample_id']}",
        "sample_id": waybill["sample_id"],
        "sample_label": waybill.get("sample_label"),
        "采样口状态": waybill.get("soil_status") or "未开始",
        "实验室状态": waybill.get("lab_status") or "未开始",
        "soil_status": waybill.get("soil_status"),
        "lab_status": waybill.get("lab_status"),
        "soil_confirmed": bool(waybill.get("soil_confirmed")),
        "lab_received": bool(waybill.get("lab_received")),
        "lab_confirmed": bool(waybill.get("lab_confirmed")),
        "双端已确认": waybill.get("status") == STATUS_BOTH_CONFIRMED,
        "pending_sides": pending,
        "status": waybill.get("status") or "未开始",
        "pending": bool(pending),
        "updated_at": waybill.get("updated_at"),
    }


def pending_sides(waybill: dict[str, Any] | None) -> list[str]:
    """列出运单上仍需补办确认的一方。"""
    if waybill is None:
        return [SOIL_SIDE, LAB_SIDE]
    pending = []
    if not waybill.get("soil_confirmed"):
        pending.append(SOIL_SIDE)
    if not waybill.get("lab_confirmed"):
        pending.append(LAB_SIDE)
    return pending


def _issue(records: dict[str, Any], waybill: dict[str, Any], side: str,
           action: str, message: str) -> dict[str, Any]:
    """在事务内为运单落一条确认回执；同端同动作只保留最早一条。"""
    receipts = records[RECEIPTS]
    existing = _find(receipts, waybill_no=waybill["waybill_no"], side=side, action=action) \
        if action != "记录结果" else None
    if existing is not None:
        return existing
    receipt = {
        "id": _next_id(receipts),
        "运单号": waybill["waybill_no"],
        "waybill_no": waybill["waybill_no"],
        "side": side,
        "action": action,
        "sample_id": waybill["sample_id"],
        "sample_label": waybill.get("sample_label"),
        "status": waybill["status"],
        "message": message,
        "created_at": waybill["updated_at"],
    }
    receipts.append(receipt)
    return receipt


def _replay(receipt: dict[str, Any], waybill: dict[str, Any]) -> dict[str, Any]:
    """重复请求命中原回执：不推进任何状态，回执保持首次的原文。

    应答里的说明按运单当前状态重述一遍，避免把已经完成的运单说成还在等待。
    """
    entry = _waybill_entry(waybill)
    if entry["双端已确认"]:
        message = f"运单 {waybill['waybill_no']} 双端已确认，重复请求未重复落账"
    else:
        waiting = "、".join("采样口" if side == SOIL_SIDE else "实验室口"
                            for side in entry["pending_sides"])
        message = f"运单 {waybill['waybill_no']} {receipt['action']} 已落账，仍待{waiting}确认"
    return {"ok": True, "message": message, "entry": entry,
            "receipt": receipt, "replayed": True}


def _bind(records: dict[str, Any], waybill_no: str, sample_id: int,
          sample_label: str) -> dict[str, Any]:
    """把运单绑定到唯一一个样袋；同一运单不能落到另一个样袋。"""
    ledger = records[LEDGER]
    waybill = _find(ledger, waybill_no=waybill_no)
    if waybill is None:
        waybill = {
            "运单号": waybill_no,
            "waybill_no": waybill_no,
            "sample_id": sample_id,
            "sample_label": sample_label,
            "soil_status": None,
            "lab_status": None,
            "status": "未开始",
            "soil_confirmed": False,
            "lab_received": False,
            "lab_confirmed": False,
            "lab_entry_id": None,
            "created_at": _now(),
            "updated_at": _now(),
        }
        ledger.append(waybill)
        return waybill
    if waybill["sample_id"] != sample_id:
        raise _Refused(
            f"运单 {waybill_no} 已绑定样袋 {waybill.get('sample_label') or waybill['sample_id']}，"
            "不能落到另一个样袋",
            entry=_waybill_entry(waybill),
        )
    return waybill


def _touch(waybill: dict[str, Any], **fields: Any) -> None:
    waybill.update(fields)
    waybill["updated_at"] = _now()


def _resample_waybill_status(waybill: dict[str, Any]) -> None:
    """按两端确认情况刷新整张运单的状态，只有两端都确认才是双端已确认。"""
    if waybill.get("soil_confirmed") and waybill.get("lab_confirmed"):
        waybill["status"] = STATUS_BOTH_CONFIRMED
    elif waybill.get("lab_confirmed"):
        waybill["status"] = STATUS_LAB_CONFIRMED
    elif waybill.get("soil_confirmed"):
        waybill["status"] = STATUS_SOIL_CONFIRMED
    elif waybill.get("lab_received"):
        waybill["status"] = STATUS_LAB_RECEIVED
    elif waybill.get("soil_status"):
        waybill["status"] = waybill["soil_status"]
    else:
        waybill["status"] = "未开始"


def _resolve_soil(records: dict[str, Any], sample_id: int,
                  values: dict[str, Any]) -> dict[str, Any]:
    entry = _find(records[SOIL], id=sample_id)
    if entry is not None:
        return entry
    if not values:
        raise _Refused(f"土样档案 {sample_id} 不存在，请先登记样品")
    from app.services.soil_sample_tag import SoilSampleTagService

    entry, missing = SoilSampleTagService()._create_entry(values)
    if missing:
        raise _Refused(f"缺少必填字段：{'、'.join(missing)}")
    # 请求里引用的样袋号就是运单绑定号，新建记录沿用同一个号，避免确认落到别的 id。
    entry["id"] = sample_id
    return entry


def _dating_for(records: dict[str, Any], sample_label: str) -> dict[str, Any] | None:
    """按实际的样袋确认关系找测年记录，而不是按客户端另报的样品名。"""
    return _find(records[DATING], 送检样品=sample_label)


def _resolve_dating(records: dict[str, Any], sample_label: str,
                    values: dict[str, Any], *, create: bool) -> dict[str, Any] | None:
    """让结果录入落到实际样袋的测年记录；缺记录时按原登记规则补一条。"""
    dating = _dating_for(records, sample_label)
    if dating is not None:
        return dating
    if not create:
        return None
    from app.services.dating_test import DatingTestService

    merged = dict(values)
    merged["送检样品"] = sample_label
    dating, missing = DatingTestService()._create_entry(merged)
    if missing:
        raise _Refused(f"缺少必填字段：{'、'.join(missing)}")
    return dating


def _submit_soil(records: dict[str, Any], waybill_no: str, sample_id: int,
                 action: str, values: dict[str, Any]) -> dict[str, Any]:
    entry = _resolve_soil(records, sample_id, values)
    label = _label(entry, entry["id"])
    waybill = _bind(records, waybill_no, entry["id"], label)

    if action == "记录收到通知":
        receipt = _find(records[RECEIPTS], waybill_no=waybill_no, side=SOIL_SIDE, action=action)
        if receipt is not None:
            return _replay(receipt, waybill)
        _touch(waybill, soil_status=STATUS_NOTIFIED)
        _resample_waybill_status(waybill)
        message = f"运单 {waybill_no} 已记录样袋 {label} 收到通知"
    elif action == "登记送检":
        receipt = _find(records[RECEIPTS], waybill_no=waybill_no, side=SOIL_SIDE, action=action)
        if receipt is not None:
            return _replay(receipt, waybill)
        _touch(waybill, soil_status=STATUS_SENT)
        _resample_waybill_status(waybill)
        message = f"运单 {waybill_no} 已登记样袋 {label} 送检"
    else:  # 确认送检 / 重送确认
        receipt = _find(records[RECEIPTS], waybill_no=waybill_no, side=SOIL_SIDE,
                        action="确认送检")
        if receipt is not None and waybill.get("soil_confirmed"):
            return _replay(receipt, waybill)
        if entry.get("status") == "已分析":
            raise _Refused(f"样袋 {label} 已分析完成，不能再签出送检确认",
                           entry=_waybill_entry(waybill))
        _touch(waybill, soil_confirmed=True, soil_status=STATUS_SOIL_CONFIRMED)
        _resample_waybill_status(waybill)
        entry["status"] = "已送检"
        entry["pending"] = waybill.get("status") != STATUS_BOTH_CONFIRMED
        message = f"运单 {waybill_no} 采样口已确认样袋 {label} 送检"
        if waybill.get("lab_confirmed"):
            message += "，实验室已确认，双端确认完成"

    receipt = _issue(records, waybill, SOIL_SIDE, "确认送检" if action in
                     ("确认送检", "重送确认") else action, message)
    return {"ok": True, "message": message, "entry": _waybill_entry(waybill),
            "receipt": receipt, "replayed": False}


def _resolve_lab_target(records: dict[str, Any], waybill_no: str,
                        sample_id: int) -> tuple[dict[str, Any] | None, int, str]:
    """确认本次实验室请求指向的样袋；运单已绑定后只能操作原样袋。"""
    waybill = _find(records[LEDGER], waybill_no=waybill_no)
    if waybill is not None:
        if waybill["sample_id"] != sample_id:
            raise _Refused(
                f"运单 {waybill_no} 已绑定样袋 {waybill.get('sample_label') or waybill['sample_id']}，"
                "不能落到另一个样袋",
                entry=_waybill_entry(waybill),
            )
        return waybill, waybill["sample_id"], waybill.get("sample_label") or f"#{sample_id}"
    return None, sample_id, _label(_find(records[SOIL], id=sample_id), sample_id)


def _submit_lab(records: dict[str, Any], waybill_no: str, sample_id: int,
                action: str, values: dict[str, Any],
                dating_id: int | None = None) -> dict[str, Any]:
    waybill, target_id, label = _resolve_lab_target(records, waybill_no, sample_id)

    if action == "记录结果":
        if waybill is None:
            raise _Refused(f"运单 {waybill_no} 尚不存在，实验室不能登记结果")
        if not waybill.get("lab_received"):
            raise _Refused(f"运单 {waybill_no} 实验室尚未实际接收，不能登记结果",
                           entry=_waybill_entry(waybill))
        if dating_id is not None and waybill.get("lab_entry_id") not in (None, dating_id):
            raise _Refused(
                f"运单 {waybill_no} 的结果只能记在绑定的样袋 "
                f"{waybill.get('sample_label')} 上，不能入账到测年记录 {dating_id}",
                entry=_waybill_entry(waybill),
            )
        dating = _find(records[DATING], id=waybill.get("lab_entry_id")) \
            if waybill.get("lab_entry_id") is not None else None
        if dating is None and dating_id is not None:
            dating = _find(records[DATING], id=dating_id)
        if dating is None:
            dating = _dating_for(records, waybill["sample_label"])
        if dating is None:
            dating = _resolve_dating(records, waybill["sample_label"], values, create=True)
        if dating is None:
            raise _Refused(f"缺少测年记录，无法登记样袋 {label} 的结果",
                           entry=_waybill_entry(waybill))
        if dating.get("送检样品") != waybill["sample_label"]:
            raise _Refused(
                f"测年记录 {dating['id']} 不是运单 {waybill_no} 绑定的样袋，不能入账",
                entry=_waybill_entry(waybill),
            )
        from app.services.dating_test import DatingTestService

        allowed = {field: values.get(field) for field in DatingTestService.LIST_FIELDS
                   if values.get(field) is not None}
        allowed["送检样品"] = waybill["sample_label"]
        dating.update(allowed)
        dating["status"] = "已出结果"
        dating["pending"] = True
        waybill["lab_entry_id"] = dating["id"]
        _touch(waybill)
        message = f"运单 {waybill_no} 已登记样袋 {label} 的测年结果"
        anchored = _issue(records, waybill, LAB_SIDE, action, message)
        return {"ok": True, "message": message, "entry": _waybill_entry(waybill),
                "receipt": anchored, "dating": dating, "replayed": False}

    if action == "登记接收":
        if waybill is None:
            waybill = _bind(records, waybill_no, target_id, label)
        receipt = _find(records[RECEIPTS], waybill_no=waybill_no, side=LAB_SIDE, action=action)
        if receipt is not None and waybill.get("lab_received"):
            return _replay(receipt, waybill)
        if waybill.get("lab_confirmed"):
            raise _Refused(f"运单 {waybill_no} 实验室已确认接收，不能再改回待接收",
                           entry=_waybill_entry(waybill))
        # 接收本身只登记实物；测年记录可以等到结果录入时按原登记规则补建。
        dating = _resolve_dating(records, waybill["sample_label"], values, create=False)
        _touch(waybill, lab_received=True, lab_status=STATUS_LAB_RECEIVED,
               lab_entry_id=dating["id"] if dating else None)
        _resample_waybill_status(waybill)
        if dating is not None and dating.get("status") in ("待送检", "待接收"):
            dating["status"] = "已送检"
            dating["pending"] = True
        message = f"运单 {waybill_no} 实验室已实际接收样袋 {label}"
        receipt = _issue(records, waybill, LAB_SIDE, action, message)
        return {"ok": True, "message": message, "entry": _waybill_entry(waybill),
                "receipt": receipt, "dating": dating, "replayed": False}

    # 确认接收
    if waybill is None:
        raise _Refused(f"运单 {waybill_no} 尚不存在，实验室不能确认接收")
    if not waybill.get("lab_received"):
        raise _Refused(
            f"运单 {waybill_no} 实验室尚未实际登记接收，不能签出双端已确认",
            entry=_waybill_entry(waybill),
        )
    receipt = _find(records[RECEIPTS], waybill_no=waybill_no, side=LAB_SIDE, action=action)
    if receipt is not None and waybill.get("lab_confirmed"):
        return _replay(receipt, waybill)
    dating = _find(records[DATING], id=waybill.get("lab_entry_id")) \
        if waybill.get("lab_entry_id") is not None else _dating_for(records, waybill["sample_label"])
    if dating is not None and dating.get("送检样品") != waybill["sample_label"]:
        raise _Refused(f"运单 {waybill_no} 的实验室记录不是绑定的样袋，不能确认",
                       entry=_waybill_entry(waybill))
    _touch(waybill, lab_confirmed=True, lab_status=STATUS_BOTH_CONFIRMED
           if waybill.get("soil_confirmed") else STATUS_LAB_CONFIRMED)
    _resample_waybill_status(waybill)
    if waybill.get("soil_confirmed"):
        message = f"运单 {waybill_no} 实验室已确认接收样袋 {label}，双端确认完成"
    else:
        message = f"运单 {waybill_no} 实验室已确认样袋 {label}，等待采样口确认"
    receipt = _issue(records, waybill, LAB_SIDE, action, message)
    return {"ok": True, "message": message, "entry": _waybill_entry(waybill),
            "receipt": receipt, "dating": dating, "replayed": False}


def submit(payload: dict[str, Any]) -> dict[str, Any]:
    """两端统一入口：按 side 与 action 分派，整笔事务写入两侧模块与回执。"""
    side = str(payload.get("side") or "").strip()
    action = str(payload.get("action") or "").strip()
    waybill_no = str(payload.get("waybill_no") or "").strip()
    values = dict(payload.get("values") or {})
    if side not in SIDES:
        return _fail(f"未知端口：{side}")
    if not waybill_no:
        return _fail("缺少运单号")
    allowed = SOIL_ACTIONS if side == SOIL_SIDE else LAB_ACTIONS
    if action not in allowed:
        return _fail(f"动作「{action}」不属于{'采样口' if side == SOIL_SIDE else '实验室口'}可执行范围")
    sample_id = payload.get("sample_id")
    if sample_id is None and payload.get("sample_label"):
        sample_id = payload["sample_label"]
    try:
        with store.transaction(SOIL, DATING, LEDGER, RECEIPTS) as records:
            resolved = _resolve_sample_id(records, sample_id)
            if resolved is None:
                return _fail("缺少可核对的样袋编号", waybill_no)
            if side == SOIL_SIDE:
                return _submit_soil(records, waybill_no, resolved, action, values)
            return _submit_lab(records, waybill_no, resolved, action, values,
                               dating_id=payload.get("dating_id"))
    except _Refused as refused:
        return {"ok": False, "message": refused.message, "entry": refused.entry,
                "receipt": None, "replayed": False}


def _fail(message: str, waybill_no: str = "") -> dict[str, Any]:
    return {"ok": False, "message": message, "entry": None, "receipt": None,
            "replayed": False, "waybill_no": waybill_no}


def _resolve_sample_id(records: dict[str, Any], sample_id: Any) -> int | None:
    if sample_id is None or sample_id == "":
        return None
    if isinstance(sample_id, dict):
        sample_id = sample_id.get("id") or sample_id.get("样品编号")
    try:
        return int(sample_id)
    except (TypeError, ValueError):
        # 也接受样品编号（如 SAMPLE-0001）作为样袋引用。
        found = _find(records[SOIL], 样品编号=str(sample_id))
        return int(found["id"]) if found is not None else None


def record_result(payload: dict[str, Any]) -> dict[str, Any]:
    """实验室结果录入的便捷入口：使用运单实际绑定的样袋确认关系。"""
    return submit({**payload, "side": LAB_SIDE, "action": "记录结果"})


def lookup(waybill_no: str) -> dict[str, Any]:
    """按原运单回查：两端状态、已出具的确认回执与仍需补办确认的一方。"""
    waybill_no = (waybill_no or "").strip()
    with store.transaction(SOIL, DATING, LEDGER, RECEIPTS) as records:
        waybill = _find(records[LEDGER], waybill_no=waybill_no)
        receipts = [receipt for receipt in records[RECEIPTS]
                    if receipt.get("waybill_no") == waybill_no]
        if waybill is None:
            return {"ok": True, "waybill_no": waybill_no, "found": False, "entry": None,
                    "receipts": receipts, "pending_sides": [SOIL_SIDE, LAB_SIDE],
                    "sample": None, "dating": None}
        sample = _find(records[SOIL], id=waybill["sample_id"])
        dating = (_find(records[DATING], id=waybill["lab_entry_id"])
                  if waybill.get("lab_entry_id") is not None else None)
        return {
            "ok": True,
            "waybill_no": waybill_no,
            "found": True,
            "entry": _waybill_entry(waybill),
            "receipts": receipts,
            "pending_sides": pending_sides(waybill),
            "sample": sample,
            "dating": dating,
        }


def receipts_for(waybill_no: str) -> list[dict[str, Any]]:
    with store.transaction(RECEIPTS) as records:
        return [receipt for receipt in records[RECEIPTS]
                if receipt.get("waybill_no") == (waybill_no or "").strip()]


def pending_confirmation(*, side: str | None = None,
                         waybill_no: str | None = None) -> list[dict[str, Any]]:
    """列出仍需补办确认的运单，供测年接收与采样重试识别。"""
    with store.transaction(SOIL, DATING, LEDGER, RECEIPTS) as records:
        rows = []
        for waybill in records[LEDGER]:
            if waybill.get("status") == STATUS_BOTH_CONFIRMED:
                continue
            if waybill_no and waybill["waybill_no"] != waybill_no:
                continue
            sides = pending_sides(waybill)
            if side:
                if side not in sides:
                    continue
                sides = [side]
            rows.append({
                "运单号": waybill["waybill_no"],
                "waybill_no": waybill["waybill_no"],
                "sample_id": waybill["sample_id"],
                "sample_label": waybill.get("sample_label"),
                "status": waybill.get("status") or "未开始",
                "pending_sides": sides,
            })
        return rows
