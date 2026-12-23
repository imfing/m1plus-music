# NetEase Cloud Music Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 在 M1 Plus 上增加独立的网易云音乐直连模块：扫码登录、推荐/播客/我的音乐浏览、按网易 `level` 选音质播放，复用 stock 播放队列/Now Playing/队列页。

**Architecture:** 纯 `/api/` 表单 POST 由单个按需串行 worker 执行；worker 不碰 widget/stock/`PLAY_QUEUE`，UI 定时器轮询结果。播放方案 A：带新鲜 URL 的 `stSongInfo` 队列交 `pod_start_player`；会话按稳定 `REC_ID` 映射，500 ms UI tick 维护未播窗口 URL 与队列刷新。自定义页面 `nepage.c`/`nelogin.c`，共享 UI 显式以 `ne_rec_*` 分流。

**Tech Stack:** MIPS32r2 freestanding C（无 `.bss`，大缓冲 heap）、`patch/net.c` libcurl、`pcjson.c` 的 `pj_span`/`pj_next`、AWTK、Unicorn 测试 `test/pod/netease.py`、`tools/pod.py`/`pod_pages.py`/`pod_ui.py`/`pod_pins.py`。

**Spec:** [`docs/superpowers/specs/2026-12-23-netease-cloud-music-design.md`](../specs/2026-12-23-netease-cloud-music-design.md)；spike 结果与本计划冲突时以本计划和 Global Constraints 为准。

## Global Constraints

- 无 `.bss`；大状态/列表/响应缓冲用 heap，`.scratch` 仅小控制块（指针初值非零）。
- worker 不碰 widget、不调 stock、不直接读写 `PLAY_QUEUE`/不调 `mclGetPlayPos`；UI 每 500 ms 发布队列快照并每 tick 最多应用 4 条 URL 刷新。
- 带 Cookie 的网易 API：`NET_FAIL | NET_HTTPS | NET_NODOWNGRADE | NET_NOFOLLOW | NET_NOENCODING`，`redirs=0`；`M1_CA` 校验绝不关闭。
- 不实现 `xeapi`/eapi；不执行参考克隆；不写 `myfav`/`recentplay`/`oftenplay` 流地址；日志/toast/Info 输出不含完整 `MUSIC_U` 或签名流 URL。
- 不扩大全局 paint/主循环 hook 范围；新 hook 必须 pin；异常或 `/mnt/mmc/m1plus-off` 回退 stock。
- 不做同步歌词/下载/搜索/排行榜/私人 FM/评论/多账号/音源解锁。
- 特性分支不动 `VERSION`、`test/golden.sha256`、`docs/history.md`；不跑 `ruff format`。
- 测试用 `uv run python -I`；`make format` 后按目标 `TEST=` 迭代失败节，最后只跑一次 `make dev`。

## 已验证事实（design §12.2 spike，2026-12-23）

- **纯 `/api/` 表单 POST 覆盖全部接口，不需要 weapi/AES/RSA/eapi**（weapi 实测返回空正文）；删除原设计 `necrypt.c` 与加密测试。host `https://interface.music.163.com`；头：iPhone NeteaseMusic UA（`NeteaseMusic 9.0.90/5038 (iPhone; iOS 16.2; zh_CN)`）、`Content-Type: application/x-www-form-urlencoded`、`Referer: https://music.163.com`、Cookie。
- QR：`POST /api/login/qrcode/unikey` form `type=3` → `{code:200,unikey:<36>}`；`POST /api/login/qrcode/client/login` form `key=<key>&type=3` → 801/802/803（部分响应 800）；803 的 `Set-Cookie` 键 `MUSIC_U,__csrf,MUSIC_A_T,MUSIC_R_T,MUSIC_R_U,MUSIC_SNS`。二维码文本 `https://music.163.com/login?codekey=<unikey>`（72 字节）。
- 成功基础 Cookie（登录前/全程随带并持久化）：`__remember_me=true; ntes_kaola_ad=1; _ntes_nuid=<64hex>; _ntes_nnid=<nuid>,<ms>; WNMCID=<6lower>.<ms>.01.0; WEVNSM=1.0.0; osver=Microsoft-Windows-10-Professional-build-19045-64bit; deviceId=<52hex>; os=pc; channel=netease; appver=3.1.17.204416; NMTID=00O<38hex>`；登录后合并白名单 `MUSIC_U,__csrf,MUSIC_A,MUSIC_A_T,MUSIC_R_T,MUSIC_R_U,MUSIC_SNS,NMTID`。
- 接口（均已实测 `code=200`）：
  - `/api/nuser/account/get` → `profile{userId,nickname,vipType,avatarUrl}`, `account{id}`。
  - `/api/personalized/playlist`（旧 `/api/personalized` 404）→ `result[]`；`/api/v3/discovery/recommend/songs`（旧 `/api/v1/recommend/songs` 404）→ `data.dailySongs[]`。
  - `/api/user/playlist` → `playlist[]`：自建 `userId==uid`，喜欢歌单 `specialType=5`，收藏 `subscribed=true`/`userId!=uid`/`specialType=100`。
  - `/api/v6/playlist/detail` → `playlist.trackCount,trackIds[],tracks[]`（实测 tracks 完整）；`/api/v3/song/detail` form `c=[{"id":...},...]` → `songs[]`。
  - `/api/play-record/song/list` → `data.list[].data` 为完整 song（`resourceType=SONG`）。
  - `/api/album/sublist` → `data[]`；`/api/v1/album/<id>` → `album,songs[]`。
  - `/api/djradio/get/subed` → `djRadios[]`；`/api/djradio/hot/v1` → `djRadios[]`；`/api/dj/program/byradio` → `programs[]`，单集只有 `mainTrackId`/`mainSong.id`（无直接音频 URL 字段），走普通 `url/v1`。
  - `/api/song/enhance/player/url/v1` form `ids=[id,...]&level=<level>&encodeType=flac`：32/69 id 均返回全部但**顺序不保证**；每项 `id,code,level,type,br,sr,size,expi,fee,freeTrialInfo,url`；`expi=1200`；URL ~287 字节、末尾 `.flac`、无 `|`/`}`。`hires` 可降 `lossless`，`jymaster` 可返回 `level=jyeffect`（96k FLAC）；必须显示实际返回档位。
  - `/api/radio/like` form `alg=itembased&trackId=<id>&like=true|false&time=3` → 200；实测 false 后歌单减 1、true 恢复。
  - `/api/feedback/weblog` form `logs=<urlencoded JSON>` → 200（startplay + play；近期即时刷新效果真机再验）；`/api/logout` → 200。
- CDN 直连（无 Cookie/无 Referer、Range 0-4095、MPlayer 或无 UA）：m701/m801 均 206、`Content-Type: audio/mpeg`、返回字节正确——方案 A 无阻断。

## Review Focus

- 畸形/截断/超 2 MiB JSON、超 32 位/超 2^53 数字 id、控制字节：不崩溃、不越界、不把半截字段写进队列。
- Shuffle 重排、Queue 删/插行、播放源切换、暂停/停止后刷新或 Hook 51 必须按锁内实时 `REC_ID` 定位，不写错歌/不写已释放队列。
- 与本地/Subsonic/Radio 互切：不写本地 `myfav`/播放历史，不显示带签名 URL/token，不破坏 `sbs_playing_stream()` 语义，不留下悬空页面/worker 写入。
- 页面/登录/列表请求进行中关闭或被覆盖：完成结果不得访问已销毁 widget；Back/重开不泄漏 timer/list/线程。
- kill switch、无 Wi-Fi、未设时钟、缺 CA/卡、3xx/429/风控码必须回退/提示；所有 hook 安全回退 stock。

---

### Task 1: 音质设置、页面/菜单注册、i18n 与资产骨架

**Files:** `tools/pod_pages.py`, `tools/pod.py`, `tools/pod_ui.py`, `tools/pod_i18n.py`, `tools/mod_icons.py`, `patch/m1plus.c`, `patch/menu.c`, `patch/home.h`, `patch/setfiles.c`；新建 `patch/nequal.c/.h`；测试 `test/pod/netease.py::registry_tests`，并更新受影响的 `test/pod/{menu,settings,netservice,lspage,volume,cardrun,btpage,libupdate,vu,i18n,assets,navbars}.py`。

**Interfaces:**
- `ACT_NEMUSIC=230`, `ACT_NEQUAL=231`, `ACT_NEQUALSET=232`；`NEQUAL_PAGE = Page('m1plus_netquality','m1plus_netquality_page','Audio Quality', layout=[Row('Standard',ACT_NEQUALSET,0), Row('Higher',...,1), Row('Very High',...,2), Row('Lossless',...,3), Row('Hi-Res',...,4), Row('Master',...,5)])`（cards picker）；`ACT_NEQUAL`∈`VALUE_ACTIONS`、`VALUE_INIT[ACT_NEQUAL]='Lossless'`，`ACT_NEQUALSET`∈`CHECK_ACTIONS`。
- `NEMUSIC_PAGE=Page('m1plus_nemusic','m1plus_nemusic_page','NetEase Cloud Music',kind='nemusic')`、`NELOGIN_PAGE=Page('m1plus_nelogin','m1plus_nelogin_page','Sign In',kind='nelogin')`；三页追加 `PAGE_ORDER` 末尾；`pod_ui.build_page` 加两个 kind 的骨架 builder（黑底/glass navbar/stock listview+scrollview+content view/后续控件名），后续任务填内容。
- `ITEMS` 末尾加 `Row('NetEase Cloud Music', ACT_NEMUSIC)`（冻结 id 25），`ITEM_IDS` 追加；`EXTRAS_GROUPS` Streaming=`('Subsonic','Tidal','NetEase Cloud Music')`；`ID_CHARS='012345678abcdefghijklmnopq'`，`MENU_FILE_MAX=29`；`patch/menu.c mn_id` 支持 `'a'..'q'`；`mod_icons.POD_ROWS['NetEase Cloud Music']=('pod_ic_netease','music')`。
- `nequal.h`：`NEQUAL_FILE "/mnt/data/m1plus/netease-quality"`，`NE_QUALITY_N 6`，`ne_quality_get/set(v)`（`set_read`/`home_set_digit`，越界回默认 index 3）、`ne_quality_level(v)`（`standard/higher/exhigh/lossless/hires/jymaster`）、`ne_quality_label(v)`（英文 i18n key）、`ne_level_label(level)`（另含 `jyeffect/sky/vivid/dolby`）。
- `patch/m1plus.c`：`VK_NEQUAL`、`pick_tab` 项 `{ACT_NEQUAL,VK_NEQUAL,ACT_NEQUALSET,ne_quality_get,ne_quality_set}`、`value_text` 分支、`int pod_open_nequal(void){return open_page(POD_NEQUAL_PAGE,0);}`；`setfiles.c sf_files` 加 `{NEQUAL_FILE,K_CHAR}`；`pod_pages.SETTING_FILES` 加 `'netease-quality'` 并重算 `INFO_SFOLD/INFO_DUR`。
- `pod_i18n.py` 添加 `_t`：`NetEase Cloud Music`（zh_CN=网易云音乐）、`Standard`、`Higher`、`Very High`、`Lossless`、`Master`（13 语言）；`Hi-Res` 复用 STOCK `hr`，`Audio Quality` 已有。

**Steps:**
- [ ] Step 1: 写 `registry_tests`（ACT 值、三页尾部注册/picker 行与默认、`ITEMS[25]`/`ID_CHARS[25]=='q'`/`MENU_FILE_MAX==29`/`parse_menu(b'q\\n')==[25]`、`format_menu(range(26))` 长 <29、音质读写/越界、`ne_level_label("jymaster")` 等）；先跑 `make test TEST=netease/registry_tests` 失败。
- [ ] Step 2: 实现 pages/ACT/菜单/i18n/图标/骨架 builder、`nequal.c/.h`、`pick_tab`/`value_text`/`setfiles`；更新所有硬编码页号、页数 +3、末尾顺序与菜单 25/26 断言的既有测试。
- [ ] Step 3: 跑 `make test TEST=netease/registry_tests,menu,i18n,assets,navbars,settings,lspage,volume,cardrun,btpage,libupdate,vu` 至通过；`docs/recipes.md` 既有 `2ef3283a` 失败不新增。
- [ ] Step 4: Commit（显式列路径）：`git add ... && git commit -m "feat: register NetEase pages, menu item and quality setting"`。

**要点：** 第 26 项必须扩展 `ID_CHARS`/`POD_MENU_FILE_MAX` 与 C `mn_id`，不能让旧 `home-menu` 因未知字符重置；`NEQUAL_PAGE` 用标准 cards picker，不自绘。

---

### Task 2: QR 编码器（byte mode, version 5-L）

**Files:** 新建 `patch/necode.c/.h`, `tools/necode.py`；改 `tools/pod.py`（`SOURCES` 加 `necode.c`，`NE_KEEP=['neqr_make']` 直到页面接入）；测试 `test/pod/netease.py::qr_tests`。

**Interfaces:** `#define NEQR_SIDE 37`, `#define NEQR_BYTES 172`, `#define NEQR_MAX 106`；`int neqr_make(const char *text, unsigned char *bits);` 返回 37 或 0。固定 QR Model 2 version 5、纠错 L（108 data + 26 EC 单块）、byte mode；>106 字节/NULL 拒绝；自动选 0..7 最小 penalty mask；输出逐行 MSB-first。`tools/necode.py` 独立模型 `encode(text)`。

**Steps:**
- [ ] Step 1: 写 `tools/necode.py` 和 `qr_tests`（用 72 字节登录 URL、106/107 字节边界、空/NULL、finder/格式位、与独立模型/固定期望矩阵比对）；跑 `make test TEST=netease/qr_tests` 先失败。
- [ ] Step 2: 实现 `necode.c/.h`（GF(2^8)、RS、pattern/alignment/mask/penalty，复制/参数化 `qr.c` 结构不改 `qr.c`），加入 `SOURCES`。
- [ ] Step 3: `make test TEST=netease/qr_tests` 通过；开发期用 host `qrencode -v 5 -l L` 核对固定期望（测试不依赖 qrencode）。
- [ ] Step 4: Commit `feat: add compact byte-mode QR encoder`。

---

### Task 3: HTTP POST、Cookie/格式化与纯 JSON 解析

**Files:** 改 `patch/net.h/.c`, `docs/modules/network.md`；新建 `patch/neparse.c/.h`；改 `tools/pod.py`（`SOURCES`/`NE_KEEP`）；测试 `test/pod/netease.py::{parse_tests,cookie_tests,format_tests}`。

**Interfaces:**
- `net_req_t` 在 `/* answered */` 前加 `const char *post; unsigned post_len;`；`net_perform` 仅 `if (r->post && !(f & NET_HEAD)) { SET(CURLOPT_POSTFIELDS,r->post); SET(CURLOPT_POSTFIELDSIZE,(long)r->post_len); }`；`post==NULL` 保持 GET；`""`+0 空体 POST；`NET_HEAD` 冲突忽略 post（`net.h` 注释）。
- `neparse.h` 常量/类型：
  ```c
  #define NE_ID 32
  #define NE_TITLE 128
  #define NE_SUB 128
  #define NE_ART 256
  #define NE_URL_MAX 512
  enum { NE_ROW_SONG=1, NE_ROW_PLAYLIST, NE_ROW_PODCAST, NE_ROW_PROGRAM, NE_ROW_ALBUM };
  enum { NE_BADGE_VIP=1, NE_BADGE_TRIAL=2, NE_BADGE_PLAYING=4 };
  enum { NE_SCOPE_PERSONALIZED=1, NE_SCOPE_RECOMMEND, NE_SCOPE_PLAYLISTS, NE_SCOPE_PLAYLIST_TRACKS, NE_SCOPE_RECENT,
         NE_SCOPE_ALBUMS, NE_SCOPE_ALBUM_TRACKS, NE_SCOPE_DJ_SUB, NE_SCOPE_DJ_HOT, NE_SCOPE_DJ_PROGRAMS, NE_SCOPE_SONG_DETAILS };
  typedef struct { unsigned char kind, flags; char id[NE_ID], title[NE_TITLE], sub[NE_SUB], album[NE_SUB], art[NE_ART]; unsigned duration_ms; } ne_row_t;
  typedef struct { ne_row_t *v; int n; int truncated; } ne_rows_t;
  typedef struct { char id[NE_ID], url[NE_URL_MAX], level[16], type[8]; unsigned br, sr, size, expi_sec; unsigned char valid, trial; } ne_url_t;
  void ne_rows_free(ne_rows_t *r);
  int ne_parse_login_code(const char *j, unsigned n);
  int ne_parse_qr_key(const char *j, unsigned n, char *unikey, unsigned cap);
  int ne_parse_account(const char *j, unsigned n, char *uid, unsigned cap, char *nick, unsigned ncap, int *vip);
  int ne_parse_ids(const char *j, unsigned n, char ids[][NE_ID], int max, int *count);
  int ne_parse_rows(int scope, const char *j, unsigned n, ne_rows_t *out);
  int ne_parse_urls(const char *j, unsigned n, ne_url_t *out, int max);
  ```
  用 `pcjson` 的 `pj_span`/`pj_next`；id 保留数字原文（不转 int）；字段截断/UTF-8 由 `pj` 保证；列表超 1000 或 `trackCount>1000` 置 `truncated`；`freeTrialInfo` 非 null/对象置 `trial`；URL 非 http(s)/含 `|` 或 `}`/长度>=512 置 `valid=0`。
- Cookie 纯函数（`neparse.h`）：`int ne_cookie_merge(char *jar,unsigned cap,const char *set_cookie_line);`（只合并白名单键、拒绝控制字节，返回是否变）、`const char *ne_cookie_value(const char *jar,const char *key,char *out,unsigned cap);`、`int ne_cookie_parse_import(const char *txt,unsigned n,char *out,unsigned cap);`（`;` 分隔 Cookie 导入提取白名单，截断/畸形 -1）。

**Steps:**
- [ ] Step 1: 写测试夹具/断言（真实 NetEase JSON 截取：推荐/每日推荐/用户歌单 specialType=5+100/playlist detail/song detail/recent/album/dj/url 降级+jymaster→jyeffect+trial 对象+乱序批量+超长 URL；畸形/截断 JSON；Cookie 合并/导入/控制字节；`net_perform` POST options 与 `NET_HEAD` 冲突）；跑 `make test TEST=netease/format_tests` 先失败。
- [ ] Step 2: 改 `net.h/.c`、`network.md`；实现 `neparse.c/.h` 与 Cookie 纯函数；`tools/pod.py` 加 SOURCES/keep。
- [ ] Step 3: 跑 `make test TEST=netease/parse_tests,netease/cookie_tests,netease/format_tests,pcnet,scrobup` 通过。
- [ ] Step 4: Commit `feat: add POST network support and NetEase JSON/cookie helpers`。

---

### Task 4: API worker、会话与所有异步命令

**Files:** 新建/改 `patch/neapi.c/.h`；改 `tools/pod.py`（SOURCES/keep）；测试 `test/pod/netease.py::{http_tests,api_tests,login_tests}`。

**Interfaces:**
- 常量/错误：`NE_API_HOST "https://interface.music.163.com"`、`NE_COOKIE_FILE CARD_DIR "/netease-cookie"`、`NE_COOKIE_IMPORT CARD_DIR "/netease-cookie-import.txt"`、`NE_JSON_MAX (2u<<20)`、`NE_BATCH 32`、`NE_LIST_MAX 1000`；`NE_OK=0, NE_ERR, NE_NOWIFI, NE_NOCLOCK, NE_NOCERT, NE_CERT, NE_AUTH, NE_BLOCKED`。
- `ne_result_t` 字段固定：`{int kind; unsigned gen; int code; int login_code; int vip; char unikey[64]; char uid[NE_ID]; char nick[96]; ne_rows_t rows; ne_url_t *urls; int nurls;}`；`void ne_result_free(ne_result_t *r);`。
- 提交/轮询：
  ```c
  int ne_api_start(void);
  int ne_api_guard(void);
  int ne_api_key(unsigned gen);
  int ne_api_poll_qr(const char *unikey, unsigned gen);
  int ne_api_verify(unsigned gen);
  int ne_api_import(unsigned gen);
  int ne_api_logout(unsigned gen);
  int ne_api_account(unsigned gen);
  int ne_api_rows(int scope, const char *id, unsigned gen);
  int ne_api_urls(const char *const *ids, int nids, int level, unsigned gen);
  int ne_api_like(const char *id, int like, unsigned gen);
  int ne_api_scrobble(const char *id, unsigned gen);
  int ne_api_take(ne_result_t *out);
  int ne_api_step(void);            // 测试/worker 执行一条 job
  unsigned ne_auth_gen(void);
  int ne_api_logged_in(void);
  void ne_api_cancel_all(void);
  ```
- Worker：按需创建单个 detached 线程，队列最多 8 job；无任务 200 ms 后自行退出（锁内判空/清 running）；同刻只跑一请求；`gen` 过时丢弃；结果通过 `ne_api_take` 转移所有权；worker 内只调 `net_perform`/`pcjson`/纯函数/堆缓冲。
- HTTP/Headers：表单用 `m1_urlenc`/`snprintf` 构造；`r.post/post_len`；栈上 `curl_slist` 节点（Content-Type/Cookie/Referer）；Global Constraints flags，`connect_s=10,total_s=25`，`xfer` 检查取消；响应增长上限 2 MiB；不打印 Cookie/URL。
- Cookie：`m1_card_mounted()` 时读；首次登录 `/dev/urandom` 生成基础设备 cookie；803 合并白名单并校验非空 `MUSIC_U` 后 `m1_card_write(CARD_DIR,NE_COOKIE_FILE,...)`，刷新最多 60 s 写盘；导入读取 ≤16 KB → 提取 → account 验证，成功才保存并 `unlink` 源文件，失败保留；logout 调接口后删文件/清内存/auth_gen++；301/账号空→`NE_AUTH`，`-462/8821/8810`→`NE_BLOCKED`；429/5xx/网络→`NE_ERR`；3xx 失败。
- API flows：key/poll/verify；account；`ne_api_rows(scope,id,gen)`（缺失 playlist/album tracks 时用 `ne_parse_ids` + song_detail 32 个一批补齐、截 1000）；`ne_api_urls` 每批 32、`encodeType=flac`、按 id 配对/校验/trial；like；scrobble 发 startplay+play 两条 `/api/feedback/weblog`；所有结果带请求 gen。

**Steps:**
- [ ] Step 1: 写 `http_tests`（脚本 curl 回答检查 URL/10015+60 表单体/Cookie/Referer/UA/flags/redirs/timeout/2 MiB 截断/3xx/429/证书/取消）、`api_tests`（各命令请求与结果、32 批量乱序配对、降级/trial/非法 URL 过滤）、`login_tests`（801/802/803/800/blocked、Set-Cookie 白名单/缺 MUSIC_U、导入成功删源/失败保留、logout、无 Wi-Fi/时钟/CA）；先跑 `make test TEST=netease/http_tests` 失败。
- [ ] Step 2: 实现 `neapi.c/.h`；`tools/pod.py` 加 SOURCES/keep；必要时补 `test/pod/harness.py`（worker 线程可直接调用 `ne_api_step`，不依赖真实线程）。
- [ ] Step 3: 跑 `make test TEST=netease/http_tests,netease/api_tests,netease/login_tests` 通过；断言 calls/toast 无 `MUSIC_U`/完整流 URL。
- [ ] Step 4: Commit `feat: add NetEase API worker, session cookies and async commands`。

---

### Task 5: 登录/账号页（`nelogin.c`）与 QR 绘制

**Files:** 新建 `patch/nelogin.c/.h`；改 `tools/pod_ui.py`（`build_nelogin_page` 完整控件）、`tools/pod.py`（SOURCES）、`tools/pod_i18n.py`（登录文案键）；测试 `test/pod/netease.py::login_ui_tests`，更新 `assets`/`navbars` 断言。

**Interfaces:** `int nelogin_open(void);`（`window_open("m1plus_nelogin")` + bind；已开 restack）；状态 `IDLE, KEY_LOADING, SHOW_QR, SCANNED, EXPIRED, VERIFYING, BLOCKED, ERROR, LOGGED_IN_VIEW`；页面 timer 250 ms 取 `ne_api_take`，QR poll 每 2.0 s 且 worker 空闲才发，180 s 本地超时；守卫失败（Wi-Fi/日期/CA）不起 worker；802→SCANNED；800/超时→EXPIRED；803→校验并写 cookie→verify；`-462/8821/8810`→BLOCKED；账号视图显示昵称/会员、重新扫码、导入、退出登录（确认→若 `ne_playing_ours()` 停网易/清会话→`ne_api_logout`→清理回根页）；销毁移除 timer/忽略结果。
- QR 绘制：`NEQR_CARD=288` 白色圆角卡片；`px=floor(288/(37+8))=6`，总绘制 270 px 居中；`neqr_make("https://music.163.com/login?codekey=<unikey>")`；`ne_qr_code` 的 `EVT_AFTER_PAINT` 画白底与黑模块（每行连续 dark 模块合并矩形，不改色不 blur）；控件名固定 `ne_qr_card,ne_qr_code,ne_login_status,ne_login_retry,ne_login_import,ne_login_logout` 等；样式由共享文本/布局模型生成。

**Steps:**
- [ ] Step 1: 写 `login_ui_tests`（资产名/控件、QR 几何/quiet zone/绘制 dark 全在卡内、守卫不发 worker、状态迁移/轮询不重叠/过期/blocked/803 缺 MUSIC_U、导入成功删源失败保留、logout 确认/停播/清文件、关闭后完成不碰 widget）；跑 `make test TEST=netease/login_ui_tests` 先失败。
- [ ] Step 2: 实现 `nelogin.c/.h`、`build_nelogin_page`、i18n 文案。
- [ ] Step 3: 跑 `make test TEST=netease/login_ui_tests,assets,navbars` 通过；`make preview` 检查 QR 可读性（最终预览在 Task 9 补齐）。
- [ ] Step 4: Commit `feat: add NetEase QR login and account page`。

---

### Task 6: 封面缓存、播放桥、URL 保活、队列刷新与 Hook 51

**Files:** 新建 `patch/necover.c/.h`, `patch/neplay.c/.h`；改 `patch/shuffle.c`, `patch/home.h`, `patch/entries.h`, `patch/queuepage.c`（加 `queuepage_netease_jump_complete`）, `tools/pod.py`, `tools/pod_pins.py`；测试 `test/pod/netease.py::{cover_tests,queue_tests,refresh_tests,lifecycle_tests}`；更新 `test/pod/lyrics.py` hook 集合、`test/pod/rows.py` 允许 patch 地址，必要时 `shuffle.py`/`queuepage.py`。

**Interfaces:**
- `necover.h`：`unsigned ne_cover_hash(const char *url); int ne_cover_get(const char *url,int big,char *path,unsigned cap); void ne_cover_trim(void);` 返回 1 缓存命中/0 排队或请求中/-1 无图或无卡。目录 `CARD_DIR "/ne-art"`，文件 `<hash8>-<250|500>.jpg`；请求 URL 追加 `?param=250y250`/`?param=500y500`（已有 query 用 `&`）；无 Cookie、HTTPS+NODOWNGRADE、允许少量跳转、拒绝 text/html；缩略图 ≤512KB、大图 ≤2MB；单个 detached worker 同时最多 1 个下载（其余返回 0/排队，最多 8 项）；`m1_card_write` 原子写；总目录 >32 MiB 删最旧约一半。
- `neplay.h` 固定：`int ne_play_start(const ne_row_t *rows,int n,int start,int shuffle); unsigned ne_play_gen(void); int ne_rec_ours(void *rec); int ne_playing_ours(void); int ne_rec_cover(void *rec,char *path,unsigned cap); int ne_rec_thumb(void *rec,char *path,unsigned cap); int ne_rec_size(void *rec); int ne_rec_liked(void *rec); int ne_like_toggle(void *rec); int ne_start_playqueue(int idx); void ne_play_step(unsigned now_ms);`
- `home.h` 新增：`int pod_queue_replace_path(int expected_rec_id,const char *new_path);`（0 成功/-1 拒绝）、`int pod_queue_remove_netease(int expected_rec_id);`、`int pod_queue_id_at(int idx);`、`int queuepage_netease_jump_complete(void);`。
- `shuffle.c`：`pod_queue_replace_path` 锁内拒绝 `dlna_running()`/kill/空队列/找不到 `expected_rec_id`/当前下标 `<= mclGetPlayPos()`；复制现有 `REC_SIZE` 字节到栈记录，改 `REC_PATH` 指向 `new_path`；`_create_deque("stSongInfo")`+`deque_init`+`_deque_push_back(tmp,rec)` 深拷贝，整行交换目标行与临时行（同 `row_swap` 逻辑），`deque_destroy(tmp)` 释放旧字符串；若改 `pos+1` 行调用 `cancel_preload()` 且 `*(int*)MCL_PRELOAD_NEXT>pos` 时置 -1；返回 0。`pod_queue_remove_netease` 锁内按 `expected_rec_id` 找当前 idx、要求 > pos、拒绝 DLNA，复用与 `pod_queue_remove`/`queue_edit` 相同的内部删行实现（可拆锁内 helper，保留 `sh.orig` 修正与预加载规则）。`pod_queue_id_at` 锁内读当前队列。
- 会话/队列：`NE_REC_ID_BASE=0x60000000`、`NE_QUEUE_MAX=500`、世代基址步进 `0x100000` 回绕；每槽固定 `REC_ID=base+slot`；heap 映射表 `{rec_id,song_id,title,artist,album,art,size,level,liked}`；URL 表 heap（500 槽 `url[512]/expi/resolved_ms/state`）。
- `ne_play_start`：复制候选 window（点击/首行起，循环补满 500），记录目标稳定 `REC_ID`/`gen`；`ne_api_urls` 每批 32 取当前音质 URL，过滤 `valid/trial`（过滤后 0 首 toast 原因不跳页）；准备中离开页面不取消，仅显式取消/新 `gen`/已开始其它音源丢弃；`pod_set_mode_for_queue(MODE_SHUFFLE)`（Shuffle）或 `pod_set_in_order_for_queue()`（Play），按目标 `REC_ID` 计算过滤后 `target_index`，`*(int*)G_CLASS_TYPE=CLASS_ALL_SONGS`，`pod_start_player(q,target_index,CLASS_ALL_SONGS)`；队列建完销毁临时 deque；`stSongInfo` 所有字符串非 NULL，`REC_NAME` 用去非法字符标题+响应 type 扩展名，`REC_TYPE=8,REC_CLASS=0`，元数据真实。
- 会话 timer 500 ms（仅 active 存在）：UI 线程锁内读 `PLAY_QUEUE` 全量有界 `(idx,REC_ID)` 快照 + `mclGetPlayPos()`+`mclGetPlayStatus()`；仅 `idx>pos` 且仍存在的网易行算未播；`time_now_ms()` 计算 age，未解析或 `age>min(expi*500,600000)` 标 DIRTY；按离 pos 近到远最多 32 条排队 `ne_api_urls`（批间隔≥1.5 s；429/失败/风控退避 3/8/20 s 上限 60 s；301 停并提示重登；Wi-Fi 掉线挂起）；每 tick 最多应用 4 条新 URL：锁内按 `REC_ID` 查实时 idx 调 `pod_queue_replace_path`，触及 `pos+1` helper 负责 cancel_preload/MCL_PRELOAD_NEXT；已播/消失/非本代忽略。`cancel_preload` 后本曲不保证 gapless，下一曲从队列新 URL 接（不播旧 URL）。`direct_url` 已取消。
- 生命周期：暂停/停止只要队列仍含本代 `REC_ID` 保留映射/快照/低频保活；外部队列（本地/Subsonic `start_player`）替换/网易行全部消失/Radio 起播/显式退出或登出→INACTIVE，取消待办、释放 heap、停 timer，不写队列；当前来源只由 `ne_playing_ours()` 判定。
- Hook 51 `ne_start_playqueue(int idx)`：入口 hook `0x4e4c00`，prologue pin `(0x3c1c0052,0x279c3950,0x0399e021)`，opcode `j ne_start_playqueue; nop`，trampoline 恢复 GP `0xa08550` 跳 `0x4e4c0c`（`0x27bdffe0`）；`extern int stock_start_playqueue_trampoline(int idx);`。kill switch/非网易行/URL 新鲜（age < min(expi*500,600000)）→trampoline 原样；网易行 DIRTY/PENDING→锁内记 `(jump_gen,expected_rec_id)`、触发高优先级刷新、返回 1 不阻塞；UI timer 完成后按锁内实时 `REC_ID` 找当前 idx、确认 URL 新鲜且仍同队列→调用 trampoline(idx)+`queuepage_netease_jump_complete()`；5 s 超时 toast 放弃/当前曲继续。hook 内无 UI 调用、可任意线程安全。
- Hook/pin 接线：`tools/pod_pins.py` 加 `START_PLAYQUEUE=0x4e4c00`/prologue/pins；`tools/pod.py` 加 trampoline、`hook(patched,START_PLAYQUEUE,...,ps['ne_start_playqueue'],'start_playqueue')`、`--undefined=ne_start_playqueue`、manifest `hook_start_playqueue`；`patch/entries.h` 声明 hook；`test/pod/lyrics.py` hook key 集合、`rows.py` 允许地址更新。
- 上报：UI timer 在 `mclGetPlayStatus()==2` 累计当前曲连续 ms，切歌/暂停/停止清零；≥30 s 且未报→`ne_api_scrobble(song_id,gen)`，间隔≥10 s，失败静默。
- `ne_rec_cover/thumb` 从映射 art URL 调 `necover_get(...,big=1/0,...)`；`ne_rec_liked`/`ne_like_toggle` 乐观更新映射 liked、入队 `ne_api_like`、失败回滚 toast。

**Steps:**
- [ ] Step 1: 写 `cover_tests`/`queue_tests`/`refresh_tests`/`lifecycle_tests`（REC_ID 不重叠；字符串非 NULL；worker/UI 不调 stock；trial/非法 URL 过滤；32 批量乱序配对；Shuffle 后按稳定 REC_ID；replace 拒绝 DLNA/kill/缺失/已播/非本代/内存失败，触 pos+1 清 preload；remove 拒绝 pos/历史；每 tick≤4；Hook 51 kill/非网易/FRESH 原样 trampoline，DIRTY 非阻塞、完成后复核 REC_ID 再跳、5s 超时、Queue refresh helper；暂停保活/外部队列或 Radio 退出；30s 上报节流；cover 无 Cookie/大小/失败/无卡/裁剪）；先跑 `make test TEST=netease/cover_tests` 失败。
- [ ] Step 2: 实现 `necover.c/.h`、`shuffle.c` helpers、`home.h`、`neplay.c/.h`、hook/pin/trampoline/manifest、`queuepage_netease_jump_complete`；更新测试断言。
- [ ] Step 3: 跑 `make test TEST=netease/cover_tests,netease/queue_tests,netease/refresh_tests,netease/lifecycle_tests,shuffle,queuepage,rows,lyrics,demo_diff` 通过。
- [ ] Step 4: Commit `feat: add NetEase cover cache, playback bridge, queue refresh and hook 51`。

**核对事实：** `start_playqueue` 入参 `a0=index`、返回 `v0=1`；`MCL_PRELOAD_NEXT=0xa0f33c`；`cancel_preload` 后 stock 本曲不再重开预加载，刷新后从队列新 URL 接下一首。

---

### Task 7: 主列表页、板块映射与菜单接线

**Files:** 新建 `patch/nepage.c/.h`；改 `tools/pod_ui.py`（`build_nemusic_page` 完整控件）、`patch/m1plus.c`（`ACT_NEMUSIC -> nemusic_open()`）、`patch/home.h`, `patch/entries.h`, `tools/pod.py`（SOURCES 加 `nepage.c`）；测试 `test/pod/netease.py::{ui_tests,menu_integration_tests}`，更新 `assets/navbars/menu` 相关断言。

**Interfaces:** `int nemusic_open(void); int nemusic_active(void);`；打开/复用 `m1plus_nemusic`，绑定控件与 250 ms 页面 timer，`EVT_DESTROY` 释放页面列表/timer；`EVT_WINDOW_TO_FG` 刷新音质/登录态/当前列表。
- 层级栈 8 帧 `{kind,scope/id,title,scroll_off,gen}`；Back 取消本帧请求、弹帧恢复 scroll，根级关闭；根 `...` 用 `popup_menu`+`rowmenu_open_rows`（账号/刷新 或 扫码登录）。
- 根 L0：未登录两 pill（扫码/导入，调 `nelogin_open()`）；已登录显示昵称/会员状态、推荐/播客/我的音乐三行 chevron、音质行（读 `ne_quality_get()`，点开 `pod_open_nequal()`）、`...` 卡账号/刷新；加载/空/错误用 `label_status` + 点击重试。
- 板块（全部经 `ne_api_rows(scope,id,gen)`）：推荐 L1 推荐歌单+每日推荐；播客 L1 我的订阅+发现（dj hot）→ programs（`mainTrackId` 作 song id，无 direct URL）；我的音乐 L1 近期/创建/收藏/专辑，`specialType==5` 置顶创建第 0 行，收藏按 `subscribed && userId!=uid`，专辑进 album tracks；歌单/专辑曲目上限 1000，截断 caption 提示；近期按 id 去重保序。
- 曲目列表：顶部 Play/Shuffle `sg_pill` 调 `ne_play_start(&rows,n,selected,shuffle)`；行 `...` 用 `rowmenu_bind_album`+`rowmenu_open_rows`（Play Now / Like/Unlike 调 `ne_play_start`/`ne_like_toggle`）；歌曲行 VIP/TRIAL badge；缩略图用 `ne_cover_get(art,0,...)` 文件解码，占位图标。
- 控件名固定：window `m1plus_nemusic_page`, navbar `btn_return/btn_backtoplayer`, 列表 `nemusic_listview/nemusic_scrollview/nemusic_view`, labels `label_status,label_row_title,label_row_sub,nemusic_title`, pills `ne_play,ne_shuffle`, rowmenu/popup 由 `row_menu(album=True)`/`popup_menu()` 生成。
- 页面 timer 取 `ne_api_take`（拥有/释放 rows/urls）并重绘；关闭页面忽略旧 gen，不悬空写 widget。

**Steps:**
- [ ] Step 1: 写 `ui_tests`/`menu_integration_tests`（资产控件/navbar/行命中、根页未登录/已登录、Back 层级/滚动恢复、loading/empty/error、specialType=5 置顶/created/subscribed 分流/最近去重/program mainTrackId/截断 1000、Play/Shuffle 调 `ne_play_start`、`...` 动作与喜欢回滚、关闭清理/无悬空写、`ACT_NEMUSIC` 打开页面）；先跑 `make test TEST=netease/ui_tests` 失败。
- [ ] Step 2: 实现 `nepage.c/.h` 与 `build_nemusic_page` 完整 asset；接 `ne_api_*`/`ne_play_start`/`ne_like_toggle`/`ne_cover_get`/`pod_open_nequal`/`nelogin_open`。
- [ ] Step 3: 跑 `make test TEST=netease/ui_tests,netease/menu_integration_tests,assets,navbars,menu` 通过；`make preview` 初检各层布局。
- [ ] Step 4: Commit `feat: add NetEase browse pages and section mapping`。

---

### Task 8: Now Playing/Queue/封面/红心/Info/Scrobble 隔离

**Files:** 改 `patch/libsrc.c`, `patch/nowplaying.c`, `patch/bigcover.c`, `patch/queuepage.c`, `patch/pulldown.c`, `patch/playmore.c`, `patch/onlineart.c`；测试 `test/pod/netease.py::isolation_tests`，并跑现有 `nowplaying,bigcover,queuepage,minibar,vinyl,lockscreen,playmore,onlineartpage,sbsrc`。

**插桩点：**
- `libsrc.c`：`ls_rec_server(rec)` 包含 `ne_rec_ours(rec)`；`ls_rec_cover` 对网易设置 `*server=1`、写 `file://` 并调 `ne_rec_cover(rec,url+7,cap-7)`，其他仍 `sba_rec_cover`（minibar/lockscreen/vinyl/Control Center 自动复用且不回落库封面）。
- `nowplaying.c`：`np_cover_file` 优先 NetEase `ne_now_cover`（封装 `ne_rec_cover`）；`np_prefetch` 对下一首 `ne_rec_ours(next)` 调 `ne_rec_cover`；`np_server_art` 对 `ne_rec_ours(t)` 分支取 NetEase 封面；`np_on_art_paint` 叠画条件含 `ne_rec_ours(t)`（覆盖正数 REC_ID）；`np_is_server` 保持 Subsonic，新增 `np_is_ne`；`np_fav_sync` 对网易用 `ne_rec_liked` 选 `btn_imgfav_style/btn_imgunfav_style`；`np_on_fav` 最先判网易→`ne_like_toggle`+刷新样式+返回 `RET_STOP`，绝不 `checkFavExist/addMyFav/deleteMusicFromFav/ls_favorite`；`np_stream_text` i==4/5 对 `ne_rec_ours(cc_playing())` 保留 stock 标签前缀，i=4 用 `ne_rec_size` 输出 `N.NN MB`/Unknown，i=5 输出 `"NetEase Cloud Music"`+短 song id（不含 URL/token）。
- `bigcover.c`：`bc_server_art` 先判 `ne_rec_ours(rec)` 用 `ne_rec_cover` 构造 `file://`；`bc_server` 包含网易避免回落本地专辑图。
- `queuepage.c`：`qp_srv(rec)` 包含 `ne_rec_ours(rec)`；`qp_srv_art` 对网易用 `ne_rec_thumb` 构造 `file://`，按 1/0/-1。
- `pulldown.c`：`cc2_server(rec)` 包含网易→隐藏星标/不可写 myfav；封面走 `ls_rec_cover`。
- `playmore.c`：`pm.srv` 对网易置 true（禁用 Find Cover & Lyrics/在线封面）；不要改 `sbs_playing_stream()` 通用语义（Add/Delete 已由 HTTP+0xf000 保护）。
- `onlineart.c`：`oa_rec` 对 `ne_rec_ours(rec)`/`sbn_http_url(path)` 返回 NULL，拒绝把流 URL 当本地文件。
- `scrobble.c`：不改协议；验证网易曲 `sc_tags` 用真实 `REC_TITLE/REC_ARTIST/REC_ALBUM`、`sc.local=0` 不写本地 listening history/Queue History、`sc_line` 不含 URL/MUSIC_U。

**Steps:**
- [ ] Step 1: 写 `isolation_tests`（网易/Subsonic 归属优先；`sbs_playing_stream` 对网易 HTTP 仍真；Now Playing 红心调网易桩返回 `RET_STOP` 且 myfav/stock 调用 0；Info 无 URL/MUSIC_U；ls_rec_cover/np_cover_file/np_on_art_paint/bigcover/queuepage 的网易封面分支不回落库封面；Control Center 隐藏星标；playmore Add/Delete 禁用/onlineart 拒绝；hook 28 写 0；scrobble 行无 URL；本地/Subsonic 新起播替换队列→INACTIVE；Radio→INACTIVE）。先跑 `make test TEST=netease/isolation_tests` 失败。
- [ ] Step 2: 按清单实现；更新现有测试中因正数 REC_ID 新分支所需断言，不削弱 Subsonic 测试。
- [ ] Step 3: 跑 `make test TEST=netease/isolation_tests,nowplaying,bigcover,queuepage,minibar,vinyl,lockscreen,playmore,onlineartpage,sbsrc` 通过。
- [ ] Step 4: Commit `feat: isolate NetEase streams in shared playback UI`。

---

### Task 9: 文档、预览与最终验证

**Files:** 新建 `docs/modules/netease.md`；改 `docs/architecture.md`, `docs/modules/payload.md`, `docs/modules/network.md`, `docs/modules/settings.md`, `docs/guide.md`, `docs/settings-guide.md`, `README.md`, `docs/recipes.md`（遵守 10000 字节上限）；预览脚本/共享布局模型；必要测试断言。

**内容：** `netease.md` 只写最终现状（接口/参数、纯表单 POST、cookie 文件/隐私、6 档及实际档位展示、队列 URL 保活、Hook 51/pins、容量上限 1000/500/2MiB/512/512KB/2MB/32MB、来源归属、已知限制；无 handover/phase/decision log/Tests）。`payload.md` 表加 `51 | start_playqueue 0x4e4c00 | [netease](../../modules/netease.md) | stock function`；`network.md` 记 `post/post_len`/`NET_HEAD` 互斥/禁带凭证重定向；`settings.md` 记 `netease-quality`/picker；`architecture.md` 索引加一行；README/指南加条目。
预览至少含：未登录根页、已登录根页（中文长昵称）、我的音乐 L1、歌单曲目（VIP/TRIAL/长标题截断）、音质 picker（中/英最长名）、登录 `SHOW_QR`（白卡/quiet zone）、`SCANNED`、`EXPIRED`、`BLOCKED`。

**Steps:**
- [ ] Step 1: 写文档/预览状态并用 `make preview` 渲染，`tools/peek.py` 裁剪检查无溢出；跑 `make test TEST=netease,docs,i18n,assets,navbars`（`docs/recipes.md` 预存 `2ef3283a` 失败与用户豁免的 spec 字节预算如实报告）。
- [ ] Step 2: 汇总目标 section（netease 全部 + settings/shuffle/queuepage/nowplaying/bigcover/minibar/vinyl/lockscreen/playmore/onlineartpage/sbsrc/pcnet/scrobup/radio/menu/i18n/assets/navbars/rows/lyrics/demo_diff），记录真实通过/失败。
- [ ] Step 3: 确认无 `pgrep -f '[t]ools/check.py --dev'` 后跑一次 `make LLVM_BIN=/usr/bin LLD_BIN=/usr/bin dev`；失败只修失败节后重跑一次，不循环；报告真实结果（Unicorn 非真机证明）。
- [ ] Step 4: Commit `docs: document NetEase Cloud Music module`（显式路径）。

---

## Self-Review

- **Spec coverage:** 登录/导入/logout→Task 4/5；推荐/播客/我的音乐/音质 picker/行操作→Task 1/4/7；播放方案 A/REC_ID/刷新/Queue Hook/30s 上报→Task 6；封面/Now Playing/Info/红心/Control Center/Subsonic 隔离→Task 8；测试/预览/文档→Task 3-9。原设计 `necrypt.c`/weapi/eapi/direct_url 已按 spike 删除；Task 6 用 `NEQUAL_PAGE` 标准 cards picker。
- **类型/接口一致性：** `ne_row_t/ne_rows_t/ne_url_t` Task 3；`ne_quality_*` Task 1；`ne_api_*` Task 4；`necover_*`/`ne_play_*`/`ne_rec_*`/hook 51 Task 6；UI 调用点 Task 7；共享 UI 分支 Task 8。
- **Review Focus 测试归属：** 畸形 JSON/边界 Task 3；队列/Shuffle/切源/刷新/生命周期 Task 6；隔离/隐私 Task 4/8；UI 悬空/登录状态 Task 5/7；守卫/kill switch Task 4/6/8。
- **未宣称真机事实：** 上报即时可见性、硬件连续播放/长时间 URL 保活/蓝牙输出等留设计 §11.3 真机清单。
