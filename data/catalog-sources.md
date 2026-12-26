# 赛道资料来源

2026 年 12 月 10 日核对腾讯《QQ 飞车手游》赛道图鉴。其页面按数据数组倒序展示，首张为三星「荒墟日月」（ID 209）。`maps.json` 按官网顺序收录了当时全部 140 张地图的名称、星级与配图。`static/tracks` 下的 WebP 文件按官方 ID 命名。荒墟日月使用官方横幅，其余使用官方列表配图。[腾讯赛道图鉴](https://speedm.qq.com/web201712/map_list.shtml) · [图鉴数据](https://speedm.qq.com/zlkdatasys/data/map_list/list.json) · [荒墟日月详情](https://speedm.qq.com/zlkdatasys/data/maps/209.html)

## 战报赛车

战报从对应大局的实际赛道中选取一张配图，总战报从整场比赛的赛道中选取。赛车取自腾讯《QQ 飞车手游》官方网站的透明展示图，保留车身图层并以无损 WebP 存放在 `static/report-cars`。导出时在本地合成，无需访问外部网站。赛车仅作装饰。

| 车型 | 官方专题 | 原图 |
| --- | --- | --- |
| 恒星 | [萌宠来袭](https://speedm.qq.com/cp/a20180415aprilbb/) | [p5_car2.png](https://game.gtimg.cn/images/speedm/cp/a20180415aprilbb/p5_car2.png) |
| SPEED86 | [萌宠来袭](https://speedm.qq.com/cp/a20180415aprilbb/) | [p5_car1.png](https://game.gtimg.cn/images/speedm/cp/a20180415aprilbb/p5_car1.png) |
| 极光 | [周年七星赛道来袭](https://speedm.qq.com/cp/a20190111newtrack/) | [car.png](https://game.gtimg.cn/images/speedm/cp/a20190111newtrack/car.png) |
| 双生战神 | [飞跃神州](https://speedm.qq.com/cp/a20190927newtrack/) | [s3_car1.png](https://game.gtimg.cn/images/speedm/cp/a20190927newtrack/s3_car1.png) |
| 圣金狮王 | [飞跃神州](https://speedm.qq.com/cp/a20190927newtrack/) | [s3_car2.png](https://game.gtimg.cn/images/speedm/cp/a20190927newtrack/s3_car2.png) |

## 上线日期

`release_date` 记录赛道在国服手游首次推出的日期。140 张初始地图均有日期。名单中的 129 张按官网赛道名匹配社区 Wiki 对应条目的「上线日期」字段。例如「极地冰镇」为 2018-01-18，「洛杉矶」为 2018-03-23。旧图焕新保留首次推出日期，例如「中国城」于 2017-12-27 上线，2025-07-24 推出焕新版。[社区赛道图鉴](https://wiki.biligame.com/qqspeed/赛道图鉴) · [极地冰镇](https://wiki.biligame.com/qqspeed/极地冰镇) · [洛杉矶](https://wiki.biligame.com/qqspeed/洛杉矶) · [中国城](https://wiki.biligame.com/qqspeed/中国城) · [焕新公告](https://bbs.4399.cn/thread-view-tid-49874909)

其余 11 张地图根据新赛道公告中注明的开放日补录。

| 国服上线日期 | 赛道 | 来源 |
| --- | --- | --- |
| 2026-11-19 | 荒墟日月 | [赛道上线预告](https://www.douyin.com/video/7707228003255815451) |
| 2026-09-17 | 八闽山海 | [福建联动赛道公告](https://news.17173.com/content/09122026/151743484.shtml) |
| 2026-07-23 | 天工水城 | [7 月 23 日更新公告](https://a.4399.cn/gl/53601601_109971.html) |
| 2026-05-28 | 猫梦浮屋 | [5 月 28 日更新公告](https://game.xiaomi.com/viewpoint/1449159261_1779922005691_100) |
| 2026-02-10 | 兰舟听雪、踏雪寻春 | [双赛道上线公告](https://www.taptap.cn/moment/767440605612607195) |
| 2025-11-20 | 序列中枢、心渊 | [11 月 20 日更新公告](https://news.17173.com/content/11202025/164453142.shtml) |
| 2025-09-25 | 云涌天门、夜游潇湘 | [湖南联动赛道公告](https://www.taptap.cn/moment/719245332365444476) |
| 2025-07-24 | 浪漫海滨 | [7 月 24 日更新公告](https://bbs.4399.cn/thread-view-tid-49874909) |

站内先按星级从低到高排列，同星级按上线日期从早到晚排列。同星同日上线的官方赛道沿用官网图鉴从旧到新的相对顺序。自定义地图若暂缺日期，排在同星级末尾并按名称字典序排列，待管理员补录日期后重新排序。

## 初始标签

官网图鉴仅提供星级分类。初始标签参考了下列可核验的图池资料，管理员可以在站内根据车队约定和赛季变化进行调整。

- 怀旧名单取自场景地图资料，并与社区 Wiki 各赛道的「赛道分类」交叉核对，共 20 张。[场景地图资料](https://m.wxnum.cn/qqfeicheshouyou-wx-4.html) · [社区赛道图鉴](https://wiki.biligame.com/qqspeed/赛道图鉴)
- 水图按具有航海驾驶机制的赛道处理。雷霆军港和幻海遗迹使用水图标签。利维坦激流和冰原前哨同时属于怀旧赛道，初始名单标为怀旧。管理员可按需要同时勾选水图和怀旧。车队作业随机抽取会排除含任一标签的赛道。[雷霆军港](https://wiki.biligame.com/qqspeed/雷霆军港) · [幻海遗迹](https://wiki.biligame.com/qqspeed/幻海遗迹) · [利维坦激流](https://wiki.biligame.com/qqspeed/利维坦激流) · [冰原前哨](https://wiki.biligame.com/qqspeed/冰原前哨)
- 联赛标签收录 2026 秋季赛两份官方赛事记录明确列出的 10 张赛道。巅峰赛名单预留给车队按赛季录入。[秋季赛官方抽签](https://www.sina.cn/news/detail/5352957885552225.html) · [秋季赛官方战报](https://www.sina.cn/news/detail/5346742905867391.html)

游戏名称、赛道名称及原始美术素材归相应权利方所有。
