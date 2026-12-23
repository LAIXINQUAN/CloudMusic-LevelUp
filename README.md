# CloudMusic-LevelUp

网易云音乐自动签到（真实 WeAPI / EAPI 实现）

## 功能

- ✅ 每日签到（`/weapi/point/dailyTask`，type=1 网页/PC 端，通常 +2 积分）
- ✅ 黑胶乐签打卡（`/weapi/vip-center-bff/task/sign`）
- ✅ 音乐合伙人每日测评（仅音乐合伙人账号；非音乐合伙人自动跳过）
- ✅ 自动领取已完成任务的云贝（如「特殊福利」等 completed=true 的待办任务）
- ⚠️ 播放上报（实验性）：对每日推荐的前 `SCROBBLE_COUNT`（默认 3）首歌上报 startplay + play（eapi `/api/feedback/weblog`）
- ✅ GitHub Actions 自动化执行

## 已知限制

- 手机端 type=0 签到接口已返回“功能暂不支持”，所以使用网页端类型。
- 播放上报接口会返回 `code=200 success`，但实测听歌量 / 听歌排行没有马上变化，是否计入由网易服务器决定，脚本只负责上报。
- 「探索小众歌曲」等需要真实在 App 里操作的云贝任务不会自动完成，只会自动领取已完成的任务。
- 音乐合伙人：测试账号返回 `code=703 非音乐合伙人`，因此自动测评分支尚未在真实合伙人账号上验证。

## 使用说明

1. Fork 此仓库到您的 GitHub 账户
2. 在 Settings > Secrets and variables > Actions 中配置：
   - `NETEASE_USER_ID`: 您的网易云音乐用户 ID（个人主页地址里 `id=` 后那串数字）
   - `NETEASE_COOKIE`: 含 `MUSIC_U` 和 `__csrf` 的 Cookie，格式：`MUSIC_U=xxx; __csrf=xxx`
3. 在 Actions 页面启用工作流（Fork 的仓库默认关闭）

## 自动执行

工作流每天 UTC 08:00（北京时间 16:00）执行，也支持在 Actions 里手动 Run workflow。

## 本地运行

```bash
pip install -r requirements.txt
# Windows PowerShell: $env:NETEASE_USER_ID="..."; $env:NETEASE_COOKIE="..."
# Linux/macOS: NETEASE_USER_ID="..." NETEASE_COOKIE="..." python signin.py
python signin.py
```

Cookie 过期后脚本会输出「Cookie 无效或已过期」，重新登录网页版更新 `NETEASE_COOKIE` 即可。

## 声明

本项目仅供学习交流使用，请勿用于商业用途。非官方接口存在随时变动与账号风控的风险，使用本项目产生的任何后果由使用者自行承担。
