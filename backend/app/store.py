"""Durable module records; a write transaction holds its snapshot through validation.

除模块记录外，这里还保存一份只增不改的「动作回执」台账（action_receipts）：
每次动作请求在状态变更的同一事务内留下一条带单调序号的回执，
即使响应丢失、记录随后被撤回，也能凭 request_id 或模块+记录+动作回查
该次动作是否真实生效、生效前后的状态与实际次序。
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from typing import Any
import uuid

from app.seed import SEED_ROWS


def _receipt_row_to_dict(row: sqlite3.Row | tuple | None) -> dict | None:
    if row is None:
        return None
    seq, receipt_id, request_id, module, entry_id, action, ok, message, \
        status_before, status_after, entry_json, created_at = row
    try:
        snapshot = json.loads(entry_json) if entry_json else None
    except (TypeError, ValueError):
        snapshot = None
    return {
        "seq": int(seq),
        "receipt_id": receipt_id,
        "request_id": request_id,
        "module": module,
        "entry_id": int(entry_id),
        "action": action,
        "ok": bool(ok),
        "message": message,
        "status_before": status_before,
        "status_after": status_after,
        "entry": snapshot,
        "created_at": created_at,
    }


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS action_receipts (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_id TEXT NOT NULL UNIQUE,
                    request_id TEXT,
                    module TEXT NOT NULL,
                    entry_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    status_before TEXT,
                    status_after TEXT,
                    entry_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_action_receipts_target "
                "ON action_receipts(module, entry_id, seq)"
            )
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_action_receipts_request "
                "ON action_receipts(request_id) WHERE request_id IS NOT NULL"
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = self.read(db, module)
            token = self.active.set((db, module, records))
            try:
                yield
                db.execute(
                    "UPDATE modules SET records=? WHERE name=?",
                    (json.dumps(records, ensure_ascii=False), module),
                )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, current, records = active
            return records if module == current else self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    # ------------------------------------------------------------------
    # 动作回执台账：与模块状态写在同一事务内，按 seq 记录实际生效次序。
    # ------------------------------------------------------------------

    def _receipt_connection(self):
        """返回回执写入应使用的连接：优先复用当前模块编辑事务的连接。"""
        active = self.active.get()
        if active is not None:
            db, _module, _records = active
            return db, False
        return self.connect(), True

    def insert_receipt(
        self,
        *,
        module: str,
        entry_id: int,
        action: str,
        ok: bool,
        message: str,
        status_before: str | None,
        status_after: str | None,
        entry_snapshot: dict | None,
        request_id: str | None,
    ) -> dict:
        created_at = datetime.now().isoformat(timespec="seconds")
        receipt_id = f"RC-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"
        entry_json = json.dumps(entry_snapshot or {}, ensure_ascii=False)
        db, owns_connection = self._receipt_connection()
        try:
            cursor = db.execute(
                """
                INSERT INTO action_receipts (
                    receipt_id, request_id, module, entry_id, action, ok, message,
                    status_before, status_after, entry_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt_id,
                    request_id,
                    module,
                    int(entry_id),
                    action,
                    1 if ok else 0,
                    message,
                    status_before,
                    status_after,
                    entry_json,
                    created_at,
                ),
            )
            seq = int(cursor.lastrowid)
            if owns_connection:
                db.commit()
        finally:
            if owns_connection:
                db.close()
        return {
            "seq": seq,
            "receipt_id": receipt_id,
            "request_id": request_id,
            "module": module,
            "entry_id": int(entry_id),
            "action": action,
            "ok": bool(ok),
            "message": message,
            "status_before": status_before,
            "status_after": status_after,
            "entry": entry_snapshot,
            "created_at": created_at,
        }

    def get_receipt_by_request(self, request_id: str) -> dict | None:
        if not request_id:
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT seq, receipt_id, request_id, module, entry_id, action, ok, "
                "message, status_before, status_after, entry_json, created_at "
                "FROM action_receipts WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        return _receipt_row_to_dict(row)

    def get_receipt_by_receipt_id(self, receipt_id: str) -> dict | None:
        if not receipt_id:
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT seq, receipt_id, request_id, module, entry_id, action, ok, "
                "message, status_before, status_after, entry_json, created_at "
                "FROM action_receipts WHERE receipt_id = ?",
                (receipt_id,),
            ).fetchone()
        return _receipt_row_to_dict(row)

    def list_receipts(
        self,
        *,
        module: str | None = None,
        entry_id: int | None = None,
        entry_ids: list[int] | tuple[int, ...] | None = None,
        action: str | None = None,
        request_id: str | None = None,
        limit: int = 100,
        descending: bool = False,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[Any] = []
        if module:
            clauses.append("module = ?")
            params.append(module)
        if entry_id is not None:
            clauses.append("entry_id = ?")
            params.append(int(entry_id))
        if entry_ids:
            ids = [int(value) for value in entry_ids]
            if ids:
                clauses.append(f"entry_id IN ({', '.join('?' for _ in ids)})")
                params.extend(ids)
            else:
                return []
        if action:
            clauses.append("action = ?")
            params.append(action)
        if request_id:
            clauses.append("request_id = ?")
            params.append(request_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = "DESC" if descending else "ASC"
        params.append(max(1, min(int(limit), 1000)))
        with closing(self.connect()) as db:
            rows = db.execute(
                f"SELECT seq, receipt_id, request_id, module, entry_id, action, ok, "
                f"message, status_before, status_after, entry_json, created_at "
                f"FROM action_receipts {where} ORDER BY seq {order} LIMIT ?",
                params,
            ).fetchall()
        return [_receipt_row_to_dict(row) for row in rows]

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
