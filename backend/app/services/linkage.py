"""专家鉴定 ↔ 编目扩展 的依据核对服务。

核心问题不是「当前状态是什么」，而是「早先的第一次确认到底有没有实际生效」：
以动作回执台账的单调序号还原真实生效次序，再判断已受理的编目审核
能否按原鉴定依据接续，还是必须等待补充鉴定。
"""
from __future__ import annotations

from typing import Any

from app.store import store
from app.services import service_for

# 各模块的第一阶段确认动作（modules.ts 与各服务 OPERATION_TERM 均为「提交确认」）。
FIRST_CONFIRM_ACTIONS = ("提交确认",)
FINAL_CONFIRM_ACTIONS = ("提交鉴定单", "提交编目条目")
WITHDRAW_ACTION = "撤回记录"

STATUS_AUDIT_LABEL = {
    "草稿": "尚未提交审核",
    "待确认": "审核已受理、尚未确认",
    "已确认": "审核已确认",
    "已撤回": "已撤回",
}


def _receipt_brief(receipt: dict[str, Any] | None) -> dict[str, Any] | None:
    if not receipt:
        return None
    return {
        "seq": receipt["seq"],
        "receipt_id": receipt["receipt_id"],
        "request_id": receipt.get("request_id"),
        "module": receipt["module"],
        "entry_id": receipt["entry_id"],
        "action": receipt["action"],
        "ok": receipt["ok"],
        "message": receipt["message"],
        "status_before": receipt.get("status_before"),
        "status_after": receipt.get("status_after"),
        "created_at": receipt["created_at"],
    }


def build_linkage(module: str, entry_id: int) -> dict[str, Any] | None:
    """汇总同一古籍编号下的鉴定单、编目条目与全部动作回执，给出接续核对结论。"""
    service = service_for(module)
    if service is None:
        return None
    source_entry = service.get_entry(entry_id)
    if source_entry is None:
        return None

    book_no = str(source_entry.get("古籍编号") or "").strip()

    expert_orders = [
        row for row in store.rows("expert")
        if book_no and str(row.get("古籍编号") or "").strip() == book_no
    ]
    catalog_entries = [
        row for row in store.rows("catalog")
        if book_no and str(row.get("古籍编号") or "").strip() == book_no
    ]

    expert_ids = [int(row["id"]) for row in expert_orders]
    catalog_ids = [int(row["id"]) for row in catalog_entries]

    expert_receipts = store.list_receipts(module="expert", entry_ids=expert_ids, limit=500)
    catalog_receipts = store.list_receipts(module="catalog", entry_ids=catalog_ids, limit=500)

    ok_expert = [r for r in expert_receipts if r["ok"]]
    first_confirm = next(
        (r for r in ok_expert if r["action"] in FIRST_CONFIRM_ACTIONS), None
    )
    final_confirm = next(
        (r for r in ok_expert if r["action"] in FINAL_CONFIRM_ACTIONS
        and r["module"] == "expert"), None
    )
    withdrawals = [r for r in ok_expert if r["action"] == WITHDRAW_ACTION]
    withdrawal = withdrawals[-1] if withdrawals else None

    # 编目条目显式挂载的鉴定回执（登记时通过 basis_receipt_id 关联）。
    explicit_basis: dict[str, Any] | None = None
    for catalog_entry in catalog_entries:
        basis_id = catalog_entry.get("basis_receipt_id")
        if basis_id:
            linked = next(
                (r for r in expert_receipts if r["receipt_id"] == basis_id), None
            )
            if linked is None:
                linked = store.get_receipt_by_receipt_id(basis_id)
            if linked is not None:
                explicit_basis = {
                    "catalog_entry_id": int(catalog_entry["id"]),
                    "receipt": _receipt_brief(linked),
                }
                break

    first_effective = first_confirm is not None
    withdrawn_after_first = bool(
        withdrawal and first_confirm and withdrawal["seq"] > first_confirm["seq"]
    )
    # 显式依据若本身是成功的确认回执，同样证明第一次确认生效。
    explicit_confirms = bool(
        explicit_basis
        and explicit_basis["receipt"]["ok"]
        and explicit_basis["receipt"]["action"] in FIRST_CONFIRM_ACTIONS + FINAL_CONFIRM_ACTIONS
    )
    basis_verified = first_effective or explicit_confirms

    check_items: list[dict[str, Any]] = []

    if basis_verified and first_confirm is not None:
        check_items.append({
            "key": "expert-first-confirm-receipt",
            "status": "verified",
            "label": (
                f"第一次「{first_confirm['action']}」已实际生效：回执 {first_confirm['receipt_id']}，"
                f"状态 {first_confirm.get('status_before')}→{first_confirm.get('status_after')}，"
                f"时间 {first_confirm['created_at']}（台账序号 #{first_confirm['seq']}）"
            ),
            "receipt_id": first_confirm["receipt_id"],
        })
    elif explicit_confirms and explicit_basis:
        receipt = explicit_basis["receipt"]
        check_items.append({
            "key": "expert-explicit-basis-receipt",
            "status": "verified",
            "label": (
                f"编目条目显式关联的鉴定回执 {receipt['receipt_id']}（{receipt['action']}，"
                f"{receipt.get('status_before')}→{receipt.get('status_after')}）可复查"
            ),
            "receipt_id": receipt["receipt_id"],
        })
    else:
        check_items.append({
            "key": "expert-first-confirm-missing",
            "status": "blocked",
            "label": "台账中查不到第一次鉴定确认的成功回执，不能凭当前状态猜测其是否生效",
        })

    if withdrawal is not None:
        timing = "晚于" if withdrawn_after_first else "不晚于"
        check_items.append({
            "key": "expert-withdrawal-order",
            "status": "attention" if withdrawn_after_first else "pending",
            "label": (
                f"鉴定单办理过「{WITHDRAW_ACTION}」：回执 {withdrawal['receipt_id']}，"
                f"状态 {withdrawal.get('status_before')}→{withdrawal.get('status_after')}，"
                f"时间 {withdrawal['created_at']}（序号 #{withdrawal['seq']}）；"
                f"撤回次序{timing}第一次确认，需核对撤回原因及鉴定结论是否变化"
            ),
            "receipt_id": withdrawal["receipt_id"],
        })

    catalog_audit = []
    for entry in catalog_entries:
        status = str(entry.get("status") or "")
        entry_receipts = [r for r in catalog_receipts if r["entry_id"] == int(entry["id"])]
        submitted = any(r["ok"] and r["action"] == "提交确认" for r in entry_receipts)
        catalog_audit.append({
            "entry_id": int(entry["id"]),
            "分类号": entry.get("分类号", ""),
            "主题词": entry.get("主题词", ""),
            "编目员": entry.get("编目员", ""),
            "审核人": entry.get("审核人", ""),
            "status": status,
            "audit_label": STATUS_AUDIT_LABEL.get(status, status),
            "audit_accepted": submitted or status in ("待确认", "已确认"),
            "audit_confirmed": status == "已确认",
            "receipt_count": len(entry_receipts),
        })
        if status == "待确认":
            check_items.append({
                "key": f"catalog-audit-accepted-{entry['id']}",
                "status": "pending",
                "label": (
                    f"甲册/编目条目 #{entry['id']}（分类号 {entry.get('分类号') or '—'}）"
                    f"的审核请求已受理、当前状态「{status}」，尚未最终确认"
                ),
                "entry_id": int(entry["id"]),
            })
        elif status == "已确认":
            check_items.append({
                "key": f"catalog-audit-confirmed-{entry['id']}",
                "status": "verified",
                "label": f"编目条目 #{entry['id']} 审核已确认（审核人：{entry.get('审核人') or '—'}）",
                "entry_id": int(entry["id"]),
            })

    if basis_verified:
        can_continue = True
        need_supplement = False
        if withdrawn_after_first:
            recommendation = "continue_with_checks"
            conclusion = (
                f"第一次鉴定确认在撤回之前已实际生效（回执 {first_confirm['receipt_id']}，"
                f"序号 #{first_confirm['seq']}；撤回回执序号 #{withdrawal['seq']}），"
                "真实鉴定结果可凭回执复查。已受理的编目审核可按原依据接续，"
                "但必须附带该确认回执并完成「撤回核对」接续项；若撤回导致原鉴定结论失效，再转补充鉴定。"
            )
        else:
            recommendation = "continue"
            conclusion = (
                f"第一次鉴定确认已有成功回执（{first_confirm['receipt_id']}），"
                "确认实际生效且其后无撤回冲突；已受理编目可按原鉴定依据接续审核。"
            )
        check_items.append({
            "key": "continuation-basis",
            "status": "verified",
            "label": "接续结论：原确认回执可作为编目审核依据，无需仅凭当前状态猜测",
        })
    else:
        can_continue = False
        need_supplement = True
        recommendation = "wait_supplementary"
        conclusion = (
            "未回查到第一次鉴定确认的成功回执（请求可能未到达服务端或被业务拒绝），"
            "而鉴定单当前状态不能证明早先确认是否生效；已受理编目不得按猜测的依据接续，"
            "须等待补充鉴定并取得新的确认回执后再继续审核。"
        )
        check_items.append({
            "key": "supplementary-appraisal",
            "status": "blocked",
            "label": "接续结论：须等补充鉴定，取得可复查的确认回执后再接续编目审核",
        })

    return {
        "source": {
            "module": module,
            "entry_id": int(entry_id),
            "status": source_entry.get("status"),
            "entry": source_entry,
        },
        "book_no": book_no,
        "expert_orders": [
            {
                "id": int(row["id"]),
                "status": row.get("status"),
                "鉴定领域": row.get("鉴定领域", ""),
                "指派专家": row.get("指派专家", ""),
                "鉴定结论": row.get("鉴定结论", ""),
                "完成日期": row.get("完成日期", ""),
                "协调员": row.get("协调员", ""),
                "basis_receipt_id": row.get("basis_receipt_id"),
            }
            for row in expert_orders
        ],
        "catalog_entries": catalog_audit,
        "expert_receipts": [_receipt_brief(r) for r in expert_receipts],
        "catalog_receipts": [_receipt_brief(r) for r in catalog_receipts],
        "first_confirmation": _receipt_brief(first_confirm),
        "final_confirmation": _receipt_brief(final_confirm),
        "withdrawal": _receipt_brief(withdrawal),
        "explicit_basis": explicit_basis,
        "assessment": {
            "first_confirmation_effective": first_effective,
            "basis_verified": basis_verified,
            "withdrawn_after_first": withdrawn_after_first,
            "current_expert_statuses": [row.get("status") for row in expert_orders],
            "can_continue_on_original_basis": can_continue,
            "need_supplementary_appraisal": need_supplement,
            "continuation_check_required": withdrawn_after_first or not basis_verified,
            "recommendation": recommendation,
            "conclusion": conclusion,
        },
        "check_items": check_items,
    }
