# 网易云离线缓存歌曲封面同步设计

## 目标

让每首已缓存的歌曲都有对应的本地封面缓存，离线时 **Cached Songs** 列表、Now Playing/大封面和队列
缩略图都能显示封面；删除或淘汰缓存歌曲时同步移除其封面，避免“缓存歌曲数”和“缓存封面数”不一致。

## 已选方案

在现有 `necover.c` 封面下载器上增加一个**缓存歌曲封面目标目录**：

- 新目录 `/mnt/mmc/.m1plus/ne-cache-art/`，每张封面只保存一份 **500 px** JPG：
  `<fnv1a32(art_url)>.jpg`。列表 40 px 缩略图、Now Playing、大封面和队列缩略图都共用这一张，
  所以每首有有效封面的缓存歌曲对应一张文件；同一封面 URL 被多首缓存歌曲共用时只保存一张，
  直到最后一个引用它的缓存歌曲被删除。
- 复用现有封面下载队列/worker 的 HTTPS 校验、`?param=500y500`、HTML/大小限制、原子写入和
  失败 60 s 退避；队列项增加“缓存歌曲封面”目标标志，坏 URL 记录按目标区分。该目录不参与
  通用封面缓存 `ne-art` 的 32 MiB 淘汰；通用 `ne-art` 的行为和目录保持原样。
- 音频缓存条目保存成功时立即为 `ent.art` 请求缓存封面（若已存在则不重复下载）；缓存列表
  绘制或缓存歌曲播放取封面时，如果封面尚未落盘则复用同一 API 补排队/重试（在线时）。
- 音频缓存条目被删除、淘汰或因音频文件缺失被丢弃时，若没有其他缓存歌曲引用同一 `art`，删除
  对应缓存封面；缓存索引加载时扫描 `ne-cache-art`，删除未被任何当前缓存条目的 `art` 引用的
  孤儿封面和残留临时文件。
- 空或无效/非 HTTPS 的封面 URL 不生成假文件，继续使用现有占位图；不影响音频缓存成功。
- 通用浏览封面 `ne-art` 和浏览器缓存逻辑不变；不新增翻译 key 或 UI 资源。

未采用直接复用 `ne-art` 并做引用保护：会让浏览产生的其它封面混入计数，且需要在 `necover.c`
与 `neaudio.c` 之间引入 32 MiB 淘汰保护耦合，无法直接保证缓存歌曲与封面一一对应。

## 接口与集成

- `patch/necover.h` / `necover.c`：
  - `#define NE_CACHE_ART_DIR CARD_DIR "/ne-cache-art"`
  - `int ne_cached_cover_get(const char *url, char *path, unsigned cap);`
    返回语义与 `ne_cover_get` 一致：`1` 已缓存并写入路径，`0` 已排队/下载中，`-1` 无效/无卡/
    退避中；只使用 500 px 下载。
  - `void ne_cached_cover_remove(const char *url);` 删除该 URL 的缓存封面。
  - `void ne_cached_cover_prune(const char *const *urls, int n);` 删除未被 `urls[]` 引用的孤儿
    封面文件。
- `patch/neaudio.c`：
  - 条目保存成功后请求 `art` 的缓存封面。
  - `cache_drop`/`ne_cache_remove`/淘汰/缺失文件清理删除条目时，如没有剩余条目使用同一 `art`
    则删除封面。
  - `cache_load` 完成索引/音频孤儿清理后调用 `ne_cached_cover_prune` 清理无主封面。
- `patch/nepage.c`：`NP_CACHED` 行 tile 用 `ne_cached_cover_get(art, ...)`；在线缺失时可排队下载，
  离线已有文件直接返回 `file://` 路径，否则占位图。
- `patch/neplay.c`：`ne_rec_cover`/`ne_rec_thumb` 对 `slot->cached` 的记录先走
  `ne_cached_cover_get`，其余 NetEase 记录继续走原 `ne_cover_get`，保证离线播放/大封面使用
  缓存封面。

## 测试与文档

- `test/pod/netease.py`：扩展 cover 测试覆盖缓存封面 API（独立目录、单 500 px 文件、共用 URL、
  remove/prune、坏 URL 独立退避）；扩展 cache 测试覆盖缓存保存后封面下载、离线 Cached Songs
  列表/Now Playing/大封面/队列缩略图命中缓存封面、删除/淘汰只删最后一个引用的封面、加载清理
  孤儿、通用 `ne-art` 淘汰不删除缓存封面、空/非法封面不阻止音频缓存；更新原缓存测试的网络
  答案/线程排空逻辑。
- `tools/pod.py` 在测试需要直接调用新公共函数时把相应符号加入 `NE_KEEP`。
- 更新 `docs/modules/netease.md` 的 Covers / Offline cache 段落说明新目录、500 px 单封面、
  保存/淘汰/清理规则；保持 ≤40,000 字节。
- 运行聚焦测试、`make format`、完整 `make dev`（仅允许已知基线失败），重建并验证 release
  包 rootfs ≤ stock；不暂存 `AGENTS.md`，不改 `VERSION`、`test/golden.sha256`、`docs/history.md`。

## 非目标

- 不改通用 `ne-art` 封面尺寸、32 MiB 上限和浏览页面封面行为。
- 不改音频缓存容量/模式/播放切换语义，不改 UI 布局或翻译。
