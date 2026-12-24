# 网易云音乐设置入口整理设计

## 背景与目标

网易云音乐的 Audio Quality 目前直接放在根页面最后一行，NetEase Cache 放在
`Settings > Library` 末尾。根页面的「...」弹窗只提供 Account / Refresh Data（登录态）
或 Scan with NetEase Cloud Music（未登录态）。

本次把这两个设置集中到网易云音乐自己的 **Settings** 子页面：

- 根页面只移除 **Audio Quality**：登录态保留 Recommendations、Charts、Podcasts、
  My Music、Cached Songs 五行；未登录态只保留 Cached Songs。
- 根页面「...」弹窗在登录态变为 Account、Refresh Data、Settings；未登录态变为
  Scan with NetEase Cloud Music、Settings。
- 新增 **Settings** 子页面，包含 **Audio Quality** 和 **Cache** 两行，分别打开既有
  `m1plus_netquality` / `m1plus_necache` 选择页，并保留原有当前值显示。
- 从 `Settings > Library` 移除 NetEase Cache 行及其说明；说明
  “Caches played songs on the card, up to 2 GB.” 移到新的 Settings 子页面底部。
- 设置文件路径、单字符格式、Settings Files 列表与选择页的保存行为不变。

## 已选方案

采用与现有 Settings 页面一致的标准 cards 页，而不是在网易云主窗口里新增手绘菜单层。
用户在选项中回复“和原来一致”，因此复用现有值行和选择页机制。

- `tools/pod_pages.py` 新增：

  ```python
  NESET_PAGE = Page('m1plus_neset', 'm1plus_neset_page', 'Settings', layout=[
      Row('Audio Quality', ACT_NEQUAL, NEQUAL_PAGE_INDEX),
      Row('Cache', ACT_NECACHE, NECACHE_PAGE_INDEX),
      Note('Caches played songs on the card, up to 2 GB.', lines=2),
  ])
  ```

  放在 `PAGE_ORDER` 末尾（`m1plus_necache` 之后），并生成 `NESET_PAGE_INDEX`。
- `patch/m1plus.c` 新增 `pod_open_neset()`（`open_page(POD_NESET_PAGE, 0)`），
  `patch/home.h` 声明，`tools/pod.py` 的页面宏列表加入 `NESET`。
- `patch/nepage.c` 的 root 行构建和激活逻辑移除 `quality`；根页绘制不再画 Audio
  Quality 的值；`label_quality_value` 仍承担账号行的 VIP member / Standard 文本，
  保留不动。
- 根页面「...」弹窗新增 Settings 行，登录态三行、未登录态两行；点击调用
  `pod_open_neset()`。弹窗行图标新增 20 px 的 `pod_ic_vssettings`
  （`sliders-horizontal`），由 `tools/mod_icons.py` 生成。
- `CARD_GLYPHS` 增加 `'Audio Quality': 'sliders-vertical'`；`Cache` 已有
  `hard-drive` 图标。`Row('Audio Quality', ACT_NEQUAL, NEQUAL_PAGE_INDEX)` 与既有
  `pick_tab` 项配合，展示当前音质并打开选择页；Cache 行同理。

## 约束与非目标

- 不修改 `/mnt/data/m1plus/netease-quality` 和 `/mnt/data/m1plus/netease-cache`
  文件名、格式或默认值，也不改 Settings Files 的条目顺序。
- 不改动 `m1plus_netquality`、`m1plus_necache` 选择页的选项与勾选逻辑。
- 不改动 AnyConnect / Bluetooth / `hciplayer` 补丁范围，保留 crash guard 与 kill switch。
- 不修改 `VERSION`、`test/golden.sha256`、`docs/history.md`，不暂存 `AGENTS.md`。
- 预览、测试与模块文档随 UI 一起更新；`docs/modules/netease.md` 和
  `docs/modules/settings.md` 需在 40,000 字节预算内同步删减/改写旧描述。

## 验证

- 更新 `test/pod/netease.py`：根页面行与数量、未登录根页面、弹窗两态与 Settings
  入口、新 Settings 页面的两行及其打开既有选择页的行为、缓存说明位置、图标尺寸。
- 更新 `test/pod/settings.py`、`test/pod/menu.py`、`test/pod/i18n.py`：cards 页面
  清单加入 `m1plus_neset`，Library 页面删除 NetEase Cache 行/值/说明并调整换行计数。
- 更新 `tools/preview/preview_netease.py` 与 `tools/preview/preview_settings.py`
  的根页面、弹窗和设置页预览状态。
- 更新 `docs/modules/netease.md`、`docs/modules/settings.md`、
  `docs/settings-guide.md`，涉及替换/删除根页面 Audio Quality 与 Library NetEase
  Cache 入口的旧说明。
- 运行聚焦测试、`make format`、完整 `make dev`，重建并校验发布包；提交时只暂存
  本次显式文件（排除 `AGENTS.md`）。
