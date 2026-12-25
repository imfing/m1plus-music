# 网易云我的音乐专辑移除设计

## 目标

在从 **我的音乐 → 专辑** 进入的专辑曲目页（`NP_ALBUM_TRACKS`，`from_my_albums = 1`）的右上角
`...` 菜单中增加 **Remove from My Albums**，把该专辑从网易云账号的“我的音乐 → 专辑”列表
取消收藏。与已有 **Add to My Albums** 对称。

## 行为

- 入口只在已登录且专辑页来自 `NP_MY_ALBUMS` 时显示；从歌手 → Albums 等其它入口进入的专辑页
  不显示。菜单位置为 Account / Refresh Data / **Remove from My Albums** / Settings / Download，
  无可下载行时继续隐藏 Download 并保持其余行顺序。
- 点击后弹出确认框 `Remove this album from My Albums?`；取消则不发送请求，确认后发送取消收藏
  请求。请求进行中忽略重复点击。
- 成功后提示 **Removed from My Albums**，定向删除“我的音乐 → 专辑”的列表缓存，并停留在当前
  专辑页；返回列表时重新请求 `/api/album/sublist`，刚移除的专辑不再出现。失败提示 **Try Again**。
- 新增 API 任务 `NE_KIND_ALBUM_UNSUB` 与 `ne_api_album_unsub(id, gen)`，向
  `/api/album/unsub` POST 表单 `id=<专辑ID>`，沿用现有 API 工作线程的登录/网络/Guard 检查和
  错误映射（`ne_parse_login_code`/`ne_biz_error`）。结果由页面定时器按 kind/gen 消费；销毁或
  会话重置时丢弃待处理结果。
- 取消收藏失败、取消确认或关闭页面时不删除缓存文件，不改变本地曲库、缓存音频、下载、喜欢、
  历史或播放状态。

## 文案与文档

- 在 `tools/pod_i18n.py` 增加全部 13 种语言的 `Remove from My Albums`、
  `Removed from My Albums`、`Remove this album from My Albums?`；失败复用现有 `Try Again`。
- 更新 `docs/modules/netease.md`（接口表与专辑页菜单行为，保持 ≤40,000 字节）和
  `docs/guide.md` 的 NetEase 说明。

## 测试

- 在 `test/pod/netease.py` 增加回归测试：API 请求路径/表单/结果与非法 id/Guard；我的音乐专辑页
  菜单显示与顺序、确认框取消不发请求、确认后发送请求、成功提示与缓存失效、返回列表刷新后专辑
  消失、失败提示；非我的音乐专辑页不显示移除入口。
- 运行聚焦测试、格式检查和完整 `make dev`；不改 `VERSION`、`test/golden.sha256`、
  `docs/history.md`，不暂存 `AGENTS.md`。
