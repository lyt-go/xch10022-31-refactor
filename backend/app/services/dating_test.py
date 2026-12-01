"""测年鉴定领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

实验室端的接收、确认和结果录入由运单事务统一处理（`app/services/waybill.py`），
结果只能落到运单实际绑定的样袋确认关系上；测年记录仍按原规则登记和查询。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class DatingTestService(BaseModuleService):
    MODULE = "dating_test"
    ENTITY = "测年记录"
    OPERATION_TERM = "送检测试"
    ACTION_HOLD = None
    LIST_FIELDS = ["送检样品", "测年方法", "测年结果", "误差范围", "置信区间", "检测机构", "检测日期", "备注说明"]
    REQUIRED_FIELDS = ["送检样品", "测年方法", "测年结果"]
    STATUS_ORDER = ["待送检", "已送检", "已出结果", "已确认"]
    ACTION_RULES = {"送检测试": "已送检", "记录结果": "已出结果", "确认年代": "已确认"}
    NEGATIVE_ACTIONS = []

    def pending_receipts(self, waybill_no: str | None = None) -> list[dict[str, Any]]:
        """测年接收：列出实验室仍需补办接收/确认的运单。"""
        from app.services.waybill import LAB_SIDE, pending_confirmation

        return pending_confirmation(side=LAB_SIDE, waybill_no=waybill_no)

    def submit_waybill(self, payload: dict[str, Any]) -> dict[str, Any]:
        from app.services.waybill import submit

        return submit({**payload, "side": "lab"})
