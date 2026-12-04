# T3 脚本入库 · Issue / PR 文案（2026-12-04 已失效，仅作模板）

> 用途：把"T3 五受试脚本入库"做成一次真实的 GitHub 协作演示（Issue → 分支 → PR → 评审 → 合并），同时完成仓库收口。
> 状态：**2026-12-04 已失效，不可直接执行。** T3 脚本/证据已在 `origin/main`；原“用 T3 做 PR”会得到空差异。本文仅保留为 Issue/PR 写作模板；Y4 需另找**尚未入库**的小改动（不能再用 T3 或本次状态回填）。
> 建议操作人：阎浩文（发 Issue / 发 PR）；评审人：蓝喜阳（口径）、王释贤（工程）。

---

## 一、Issue 文案

**标题**

```
[T3] 将 OpenBMI 五受试基线脚本入库，并归档结果证据
```

**正文**

```markdown
## 背景

老师反馈"数据太少、泛化证据不足"。我们已用 OpenBMI（Lee2019 MI）把外部效度验证从 3 个受试扩到 5 个受试，
但脚本目前放在 `.deepworks/tmp/`（该目录被 git 忽略），换一台电脑就会丢，别人也无法复跑。

## 目标

把 T3 的脚本、环境说明和结果证据正式纳入仓库，做到"任何人按 README 都能复跑"。

## 交付内容

- `bci-decoder/scripts/t3/t3_openbmi_baseline.py`：跨会话基线（session1 训 20/类 → session2 测）
- `bci-decoder/scripts/t3/t3_within_session_diag.py`：会话内诊断（前 25/类 训 → 后 25/类 测）
- `bci-decoder/scripts/t3/requirements.txt`：独立环境依赖（mne 等）
- `docs/evidence/T3_openbmi_20261203/`：README + 4 份原始 log/csv

## 验收标准

- [ ] 按 README 在干净环境能跑出 5 个受试的结果
- [ ] CSV 数字与 README 表格一致
- [ ] 数据路径可用 `OPENBMI_DIR` 覆盖，不硬编码某台电脑的绝对路径
- [ ] 不提交任何数据文件、模型文件、`.deepworks/` 目录
- [ ] 原有 `pytest` 仍然全绿
- [ ] 不改动在线链路、消息契约、游戏端代码

## 不做什么

- 不改 2.0s / 0.5s 口径
- 不改 8 通道顺序
- 不调整任何已有模型或阈值
- 不对外报告准确率（本 PR 只归档内部 Kappa 证据）

## 关联

- 证据：`docs/evidence/T3_openbmi_20261203/README.md`
- 数据清单：`outputs/T3-C_数据清单一页纸_v0_20261124.md`
```

---

## 二、分支与提交信息

**分支名**

```
chore/t3-openbmi-scripts
```

**提交信息（推荐）**

```
chore(t3): 入库 OpenBMI 五受试基线脚本与证据
```

**提交信息（备选，中文短句风格）**

```
T3: 入库五受试脚本与证据，补环境说明
```

**只提交这 8 个文件**

```
bci-decoder/scripts/t3/t3_openbmi_baseline.py
bci-decoder/scripts/t3/t3_within_session_diag.py
bci-decoder/scripts/t3/requirements.txt
docs/evidence/T3_openbmi_20261203/README.md
docs/evidence/T3_openbmi_20261203/cross_session_baseline.log
docs/evidence/T3_openbmi_20261203/cross_session_baseline.csv
docs/evidence/T3_openbmi_20261203/within_session_diag.log
docs/evidence/T3_openbmi_20261203/within_session_diag.csv
```

**不要提交**

```
.deepworks/            # 数据、venv、临时脚本，全部不入库
bci-decoder/artifacts/ # 模型与产物
bci-decoder/game/pong.py  # 已拍板不入库
*.mat / *.npy / *.joblib
```

---

## 三、PR 文案

**标题**

```
chore(t3): 入库 OpenBMI 五受试基线脚本与证据
```

**正文**

```markdown
## 这个 PR 做了什么

把 T3 的外部效度验证从"本地临时脚本"变成"仓库里可复跑的证据"。

- 新增 `bci-decoder/scripts/t3/`：跨会话基线 + 会话内诊断 + 依赖清单
- 新增 `docs/evidence/T3_openbmi_20261203/`：README、原始日志、结果 CSV
- 数据路径改为 `OPENBMI_DIR` 可配置，默认指向仓库内 `.deepworks/`（该目录不入库）

## 为什么现在做

1. 老师反馈"数据太少"，我们需要能拿得出手、能被复跑的五受试证据；
2. 脚本原来在 `.deepworks/tmp/`，被 git 忽略，换机器即丢失；
3. 顺便补一次真实的 Issue → PR → 评审 → 合并流程，作为课程要求的协作演示。

## 关键数字（内部工程证据，不对外报准确率）

| 受试 | 跨会话 Kappa（窗/投票） | 会话内 Kappa（窗/投票） |
|---|---|---|
| S01 | +0.280 / +0.300 | +0.373 / +0.400 |
| S02 | 0.000 / 0.000 | +0.533 / +0.480 |
| S03 | +0.367 / +0.360 | +0.160 / +0.160 |
| S04 | +0.140 / +0.200 | −0.200 / −0.280 |
| S05 | +0.373 / +0.360 | +0.507 / +0.520 |

- 跨会话均值 +0.232 / +0.244，**3/5 受试 trial 级过 0.30 内部线**；
- 结论表述必须是"3/5 过线、均值受 S02 单类崩溃与 S04 未检出稳定侧化拖累"，**不得写成"五受试平均达标"**。

## 怎么验证

```powershell
# 1) 独立环境（bci-decoder/.venv 不含 mne）
python -m venv .venv_t3
.venv_t3\Scripts\python.exe -m pip install -r scripts\t3\requirements.txt

# 2) 下载 OpenBMI 数据并设置 OPENBMI_DIR，或在仓库内放 .deepworks/mne_data/...

# 3) 跑基线（约 5–8 分钟）
.venv_t3\Scripts\python.exe scripts\t3\t3_openbmi_baseline.py 1 2 3 4 5 --csv out.csv

# 4) 跑会话内诊断
.venv_t3\Scripts\python.exe scripts\t3\t3_within_session_diag.py 1 2 3 4 5 --csv within.csv
```

预期：终端输出 5 行受试结果 + 均值；CSV 与 README 表格一致。

## 风险与回滚

- 只新增脚本与文档，**不改任何运行时代码**，风险低；
- 回滚方式：revert 本 PR 即可，不影响解码端与游戏端。

## Checklist

- [ ] 未提交数据 / 模型 / `.deepworks/`
- [ ] 未改动 8 通道顺序、2.0s / 0.5s 口径、消息契约
- [ ] README 含环境、命令、结论与红线
- [ ] `pytest` 仍全绿
- [ ] 数字与证据文件一致
```

---

## 四、给评审人的三条检查

| 检查项 | 怎么查 | 不通过的表现 |
|---|---|---|
| 红线：不报准确率 | 搜 PR 与 README 里有没有 "accuracy/准确率" 作为结论 | 出现"准确率 80%"之类的表述 |
| 红线：契约未动 | `git diff --stat` 只看 `scripts/t3` 与 `docs/evidence` | 出现 `decoder/`、`game/`、`contracts/` 改动 |
| 证据可复跑 | 按 README 跑一次，或至少核对 CSV 与表格 | 命令跑不通、数字对不上 |

---

## 五、执行命令（复制前先确认分支干净）

```powershell
# 0) 看一眼当前状态，确认没有把不该提交的东西带进来
git status --short

# 1) 开分支
git switch -c chore/t3-openbmi-scripts

# 2) 只加这 8 个文件
git add bci-decoder/scripts/t3 docs/evidence/T3_openbmi_20261203

# 3) 提交
git commit -m "chore(t3): 入库 OpenBMI 五受试基线脚本与证据"

# 4) 推送
git push -u origin chore/t3-openbmi-scripts
```

如果装了 GitHub CLI：

```powershell
gh pr create --title "chore(t3): 入库 OpenBMI 五受试基线脚本与证据" --body-file pr_body.md
```

没装 `gh`：推送后打开仓库页面，GitHub 会提示 "Compare & pull request"，把上面的 PR 正文粘进去即可。

---

## 六、汇报时怎么用这次 PR（30 秒话术）

> "我们的代码不是打包发网盘，而是走标准协作流程：先在 Issue 里写清问题和验收标准，再开分支改，提 PR 请队友评审，最后合并。这个 PR 就是把 T3 的五受试脚本从临时目录搬进仓库，让任何人按 README 都能复跑。"

---

*文案生成：DeepWorks 2026-12-03。执行前请确认 `git status` 中没有数据文件或 `.deepworks/`。*
