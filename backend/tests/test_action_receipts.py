"""动作回执台账与专家鉴定-编目依据核对测试。

覆盖任务场景：
- 动作响应丢失后可凭 request_id 回查真实回执；
- 相同 request_id 重放返回原回执，不重复办理；
- 撤回后仍能确定早先确认是否实际生效，并按台账序号还原生效次序；
- 业务拒绝仍返回真实原因并留痕；
- 编目审核可凭鉴定确认回执/接续核对项判断能否按原依据接续。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import uuid

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _unique_book() -> str:
    return f"BK-RCPT-{uuid.uuid4().hex[:8]}"


def _create_expert(book_no: str | None = None) -> dict:
    book_no = book_no or _unique_book()
    resp = client.post("/api/expert", json={
        "values": {
            "古籍编号": book_no,
            "鉴定领域": "纸张年代",
            "指派专家": "赵研究员",
            "鉴定结论": "竹纸，符合南宋刻本纸张特征",
            "协调员": "陈助理",
        }
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True, data
    return data["entry"]


def _create_catalog(book_no: str, **overrides) -> dict:
    values = {
        "古籍编号": book_no,
        "分类号": "B94-03",
        "主题词": "大般若经|甲册|宋刻本",
        "摘要": "甲册，依鉴定确认结果编目",
        "编目员": "刘编辑",
    }
    values.update(overrides)
    resp = client.post("/api/catalog", json={"values": values})
    data = resp.json()
    assert data["ok"] is True, data
    return data["entry"]


def test_action_response_carries_real_receipt():
    """动作响应在既有 {ok,message,entry} 契约上附加可复查回执。"""
    entry = _create_expert()
    request_id = f"req-{uuid.uuid4()}"
    resp = client.post(
        f"/api/expert/{entry['id']}/actions",
        json={"action": "提交确认", "request_id": request_id},
    )
    data = resp.json()
    assert data["ok"] is True
    assert data["entry"]["status"] == "待确认"
    receipt = data["receipt"]
    assert receipt is not None
    assert receipt["module"] == "expert"
    assert receipt["entry_id"] == entry["id"]
    assert receipt["action"] == "提交确认"
    assert receipt["ok"] is True
    assert receipt["status_before"] == "草稿"
    assert receipt["status_after"] == "待确认"
    assert receipt["request_id"] == request_id
    assert receipt["receipt_id"] and receipt["seq"] > 0

    got = client.get(f"/api/action-receipts/by-request/{request_id}").json()
    assert got["receipt_id"] == receipt["receipt_id"]
    assert got["seq"] == receipt["seq"]


def test_lost_response_reconcile_and_idempotent_replay():
    """丢失响应后凭 request_id 回查；重放只返回原回执，不新增台账记录。"""
    entry = _create_expert()
    request_id = f"req-{uuid.uuid4()}"

    first = client.post(
        f"/api/expert/{entry['id']}/actions",
        json={"action": "提交确认", "request_id": request_id},
    ).json()
    original_seq = first["receipt"]["seq"]
    original_id = first["receipt"]["receipt_id"]

    # 模拟响应丢失：客户端没有拿到 POST 响应，只能回查。
    reconciled = client.get(
        f"/api/action-receipts/by-request/{request_id}"
    ).json()
    assert reconciled["ok"] is True
    assert reconciled["status_after"] == "待确认"

    # 用同一 request_id 重试：幂等返回原回执。
    replay = client.post(
        f"/api/expert/{entry['id']}/actions",
        json={"action": "提交确认", "request_id": request_id},
    ).json()
    assert replay["replayed"] is True
    assert replay["receipt"]["receipt_id"] == original_id
    assert replay["receipt"]["seq"] == original_seq
    assert replay["entry"]["status"] == "待确认"

    listing = client.get(
        f"/api/action-receipts?module=expert&entry_id={entry['id']}"
    ).json()
    request_receipts = [r for r in listing["items"] if r["request_id"] == request_id]
    assert len(request_receipts) == 1


def test_confirmation_survives_later_withdrawal_in_ledger_order():
    """撤回之后，早先确认仍可凭回执证明生效，且序号体现真实次序。"""
    book_no = _unique_book()
    expert = _create_expert(book_no)
    confirm_req = f"req-{uuid.uuid4()}"

    confirm = client.post(
        f"/api/expert/{expert['id']}/actions",
        json={"action": "提交确认", "request_id": confirm_req},
    ).json()
    assert confirm["ok"] is True
    confirm_seq = confirm["receipt"]["seq"]

    # 另一办理人随后撤回原鉴定单。
    withdraw = client.post(
        f"/api/expert/{expert['id']}/actions",
        json={"action": "撤回记录", "request_id": f"req-{uuid.uuid4()}"},
    ).json()
    assert withdraw["ok"] is True
    withdraw_seq = withdraw["receipt"]["seq"]
    assert withdraw_seq > confirm_seq

    # 当前记录状态已是已撤回。
    current = client.get(f"/api/expert/{expert['id']}").json()
    assert current["status"] == "已撤回"

    # 但早先确认回执依然可查，且明确早于撤回。
    history = client.get(
        f"/api/action-receipts?module=expert&entry_id={expert['id']}"
    ).json()["items"]
    actions = [(r["seq"], r["action"], r["ok"]) for r in history]
    assert (confirm_seq, "提交确认", True) in actions
    assert (withdraw_seq, "撤回记录", True) in actions
    first_confirm = next(r for r in history if r["action"] == "提交确认")
    withdrawal = next(r for r in history if r["action"] == "撤回记录")
    assert first_confirm["seq"] < withdrawal["seq"]
    assert first_confirm["status_after"] == "待确认"


def test_catalog_linkage_continue_with_checks_after_withdrawal():
    """编目条目已受理审核时，可凭鉴定回执接续，并得到撤回核对项。"""
    book_no = _unique_book()
    expert = _create_expert(book_no)
    confirm = client.post(
        f"/api/expert/{expert['id']}/actions",
        json={"action": "提交确认", "request_id": f"req-{uuid.uuid4()}"},
    ).json()
    confirm_receipt_id = confirm["receipt"]["receipt_id"]

    catalog = _create_catalog(book_no)
    submit = client.post(
        f"/api/catalog/{catalog['id']}/actions",
        json={"action": "提交确认", "request_id": f"req-{uuid.uuid4()}"},
    ).json()
    assert submit["entry"]["status"] == "待确认"

    # 鉴定单之后被撤回。
    client.post(
        f"/api/expert/{expert['id']}/actions",
        json={"action": "撤回记录", "request_id": f"req-{uuid.uuid4()}"},
    )

    linkage = client.get(
        f"/api/cross/linkage?module=catalog&entry_id={catalog['id']}"
    ).json()
    assessment = linkage["assessment"]
    assert assessment["first_confirmation_effective"] is True
    assert assessment["withdrawn_after_first"] is True
    assert assessment["can_continue_on_original_basis"] is True
    assert assessment["need_supplementary_appraisal"] is False
    assert assessment["recommendation"] == "continue_with_checks"
    assert linkage["first_confirmation"]["receipt_id"] == confirm_receipt_id

    keys = {item["key"] for item in linkage["check_items"]}
    assert "expert-first-confirm-receipt" in keys
    assert "expert-withdrawal-order" in keys
    assert any(key.startswith("catalog-audit-accepted-") for key in keys)
    assert "continuation-basis" in keys

    # 专家页面反向也能看到待审编目与同一结论。
    reverse = client.get(
        f"/api/cross/linkage?module=expert&entry_id={expert['id']}"
    ).json()
    assert reverse["assessment"]["can_continue_on_original_basis"] is True
    assert any(c["entry_id"] == catalog["id"] for c in reverse["catalog_entries"])


def test_linkage_requires_supplement_without_confirmation_receipt():
    """没有第一次确认成功回执时，不得凭当前状态猜测，结论为等待补充鉴定。"""
    book_no = _unique_book()
    expert = _create_expert(book_no)
    # 直接撤回一张从未确认的鉴定单。
    client.post(
        f"/api/expert/{expert['id']}/actions",
        json={"action": "撤回记录", "request_id": f"req-{uuid.uuid4()}"},
    )
    catalog = _create_catalog(book_no)
    client.post(
        f"/api/catalog/{catalog['id']}/actions",
        json={"action": "提交确认", "request_id": f"req-{uuid.uuid4()}"},
    )

    linkage = client.get(
        f"/api/cross/linkage?module=catalog&entry_id={catalog['id']}"
    ).json()
    assessment = linkage["assessment"]
    assert assessment["first_confirmation_effective"] is False
    assert assessment["basis_verified"] is False
    assert assessment["can_continue_on_original_basis"] is False
    assert assessment["need_supplementary_appraisal"] is True
    assert assessment["recommendation"] == "wait_supplementary"
    assert any(item["key"] == "supplementary-appraisal" for item in linkage["check_items"])


def test_business_rejection_keeps_real_reason_and_receipt():
    """原有业务失败仍返回真实拒绝原因，且失败也留回执可查。"""
    entry = _create_expert()
    resp = client.post(
        f"/api/expert/{entry['id']}/actions",
        json={"action": "根本不存在的动作", "request_id": f"req-{uuid.uuid4()}"},
    )
    data = resp.json()
    assert data["ok"] is False
    assert "不属于expert可执行范围" in data["message"]
    assert data["receipt"]["ok"] is False
    assert data["receipt"]["message"] == data["message"]

    listing = client.get(
        f"/api/action-receipts?module=expert&entry_id={entry['id']}&action=根本不存在的动作"
    ).json()
    assert listing["total"] == 1
    assert listing["items"][0]["ok"] is False


def test_same_ids_across_modules_have_separate_receipts():
    """专家与编目即使存在相同编号记录，回执也按模块隔离。"""
    book_no = _unique_book()
    expert = _create_expert(book_no)
    catalog = _create_catalog(book_no)
    # 两个模块各自的新记录编号可能相同（均为各自表内 max+1）。
    client.post(
        f"/api/expert/{expert['id']}/actions",
        json={"action": "提交确认", "request_id": f"req-{uuid.uuid4()}"},
    )
    client.post(
        f"/api/catalog/{catalog['id']}/actions",
        json={"action": "提交确认", "request_id": f"req-{uuid.uuid4()}"},
    )

    expert_receipts = client.get(
        f"/api/action-receipts?module=expert&entry_id={expert['id']}"
    ).json()["items"]
    catalog_receipts = client.get(
        f"/api/action-receipts?module=catalog&entry_id={catalog['id']}"
    ).json()["items"]
    assert all(r["module"] == "expert" for r in expert_receipts)
    assert all(r["module"] == "catalog" for r in catalog_receipts)
    assert len(expert_receipts) == 1 and len(catalog_receipts) == 1


def test_linkage_unknown_record_returns_404():
    resp = client.get("/api/cross/linkage?module=expert&entry_id=999999")
    assert resp.status_code == 404
