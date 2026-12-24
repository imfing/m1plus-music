# 网易云音乐歌手分类页设计

## 背景与目标

网易云音乐登录态根页当前有五项：Recommendations、Charts、Podcasts、My Music、Cached Songs，
在“...”弹窗中打开 Settings。本次在 **Charts** 与 **Podcasts** 之间增加 **歌手（Artists）**
入口，并新增参考网易云客户端“内容精选 → 歌手”的歌手分类页与歌手详情入口：

- 根页登录态变为六行：Recommendations、Charts、Artists、Podcasts、My Music、Cached Songs；
  未登录根页保持只有 Cached Songs。
- 歌手分类页顶部提供两行筛选：地区（全部/华语/欧美/日本/韩国/其他）和类型
  （全部/男/女/组合）。筛选切换重置列表并取消旧请求。
- 筛选下方以竖向列表展示歌手：每行左侧 40 px 歌手头像、右侧歌手名与箭头（沿用现有网易云
  封面行样式，单行 52 px）；每页 30 人，滚动到底部继续加载，加载中/失败/空结果沿用现有
  `label_status`、spinner 与重试行为。
- 点击歌手进入该歌手页面，提供 **热门歌曲** 与 **专辑** 两项：
  - 热门歌曲：显示歌手前 50 首热门歌曲（现有歌曲行、VIP/TRIAL 标记、Play/Shuffle、行菜单
    Like/Unlike），点歌通过现有 `ne_play_start` 播放。
  - 专辑：分页显示歌手专辑（封面、专辑名、发行年份），点击进入现有专辑歌曲页并支持播放。

## 已选方案

扩展现有 `m1plus_nemusic` 自定义浏览窗口、`patch/nepage.c` 的帧栈/绘制/命中、
`patch/neapi.c` 的 API scope 和 `patch/neparse.c` 的 JSON 行解析；不另建独立窗口。
这样返回栈、播放会话、缓存、封面缓存和现有专辑/歌曲页都能直接复用；另建页面会重复整套
导航和播放桥接，因此不采用。

### 根页与帧

- `NP_ROOT` 登录态行数 5 → 6，在 `charts` 与 `pod` 之间插入 `artist` 行，标题 `TR("Artists")`，
  图标 `pod_ic_artists`；`np_activate_row` 打开歌手分类帧。
- 新增帧 kind（分类页、歌手菜单、热门歌曲、专辑列表），过滤条件保存在帧状态中，返回时恢复
  滚动位置与已选筛选。

### API 与解析

- `/api/v1/artist/list`（POST form）：`area`、`type`、`initial=-1`、`limit=30`、`offset`；
  `NE_SCOPE_ARTISTS` 解析 `artists[]`：`id`、`name`、`img1v1Url`（回退 `picUrl`），并保存别名作
  `sub`；图片 URL 的 `http://` 统一升级为 `https://` 以便封面缓存使用；`more` 驱动分页。
- `/api/artist/<id>`：`NE_SCOPE_ARTIST_SONGS` 解析顶层 `hotSongs[]`，复用现有歌曲行解析
  （已支持 `artists`/`album`/`duration`/`fee`/`freeTrialInfo`），非分页。
- `/api/artist/albums/<id>?limit=30&offset=<offset>`：`NE_SCOPE_ARTIST_ALBUMS` 分页解析
  `hotAlbums[]` 为现有 `NE_ROW_ALBUM`（封面、名称、发行年份）；点击进入现有专辑歌曲页。
- 地区值：全部 `-1`、华语 `7`、欧美 `96`、日本 `8`、韩国 `16`、其他 `0`；
  类型值：全部 `-1`、男 `1`、女 `2`、组合 `3`。
- 新 `NE_ROW_ARTIST` 行类型；分页/去重/截断行为沿用现有 `NE_ROWS_MAX`。

### 歌手分类页 UI

- 顶部两行筛选条：每行横向排列选项，选中项以高亮 pill/白字显示，未选项灰字；点击筛选
  重新从 offset 0 请求并丢弃旧 generation 结果。
- 歌手列表复用现有封面行绘制与 `grid` 封面加载/占位/缓存能力：40 px 方形头像在左，
  歌手名在右，行末为 chevron；打开新请求期间显示现有 spinner/status，失败可点击重试。
- 不使用新的二进制 UI asset；筛选条和网格在现有 `nemusic_view` 的 `EVT_AFTER_PAINT` 中绘制，
  命中测试在 `nepage.c` 的触摸处理中实现。歌手头像 URL 走现有 `necover.c` 封面缓存。

### 翻译与资源

- 新增翻译 key（13 种语言）：地区 `Chinese`、`Western`、`Japanese`、`Korean`、`Other`，
  类型 `Male`、`Female`、`Group`，以及 `Hot Songs`；`All`、`Artists`、`Albums`、`Songs`
  等已有 key 复用。
- 当前 release rootfs 已经贴近 stock 大小；实现时需在保持像素不变的前提下用 `png_pack`
  无损重压缩部分既有 mod PNG（并让 `tools/mod_icons.py --generate` 对同一批图片使用
  `png_pack`），确保 `work/mod-release` 的 squashfs 仍不超过 stock 大小；不删除用户可见功能。

## 测试与文档

- 更新 `test/pod/netease.py`：根页六行/顺序/图标、未登录根页不变、API 表单/分页/`http` 图片升级、
  筛选点击重载与旧 generation 丢弃、列表行绘制/点击/加载/错误、歌手菜单/热门歌曲/专辑分页与
  播放/返回滚动恢复、专辑打开既有歌曲页。
- 更新受根页行数影响的 NetEase 测试（`ui_tests`、`charts_tests`、`cache_tests`）和
  `test/pod/netease.py` 的 registry/asset 断言；更新 `tools/preview/preview_netease.py`
  （根页与歌手分类页 mock-up）及 `tools/pod_i18n.py` 的 13 语言文本。
- 更新 `docs/modules/netease.md`（源码/browsing/API 表/限制与已知限制；保持 ≤ 40,000 字节）
  和 `docs/guide.md` 对应入口说明；`docs/modules/settings.md` 无需改动（除非行号/指标变化）。
- 运行聚焦测试、`make format`、完整 `make dev`（仅允许已知 5 个基线失败），重建并
  `fwtool.py verify` release 包；提交显式路径，不暂存 `AGENTS.md`，不改
  `VERSION`、`test/golden.sha256`、`docs/history.md`。
