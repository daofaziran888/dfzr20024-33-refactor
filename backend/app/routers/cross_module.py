"""跨模块路由：dag-graph、job-timeline、模糊匹配等横向功能。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.book import BookService
from app.services.lend import LendService
from app.services.linkage import build_linkage
from app.services.publish import PublishService
from app.services.restore import RestoreService
from app.services.transcript import TranscriptService

router = APIRouter(prefix="/api", tags=["跨模块"])

publish_svc = PublishService()
restore_svc = RestoreService()
lend_svc = LendService()
transcript_svc = TranscriptService()
book_svc = BookService()


@router.get("/dag/publish")
def publish_dag():
    """数字发布流程DAG图数据。"""
    return publish_svc.dag_graph()


@router.get("/timeline/restore")
def restore_timeline():
    """修复工序时间线。"""
    return restore_svc.job_timeline()


@router.get("/timeline/lend")
def lend_timeline():
    """调阅记录时间线。"""
    return lend_svc.lend_timeline()


@router.get("/cross/search/transcript")
def search_transcript(q: str = Query(default="", description="模糊搜索关键词"), limit: int = Query(default=20)):
    """释读记录模糊匹配搜索。"""
    return transcript_svc.fuzzy_search(q, limit)


@router.get("/cross/books/confirmed")
def list_confirmed_books():
    """已确认的古籍列表，供其他模块引用。"""
    return book_svc.cross_module_snapshot()


@router.get("/cross/snapshot")
def cross_snapshot():
    """全局跨模块快照：各模块总数与状态分布。"""
    from app.store import store
    modules = {}
    for key in store.module_names():
        rows = store.rows(key)
        modules[key] = {
            "total": len(rows),
            "confirmed": sum(1 for r in rows if r.get("status") == "已确认"),
            "pending": sum(1 for r in rows if r.get("pending")),
            "abnormal": sum(1 for r in rows if r.get("abnormal")),
        }
    return {"modules": modules}


@router.get("/cross/linkage")
def cross_linkage(
    module: str = Query(..., description="来源页面模块 key：expert 或 catalog"),
    entry_id: int = Query(..., description="来源页面的实际记录编号"),
):
    """专家鉴定 ↔ 编目扩展 依据核对：回查第一次确认回执并给出接续核对项。"""
    linkage = build_linkage(module, entry_id)
    if linkage is None:
        raise HTTPException(status_code=404, detail=f"模块 {module} 的记录 {entry_id} 不存在")
    return linkage