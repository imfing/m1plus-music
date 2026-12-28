# 网易云音乐界面与功能优化（第一阶段）设计

## 意图与原因

按本地 m1+music 的浏览与管理习惯优化网易云页面：歌单/专辑/歌曲列表有网格与列表视图、排序和 A-Z 定位，喜欢的歌曲在列表、Now Playing 与 Queue 中可见并有独立入口，搜索可分类型，歌曲列表支持多选批量操作，歌曲行支持 Play Next / Play After。

网易云模块保持独立：所有展示与操作只走网易云接口及网易云自己的缓存目录，不写入、不混入本地媒体库、本地收藏（`myfav`）、播放/听歌历史、统计、Queue History、Subsonic，也不做首页置顶等跨模块功能。分两阶段推进；本设计只覆盖第一阶段（浏览/展示/队列与现有喜欢、下载动作）。账号级写操作（新建/改名/删除网易云歌单、歌单增删歌曲、批量加入网易云歌单、收藏/取消收藏歌单等）留到第二阶段。

## 目标与非目标

目标：

- **收藏（Favorites）**：登录后读取网易云“我喜欢的音乐”歌曲集合；喜欢的网易云歌曲在歌曲行标题后显示灰色星标；My Music 里提供独立的 **Favorites** 入口；Now Playing 与 Queue 的喜欢状态与真实账号状态一致；取消/喜欢在各处同步并可失败回滚。
- **歌单/专辑/歌曲列表的视图、排序与 A-Z**：歌单列表与专辑列表可切换 Grid / List，并可按字段排序；歌曲列表可按字段排序；按 Title 排序且处于列表模式时显示 A-Z 分区、固定分区头和索引轨道。
- **搜索**：搜索结果支持 Songs / Playlists / Albums / Artists 四类，在同一结果页切换分类，分类结果沿用现有缓存/分页/错误处理。
- **选择模式**：歌曲列表可进入多选模式，批量 **Download** 或批量 **Like / Unlike**。
- **播放队列**：网易云歌曲行的 `...` 菜单增加 **Play Next**、**Play After**，可把网易云单曲插入当前正在播放的队列（本地、Subsonic 或网易云队列均可），插入后的行仍按网易云会话记录处理封面、歌词、喜欢、URL 刷新、信息页与 Queue 页。
- **播放器界面**：共享 Now Playing / Queue / 锁屏 / 迷你条继续复用；补上 Queue 页网易云行的喜欢星标与 Now Playing 星标的真实初始状态。

非目标（明确排除）：

- 第一阶段不新增账号写接口，不实现网易云歌单新建/改名/删除/增删歌曲/排序、歌单选择器或“加入网易云歌单”；这些随第二阶段。
- 不向本地库、本地 Favorites、本地历史、统计或首页置顶写入任何数据；不把网易云歌曲包装成本地歌曲。
- 不给搜索加持久化最近搜索（本地搜索的 `search-history` 不属网易云）；不新增设置项或持久化的视图/排序文件。
- Cached Songs 与 Downloads 保留现有的本地排序/队列规则（Cached Songs 继续用自己的 `...` 排序；Downloads 保持现有任务菜单）；选择模式与视图/排序不覆盖这两个页面。搜索分类结果不提供 Grid/List、排序或选择模式。
- 不改流地址年龄、8 GB 离线缓存、下载续传、音质档位、二维码登录、歌词抓取等既有规则。

## 约束

- API 请求仍只在 `neapi` 的单个串行 worker 中进行，页面只通过定时器取结果；worker 不调用 stock 函数/控件。
- 所有新状态有界、可失败回滚；kill switch `/mnt/mmc/m1plus-off` 下拒绝网络、队列写入与新页面操作，保持已有回退。
- 不扩大全局绘制范围或主循环范围；不改无关 stock 页面。新 UI 控件默认隐藏且 insensitive。
- 用户可见字符串进入 `tools/pod_i18n.py` 全部 13 种语言；图标进入 `tools/mod_icons.py`；不写新 hook 或 pin（如实现中确需新符号，按 `tools/pod_pins.py` 规则单独验证）。
- 列表缓存继续受 1 MiB/文件、256 文件、16 MiB 总量限制；队列/会话槽上限仍为 500 个网易云槽。磁盘/凭证/隐私规则不变，日志/toast 不输出 cookie 或签名 URL。
- 模块文档 `docs/modules/netease.md` ≤ 40,000 字节，同步更新 `docs/guide.md`；不改 `VERSION`、`test/golden.sha256`、`docs/history.md`。

## Approaches

- **方案 1：分两阶段，先只读浏览与播放操作，再账号写操作（已选）**。第一阶段把界面与本地管理习惯对齐，只用现有读接口、现有 Like/Download 动作和新增只读接口（喜欢列表、分类搜索）；写入操作留到第二阶段单独处理，风险与验证面分开。
- **方案 2：一次做完整管理**。包含歌单写接口与选择器；功能最全，但接口面、页面改动与固定地址改动最大，验证周期长，未选。
- **方案 3：只做布局对齐**。仅加网格/排序/分类等展示，不补管理动作；风险最低但不满足“优化管理方式”，未选。

第一阶段内已定的实现取舍（我的决定）：

- 视图/排序用共享 view-sort 卡片样式（与本地 Albums/Songs 相同的浮动卡片、tick 与方向副线），由启用列表页导航栏的 View & Sort 玻璃按钮打开（占用原 Search 槽位 x 168；这些页面不再显示 Search，Root 与搜索页仍显示 Search）。`...` 弹窗继续承担页面动作（Account / Refresh Data / 歌单或专辑订阅 / Settings / Download）。选择模式入口放在同一张卡片的 Select 行。
- 视图（Grid/List）与排序状态存在页面内存中，按“歌单列表 / 专辑列表 / 歌曲列表”三组共享，跨 Back 与子页保留；重新打开网易云页面或登录状态重置时恢复默认（歌单/专辑默认 Grid + Default，歌曲列表默认 Default）。不新增持久化文件。
- 排序只改变**显示顺序**：`np.rows` 与列表缓存仍保存 API 顺序；分页追加后重新计算显示顺序；点击、Play/Shuffle、选择都按显示顺序工作。
- Favorites 入口放在 **My Music → Favorites** 首行（复用已有 `Favorites` 翻译），内容是账号的 `specialType == 5` 喜欢歌单曲目；歌曲行星标在 Favorites 列表本身不显示（与本地 Favorites 列表一致）。
- 选择模式只覆盖浏览页的歌曲列表（歌单/收藏曲目、专辑曲目、歌手热门歌曲、每日推荐、榜单）；不覆盖搜索分类、Cached Songs、Downloads。批量动作只有 Download 与 Like/Unlike。
- Play Next / Play After 对未缓存歌曲异步取一次新 URL 后在当前播放队列插入会话槽记录；对已缓存歌曲立即插入本地缓存路径。一次只允许一个待完成的入队请求。

## 详细设计

### 1. 收藏（喜欢状态、Favorites 入口、星标）

**接口与数据**

- 新只读任务 `NE_KIND_LIKES`：`ne_api_likes(uid, gen)` 向 `/api/song/like/get` POST 表单 `uid=<uid>`（沿用现有 cookie/guard/重定向禁止/超时/2 MiB JSON/错误映射）；响应 `ids[]` 解析为有界喜欢集合，只接受数字或数字字符串 id（`NE_ID` 范围），去重。
- 喜欢集合保存在 `neplay` 的账号状态中（与现有 browse like pending 同属一个 auth generation）：开放寻址哈希集合，上限 `NE_LIKES_SET_MAX` 8192 个 id（首次需要时堆分配，约 128 KiB；超出上限的 id 不进入集合，作为已知限制记录在模块文档）。登录成功/收到 uid 后请求一次；失败不清空已有集合，下个页面定时重试周期（30 s，沿用现有重试节奏）或在重新进入网易云页面时重试；登出/登录切换（`ne_auth_gen` 变化）清空集合与 pending 表。
- 喜欢状态统一：`ne_liked(id)` 先看 pending 覆盖，再看集合；`ne_rec_liked(rec)` 对歌曲槽与浏览行都走该判断。创建网易云播放槽时用当前喜欢集合初始化 `slot.liked`；`ne_like_toggle` 成功路径与失败回滚同时更新集合、槽/浏览行和 pending 表，保持乐观显示、失败恢复并 toast `Try Again`。
- `ne_api_likes` 结果由 `ne_play_step` 与页面定时器消费；`ne_browse_sync` 的 auth 清理覆盖新状态。

- 喜欢集合加载前/加载失败时按“未喜欢”处理（与当前行为一致）：不显示星标、行菜单显示 Like、批量目标为 Like；集合到达后重绘。加载在途期间允许 Like/Unlike；若期间发生任何喜欢变更，丢弃该次过期集合结果，待 pending 清空后重新请求（同样适用于登录后首次加载与换账号后的重载）。

**界面**

- 网易云歌曲行（所有浏览歌曲列表、搜索 Songs 结果、Cached Songs、Downloads）标题右侧显示与本地 Favorites 相同的灰色实心星（10 px、`#8E8E93`、6 px 间距）；已喜欢时为标题预留 16 px，标题先截断，再在拟合后的标题后绘制星标。未喜欢行保持现有宽度。行内状态变化在下次重绘生效，pending 失败回滚后同步消失。
- Favorites 列表（喜欢歌单曲目页）不绘制行内星标；该页仍保留行菜单的 Unlike 与选择模式。
- **Favorites 入口**：My Music L1 首行新增 `Favorites`（现有翻译），位于 Recently Played 之前。点击时：
  - 若本次会话已解析过喜欢歌单 id，直接以标题 `Favorites` 打开现有歌曲列表（`NP_PLAYLIST_TRACKS` 路径）并使用该 id 的曲目/缓存/分页/播放规则；
  - 否则显示 Loading 并发起 `/api/user/playlist` 第 0 页（scope `PLAYLISTS`，`limit=50&offset=0`，已有列表缓存复用）；解析 `NE_ROW_LIKED` 行（`specialType == 5`，已由现有解析器置首）后替换为喜欢歌单曲目并加载；找不到时显示 `No Results`，错误按现有状态提示并可重试。`Created Playlists` 仍保留该行且依旧置首。
- **Now Playing / Queue**：Now Playing 的星标直接使用 `ne_rec_liked`，因此打开一首已喜欢的歌即显示已喜欢；切换后同步集合。Queue 页 Up Next 行中的网易云记录在标题后绘制同一灰色星标（用 `ne_rec_liked`，预留 16 px），非网易云/Subsonic 行保持现状；播放头不显示星标（更早曲目只出现在文件夹播放中，而文件夹播放不接受网易云入队，因此不扩展 Queue 页的更早曲目区）。Now Playing 的收藏点击仍调用 `ne_like_toggle`，不触碰 stock `myfav`。

### 2. 视图、排序与 A-Z 定位

**适用范围**

- 歌单列表：Recommended Playlists、Created Playlists、Subscribed Playlists（不含搜索分类结果、榜单与 Podcasts）。
- 专辑列表：My Music → Albums、Artist → Albums。
- 歌曲列表：歌单曲目（含 Favorites 与榜单曲目）、专辑曲目、歌手热门歌曲、每日推荐。

**View & Sort 入口与卡片**

- 在上述页面的导航栏，原 Search 玻璃槽（x 168）改为只图标的 View & Sort 玻璃按钮（新增 `pod_nav_sort` 类图标，正常/按下玻璃片），Search 在这些页面隐藏；Root、搜索页与其它页面保持 Search。页面标题/小标题宽度规则不变。
- 点击打开放入 `m1plus_nemusic` 资源件的共享 view-sort 卡片（复用 `patch/viewsort.c` 的绑定、宽高拟合、tick 与方向副线；无页面动作槽）。点外部或 Back 关闭；打开时先关闭现有行菜单/`...` 弹窗。
- 卡片行：
  - 视图组（仅歌单/专辑列表）：**Grid**、**List**，当前视图带 tick；点击立即切换并更新 tick，卡片保持打开。
  - 排序组：行标题与当前方向副线随语言拟合；点击未选行按默认方向选中，点击已选行反向（Default 行无方向、不可反向）。方向副线支持现有 A–Z / Z–A、Newest First / Oldest First，以及本次为 Default/计数排序补充的无方向与 Most First / Fewest First 两种情况；共享 `viewsort` 做兼容扩展，本地页面行为不变。
  - 歌单列表：**Default**（API 顺序）、**Title**（A–Z / Z–A）、**Tracks**（Most First / Fewest First）、**Plays**（Most First / Fewest First）；默认 Default。Tracks 用解析的 `track_count`，Plays 用 `play_count`，缺失按 0，同值按 Title A–Z 再按原顺序。
  - 专辑列表：**Default**、**Title**（A–Z / Z–A）、**Artist**（A–Z / Z–A；Artist→Albums 隐藏此行，因为该列表 `sub` 存年份且歌手都相同）、**Year**（Newest First / Oldest First，用解析的年份）；缺失标题/歌手/年份排在有值项之后（两个方向都如此），同值按 Title A–Z 再按原顺序；默认 Default。
  - 歌曲列表（仅排序组）：**Default**、**Title**、**Artist**、**Album**（后三者为 A–Z / Z–A）；缺失值居后；同值保持 API 顺序；默认 Default。
  - **Select** 动作行：仅在歌曲列表出现，点击关闭卡片并进入选择模式（见第 4 节）。
- 文本排序使用本地同款名称顺序（`cc_name_keys` / `cc_key_cmp` / `cc_name_initial`，含中日文拼音/假名首字母、`"#"` 归组）。Default 不显示方向线也不反向。

**排序与显示顺序**

- `np.rows` 继续是 API 顺序的权威行数组（缓存/分页逻辑不感知排序）。增加每帧显示索引映射（`order[]`），所有绘制、命中、`np_activate_row`、Play/Shuffle 起始队列、行选择、已加载计数均按显示顺序；分页追加行后重建映射并保持滚动夹紧。
- 排序变化：重建映射，重新计算 A-Z 分区/轨道，滚动回到顶部（与 Cached Songs 切换排序一致）。视图切换：保留首个可见逻辑行的行号（夹紧到新布局），按新布局重绘；分区/轨道只在列表模式且 Title 排序时存在。
- 歌单/专辑列表分页逻辑继续按 API offset 追加、去重、上限 1000；网格/列表都显示底部 `Showing first 1000 ...` 说明（如适用）。切换分类/返回/错误逻辑沿用现有。

**Grid 视图**

- 歌单 Grid：两列 144 px 方形封面（8 px 圆角，左右 12 px 边距、8 px 列距，190 px 格高、200 px 行距，参照本地 Playlists/Albums 网格）；封面下 18 px 白色名称（单行省略）与 15 px 灰色副行：`track_count > 0` 时显示本地化 `%d tracks` / `%d track`，否则沿用该行现有 `sub`。点击打开歌单曲目页；无格内菜单。空显示 `No Results`。
- 专辑 Grid：同样两列 144 px 封面布局；副行沿用该行 `sub`（我的专辑为歌手，歌手专辑为年份；为空则不显示第二行）；点击打开专辑曲目页。
- 封面仍经 `necover.c` 缓存读取（通用封面目录/缓存封面目录按现有规则），使用有界网格 tile 环（最多约 12 个 144 px tile，按可见区邻近替换；占位图直到封面到达），加载每 tick 限量、后台/熄屏取消排队、不在绘制中解码。列表行保持现有行样式与封面尺寸。
- 封面缓存键和下载参数不改；网格只需已有 250 px 小封面即可绘制，不强制请求大图。

**A-Z 分区与索引轨道**

- 仅当当前列表为**列表模式**、排序为 **Title**（A–Z 或 Z–A）且有行时启用；网格模式、其他排序不显示分区与轨道。复用 `patch/azlist.c`（与 Songs/Albums 相同的 sections/pinned header/rail/bubble），在 `m1plus_nemusic` 资源件加入其隐藏控件（`sg_rail`、`sg_bubble`、分区/轨道样式标签），页面绑定同一读取 Settings > Library 的 Index Rail / Section Headers 开关。
- 分区按显示顺序的标题首字母（共享 `cc_name_initial`/`az` 规则，Z–A 镜像），28 px 分区头、20 px 白字、固定头黑底不透明；行 y、命中测试与滚动内容高度全部经共享 `az_*` 映射，不再直接用 `row * pitch`。显示轨道时行右侧让出 26 px（标题、副行、`...` 区域与细线相应内缩）；点击分区头/轨道不触发播放/菜单；拖动轨道跳到分区首行。列表排序/视图切换按上一节重建并重置/夹紧滚动。

**数据解析与列表缓存**

- `ne_row_t` 增加排序/展示所需元数据：`track_count`（歌单行 `trackCount`）、`year`（专辑 `publishTime` 解析的 4 位年份，已有 `ne_release_year` 逻辑复用）；现有 `play_count` 字段开始用于网易云歌单/专辑的 `playCount`（Cached Songs 仍用缓存索引自己的播放计数，互不冲突）。所有解析仍做有界长度/数值校验，缺失为 0。
- 列表缓存格式升级为 `M1NL3`，行记录增加 `play_count`、`track_count`、`year` 三个无符号字段；旧 `M1NL2` 文件按现有“损坏/无效即未命中并删除”规则丢弃，不做迁移。上限、原子写、owner 校验、trim 与去重不变。
- 新行字段由 `neparse` 从现有端点填充；继续拒绝非法 id、截断长字符串与非法数值。

### 3. 搜索分类

- 搜索入口不变：键盘 Done 后进入搜索结果帧，标题为查询词，保留上次查询。结果帧顶部（导航栏下）新增一排分类 chip：**Songs / Playlists / Albums / Artists**，沿用 Artists 筛选 chip 的样式与测量（16 px 文字、26 px 高、28 px 行距、选中 `#2C2C2E` 白字、未选中 `#AAAAAA`、按语言测宽换行），默认选中 Songs；内容区从 chip 行下方开始。小标题/大标题沿用现有搜索页规则。
- 切换分类：清空当前列表与分页状态、offset 0、丢弃旧 generation 的进行中请求并显示 Loading；结果、错误、重试与空状态沿用现有列表规则。每个分类分别缓存/分页（50 行/页，上限 1000，去重），列表缓存 key 加入分类（如 `id=search-<category>-<fnv1a32(query)>`），公开结果不带 uid；查询词与分类一起决定缓存命中。分类保存在搜索帧中，进入子页再 Back 恢复该分类与滚动。
- 接口仍用 `/api/search/get`，按分类传 `type`：Songs=`1`（`result.songs[]`，行为与现在一致：Play/Shuffle、行菜单、喜欢、下载、paging/cap/truncated）；Playlists=`1000`（`result.playlists[]`，解析为歌单行：id/name/封面/曲目数/创建者信息填 `sub`，点击打开歌单曲目页）；Albums=`10`（`result.albums[]`，解析为专辑行：id/name/封面/歌手，点击打开专辑曲目页）；Artists=`100`（`result.artists[]`，解析为艺人行：id/name/别名/头像，点击打开现有 Artist L1 热门歌曲/专辑页）。`result.hasMore`/`more` 与 `songs` 相同处理；补齐解析器对 `coverImgUrl` 等分类字段的兼容，非法行跳过、截断/上限规则不变。
- 仅 Songs 分类显示 Play/Shuffle 药丸；其它分类隐藏药丸且不显示播放按钮。搜索页（含结果）保留 Search 玻璃按钮与 `...` 弹窗（现有动作），不提供 View & Sort/选择模式；行内的喜欢星标按第 1 节显示。

### 4. 选择模式（歌曲列表）

- 入口为 View & Sort 卡片的 **Select** 行（仅第 2 节歌曲列表）。进入时：
  - 清空选择位；导航栏 Back 变为玻璃 ×（取消/退出），小标题显示 `Select Items`，有选中后显示 `%d Selected`（复用现有翻译）；隐藏/禁用 Search（本已替换）、View & Sort、`...` 与 Play/Shuffle 药丸；右侧显示 `Select All` / `Deselect All` 玻璃药丸（复用共享 `selmode` 样式与测宽）。
  - 歌曲行左侧出现 26 px 圆形标记列（如共享 `selmode` 的 30 px 列），封面与文字右移列宽，行文字区域相应变窄；已选中行加 `#121212` 浅白底；`...` 区域与行菜单禁用，点击行任意位置切换标记。非歌曲行/分组若存在不可标记。
  - 底部 64 px 浮层栏居中玻璃胶囊，两个图标按钮：**Download** 与 **Like / Unlike**（复用共享 select bar/玻璃切片与禁用态；无标记时按钮变暗且不可点）。Select All 仅作用于当前已加载的全部歌曲行；选择模式期间暂停自动加载下一页，滚动仍可用。退出选择模式恢复原导航栏、行布局与滚动位置夹紧。
- **Download**：收集已标记行，调用现有 `ne_dl_add`（复用加队 toast 与上限/重复判断），然后退出选择模式；下载队列/行状态按现有规则更新。
- **Like / Unlike**：目标状态为“若所有已标记行都已喜欢则全部 Unlike，否则全部 Like”。只对需要变更的行逐条顺序发送现有 `ne_api_like`（同一时刻最多 1 个请求在途，由页面/会话定时器推进）；每条先乐观更新集合与行星标，失败逐条回滚该行并保留其余成功结果；全部结束后退出选择模式，有失败则 toast `Try Again`。处理中忽略重复动作与 Select All/标记修改；Back/× 在未开始或等待期间取消剩余未发送项并恢复其状态，已发出的请求按现有结果消费与回滚规则结束。离开页面/登出时未完成项按现有 auth/drop 规则清理。

### 5. Play Next / Play After（网易云歌曲入队）

- 网易云歌曲行的 `...` 菜单（浏览歌曲列表、搜索 Songs 结果与 Cached Songs；不含 Downloads 与非歌曲/节目行）增加一组 **Play Next**、**Play After**：使用现有行菜单的 6 行布局（Play Now / Like | Play Next / Play After / Download / Cancel Download 等按状态组合，保留分组细线；必要时只调整 `build_nemusic_page` 的网易云菜单行数与玻璃，不改本地页面菜单）。
- 可入队的播放状态沿用本地 Up Next 的拒绝规则（`upnext_refusal` / `upnext_add`）：Radio 运行、DLNA 服务运行、当前播放类型为流类型（2、3、`0xf0`、`0xf1`）或文件夹播放（播放类型 1）、kill switch 生效时，行菜单不显示 Play Next / Play After（点击路径仍统一校验并 toast 对应既有提示）。现有 NePlay 的队列扫描、URL 刷新与 Hook 51 只覆盖 `PLAY_QUEUE` 前 1000 条记录；入队要求插入后队列长度 ≤1000 且插入位置在该扫描窗口内，否则拒绝并 toast `Queue is full`，不改现有扫描上限与每 tick 成本假设。
- 行为接口由 `neplay` 新增（名称以实现为准，语义固定）：`ne_queue_add(rows, n, after)` 在 UI 线程调用：
  - 空闲/没有活动队列：等同从第一首开始播放（复用 `ne_play_start`；不额外打开 Now Playing，返回“已开始”状态不 toast，匹配本地 Play Next/Play After 空闲行为）。
  - 已有活动播放队列（本地、Subsonic 或网易云）：把选中行作为网易云会话槽插入当前 `PLAY_QUEUE`：`after=0` 插在 `mclGetPlayPos()+1`，`after=1` 追加到队尾；多行保持顺序。使用现有 `pod_queue_insert`（即 `upnext` 的队列插入引擎与拒绝条件/锁规则），插入行的 `stSongInfo` 使用会话 `REC_ID`、生成的 `REC_NAME`、真实标题/歌手/专辑字段、`REC_PATH`（缓存路径或流 URL）与 `REC_TYPE 8`。
  - 已缓存歌曲：立即创建本地缓存槽（`local/cached=1`、缓存路径、缓存的封面/音质/大小元数据）并插入，离线可用。
  - 未缓存歌曲：先通过现有 URL 接口请求该歌曲的新鲜播放地址（按当前保存音质，一次只允许一个待完成入队请求；重复点击/请求中忽略并 toast `Try Again` 或不再发请求），结果由会话定时器消费后插入。请求期间若队列被替换/停止、Radio 启动、kill switch 生效或无法插入，则丢弃结果并 toast 对应原因（`Try Again`/`Not available while streaming` 等），不留下空槽或半条记录。
- 会话扩展：当前有网易云会话时，在会话槽数组末尾追加新槽（分配同一 base 块内未用的 `REC_ID`；总槽数不超过 `NE_QUEUE_MAX` 500，超出返回 Queue is full）；当前是本地/Subsonic 会话、没有网易云会话时，创建一个仅管理这些入队槽的网易云队列会话（不调用 `pod_start_player`、不改当前播放类与播放模式），插入后由会话定时器接管 URL 保活、过期刷新、封面/歌词/喜欢/信息页，并在这些网易云行全部离开队列后按现有会话结束逻辑清理。入队行使用 `ne_rec_ours` 识别，参与现有 URL 预取/刷新窗口与 Hook 51 的启动刷新；Queue 页、锁屏与迷你条沿用现有读取。
- 结果与提示：成功 toast `Playing Next` / `Added to Queue`；失败按原因 toast 现有键（`Not available while streaming`、`Not available while DLNA is on`、`Queue is full`、`Not enough memory`、`Connect to Wi-Fi first` / `No Wi-Fi`、`Try Again`）；空闲开始队列不 toast。插入后会话若被后续 `ne_play_start`/stop/登出/模式切换替换，按现有会话清理规则放弃。
- 限制：网易云入队槽与既有网易云槽共享 500 上限；活动队列插入后超过 NePlay 的 1000 条扫描窗口时拒绝；已过期 URL 依赖现有 8 行预取与 Hook 51 启动刷新，不新增后台下载/预取；目前一次只允许一个未完成的入队请求。

### 6. 共享播放器界面与隔离

- Now Playing：星标读取统一后的 `ne_rec_liked`，初始即反映账号喜欢状态；切换调用 `ne_like_toggle` 并同步集合/槽/浏览行；星级样式、Favorites 风格与 stock `myfav` 隔离规则不变。
- Queue：Up Next 行中的网易云记录显示灰色喜欢星标（`ne_rec_liked`），标题拟合为其留 16 px；播放头不显示；更早曲目区、非网易云/Subsonic 行保持原规则；队列定时/回前台重绘时刷新。Queue 行菜单的 Play Next / Play After / Remove from Queue 对入队的网易云槽照常工作（识别为网易云记录，不触碰本地文件）。
- 其余共享界面继续按 `docs/modules/netease.md` 的隔离规则：网易云歌曲不进入本地 Favorites/历史/统计/Queue History/本地 scrobble；信息页/封面/歌词/音量/输出等行为不改。

## 涉及文件与接口

| 文件/模块 | 改动 |
|---|---|
| `patch/neapi.c` / `.h` | `NE_KIND_LIKES` + `ne_api_likes(uid, gen)`（`/api/song/like/get`）；搜索分类 scope/type（`/api/search/get` 的 `type=1/10/100/1000`）；入队 URL 请求结果分类（避免与 prep/refresh 的 URL 结果混淆）；解析器对接 |
| `patch/neparse.c` / `.h` | 喜欢 ids 解析；搜索 albums/artists/playlists 结果解析与字段兼容；歌单 `track_count`/`play_count`、专辑 `year` 元数据；列表缓存行字段 |
| `patch/nelist.c` | 列表缓存 `M1NL3` 行字段与旧格式未命中/删除；搜索分类 key 由页面传入 |
| `patch/neplay.c` / `.h` | 喜欢集合、`ne_liked`、槽/浏览/NP/Queue 同步与回滚；会话槽扩展、仅队列会话创建、入队 URL 待完成状态、`ne_play_step` 消费 |
| `patch/nepage.c` | 排序/视图状态与 `order[]`；View & Sort 卡/Select 卡动作；Grid 绘制与 tile 环；A-Z 绑定（共享 `azlist`）；搜索分类 chips；Favorites 解析入口；选择模式与批量下载/喜欢；行菜单 Play Next/After；星标绘制与标题拟合 |
| `patch/queuepage.c`（+必要的小型共享绘制辅助） | Queue 网易云行的灰色喜欢星标与标题留白；不改本地/Subsonic 星标规则 |
| `patch/viewsort.c` / `.h` | 兼容扩展可选“无方向行”和计数方向（Most First/Fewest First）；本地页面默认行为不变 |
| `patch/azlist.c` 等共享模块 | 复用，不加 NetEase 专属分支；仅补需要的导出/控制 |
| `tools/pod_ui.py` | `build_nemusic_page` 加 view-sort 卡、A-Z 隐藏控件、Select All/选择底栏与网格样式标签；菜单行/玻璃数量按需；所有控件默认隐藏且 insensitive |
| `tools/pod_i18n.py` | 新增 `Default`、`Tracks`、`Plays`、`Most First`、`Fewest First` 等（及缺失的分类/标签键）全部 13 语言 |
| `tools/mod_icons.py` | View & Sort 图标（如需）及 13 语言无关的玻璃片/图标资源 |
| `tools/preview/preview_netease.py` | 新增 Favorites/星标、歌单/专辑 Grid、View & Sort 卡、搜索分类、选择模式、Play Next/After 行菜单预览 |
| `test/pod/netease.py` | 新增 likes/favorites、view-sort/A-Z/grid、search categories、select mode、queue insert、list cache 迁移测试；更新受影响的 popup/菜单/导航/My Music 断言 |
| `docs/modules/netease.md`、`docs/guide.md` | 当前行为、接口表、限制与用户说明 |

## 测试与验证

- 在 `test/pod/netease.py` 增加/扩展 Unicorn 用例：
  - 喜欢接口请求表单/错误映射/上限截断；喜欢集合加载、登录变化清理、加载在途期间发生喜欢变更时丢弃过期结果并回充、未加载/失败按未喜欢处理、toggle 成功与失败回滚、pending 状态；行星标/标题拟合；Favorites 入口解析 liked 歌单 id、缓存/失败/重试及曲目页行为；NP 初始星标、Queue 页星标（仅 Up Next 网易云行有，播放头/本地/Subsonic 行规则不变）。
  - View & Sort 卡片的行集合、tick/方向线、Default 不可反向、排序顺序（含缺失值/Tie/多语言名称）、显示顺序对点击/Play/Shuffle/分页追加的影响、Grid/List 布局与命中、封面加载占位、A-Z 分区/轨道/设置开关/pinned header 与滚动/标题留白。
  - 搜索四分类请求参数、结果解析与行类型、打开子页与 Back 恢复、分类缓存 key/分页/去重/上限/错误、仅 Songs 显示播放药丸。
  - 选择模式 chrome/标记/Select All/暂停分页；批量 Download 调 `ne_dl_add`；批量 Like/Unlike 顺序请求、乐观更新、部分失败回滚与 toast、取消/离开行为。
  - Play Next/After：空闲开始队列、活动本地队列/网易云队列插入位置与顺序、缓存歌曲离线立即入队、未缓存 URL 请求与失败/过时保护、仅队列会话创建与结束时清理、500 槽上限、队列长度/位置超过 1000 条扫描窗口、Radio/DLNA/kill switch/文件夹或流播放类型拒绝与 toast、菜单行显示状态（含搜索 Songs 行）、插入行在 Queue/NP/封面/歌词/刷新中的表现。
  - `M1NL3` 往返/上限/旧 `M1NL2` 未命中删除；解析器非法字段/截断/资源上限回归；`tools/preview/preview_netease.py` 生成新预览并用 `tools/peek.py` 检查。
- 运行聚焦 `TEST=netease/...` 段、i18n/assets/预览检查及完整的 `make dev`；不改 `VERSION`、goldens、`docs/history.md`，不暂存 `AGENTS.md`。真机音频连续性/蓝牙/队列时序仍按仓库惯例只在 Unicorn 测，不宣称硬件验证。
