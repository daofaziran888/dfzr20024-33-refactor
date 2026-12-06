"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from app.routers import actions, cross_module, resource

# actions 提供 /api/action-receipts 固定路径，必须先于 resource 的 /api/{module} 注册。
ROUTERS = [actions, cross_module, resource]
