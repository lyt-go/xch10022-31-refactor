"""土样采集领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

送检确认由运单事务统一处理（`app/services/waybill.py`）：样品仍按原规则登记和查询，
`确认送检` 会走运单账本，与实验室端在同一笔事务里核对。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class SoilSampleTagService(BaseModuleService):
    MODULE = "soil_sample_tag"
    ENTITY = "土样档案"
    OPERATION_TERM = "登记样品"
    ACTION_HOLD = None
    LIST_FIELDS = ["样品编号", "取样探方", "取样层位", "取样目的", "取样方法", "取样人", "取样日期", "备注说明"]
    REQUIRED_FIELDS = ["样品编号", "取样探方", "取样层位"]
    STATUS_ORDER = ["待取样", "已取样", "已送检", "已分析"]
    ACTION_RULES = {"登记样品": "已取样", "送检分析": "已送检", "记录结果": "已分析"}
    NEGATIVE_ACTIONS = []

    def retry_confirmation(self, waybill_no: str | None = None) -> list[dict[str, Any]]:
        """采样重试：列出采样口仍需补办确认的运单。"""
        from app.services.waybill import SOIL_SIDE, pending_confirmation

        return pending_confirmation(side=SOIL_SIDE, waybill_no=waybill_no)

    def submit_waybill(self, payload: dict[str, Any]) -> dict[str, Any]:
        from app.services.waybill import submit

        return submit({**payload, "side": "soil"})
