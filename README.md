<picture>
  <source media="(prefers-color-scheme: dark)" srcset="public/brand/hoyopro-wordmark-white.svg">
  <img src="public/brand/hoyopro-wordmark-original.svg" alt="HOYOPRO" width="240">
</picture>

# HOYOPRO · 米哈游游戏进度

一个面向玩家的中文日程网站。首页以两项全宽重点开场，随后平铺近期事件卡片、按导航顺序轮播十款游戏的主视觉，最后汇总跨游戏日程。事件图片与官方公告内的具体事件对应。每条重要记录都可以打开官方证据。游戏详情可通过 `games/genshin/` 一类链接直接访问，旧的 `?game=genshin` 分享链接也会定位到相应游戏。

[访问 HOYOPRO](https://airanluo-dot.github.io/HOYOPRO/) · [开发看板](https://github.com/users/airanluo-dot/projects/1) · [采集和发布时间记录](https://github.com/airanluo-dot/HOYOPRO/actions/workflows/collect.yml)

### 复用循环图库

页面模板已加载 `gallery.css`。新图库用一个有唯一 ID 和可访问名称的容器，内部放置 `.gallery-stage` → `[data-gallery-viewport]` → `[data-gallery-track]`。轨道中的每个 `.gallery-item` 是一张卡片，调用方用 CSS 设置卡宽。图片、标题和链接沿用各页面自己的内容。

```js
import {galleryControls, mountGallery} from './gallery.mjs';

const stage = section.querySelector('.gallery-stage');
stage.insertAdjacentHTML('beforeend', galleryControls(itemNames, '选择项目'));
const release = mountGallery(section);
```

控件和卡片按相同顺序排列。静态页面可以在预渲染时输出控件，浏览器接管页面后再调用 `mountGallery`。销毁时调用 `release()`，它会解除监听并返回播放位置和暂停状态。整块重绘后可用 `mountGallery(newSection, {state})` 接续，也可通过 `dwellMs` 和 `transitionMs` 为其他图库设置时长。

首页参考 Apple「先刷重点」的原生横向滚动、吸附和计时分页。静态主视觉停留 6.15 秒，翻页用 1 秒，末项连续回到首项。系统开启减少动态效果时，默认手动浏览。[Apple 参考图库](https://www.apple.com.cn/iphone-18-pro/#highlights)

上下滚动网页时，轮播保留播放状态。点击左右露出的卡片或卡间空隙，会把相邻项滑到当前位并暂停；再次点击当前卡片可打开原链接。横滑、点选和首尾衔接均由 `mountGallery` 处理。

## 本地查看

需要 Python 3.9 或更高版本。从仓库根目录启动静态服务器后打开 `http://127.0.0.1:8732/`。

```sh
python3 -m http.server 8732 --bind 127.0.0.1 --directory public
```

`public/` 含已生成的首页和十个游戏详情页。标题、图片、导航和已核实的正文随首个 HTML 响应到达。浏览器再接管倒计时、筛选、弹窗和后台更新。页面底部提供最近核实时间以及逐源检查记录。

## 采集、验证与恢复

```sh
mkdir -p state
[ -e state/records.json.gz ] || cp config/initial-state.json.gz state/records.json.gz
HOYO_HTTP_CACHE=state/http python3 -m collector.run
python3 -m collector.run --validate-only
python3 scripts/check-publication.py
```

采集器仅使用标准库。它核对米游社发布账号、游戏内公告、官网 CMS、启动器和官方视频频道，按来源隔离故障，保留原文、内容哈希、历史修订和最后一次核实时间。无法确定时刻的公测日期只显示到日。维护预计完成时间、启动器资源版本和公告展示期分别保留各自含义。

图片更新任务使用 Python 3.12、Pillow 和 Material Color Utilities。任务从整张官方海报提取 Monet 主题，在发布前确定背景、文字和链接的颜色。运行 `python3 -m pip install -r requirements-art.txt` 后，依次运行 `python3 scripts/artwork.py`、`python3 scripts/event-artwork.py` 和 `python3 -m collector.calendar_ocr`。游戏图与事件图均保留原始来源。日程长图使用两次识别提取一致的日期片段，未能与明确事件建立对应关系的片段保留在 `calendar-images.json` 的待核实清单中。Linux 使用 Tesseract 的中文简体和英语识别模型，macOS 支持可选的 PyObjC Vision 框架。生产网页无需 AI 密钥。

## GitHub 部署

`collect.yml` 在 `main` 更新时、北京时间每小时的 00、15、30、45 分及维护者手动触发时运行。定时任务按来源上次核实时间选取到期来源，P0/P1、P2、P3 的常规目标分别为 15、30、60 分钟。失败来源按持久化退避规则恢复。GitHub 可能延迟调度。工作流串行恢复 `hoyo-snapshots-v1` 数据分支，采集、验证，并上传整站 Pages 产物。另外留存最近三个批次的只读地址，让 CDN 切换期间读取不同缓存节点的访客能取回同一批数据。它使用分支标识和带比较条件的更新来防止竞争覆盖，在分支内保存最新状态和记录级历史；不依赖临时运行器或缓存作为唯一存储。手动重复请求在全部来源检查成功后的五分钟窗口内复用最近一次结果。

从网页底部进入 Actions 可以查看队列、日志和耗时。拥有仓库权限的维护者可使用 **Run workflow** 发起采集。若全部来源失效或数据结构校验失败，工作流保留线上已发布版本。部分来源异常时，正常来源仍可更新，异常记录保留上次成功时间；访客可从“数据来源与状态”查看结果。GitHub Pages 的运行配置使用 Actions 发布源。

在新的独立检出目录中，`python3 scripts/publish-github.py --owner <GitHub登录名>` 可用已授权的 GitHub CLI 创建公开仓库、独立 Projects 看板和关联任务，配置 Pages 并触发采集。需要 Git、已登录同一账号的 `gh` 以及仓库、工作流和 Projects 写权限。命名冲突时另取名称。断点信息记录于本仓库 `.git/hoyo-publication.json`。

## 测试与实现说明

```sh
python3 -m pip install -r requirements-art.txt
python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.mjs
pnpm install --frozen-lockfile
pnpm exec playwright install --only-shell chromium webkit
pnpm render:pages
pnpm test:browser
```

浏览器测试把网站放在仓库子路径下访问，覆盖十个详情直达链接、刷新、全站日程、来源弹窗和四种视口宽度。桌面和手机视觉基线使用隔离数据与固定图片。实际截图存于 `test-results/`，线上测试运行结束后可从 Actions 下载。

- [官方来源、请求参数与限制](docs/sources.md) · [新游戏开服接入](docs/sources.md#接入下一款开服游戏)
- [接口、状态与数据精度](docs/api.md) · [十款游戏截止时间核验](docs/deadline-audit.md)
- [设计系统、整图取色与版式核验](docs/design.md)
- [Apple 中美站公开源码采集范围](docs/apple-source.md) · [交互与动效实测](docs/apple-motion.md)
- [GitHub Pages 自定义工作流](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)
- [GitHub 定时与手动触发事件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
