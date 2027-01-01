# ui-layer-analyzer

**纯像素 UI 遮挡层级分析器** —— 不依赖 UI 树 / DOM / accessibility tree，只看一张截图的像素，推断界面元素之间的上下层关系。

配套一个极简 three.js 层级引擎与三栏审阅页，人和 agent 都能直观对比「原图」与「抽取出的层级」。

## 核心问题

给定一张 App 截图，判断哪些元素浮在上层、哪些被压在下面。UI 树在多数场景拿不到（竞品、第三方 App、Canvas 自绘），所以只能靠像素。

上下层关系会在像素上留下三类可测证据：

| 证据 | 像素表现 | 结论 |
|---|---|---|
| **边界截断** | A 的某条边在 B 的范围内消失 | B 盖住 A |
| **阴影渐变** | B 外侧紧邻处最暗、向外单调变亮 | B 浮起 |
| **轮廓闭合 + 包含** | A 轮廓闭合且被 B 完整包含 | A 在 B 之上 |

## 快速开始

```bash
pip install opencv-python numpy

# 分析单张截图
python analyze_ui.py ui/tusky-01_timeline.png out-ui/tusky-01_timeline

# 打包单文件审阅页（双击即可打开，无需服务器）
node build-ui-review.js
```

输出：

- `elements.json` — 元素 + 层级 + 遮挡关系 + 被剔除的空白区域
- `overlay.png` — 标注图（灰虚线 = 被剔除的空白）
- `el-N.png` — 每个元素的抠图

## 空白剔除：空白不是元素

这是本仓库最重要的一处修正。早期版本把「由一条分隔线延伸出来的背景切片」也当成元素，导致层级全乱。

诊断脚本量化后得出：**单看任何单一指标都会误杀**。

| 只看 | 误杀什么 |
|---|---|
| 内容密度 / 平坦度 | 纯色按钮、输入框（密度天然只有 0.02） |
| 泛洪背景占比 | 真实列表行（列表项底色与页面底色相同，泛洪必然漏进去） |
| 容器判定 | 列表项分隔线被当成面板边 |

**真正的判别量是「闭合边数」**：空白切片只有 1 条边有边界，真实元素 ≥2 条边。

实测（keepassdx-4 列表页）：

```
空白切片  steps = 13/0/0/0      真实列表行  steps = 13/13/0/0
```

### 六条剔除规则

| 规则 | 条件 |
|---|---|
| R1 细长条 | 长宽比 > 40，或短边 < 16 且比 > 12 |
| R2 假容器 | 容器边界线亮度阶跃 < 18 → 那是分隔线而非面板边 |
| R3 背景切片 | 闭合边 < 2 且内容密度 < 0.5（豁免 fab / container） |
| R4 纯色平坦 | 块内标准差 < 8 且密度 < 0.03 且闭合边 < 3 |
| R5 泛洪背景 | 泛洪背景占比 > 85% 且闭合边 ≤ 1 |
| R6 背景板 | 占屏 > 35% 且密度 < 0.35 且闭合边 < 3 |

### 参考的公开做法

- [UIED](https://github.com/MulongXie/UIED) — `compo_filter` 丢弃极端长宽比；`is_block` 从四边向内扫 4 行，内侧空白则不算实心块
- [阿里 UI2Code 版面分析](https://blog.csdn.net/weixin_34071713/article/details/88567492) — 边缘泛洪求背景连通区域；拉普拉斯算子测平坦度
- [Screen Content Image Segmentation](https://arxiv.org/html/1607.02547) — 块内标准差 < ε₁ 判为纯背景块，四叉树递归细分
- [PixelWeb](https://arxiv.org/pdf/2504.16419) — 指出图层可见性必须结合 DOM，纯像素有固有上限

## 实测结果

14 张真实开源 App 截图（Tusky、KeePassDX）：

| 截图 | 元素 | 遮挡关系 | 剔除空白 |
|---|---|---|---|
| keepassdx-1 | 8 | 2 | 2 |
| keepassdx-2 | 38 | 1 | 2 |
| keepassdx-3 | 11 | 0 | 2 |
| keepassdx-4 | 19 | 3 | 15 |
| keepassdx-5 | 13 | 6 | 6 |
| keepassdx-6 | 18 | 0 | 2 |
| keepassdx-7 | 1 | 0 | 2 |
| keepassdx-8 | 4 | 0 | 0 |
| tusky-00_login | 13 | 12 | 3 |
| tusky-01_timeline | 15 | 11 | 2 |
| tusky-02_compose | 23 | 16 | 5 |
| tusky-03_profile | 26 | 18 | 4 |
| tusky-04_favourites | 17 | 12 | 2 |
| tusky-05_reply | 27 | 31 | 4 |
| **合计** | **233** | **112** | **51** |

空白剔除优化前元素总数 276 → 优化后 233。

已验证的关键结论：

- `keepassdx-1`：底部弹窗 `#0` 正确盖住 Continue 按钮 `#3`（依据：容器边界线 `y=932` 截断）
- `tusky-01_timeline`：FAB `#11` 判为顶层（依据：圆度 0.89 + 外环投影）
- `keepassdx-8`：四边闭合的弹窗卡片（626×949，占屏 52%）正确保留，未被 R6 误杀

## 目录结构

```
analyze_ui.py            主分析器：候选提取 + 空白剔除 + 遮挡求解
analyze.py               单图景深分析（Depth Anything V2 Small）
diag_blank.py            诊断：内容密度 / 平坦度 / 泛洪背景占比
diag_step.py             诊断：四边亮度阶跃 / 边缘覆盖率
analyze_ui.py.bak        空白剔除优化前的备份（便于对比）

engine.js / engine.html  DSL 层级引擎（scene.dsl → three.js 场景）
scene.dsl / layers.dsl   层级描述：缩进表示层级，带扩展名的词表示图片
three.html               极简 three.js 版本（约 68 行）
index.html               2D 堆叠 DSL 页面
layers.html              单图景深分层页面
ui-review.html           三栏审阅页
build-*.js               打包成单文件 HTML 的脚本

ui/                      输入截图（14 张开源 App 截图 + 诊断图）
out-ui/                  各截图的分析结果
工作记录/                 完整命令、报错与修正过程
```

## 层级 DSL

用最少的字符描述层级：

```
app
  topbar      topbar.png  x=0 y=0
  content
    card      card.png    x=24 y=120
    fab       fab.png     x=600 y=1400
  dialog      dialog.png  x=40 y=932
```

- 缩进 = 层级
- 带扩展名的词 = 图片
- `键=值` = 属性

## 已知局限

- 列表行底色与页面底色相同时，泛洪背景占比会虚高，只能靠闭合边数兜底
- 半透明 scrim（弹窗遮罩）未建模：遮罩下的元素对比度被压低，可能被判为空白
- 贴边容器依赖「长直线 + 双端圆角」，无圆角的直边面板会漏检
- 不做语义识别，只输出强证据关系

## 素材来源

截图取自开源项目：

- [Tusky](https://github.com/tuskyapp/Tusky) — GPL-3.0
- [KeePassDX](https://github.com/Kunzisoft/KeePassDX) — GPL-3.0

仅用于本工具的算法验证，未修改原图。
