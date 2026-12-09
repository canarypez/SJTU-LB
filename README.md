# SJTU-LB

上海交通大学图书馆座位预约工具：自动登录 jAccount、在放号时间抢选指定座位，并核对预约结果。支持 Windows、macOS 与 Linux。

## 下载

到 [Releases](https://github.com/canarypez/SJTU-LB/releases/latest) 下载对应平台的安装包：

- Windows x64：`SeatPlanner-Windows-x64.zip`
- macOS Apple Silicon：`SeatPlanner-macOS-arm64.zip`
- macOS Intel：`SeatPlanner-macOS-x86_64.zip`
- Linux amd64：`SeatPlanner-Linux-amd64.deb`

各平台都需要安装 Google Chrome，并能访问交大校内网站。macOS 应用未经 Apple 公证，首次打开需在「系统设置 → 隐私与安全性」中允许。

## 功能

- 图形界面选择日期、时段、场馆与座位偏好，按列表顺序尝试备选座位
- 保存多套座位预设，随时切换
- 自动预约规则：按星期或指定日期选用预设，前一天 21:55 启动，22:00 尝试预约
- 三种模式：立即尝试一次、22:00 放号预约、持续盯座
- Windows 版自动填充 jAccount 账号密码并识别验证码后自动登录；macOS / Linux 版验证码手动完成
- 提交后到「个人中心」核对订单；结果不确定时暂停重复提交

## 凭据与数据

- Windows：账号密码使用 DPAPI 加密，数据位于 `%LOCALAPPDATA%\SJTUSeatPlanner`
- macOS：账号密码保存在系统钥匙串，数据位于 `~/Library/Application Support/SJTUSeatPlanner`
- Linux：账号密码保存在系统钥匙串，数据位于 `$XDG_DATA_HOME/sjtu-seat-planner`（默认 `~/.local/share/sjtu-seat-planner`）

## 从源码运行（Windows）

- Windows 10/11、Python 3.13、Google Chrome
- Python 依赖：`playwright`

```powershell
pip install -r requirements.txt
python outputs\seat_gui.pyw
```

启动后点击「jAccount 自动填充」保存账号密码。程序会在 `work/` 目录保存运行状态和日志。

## 目录结构

- `outputs/`：Windows 版程序源码
- `work/`：运行时数据（不纳入版本控制）

macOS 源码与构建包见 Release 附件，Linux 版源码随 deb 包分发。

## 说明

- Windows 验证码识别由 `https://geek.sjtu.edu.cn/captcha-solver/` 提供，需要访问校内网络；识别失败会自动刷新重试，连续三次未成功则转手动输入。
- 本工具仅用于个人预约，请遵守图书馆的预约规则。
