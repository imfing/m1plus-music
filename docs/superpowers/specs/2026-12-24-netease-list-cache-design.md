# 网易云列表缓存设计

## 目标

为网易云所有通过 API 获取的列表增加存储卡缓存，采用离线优先、在线后台校验（stale-while-revalidate）：

- **不在线**：直接显示本地缓存；没有缓存时保持现有加载/错误流程。
- **在线**：先立即显示缓存列表（不显示加载遮挡），同时在后台请求最新列表。后台结果与缓存一致时保留
  当前列表与滚动位置、不重写缓存；不一致时替换为最新列表并刷新本地缓存。
- 不改变现有 API 路径、解析格式、登录/Cookie 语义、播放与缓存歌曲逻辑。

## 范围

覆盖所有 API 列表页：
- Recommendations：Recommended Playlists、Daily Recommendations
- Charts：Official Charts、Other Charts（chart 行打开的 playlist tracks 同样覆盖）
- Artists：歌手筛选列表（包含地区/类型/首字母）、Hot Songs、Albums
- Podcasts：My Subscriptions、Discover Podcasts、Podcast Programs
- My Music：Recently Played、Created Playlists、Subscribed Playlists、Albums
- 由列表行进入的 Playlist Tracks、Album Tracks

不缓存静态 root/L1 菜单、本地 Cached Songs 列表，也不改动歌曲播放/离线音频缓存本身。

## 存储与格式

- 新模块 `patch/nelist.c` / `patch/nelist.h`，目录 `CARD_DIR "/ne-lists"`
  (`/mnt/mmc/.m1plus/ne-lists/`)。
- 每个列表一个文件 `<fnv1a32(key)>.lst`，内容为带版本头的文本：首行
  `M1NL1\t<first_n>\t<first_more>\t<more>\t<offset>\t<truncated>\t<row_count>\t<key>\n`
  （完整 key 在首行末尾），之后每行一条 `ne_row_t`（`kind`、`flags`、`duration_ms`、`id`、
  `title`、`sub`、`album`、`art`），字段 tab 分隔；保存时控制字符替换为空格，保持 UTF-8 字节不变。
  加载时校验头、key 完全匹配、字段长度、行数和元数据范围；损坏/缺失/捕获失败的文件视为 cache miss。
  写入通过 `m1_card_write` 原子完成。
- 单个文件最大 1 MiB；目录最多 256 个列表文件、总大小 16 MiB；保存后按文件 mtime 清理最旧条目至
  限额内，并清理遗留 `.lst.tmp`。无卡/写入失败时只用内存、不阻止在线列表；所有 access/trim 都要求卡已挂载。
- 列表缓存目录不进入音频/封面缓存和任何扫描。

## Key 与账号隔离

- key 由列表类型页 kind、API scope、frame id（如歌单/专辑/歌手/电台 id）、歌手筛选
  `area/type/initial`、以及账号相关列表的账号 uid 组成；不同筛选组合、不同列表、不同账号互不命中。
- 账号相关页（Recommended Playlists、Daily Recommendations、My Subscriptions、Recently Played、
  Created/Subscribed Playlists、Albums）使用 uid；公开列表（Charts、Artist 列表/Hot Songs/Albums、
  Podcasts Discover/Programs、Playlist/Album Tracks）不绑定 uid。
- 登录账号成功获取后持久化 `owner` uid 到 `ne-lists/owner`；任何已登录会话的首次账号请求成功都写入
  owner（不仅新登录/导入）。若已有 owner 与新 uid 不同，先清空旧列表缓存再写入新 owner。离线启动且已保存
  登录 Cookie 时先用 owner uid 计算账号相关 key，联网拿到账号后再更新。
- 账号相关页面打开时如果既没有内存 uid 也没有可用 owner（例如升级前旧会话、账号请求尚未返回），
  该次页面按 cache miss 处理且不读写账号缓存；账号响应到达写入 owner 后，后续重新打开/刷新再使用缓存。
- 退出登录、Cookie 失效清理或 owner 改变时清除旧缓存，避免旧账号内容残留；`ne_api` 的 logout 成功路径
  负责调用清空（不能只依赖浏览窗口观察到 logged 状态变化），浏览页 logged 变假时也做兜底清空。

## 读写与后台刷新

新增列表缓存数据结构保存：显示后的 rows（已按页面规则过滤/排序）、`more`、`next_offset`、
`truncated`、第一页行数 `first_n`、第一页 `more` `first_more`。

### 打开列表（`np_load` 的 API 列表帧）

1. 先按 key 读取缓存。命中时立即把缓存 rows/分页状态放入页面并记录 `first_n/first_more`，
   不显示 Loading/spinner，列表可立即滚动/点击；没有缓存则保持现有 Loading 流程。
2. 命中缓存后仍尝试向 `ne_api` 发起第一页请求作为后台刷新；若 guard 返回离线/不可用（无 Wi-Fi、无时钟、
   无证书等），保留缓存、不显示错误。没有缓存时保持现有错误显示。
3. 刷新请求成功返回后，先对结果应用该页面的 `np_filter_rows` 规则，再与缓存第一页比较：
   - 与缓存第一页 rows（`first_n` 条）及 `first_more` 一致：丢弃服务器结果，保留缓存完整列表
     （包括之前已缓存的多页）和当前滚动位置；不重写缓存文件。
   - 不一致（或没有缓存）：用最新第一页结果替换列表和分页状态，更新 `first_n/first_more`，
     重置后续分页状态，并写入缓存刷新文件；保持现有滚动位置夹取规则。
4. 刷新请求失败（网络/HTTP/业务错误）且已显示缓存：保留缓存列表与缓存分页状态，不显示错误
   状态/空列表；仅清除等待标志。没有缓存时保持原有错误显示。
5. 旧 generation/Back/关闭窗口的丢弃规则不变，旧刷新结果不得覆盖当前页面。

### 分页与缓存更新

- 缓存列表的后台刷新未完成或失败（离线）期间，页面不发起分页请求（`np_request_more` 被禁止），因此
  不会出现刷新与分页共用单一 row 请求槽的竞态，也不会因离线自动翻页显示错误 footer；缓存列表仍可滚动
  浏览。后台刷新返回且与缓存一致后，恢复按缓存的分页状态继续翻页；不一致则分页状态重置到最新第一页。
- 列表收到第一页结果并成功进入页面时保存缓存（rows=当前页、`first_n=rows.n`、`first_more=more`、
  next/offset/truncated 取当前状态）。
- 滚动加载下一页成功后，把新页按现有去重/过滤规则追加到当前 rows，更新 next_offset/more/truncated，
  并覆盖保存整份已加载列表缓存（保留首屏 `first_n/first_more`）。失败时保留已有缓存行和现有 footer
  重试行为（只在已确认在线的缓存视图或正常加载中）。
- 离线时后台刷新不发起网络，也不主动发起分页；已缓存行不丢弃、不清除列表文件。
- 缓存命中但缓存 rows 为空也是有效缓存：显示空列表的现有空状态，同时后台在线刷新。
- 在线刷新的一致性比较针对原始缓存第一页（`first_n` 条）及 `first_more`；首页一致时保留之前已缓存的
  多页及 `next_offset/more`，首页不一致时以最新首页替换并丢弃缓存后续页，然后保存新缓存。

### 缓存失效与清理

- 退出登录/账号失效导致 logged 状态从真变假时清空 `/ne-lists` 内容与 owner；新登录账号使用新 uid key。
- 关闭窗口不写缓存；不缓存播放队列、like 请求或临时播放状态；本地 like 修改不回写列表缓存，联网刷新时
  以服务端结果为准。
- 缓存文件损坏/版本不匹配/超大时忽略并删除该文件，后续在线结果正常覆盖。

## 接口

- `patch/nelist.h` / `nelist.c` 提供：
  - `NE_LIST_DIR CARD_DIR "/ne-lists"`，结构 `ne_list_cache_t`（rows/more/offset/truncated/first_n/first_more）
  - `int ne_list_load(const char *key, ne_list_cache_t *out);` 1 命中有效缓存，0 miss/损坏
  - `int ne_list_save(const char *key, const ne_list_cache_t *in);` 0 成功，-1 失败/无卡/超限
  - `void ne_list_free(ne_list_cache_t *c);`
  - `int ne_list_owner_get(char *uid, unsigned cap);` / `int ne_list_owner_set(const char *uid);`
    （uid 改变时先 `ne_list_clear`，再写新 owner）
  - `void ne_list_clear(void);`（清空列表文件和 owner；`ne_run_logout` 成功路径调用）
- `patch/nepage.c` 负责 key 生成、加载缓存、发起后台刷新、比较 rows/元数据、更新缓存、切换错误/加载状态；
  新 `np` 状态区分 loading（无缓存首次加载）与 background refresh（缓存已显示），记录缓存 stale/offline
  以禁止 stale 期间分页，并记录缓存分页首屏元数据。`np_handle_account` 成功调用 `ne_list_owner_set`。
- 新增新函数按测试需要加入 `tools/pod.py` `NE_KEEP`。

## 测试与文档

- 新增 `nelist` 单元/集成测试：保存/加载往返（UTF-8、控制字符、空列表、分页元数据）、key 不匹配/损坏
  文件拒绝、单文件/总数/条目数上限与最旧清理、无卡读写失败、退出清空、owner 持久化。
- `test/pod/netease.py` UI/缓存测试：
  - 无缓存在线：现有 Loading→请求→显示→写缓存行为不变；缓存写入后内容正确。
  - 有缓存在线且后台结果一致：打开即显示缓存（无 Loading/spinner 遮挡），后台请求完成不替换 rows、
    不重置滚动、不重写缓存文件。
  - 有缓存在线且结果不同（含过滤页/Artist 筛选/My lists/Charts）：更新为最新 rows、重置分页并刷新缓存文件。
  - 离线有缓存：列表直接显示缓存；刷新失败不显示错误/不清空；离线无缓存仍显示现有错误。
  - 分页列表：缓存已加载多页离线直接显示；在线刷新第一页一致保留多页，不一致以第一页替换并重置；
    加载下一页成功后更新完整缓存，失败保留缓存行。
  - 账号隔离/owner：不同 uid 不串缓存；离线启动用 owner 读取账号列表缓存；退出清空。
  - 旧 generation/Back 丢弃规则仍有效。
- 更新 `docs/modules/netease.md` 新增 List cache 段落并更新 Limits/Known gaps，保持 ≤40,000 字节；
  如需预览不改变 UI 布局无需新增。
- 运行聚焦测试、完整 `make dev`（仅允许已知基线失败），重建并验证 release 包 rootfs ≤ stock；
  不暂存 `AGENTS.md`，不改 `VERSION`、`test/golden.sha256`、`docs/history.md`。

## 非目标

- 不缓存任意第三方/非 NetEase 列表，不修改列表 UI 布局/翻译/播放队列。
- 不实现后台定时主动刷新、离线修改同步或跨设备同步。
