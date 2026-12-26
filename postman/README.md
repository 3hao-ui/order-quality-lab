# Postman 接口测试集合使用说明

目录包含：
- `order-quality-lab.postman_collection.json`：按业务阶段编排的 7 个测试文件夹（涵盖健康检查、登录与越权、报价边界、幂等下单与归属 404、支付/退款/取消状态机、管理员对账与退出撤销），每条请求内置 `pm.test(...)` 断言。
- `local.postman_environment.json`：本地环境变量（默认 `http://127.0.0.1:8765` 与教学演示账号）。

## 运行步骤

1. 启动被测服务（SQLite 或 MySQL 模式均可，建议使用干净初始化库）：
   ```powershell
   cd order-quality-lab
   .\.venv\Scripts\python.exe -m app
   ```
2. 在 Postman 中点击 **Import**，同时导入上述集合与环境 JSON 文件。
3. 右上角选择环境 **Order Quality Lab - Local**。
4. 使用 **Collection Runner** 按默认顺序运行整套集合（集合会自动保存 Token、随机幂等键与 `order_id` 到环境变量），全部断言应通过。
5. 若多次重跑，可在无订单测试库或重置后的测试库下执行，以保证库存充足。
