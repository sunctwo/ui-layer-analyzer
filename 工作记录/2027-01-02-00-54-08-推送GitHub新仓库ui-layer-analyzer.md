# 通过 agent-auth-broker 推送至 GitHub 新仓库

时间：2027-01-02 00:54
仓库：https://github.com/sunctwo/ui-layer-analyzer

## 1. 身份与权限确认

```bash
curl -s https://068998.xyz/agent-auth-broker/api/agent/me \
  -H "Authorization: Bearer agnt_tHWdiAVKe2jmht4DB633jGvAw39IrMaNnVuf2OlTMog"
```

返回：

```json
{"data":{"id":"b72be61ca03f854ff50ba15f","isActive":true,"name":"apple",
"owner":{"email":"sunc@git.auth","name":"Admin"},"tokenPrefix":"agnt_tHWdiAV",
"_count":{"auditLogs":3308,"policies":1}},"success":true}
```

域名直连正常，未出现 TLS 重置，无需走 IP `8.129.84.129`。

## 2. 可用工具

```bash
curl -s https://068998.xyz/agent-auth-broker/api/broker/list-tools \
  -H "Authorization: Bearer agnt_tHWdiAVKe2jmht4DB633jGvAw39IrMaNnVuf2OlTMog"
```

共 23 个，全部为 `github` connector（凭据名 `sunc-git-auth`）：

`list_repos` `create_repo` `get_repo` `get_branch` `create_branch` `list_issues` `get_issue` `create_issue` `comment_issue` `list_prs` `create_pr` `get_file` `search_code` `put_file` `commit_files` `lfs_download` `lfs_upload` `list_releases` `create_release` `upload_release_asset` `update_release` `delete_release_asset` `delete_release`

现有仓库查询结果：`sunctwo/procedural-3d-models`（公开，程序化 3D 建模作品集）。

## 3. 创建仓库

```bash
curl -s https://068998.xyz/agent-auth-broker/api/broker/call \
  -H "Authorization: Bearer agnt_tHWdiAVKe2jmht4DB633jGvAw39IrMaNnVuf2OlTMog" \
  -H "Content-Type: application/json" \
  -d '{"connector":"github","action":"create_repo","params":{
    "name":"ui-layer-analyzer",
    "description":"纯像素 UI 遮挡层级分析器：不依赖 UI 树，从单张截图推断元素上下层关系（边界截断/阴影/悬浮件），含 three.js 层级引擎与审阅页",
    "private":false,"auto_init":false}}'
```

成功：`id 1520763478`，`visibility public`，`default_branch main`。

注意：`auto_init: false` 导致仓库创建后**没有任何分支**，后续 `commit_files` 会因此失败（见第 4 节）。

## 4. 写入接口参数试探（含报错）

### 4.1 commit_files 在空仓库上失败

```json
{"connector":"github","action":"commit_files","params":{
  "repo":"sunctwo/ui-layer-analyzer","branch":"main","message":"test",
  "files":[{"path":"README.md","content":"..."}]}}
```

报错：

```json
{"code":"GITHUB_ERROR","error":"读取目标分支引用失败：GitHub 拒绝了请求（可能无写权限或引用冲突）","success":false}
```

### 4.2 create_branch 孤立分支同样失败

```json
{"connector":"github","action":"create_branch","params":{
  "repo":"sunctwo/ui-layer-analyzer","branch":"main","orphan":true,
  "files":[{"path":"README.md","content":"..."}]}}
```

同一报错。说明 `create_branch` 也要求目标引用上下文存在。

### 4.3 put_file 成功（自动创建分支）

```json
{"connector":"github","action":"put_file","params":{
  "repo":"sunctwo/ui-layer-analyzer","path":"README.md",
  "content":"...","message":"docs: README"}}
```

返回 `commitSha 1567ee6b`，main 分支被自动创建。

**参数名坑**：字段是 `path`，不是 `file_path`。用 `file_path` 会报：

```json
{"code":"INVALID_PARAM","error":"path 参数非法：不允许路径穿越或编码绕过","success":false}
```

### 4.4 commit_files 确认可用

main 分支存在后，同一 payload 成功：

```json
{"data":{"baseCommitSha":"1567ee6b...","branch":"main",
"createdBranch":false,"fileCount":1,"files":[{
  "blobSha":"b6fc4c62...","encoding":"utf-8","mode":"100644",
  "operation":"upsert","path":"probe.txt","size":5}],"orphan":false},
"success":true}
```

确认支持：文本 `content` 直传；二进制 `encoding: "base64"`。

## 5. 推送脚本

`/workspace/img-hierarchy/push_github.py`

资产筛选策略：

| 类别 | 处理 | 原因 |
|---|---|---|
| 核心代码 16 个 | 推送 | 含优化前备份 `.bak` 便于对比 |
| 单文件 HTML 3 个 | 推送 | 可双击打开，无需服务器 |
| 早期 demo 5 个 | 推送至 `demos/` | 历史演进 |
| 输入截图 21 张 | 推送至 `ui/` | 验证素材 |
| `elements.json` + `overlay.png` 28 个 | 推送至 `out-ui/` | 关键结果 |
| `el-*.png` 305 张（20 MB） | **跳过** | 可由脚本重新生成，`.gitignore` 排除 |
| 工作记录 7 篇 | 推送至 `工作记录/` | 保留不可变记录 |
| `__pycache__` | 跳过 | 编译产物 |

分批策略：按 11 MB 阈值自动切批，重试 3 次。

## 6. 执行结果

```bash
cd /workspace/img-hierarchy
python3 push_github.py --dry    # 预览：82 个文件，编码后 29.5 MB
python3 push_github.py         # 推送
```

```
待推送 82 个文件，编码后 29.5 MB
  OK  feat: 纯像素 UI 遮挡层级分析器 + three.js 层级引擎 + 三栏审阅页 (1/3)   26 文件
  OK  feat: 纯像素 UI 遮挡层级分析器 + three.js 层级引擎 + 三栏审阅页 (2/3)   18 文件
  OK  feat: 纯像素 UI 遮挡层级分析器 + three.js 层级引擎 + 三栏审阅页 (3/3)   38 文件
完成
```

## 7. 清理探测文件

`put_file` 试探时留下的 `probe.txt` 需删除。

错误写法：

```json
{"files":[{"path":"probe.txt","delete":true}]}
```

```json
{"code":"INVALID_PARAM","error":"files[0].content 缺失（删除请使用 operation=delete）","success":false}
```

正确写法：

```json
{"connector":"github","action":"commit_files","params":{
  "repo":"sunctwo/ui-layer-analyzer","branch":"main",
  "message":"chore: 移除探测文件",
  "files":[{"path":"probe.txt","operation":"delete"}]}}
```

成功：`commitSha a6d61513`。

## 8. 核验

```bash
cd /tmp && git clone -q https://github.com/sunctwo/ui-layer-analyzer.git verify
cd verify && git ls-files | wc -l && du -sh .
```

```
82
46M	.
```

字节数核对：

| 文件 | 字节 |
|---|---|
| `analyze_ui.py` | 35373 |
| `README.md` | 6148 |
| `ui-review-standalone.html` | 6824667 |
| `out-ui/keepassdx-1/elements.json` | 2114 |

二进制 MD5 与本地一致：

```
OK   ui/tusky-01_timeline.png
OK   ui-review-standalone.html
OK   out-ui/keepassdx-4/overlay.png
```

中文路径 `工作记录/` 正常保留。

克隆后可直接运行：

```bash
python3 analyze_ui.py ui/keepassdx-1.png /tmp/vrun
# 元素 8 个，遮挡关系 2 条，剔除空白区域 2 个
```

与本地结果一致，说明代码与素材自洽。

## 9. 提交历史

| commit | 说明 |
|---|---|
| `1567ee6b` | docs: README（`put_file` 试探，顺带创建 main） |
| `52680cb0` | chore: probe（`commit_files` 试探） |
| `9c64a4b3` / 3 批 | feat: 分析器 + 引擎 + 审阅页（82 文件） |
| `a6d61513` | chore: 移除探测文件 |

## 10. 经验

- 空仓库（`auto_init: false`）必须先 `put_file` 建立分支，`commit_files` / `create_branch` 都会因"读取目标分支引用失败"报错
- `put_file` / `commit_files` 的路径字段是 `path`；`file_path` 会被判为路径穿越
- 删除文件用 `files[].operation = "delete"`，不是 `delete: true`
- 单次 `commit_files` payload 控制在 11 MB 内可稳定通过；总 29.5 MB 分 3 批耗时约 135 秒
