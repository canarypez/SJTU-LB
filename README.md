# SJTU-LB

上海交通大学图书馆座位预约工具（Windows 桌面版）：自动登录 jAccount、在放号时间抢选指定座位，并核对预约结果。

## 功能

- 图形界面选择日期、时段、场馆与座位偏好，按列表顺序尝试备选座位
- 三种模式：立即尝试一次、22:00 放号预约、持续盯座
- 自动填充 jAccount 账号密码，并调用在线验证码识别服务完成登录
- 账号密码使用 Windows DPAPI 加密保存在本机
- 提交后到「个人中心」核对订单；结果不确定时暂停重复提交

## 运行环境

- Windows 10/11
- Python 3.13
- Google Chrome
- Python 依赖：`playwright`
- 可访问校内网络（验证码识别服务位于 `geek.sjtu.edu.cn`）

## 安装与启动

```powershell
pip install -r requirements.txt
python outputs\seat_gui.pyw
```

启动后点击「jAccount 自动填充」保存账号密码。程序会在 `work/` 目录保存运行状态和日志。

## 目录结构

- `outputs/`：程序源码
- `work/`：运行时数据（不纳入版本控制）

## 说明

- 验证码识别由 `https://geek.sjtu.edu.cn/captcha-solver/` 提供。识别结果会自动填入并提交；失败时刷新重试，连续三次仍未登录成功则停止自动提交，转由人工处理。
- 本工具仅用于个人预约，请遵守图书馆的预约规则。
