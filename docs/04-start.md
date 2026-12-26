# 第1阶段：启动与练习

当前已实现：最小FastAPI服务、health接口、自动接口文档、请求编号及日志、基础HTTP错误格式、启动配置验证。
本页介绍第1阶段的基础服务。当前另已完成 [数据库基础](05-database.md)、[身份与商品接口](06-auth-products.md) 和 [报价](07-quote.md)；订单创建和业务页面待实现。

换电脑时请优先按交接包根目录的《交接说明.md》操作，使用解压后的实际位置。本页的E盘路径及C盘解释器路径仅记录当前电脑，不是新电脑的必需路径。

## 在这台电脑启动

打开PowerShell，依次执行：

```powershell
cd 'E:\深圳小张\order-quality-lab'
.\.venv\Scripts\python.exe -m app
```

看到 `Uvicorn running on http://127.0.0.1:8765` 后，保持终端打开。
在浏览器访问：

- `http://127.0.0.1:8765/health`：应返回如下JSON。
- `http://127.0.0.1:8765/docs`：接口文档入口，当前只有health业务接口。
- `http://127.0.0.1:8765/openapi.json`：接口定义的JSON。

```json
{"status":"ok","service":"order-quality-lab","version":"0.1.0"}
```

根路径 `/` 暂时返回404，不是启动失败；演示首页会在第6阶段实现。
`/docs` 的默认Swagger页面引用外部资源，资源网络不可达时页面可能加载不完整；`/health` 和 `/openapi.json` 不依赖这些页面资源。本轮验证了文档HTML和OpenAPI响应，未进行浏览器视觉验收。

终端按Ctrl+C停止服务。下次重复启动命令即可。

也可在项目目录执行 ` .\scripts\start.ps1 `。如果本机PowerShell执行策略不允许运行脚本，直接用上面的Python命令，无需改变系统策略。

## 不用浏览器检查接口

在第二个PowerShell窗口执行：

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health'
```

查看状态码和请求编号：

```powershell
$response = Invoke-WebRequest -Uri 'http://127.0.0.1:8765/health'
$response.StatusCode
$response.Headers['X-Request-ID']
```

启动服务的窗口会输出一条JSON日志，包含相同的 `request_id`、方法、路径、状态码和耗时。
访问 `/not-found` 应返回404和错误JSON，错误JSON中的request_id应与响应头相同。

## 端口与日志设置

默认仅监听本机 `127.0.0.1:8765`。如8765被其他程序占用：

```powershell
$env:ORDERLAB_PORT='8766'
.\.venv\Scripts\python.exe -m app
```

然后访问8766端口。恢复默认用 `$env:ORDERLAB_PORT='8765'`。

`ORDERLAB_LOG_LEVEL` 默认INFO；允许DEBUG、INFO、WARNING、ERROR、CRITICAL。改为WARNING及以上后，正常请求的INFO日志会被过滤；练习日志关联时保持INFO。
`.env.example` 只是参数示例，第1阶段不自动读取 `.env`。参数通过当前终端的环境变量传入。
无效端口或日志级别会在启动前输出 `Configuration error` 并以退出码2结束。端口占用时返回非零退出码和 `Startup failed` 提示。

## 重新验证第1阶段

无需先手动启动服务：

```powershell
cd 'E:\深圳小张\order-quality-lab'
.\.venv\Scripts\python.exe scripts/check_stage1.py
```

脚本使用临时端口，启动真实HTTP服务，运行8组检查，结束后清理它启动的服务进程。
执行记录写入 `reports/stage-1/verification.json`；对应日志在同目录。每次重跑覆盖这一阶段最近一次记录。
自动检查使用进程终止与重启验证端口释放，不等同于验证业务事务的优雅停机；此脚本不检查数据库事务。

## 换电脑或重建环境

虚拟环境不能直接搬到别的目录或机器。使用Python 3.12重新建立它：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m app
```

本机的 `python` 命令指向Windows应用商店别名，因此本次使用了Codex自带的Python来创建环境：

```powershell
& 'C:\Users\Win10\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' -m venv .venv
```

该路径只适用于当前机器且依赖Codex运行时仍在原处；日后可使用自己安装的Python 3.12重新创建环境。
当前环境已经装好，不需要每次启动都安装。`requirements.txt` 保存本次实际验证的完整依赖版本；`pyproject.toml` 描述项目和直接依赖。
复现验证范围为当前Windows及Python 3.12.14，其他操作系统尚未验证。

## 本阶段你要完成的小练习

1. 自己启动服务，看到health的JSON，再停止服务。
2. 分别访问 `/health` 和 `/not-found`，说明200与404的区别。
3. 找到一次请求的X-Request-ID，再在服务日志中找到同一编号。
4. 尝试把端口改成8766，说明URL为什么也要变。

先完成这四步即可，不必现在理解全部中间件代码。
