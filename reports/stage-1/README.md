# 第1阶段实际验证记录

验证日期：2026-11-04（北京时间）。环境：Windows 10，Python 3.12.14。

## 已执行

- `python -m pip check`：No broken requirements found。
- `python -W error -m compileall -q app scripts`：通过，无编译错误或警告。
- `python scripts/check_stage1.py`：8组检查全部通过；包含4种无效配置。
- `scripts/start.ps1`：成功启动到本机8765端口。
- PowerShell `Invoke-RestMethod`：收到200健康响应，内容为status=ok、service=order-quality-lab、version=0.1.0。

## 自动检查覆盖

1. health返回200、预期JSON与请求编号。
2. OpenAPI含health定义，docs返回Swagger HTML。
3. 不存在的路由返回404，响应头与错误体中的请求编号一致。
4. 错误HTTP方法返回405，并保留Allow响应头。
5. 请求编号可关联日志，测试用查询参数标记未写入日志。
6. 停止测试进程后，同端口能再次启动。
7. 非法端口字符串、端口0、端口65536、非法日志级别均被拒绝。
8. 被占用端口导致明确启动失败，而非伪装成功。

机器可读结果见 `verification.json`。`server.log` 和 `restart.log` 为本次本地运行日志，已在.gitignore中忽略；`occupied-port.txt` 保存端口占用时的输出。
记录中的UTC时间换算为北京时间需加8小时。

## 验证边界

本脚本未验证：身份、商品、订单、数据库、MySQL并发、业务页面和用户本人掌握情况。数据库的后续独立验证见 `../stage-2a`。500异常处理分支已有基础代码，但没有注入服务内部异常验证该分支。
浏览器文档页面只验证HTTP响应，未验证外部CDN加载或视觉效果。
自动化终端中的Ctrl+C没有可靠转发给启动脚本，本次收尾核对进程路径后停止了验证用服务；该现象不作为人工终端Ctrl+C成功的验证证据。
