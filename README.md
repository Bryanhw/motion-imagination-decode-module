# 脑电运动想象在线解码模块（BCI-Decoder）

> 翔宇医疗校企合作项目 · 把脑电中的**运动想象意图**实时解码成**可被游戏直接调用的消息流**。
> 配套 Demo：**横版闯关 MI Pixel Run**（`bci-decoder/game/platformer/`；键盘 / JSONL / WS 三模式，已接入实时解码消息；早期弹球 pong 保留本地备稿，不入库）。

**当前状态（2026-12-30 更新）**：里程碑 ①–④ 均已交付/闭环——文档、可运行 MVP、公开数据集评测、M4 校准/稳定性/LSL mock/Docker 草稿证据链，以及 2026-12-14 最终汇报材料；2026-12-30 汇报后改进轮追加 **N1 信号质量 / N3 多脑区消融 / N2 校准质量门** 三项（结论见下）。
解码链路（`sources → buffer → pipeline → outputs`）**已跑通**；2026-12-30 复跑：`bci-decoder` **153/153 通过**（基线 66 + N1 26 + N3 37 + N2 24），游戏端 **75/75 通过**（`game\platformer\tests` + `game\tests`）。
**WebSocket 输出已端到端跑通**（2026-10-16 实测：解码器 `--outputs websocket` ← 客户端收到消息、字段契约一致；`websockets 17.2` 与 `pygame-ce 2.5.8` 已装入 `.venv`）。
**游戏端**：横版闯关 **MI Pixel Run v1.0**（`bci-decoder/game/platformer/`）为主打，已并入本仓库主线并**已接入实时 WS 解码器**；格子版（`game/runner.py`，备稿）保留；脑控弹球（pong）已拍板**不入库**（本地备选）。**A7 联调录屏已归档（10-22）、A8 判据达成（10-29，按规格书 §6.1 + v1.1.5 口径判 ✅，F4 判定通过）**。
**公开数据评测（内部证据）**：M3 BCI IV 2a（9 人/22 通道，trial 级 3 窗投票）Kappa CSP **0.466** / Riemann **0.481**；T3 OpenBMI（5 人/8 通道契约）trial 级 **3/5** 过内部线 0.30，窗口级均值 **0.232**、trial 级均值 **0.244**。**均为内部工程证据，不对外报告准确率。**
**M4 工程证据链**：个人校准 **0.191→0.364**（N=20/类，约 4 分钟）；B1 replay 长跑 **34.9 min**、compute p95 **3.7 ms**、0 error、RSS 54–73 MB；LSL 接口层 mock 自检通过；Docker 仅草稿评估、未实跑。
**仍未完成/待设备**：真机与真人实时采集（现有 XMuse 位点不覆盖 C3/C4/Cz；RA2 设备/授权未闭环）、在线 8 通道真人准确率、Docker 正式实跑、多脑区融合/深度学习同划分对照、轮椅实物接入。**公开数据评测与 replay 不构成在线真人准确率。**

**2026-12-30 改进轮结论（内部工程证据，不对外）**：N3 多脑区消融＝**证据不足**（顶叶/枕叶是否带来增益无法判定，**不得声称"多脑区融合有效"**）；N1 信号质量＝**只有代理指标、没有 SNR**（8–30 Hz 绝对功率在最终阶段是下降的；2a 原始数据被限幅在约 ±100 µV；在线 200 µV 口径与 2a 自带 246 个伪迹标记交集为 0）；N2 校准质量门＝**定值 2 项、留空 4 项 → 可拒不可放**（能判不合格，永不判合格；已知盲区：校准集内部自测抓不到跨会话塌缩）。阈值依据、取舍与出处见 [`docs/N1_N2_阈值定值拍板说明_20261230.md`](docs/N1_N2_阈值定值拍板说明_20261230.md)。

### 里程碑状态

| # | 日期 | 目标 | 状态 |
|---|---|---|---|
| ① | 10/13 · W7 | 立项与 MVP 规格（文档） | ✅ 文档已交付（`MVP规格说明书` v1.1、`项目章程`、`需求确认记录`） |
| ② | 10/27 · W9 | 可运行 MVP（F1–F5 + 延迟实测） | ✅ 解码链路 + WebSocket + platformer 已闭环；A7/A8 已归档，F4 判定通过 |
| ③ | 11/05–12/03 | 公开数据集评测（M3 BCI IV 2a / T3 OpenBMI） | ✅ 内部证据已落库；不对外报准确率 |
| ④ | 11/17–12/14 | 校准、稳定性、LSL mock、Docker 草稿 + 最终汇报 | ✅ 代码与证据链闭环；真机/正式 Docker 待设备与交付期 |

### 已完成任务与节点

| 日期 | 任务/节点 | 证据/说明 |
|---|---|---|
| 2026-10-13 | 里程碑 ①：立项与 MVP 规格文档交付 | `docs/MVP规格说明书.md`、`docs/项目章程.md`、需求确认记录 |
| 2026-10-16 | WebSocket 输出端到端跑通 | 解码器 → 客户端消息、字段契约一致 |
| 2026-10-21 | platformer 并入主线；校准流程骨架 | `bci-decoder/game/platformer/`、`docs/calibration_flow.md`、`bci-decoder/scripts/calibrate.py` |
| 2026-10-22 | A7 合成数据 WS 联调录屏归档 | `docs/evidence/W9_1027/` |
| 2026-10-29 | A8 三段视频，F4 判定通过 | 规格书 §6.1 判据 + v1.1.5 口径确认 |
| 2026-11-05 | M3 BCI IV 2a 公开数据评测 | 9 人/22 通道；CSP 0.466 / Riemann 0.481（trial 级 3 窗）；`docs/evidence/M3_20261105_itr/` |
| 2026-11-17 | M4 D1 个人校准证据链 | 0.191 → 0.364（N=20/类，约 4 分钟）；`docs/evidence/M4_calibration_20261117/` |
| 2026-11-19 | E1 brainda 交叉互证；D1→D2 交接 | 逐受试逐口径一致；`docs/evidence/M4_e1_brainda_20261119/`、`docs/D1_至D2_模型数据格式交接_20261117.md` |
| 2026-11-24 | B1 稳定性 / B3 LSL mock / B2 Docker 草稿 | 34.9 min、p95 3.7 ms、0 error；LSL 接口层闭环；Docker 未实跑 |
| 2026-12-03 | T3 OpenBMI 外部效度证据 | 5 人/8 通道契约；trial 级 3/5 过 0.30；`docs/evidence/T3_openbmi_20261203/` |
| 2026-12-13/14 | 最终汇报材料全套 | PPT v4 21 页 + PDF、口播稿 v5、FAQ v2、执行清单、目标差距 16 页、术语 6 页、准确率/延迟 10 页；第 17 页卡点已同步三卡版 |
| 2026-12-14 | 全量自检复跑 | `bci-decoder` 66/66；游戏端 75/75 |
| 2026-12-30 | N1 信号质量与伪迹量化 | 代理指标非 SNR；坏道 z 阈值定值 3.0 + 敏感性（z=2.5/3.0/3.5 标记数 36→9→4）；`docs/evidence/N1_signal_quality_20261230/` |
| 2026-12-30 | N3 多脑区通道子集消融 | 结论＝**证据不足**（6 个 bootstrap 区间全部跨零）；`docs/evidence/N3_multiregion_ablation_20261230/` |
| 2026-12-30 | N2 校准质量门（试玩门） | 定值 2 项、留空 4 项 → 可拒不可放；`GATE_VERSION 0.2.0`；`docs/evidence/N2_calibration_gate_20261230/` |
| 2026-12-30 | 阈值定值拍板说明（新人可读） | `docs/N1_N2_阈值定值拍板说明_20261230.md` |
| 2026-12-30 | 全量自检复跑 | `bci-decoder` 153/153；游戏端 75/75 |

> **横版闯关游戏正式版 v1.0（主打）**：键盘模拟 / JSONL 回放 / WebSocket 解码三个模式位于 [`bci-decoder/game/platformer/`](bci-decoder/game/platformer/README.md)，已并入主线并接入实时 WS 解码器；当前**没有真机 EEG 设备接入**（真机待设备/授权，mock/replay 只做工程自检）。脑控弹球（`game/pong.py`）与格子版备稿（`game/runner.py`）仍保留。

---

## 目录结构

| 路径 | 说明 |
|---|---|
| `bci-decoder/` | **业务代码**（在线解码模块；`game/` 为游戏端：主打 platformer + 备稿 runner + 弹球 pong） |
| `bci-decoder/game/platformer/` | **横版闯关游戏正式版 v1.0（主打）**（键盘模拟 / JSONL 回放 / WebSocket 解码） |
| `docs/` | **文档体系**（规格、PRD、技术设计、研究、证据） |
| `agent_docs/` · `AGENTS.md` · `MEMORY.md` | 给 AI 编码助手的协作层（长期规则 / 进度） |
| `docs/evidence/` | 里程碑证据归档（`W{n}_{日期}/`） |
| `.tools/` | 非交付物（格式转换脚本、PDF 等），**不是业务代码** |
| `bci-decoder/artifacts/` | 模型与输出产物（**不入库**） |

---

## 快速开始

> 命令在 **`bci-decoder/`** 目录下执行。Windows **PowerShell 5.1**：**不要用 `&&`**；
> 本机 Python 版本为 **3.14.7**，必须用虚拟环境解释器 `.venv\Scripts\python.exe`（全局 `python` 没装 pytest）。
> 完整命令清单见 [`docs/MVP规格说明书.md`](docs/MVP规格说明书.md) **附录 A**。

```powershell
# 1) 跑测试（2026-12-30 复跑：解码器 153/153；游戏端 75/75）
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m pytest -q game\platformer\tests game\tests

# 2) 终端 1：启动解码器 WebSocket 服务（mock 工程自检）
.venv\Scripts\python.exe -m bci_decoder.cli run --config configs/demo_game_ws.yaml

# 3) 终端 2：游戏端（bci-decoder/game/，2026-10-21 已并主线）
.venv\Scripts\python.exe -m game.platformer.main --mode keyboard   # 主打：MI Pixel Run 横版闯关，键盘模拟
.venv\Scripts\python.exe -m game.platformer.main --mode replay      # 主打：JSONL 回放
.venv\Scripts\python.exe -m game.platformer.main --mode ws          # 订阅本机解码器 WebSocket，断线自动安全待机并重连
```

联调与 A7 录屏请使用上面的 `game.platformer.main` 命令。旧工作区的 `motion-imagery-eeg/game/main.py` 是未入库的本地副本；本机已同步修正 D 键崩溃，但团队成员应从仓库主线运行正式版。

---

## 文档导航

| 想了解 | 看这里 |
|---|---|
| **5 分钟看懂项目全貌（评审/新人入口）** | [`docs/唯一规格说明.md`](docs/唯一规格说明.md) |
| **范围与验收的唯一依据** | [`docs/MVP规格说明书.md`](docs/MVP规格说明书.md) |
| 解码模块：需求 / 设计 | [`docs/MVP_PRD.md`](docs/MVP_PRD.md) · [`docs/TechDesign-BCI-Decoder-MVP.md`](docs/TechDesign-BCI-Decoder-MVP.md) |
| 游戏端：需求 / 设计 | [`docs/PRD-Game-MVP.md`](docs/PRD-Game-MVP.md) · [`docs/TechDesign-Game-MVP.md`](docs/TechDesign-Game-MVP.md) |
| 技术与研究论证 | [`docs/详细技术路线.md`](docs/详细技术路线.md) · [`docs/research-BCI-Decoder.md`](docs/research-BCI-Decoder.md) |
| 团队与纪律 | [`docs/项目章程.md`](docs/项目章程.md) |
| 进度与下一步（**开工先读**） | [`MEMORY.md`](MEMORY.md) |
| **已完成任务/里程碑与证据** | [`MEMORY.md`](MEMORY.md) · [`docs/evidence/`](docs/evidence/) |
| **最终汇报材料（2026-12-14）** | [`最终汇报_演示PPT_v4_全员录屏版_20261213.pptx`](outputs/最终汇报_演示PPT_v4_全员录屏版_20261213.pptx) · [`口播稿 v5`](docs/最终汇报_口播稿_v5_10分钟全员分工版_20261213.md) · [`FAQ v2`](outputs/最终汇报_FAQ_v2_20261213.md) |
| **阈值定值依据与取舍（新人可读）** | [`docs/N1_N2_阈值定值拍板说明_20261230.md`](docs/N1_N2_阈值定值拍板说明_20261230.md) |
| **2026-12-30 改进轮证据** | [`N1 信号质量`](docs/evidence/N1_signal_quality_20261230/README.md) · [`N2 校准质量门`](docs/evidence/N2_calibration_gate_20261230/README.md) · [`N3 多脑区消融`](docs/evidence/N3_multiregion_ablation_20261230/README.md) |

---

## 红线（不得违反）

1. 未训练 / 模型缺失 / 置信度不足 → **必须输出 `idle`**，绝不给游戏发随机左右指令。
2. 在线链路**只允许因果滤波**（`sosfilt` + 跨块保持状态）；**禁止** `filtfilt`。
3. 输出消息字段**不得增删**（已冻结）；`label_id == -1` 当且仅当 `label == "idle"`。
4. 通道顺序即语义（`C3, Cz, C4, CP3, CP4, P3, P4, Oz`），不得重排。
5. `mock` / `synth` 数据**只用于工程自检**，绝不可用于评估算法性能或对外报告准确率。
6. **不对外报告任何准确率数字**；内部评测数字只来自公开数据集（M3/T3）或标注口径的工程自检，**不得用 mock/synth 作为性能证据**。
7. 类别固定 **2 类 + `idle`**；滑窗 **2.0 s** / 步长 **0.5 s**，不得擅自改动。

---

## 协作约定

- 改代码前说明改什么、怎么验证；改完**必须跑最小可用测试**（`pytest`）。
- 环境与流程必须**4 名成员都能独立跑通**（"只有一个人会跑 = 没有人会跑"）。
- 完成任务后更新 [`MEMORY.md`](MEMORY.md)（进度、决策、下一步）。
- 新增/变更接口前，先走 [`docs/MVP规格说明书.md`](docs/MVP规格说明书.md) 第 9 节的变更流程。
