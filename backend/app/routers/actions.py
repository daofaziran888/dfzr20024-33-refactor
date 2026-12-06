"""动作回执查询接口：响应丢失或页面切换后，按模块/记录/动作/请求号回查真实办理。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.store import store

router = APIRouter(prefix="/api", tags=["动作回执"])


@router.get("/action-receipts")
def list_action_receipts(
    module: str | None = Query(default=None, description="原请求所在模块 key，如 expert"),
    entry_id: int | None = Query(default=None, description="实际记录编号"),
    action: str | None = Query(default=None, description="动作名称，如 提交确认"),
    request_id: str | None = Query(default=None, description="客户端幂等请求编号"),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, object]:
    """按真实生效次序（seq 升序）返回动作回执台账。"""
    items = store.list_receipts(
        module=module,
        entry_id=entry_id,
        action=action,
        request_id=request_id,
        limit=limit,
    )
    return {"items": items, "total": len(items)}


@router.get("/action-receipts/by-request/{request_id}")
def receipt_by_request(request_id: str) -> dict | None:
    """凭一次动作意图的 request_id 回查唯一回执；尚未落库时返回 null。"""
    return store.get_receipt_by_request(request_id)
