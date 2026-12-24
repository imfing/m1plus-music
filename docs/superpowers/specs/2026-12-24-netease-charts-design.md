# 网易云音乐排行榜设计（短设计）

## 背景与目标

网易云音乐当前浏览根页提供推荐、播客、我的音乐和音质入口，排行榜在首版设计里被列为非目标。本次在已登录根页增加「排行榜」，按已选方案 A 使用多层页面：

根页「排行榜」→ 排行榜分类页（官方主榜 / 其他榜单）→ 榜单列表 → 榜单歌曲页。

目标范围与实测接口依据：

- `/api/toplist` 无需额外表单参数，一次返回 66 个榜单（名称、封面、更新频率等），没有分类字段。
- 官方主榜固定为 4 个稳定歌单 ID，按固定顺序展示：19723756 飙升榜、3779629 新歌榜、2884035 原创榜、3778678 热歌榜。
- 其他榜单为 `/api/toplist` 的 `list` 中排除上述 4 个 ID 后的其余条目，保持接口顺序。单独的 `artistToplist`（云音乐歌手榜）没有歌单 ID，本次不纳入。
- 点开榜单复用现有歌单歌曲页 `/api/v6/playlist/detail`（`NP_PLAYLIST_TRACKS`）及现有播放、收藏、封面、缺失曲目补齐和 1000 行截断逻辑。

## 非目标

- 不做榜单歌曲预览（接口 `/api/toplist/detail` 的前 3 首）、排名数字样式、榜单搜索或筛选。
- 不把榜单列表接入无限滚动；`/api/toplist` 不支持分页，一次返回全部榜单（当前 66 条，受 `NE_ROWS_MAX` 1000 条限制）。
- 不新增本地缓存、持久化设置、定时刷新、登录态或线程/hook；每次进入榜单列表按现有列表加载规则请求。
- 不改动未登录根页（仍只显示登录提示与音质）和其他推荐/播客/我的音乐流程。

## 已选方案

- **方案 A（已选）**：根页 → 排行榜分类页（两行：官方主榜、其他榜单）→ 榜单列表 → 榜单歌曲页。
- 放弃方案 B（根页直接进榜单页，官方主榜列表末尾混入“更多榜单”导航行）和方案 C（根页拆出两个独立入口）：前者混合内容与导航且其他榜单藏在底部，后者根页入口过多且失去统一排行榜分组。

## 接口与解析

- `patch/neparse.h` 新增 `NE_SCOPE_TOPLIST`（非分页 scope，`ne_scope_paged` 返回 0）。
- `patch/neapi.c` 的 `ne_rows_request` 新增该 scope：POST `/api/toplist`，空表单；沿用现有 HTTPS/超时/响应大小/错误映射/结果 generation 规则；非分页结果将 `more=0`、`raw_n=0`、`next_offset=0`。
- `patch/neparse.c` 解析顶层 `list` 数组，每项映射为现有 `NE_ROW_PLAYLIST` 行：`id` 数字转字符串，`name` → `title`，`updateFrequency` → `sub`，`coverImgUrl` → `art`；缺少 id/name 的条目跳过，封面只接受现有 URL 规则（http(s) 且长度受限），超出 `NE_ROWS_MAX` 截断；无 `list` 数组视为错误，空数组合法。
- 不新增业务结果种类：继续用 `NE_KIND_ROWS` / `ne_api_rows(scope, id, offset, gen)`；榜单列表请求传 offset 0，非分页 scope 拒绝非法 offset 的行为保持不变。

## 页面层级与交互

- `patch/nepage.c` 新增页面种类：`NP_CHART_L1`（静态分类页）、`NP_CHART_MAIN`（官方主榜）、`NP_CHART_OTHER`（其他榜单）。
- 已登录根页在「推荐」和「播客」之间增加「排行榜」行（行 id `charts`，复用已有行图标如 `pod_ic_lsstats`，不新增资产）；点击推入 `NP_CHART_L1`。
- `NP_CHART_L1` 是两层静态菜单：**官方主榜** / **其他榜单**；文案新增到 `tools/pod_i18n.py` 并保持现有语言文件。
- 两个榜单列表页共用 `NE_SCOPE_TOPLIST` 请求结果，在解析后按页面类型过滤：`NP_CHART_MAIN` 只保留 4 个官方 ID 且按固定顺序排列；`NP_CHART_OTHER` 排除官方 ID 并保持接口顺序。列表行显示封面、榜名和更新频率（缺失则为空）。
- 榜单列表页沿用现有 API 列表行为：加载显示 “Loading…”/spinner，失败显示映射错误并可点状态行重试，空列表显示 “No Results”，`Back` 保留上一层滚动位置；不触发分页 footer 与下一页请求。
- 点击榜单行推入现有 `NP_PLAYLIST_TRACKS`，标题使用榜单名，id 为榜单歌单 ID；下一层继续使用现有歌曲列表全部能力。Back 依次返回榜单列表、分类页、根页。
- 登录/退出/reset 与现有 `np_load` 规则一致：根页和中途层级结果由 generation 丢弃，销毁/退出清理沿用现有逻辑。

## 约束与验证

- UI 线程只读取已有状态和绘制；网络请求/JSON 解析仍在现有 API worker；不新增线程、hook 或 stock 改动。
- 现有 8 层返回栈足够（最多 4 层页面）；不改 `VERSION`、`test/golden.sha256`、`docs/history.md`。
- 新增 `test/pod/netease.py` 测试覆盖：
  - 解析：导出的 `list` 字段映射（id/name/updateFrequency/封面）、缺失字段跳过、URL 过滤、空/错误响应、1000 行截断；
  - worker：`/api/toplist` 空表单 POST、Cookie/Referer/HTTPS 约束、错误映射、非分页元数据清零；
  - UI：未登录根页不变、已登录根页「排行榜」位置与入口、分类页两行、官方主榜固定 4 项顺序、其他榜单排除官方且保持顺序、封面/更新频率显示、点击榜单进入歌曲页并复用歌单曲目/播放/收藏、三层 Back 与滚动位置恢复、加载/空/失败重试、不触发分页、登录状态切换/过期结果丢弃；
  - 更新现有根页行数/索引相关用例。
- 更新 `docs/modules/netease.md`（接口表、浏览根页/层级、限制）和 `docs/guide.md` 的对应说明；执行 `make format`、目标测试、最终 `make dev` 与发布包重建校验。

## 实现时的默认决定

- 官方主榜使用上述 4 个稳定歌单 ID 分组，不依赖接口顺序或名称文本。
- 其他榜单包含 `/api/toplist` 中其余所有条目；`artistToplist` 暂不纳入。
- 榜单列表不缓存到卡上、不自动定时刷新，按现有列表进入/返回时重载并恢复滚动位置。
- 榜单歌曲使用标准歌曲行，不添加排名数字列。
