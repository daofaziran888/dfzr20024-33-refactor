"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from typing import Any

from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    ACTION_HOLD = None

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(
        self,
        values: dict[str, Any],
        extra: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            entry, missing = self._create_entry(values)
            # 关联依据等附加标记写在同一条记录、同一事务里，不改变字段与校验。
            if entry is not None and extra:
                entry.update({key: value for key, value in extra.items() if value is not None})
            return entry, missing

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action)

    def run_action_tracked(
        self,
        entry_id: int,
        action: str,
        request_id: str | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None, bool]:
        """统一动作入口：幂等回查 + 状态流转 + 回执台账。

        返回 (entry, message, receipt, replayed)。
        带相同 request_id 的重复请求直接返回原回执，不再重复办理；
        首次执行时回执与状态变更在同一事务内落库，序号即真实生效次序。
        """
        request_id = request_id.strip() if isinstance(request_id, str) and request_id.strip() else None

        if request_id:
            prior = store.get_receipt_by_request(request_id)
            if (
                prior is not None
                and prior["module"] == self.MODULE
                and int(prior["entry_id"]) == int(entry_id)
                and prior["action"] == action
            ):
                # 命中丢失响应后的重放/回查：回执里的条目快照就是当时的真实结果。
                replayed_entry = prior["entry"] if prior["ok"] else None
                return replayed_entry, prior["message"], prior, True

        with store.edit(self.MODULE):
            before = store.find(self.MODULE, entry_id)
            status_before = before.get("status") if before else None
            entry, message = self._run_action(entry_id, action)
            receipt = store.insert_receipt(
                module=self.MODULE,
                entry_id=entry_id,
                action=action,
                ok=entry is not None,
                message=message,
                status_before=status_before,
                status_after=(entry or {}).get("status"),
                entry_snapshot=entry,
                request_id=request_id,
            )
            return entry, message, receipt, False

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        hold = self.ACTION_HOLD
        if hold and action == hold['action']:
            field = hold['match_field']
            if not entry.get(field):
                return None, f"缺少{field}，无法核验"
            if any(row.get(field) == entry[field] and row['status'] == hold['source_status']
                   for row in store.rows(hold['source'])):
                return None, hold['message']
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
