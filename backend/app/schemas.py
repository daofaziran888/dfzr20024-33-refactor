"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    # 动作回执：服务端台账中该次动作的真实记录（含单调序号与状态前后值）。
    receipt: dict[str, Any] | None = None
    # True 表示本次请求命中了相同 request_id 的已执行回执，未重复办理。
    replayed: bool = False


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None
    # 登记时显式关联的鉴定确认回执编号（专家鉴定 -> 编目依据）。
    basis_receipt_id: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 客户端为一次动作意图生成的幂等编号；响应丢失后凭它回查同一条回执。
    request_id: str | None = None
