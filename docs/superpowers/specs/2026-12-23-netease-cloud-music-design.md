# 网易云音乐直连模块设计（首版）

> 性质：实现前的设计定稿。现行行为、接口、容量与限制以
> [NetEase Cloud Music](../../modules/netease.md) 为准；外部接口细节必须经实测确认，不得把
> 「待 spike」当作已验证事实硬编码。

## 1. 意图与原因

在 Shanling M1 Plus（官方 V2.3 + 本固件）上直接播放用户自己的网易云音乐账号，不依赖外部 NAS/电脑中转：

- 手机网易云 App 扫码授权登录，账号自身的会员（VIP/SVIP）权益决定可播放的完整曲目与音质。
- 音质按网易云定义的 `level` 档位可选，按所选档位请求原始音频流，不转码、不加音效，交给
  `hciplayer` 解码。
- 界面采用类电台（Radio）的独立多层级轻量列表，不走 Subsonic 的 `lib_src_t` 曲库来源骨架：
  不混本地曲库、不建全库本地索引、不做 Cover Flow。

## 2. 目标、非目标与反目标

### 2.1 目标（首版）

- **纯固件独立直连**：HTTPS、登录态、接口参数与解析都在 MIPS C 负载内完成，经
  [network](../../modules/network.md) 的 `net.c` 发出；证书严格按固件 CA（`M1_CA`）校验，绝不关校验。
- **扫码登录与凭证管理**：本地编码并绘制二维码；cookie 存 TF 卡；支持过期刷新、失效重登、退出登录
  （二次确认），并提供手动 cookie 文件导入作为风控备用通路。
- **类电台轻量列表**：一个主列表窗口配内部层级栈（Back 退一级、根级关闭、保留各层滚动位置），另有
  扫码登录页与音质 picker 页。
- **四个板块**：推荐（推荐歌单、每日推荐）；播客（网易平台播客/声音节目，非 RSS，与现有 RSS
  `Podcasts` 模块隔离，我的订阅 + 发现/热门 + 单集列表与播放）；我的音乐（近期、创建、收藏、专辑）。
- **音质按 `level` 可选**：选择器用网易档位命名（第 7 节），展示实际返回档位与格式，明确处理试听/无版权曲。
- **方案 A 播放**：独立页面点播放后，用 Subsonic 式流地址队列记录交 `pod_start_player`
  （stock `start_player`），获得原生进度/seek、播放模式、Queue 页、锁屏与迷你条体验；由后台预取窗口 +
  UI 有界刷新 `PLAY_QUEUE` 保证时效 URL 不过期。
- **基础专辑封面**：列表缩略图与 Now Playing / 锁屏 / 迷你条封面（复用 Subsonic 的服务器封面缓存与
  叠画机制）。
- **红心 = 网易“喜欢/取消喜欢”**：拦截 stock 写本地 `myfav` 的逻辑（Subsonic 的 `ls_favorite` /
  `RET_STOP` 模式）。
- **听歌上报到网易**：累计播放满 30 秒后后台向网易上报一次播放记录，让“近期”随本机听歌更新。

### 2.2 非目标（首版不做）

- 同步歌词（串流 lyrics 维持现状，不改 `lyrics.c` / hook 43 / hook 49）。
- 下载音频到卡、`.part` 续传、离线清单。
- 全局搜索（搜全网歌曲/歌手/歌单）；审阅若要加须明确追加范围。
- 排行榜、私人 FM、MV、评论、播客订阅写操作；多账号并存切换（换账号 = 退出重登）。
- 第三方音源解锁（严禁接入 `unblock`/`matchID` 等替换音源）：只播网易按账号权限返回的官方 CDN 地址。

### 2.3 反目标（即使“能响”也算失败）

- 把约 30 秒试听当整首播放，或把低档流标称成无损/Hi-Res。
- UI 线程发 HTTP 或做重 JSON 解析；worker 线程碰 widget、调 stock 函数或直接改 `PLAY_QUEUE`。
- 流地址写进本地 `recentplay`/`oftenplay`/`myfav`（数据库文件），或在 Info 页展示带 token/签名参数的
  完整流 URL。
- 新 hook 不 pin、异常不回退 stock；扩大全局 paint 或主循环范围；破坏 `/mnt/mmc/m1plus-off` kill
  switch 或 crash guard。
- 与本地音乐、Subsonic、Radio 抢 PCM 或串改对方的星标/封面/锁屏状态。

## 3. 约束与仓库安全底线

1. **负载无 `.bss`**：`tools/pod.py` 编译非 PIC MIPS32r2 负载，要求 `memsz == filesz`、无 `.bss`。
   禁止零初始化的文件级 static 变量/数组；模块状态用非零初始化结构体，或初始化时 `calloc`。
2. **`net.c` 单点拥有 libcurl**：不另写 easy 封装；给 `net_req_t` 加可选 POST 字段（6.1）。
3. **线程纪律**：网络/加密/JSON 解析/封面下载都在 detached worker；API 请求走单个串行 worker 队列
   （另可 1 个封面 worker），避免并发风控与内存峰值。worker 只写模块级缓冲（互斥锁 + `gen` 标记），
   **绝不调 stock 函数、碰 widget、读写 `PLAY_QUEUE` 或调 `mclGetPlayPos`**；播放位置由 UI 定时器读取
   后发布快照。UI 只用 250/500 ms 页面/会话定时器读快照，锁内有界更新队列；页面销毁置 cancel 标志
   （`net_perform` 的 `xfer` 回调中止传输），worker 结果写模块缓冲而非页面私有内存。
4. **Hook 与 pin**：新 pin 写 `tools/pod_pins.py` `<X>_SITE`/`<X>_PINS`（目标字、delay slot、依赖指令、
   prologue），进 `pod.py` `check_pins(...)`、hook-overlap 元组与 `--undefined` manifest；用
   `tools/reach.py` 查 boot 可达性并写入 [payload](../../modules/payload.md) Hook sites 表。字节不匹配
   构建失败；hook 异常或 `/mnt/mmc/m1plus-off` 存在时立即回退 stock；同步更新
   `test/demo_diff.py`、`test/pod/rows.py`、`test/pod/lyrics.py` 与 `test/pod/harness.py` 桩。
5. **凭证与隐私**：正式 cookie 在 `/mnt/mmc/.m1plus/netease-cookie`，临时文件 + fsync + rename 原子写；
   **不加进 `SETTING_FILES`**。文档写明持卡者可复用登录态；日志/toast/Info 页不输出完整 `MUSIC_U` 或
   带签名参数的流地址。
6. **工程纪律**：特性分支不动 `VERSION`、`test/golden.sha256`、`docs/history.md`；用户可见字符串进
   `tools/pod_i18n.py` `_t(...)` 13 语言；图标进 `tools/mod_icons.py`；C 改后 `make format`，绝不
   `ruff format`；借用代码保留许可证署名与模块文档 `Sources` 出处，参考代码只在外部临时目录阅读，绝不执行。

## 4. Approaches（方案对比与已选结论）

### 4.1 播放引擎路线

- **方案 A：独立轻量列表 + Subsonic 式流地址队列（`start_player`）+ 预取窗口刷新队列 URL ——【用户已选】**
  - 列表页自管（仿 `radiopage.c`），不实现 `lib_src_t`；起播时构造 stock `stSongInfo` 队列记录交
    `pod_start_player`；后台批量预解析 URL，由 UI 线程有界刷新 `PLAY_QUEUE` 后续记录地址。
  - 优势：Subsonic 已在 V2.3 真机验证原始 FLAC 流走该队列播放；原生进度/seek、播放模式、Queue 页、
    锁屏/迷你条和输出切换全部现成；hook 28（`sbs_play_record`）已对所有 `http(s)` 流路径跳过
    `add_playrecord`，天然不写本地历史。
  - 代价与对策：网易 URL 有时效（公开实测 `expi` 常见约 1200 秒），且 stock 会复制队列并预加载下一首。
    对策：**初始入队的每一行都先带真实新鲜 URL**（10.2），后续靠“未播窗口新鲜度维护 + 预加载失效”刷新
    （10.3），不在播放热函数上挂网络逻辑。
- **方案 B：仿电台自管引擎（`mcl_tidalStartPlayer`）+ 自建歌曲 Now Playing ——【未选，仅作退路】**
  - 未选原因：电台逻辑为直播流设计（只有 Stop、无 seek、NP 无进度），要重做进度拖动、随机/循环和整套
    NP/锁屏/迷你条接管，交互与真机验证面大得多。
  - 退路条件：仅当二进制侦察证明在 `PLAY_QUEUE` 上做安全地址替换会破坏 stock 内存所有权时，才向用户
    提议改 B，实现者不得自行换方案。
- 不走 `lib_src_t`：用户要轻量列表，且现有代码有“非空 `src` 即 Navidrome”假设，接第二来源解耦面大。

### 4.2 音质选择方式

- 考虑过自定义三档名称（无损优先/320k 优先/省流）的固定回退链；**用户改为选择“音质使用网易云音乐定义
  的方式可选进行播放”**。因此选择器直接用网易 `level` 档位命名与参数（第 7 节），回退与提示规则见 7.3。

## 5. 架构与文件划分

前缀 `ne`，新 `.c` 全进 `tools/pod.py` sources、`--undefined=` 与 `patch/entries.h`。首版边界（最终拆并见
[netease](../../modules/netease.md)）：

| 文件 | 职责（边界） |
|---|---|
| `patch/necrypt.c` / `.h` | 纯函数：Base64、AES-128-CBC、RSA-1024 公钥模幂；随机源由外层读 `/dev/urandom` 传入；MD5 复用 `sbn_md5`。 |
| `patch/neapi.c` / `.h` | 会话与接口层（仅 worker）：cookie 读写合并、请求头、`Set-Cookie`、`net_perform`、有界 JSON 解析成纯 C 快照。 |
| `patch/nepage.c`（可拆 `nelogin.c`） | 主列表层级栈、列表绘制/事件、根页 `...` 卡、音质 picker、扫码/导入页、定时器拉 worker 结果。 |
| `patch/neplay.c` / `.h` | 播放桥：会话曲目表、`REC_ID` 映射、起播准备、新鲜度表、UI 应用刷新、喜欢、封面、归属判定。 |
| `patch/necode.c` / `.h` | QR 编码（Model 2 byte mode，>=120 字节输入）；输出矩阵供页面画矩形，不写图片。 |
| `patch/net.c` / `net.h` | 加可选 `post`/`post_len`（6.1），默认 GET 逐字节不变。 |
| `tools/pod_pages.py` / `pod_ui.py` / `pod.py` / `pod_pins.py` | 页面/布局/pin 表。 |

容量常量：列表单歌单/专辑曲目显示上限 **1000** 首（超出底部 caption 说明），普通分页每页 **50** 条
（滚到底自动续拉）；会话队列 `NE_QUEUE_MAX = 500`，流地址 `NE_URL_MAX = 512`（长度 `>=512` 拒用，绝不
截断签名 URL）；单次 JSON 上限 **2 MiB**，曲目元数据按每批 **100~200** 个 id 拉取后一次提交 UI 快照。

## 6. 网络层与接口加密策略

### 6.1 `net_req_t` POST 扩展

`patch/curlopts.h` 已有 `CURLOPT_POSTFIELDS`（10015）与 `CURLOPT_POSTFIELDSIZE`（60），harness 已 mock；
`patch/net.c` 的 setopt 顺序未显式设 `CURLOPT_HTTPGET`（仅 `NET_HEAD` 设 `CURLOPT_NOBODY`）。

- 在 `net_req_t` 的 `/* answered */` 字段之前新增：`const char *post;` 与 `unsigned post_len;`。
- `net_perform` 中：当 `r->post` 非空且未设 `NET_HEAD` 时，`SET(CURLOPT_POSTFIELDS, r->post)` 和
  `SET(CURLOPT_POSTFIELDSIZE, (long)r->post_len)`。`r->post == NULL` 时行为完全不变；`r->post` 指向非
  NULL 空串且 `post_len == 0` 表示空 body POST；缓冲区由调用方保活。禁止 `post` 与 `NET_HEAD` 同用。
- `Content-Type: application/x-www-form-urlencoded`、`Cookie`、`Referer: https://music.163.com` 通过
  `r->headers` 用调用方栈上的 `curl_slist` 节点传入（零堆分配）。
- **防凭证重定向泄漏（硬规则）**：凡带 `Cookie` 的 API 请求设
  `flags = NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW` 且 `redirs = 0`——遇到 3xx 不跟随，
  按状态码异常处理。响应头经已有 `r->header` 回调读取 `Set-Cookie`，无需新增回调。
- 封面图片下载不带 Cookie、不设 `NET_NOFOLLOW`（允许少量 https 跳转、`NET_NODOWNGRADE`）。
- 测试覆盖网络用例并更新 [network](../../modules/network.md)。

### 6.2 接口包装与加密优先级（避开 `xeapi`）

外部公开源码阅读所得（`NeteaseCloudMusicApiEnhanced/api-enhanced` 的 `song_url_v1.js`、
`login_qr_key.js`、`login_qr_check.js`；上游已 archive，固件不应依赖任何第三方包装服务）：

- 播放地址逻辑路径 `/api/song/enhance/player/url/v1`，参数 `ids`（JSON 数组字符串如 `"[123,456]"`）、
  `level`、`encodeType`（上游传 `"flac"`）；上游现用 `xeapi`，底层仍是 `/api/...`。
- 扫码 `type: 3`：`/api/login/qrcode/unikey` 得 `unikey`，`/api/login/qrcode/client/login` 传
  `key`、`type: 3`；二维码文本 `https://music.163.com/login?codekey=<unikey>`，本地生成，不调生成图片
  接口。
- `xeapi` 需要密钥信封、`X25519 ECDH`、`HKDF-SHA256`、`AES-GCM` 等，MIPS C 负载体积与维护成本过高。

传输层按优先级尝试（结果缓存到本次会话）：
1. **纯 `/api/` 表单 POST（不加密 body）+ Cookie**：主机 `music.163.com` 或
   `interface.music.163.com`（HTTPS，宏集中 `neapi.h`）。
2. **`weapi` 表单 POST**：`/api/` 换 `/weapi/`，body 为 `params=<base64 AES-CBC 密文>` 与
   `encSecKey=<RSA 公钥加密 hex>`（16 字节随机 key 两次 AES-128-CBC；RSA 1024 位公钥模幂 `0x010001`）；
   `csrf_token` 取 `__csrf`。
3. **首版禁区 `xeapi`**：若关键接口纯表单与 `weapi` 均不通、只有 `xeapi` 可用，则**停下回报用户**
   决策，实现者不得擅自加 `xeapi`。

### 6.3 Cookie 组装与失效判定

- `Cookie` 头由白名单键拼接：`MUSIC_U`、`__csrf`（若有）、`MUSIC_A`、`NMTID`，加固定 `os=pc` 和
  `appver=<宏>`（集中在 `neapi.h`）。
- 每次响应 `Set-Cookie` 若含白名单新值则合并进内存；登录成功立即原子落盘，日常刷新合并后最多每 60 秒
  写一次卡（减少闪存磨损）。
- 登录失效判定：业务 `code == 301` 或账号接口返回 `account == null`/`profile == null` 但本地有 cookie
  → 置“登录已过期”，停止自动业务请求，UI 提示重新扫码；保留音质设置与文件，重新扫码成功后恢复。

## 7. 音质档位与选流规则（核心诉求）

### 7.1 选择器档位（网易 `level`）

| 显示名（中文 / 英文副标 level） | `level` | 典型格式 | 权限说明 |
|---|---|---|---|
| 标准 / `standard` | `standard` | MP3 ~128 kbps | 基础 |
| 较高 / `higher` | `higher` | MP3 ~192 kbps | 基础 |
| 极高 / `exhigh` | `exhigh` | MP3 ~320 kbps | 部分曲或会员 |
| 无损 / `lossless` | `lossless` | FLAC（SQ） | 多需 VIP |
| Hi-Res / `hires` | `hires` | FLAC（高采样） | 多需 SVIP |
| 超清母带 / `jymaster` | `jymaster` | 母带高码率流 | SVIP 档 |

- **排除的网易 level**：`sky`、`vivid`、`dolby` 为多声道空间声流，非纯保真档；`jyeffect` 为音效处理流。
  `level` 用字符串表存储，以后加档只需扩表和 `CHECK_ACTIONS`。
- **默认档位**：`lossless`（无损）。
- **持久化**：`ACT_NEQUAL`（值行，默认无损）与 `ACT_NEQUALSET`（check picker）；文件 `NEQUAL_FILE`
  = `/mnt/data/m1plus/netease-quality`，存 `'0'..'5'` 单字符（读越界回默认无损），用
  `home_set_digit`/`home_write_atomic` 写；加入 `SETTING_FILES`（维护 `INFO_DUR`/`INFO_SFOLD`）与
  `patch/setfiles.c`（`K_CHAR` 及计数）；`patch/m1plus.c` 的 `pick_tab` 加 pick 与值文本。

### 7.2 请求与响应字段

- 请求：`/api/song/enhance/player/url/v1`，`ids` = `"[id1,id2,...]"`（设计按每批最多 16 个 id，若实测
  支持 32 可调大）、`level` = 所选 level、`encodeType` 默认 `"flac"`（按实测事实调整低档参数）。
- 响应 `data[]`（`code == 200`）：每项 `id`、`url`、`level`（**实际返回档位**）、`type`（`flac`/`mp3`）、
  `br`、`sr`、`size`、`expi`（秒，缺省按 1200）、`freeTrialInfo`、`fee`。按 `id` 字符串配对，不假设返回
  顺序；id 超 32 位，统一按字符串处理/存储。

### 7.3 可播判定与降级规则

**可播完整流判定（全部满足）**：
1. `url` 非空，以 `http://` 或 `https://` 开头，不含 `|` 或 `}`（`hciplayer` 分隔字符，必须拒绝），
   长度 `< 512`；**原样使用返回 URL，不改写主机或参数**（音频流 URL 本身不含登录 cookie）。
2. `freeTrialInfo` 为 null / 不存在 / 非有效试听区间（不能以“时长约 30 秒”作为唯一判据）。
3. 响应顶层 `code == 200` 且该项 `code`（若有）可播。

**按所选档位请求后的行为**：
- 返回完整流且 `level` == 所选档位：直接采用。
- 返回完整流但 `level` 低于所选档位（曲库无该档或权限只给到更低档）：接受完整流播放（不为追档重复发请求
  防风控），但**绝不标称成所选音质**：起播时 toast 一次实际档位，UI 显示实际返回档位 + `type` + 码率/
  采样率；后台预取记录实际档位，不反复重试更高档，只随改音质或重拉列表失效。
- 试听片段或 `url` 为 null（不可播完整版）：列表行照常显示并加灰色标记（`VIP`/`试听`）；单独点该行不
  播放并 toast 原因；Play/Shuffle 或队列构造前直接过滤（若过滤后 0 首可播则 toast 原因且不跳播放页）。
- **播放中修改音质设置**：当前正在唱的这一首不中断，toast“新音质从下一首生效”；未播行的预取地址标记
  过期由 worker 按新档位重取。
- **播客单集直链例外**：若单集自带可直接播放的官方音频 URL，按上述 URL 合法性检查后作为 `direct_url`
  放进同一队列（不请求 `url/v1`，但仍纳入 10.3 的过期检查，到期后从节目详情接口重取）。

## 8. 扫码登录、风控与手动 Cookie 导入

### 8.1 前置守卫与状态机

进入登录前检查（UI 线程）：Wi-Fi `get_wifisignal() > 0`、时间 `time(NULL) >= M1_MIN_EPOCH`、CA 可读；
不满足直接显示对应文案，不起 worker。

状态：`IDLE`、`KEY_LOADING`、`SHOW_QR`、`SCANNED`、`EXPIRED`、`VERIFYING`、`BLOCKED`、`ERROR`、
`LOGGED_IN_VIEW`，由 UI 定时器读 worker 结果驱动：

1. `IDLE` 点“扫码登录” → `KEY_LOADING`：worker 请求 `/api/login/qrcode/unikey`（`type=3`）取
   `unikey`（非空且 `<128` 字节），拼出登录文本并调本地 QR 编码器生成矩阵。
2. `SHOW_QR`：中心纯白底圆角卡片内用 `EVT_AFTER_PAINT` 画黑模块；按模块数算整数像素边长
   `px = floor(card_inner / modules)`，外留 `px*4` quiet zone 白边，保证边缘锐利无半像素；下方状态文案 +
   “刷新二维码”按钮。
3. 轮询每 **2.0 秒**一次，仅 worker 空闲且页面仍为 `SHOW_QR`/`SCANNED` 时发（`key`、`type=3`），不叠加：
   - `801` → `SHOW_QR`；`802` → `SCANNED`（“已扫码，请在手机上确认”）；
   - `800` → `EXPIRED`（停轮询，“二维码已过期，点按刷新”）；另有 **180 秒**总超时兜底；
   - `803` → 提取 `Set-Cookie` 白名单 cookie（**必须含非空 `MUSIC_U`**），立即原子写 cookie 文件，转
     `VERIFYING`（账号接口确认有效并拿昵称/头像/会员），成功后回根页刷新；
   - `-462`（含 `verifyUrl`）、`8821`、`8810` 等风控码 → 停轮询进 `BLOCKED`（旧 `type=1` 易触发风控，
     `type=3` 是主路径）。
4. `BLOCKED` 页提示“网易要求人机验证，扫码暂时被拦截”，给**重试新二维码**与**从文件导入 Cookie**；不
   自动高频重试加剧封控。
5. `LOGGED_IN_VIEW` 显示昵称/会员状态 + “重新扫码（换账号）”与“退出登录”；退出确认后 worker 发一次
   `/logout`（失败也继续），清内存 cookie、删正式 cookie 文件、清列表缓存；若网易正在播放先停止并清会话。

### 8.2 手动 Cookie 导入（IP 级风控备用）

公开 issue 表明 `-462` 可能是出口 IP 级风控，因此保留不依赖 QR 的备用登录：

- 用户把浏览器登录后的 Cookie 字符串存为卡文件 `/mnt/mmc/.m1plus/netease-cookie-import.txt`（纯文本，
  `<= 16 KB`），经读卡器或 Wi-Fi 传输入卡。
- 登录页与 `BLOCKED` 页提供“从文件导入 Cookie”：UI 只查文件存在与大小并把路径交 worker；worker 提取
  白名单 cookie，**先调账号接口确认有效**。
- 验证通过才原子写入正式 `netease-cookie` 并**删除**导入源文件；失败保留源文件并提示原因（避免明文 cookie
  多留一份）。

## 9. 页面注册、层级与数据映射

### 9.1 页面注册与菜单（按 `recipes.md` Own page）

- `tools/pod_pages.py` 新增两个自定义 `Page`（布局写进 `tools/pod_ui.py`）及标准行式 picker：
  1. `NEMUSIC_PAGE`：`Page('m1plus_nemusic', 'm1plus_nemusic_page', 'NetEase Cloud Music',
     kind='nemusic')`（主列表窗口，承载层级栈）；
  2. `NELOGIN_PAGE`：`Page('m1plus_nelogin', 'm1plus_nelogin_page', 'Sign In', kind='nelogin')`；
  3. `NEQUAL_PAGE`：普通 `kind='rows'` 音质选择页，每行 `ACT_NEQUALSET`，`pick_tab` 处理选中与持久化。
- 三个 `m1plus_*` 名字追加到 `PAGE_ORDER` 末尾，再定义 `*_PAGE_INDEX = page_index(...)`；
  `tools/pod.py` `gen_stock_h` 宏元组加入大写宏名；新源文件按第 5 节加入 sources、`--undefined` 与
  `entries.h`。
- 入口：新 `ACT_NEMUSIC`，`patch/m1plus.c` `open_page` 加 `else if (index == POD_NEMUSIC_PAGE)` 分支
  调 `nemusic_opened(win)`（声明入 `entries.h`），跨模块 `pod_open_nemusic(void)` 入 `home.h`。
- 菜单行：`Row('NetEase Cloud Music', ACT_NEMUSIC)`，中文“网易云音乐”；加入菜单项字符串元组与
  Streaming 分组 `('Streaming', ('Subsonic', 'Tidal', 'NetEase Cloud Music'))`；默认可见（用户点名功能
  不隐藏，可用菜单自定义隐藏），同步 `MENU`/`MAIN_MENU` 白名单与 `test/pod/settings.py` 页面 keys。
- 设计时菜单 25 个冻结 ID，`ID_CHARS`/C `mn_id` 仅到 24；追加第 26 项必须扩展 Python 与 C 两侧 ID
  字符映射，并将 `MENU_FILE_MAX` 从 28 调至至少 29（容纳 26 item 字符、分隔符、换行和 NUL），同步
  `POD_MENU_FILE_MAX`、`test/pod/menu.py`、`docs/modules/menu.md` 与菜单配方；不得让旧保存菜单因未知
  字符退回默认。
- 预览：在预览脚本加状态并入预览 sheet，用共享布局/文本模型与构建字库渲染到 `out/preview/`，用
  `tools/peek.py` 裁剪检查一次。

### 9.2 主窗口层级栈与根页

层级栈上限 **8** 帧，每帧存 `{level_kind, scope_id[24], title, scroll_offset, gen}`；Back 取消本层在途
请求、退一层并恢复 `scroll_offset`，根层 Back 关闭窗口。navbar 复用 `[玻璃 Back（非根层）| 标题 |
"..." | Now Playing]` 胶囊组件（参照 Radio/Subsonic，不放搜索放大镜）。

- **L0 未登录**：空态提示 + “扫码登录”（开 `NELOGIN_PAGE`）与“导入 Cookie”（8.2）；下方保留“音质：
  <当前档位>” value row，未登录也可先设音质。
- **L0 已登录**：大标题“网易云音乐”（可折叠，参照 `ndroot.c`）+ 昵称状态行（加载/刷新带 Wi-Fi
  spinner）；四行列表：**推荐**、**播客**、**我的音乐**（带 chevron 进 L1）、**音质**（value row，右侧
  当前档位，点开 `NEQUAL_PAGE`）。根页 `...` 卡：已登录放**账号**与**刷新数据**，未登录放**扫码登录**；
  退出登录确认后走 8.1 第 5 步。
- **列表样式**：类电台行（小方封面或图标、标题、灰色副标题、右侧 badge/chevron）；下拉/长列表用共享滚动
  组件。状态三态：加载中（Wi-Fi spinner + `Loading…`，点击或超时重试）、空（`No Results` 或板块提示）、
  失败（灰字原因 + 点按重试，如 `No Wi-Fi`、`Set the date first`、`Can't connect`），与 Radio 空态一致。

### 9.3 板块接口映射（路径与字段名最终以 spike 为准，解析器写成纯函数便于测）

列表行统一 `ne_row_t`（标题/副标题/封面 URL/时长 ms/`badge`/`song_id`），**不构造 `lib_src_t`**；只有
点播转队列时才生成 `stSongInfo`（10.1）。`badge` 含 `VIP`、`TRIAL`、`PLAYING`。

- **推荐**：L1 两行 `推荐歌单`、`每日推荐`。推荐歌单候选 `/api/personalized`（`name`、`copywriter` 或
  `trackCount`、`picUrl`）；每日推荐候选 `/api/v1/recommend/songs` 的 `data.dailySongs[]`（`name`、
  `ar[].name` 以 `, ` 拼接、`dt` ms、`al.name`/`al.picUrl`、`fee` 预判 badge），曲目页顶部放 Play/Shuffle。
- **播客**（平台声音节目，非 RSS）：L1 `我的订阅`（候选 `/api/djradio/sublist`）、`发现播客`（候选热门
  播客榜或稳定推荐接口，spike 选定）；点进播客 → 单集列表（候选 `/api/dj/program/byradio`，
  `limit=50&offset=...` 分页），每行标题 = 单集 `name`，副标题 = 时长（`m:ss`）或播客名，封面 =
  `coverUrl` 或播客封面；单集音频优先直接 URL 字段（7.3 例外），否则取 `mainTrackId` 走 `url/v1`。
  **首版不做订阅/取消订阅按钮**。
- **我的音乐**：近期走最近播放歌曲接口（候选 `/api/v1/play/record` 的 `type=1` 或 web 接口），按歌曲
  id 去重保序。创建/收藏拉用户歌单（候选 `/api/user/playlist?uid=<uid>&limit=1000`，`uid` 取账号接口
  的 `profile.userId`/`account.id`，存字符串）；“我喜欢的音乐”按 `specialType`（常见 `5`，spike 核对）
  识别，不靠中文歌名；创建列表第 0 行置顶其余按接口顺序（`userId == uid`，`subscribed` 辅助）；收藏为
  `subscribed == true` 且 `userId != uid`。专辑走收藏专辑接口（候选 `/api/album/sublist` 分页），点进
  调详情（`/api/album/<id>` 或 `/api/v1/album/<id>` 的 `songs`）。
- **歌单曲目通用拉取**：详情接口（`/api/v1/playlist/detail` 或 `/api/playlist/detail`）取 `trackCount`
  与 `trackIds[].id`（或分页 `tracks`）；不全则每批 100~200 个 id 调批量详情（候选
  `/api/v3/song/detail` 的 `c` JSON 参数），worker 拉齐上限 1000 首后 UI 一次换入（期间显示“正在加载
  曲目…”与已加载计数，避免分批闪屏）。
- **封面缓存**：`/mnt/mmc/.m1plus/ne-art/`，文件名 = 封面 URL 的 FNV-1a hash + 尺寸后缀（参照
  `covercache` 避免串图）；`picUrl` 支持尺寸参数则请求小图；缩略图上限 512 KB、大封面 2 MB，拒绝
  text/html；总量 32 MB（超出按 mtime 淘汰最旧一半）；无卡时跳过落盘只显示灰色音符占位图，不报错。

### 9.4 曲目行 `...` 与歌曲详情动作

- 曲目行 `...` sheet 首版只有：**立即播放**（非网易云播放上下文以当前列表从这首起播；已是网易云上下文
  则从这首重建/跳转播放队列到这首，不做跨来源 Play Next 插入）；**喜欢/取消喜欢**（调网易喜欢接口，
  乐观更新 badge/星状态，失败 toast 并回滚——与 Subsonic `ls_favorite` 一致）。
- 歌单/播客/专辑的 `...` 首版不做复杂菜单（播放控制统一用曲目页顶部 Play / Shuffle pills），保持范围紧凑。

## 10. 播放集成（方案 A 落地细节）

### 10.1 队列记录与内存映射（避开 Subsonic 冲突）

- 起播时 UI 线程建临时 `deque`（`_create_deque` + `_deque_push_back` 深拷贝字符串），填入全部已解析
  新鲜 URL 的记录后调 `pod_start_player(q, start_idx, CLASS_ALL_SONGS)`（先
  `*(int *)G_CLASS_TYPE = CLASS_ALL_SONGS`，同播客路径），`start_player` 复制队列后销毁临时 `q`。
- 记录字段按 `patch/sbsrc.c` `nl_push_queue` 模板，所有字符串指针非 NULL（无文本填 `""`）：
  - `REC_ID`：**网易专用正数高段合成 id**：`NE_REC_ID_BASE + slot`（`NE_REC_ID_BASE = 0x60000000`，
    `slot` 为会话 0..`NE_QUEUE_MAX-1` 的稳定槽号；新代次基址在 `0x60000000..0x67f00000` 按代次步进
    `0x100000` 并回绕）。避开本地小整数 id 与 Subsonic 负数合成 id。
  - `REC_PATH`：已解析好的新鲜流 URL（无占位假 URL）；`REC_NAME`：短文件名形式标题；
    `REC_TITLE`/`REC_ARTIST`/`REC_ALBUM`/`REC_ALBUMARTIST` 真实文本；`REC_TYPE = 8`、`REC_CLASS = 0`、
    `REC_TRACK`/`REC_YEAR` 曲目值或 0。
- **内存映射表**（模块状态受锁保护，大小 `NE_QUEUE_MAX`）以稳定 `REC_ID` 为键，存会话代次、`song_id`、
  标题/艺人/专辑、封面 URL、`size`、`level`、`direct_url`。shuffle/删行/插入改变下标，任何刷新/跳歌都按
  `REC_ID` 重新定位，不缓存 `slot` 到 `PLAY_QUEUE` 下标。
- **归属判定** `ne_playing_ours(void)`：kill switch 不存在且当前记录非空且 `REC_ID` 命中映射表；只判定
  当前曲是否网易，不决定会话存活；**绝不靠 `REC_PATH` 是 http 判断**。
- **Subsonic/网易隔离（硬审计项）**：保留 `sbs_playing_stream()` 对 HTTP 流的通用分类，不能为排除网易
  返回假；共享 UI 按来源显式分流：Now Playing 封面/预取（`np_cover_file`、`np_server_art`、
  `np_prefetch`）、红心（`np_on_fav`）、Info（`np_stream_text`）及锁屏/迷你条优先检查
  `ne_playing_ours()`，其余仍走 Subsonic/stock。`ne_rec_cover` 模仿 `sba_rec_cover`（有图 1、请求中 0、
  无图 -1）；`np_on_fav` 命中网易时切换喜欢并返回 `RET_STOP`，绝不写 `myfav`；Info 的 Location 显示
  “网易云音乐”+曲目 id/来源名（不含 URL），File Size 显示 `size`（MB），绝不展示 `REC_PATH`。

### 10.2 异步两段式起播（无占位 URL，整队列一次入队）

1. 用户点曲目行（或 Play / Shuffle）时（UI 线程）：检查卡挂载与 `get_wifisignal() > 0`（无网 toast
   `Connect to Wi-Fi first`）。建立自增 `req_gen` 起播任务：候选列表从当前列表截取（**最多
   `NE_QUEUE_MAX = 500` 首**窗口：从点击位置向后取，不足从头循环补满）；先按可播结果过滤并记录目标曲的
   稳定 `REC_ID`；Shuffle 设置现有 shuffle 标志并经 `sh_load_playlist` 物理重排（目标曲仍由 stock 放在
   队首），普通 Play 用顺序队列。UI 给出“正在准备播放… 0/N”toast/轻量进度；用户按 Back 或再点新行立即
   取消旧 `req_gen`。
2. worker 串行批量请求这 N 首的 `url/v1`（每批 16 个 id，批间间隔约 **0.5 秒**防风控突发）：按 7.3
   过滤不可播/试听项，把**每首可播曲的新鲜 URL 与元数据**写进模块级“待起播快照”；失败批次做 1 次快速
   重试后跳过该批不可播曲。整体超过 **20 秒**未拿到首批 8 首（且后面也拿不到）则提前超时结束；候选耗尽
   即完成。
3. worker 完成置 `ready_gen = req_gen`。UI 定时器（250 ms）发现 `ready_gen` 有效且任务未被取消：有效
   可播首数为 0 → toast 原因，不跳页；否则 UI 构造全部带新鲜 URL 的 stock 队列记录（10.1），按目标
   `REC_ID` 找过滤后下标，调 `pod_start_player(q, target_index, CLASS_ALL_SONGS)` 起播并启动会话保活
   定时器。用户单纯离开网易云页面不取消已表达的播放意图；若准备期间没有其它音源开始播放，完成后正常
   打开 Now Playing。用户显式取消、开始播放其它音源或新起播代次取代旧任务时，丢弃结果，不抢占播放权。

### 10.3 URL 时效保活与预加载刷新（不加播放热路径 hook）

- 预取表以 `REC_ID` 为主键（最多 `NE_QUEUE_MAX`）记录 `url[512]`、`expi_sec`、`resolved_mono_ms`、
  `state`（`FRESH` / `PENDING` / `DIRTY`）；年龄用单调毫秒时钟，不受系统时钟调整影响。
- **worker 循环**（仅会话 `active`、Wi-Fi 可用、非断网时工作；Wi-Fi 掉线挂起退避）：UI 每 500 ms 锁内读
  `PLAY_QUEUE` 的 `(REC_ID, idx)` 有界快照并更新 `current_pos`；worker 只读快照，**不直接读
  `PLAY_QUEUE`**。仅当前 `pos` 之后仍存在的网易行视为未播；凡 `state != PENDING` 且未解析或
  `age_ms > min(expi_sec*500, 600000)`（寿命过半或满 10 分钟）标 `DIRTY`。shuffle/删行/编辑后下次快照按
  `REC_ID` 重建位置。按离 `current_pos` 由近到远取最多 **16** 个 `DIRTY` 行拼批请求 `url/v1`（带当前
  `level`），新 URL 只写预取表并置 `PENDING`。相邻请求间隔 >= **1.5 秒**；429/网络失败/`-462` 按
  3/8/20/60 秒退避；301 停循环并提示重登；`direct_url` 到期向单集详情重取。
- **UI 应用**（500 ms 会话 timer，仅网易于会话 active 期间存在，不扩大常驻主循环）：每 tick 最多 **4**
  条 `PENDING` 调 10.4 helper 应用到 `PLAY_QUEUE`（按 `REC_ID` 找当前下标并确认在播放位置之后），成功
  标 `FRESH`；`resolved_mono_ms` 记 worker 完成时刻，UI 应用不重置。替换触及当前 `pos + 1` 行或下一首
  预加载目标变化时，helper 按 `shuffle.c` 顺序调 `cancel_preload()` 并置 `MCL_PRELOAD_NEXT = -1`。
- 暂停/熄屏/唤醒：暂停时维护循环低频保活；亮屏或恢复播放时把 `pos` 后前 16 首标 `DIRTY` 优先刷新；
  手工 Queue 跳歌由 hook 51（10.5）兜底保证 URL 新鲜。

### 10.4 `PLAY_QUEUE` 安全修改原语（放 `patch/shuffle.c` 导出窄接口）

`_deque_push_back` 深拷贝并拥有字符串，**绝不在外部模块直接改 `P(rec, REC_PATH)` 指针或 free 内部字符串**。
利用 `shuffle.c` 的 `sh_enter()`/`sh_leave()`、`cancel_preload()` 与队列编辑原语，在 `patch/shuffle.c`
新增两个导出函数（声明放 `patch/shuffle.h`）；调用者传稳定 `REC_ID`，helper 在同一把锁内查找并操作：

1. `int pod_queue_replace_path(int expected_rec_id, const char *new_path)`：锁内扫描实时
   `PLAY_QUEUE` 查找并确认 `REC_ID` 存在、位于 `mclGetPlayPos()` 之后且属当前代次；用 `shuffle.c` Edit
   engine 相同的元素拷贝/赋值原语替换槽内容（字符串仅深拷贝进 deque），按既定顺序处理预加载并清
   `MCL_PRELOAD_NEXT`。返回 0 成功，-1 拒绝（调用方下次 tick 重试或重判会话）。
2. `int pod_queue_remove_netease(int expected_rec_id)`：锁内校验下标 `> mclGetPlayPos()`（绝不删当前/
   历史行），调用 `shuffle.c` 同一内部静态删行函数（继承 `sh.orig` 修正/失效与预加载取消）。用于剔除
   播放中发现的不可播/无法刷新地址的未播行，防 stock 播空地址或试听；删行后按 `REC_ID` 更新预取表。

### 10.5 Queue 页任意点歌（唯一新增播放相关 hook：hook 51）

- Queue 页显示 `PLAY_QUEUE` 真实行，网易记录有真实歌名/艺人。
- 因 `start_playqueue(index)` 有多个调用入口，采用**函数入口 pinned hook（编号 51，冲突顺延）**，不只
  钩单个 call site。正常快路径经 trampoline 原样调用 stock；kill switch 存在或目标 `REC_ID` 非当前网易
  代次时也回退 stock。
- 目标 URL 新鲜时立即经 trampoline 跳歌；`DIRTY`/`PENDING` 时记录 `(req_jump_gen, expected_rec_id)` 并
  异步刷新，当前调用返回无操作/失败状态，不阻塞 UI。完成后按 `REC_ID` 重查确认目标仍在当前队列且可播
  再经 trampoline 调用 stock；超过 **5 秒**放弃并 toast“获取播放地址超时”，当前曲继续。异步完成路径用
  `queuepage_netease_jump_complete()`（仅 Queue 页仍开时设置 `FORCE_REFRESH` 并调 `qp_load(0)`）；同步
  调用仍由原调用者处理刷新。若入口 ABI/返回值/trampoline 不能安全满足，停下报告，不静默改单 call-site。

### 10.6 与本地音乐、Subsonic、Radio 的互斥与切换

- 网易走 `pod_start_player`（`start_player`）→ `mclLoadPlayList` + `mclStartPlayer`；现有 **hook 16**
  （`rd_start_player`）先把非电台启动识别为本地播放并停掉 Radio；DAC/音量/蓝牙输出切换由 stock 处理。
- 网易会话代次存活不取决于当前 `cc_playing()`：暂停/停止后 `PLAY_QUEUE` 仍含该代次 `REC_ID` 则保留映射、
  快照和低频保活以支持恢复；网易行全删或队列被本地/Subsonic 替换才结束代次、取消 worker 并释放缓冲；
  当前曲来源显示只由 `ne_playing_ours()` 判定。
- 用户从 Radio 起播（`mcl_tidalStartPlayer`）时即使旧队列仍含网易记录，也按播放类型/Radio 状态转
  `INACTIVE` 停刷；**网易不碰 hook 36（`mclAutoChange`）、hook 37 或 Radio 状态机**；队列连播由 stock
  自身处理。同一网易代次再次点播应原子替换旧代次映射，避免引用已释放快照；不同音源已开始播放时不得因
  较早异步起播完成而抢占播放权。
- **听歌上报**：会话激活时 UI tick 在 `mclGetPlayStatus() == 2` 时累计本次连续播放毫秒（切歌/暂停/
  停止清零或按累计规则）；>= **30 秒**且该曲本次未报过则把 `song_id` 投串行 API worker（低优先级，
  每次间隔 >= 10 秒，失败静默丢弃不重试风暴，不影响播放）。
- **本地 Scrobbling 兼容**：对网易流必须读到真实标题/艺人上报，或至少不把 URL 当歌名发给外部 scrobble；
  具体按侦察结论处理。

## 11. 测试与验证策略

- **Unicorn MIPS 测试**（`test/pod/netease.py`，`net_perform` 全 mock，绝不发真实网络），按模块规范声明
  `SECTIONS`，覆盖：QR 矩阵与绘制几何（整数像素、4 模块 quiet zone、超长拒绝）；JSON 截断/畸形/超 32 位
  与超 2^53 数字 id/字符串 id；`freeTrialInfo` 各形态、URL 含 `|`/`}`/超长、乱序 `ids` 配对；
  `specialType`/`userId`/`subscribed` 分流与“我喜欢的音乐”置顶；6 档音质参数、降级实际档名与提示、试听
  过滤、音质文件读写/越界默认、播放中改音质不打断；多 `Set-Cookie` 白名单合并与原子读写、301/账号空转过期、
  手动导入验证通过才落正式文件并删源、输出绝不含 `MUSIC_U`；801→802→803、800/180s 超时、`-462`/`8821`
  进 `BLOCKED` 停轮询、页面中途关闭后 worker 不碰悬空窗口；`REC_ID` 不与本地/Subsonic 重叠、
  `stSongInfo` 字符串非 NULL、worker 完成前不调 `pod_start_player`、取消/不可播过滤、worker 上下文 stock
  调用为 0、Shuffle 重排后按 `REC_ID` 起播；worker 只读 UI 快照、替换/删行拒绝与预加载取消、每 tick 最多
  应用 4 条、hook 51 快路径/回退/异步复核/Queue 刷新；归属、`sbs_playing_stream()` 保持真、红心不写
  `myfav`、hook 28 不写 `add_playrecord`、Info 无 URL/cookie、暂停保活与 Radio/外部队列退出。
- **联动与节奏**：开发中跑目标 `make test TEST=`（`netease` 各节 + `settings/layout_tests`、`i18n`、
  `assets`、`navbars`、`netservice`、`scrobup`、`shuffle`/`queue`、`subsonic`、`radio`、`menu`、
  `demo_diff`、`lyrics`/`rows`）；C 改后 `make format`；最后一次编辑后跑一次 `make dev`（不先跑全量
  `make test`、不循环），需要指令预算/压力输入时加 `PERF=1`；文档改动跑 `make test TEST=docs`。
- **预览**：未登录/已登录根页、我的音乐 L1、歌单曲目列表、音质 picker、扫码各状态页；用 `tools/peek.py`
  裁剪检查布局、二维码白边清晰度、文字溢出。
- **真机验证**：真扫码全流程与风控/手动导入；6 档音质实测格式/码率与流稳定性；seek、暂停恢复、循环、
  熄屏连续播放、Queue 任意跳歌；跨越 `expi`（30–45 分钟）无 403/断流，暂停 15 分钟后下一首仍新鲜；
  与本地/Subsonic/Radio 互切时输出、封面与红心归属、数据库无流地址；kill switch 回退 stock；重启后
  cookie 复用或提示过期、无 crash guard 触发。

## 12. 文档收尾与仓库规则

- 最终模块文档 `docs/modules/netease.md` 只写现状、接口、pin/hook、容量、凭证与限制，并在
  `docs/architecture.md` 加索引；同步更新 `payload.md`（hook 51）、`addresses.md`、`network.md`
  （POST 扩展与禁跟随带凭证重定向）、`settings.md`（音质）、用户指南与 `README.md`。
- 新增通用模式时更新 `docs/recipes.md`（10000 字节上限，先精简旧句）；借用代码保留许可证与出处；
  分支不改 `VERSION`、goldens、`docs/history.md`；规划/handover 合并前移除。
