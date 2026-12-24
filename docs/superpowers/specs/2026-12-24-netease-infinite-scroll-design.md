# 网易云音乐列表无限滚动设计（短设计）

## 背景与目标

当前 `patch/nepage.c` 进入列表层级时一次性拉取并渲染全部行，受 `NE_ROWS_MAX` 1000 限制。本次只改当前代码中已使用 `limit`/`offset` 的五个列表：

- `/api/user/playlist`（Created / Subscribed 共用，客户端按标志过滤）
- `/api/album/sublist`
- `/api/djradio/get/subed`
- `/api/djradio/hot/v1`
- `/api/dj/program/byradio`

不在范围内：推荐歌单/每日推荐、最近播放（当前没有 offset）、歌单曲目、专辑曲目、播客/单集播放行为、其他模块。

目标：滚动到接近底部时自动请求下一页，**不清空已有行、不重置滚动位置、不刷新整页**；已有封面/行状态保留；底部显示加载中或失败状态；到底后不再请求；离开/返回层级仍按现有规则重载该层第一页并恢复滚动偏移。

## 已选方案 A：增量追加

### API/worker

- `ne_api_rows` 增加分页参数 `offset`、`limit`；仅上述五个 scope 将二者写入表单，其他 scope 保持当前固定请求.
- 每页大小按接口沿用已验证尺度：用户歌单、专辑、播客订阅 50；发现播客 30（实测 limit=30/50，返回可能少于 limit 且 `hasMore=true`）；播客单集 50。
- 解析结果保留分页元数据：
  - `hasMore` / `more` 布尔值存在时以其为准；
  - 没有布尔元数据时，以原始返回条数小于请求 `limit` 作为到底；
  - `raw_count` 记录接口原始返回条数（过滤前），用于计算下一页 offset；用户歌单 offset=0 时接口可能额外附带 specialType 5 “喜欢的音乐”行而不计入 offset，worker 要正确推进 offset，避免跳行。
  - 每页最多解析到列表上限；累计达到 `NE_ROWS_MAX` 1000 行后停止继续加载并沿用现有截断行为。
- 返回结果带 `more`、`next_offset`（以及原始计数）；结果所有权和 generation 校验不变，过期层级/关闭页面的结果仍丢弃。

### 页面状态与交互

- `np` 增加当前列表分页状态：`page_offset`、`page_more`、`loading_more`、`more_error`；`np_load`、层级切换、Back、登录态重置、销毁时清空并取消/丢弃在途请求。
- 首次加载仍走现有 `np.loading` / “Loading…” / spinner / 错误重试流程；`ne_api_rows(..., offset=0, limit=page_size, gen)`。
- 现有 250 ms 页面 timer 在以下条件请求下一页：当前层级属于上述分页列表、`page_more` 为真、无初始 loading、无在途 more 请求、无更多错误、滚动偏移接近底部（内容底部阈值内），或当前内容高度不足一屏（含过滤后暂时无新增行的页）。同一时间只允许一个列表请求。
- 下一页成功：
  - 过滤列表（Created/Subscribed）先按原规则过滤本页，再与已有行按 id 去重后追加（保持顺序）；
  - 保留已有行数组/封面 tile 与滚动偏移，仅扩展内容高度和 `virtual_h`；
  - 推进 `page_offset`、更新 `page_more`；若过滤后新增 0 行且仍有更多，下一 tick 自动继续取下一页，不显示 “No Results”；
  - 到底后清除 footer；若因 1000 行上限停止，保留现有截断提示。
- 下一页失败：保留所有已加载行和滚动位置，记 `more_error`；底部显示现有错误文案（沿用 `np_err_key` 与现有翻译键），点击底部错误区域或状态区域重试当前 offset；成功后清除错误。
- 底部 footer 由 `np_paint` 用现有 `st_sub` 文本样式绘制在行下方（固定 24 px 槽位），加载中显示现有 “Loading…”，失败显示映射错误文案；不新增 asset/widget/翻译键。`np_update_layout` 将 footer 高度计入内容高度；首次加载/空错误仍使用现有顶部状态行和 spinner。
- `np_on_scroll` 仅更新标题；加载判断放在现有页面 timer，避免拖动中重复触发。

## 约束与验证

- 仅 UI 线程读写页面状态；网络和 JSON 解析仍在现有 NetEase API worker；不新增线程、hook 或 stock 改动。
- 现有加载、空列表、错误重试、返回恢复滚动、登录态切换、歌单过滤、结果环和取消逻辑不能回归。
- 测试覆盖：五个接口的 offset/limit 表单和元数据解析（含 hot 的短页 + hasMore、歌单 offset=0 额外 liked 行推进）；首屏/滚动触发/追加不清空/滚动偏移与 virtual_h；过滤器分页；到底不再请求；more 失败保留内容与重试；过期层级/Back 结果丢弃；1000 行上限；非分页列表不受影响。
- 更新 `docs/modules/netease.md` 浏览/接口/限制段落及用户指南中列表加载说明；更新受 `ne_api_rows` 签名和结果元数据影响的现有测试。
