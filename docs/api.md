# 静态数据接口 v1

网站从项目站点根目录下的 `data/v1/` 获取公开 JSON。下面每个路径都相对于该目录，适用于 GitHub Pages 的仓库子路径。首页读取一个总览，详情页读取一个游戏的聚合文件。所有文件均可直接由 HTTP 客户端访问。

| 逻辑接口（GET） | 静态文件 | 主要字段 |
| --- | --- | --- |
| /api/v1/overview | overview.json | games、featured、starting、ending、health |
| /api/v1/games | games.json | games |
| /api/v1/games/{id} | games/{id}/index.json | game、events、announcements、sources、resourceObservations |
| /api/v1/games/{id}/banners | games/{id}/banners.json | events |
| /api/v1/games/{id}/events | games/{id}/events.json | events |
| /api/v1/games/{id}/schedule | games/{id}/schedule.json | events |
| /api/v1/games/{id}/cycles | games/{id}/cycles.json | events |
| /api/v1/games/{id}/announcements | games/{id}/announcements.json | announcements |
| /api/v1/events | events.json | events |
| /api/v1/status | status.json | overall、lastAttemptAt、lastVerifiedAt、lastChangedAt、staleAfterHours、sources、games |

逻辑刷新操作通过有仓库权限的用户触发 GitHub Actions 的 `workflow_dispatch` 执行。访客可以重新获取已发布的 JSON。对静态路径提交 POST 不会触发新的采集任务。跨游戏事件的游戏、类型、状态、优先级和时间范围均在客户端筛选。

## 快照与健康状态

每个文件含整数 `schemaVersion=1`、字符串 `snapshotId`、带时区的 `generatedAt` 和可空的 `lastVerifiedAt`。一次发布内所有文件的快照编号相同。消费者组合多个端点时比较编号，出现差异时重新获取整组数据。1.x 允许增加可选字段，破坏性变更应使用新的版本目录。不存在的文件由静态主机返回 HTTP 404。网络失败、非法 JSON、不同快照须保留上次有效视图并提示状态。

`generatedAt` 是生成快照的时间。`lastAttemptAt` 是最近的采集尝试。`lastChangedAt` 记录最近一次进入发布范围的上游证据发生增删或内容变更的时间，重复核实相同证据不会推进该字段。`lastVerifiedAt` 是相应范围最近一次成功核实来源的时间。离线重解析只更新生成时间。状态值为 `ok`、`partial`、`error`、`unconfigured`。判定依据是注册来源的最新一次检查，单项成功不代表整款游戏所有字段齐全。

`sources[]` 提供 sourceId、gameId、sourceTier、url、checkedAt、lastSuccessAt、ok、count、lastGoodCount、consecutiveFailures、error、parserVersion、refreshIntervalMinutes。来源成功但返回空清单或条目数相对前次异常骤降时保留上次有效证据，并标明原因。上游公告移出索引时保留最后看到的时间。读取时须将浏览器时间与快照核实时间比较；发布停止后，旧 JSON 的状态字段不会自行改变。默认时效阈值为三小时。

直播入口检查成功且当前无需发码时，`allowEmpty=true`，`emptyReason` 说明空闲、待开放或结束原因。此时 `count=0`，更新 `lastSuccessAt` 并重置失败次数，保留最近一次非空的 `lastGoodCount` 和各条记录的 `lastVerifiedAt`。官宣开播并明确提供直播入口或兑换码，或有尚未到期的前瞻码时，若未发现对应入口会报告异常。已下架的房间若有先前核实的码和本轮同篇官方公告再次确认的未来失效时间，仍可展示至截止，保留原发码记录的核实时间。

独立条目部分失败时，来源 `ok=false`，可选字段 `partial=true`，`count` 仅计本轮通过校验的条目。错误、限流和退避仍生效，最近一次完整成功的时间和数量不变。通过校验的条目可独立更新，其他历史条目保留原始时间并按来源健康与时效判定过期。

上游仅调整编辑时间且其他内容与证据不变时，保留原有修订记录和内容变更时间。

前瞻预告按游戏、区服、版本和场次合并。有官方回顾、结束声明或已核实的直播结束状态时可返回 `endedByRule=true` 和 `endConditionSourceUrl`，未经公布的结束时刻仍为空。节目本体、速览及回顾保留公告和可独立核实的版本上线等节点。

## 游戏、公告和事件

游戏按注册顺序发布。id 为路由和外键，name 为游戏名，navOrder 从 1 开始。lifecycle 表示已核实的运营阶段。currentVersion、currentVersionName、versionSourceUrl 可为空。currentVersionStale 表示只能提供最后核实过的版本。supportedTypes 是已提取的类型，sourceIds 对应健康记录。正式渠道资源版本和预下载资源版本在 resourceObservations 中单列。

公告含稳定 id、gameId、title、description、eventType、sourceUrl、sourceId、adapterId、sourceTier、publishedAt、lastVerifiedAt、updatedAt、firstDiscoveredAt、assets、revisionHistory。publishedAt 缺失时用 null，不从公告展示窗口补齐。description 和 sourceText 均为纯文本，渲染时必须转义。assets 是含 url 和 alt 的数组。

各游戏的官方公告共用一套转载识别规则。合并须来自不同渠道，且游戏、区服、时区相同。双方有精确刊发时间时允许相差至多 24 小时，只有日期可比时按北京时间同日核对。比对采用完整标题和正文，结合版本、活动日期与时刻、渠道增删的段落和重复页尾识别同一期公告。标题有编辑差异时，还会核对栏目标题、活动名称或原文中的活动链接。缺刊发时间的来源须有期次线索。每组内各原文须两两吻合。合并记录沿用最早已知刊发的原文链接和组内最早的九周展示期限，其他原文见可选的 `additionalSources[]`，内含 id、adapterId、sourceId、sourceUrl、publishedAt、lastVerifiedAt、isStale。

| 事件字段 | 类型与含义 |
| --- | --- |
| eventId / gameId / eventType | 稳定字符串。事件包括 banner、activity、reward、code、web、version、maintenance、preload、livestream、cycle、shop、claim、test、launch、development |
| title / description / sourceText | 官方标题或命名、文本摘要、关键原文依据；派生的维护和领取节点会在名称中说明含义 |
| version / versionName | 可为空的字符串，只从版本公告或事件归属中提取 |
| startVersion / endVersion | 可选。原文明确给出的起止版本，含首尾两个版本。此时 version 记录起始版本 |
| endCondition / endedByRule | 结束条件原文及其是否已满足。已核实进入后续版本时，endConditionSourceUrl 给出依据 |
| versionPeriodUpcoming / versionPeriodActive | 可选。经同一游戏、同一区服的版本证据确认尚未进入窗口或已在窗口内 |
| server / timezone | 服务范围与时区。国服时间按 Asia/Shanghai 解释；没有明确时间的海外演示不生成国服日程 |
| startTime / endTime | 明确时刻的 ISO 8601 字符串（带偏移）或 null |
| startDate / endDate | 日期精度的 YYYY-MM-DD 或 null。与同侧时刻互斥 |
| startTimePrecision / endTimePrecision | hour、minute、second、day、range、relative、unknown。明确的整点、时分与时分秒分别保留相应原文精度；仅有日期时按日展示 |
| startTimeConfidence / endTimeConfidence | official、official_rule、estimated、unverified、unknown。核心采集器不自动编造历史周期预估 |
| timeRange / originalTimeText / estimationBasis | 可为空的原文范围、时间证据和推算依据 |
| startCondition / startConditionMet | 可选。按版本更新开放的卡池由同一游戏、区服和版本的开服证据确认。startConditionServer 和 startConditionSourceUrl 保存该区服及其依据。开始时刻沿用官方公布的精度。 |
| priority | 整数 0–3，数字越小越重要 |
| status | upcoming、active、ended、unknown、conflict、cancelled、awaiting_confirmation |
| sourceUrl / sourceId / adapterId | 原始官方链接、上游条目标识、来源适配器 |
| additionalSources / revisionHistory / relatedEvents | 其他证据、修订记录与关联事件标识数组 |
| publishedAt / updatedAt / firstDiscoveredAt / lastVerifiedAt | 公布时间可空，其余为带时区的核实和修改时间 |
| assets / upCharacters / upEquipment | 官方素材对象数组，以及有明确说明的角色、武器或装备名数组 |
| code / codes / reward | 可空兑换码、同条公告中的代码列表、可核实的奖励原文 |
| parserVersion / isEstimated / isStale / reviewRequired | 解析器版本、预估标记、核实过期与待复核标记 |
| expectedEndTime / endIsExpected | 原定维护结束时间，以及当前 `endTime` 是否为预计值 |
| actualOpenConfirmed / actualOpenSourceUrl | 官方是否已确认开服及对应的官方原文 |
| openingNoticeUntil | 详情页开服通知的撤下时间，Unix 毫秒。到达北京时间下一次 04:00 时撤下，历史状态保留 |

事件仅公布季度或季节时保留原文。仅公布日期时当天具体时刻未知。采集器不会把公告上架、下架时间或文章发布时间当作活动起止。同日不同池按池名、物品和版本区分；同名复刻需要额外的版本或时间证据。多源时间冲突保留两边依据并退出重点展示。特殊维护按明确公布的开始和预计耗时生成预计维护结束，计时到点仍等待官方复核。

同一游戏、区服、版本的维护预告和更新说明公布了相同的开始与预计结束时刻时，合并为一条维护记录。官方确认版本开放后，对应的上线和维护记录均为 `ended`，并保留开服依据。若官方未给出实际时刻，维护的 `endTime` 留空，原预计时刻仅保留在 `expectedEndTime` 中。

## 本地验证与恢复

在仓库根目录运行：

```sh
python3 -m unittest discover -s tests
python3 -m collector.run
python3 -m collector.run --validate-only
python3 -m collector.run --reparse
```

默认状态保存在 `state/records.json.gz`。它包含原始正文、来源字段、正文哈希、解析结果、最近四次被替换的完整原文、最近二十条变更摘要和最后核实时间。内容哈希未变化时复用结构化解析结果；升级解析器后可用 `--reparse` 重算现有证据，原始核实时间予以保留。正常退出索引超过 180 天且已无未来节点的旧材料可自动清理。读取损坏的状态会终止，避免覆盖最后有效快照。可以通过 `--state-dir`、`--output`、`--registry` 指定恢复或离线测试路径。已配置 HTTP 验证缓存的来源使用 ETag 或 Last-Modified；没有验证器的公共清单需重新获取。

每次发布先在临时目录构造整套 JSON 并校验游戏顺序、端点完整性、快照编号、事件唯一性和时间精度。正式发布使用 Actions 的并发限制及完整 Pages 产物。原始状态由数据分支持久化，网站只公开标准化数据文件。

## 调度与退避

定时工作流在北京时间每天 00:00、02:00、04:00 至 22:00 的偶数整点检查到期来源，并使用 `python3 -m collector.run --adaptive`。所有已接入来源的常规采集间隔统一为 120 分钟；临近官方事件的加速规则暂时停用。GitHub Actions 的排队延迟会影响实际时间；时间段判断保留原有的最多两分钟容差。

异常来源继续以原退避基数（P0/P1：15 分钟，P2：30 分钟，P3 和未分级：60 分钟）按连续失败次数加倍，并按游戏、来源和失败次数增加稳定的 0–89 秒抖动，最多退避 6 小时。成功获取并验证后重置失败次数。HTTP 429 或 503 的有效 Retry-After 优先于常规时间表，该主机的其他来源也遵守；没有有效 Retry-After 的 429 使用退避期。请求日期和秒数形式均可识别。默认或 `--manual` 可立即重试普通来源故障，仍遵守上游限流。

已跳过来源继续保留先前的检查时间、核实时间、错误状态和原始材料。直播间检查依赖同一轮成功读取并通过校验的认证官号材料。所有来源都未到轮询时间时，采集器不发出上游请求、不覆盖现有快照；GitHub 工作流步骤输出 `collected=false`。恢复到没有公开快照的目录时，可从已有状态重新组装文件。

## 覆盖范围

规则可解析已匹配模板的祈愿/跃迁/调频、活动、独立领取和商店截止、维护、预下载、直播码、测试和公测、版本正文中的周期玩法与明确更正。玩法发生变更后使用对应版本和新公告公布的轮次或规则。没有可验证依据时，保留公告及素材，展示待公布或待核实状态。同名但无法唯一关联的另发修订公告保留为独立证据。不同版本的全量图表、任意自由文本、历史穷举和所有未来模板都不能保证自动提取。有效兑换码、UP 名单、周期和当前版本只在有对应证据时提供。

## CDN 发布切换

稳定接口位于 `data/v1/`。Actions 同时保留最近三个快照编号对应的 `data/releases/{snapshotId}/`，包含跨游戏事件、来源状态和十款游戏的详情。在 CDN 传播新版本期间，如稳定地址返回的批次不同，浏览器优先按已加载概览的快照编号取回相符内容；获取失败时保留上一份完整页面。

## 时间与配图证据

解析器升级会重新检查留存的官方正文，即使旧公告已经退出最新来源列表。重算沿用上次真实核实的时间。活动在明确的截止时刻退出当前列表；截止已确认而开始尚待核对的事项可以出现在截止日程。仅限指定版本的事项可根据官方版本证据结束，具体时刻只有在原文给出时才写入。限时奖励结束后的常驻玩法保留为另一层说明。

`games/{id}/banners.json` 同时提供在期卡池、已公布的卡池预告及仍有依据但开放时间待核实的阵容。使用 `status` 和官方起止条件区分在期与预告。`availableCharacters` 表示官方公布的可获取角色，概率提升角色另列于 `upCharacters`。`startAfterDate` 表示官方公布的日期下界。`events.json` 和 `cycles.json` 提供已确认在期或即将开始的记录，活动分片还包含独立的领取和商店截止节点。

登录赠礼按独立的 `reward` 事件处理。原文仅给出版本区间时，起止精度均为 `relative`，时间和日期字段均为 `null`。同服的当前版本低于起始版本时显示预告（`upcoming`）。确认开服并处于区间内时显示可领取（`active`），确认进入更高版本后结束（`ended`）。预下载、预定上线日期和预计维护结束时间均不触发领取。原文给出确切领取截止时间时沿用该时间。

公告和关联事件通常共用九周展示期（`displayUntil`，Unix 毫秒），从官方发布日期或缺失时的首次采集时间算起。再次采集不会延长期限。对有明确起止版本的官方赠礼，若来源正常且近期核实的同服版本仍支持预告或领取，赠礼事件省略 `displayUntil`。原公告仍按期退出，原文的 `lastVerifiedAt` 保留实际核实时间。仅凭经过天数不会清理尚无版本结束证据的赠礼原文。

`editorialAssets` 保存官方来源地址、原始图片、确认依据及原文标题。多个子活动共享一篇公告时，只接受与当前子标题有明确对应的图。`assets/events.json` 用 `eventIds` 标出每张图对应的事件，用 `preferredFor` 标出适合当前版式的已确认图片。`assets/games.json` 的 `gallerySrc` 专用于游戏级主图。

同一公告的转载共用各自已核实的配图依据，合并公告的 `assets` 按图片地址去重，并保留每张图的原文链接。同一活动的多份来源可以补齐日期、参与条件和奖励，后一类字段仅在已有依据相符时补入。版本上线可以采用同游戏、同区服且版本号与版本名均吻合的官方版本 PV 或主视觉封面。直接公布该版本上线的整期前瞻也能提供备用封面。图片依据与日期依据分别记录。
