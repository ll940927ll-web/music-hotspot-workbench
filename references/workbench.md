# 工作台和日期归档

- `热点监控工作台.html` 可直接在浏览器打开。每次发布会把归档日期一起写入这份 HTML。分享可读的日报可发 HTML，继续编辑要同时保留「日报归档」。
- `日报归档/YYYY-MM-DD.json` 每个日期一份。同日更新已有日期，其他日期继续保留。日历依据北京时间，平台原帖和榜单分别保留各自的时间。
- 页面右上的「外观」可以改预设、强调色、留白、版式和标题字形。将导出的「工作台风格.json」放到工作台所在目录，可让下一份也沿用。也可以直接请 Codex 改这份设置并重建。页面即时调整依赖浏览器本地保存能力，导出设置可以跨浏览器使用。

风格字段均可省略，`accent` 留空使用预设色。

| 设置 | 取值 |
| --- | --- |
| preset | `xiaowu` 墨黑，`paper` 米纸 |
| accent | 例如 `#FFC200` |
| density | `comfortable` 舒展，`compact` 紧凑 |
| layout | `columns` 并排，`stacked` 纵排 |
| font | `ink` 书写风格，`system` 系统字体 |

改更细的布局时，将 `assets/workbench.html` 复制为工作台同目录的「工作台模板.html」，在副本内改样式。保留一个 `__WORKBENCH_DATA__` 入口和日期与三栏切换。发布与重建会优先使用这份副本。`--template` 可指定本地预览模板。

# 日报字段

取数后运行 `prepare.py` 可获得完整草稿格式。Windows 可用 `py -3` 代替 `python3`。所有 URL 都用可直接打开的公开 HTTPS 链接。所有发布时间、播放核验和互动取数时间使用带时区的 ISO 时间，例如 `2026-12-05T15:18:00+08:00`。榜期只有日期时用 `YYYY-MM-DD`。

- 顶层为 `date`、`updated_at`、`music`、`topics`、`videos`、`sources` 和 `notes`。日期格式 `YYYY-MM-DD`。来源为 `{label,url}` 数组，`notes` 为文本数组。
- `music` 包含 `note`、`groups` 和 `charts`。`groups` 固定 `multi`、`rising`、`bgm` 三个数组。每首填写 `title,artist,ranks,summary,url,playback,action`。`ranks` 是 `{label,rank,url}` 数组。`playback` 用 `verified`（本轮实播）、`earlier`（以前实播）或 `unchecked`（未实播）。在 `summary` 写版本、实播时间或时长。榜单填 `name,url,captured_at,released_at,tracks`，榜位列使用 `{rank,title,artists}`，`artists` 为文本数组。
- `topics` 和 `videos` 均为 `{note,items}`。每项必填 `title,url,reason,published_at,checked_at,likes`。话题另有 `extra`，可写分享或榜单依据，也可留空。视频另填 `author,comments,saves,shares,status`。状态 `new` 为本轮新入选，`reviewed` 为已报作品复核。同一时点的互动数保留平台显示精度，如 `168.6 万`、`3,594`。只有平台明确显示零时填 `0`。
- 数据不足时保留空数组，用 `note` 写本轮情况。展示历史榜单回放时标明其快照日期和未核内容。

从别处收到某天的日报 JSON 时，可以先用 `workbench.py validate --input <日报.json>`，再用 `publish` 导入。更新已有日期前先比较核验时间。改外观时只运行 `rebuild`。

## 昨日变动、七天走势与创作提示

- `publish` 对输入日报的日期做比较，`rebuild` 在终端汇总最新归档日。页面随日期切换，展示每类变动的全部条目。没有前一自然日归档时，显示所缺日期。
- 音乐以同一榜的歌名、歌手和版本为标识。只比较两天实际取得的榜段，名次提升至少 5 位计为飙升。趋势中的音乐使用单榜名次，第一名在上方。
- 话题使用 `comparison.hot_search_snapshots` 中北京时间当天最后一次有效的抖音热榜快照。每份含 `source_time` 和 `items`，每项取 `word` 与数值型 `hot_value`。两天均有同一话题的读数时，上涨至少 20% 列为大幅上涨；热度下降列为降温。缺失的读数在图上留空，原帖点赞和话题热度分别展示。旧归档仍可读取。
- 视频合并原帖核对清单 `videos.items` 与可选的 `videos.hot`，按作品链接识别。同一作品在清单间移动只计一次。淘汰指作品移出当日精选。
- 工作台离线生成每条精选音乐和每个编辑入选话题的抖音创作提示。展开「创作提示」后可按类型筛选，正文上方可逐条复制。

## 标签、评分和导出

草稿的每条精选、原榜曲目、话题和视频（含 `videos.hot`）都有 `tags`、整数 `score` 和按标签名索引的 `tag_confidence`。后者记录 `category`、`source`、`confidence`、`needs_review`。四类为创作适配、风险提示、热度趋势、版本属性。按元数据匹配 YAML 规则，起分、各标签分值、匹配条件和置信度均可在 `tag-rules.yaml` 编辑。基础分加已确认标签权重，上下限为 0 和 10。风险提示默认权重为零。

- 同一作品的前一日实测榜位、话题热度或点赞数用来判断趋势。曲目同榜前进或回落至少 5 位才打趋势标签。话题可填 `heat_word` 明确指向热榜原词。视频两天均须有当天核验时间及可比较的点赞数。
- 用文本编辑器打开草稿或当天归档，向 `tags` 添加名字或从中删除名字，再发布。保留系统记录的 `tag_state`，这样新草稿合并和后续重发会记得编辑决定。需要明确给自定义标签分类，可填写其 `tag_confidence` 的 `category`；新增标签默认为人工来源、高置信度。
- 辅助补标时可在一条草稿内填 `"llm_suggestions":[{"tag":"适合二声部","category":"创作适配"}]`。显式启用时才读入候选。来源 `llm-assist` 的标签为低置信度，网页标记「待复核」，暂不加分。人工确认时将它在 `tag_confidence` 内的 `source` 改为 `manual`，拒绝时从 `tags` 删除。规则有直接证据时优先采用规则。
- 「筛选标签」仅调整当页条目的显示。切换回「全部标签」即可复原。点「导出全日 CSV」或「导出全日 Markdown」可下载当前日期的全部条目，每行含标签数组、适配分及逐标签来源置信度。CSV 使用 UTF-8 BOM，方便 Excel 打开。
