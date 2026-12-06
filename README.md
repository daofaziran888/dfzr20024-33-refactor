# 古籍数字化修复管理平台

图书馆登记古籍、管理修复工序与扫描批次，追踪每册从入库到数字化的全流程。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 古籍登记 | `book` | 古籍 | 书名、著者、版本年代 |
| 修复工序 | `restore` | 修复单 | 古籍编号、损坏描述、修复方案 |
| 纸页检测 | `paper_test` | 检测记录 | 古籍编号、页号、纤维成分 |
| 扫描批次 | `scan_batch` | 扫描批 | 古籍编号、扫描页数、分辨率 |
| 版本比对 | `version_diff` | 比对记录 | 古籍编号、对照版本、异文条数 |
| 库房管理 | `storage` | 库房位置 | 库房编号、架号、层号 |
| 调阅记录 | `lend` | 调阅单 | 古籍编号、调阅人、调阅目的 |
| 专家鉴定 | `expert` | 鉴定单 | 古籍编号、鉴定领域、指派专家 |
| 损坏报告 | `damage` | 损坏记录 | 古籍编号、损坏类型、发现日期 |
| 数字发布 | `publish` | 数字版本 | 古籍编号、文件大小、开放范围 |
| 编目扩展 | `catalog` | 编目条目 | 古籍编号、分类号、主题词 |
| 读者反馈 | `feedback` | 反馈记录 | 古籍编号、反馈内容、反馈人 |
| 经费项目 | `grant` | 项目档案 | 项目名称、经费来源、金额 |
| 展览策划 | `exhibit` | 展览活动 | 展览主题、展品数量、开展日期 |
| 保险登记 | `insurance` | 保险单 | 古籍编号、保险公司、保额 |
| 释读记录 | `transcript` | 释读稿 | 古籍编号、原文段落、释读结果 |
| 温湿度监控 | `temp_monitor` | 环境数据 | 库房编号、记录时间、温度 |
| 缩微拍摄 | `microfilm` | 缩微胶卷 | 古籍编号、胶卷编号、拍摄帧数 |
| 装帧修复 | `bind_repair` | 装帧记录 | 古籍编号、装帧类型、修复材料 |
| 应急方案 | `emergency` | 应急记录 | 方案名称、适用场景、演练日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 动作回执与跨模块依据核对

专家鉴定（`expert`）与编目扩展（`catalog`）共用同一套登记、动作与刷新编排
（`frontend/src/composables/useWorkbench.ts` + `frontend/src/state/actionRegistry.ts`）：

- 每次动作请求携带客户端生成的 `request_id`；后端在状态变更的同一事务内写入
  只增不改的 `action_receipts` 台账，回执含全局单调 `seq`（真实生效次序）、
  模块、实际记录编号、动作名称、成功与否、状态前后值、条目快照与时间。
- 相同 `request_id` 的重复请求直接返回原回执（`replayed: true`），不重复办理；
  响应丢失后前端凭 `request_id` 回查，路由切换/整页刷新后未决意图从
  localStorage 恢复并继续回查。
- 动作成功后的列表刷新是独立步骤：刷新失败只报刷新告警，已确认动作与回执保留，
  不会自动重发；业务 `ok: false` 仍展示服务端真实拒绝原因。
- 动作状态按 `模块::记录编号::动作` 隔离，专家页与编目页即使存在相同编号记录，
  也不共享轨道、错误提示或确认结果。

查询与核对接口（均为新增、向后兼容）：

```text
GET /api/action-receipts?module=expert&entry_id=2&action=提交确认
GET /api/action-receipts/by-request/{request_id}
GET /api/cross/linkage?module=catalog&entry_id=3
```

`/api/cross/linkage` 按同一古籍编号汇总鉴定单、编目条目与全部回执，
给出第一次确认是否实际生效、撤回与确认的先后次序、
`can_continue_on_original_basis` / `need_supplementary_appraisal` 结论，
以及可复查的鉴定确认回执和接续核对项（`check_items`）。
工作台每行的「办理回执 / 回查」弹窗展示该记录的完整动作时间线，
专家与编目页面还会展示上述跨模块依据核对面板。
