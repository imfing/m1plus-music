# 网易云播放流边听边存设计

## 目标

把「播放时缓存（While Playing）」从“起播后再单独下载整首歌曲”改为网易云 app 式**单流边听边存**：

- 播放器读取网络流时，将实际读到的媒体字节同步旁路写入缓存 `.part`，不再发起第二条完整下载请求。
- 正常播放到流结束后自动转正为离线缓存条目（文件、索引、封面缓存和 Cached Songs 列表），后续播放直接使用本地文件。
- 切歌、停止、切换模式、退出、Radio、kill switch 等取消/未完成播放丢弃 `.part`；不缓存半首歌，不产生孤儿文件。
- 「先下载再播放」和「不缓存」模式、缓存容量/淘汰/保护队列、Cached Songs 播放、封面缓存语义保持不变。

## 方案

### 共享格式 `patch/streamtap.h`

纯头文件（hciplayer 与 demo 共用，只依赖基本类型）：

- `STREAMTAP_CTL "/tmp/m1plus-stream-cache"`、`STREAMTAP_DIR "/mnt/mmc/.m1plus/ne-stream"`、
  `STREAMTAP_MAGIC "M1ST001"`、`STREAMTAP_DONE_MAGIC "M1SD001"`、`STREAMTAP_HOST_MAX 64`、
  `STREAMTAP_URL_MAX 512`、`STREAMTAP_FILE_MAX (512u << 20)`、`STREAMTAP_TOTAL_MAX (2u << 30)`。
- `streamtap_ctl_t`（全部 32 位字段，无对齐歧义）：`char magic[8]; unsigned gen, max_file, max_total; char host[64];`。
  `max_total` 是本次 generation 内所有新写入流字节的总预算，`max_file` 是单文件上限。
- `streamtap_done_t`：`char magic[8]; unsigned url_hash, gen, size; char url[512];`。
- `st_url_hash(url)`：FNV-1a32（种子 2166136261，与 `ne_cover_hash`/`m1_fnv` 相同）。
- `st_stream_path(out, cap, hash, gen, done)`：生成 `STREAMTAP_DIR/<hash8>-<gen8>.part|.done`，失败返回 0。
- `STREAMTAP_KILL "/mnt/mmc/m1plus-off"`（player tap 的 kill switch 检查）。

### hciplayer 只读流 tap（`patch/streamtap_player.c`）

包装 stock `stream_read_internal`（`0x4a6014`，签名 `int (stream_t *s, char *buf, int len)`）：

- 六个调用点（`0x4a6308, 0x4a6348, 0x4aac34, 0x4aada4, 0x4ccce4, 0x4ccf68`，原 `jal 0x4a6014` = `0x0c129805`）
  改为 `jal streamtap_read`；wrapper 先调用 stock 原函数，原样返回其值和缓冲区。
- `stream_t` 字段：`type +0x18`、`pos` 64 位低/高 `+0x30/+0x34`、`eof +0x48`、`url +0x5c`。
- wrapper 在 stock 调用前读取 `pos0`；返回 `ret > 0` 时旁路写入，`ret <= 0` 时只处理 EOF/中止。
- 控制文件在 `.data` 中缓存，最多每 500 ms 重读一次；新流（无活动槽且 `pos0 == 0`）与 EOF 时强制重读。
  控制文件缺失、magic/字段无效、kill switch 存在或 generation 变化时关闭并删除旧活动 `.part`，重置本 generation
  `used_total`。同一 generation 下只更新 `max_file/max_total/host`，不打断活动流。
- 每个 stream 独立槽位（`STREAMTAP_SLOTS = 4`，`.data`，无 `.bss`），记录 `stream*`、`url_hash/gen/expected`、
  `FILE*`、URL 文本（用于 `.done`）、最近使用序号；表满时关闭并删除最久未用槽位，fd 有界。
- 开始条件：控制有效、URL 为 `http(s)` 且 host 等于控制 host 或为其子域（大小写不敏感、按 host 边界匹配）、
  URL 长度 `< STREAMTAP_URL_MAX`、无同 `url_hash+gen` 的其他活动槽、`pos0 == 0`；以 `"wb"` 创建 `.part`。
- 写入条件：已有活动槽；`pos0 == 0` 视为从头重启（关闭并截断原 `.part`，重置 `expected` 并扣回旧字节预算）；
  `pos0 != expected`（seek/跳跃/错位）则关闭、删除 `.part`、移除槽位并停止该流；`ret` 超 `max_file` 或超
  `max_total - used_total` 则删除并停止；`fwrite` 失败同样删除并停止，绝不影响 stock 返回值。
- 正常结束：`ret == 0` 且 `eof` 置位且 `expected > 0` 时先重读控制确认同 generation，`fclose` 成功后写
  `streamtap_done_t` 到 `.done`（先写临时/直接 `"wb"`，`fwrite` 完整才保留），失败则删除 `.part`/`.done`。
  `ret < 0`、空流或非 EOF 的 0 返回不写 `.done`（非 EOF 保留槽位等待重试）。
- `tools/mod_player.py`：`SOURCES` 加 `streamtap_player.c`；`STREAM_READ_CALLS` 校验并改写六个 jal；
  `PINS` 固定 `0x4a6014` prologue、type/pos/eof/url 读写字段；`LIBC` 增补 hciplayer 已有 PLT 槽的
  `mkdir/unlink/pthread_mutex_lock/pthread_mutex_unlock`；链接 `-u streamtap_read`；manifest 记录
  `stream_read_calls` 与 `streamtap_*` 符号。payload `.data` 中的静态 mutex 零初始化可用。

### demo 侧控制、转正与生命周期

- 新 `patch/nestream.c/.h`：
  - `void ne_stream_boot(void)`：启动清理（unlink 控制文件及 `.tmp`，卡已挂载时清空 `STREAMTAP_DIR`）。
  - `int ne_stream_enable(void)`：仅 While Playing、卡已挂载、非 kill switch、非 Radio、Wi-Fi/API guard 通过、
    `NE_CACHE_DIR` 可用空间足够时启用；创建目录、清空 `STREAMTAP_DIR`、`gen` 递增（跳过 0）、
    `max_total = min(STREAMTAP_TOTAL_MAX, NE_AUDIO_MAX - ne_cache_total(), free_bytes - NET_RESERVE_KB*1024)`，
    `max_file = min(STREAMTAP_FILE_MAX, max_total)`；`m1_save_as` 原子写控制文件（`host="music.126.net"`），
    成功返回 1 并记下当前 gen，否则清理并返回 0。
  - `void ne_stream_disable(void)`：unlink 控制文件、清空 `STREAMTAP_DIR`、清状态；卡未挂载只清内存/控制文件。
  - `unsigned ne_stream_gen(void)`：当前启用 generation，未启用返回 0。
  - `void ne_stream_budget_add(unsigned bytes)`：活动时提高同 generation 的 `max_total`（上限 `STREAMTAP_TOTAL_MAX`）
    并重写控制文件，用于缓存淘汰/丢弃释放的预算。
  - 将 `ne_stream_disable()` 接入 `ne_cache_cancel()`，覆盖停止、模式切换、新播放、会话失活、切源/Radio、kill switch。
  - `home_boot` 调用 `ne_stream_boot()`（`patch/home.c`、`patch/entries.h` 声明）。
- `patch/neaudio.c/.h`：
  - 新 `int ne_cache_adopt_stream(const ne_cache_ent_t *meta, const char *url, const streamtap_done_t *done, const char *part_path, const char *done_path)`：
    校验卡已挂载、`meta->song_id`、done magic、`url_hash == st_url_hash(url)`、`gen != 0`、`strcmp(done->url, url) == 0`、
    `0 < done->size <= NE_AUDIO_FILE_MAX`、若 `meta->size > 0` 则 `done->size == meta->size`、未已缓存、
    `m1_read_file(part_path, 4, &n)` 首字节非空且非 `<`/`{`/`[`。
  - 复用 `cache_make_room(done->size, 1, &cap)`（淘汰后按差额调用 `ne_stream_budget_add`），`done->size <= cap` 后
    `rename(part, 最终路径)`、`net_sync_dir(NE_AUDIO_DIR)`、按实际大小写索引（失败删最终文件）、请求
    `ne_cached_cover_get`、把 song id 放入 `cw.saved_id` 供现有 `ne_cache_take_saved`/`cache_slot_from_cache` 更新队列；
    成功删除 `.done`，任何失败删除 `.part` 和 `.done`，不留下半成品。
- `patch/neplay.c`：
  - 移除 While Playing 的旧后台整首下载请求与切歌取消；`cache_play_tick` 在 While Playing 只保留已缓存当前曲目
    `touch`（Before Play 预取/回退路径不变）。
  - `prep_finish` 在 `pod_start_player` 前对 While Playing 且队列含远程槽位调用 `ne_stream_enable()`；失败不阻塞播放。
  - 新 watch 表（最多 4 项，`.scratch`）在每 tick 记录当前与下一 live 队列槽位（`rec_id`），并保留上一当前曲目
    直到处理完；检查对应 `.done`/`.part`：
    - `.done` 存在：读入 `streamtap_done_t` 并调用 `ne_cache_adopt_stream`；成功后槽位/队列由 `cache_slot_from_cache` 更新为本地；
      无效/失败清理 part/done 并移除 watch。
    - 无 `.done` 但有 `.part`：仍为当前/下一曲则继续等待；已切走则删除 part/done 并移除 watch。
    - 无文件且非当前/下一曲则移除 watch。
  - `ne_play_step` 顺序：`cache_protect_now()` → `ne_cache_step()` → `stream_tick()` → `ne_cache_take_saved()` /
    `cache_slot_from_cache` → 现有 prep/play/start ticks；`stream_tick` 在非 While Playing、卡拔出、会话失活时清理。
  - 会话清理/停止/模式切换/Radio/退出/kill switch 通过 `ne_cache_cancel` 禁用 tap 并清空 `STREAMTAP_DIR`。
- `tools/pod.py`：demo `SOURCES` 加 `nestream.c`，`NE_KEEP` 保留测试直接调用的 streamtap 入口（如需要）。

### 测试与文档

- 新 `test/pod/streamtap.py`（`SECTIONS = [player_tests]`）：pins/manifest/六调用点校验、变异拒绝；Unicorn 下
  模拟 `stream_read_internal` 测试正常写入+EOF `.done`、无控制/坏 magic/kill/非 http/错 host/Radio 不写、
  临时空读、`pos0==0` 重启截断、seek/跳跃删除并停止、`max_file`/`max_total` 上限、跨流预算、多流槽位与淘汰、
  `fwrite`/done 写失败、stock 返回值/缓冲区转发。
- `test/pod/netease.py`：更新 `cache_tests` 的 Background/While Playing 流程为控制文件+模拟 hciplayer 写
  `.part/.done` 后自动转正（索引/封面/Cached Songs/队列本地路径），不再启动二次下载；新增测试覆盖切歌丢弃半成品、
  自动下一首/预取完成转正、offline/本地文件/Radio/kill/模式切换/停止清理、容量淘汰与保护、坏 done/大小不符/HTML 首字节拒绝、
  Before Play/Off 回归；`ne_cache_adopt_stream` 单元测试。
- 文档：新 `docs/modules/streamtap.md`；更新 `docs/architecture.md` 模块索引、`docs/modules/netease.md`
  Offline cache/Playback 段落（保持 ≤40,000 字节）、`docs/recipes.md` 的 hciplayer 源文件/pin 说明。
- rootfs：在 `tools/mod_icons.py` `PACKED` 加入 `tape_hubs_metal, usb_dac, usb_storage, btrecv_icon, wifits_icon,
  ipod_wheel, pc_atlas, ipod_wheel_dark, tape_top` 并用 `--generate` 重新生成提交的 PNG（像素/尺寸/mode 不变），
  为新增 payload 留出 rootfs 余量；最终 release rootfs ≤ 55,885,824 字节。
- 验证：`make format`、聚焦 `TEST=streamtap,netease,peq,radio,crossfade,mqa,assets`、完整 `make dev`（仅允许已知基线
  失败）、重建 release 包并 `fwtool.py verify`；不暂存 `AGENTS.md`，不改 `VERSION`、`test/golden.sha256`、`docs/history.md`。

## 非目标

- 不改变普通本地音乐、Radio、Subsonic、播客下载、播放器解码/输出和音质逻辑。
- 不缓存未完整播放/被 seek 打断的流（回退到 0 重新开始除外），不做断点续传；不恢复旧的第二条后台下载。
