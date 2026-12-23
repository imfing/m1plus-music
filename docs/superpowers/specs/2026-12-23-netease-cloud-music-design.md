# 网易云音乐直连模块设计（首版）

> 性质：实现前的设计文档，仅在特性分支/实现阶段保留，合并回 `main` 前移除（`AGENTS.md`：规划不进 `main`，模块文档只写最终现状）。
> 状态：设计待批准；尚未实现，也未运行账号/接口 spike。文中标「待 spike」的外部接口细节必须在写实施计划前实测确认，不得当作已验证事实直接硬编码上线。

## 1. 意图与原因

在 Shanling M1 Plus（官方 V2.3 + 本固件）上直接听用户自己的网易云音乐账号，不依赖外部 NAS/电脑中转：

- 手机网易云 App 扫码授权登录，账号自身的会员（VIP/SVIP）权益直接决定可播放的完整曲目与音质。
- **音质是用户最看重的点**：播放音质**按网易云定义的 `level` 档位可选**，固件按所选档位请求原始音频流，不转码、不加音效，交给 `hciplayer` 解码。
- 界面采用用户指定的**类电台（Radio）轻量列表**（独立多层级列表页），不走 Subsonic 的 `lib_src_t` 曲库来源骨架：不混本地曲库、不建全库本地索引、不做 Cover Flow。

## 2. 目标、非目标与反目标

### 2.1 目标（首版）

- **纯固件独立直连**：HTTPS 请求、扫码登录态、接口参数签名全在 MIPS C 负载内完成，经 [network](../../modules/network.md) 的 `net.c` 发出；证书严格按固件 CA（`M1_CA`）校验，绝不关校验。
- **扫码登录与凭证管理**：本地编码并绘制二维码；登录 cookie 存 TF 卡；支持过期刷新、失效重登、退出登录（二次确认），并提供手动 cookie 文件导入作为风控备用通路。
- **类电台轻量列表**：一个主列表窗口配内部层级栈（Back 退一级、根级关闭、保留各层滚动位置），另有扫码登录页与音质 picker 页。
- **四个板块**：
  - **推荐**：推荐歌单、每日推荐（需登录）。
  - **播客**：网易平台内的播客/声音节目（**非 RSS**，与现有 RSS `Podcasts` 模块完全隔离）：我的订阅 + 发现/热门播客 + 单集列表与播放（本拆解是我的具体化提案，审阅可改）。
  - **我的音乐**：近期（最近播放歌曲）、创建（我创建的歌单，含置顶的特殊“我喜欢的音乐”歌单）、收藏（我收藏的歌单）、专辑（我收藏的专辑）。
- **音质按 `level` 可选**：选择器用网易档位命名（第 7 节），展示实际返回档位与格式，明确处理试听/无版权曲。
- **方案 A 播放**：独立页面点播放后，用 Subsonic 式流地址队列记录交 `pod_start_player`（stock `start_player`），获得原生进度/seek、播放模式、Queue 页、锁屏与迷你条体验；由后台预取窗口 + UI 有界刷新 `PLAY_QUEUE` 保证时效 URL 不过期。
- **基础专辑封面**：列表缩略图与 Now Playing / 锁屏 / 迷你条封面（复用 Subsonic 的服务器封面缓存与叠画机制）。
- **红心 = 网易“喜欢/取消喜欢”**：拦截 stock 写本地 `myfav` 的逻辑（Subsonic 的 `ls_favorite` / `RET_STOP` 模式）。
- **听歌上报到网易**：累计播放满 30 秒后后台向网易上报一次播放记录，让“近期”随本机听歌更新（上报接口待 spike 定）。

### 2.2 非目标（首版不做）

- 同步歌词：串流歌词维持现状不加载不报错，不改 `lyrics.c` / hook 43 / hook 49。
- 下载音频到卡、`.part` 续传、离线清单。
- **全局搜索**（搜全网歌曲/歌手/歌单）：用户指定板块时未列入，首版不做；审阅若要加须明确追加范围。
- 排行榜、私人 FM、MV、评论、播客订阅写操作；多账号并存切换（换账号 = 退出重登）。
- 第三方音源解锁（严禁接入 `unblock`/`matchID` 等替换音源）：只播网易按账号权限返回的官方 CDN 地址。

### 2.3 反目标（即使“能响”也算失败）

- 把约 30 秒试听当整首播放，或把低档流标称成无损/Hi-Res。
- UI 线程发 HTTP 或做重 JSON 解析；worker 线程碰 widget、调 stock 函数或直接改 `PLAY_QUEUE`。
- 流地址写进本地 `recentplay`/`oftenplay`/`myfav`（数据库文件），或在 Info 页展示带 token/签名参数的完整流 URL。
- 新 hook 不 pin、异常不回退 stock；扩大全局 paint 或主循环范围；破坏 `/mnt/mmc/m1plus-off` kill switch 或 crash guard。
- 与本地音乐、Subsonic、Radio 抢 PCM 或串改对方的星标/封面/锁屏状态。

## 3. 约束与仓库安全底线

1. **负载无 `.bss`**：`tools/pod.py` 编译非 PIC MIPS32r2 负载，要求 `memsz == filesz`、无 `.bss`。**禁止零初始化的文件级 static 变量/数组**（`static ne_t ne;` 非法）。模块状态用非零初始化的结构体（如 `static ne_t ne = {.magic = 0x4e45...}`）或初始化时 `calloc` 且指针初值设为非零哨兵。
2. **`net.c` 单点拥有 libcurl**：不另写 libcurl easy 封装（`scrobup.c` 的自有 POST handle 是历史例外，不扩大）。给 `net_req_t` 加可选 POST 字段（6.1）。
3. **线程纪律**（沿用 `onlineart.md` 与 Subsonic）：
   - 网络、AES/RSA、JSON 解析、封面下载全在 detached worker 线程；网易云 API 请求走**单个串行 API worker 队列**（另可设 1 个封面下载 worker），避免并发打风控和内存峰值。
   - worker 只写模块级缓冲（互斥锁保护 + `gen` 序号标记新旧）；**绝不调 stock 函数、不碰 widget、不读写 `PLAY_QUEUE` 或调 `mclGetPlayPos`**。当前播放位置由 UI 定时器（每 500 ms）读 `mclGetPlayPos()` 后写进共享状态供 worker 参考。
   - UI 线程只用 250/500 ms 页面/会话定时器读快照刷新界面，并在锁内做**每 tick 固定上限条数**的队列记录更新。页面销毁时置 cancel 标志（`net_perform` 的 `xfer` 回调中止传输），worker 结果写模块缓冲而非页面私有内存，因此不会在页面释放后写悬空 widget。
4. **Hook 与 pin**（[safety](../../modules/safety.md)、[recipes](../../recipes.md)）：
   - 新 pin 写 `tools/pod_pins.py` 的 `<X>_SITE`/`<X>_PINS`（目标字、delay slot、依赖指令、被调函数 prologue），进 `pod.py` `check_pins(...)`、hook-overlap 元组与 `--undefined` manifest；用 `tools/reach.py` 查 boot 可达性并写入 [payload](../../modules/payload.md) Hook sites 表（当前最大编号 50，下一个 **51**，多一个顺延）。
   - 字节不匹配构建失败；hook 内任何异常或 `/mnt/mmc/m1plus-off` 存在立即回退 stock。同步更新 `test/demo_diff.py`、`test/pod/rows.py`、`test/pod/lyrics.py` manifest 检查与 `test/pod/harness.py` 桩。
5. **凭证与隐私**：正式 cookie 文件为 `/mnt/mmc/.m1plus/netease-cookie`（参照 `/mnt/mmc/.m1plus/subsonic.conf` 放卡目录），临时文件 + fsync + rename 原子写；**不加进 `SETTING_FILES`**（不随设置备份导出）。文档写明“能读此 TF 卡的人即可复用登录态”。日志/toast/Info 页不输出完整 `MUSIC_U` 或带签名参数的流地址。
6. **工程纪律**：特性分支不动 `tools/build.py` 的 `VERSION`、`test/golden.sha256`、`docs/history.md`。所有用户可见字符串进 `tools/pod_i18n.py` `_t(...)` 13 语言（纯英文术语按规则入 `SAME_AS_ENGLISH`）；行图标入 `tools/mod_icons.py`（或复用现有图标）。C 改后 `make format`，绝不 `ruff format`。借用开源实现时保留文件头许可证署名与模块文档 `Sources` 出处；参考代码只在外部临时目录阅读，绝不执行。

## 4. Approaches（方案对比与已选结论）

### 4.1 播放引擎路线

- **方案 A：独立轻量列表 + Subsonic 式流地址队列（`start_player`）+ 预取窗口刷新队列 URL ——【用户已选】**
  - 列表页自管（仿 `radiopage.c`），不实现 `lib_src_t`；起播时构造 stock `stSongInfo` 队列记录交 `pod_start_player`；后台批量预解析 URL，由 UI 线程有界刷新 `PLAY_QUEUE` 后续记录地址。
  - 优势：Subsonic 已在 V2.3 真机验证原始 FLAC 流（`format=raw`）走该队列播放；原生进度/seek、播放模式、Queue 页、锁屏/迷你条和输出切换全部现成；hook 28（`sbs_play_record`）已对所有 `http(s)` 流路径跳过 `add_playrecord`，天然不写本地历史。
  - 代价与对策：网易 URL 有时效（公开实测 `expi` 常见约 1200 秒），且 stock 会复制队列并预加载下一首。对策：**初始入队的每一行都先带真实新鲜 URL**（10.2），后续靠“未播窗口新鲜度维护 + 预加载失效”刷新（10.3），不在每曲播放热函数上挂网络逻辑。
- **方案 B：仿电台自管引擎（`mcl_tidalStartPlayer`）+ 自建歌曲 Now Playing ——【未选，仅作退路】**
  - 优势：每次切歌显式给新 URL，无队列 URL 过期问题，不冲掉本地播放队列。
  - 未选原因：电台逻辑为直播流设计（只有 Stop、无 seek、Now Playing 无进度），要重做进度拖动、随机/循环和整套 NP/锁屏/迷你条接管，交互与真机验证面大得多。
  - 退路条件：仅当 12.1 二进制侦察证明在 `PLAY_QUEUE` 上做安全地址替换会破坏 stock 内存所有权时，才向用户提议改 B，实现者不得自行换方案。
- 不走 `lib_src_t` 的原因：用户要轻量列表，且现有代码有“非空 `src` 即 Navidrome”假设（如 `artists.md`、`ndfolders.c`），接第二来源解耦面大。

### 4.2 音质选择方式

- 考虑过自定义三档名称（无损优先/320k 优先/省流）的固定回退链；**用户改为选择“音质使用网易云音乐定义的方式可选进行播放”**。因此选择器直接用网易 `level` 档位命名与参数（第 7 节），回退与提示规则见 7.3。

## 5. 架构与文件划分

前缀 `ne`，新 `.c` 全进 `tools/pod.py` sources、`--undefined=` 与 `patch/entries.h`：

| 文件 | 职责（边界） |
|---|---|
| `patch/necrypt.c` / `.h` | 纯函数无状态：Base64、AES-128-CBC、RSA-1024 公钥模幂（`weapi` 的 `params`/`encSecKey`）。随机源由外层读 `/dev/urandom` 后作为参数传入纯函数（便于固定 key 测试）。MD5 复用 `patch/sbnet.c` 已非 static 导出的 `sbn_md5`，不重复写。 |
| `patch/neapi.c` / `.h`（纯解析可拆 `nejson.c`） | 会话与接口层（仅 worker 调，不碰 UI/stock）：cookie 读写合并、`Cookie`/`Referer` 头（栈上 `curl_slist` 节点）、`Set-Cookie` 解析、按 6.2 选包装并调 `net_perform`、有界 JSON 解析成纯 C 快照缓冲。 |
| `patch/nepage.c`（可拆 `nelogin.c`） | 主列表窗口层级栈、列表绘制/事件、根页 `...` 卡、音质 picker 逻辑、扫码登录/导入 cookie 页、定时器拉 worker 结果。 |
| `patch/neplay.c` / `.h` | 播放桥（方案 A）：会话曲目表、网易 `REC_ID` 内存映射、起播准备任务、未播窗口新鲜度表、UI tick 应用刷新、喜欢接口与封面提供、归属判定。 |
| `patch/necode.c` / `.h` | QR 编码（Model 2 byte mode，自动版本/纠错级，支持 >=120 字节输入）。可借用 MIT 的 Nayuki `qrcodegen` 核心（保留署名），输出模块矩阵供页面直接画黑白矩形，不写图片文件。 |
| `patch/net.c` / `net.h`（改） | 加可选 `post`/`post_len`（6.1），默认 GET 行为逐字节不变。 |
| `tools/pod_pages.py` / `pod_ui.py` / `pod.py` / `pod_pins.py` | `Page` 与 `kind` 窗口布局（参照 `RADIO` 与 `pod_ui.py` 中 `kind == 'radio'` 分支、`NDROOT_PAGE`）、页面宏与 pin 表。 |

容量常量（集中在 `neapi.h`/`nepage.h`，若 Python 测试需共享则进 `test/consts.py` 校验）：
- 列表单歌单/专辑曲目显示上限 **1000** 首（超出在底部 caption 明示“仅显示前 1000 首”）；普通分页列表每页 **50** 条，滚到底自动续拉（带到底标记）。
- 播放会话队列上限 `NE_QUEUE_MAX = 500`；流地址缓冲 `NE_URL_MAX = 512`（长度 `>=512` 直接拒用，绝不截断签名 URL）。
- 单次 API JSON 响应上限 **2 MiB**；曲目元数据按每批 **100~200** 个 id 分批拉取后一次提交 UI 快照。

## 6. 网络层与接口加密策略

### 6.1 `net_req_t` POST 扩展

`patch/curlopts.h` 已有 `CURLOPT_POSTFIELDS`（10015）与 `CURLOPT_POSTFIELDSIZE`（60），harness 已 mock；`patch/net.c` 的 setopt 顺序未显式设 `CURLOPT_HTTPGET`（仅 `NET_HEAD` 设 `CURLOPT_NOBODY`）。

- 在 `net_req_t` 的 `/* answered */` 字段之前新增：`const char *post;` 与 `unsigned post_len;`。
- `net_perform` 中：当 `r->post` 非空且未设 `NET_HEAD` 时，`SET(CURLOPT_POSTFIELDS, r->post)` 和 `SET(CURLOPT_POSTFIELDSIZE, (long)r->post_len)`。`r->post == NULL`（默认）时行为与今天完全一致；`r->post` 指向非 NULL 空串且 `post_len == 0` 表示空 body POST；`net_perform` 同步结束才返回，缓冲区由调用方保活。禁止 `post` 与 `NET_HEAD` 同用（写入 `net.h` 注释）。
- `Content-Type: application/x-www-form-urlencoded` 与 `Cookie`、`Referer: https://music.163.com` 通过 `r->headers` 用调用方栈上的 `curl_slist` 结构传入（零堆分配，参照 `sbnet.c`/`netfile.c`）。
- **防凭证重定向泄漏（硬规则）**：凡带 `Cookie` 的 API 请求设 `flags = NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW` 且 `redirs = 0`——遇到任何 3xx 不跟随，按状态码异常处理（网易接口正常直接返回 JSON，不应跳转；跳转说明接口/参数异常，绝不让 `Cookie` 头跳到其它域）。响应头经已有 `r->header` 回调逐行读 `Set-Cookie`，无需新增 `net.c` 回调。
- 封面图片下载不带 Cookie、不设 `NET_NOFOLLOW`（允许少量 https 跳转、`NET_NODOWNGRADE`）。
- 测试覆盖 `test/pod/` 网络用例（POST 设置值/长度、默认 GET 不受影响、`NET_HEAD` 冲突防护）并更新 [network](../../modules/network.md)。

### 6.2 接口包装与加密优先级（避开 `xeapi`）

外部公开源码阅读所得（`NeteaseCloudMusicApiEnhanced/api-enhanced`，commit `19c7dad6db7d660954c7a615a686ff0acb030f91` 的 `song_url_v1.js`、`login_qr_key.js`、`login_qr_check.js`；注意该上游已于 2026-12-18 archive，进一步说明固件不应在运行时依赖任何第三方包装服务）：

- 播放地址逻辑路由为 **`/api/song/enhance/player/url/v1`**，参数 `ids`（JSON 数组字符串如 `"[123,456]"`）、`level`、`encodeType`（上游传 `"flac"`）。上游现用 `xeapi` 包装，但底层逻辑路径仍是 `/api/...`。
- 扫码登录新参数为 `type: 3`：逻辑路径 `/api/login/qrcode/unikey`（得 `unikey`）与 `/api/login/qrcode/client/login`（传 `key`、`type: 3`）。二维码文本为 **`https://music.163.com/login?codekey=<unikey>`**，本地生成二维码，**不调**“生成二维码图片”接口（公开实测部分 create 路径已 404）。
- `xeapi` 需要密钥信封接口、`X25519 ECDH`、`HKDF-SHA256`、`AES-GCM`、`AES-256/128-ECB` 和会话密钥头/风控令牌，放进 MIPS C 负载体积与维护成本都过高。

因此 `neapi` 传输层支持两种包装并按优先级尝试（结果缓存到本次会话，某接口哪种能通用哪种）：
1. **纯 `/api/` 表单 POST（不加密 body）+ Cookie**：主机 `music.163.com` 或 `interface.music.163.com`（均 HTTPS，可配置宏放 `neapi.h` 一处；纯表单在公开实测中对 `type=3` 新扫码接口已验证可通）。
2. **`weapi` 表单 POST**：URL 中 `/api/` 换 `/weapi/`，body 为 URL-encoded 的 `params=<base64 AES-CBC 密文>` 与 `encSecKey=<RSA 公钥加密 hex>`（16 字节随机 key 两次 AES-128-CBC；RSA 为 1024 位公钥模幂 `0x010001`，仅需公钥不需私钥）。`csrf_token` 字段取 cookie 中 `__csrf`（无则空串）。
3. **首版禁区 `xeapi`**：若 spike 证明关键接口（尤其 `url/v1` 的 `hires`/`jymaster`）纯表单与 `weapi` 均不通、**只有 `xeapi` 可用**，则**停下回报用户**决策（接受 `xeapi` 加密成本 / 退回 `br` 传统码率接口 / 改中转方案），实现者不得擅自加 `xeapi`。

### 6.3 Cookie 组装与失效判定

- `Cookie` 头由白名单键拼接：`MUSIC_U`、`__csrf`（若有）、`MUSIC_A`、`NMTID`，加固定 `os=pc` 和 `appver=<宏>`（公开资料指出 `os=pc` 影响码率与登录稳定，`appver` 取 spike 选定桌面版本串，集中在 `neapi.h` 一个宏便于升级）。
- 每次响应 `Set-Cookie` 若含白名单新值则合并进内存；登录成功立即原子落盘，日常刷新合并后最多每 60 秒写一次卡（减少闪存磨损）。
- 登录失效判定：业务 `code == 301`（spike 核对未登录码）或账号接口返回 `account == null`/`profile == null` 但本地有 cookie → 置“登录已过期”，停止自动业务请求，UI 提示重新扫码；保留音质设置与文件，重新扫码成功后恢复。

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

- **排除的网易 level（my call，审阅可点名加回）**：`sky`（沉浸环绕）、`vivid`（臻音全景）、`dolby`（杜比全景）为多声道空间声流，非纯保真档，双声道输出不适用；`jyeffect`（高清臻音/音效）为音效处理流。接口层 `level` 用字符串表存储，以后加档只需扩表和 `CHECK_ACTIONS`。
- **默认档位**：`lossless`（无损）。
- **持久化（按 `recipes.md` Value row 配方）**：
  - `ACT_NEQUAL`（`VALUE_ACTIONS` + `VALUE_INIT` 默认值对应无损英文标签）与 `ACT_NEQUALSET`（`CHECK_ACTIONS`），id 取 `pod_pages.py` 当前最大之上未用值；音质选项使用常规 `kind='rows'` picker 页和 `pick_tab` getter/setter，不另做自绘 picker。
  - 文件 `NEQUAL_FILE` = `/mnt/data/m1plus/netease-quality`，存 `'0'..'5'` 单字符（读越界回默认无损索引），用 `home_set_digit`/`home_write_atomic` 写；加入 `SETTING_FILES`（按配方维护 `INFO_DUR`/`INFO_SFOLD`）与 `patch/setfiles.c`（`K_CHAR` 及注释计数）；`patch/m1plus.c` 的 `pick_tab` 加 pick 与值文本。

### 7.2 请求与响应字段

- 请求：`/api/song/enhance/player/url/v1`，`ids` = `"[id1,id2,...]"`（批量上限由 spike 测，设计按**每批最多 16 个 id**，若实测支持 32 可在实现时调大到 32）、`level` = 所选 level、`encodeType`（默认 `"flac"`，若 spike 发现低音质 MP3 档因此异常，则非 lossless/hires 档传 `"mp3"` 或不传，按 spike 事实写死）。
- 响应 `data[]` 字段（`code == 200`）：每项 `id`、`url`、`level`（**实际返回档位**）、`type`（`flac`/`mp3`）、`br`、`sr`、`size`、`expi`（秒，缺省按 1200）、`freeTrialInfo`、`fee`。按 `id` 字符串配对，不假设返回顺序；id 超 32 位，统一按字符串处理/存储。

### 7.3 可播判定与降级规则

**可播完整流判定（全部满足）**：
1. `url` 非空，以 `http://` 或 `https://` 开头，不含 `|` 或 `}`（`hciplayer` 用这两个字符分隔字段，`radio.md` 规定必须拒绝），长度 `< 512`；**原样使用返回 URL，不改写主机或参数**（音频流 URL 本身不含登录 cookie）。
2. `freeTrialInfo` 为 null / 不存在 / 非有效试听区间（公开实测：非会员/未登录只给片段时返回带起止时间的 `freeTrialInfo`；spike 核对具体类型）；不以“时长约 30 秒”作为唯一判据。
3. 响应顶层 `code == 200` 且该项 `code`（若有）可播。

**按所选档位请求后的行为**：
- **返回完整流且 `level` == 所选档位**：直接采用。
- **返回完整流但 `level` 低于所选档位**（曲库无该档或账号权限只给到更低档）：
  - 接受该完整流播放（不为追档重复发请求防风控），但**绝不标称成所选音质**：起播该曲时 toast 一次提示实际档位（如“该曲无所选音质，播放极高”），UI 显示**实际返回档位中文名 + `type` + 码率/采样率**（Now Playing 原生信息行本就显示码率/采样率，`nowplaying.md` 已核实）。
  - 后台预取记录该曲实际档位，不反复重试更高档；只有用户改音质档位或重新拉列表才失效重取。
- **试听片段或 `url` 为 null（不可播完整版）**：
  - 列表中照常显示该行并加灰色标记（`VIP` 或 `试听`：先按曲目详情的 `fee`/权限字段预判，拿到流地址结果后修正为确定状态）。
  - 单独点该行：**不播放**，toast 明确原因（“需会员可播完整版”/“暂无完整版权”）。
  - 点 Play / Shuffle 或处于队列中：**不可播曲在构造 `PLAY_QUEUE` 前直接过滤掉**（页面列表仍完整显示带标记），首次过滤时在 toast 汇总一句（如“已跳过 n 首无完整版权歌曲”）。若过滤后 0 首可播，toast 原因且不跳播放页。
- **播放中修改音质设置**：当前正在唱的这一首**不中断**，toast“新音质从下一首生效”（my call：避免切歌爆音/打断）；未播行的预取地址标记过期由 worker 按新档位重取。
- **播客单集直链例外**：若播客单集自带可直接播放的官方音频 URL（spike 确认字段），直接通过上述第 1 条 URL 合法性检查后作为 `direct_url` 放进同一播放队列机制（不再请求 `url/v1`，但仍纳入 10.3 的过期检查——若 URL 带时效参数则记录解析时间并按 `min(expi,1200)*0.5` 到期后由节目详情接口重新拉取该单集直链）。

## 8. 扫码登录、风控与手动 Cookie 导入

### 8.1 前置守卫与状态机

进入登录前检查（UI 线程）：Wi-Fi 信号 `get_wifisignal() > 0`、系统时间 `time(NULL) >= M1_MIN_EPOCH`（证书校验需要正确时钟，常量已有 `M1_MIN_EPOCH` 用法参照 `pn` 守卫）、CA 文件可读；不满足直接显示对应文案（先连 Wi-Fi / 请先设日期时间 / 证书异常），不起 worker。

登录页状态枚举：`IDLE`、`KEY_LOADING`、`SHOW_QR`、`SCANNED`、`EXPIRED`、`VERIFYING`、`BLOCKED`、`ERROR`、`LOGGED_IN_VIEW`。状态迁移全由 UI 定时器读 worker 结果驱动：

1. `IDLE` 点“扫码登录” → `KEY_LOADING`：worker 请求 `/api/login/qrcode/unikey`（`type=3`）取 `unikey`（非空且 `<128` 字节），拼出二维码文本 `https://music.163.com/login?codekey=<unikey>`，调本地 QR 编码器生成矩阵。
2. `SHOW_QR` 绘制：中心纯白底圆角卡片内用页面 `EVT_AFTER_PAINT` 画黑模块矩形。**像素几何**：按二维码模块数算整数像素边长 `px = floor(card_inner / modules)`，`px` 对齐整数，外留 `px*4` 模块的 quiet zone 白边，保证边缘锐利不糊、缩放无半像素。下方一行状态文案 + 一个“刷新二维码”按钮。
3. 轮询：页面定时器每 **2.0 秒**触发一次，仅当 worker 空闲且页面仍是 `SHOW_QR`/`SCANNED` 时发轮询请求（参数 `key`、`type=3`），绝不叠加并发轮询：
   - `801` → `SHOW_QR`；`802` → `SCANNED`（文案“已扫码，请在手机上确认”）；
   - `800` → `EXPIRED`（停止轮询，“二维码已过期，点按刷新”）；另有 **180 秒**本地总超时兜底也转 `EXPIRED`；
   - `803` → 从本次 `header` 回调收集的 `Set-Cookie` 里提取白名单 cookie（**必须含非空 `MUSIC_U`**，否则按异常处理），立即原子写入正式 cookie 文件，转 `VERIFYING`（worker 调账号接口确认有效并拿昵称/头像 URL/会员字段），成功后回网易云根页并刷新数据；
   - `-462`（`请完成验证操作`，含 `verifyUrl`）、`8821`、`8810` 等风控码 → 立即停轮询进 `BLOCKED`（公开 issue 实测旧 `type=1` 易触发 `-462`/`8821`，故 `type=3` 是主路径）。
4. `BLOCKED` 页文案：“网易要求人机验证，扫码暂时被拦截”，给两个按钮：**重试新二维码**（回到 `KEY_LOADING`）与**从文件导入 Cookie**（见 8.2）。不自动高频重试加剧封控。
5. 已登录进入账号页（`LOGGED_IN_VIEW`）显示昵称/会员状态 + “重新扫码（换账号）”与“退出登录”。退出登录弹确认框 → worker 发一次 `/logout`（失败也继续）→ 清内存 cookie、删正式 cookie 文件、清网易列表缓存；若网易正在播放，先停止播放并清会话，再回根页。

### 8.2 手动 Cookie 导入（IP 级风控备用）

公开 issue（YesPlayMusic #2493，2026-10）表明 `-462` 可能是出口 IP 级风控，因此保留不依赖 QR 接口的备用登录：

- 用户把浏览器登录 `music.163.com` 后复制的 Cookie 字符串存为 TF 卡文件 `/mnt/mmc/.m1plus/netease-cookie-import.txt`（纯文本，大小 `<= 16 KB`），经读卡器或现有 Wi-Fi 传输页放卡上。
- 登录页与 `BLOCKED` 页提供“从文件导入 Cookie”按钮：UI 线程只查文件存在与大小并把路径交给 worker；worker 读取、按 `;` 拆键值提取白名单 cookie，**先调账号接口验证登录确实有效**。
- 验证通过才原子写入正式 `netease-cookie` 并**删除** `netease-cookie-import.txt`；验证失败不删导入文件（保留用户刚放的文件）但提示失败原因。导入成功删源文件是为了避免明文 cookie 多留一份副本。

## 9. 页面注册、层级与数据映射

### 9.1 页面注册与菜单（按 `recipes.md` Own page）

- `tools/pod_pages.py` 新增两个自定义 `Page`（布局函数写进 `tools/pod_ui.py`），以及一个标准行式 picker：
  1. `NEMUSIC_PAGE`：`Page('m1plus_nemusic', 'm1plus_nemusic_page', 'NetEase Cloud Music', kind='nemusic')`（主列表窗口，承载层级栈）；
  2. `NELOGIN_PAGE`：`Page('m1plus_nelogin', 'm1plus_nelogin_page', 'Sign In', kind='nelogin')`（扫码/导入/账号页）；
  3. `NEQUAL_PAGE`：普通 `kind='rows'` 音质选择页；每个档位行使用 `ACT_NEQUALSET`，由 `pick_tab` 处理选中标记与持久化。
- 三个 `'m1plus_*'` 名字**全部追加到 `PAGE_ORDER` 末尾**，再定义 `*_PAGE_INDEX = page_index(...)`；`tools/pod.py` `gen_stock_h` 宏元组加入对应大写宏名（供 C 用 `POD_*_PAGE`）。新源文件按第 5 节加入 `pod.py` sources、`--undefined` 与 `entries.h`。
- 入口：新 `ACT_NEMUSIC`（当前最大 `ACT_` 之上），在 `patch/m1plus.c` `open_page` 加 `else if (index == POD_NEMUSIC_PAGE)` 分支调 `nemusic_opened(win)`（声明入 `entries.h`），跨模块打开函数 `pod_open_nemusic(void)` 入 `home.h`（照 Own page 配方）。
- 菜单行：`Row('NetEase Cloud Music', ACT_NEMUSIC)`，中文显示“网易云音乐”（`tools/pod_i18n.py` `_t`），加入 `pod_pages.py` 的菜单项字符串元组（约 729 行那组）与 Streaming 分组：`('Streaming', ('Subsonic', 'Tidal', 'NetEase Cloud Music'))`（约 993 行）。
  - **默认可见性（my call）**：在 Streaming 组默认可见（用户点名要的功能不应藏起来；用户可用现有菜单自定义隐藏）。相关 `MENU`/`MAIN_MENU` 白名单与 `test/pod/settings.py` 页面 keys 按 Own page 配方 6 同步更新。
  - 当前菜单恰有 25 个冻结 ID，`ID_CHARS`/C 的 `mn_id` 仅支持到 id 24；追加第 26 项时必须扩展 Python 与 C 两侧的 ID 字符映射，并将 `MENU_FILE_MAX` 从 28 调至能容纳 26 个 item 字符、可选分隔符、换行和 NUL 的值（至少 29），同步更新 `POD_MENU_FILE_MAX`、`test/pod/menu.py`、`docs/modules/menu.md` 与菜单配方。不得让旧保存菜单因未知字符退回默认。
- 预览（Own page 第 7 步）：在预览脚本加状态并入预览 sheet，用共享布局/文本模型与构建字库渲染到 `out/preview/`，用 `tools/peek.py` 裁剪检查一次。

### 9.2 主窗口层级栈与根页

层级栈上限 **8** 帧，每帧存 `{level_kind, scope_id[24], title, scroll_offset, gen}`；Back 取消本层在途请求、退一层并恢复 `scroll_offset`，根层 Back 关闭窗口。navbar 统一复用 `[玻璃 Back（非根层）| 标题 | "..." | Now Playing]` 风格的现有胶囊组件（参照 Radio/Subsonic 页面 navbar，不用搜索放大镜——首版无全局搜索）。

- **L0 未登录根页**：空态提示文案 + 两个 pill：“扫码登录”（开 `NELOGIN_PAGE`）、“导入 Cookie”（直接触发 8.2 导入检查或打开登录页导入区）；下方保留“音质：<当前档位>”行（未登录也可先设音质）。
- **L0 已登录根页**：
  - 大标题“网易云音乐”（可折叠，参照 `ndroot.c`）+ 灰色账号状态行（昵称，加载/刷新时带 Wi-Fi spinner）。
- 四行轻量列表行：**推荐**、**播客**、**我的音乐**（三行带 chevron 进入各 L1 页）、第 4 行 **音质**（value row 样式，右侧显示当前档位中文名并带 chevron，点开标准行式 `NEQUAL_PAGE`）。
  - 根页 `...` 卡：已登录放 **账号**（开 `NELOGIN_PAGE` 显示账号状态/换账号/退出登录）与 **刷新数据**；未登录放 **扫码登录**。退出登录确认弹窗后走 8.1 第 5 步。
- **列表通用样式与加载态**：类电台行（小方封面缩略图或图标、标题、灰色副标题、右侧 badge/chevron），下拉/长列表滚动沿用共享滚动组件。`state` 三态：加载中（Wi-Fi spinner + `Loading…` 灰字，点击或超时重试）、空（`No Results` 或板块空提示）、失败（灰字原因 + “点按重试”，如 `No Wi-Fi`、`Set the date first`、`Can't connect`），行为与 Radio 空态按钮模式一致（`radio.md` 42–45 行）。

### 9.3 板块接口映射（路径与字段名最终以 spike 为准，解析器写成纯函数便于测）

列表行统一内存结构 `ne_row_t`（标题/副标题/封面 URL/时长 ms/`badge` 位/`song_id` 字符串），**不构造 `lib_src_t`**；只有点播转队列时才生成 `stSongInfo`（10.1）。`badge` 含 `VIP`、`TRIAL`（试听）、`PLAYING`（正在播该曲时的小标记）。

- **推荐**：
  - L1 推荐子页两行：`推荐歌单`、`每日推荐`。
  - 推荐歌单列表：候选 `/api/personalized`（只读推荐歌单数组），标题 `name`、副标题创作者 `copywriter` 或 `trackCount`、封面 `picUrl`；点进拉歌单曲目（见下方“歌单曲目通用拉取”）。
  - 每日推荐：候选 `/api/v1/recommend/songs` 的 `data.dailySongs[]` → 曲目列表（标题 `name`、副标题艺人 `ar[].name` 用 `, ` 拼接、时长 `dt` ms、专辑 `al.name` 与封面 `al.picUrl`、`fee` 预判 badge），曲目页顶部放 **Play / Shuffle** 两 pill。
- **播客**（平台声音节目，非 RSS）：
  - L1 播客子页两行：`我的订阅`（候选 `/api/djradio/sublist`）、`发现播客`（候选热门播客榜接口如 `/api/djradio/top/list` 或稳定的推荐播客接口，spike 选定一个）。
  - 点进播客 → 单集列表（候选 `/api/dj/program/byradio` 或新版播客单集接口，`limit=50&offset=...` 分页），每行标题 = 单集 `name`、副标题 = 时长（`m:ss`）或所属播客名，封面 = 单集 `coverUrl` 或所属播客封面。
  - 音频地址来源（spike 必查）：优先看单集返回是否带直接音频 URL 字段（有则按 7.3 播客直链例外处理），否则取单集的 `mainTrackId` 走 7.2 `player/url/v1`（有 `mainTrackId` 就当作普通曲目 id 走完整音质/队列机制）。**首版不做订阅/取消订阅按钮**。
- **我的音乐**：
  - **近期**：账号最近播放歌曲接口（候选 `/api/v1/play/record` 的 `type=1` 或对应 web 最近播放接口，spike 定）→ 按歌曲 id 去重（保留首次出现顺序）映射成曲目列表。
  - **创建 / 收藏**：一次拉当前用户歌单列表（候选 `/api/user/playlist?uid=<uid>&limit=1000`，`uid` 取账号接口的 `profile.userId`/`account.id`，存成字符串）：
    - **“我喜欢的音乐”特殊歌单**：用接口的 `specialType`（常见为 `5`，spike 核对值）识别，**不靠中文歌名匹配**；固定放在“创建”列表**第 0 行**，并强制可点。
    - **创建**：歌单属主 `userId`（转字符串）== 当前登录 `uid` 的歌单（`subscribed` 作辅助校验，spike 核对自建歌单字段），“我喜欢的音乐”置顶排第一，其余保持接口顺序。
    - **收藏**：`subscribed == true` 且 `userId != uid` 的歌单。
  - **专辑**：收藏专辑接口（候选 `/api/album/sublist` 分页）→ 列表行标题 = 专辑名、副标题 = 艺人名；点进调专辑详情（候选 `/api/album/<id>` 或 `/api/v1/album/<id>` 的 `songs`）成曲目列表。
- **歌单曲目通用拉取**：歌单详情接口（候选 `/api/v1/playlist/detail` 或 `/api/playlist/detail`）先取 `trackCount` 与 `trackIds[].id`（或分页 `tracks`）。若 `tracks` 不全则按每批 **100~200** 个 `id` 调批量曲目详情接口（候选 `/api/v3/song/detail` 的 `c` JSON 参数，spike 核对参数格式），worker 拉齐上限 1000 首后在模块缓冲组好完整快照，UI 一次换入（期间显示 `正在加载曲目…` 与当前已加载计数，避免分批闪屏）。
- **封面缓存**：存 `/mnt/mmc/.m1plus/ne-art/`，文件名 = 封面 URL 的 FNV-1a hash + 尺寸后缀（参照现有 `covercache` 命名避免同 URL 串图）。请求缩略图时若网易 `picUrl` 支持尺寸参数（`?param=120y120` 等，spike/现有 `pn` 网易图处理核对）就请求小图；缩略图下载上限 512 KB、大封面 2 MB，拒绝 text/html Content-Type。缓存总量上限 32 MB（超出按文件 mtime 淘汰最旧的一半），卡未挂载时跳过落盘只显示占位图（灰色音符图标，不报错）。

### 9.4 曲目行 `...` 与歌曲详情动作

- 曲目行 `...` sheet 首版只有：
  - **立即播放**：非网易云播放上下文以当前列表从这首起播（10.2）；已是网易云上下文则从这首重建/跳转播放队列到这首（简单可预期，不做跨来源“Play Next”插入，避免跨来源队列映射混排）。
  - **喜欢 / 取消喜欢**（对单曲调网易喜欢接口，乐观更新 badge/星状态，失败 toast 并回滚——与 Subsonic 的 `ls_favorite` 行为一致）。
- 歌单/播客/专辑的 `...` 首版不做复杂菜单（播放控制统一用曲目页顶部 Play / Shuffle pills），保持范围紧凑。

## 10. 播放集成（方案 A 落地细节）

### 10.1 队列记录与内存映射（避开 Subsonic 冲突）

- 起播时由 UI 线程建临时 `deque`（`_create_deque` + `_deque_push_back` 深拷贝字符串），填入全部已解析新鲜 URL 的记录后调 `pod_start_player(q, start_idx, CLASS_ALL_SONGS)`（先 `*(int *)G_CLASS_TYPE = CLASS_ALL_SONGS`，同播客路径），`start_player` 复制队列后销毁临时 `q`（同 `podcasts.c`）。
- 记录字段按 `patch/sbsrc.c` 的 `nl_push_queue` 模板（约 1007–1024 行）填，保证所有字符串指针非 NULL（无文本填 `""`）：
  - `REC_ID`：**网易专用正数高段合成 id**：`NE_REC_ID_BASE + slot`（`NE_REC_ID_BASE = 0x60000000`，`slot` 为本会话 0..`NE_QUEUE_MAX-1` 的稳定槽号；起播新一代次时基址在 `0x60000000..0x67f00000` 内按代次步进 `0x100000` 并回绕）。目的：避开 stock 本地库小整数 id，也避开 Subsonic 合成 id（`sbapi.c:2597` 恒为负数 `-(FNV & 0x3fffffff)-2`）。
  - `REC_PATH`：该槽**已解析好的新鲜流 URL**（起播时不存在占位假 URL，见 10.2）；`REC_NAME`：短文件名形式标题（去文件非法字符）；`REC_TITLE`/`REC_ARTIST`/`REC_ALBUM`/`REC_ALBUMARTIST` 填真实文本；`REC_TYPE = 8`、`REC_CLASS = 0`、`REC_TRACK`/`REC_YEAR` 填曲目值或 0。
- **网易内存映射表**（模块状态内，受锁保护，大小 `NE_QUEUE_MAX`）：以稳定的 `REC_ID` 为键，存会话代次、`song_id`、标题/艺人/专辑字符串（从会话曲目快照指针引用，会话不释放快照直到该代次结束）、封面 URL、`size`、`level` 名、`direct_url` 标记。队列 shuffle、删行和插入会改变数组下标；任何刷新/跳歌操作都须按 `REC_ID` 重新定位，不得缓存 `slot` 到 `PLAY_QUEUE` 下标的映射。
- **归属判定** `int ne_playing_ours(void)`：kill switch 不存在（`access(KILL_SD, F_OK) != 0`）&& 当前播放记录非空 && 其 `REC_ID` 命中网易映射表。它仅判定“当前曲是否属于网易”，不决定队列会话是否存活。**绝不靠 `REC_PATH` 是 http 判断归属**。
- **Subsonic 与网易隔离（硬审计项）**：保留 `sbs_playing_stream()` 对 HTTP 流的通用分类，不能为排除网易流而让它返回假；`playmore.c` 等路径依赖此判定防止把流 URL 加入本地歌单或删除流记录。凡共享 UI 应按具体来源显式分流：在 Now Playing 的封面/预取（`np_cover_file`、`np_server_art`、`np_prefetch`）、红心（`np_on_fav`）、Info（`np_stream_text`）及锁屏/迷你条对应点优先检查 `ne_playing_ours()`，走网易封面/喜欢/脱敏信息；其余 HTTP 流仍走既有 Subsonic/stock 逻辑。侦察清单必须覆盖这些实际调用点，不在 `sbs_playing_stream()` 内全局排除网易。
- 封面提供 `ne_rec_cover`（模仿 `sba_rec_cover`）：缓存有图返回 1、请求中返回 0 让页面下次 tick 再看、无图返回 -1；Now Playing 叠画分发与预取均在网易分支显式调用。
- Now Playing 红心：在现有 `np_on_fav` 分支中若 `ne_playing_ours()`，触发网易喜欢切换并返回 `RET_STOP`，绝不写本地 `myfav`；不假设存在独立的 stock `manage_myfav` hook。
- Now Playing Information：在 `np_stream_text` 的 Subsonic 流格式化前处理网易记录，Location 显示“网易云音乐”+ 曲目 id 或来源歌单名（不含流 URL），File Size 显示已知 `size`（MB），绝不展示 `REC_PATH`。

### 10.2 异步两段式起播（无占位 URL，整队列一次入队）

为了不出现“部分行没地址”的假 URL 或越界，也为了不卡 UI：

1. 用户点曲目行（或 Play / Shuffle）时（UI 线程）：检查卡挂载与 `get_wifisignal() > 0`（无网 toast `Connect to Wi-Fi first`）。建立自增 `req_gen` 起播任务：候选列表从当前列表截取（**最多 `NE_QUEUE_MAX = 500` 首**窗口：从点击位置向后取，不足从头循环补满到窗口上限——与 Subsonic `nd_play` 的窗口截断思路一致）。先按可播结果过滤并记录目标曲的稳定 `REC_ID`；`Shuffle` 动作设置现有 shuffle 标志，再经 `sh_load_playlist` 物理重排（目标曲仍由 stock 放在队首），普通 `Play` 则使用顺序队列。后续所有当前/未播判断按实时队列位置和 `REC_ID` 计算，不以初始 slot/index 推断。UI 给出“正在准备播放… 0/N”toast/轻量进度提示，用户按 Back 或再点新行立即取消旧 `req_gen`。
2. worker 串行批量请求这 N 首的 `url/v1`（每批 16 个 id，批间间隔约 **0.5 秒**防风控突发）：按 7.3 过滤不可播/试听项，把**每一首可播曲的新鲜 URL 与元数据**写进模块级“待起播快照”；失败批次做 1 次快速重试后跳过该批不可播曲。整体超过 **20 秒**未拿到首批 8 首（且后面也拿不到）则提前超时结束；候选耗尽即完成。
3. worker 完成置 `ready_gen = req_gen`。UI 定时器（250 ms）发现 `ready_gen` 有效且任务未被取消：
   - 若有效可播首数 == 0 → toast 原因（网络失败/全部需会员或无版权），不跳页。
   - 否则 UI 线程构造这批全部带新鲜 URL 的 stock 队列记录（10.1），按目标 `REC_ID` 找出过滤后目标下标，调 `pod_start_player(q, target_index, CLASS_ALL_SONGS)` 起播，并启动 10.3 的会话保活定时器。用户单纯离开网易云页面（例如切去设置）不取消已表达的播放意图；若任务仍是当前 `req_gen` 且准备期间没有其它音源开始播放，则完成后正常打开 Now Playing。用户显式取消、开始播放其它音源或新起播代次取代旧任务时，丢弃结果，不抢占页面/播放权。

### 10.3 URL 时效保活与预加载刷新（不加播放热路径 hook）

- 会话预取表以 `REC_ID` 为主键（最多 `NE_QUEUE_MAX` 项）记录：`url[512]`、`expi_sec`、`resolved_mono_ms`、`state`（`FRESH` 已同步进 `PLAY_QUEUE` 且新鲜 / `PENDING` worker 已拿到新 URL 待 UI 应用 / `DIRTY` 需 worker 重取）。年龄用单调毫秒时钟（实现时用 `patch/` 现有 monotonic ms 帮助函数，侦察确认函数名）计算，不受系统时钟调整影响。
- **worker 新鲜度循环**（仅当会话 `active`、Wi-Fi 可用、非待机断网时工作；Wi-Fi 掉线时挂起退避睡眠，不空转请求）：
  - UI 定时器每 500 ms 在锁内读取 `PLAY_QUEUE` 的 `(REC_ID, idx)` 有界快照并更新 `current_pos`，发布给 worker；worker 只读该快照和共享状态，**不直接读取 `PLAY_QUEUE`**。仅将当前 `pos` 之后仍存在的网易记录视为未播行。凡 `state != PENDING` 且（未解析过或 `age_ms > min(expi_sec*500, 600000)`，即寿命过半或满 10 分钟就换）标记为 `DIRTY`。shuffle、删除或其他队列编辑后，下次 UI 快照按 `REC_ID` 重建位置；绝不沿用旧数组下标。
  - 按离 `current_pos` 距离从近到远取最多 **16** 个 `DIRTY` 行拼一批请求 `url/v1`（带当前设置 `level`），拿到的新 URL **只写进预取表对应 `url` 并置 `PENDING`**（不碰 `PLAY_QUEUE`）。
  - 节流与退避：相邻两批请求间隔 >= **1.5 秒**；遇 HTTP 429、网络失败或 `-462` 风控码按 3s、8s、20s 退避（上限 60s）；遇 301 登录失效停循环并通知 UI 提示重登。`direct_url`（播客直链）槽位到期前向播客单集详情重取新直链再走同一 `PENDING` 流程。
- **UI 应用循环**（500 ms 定时器，网易云会话 `active` 时挂在会话自己的 500 ms timer 上——定时器只在 `active` 期间存在，关闭/停止即销毁，不扩大常驻主循环范围）：
  - 每 tick 最多应用 **4** 条 `PENDING` 记录到 `PLAY_QUEUE`（调用 10.4 的锁内替换 helper，以 `REC_ID` 查找当前下标并校验该行仍在播放位置之后），成功后该项标回 `FRESH` 并更新 `resolved_mono_ms`（应用时刻只更新状态标记，年龄基准记 URL 实际生成/请求完成时刻更准——以 worker 完成时刻写入 `resolved_mono_ms`，UI 应用不重置它）。
  - 若本轮替换触及了当前 `pos + 1` 行（或任何下一首预加载目标变化），helper 内部按 `shuffle.c` 既定顺序调 `cancel_preload()` 并将 `MCL_PRELOAD_NEXT` 置 `-1`（仅当原值 `> pos` 或按 `shuffle.c` 现有判断条件处理），使 stock 丢弃旧预加载、按新 `REC_PATH` 重新预加载。
- 暂停/熄屏/唤醒：暂停时维护循环继续低频保活（因为暂停后点下一首会直接跳未播行）；唤醒亮屏或恢复播放状态变为播放时，把 `pos` 后前 16 首立即标 `DIRTY` 优先刷新。手工点 Queue 页跳歌由 hook 51（10.5）兜底保证 URL 新鲜。

### 10.4 `PLAY_QUEUE` 安全修改原语（放 `patch/shuffle.c` 导出窄接口）

`nl_push_queue` 注释已说明 `_deque_push_back` 深拷贝并拥有字符串，所以**绝不在外部模块里直接改 `P(rec, REC_PATH)` 指针或 free 内部字符串**。利用 `shuffle.c` 现有的 `sh_enter()`/`sh_leave()`（`pthread_mutex`）、`cancel_preload()` 与队列编辑原语，在 `patch/shuffle.c` 新增两个导出函数（声明放 `patch/shuffle.h`）。调用者传稳定 `REC_ID` 而非缓存下标，helper 在同一把锁内查找并操作，避免查找与队列重排/编辑之间的竞态：

1. `int pod_queue_replace_path(int expected_rec_id, const char *new_path)`：
   - 锁内（`sh_enter`）：扫描实时 `PLAY_QUEUE` 查找 `expected_rec_id`，确认该行存在、位于 `mclGetPlayPos()` 之后且属于当前队列代次；不匹配则拒绝（防止外部刚切了别的播放源或队列已经编辑后误写）。
   - 用与 `shuffle.c` `pod_queue_insert` / Edit engine 相同的记录元素拷贝/赋值原语构造并替换该槽内容（实现前精读 `shuffle.c` 339–450 行确认用于“整行替换元素”的 libcstl 函数/栈上记录深拷贝赋值方式；字符串只经深拷贝进入 deque，临时栈记录引用参数不持久持有）。
   - 预加载处理严格照 `shuffle.c` 现有顺序并清 `MCL_PRELOAD_NEXT`。返回 0 成功，-1 拒绝（调用方下次 tick 重试或重判会话）。
2. `int pod_queue_remove_netease(int expected_rec_id)`：
   - 锁内查找该 `REC_ID` 并校验其当前下标 `> mclGetPlayPos()`（绝不删正在播或历史位置行）；调用 `shuffle.c` 中 `pod_queue_remove` / Edit engine **同一个内部静态删行函数**（不重写 pop/`sh.orig` 逻辑），从而完整继承其对 Shuffle 排列数组 `sh.orig` 的修正/失效与预加载取消处理。
   - 用途：播放过程中才发现的未播不可播行/无法刷新地址的行从队列剔除，防止 stock 播到空地址或 30 秒试听。删行后仅按 `REC_ID` 更新会话预取表；后续实时查找自然反映队列下标变化，不维护数组下标副本。

### 10.5 Queue 页任意点歌（唯一新增播放相关 hook：hook 51）

- Queue 页（`queuepage.c`）显示的是 `PLAY_QUEUE` 真实行（`queuepage.c` 已如此工作），网易记录的 `REC_TITLE`/`REC_ARTIST` 是真实歌名艺人，Queue 页正常显示。
- `queuepage.c` 至少有多处 `start_playqueue(index)` 调用，且其他抽屉/调用者也可能使用同一入口；因此采用 **`start_playqueue` 函数入口 pinned hook（编号 51，冲突则顺延）**，不只钩一个 Queue 页 call site。正常/快路径经 trampoline 原样调用 stock；kill switch 存在或目标 `REC_ID` 非当前网易代次时也原样回退。
- 目标网易 URL 为新鲜时立即经 trampoline 跳歌（快路径零延迟）。若目标网易行 `DIRTY`/`PENDING`，记录 `(req_jump_gen, expected_rec_id)` 并异步刷新，当前调用返回经反汇编确认的无操作/失败状态，不阻塞 UI。完成后按 `REC_ID` 重新查找并确认目标仍在当前队列、仍可播，再经 trampoline 调用 stock；超过 **5 秒**则放弃并 toast“获取播放地址超时”，当前曲继续播放。
- 异步完成路径必须补齐 Queue 页面刷新语义：在 `queuepage.c` 提供窄的 `queuepage_netease_jump_complete()`（仅当 Queue 页仍打开时设置 `FORCE_REFRESH` 并调用 `qp_load(0)`）；正常同步调用仍由原调用者处理其 `FORCE_REFRESH`/`qp_load`。若入口 hook 的真实 ABI、stock 返回值或 trampoline 不能安全满足这些条件，实施计划停下报告，不静默改成单 call-site 覆盖。

### 10.6 与本地音乐、Subsonic、Radio 的互斥与切换

- 网易云走 `pod_start_player`（`start_player`）→ 走 `mclLoadPlayList` + `mclStartPlayer`，现有 **hook 16**（`rd_start_player`）会把非电台启动识别为本地播放而先停掉正在播的 Radio（`radio.c` 注释已明确此职责），DAC/音量/蓝牙输出切换均由 stock `start_player` 处理。
- 网易会话代次的存活不取决于当前 `cc_playing()` 是否正好是网易曲：暂停/停止后若当前 `PLAY_QUEUE` 仍含该代次的 `REC_ID`，保留映射、快照和低频 URL 保活，以支持恢复播放；网易行全被删除或队列被本地/Subsonic `start_player` 替换时才结束该代次、取消 worker 并释放缓冲。当前曲来源显示仍只由 `ne_playing_ours()` 判定。
- 用户从 Radio 起播（Radio 走 `mcl_tidalStartPlayer`）时，即使旧 `PLAY_QUEUE` 暂时仍含网易记录，也按播放类型/Radio 状态转入 `INACTIVE` 并停刷；**网易不碰 hook 36（`mclAutoChange`）、hook 37 或 Radio 的任何状态机**。stock 自身对 `set-nexturl`/播完流的处理负责队列连播（与 Subsonic 队列连播一致）。
- 同一网易代次内再次点播应在会话状态提交时原子替换旧代次映射，避免旧播放记录仍引用已释放快照；不同音源已开始播放时，不得因较早的异步起播完成而抢占播放权。
- **听歌上报到网易**（让“近期”更新）：会话激活时由 UI tick 观察当前曲目播放时长（`mclGetPlayStatus() == 2` 时累计本次连续播放毫秒，切歌/暂停/停止清零或按累计规则，spike 核对上报参数）——累计 >= **30 秒**且该曲目本次播放未上报过时，把 `song_id` 标记投给串行 API worker 队列（低优先级、空闲时发，每次上报间隔 >= 10 秒节流，失败静默丢弃不重试风暴，绝不影响播放）。
- **本固件自带 Scrobbling（ListenBrainz/Last.fm）兼容**：侦察时 grep 本地 scrobble 模块（`scrobble.c`/`listens` 等）对 `sbn_http_url`/`sbs_playing_` 的处理；确保对网易流要么能读到真实标题/艺人正常上报，要么不拿 URL 当歌名上报脏数据。若改动过大，最低要求是“不向外部 scrobble 服务发送 URL 串”，具体纳入计划时按侦察结论定（留给 builder 的侦察项）。

## 11. 测试与预览策略

### 11.1 新增 `test/pod/netease.py`（Unicorn MIPS 测试；`net_perform` 全部 mock，绝不发真实网络）

按 `test/pod/` 模块规范声明 `SECTIONS`，纯函数与状态机分开测：
- `crypto_tests`：固定 16 字节 key 下 AES-128-CBC 与 `weapi` 输出对照已知测试向量；RSA-1024 公钥模幂用小组件精确期望字节/已知 RSA 向量验证（MIPS 32 位下大整数运算不溢出不截断）；Base64 边界；`necrypt` 在无 `/dev/urandom` 时的错误返回。
- `qr_tests`：已知 `https://music.163.com/login?codekey=...` 输入的 QR 矩阵尺寸与独立参考预生成的矩阵哈希/特征一致；超长输入拒绝；绘制坐标换算全部落在白色卡片内、quiet zone 整数像素对齐。
- `parse_tests`：截断/畸形 JSON、超 32 位及超 2^53 的数字 id 与字符串 id 精确保留；`freeTrialInfo` 为 null/对象/空对象、`url` 含 `|`/`}`/超长 512+ 字符、`ids` 乱序返回配对；列表 `specialType`/`userId`/`subscribed` 分流与“我喜欢的音乐”置顶不依赖中文标题。
- `quality_tests`：6 档 `level` 参数拼写；所选档直收、降级档返回实际档名并置提示标记；试听/`url:null` 过滤与 toast 汇总；音质文件读写与越界回默认；播放中改音质设置不打断当前曲。
- `cookie_tests`：多 `Set-Cookie` 行白名单合并、非白名单键丢弃、原子写读回、301/账号空转过期、手动导入验证通过才落正式文件并删导入文件（失败保留源文件）、全程任何输出不含 `MUSIC_U` 值。
- `login_tests`：801→802→803、800 与 180s 超时进 `EXPIRED` 停轮询、`-462`/`8821` 进 `BLOCKED` 停轮询；登录页中途关闭后 worker 完成不访问悬空窗口（harness 断言无崩溃/无 widget 写）。
- `queue_tests`：合成 `REC_ID` 区间与 Subsonic 负 id/本地小 id 不重叠；所有 `stSongInfo` 字符串指针非 NULL；worker 完成前不调 `pod_start_player`、取消后不调；不可播曲不入初始队列；worker 上下文 stock 函数调用次数为 0；Shuffle 物理重排后仍按目标 `REC_ID` 起播。
- `refresh_tests`：worker 只读 UI 发布的队列快照，不直接访问 `PLAY_QUEUE`；shuffle/删行后重建快照并按 `REC_ID` 重新定位；`pod_queue_replace_path` 拒绝缺失/已播/非当前代次 `REC_ID` 与 kill switch；触及下一首时调 `cancel_preload` 并清 `MCL_PRELOAD_NEXT`；每 tick 最多替换 4 条；`pod_queue_remove_netease` 拒绝删 `pos` 及之前行；入口 hook 51 在 kill switch/非网易行/`FRESH` 时原样 trampoline，对 `DIRTY` 行不阻塞并在刷新后复核 `REC_ID` 再跳、调用 Queue 刷新 helper。
- `isolation_tests`：`ne_playing_ours()` 只判当前曲归属，不决定会话存活；通用 `sbs_playing_stream()` 对网易 HTTP 流仍保持真；点红心调网易喜欢桩且返回 `RET_STOP`（stock 写 `myfav` 调用数为 0）；hook 28 对网易流地址写 `add_playrecord` 为 0；Info 页无 URL/`MUSIC_U`；暂停时网易行仍在同代次队列中则保活，新外部队列或 Radio 起播则退出。

### 11.2 联动测试、格式与构建节奏（按 `AGENTS.md` 与 [workflow](../../workflow.md)）

- 先 `uv run python -I tools/check.py --list` 核对 section 名。开发中跑目标 `make test TEST=`：新 `netease` 各节，加联动节：`settings/layout_tests`、`i18n`、`assets`、`navbars`（页面注册必跑）、`netservice`（或覆盖 `net.c` 的节）、`scrobup`（POST options 共享）、`shuffle`/`queue`（改 `shuffle.c` 必跑对应节）、`subsonic`、`radio`（归属互斥）、`menu`（菜单分组改动若存在该节）、`demo_diff`（新 hook 51）、以及 `lyrics`/`rows`（若 `pod.py` manifest 的 hook 键触发其检查，按 recipes 第 105–106 行必须更新并通过）。
- C 改后 `make format`；目标测试迭代失败只重跑失败节；最后一次编辑后跑一次 `make dev`（之前不要跑全量 `make test`、不循环 `make dev`）。涉及指令预算/压力输入时那一轮加 `PERF=1`。`docs` 文档改后跑 `make test TEST=docs`（仓库当前已有 `docs/recipes.md` 引用不存在 commit `2ef3283a` 的 1 项预存失败——不得谎报全绿，也不得在功能分支里擅自改那行 recipes 以免碰其 10000 字节预算；向维护者单独报告）。
- 预览状态至少含：未登录根页、已登录根页（含中文长昵称）、我的音乐 L1、歌单曲目列表（含 VIP/试听灰色标记与长歌名截断）、音质 picker（中文与英文最长档名）、扫码登录 `SHOW_QR`、`SCANNED`、`EXPIRED`、`BLOCKED` 页。用 `tools/peek.py` 裁剪检查布局、二维码白边与清晰度、文字溢出。
- `make dev` 产出后用 `make flash` 或 `make ota`（不会自动重建，必须先有通过的 `make dev`）做真机验证。

### 11.3 真机验证清单（硬件确认项，不用模拟测试冒充通过）

- 真扫码全流程（手机确认/取消、二维码过期刷新、`type=3` 是否遇到 `-462`；若遇到验证手动导入 Cookie 备用链路）；退出登录清 cookie。
- 6 个音质档实测返回格式、码率与采样率；`lossless`/`hires` FLAC 在 `hciplayer` 串流的缓冲稳定性与长时间不断流；播放信息展示与标签一致（无假无损）。
- 进度条拖动 seek、暂停恢复、随机/单曲循环/列表循环、熄屏锁屏连续播放、Queue 页显示与任意跳歌（hook 51 分支）。
- 连续播放跨越 URL `expi`（例如连续听 30–45 分钟）验证未播行刷新及时、无中途 403/过期断流；暂停 15 分钟后直接点下一首 URL 仍新鲜。
- 与本地歌曲、Subsonic、Radio 来回切：输出 DAC/Line Out/USB DAC/蓝牙耳机切换正常；锁屏/迷你条/Now Playing 封面与红心归属正确；TF 卡数据库无流地址写入最近播放/最爱。
- `/mnt/mmc/m1plus-off` 存在时全部 hook/叠画回退 stock；重启后 cookie 可复用或正常提示过期，无 crash guard 触发。

## 12. 写正式实施计划前的前置工作（Recon 与 Spike）

> 设计批准后进入实施计划（writing-plans）。为了让计划不含猜测，先做下面的只读侦察；接口 spike 需用户同意并配合手机扫码，作为一次性 throwaway 执行，产物不进产品代码。

### 12.1 只读二进制与源码侦察（只读 stock 树，绝不执行固件代码）

用 `uv run python -I tools/stock.py ...`（`addr`/`sym`/`callers`/`strings`）与源码阅读完成：
1. 枚举 `start_playqueue`（`0x4e4c00`）的全部 callers，核实函数入口 ABI、返回值、prologue、调用约定及 `queuepage.c` 的 `FORCE_REFRESH`/`qp_load` 后置行为；据此为函数入口 hook 51 生成 pin/trampoline 草稿，`tools/reach.py` 确认可达性并检查 hook 编号/重叠。若入口 hook 无法安全 trampoline，停止并带证据请用户重新决策，不自行改成单 call-site hook。
2. 精读 `patch/shuffle.c` 的 `pod_queue_insert`（339–450 行）、`pod_queue_remove` 与 Edit engine，确认“替换一个已有元素字符串”所用的 libcstl 元素赋值原语与锁内/锁外 `cancel_preload` 顺序，把 `pod_queue_replace_path` / `pod_queue_remove_netease` 精确到调哪个已有静态函数写进计划。
3. 反汇编 stock 预加载决策代码（`tools/pod.py` 中 `MCL_PRELOAD_NEXT` 注释指向 `0x5d2a9c`、`0x5d2ac4` 周围函数）及 `cancel_preload`（若在 `shuffle.c` 内看其实现），验证 stock 预加载读的确实是 `PLAY_QUEUE` 当前下一行的 `REC_PATH`，且 `cancel_preload` + `MCL_PRELOAD_NEXT = -1` 足以让它用新 URL 重新打开预加载；若发现 stock 把 URL 复制进了别处缓冲，据此调整 10.3 刷新点（需要额外 call-site hook 时在计划写明并重新给用户说明，不偷加 hook）。
4. grep `sbs_playing_server` / `sbs_playing_stream` / `sbs_playing_ours` / `sba_rec_cover`、`np_cover_file`、`np_server_art`、`np_prefetch`、`np_on_fav`、`np_stream_text` 与锁屏/迷你条封面入口在 `patch/*.c` 的全部调用点；保持 `sbs_playing_stream()` 对 HTTP 流的既有通用语义，产出显式网易分支的插桩清单，并检查 `playmore.c` 的 Add/Delete 防护与本地 scrobble 过滤。
5. 列出可复用的现成符号名并核对存在：单调毫秒时钟函数、`home_write_atomic`/`home_set_digit`、`KILL_SD`、`M1_MIN_EPOCH`/`M1_CA`、`get_wifisignal`、`sh_enter` 锁句柄形式、`REC_*` 偏移与 `NL_PATH`/记录大小 `REC_SIZE`，以及所有新按钮/图标在 `mod_icons.py` 与 `pod_ui.py` 的构建先例。

### 12.2 接口 Spike（需用户同意后执行；一次性 throwaway）

- 执行环境：脚本写在 `/tmp`（仓库外），用 `python3 -I`（标准库 `urllib`/`http.client` + 脚本内临时实现的 AES/RSA 测试函数）直接对 `https://music.163.com` / `https://interface.music.163.com` 发 HTTPS 请求。**不改仓库任何文件、不运行参考克隆代码**；扫码环节由脚本在终端打印字符二维码（或生成 `/tmp` 临时 HTML 供用户浏览器打开），**用户本人用手机网易云 App 扫码确认**；测试 cookie 仅存内存或 `/tmp` 0600 临时文件，结束清理。
- 必须实测出结论的问题（结果写进实施计划的事实清单）：
  1. **扫码登录**：`type=3` 两个路径在**纯 `/api/` 表单 POST** 与 **`weapi`** 下的响应；`803` 的 `Set-Cookie` 键集合（`MUSIC_U`、`__csrf` 等）与后续请求需要携带的完整 cookie 键；是否遇 `-462`/`8821` 及触发条件；账号信息接口路径与昵称/`userId`/`vipType` 字段；`/login/refresh`（或 token 续期）是否有必要及效果。
  2. **播放地址与音质**（最关键）：
     - `/api/song/enhance/player/url/v1` 在纯 `/api/` 表单、`weapi` 下能否成功（若 `/api/` 路径回 404/参数错，测试上游是否实际要求特定包装——但 `xeapi` 仅作探测记录事实，**不在 spike 后就默认实施 `xeapi`**）；6 个 `level` 各自返回的 `level`/`type`/`br`/`sr`/`expi`/`freeTrialInfo` 真实结构；`encodeType` 该传什么；批量 `ids` 一次 16 / 32 个是否可用。
     - **CDN 直连无 `Referer` 测试**：拿到 `url` 后模拟 `hciplayer` 行为——不带 `Cookie`、不带 `Referer` 直接 HTTPS GET 流地址，确认是否返回 200 音频而非 403（公开文档提过部分 CDN 403 问题），以及 Range/跳转行为。若网易 CDN 强制要自定义 `Referer`/`User-Agent` 头导致 `hciplayer` 直接拉流 403，这是方案 A 的硬阻断风险，必须实测提前暴露（备选是换不带防盗链的网易 CDN 域名或回报用户，不能假设能播）。
  3. **板块接口清单核对**：推荐歌单、每日推荐、用户歌单列表（`userId`/`subscribed`/`specialType` 实测值，尤其“我喜欢的音乐”的 `specialType`）、歌单详情与 `trackIds` 分页、批量曲目详情参数格式、最近播放歌曲接口与返回结构、收藏专辑列表与专辑曲目接口、播客我的订阅/热门播客/单集列表接口与单集音频 URL 或 `mainTrackId` 字段、歌曲喜欢/取消喜欢接口、听歌记录上报接口的路径与参数（在登录 cookie 下实测 `code == 200`）。
- Spike 完成清理临时 cookie；若实测发现核心需求在纯表单/`weapi` 下无法实现（必须 `xeapi`、或 CDN 防盗链阻断 `hciplayer` 直连），**带着实测数据回到用户面前重新决策方案/音质/架构**，不擅自改已批准范围。

## 13. 留给实现者自行决定的事项（不需再问用户）

- 新增 `ACT_*` 的具体数值（按 `pod_pages.py` 最大值顺延）、私有页面 `kind` 字符串、新 C 文件内部结构体布局与私有静态函数命名、是否把登录页拆成单独 `nelogin.c`（保持文件可读即可）。
- 封面占位图标复用现有灰色音符图标；列表副标题分隔符与时长 `m:ss` 格式化沿用 `patch/` 现成格式化帮助函数；toast 文案按现有截断规则控制长度。
- 页面像素坐标在共享布局/尺寸常量内微调（经预览渲染验证，不写死与字体度量冲突的坐标）；大标题折叠与列表滚动惯性直接绑定现有共享组件。

## 14. 文档收尾与仓库规则（实现完成时）

- 新建最终参考模块文档 `docs/modules/netease.md`（只写现状行为、接口/参数、pin/hook 清单、容量上限、凭证存储位置、已知限制；**无** handover、阶段、决策日志或 `## Tests` 类章节），并在 `docs/architecture.md` 模块索引表加一行（`test/docs.py` 强制检查索引）。
- 同步更新：`docs/modules/payload.md`（hook 51 与 sites 表）、`docs/modules/addresses.md`（新 stock 地址）、`docs/modules/network.md`（`post`/`post_len` 与禁跟随带凭证重定向规则）、`docs/modules/settings.md`（音质设置与 Page tree / Persisted choices）、用户指南相关文件（`docs/guide.md`/`docs/settings-guide.md` 按实际页面路径）与 `README.md` 的 Features 列表。
- 若新增通用注册表/重复步骤模式，更新 `docs/recipes.md`（注意其 10000 字节上限，写入前先精简合并旧句，不单纯堆字）；收尾跑 `make test TEST=docs` 确认本功能相关检查全过（`recipes.md` 预存的 `2ef3283a` 问题另行报告维护者）。
- 所有借用代码保留文件头许可证署名 + 模块文档出处；分支始终不改 `VERSION`、goldens 与 `docs/history.md`；规划文件与 handover 在 squash 合并前全部移除，不进 `main`。
