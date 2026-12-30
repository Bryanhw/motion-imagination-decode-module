# N2 · 校准质量门（试玩门）（内部工程证据）

> **一句话**：把「校准跑完」升级为「质量可判定」——在校准数据本身上算出**门指标**
> （内部 CV Kappa / 预测塌缩 / 类别平衡 / 伪迹率 / 有效样本量）并给出**判定**。
>
> **当前阈值状态：2 项已定值、4 项留空 → 本门「可拒不可放」。**
> 已定值：`min_trials_per_class = 20`、`max_majority_prediction_share = 1.0`（**严格小于**，
> 即只有「全部预测同一类」才判不通过）。留空：`min_cv_kappa`、`min_minority_class_share`、
> `max_artifact_window_rate`、`min_windows_per_class`（留空项的检查**不参与判定**）。
> 因此本门现在**能判 fail（拒绝），但永远不会判 pass（放行）**。
>
> **本目录全部数字都是内部工程证据的代理指标，不含、也不得被引用为任何准确率或性能数字；
> 不得写入对外材料。** 门指标 headline 为 Kappa / 塌缩率 / 伪迹率，**不报告裸准确率**。

- 执行日期：2026-12-30（目录名 `N2_calibration_gate_20261230`；本目录为**阈值定值后重跑**的结果）
- 新增脚本：`bci-decoder/scripts/calibration_gate.py`（`GATE_VERSION = 0.2.0`）
- 修改脚本：`bci-decoder/scripts/calibrate.py`（只新增 `metadata.json` 的 `quality_gate` 字段 + 打印摘要）
- 新增测试：`bci-decoder/tests/test_calibration_gate.py`（24 项）
- 本目录产物：`gate_metrics_per_subject.csv`、`gate_data_status.csv`、`run_manifest.json`、`run_log.txt`、本 README
- 运行环境：`.venv\Scripts\python.exe`（python 3.14.7 / numpy 2.5.3 / scipy 1.18.1 / sklearn 1.9.1），**未使用 mne / moabb，未联网下载**

---

## 0. 结论摘要（每条都可追溯到 CSV / run_log.txt）

1. **在「只读校准集」的条件下，门指标能把已知弱样本与已知强样本分开**
   （`gate_metrics_per_subject.csv` 的 `cv_kappa_pooled_window`）：
   - 已知弱：2a S02 = **-0.04**、S05 = **0.06**、S06 = **0.24**；OpenBMI S04 = **-0.09**；
   - 已知强：2a S01 = **0.42**、S03 = **0.71**、S08 = **0.97**、S09 = **0.38**。
   弱样本全部落在 ≤ 0.24，强样本全部 ≥ 0.38。**这是本批数据的观察，不是阈值建议**——
   `min_cv_kappa` 本轮**留空不定值**，理由见 §6.2。
2. **本门识别不出 OpenBMI S02**（已知弱样本：跨会话 100/100 全预测同一类）。
   它在**校准集内部**的 CV Kappa = **0.66**、trial 级投票 Kappa = 0.85、塌缩指标完全正常
   （窗口级最多类预测占比 0.500，`all_predictions_same_class=False`）。
   → **校准集内部交叉验证无法预测跨会话/跨天的塌缩**，这是本门的**已知盲区**，
   后续必须补「跨时段留出块」或「重采后复测」之类的指标（**本轮不做，也不用测试集去补**）。
3. **本批 14 个受试×校准集里没有出现任何预测塌缩**：窗口级最多类预测占比 0.500–0.655，
   `all_predictions_same_class` 全为 `False`。**塌缩率在本批数据上没有区分度**，
   不能据此认为「塌缩检查没用」——它只是在这批校准集上没触发。
4. **伪迹率区分度极低**：按因果 ptp ≥ 200 µV 口径（阈值取自 `configs/default.yaml`
   的 `preprocess.artifact_ptp_uv`，**不是本任务新定**），14 例中 13 例为 **0**，
   仅 OpenBMI S01 为 2/200 = **0.010**（试次 1/40 = 0.025）。
   与 N1 结论一致（在线 200 µV 口径在 BCI IV 2a 上一个脏窗口都标不出来、数据集自带 246 个
   伪迹标记试次与之交集为 0；2a 原始数据被限幅在约 ±100 µV）→ **质量门不能只依赖 ptp 阈值**。
5. **类别平衡检查在本批数据上没有区分度**：所有 14 例都按「每类前 20 个 trial」取样，
   最小类占比恒为 0.500、每类窗口数恒为 100。
6. **在新阈值下，14 例 verdict 一律 `undetermined`**：两项已设检查（每类 trial 数、塌缩）全部
   **pass**，其余四项检查因阈值留空而 `undetermined` → 整体待定。
   **没有任何一例被判 `pass`**——这是「可拒不可放」的设计意图，不是缺陷。

---

## 1. 复跑命令（Windows PowerShell 5.1，命令里不用 `&&`）

```powershell
cd D:\校企合作项目\bci-decoder

# ① 本目录的门指标（公开数据，**只读校准集**）
.\.venv\Scripts\python.exe scripts\calibration_gate.py `
    --datasets bci2a,openbmi `
    --n-per-class 20 --cv-folds 5 --random-state 0 `
    --out-dir D:\校企合作项目\.deepworks\tmp\N2_calibration_gate_20261230

# ② 单元测试（先跑自己的）
.\.venv\Scripts\python.exe -m pytest tests\test_calibration_gate.py

# ③ 全量回归（验收要求：129 项基线 + 24 项 = 153 项必须全绿）
.\.venv\Scripts\python.exe -m pytest

# ④ 集成验证：跑一次校准，看 metadata.json 的 quality_gate 字段
.\.venv\Scripts\python.exe scripts\calibrate.py --subject-id demo --out-dir artifacts\users
```

- 单受试复跑：`--subjects 2,5,6`（2a 用受试号 1..9；OpenBMI 用 1..5）。
- **已知环境坑**：python 进程写 `docs\evidence\` 可能报 `PermissionError`。
  本目录即按「先写 `.deepworks\tmp\`、再用 PowerShell `Copy-Item` 拷入」的方式产出。
- 复跑结果与本目录 CSV 的差异只应出现在时间戳/耗时；随机性由 `--random-state 0` 固定
  （`StratifiedKFold(shuffle=True, random_state=0)`）。

---

## 2. 口径（**与离线零相位脚本不可混用**）

| 项 | BCI IV 2a | OpenBMI（Lee2019 MI） |
|---|---|---|
| 本地路径 | `.deepworks/mne_data/MNE-bnci-data/~bci/database/001-2014/A0{1..9}T.mat` | `.deepworks/mne_data/MNE-lee2019-mi-data/gigadb-datasets/live/pub/10.5524/100001_101000/100542/session1/s{1..5}/sess01_subj{1..5}_EEG_MI.mat` |
| **只用哪个 session** | **T = `0train`（校准集）** | **session1（校准集）** |
| 测试集 | `A0xE.mat`（`1test`）**完全未读取** | session2 **完全未读取** |
| 受试 | 9（S01–S09） | 5（S01–S05） |
| 通道 | 契约 8 通道按名字命中 **5/8**：`C3, Cz, C4, CP3, CP4`（缺 P3/P4/Oz，**不做近似替换**） | 契约 8 通道 **8/8** |
| 采样率 | 250 Hz（原始） | 1000 Hz → `scipy.signal.resample_poly` 重采样到 250 Hz（不经 mne） |
| 试次段 | `[onset + 2.0 s, onset + 6.0 s)` | `[onset, onset + 4.0 s)` |
| 取样 | 只取 `y ∈ {1,2}`（left/right），**每类前 20 个 trial** | 只取 `y_dec ∈ {1,2}`（right=1, left=2），**每类前 20 个 trial** |
| 每受试样本量 | 40 trial × 5 窗口 = 200 窗口 | 40 trial × 5 窗口 = 200 窗口 |

**防泄漏硬约束（可单测）**：`calibration_gate._assert_calibration_only()` 会**拒绝**加载任何测试集文件
（文件名以 `E.mat` 结尾、或路径含 `sess02` / `session2`），单元测试
`test_loader_refuses_test_session_files` 锁死这一行为。**门指标既没有用测试集计算，也没有用测试集调过任何门限。**

**预处理（与在线同源）**：直接复用在线 `bci_decoder/pipeline/preprocess/Preprocessor`
（陷波 50 Hz/Q=30 → 4 阶带通 8–30 Hz → CAR），**因果 `sosfilt` + 跨 chunk 保持 state**，
trial 之间 `reset()`；**未使用 `filtfilt` / `sosfiltfilt`**（红线 2，单测
`test_preprocessing_is_causal_not_filtfilt` 锁死）。

> ⚠️ 因此本目录数字**不可**与使用 `sosfiltfilt` 的离线脚本
> （`scripts/t3/*`、`scripts/m4_calibration.py`、`scripts/multiregion_ablation.py`）直接混用或相互印证。

**滑窗**：2.0 s / 步长 0.5 s（冻结契约，只读不改）；窗口只在 trial 内滑动，**不跨 trial 边界**。

**内部交叉验证**：按 **trial 分组**做 `StratifiedKFold(n_splits=5, shuffle=True, random_state=0)`；
每一折内 CSP（`csp_components=4`、`csp_reg=1e-4`）**只在该折训练窗口上 fit**，再 transform 训练/验证窗口，
最后在训练特征上 fit `StandardScaler + LDA`；汇报 pooled out-of-fold 指标。
同一 trial 的全部窗口必在同一折 → 无折内泄漏。

---

## 3. 门指标定义

| 门指标 | 结果字段（JSON）/ CSV 列 | 定义 |
|---|---|---|
| 校准集内部 CV Kappa | `metrics.cv.kappa_pooled_window` / `cv_kappa_pooled_window` | pooled out-of-fold 窗口级 Cohen's Kappa（`cohen_kappa_score`），**仅校准数据内部划分** |
| 各折 Kappa | `metrics.cv.kappa_per_fold` | 每折单独算的 Kappa；`cv_kappa_fold_mean` / `cv_kappa_fold_std` 为其均值/标准差 |
| trial 级投票 Kappa | `metrics.cv.trial_level.kappa_pooled_trial_vote` / `cv_kappa_trial_vote` | 同一 trial 内窗口预测多数投票 → trial 级 Kappa |
| 预测塌缩 | `metrics.collapse.*` / `majority_prediction_share`、`all_predictions_same_class` | CV out-of-fold 预测中「最多类的占比」与「是否全部预测同一类」（窗口级 + trial 级各一份） |
| 类别平衡 | `metrics.class_balance.*` / `class_trial_counts`、`min_class_trial_share`、`min_class_window_count` | 每类 trial 数 / 窗口数与占比、最小类占比 |
| 伪迹率 | `metrics.artifact.*` / `n_dirty_windows`、`dirty_window_rate`、`n_dirty_trials`、`dirty_trial_rate`、`all_windows_dirty` | 复用 `scripts/quality_metrics.py` 的 `window_ptp` + `artifact_flags`：**因果滤波后窗口内任一通道 `ptp >= artifact_ptp_uv` 判脏**；阈值取自 `configs/default.yaml`（200.0 µV） |
| 有效样本量 | `metrics.effective_sample.*` / `n_trials`、`n_windows` | 输入/可用 trial 数、被跳过（短于滑窗）的 trial 数、窗口数、每 trial 窗口数 |
| 判定 | `verdict` / `verdict_reason` / `checks` / `flags` | 见第 5 节 |
| 使用的阈值 | `thresholds`（未设的显式为 `null`） | 见第 6 节 |

**说明**：
- 门结果**不含任何准确率字段**（单测 `test_result_is_json_serializable` 断言结果里不出现 `accuracy`）。
- 在线引擎的 `is_clean` 是按 **chunk** 判定的，本门伪迹率是按 **2.0 s 窗口**判定的，**两者不是同一粒度**；
  本门统一采用 N1 `quality_metrics` 的窗口级口径。
- 事实标记 `flags`（如 `all_predictions_same_class`、`all_windows_dirty`、`cv_unavailable`、
  `degenerate_constant_features`、`single_class_calibration_set`）只是**事实陈述**；
  其中 `all_predictions_same_class` 因塌缩阈值已定值（严格小于 1.0）会**同时**导致 `prediction_collapse` 检查 fail。

---

## 4. 弱 / 强受试门指标对照（**只用校准集**）

> `prior_group` 列来自**既有内部证据**（2a S02/S05/S06 校准后 Kappa≈0；S01/S03/S08/S09 为强样本；
> OpenBMI S02 跨会话单类崩溃、S04 为弱样本），**本轮未复算这些既有结论**，该列**仅用于对照展示，不参与任何判定**。

### 表 A · 全 14 个受试×校准集（数据来自 `gate_metrics_per_subject.csv`）

| 数据集 | 受试 | 先验分组 | 通道命中 | trial / 窗口 | 最小类占比 | 窗口伪迹率 | CV Kappa（窗口 pooled） | 各折 Kappa 均值 ± 标准差 | trial 投票 Kappa | 窗口级最多类预测占比 | 全部预测同一类 | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bci2a | S01 | strong | 5/8 | 40 / 200 | 0.500 | 0.000 | **+0.42** | 0.42 ± 0.225 | +0.60 | 0.520 | False | undetermined |
| bci2a | S02 | **weak** | 5/8 | 40 / 200 | 0.500 | 0.000 | **-0.04** | -0.04 ± 0.191 | -0.10 | 0.590 | False | undetermined |
| bci2a | S03 | strong | 5/8 | 40 / 200 | 0.500 | 0.000 | **+0.71** | 0.71 ± 0.235 | +0.75 | 0.525 | False | undetermined |
| bci2a | S04 | unknown | 5/8 | 40 / 200 | 0.500 | 0.000 | +0.46 | 0.46 ± 0.262 | +0.60 | 0.500 | False | undetermined |
| bci2a | S05 | **weak** | 5/8 | 40 / 200 | 0.500 | 0.000 | **+0.06** | 0.06 ± 0.086 | +0.15 | 0.520 | False | undetermined |
| bci2a | S06 | **weak** | 5/8 | 40 / 200 | 0.500 | 0.000 | **+0.24** | 0.24 ± 0.169 | +0.25 | 0.510 | False | undetermined |
| bci2a | S07 | unknown | 5/8 | 40 / 200 | 0.500 | 0.000 | +0.19 | 0.19 ± 0.124 | +0.25 | 0.655 | False | undetermined |
| bci2a | S08 | strong | 5/8 | 40 / 200 | 0.500 | 0.000 | **+0.97** | 0.97 ± 0.040 | +1.00 | 0.505 | False | undetermined |
| bci2a | S09 | strong | 5/8 | 40 / 200 | 0.500 | 0.000 | **+0.38** | 0.38 ± 0.087 | +0.50 | 0.540 | False | undetermined |
| openbmi | S01 | unknown | 8/8 | 40 / 200 | 0.500 | **0.010**（2/200） | +0.44 | 0.44 ± 0.136 | +0.50 | 0.550 | False | undetermined |
| openbmi | S02 | **weak** | 8/8 | 40 / 200 | 0.500 | 0.000 | **+0.66** | 0.66 ± 0.116 | +0.85 | 0.500 | False | undetermined |
| openbmi | S03 | unknown | 8/8 | 40 / 200 | 0.500 | 0.000 | +0.52 | 0.52 ± 0.344 | +0.60 | 0.520 | False | undetermined |
| openbmi | S04 | **weak** | 8/8 | 40 / 200 | 0.500 | 0.000 | **-0.09** | -0.09 ± 0.183 | -0.10 | 0.505 | False | undetermined |
| openbmi | S05 | unknown | 8/8 | 40 / 200 | 0.500 | 0.000 | +0.47 | 0.47 ± 0.144 | +0.55 | 0.515 | False | undetermined |

逐折 Kappa 明细见 `run_log.txt`（每个受试一段 `[quality-gate] 校准集内部 5 折 CV …`）。
在新阈值下，14 例的两项已设检查（`trials_per_class`、`prediction_collapse`）全部 **pass**；
其余四项检查 `undetermined`，因此整体 verdict 为 `undetermined`。

### 表 B · 先验弱 / 强分组汇总（仅对照，不是阈值建议）

| 分组 | 受试 | CV Kappa（窗口 pooled）范围 |
|---|---|---|
| 先验弱（2a） | S02, S05, S06 | -0.04 / 0.06 / 0.24 |
| 先验弱（OpenBMI） | S04 | -0.09 |
| 先验弱（OpenBMI） | **S02（跨会话单类崩溃）** | **+0.66 → 本门未能识别** |
| 先验强（2a） | S01, S03, S08, S09 | 0.42 / 0.71 / 0.97 / 0.38 |

**数据缺失情况**：`gate_data_status.csv` 共 14 行，**status 全为 `ok`**——本地 9 个 2a T session
与 5 个 OpenBMI session1 全部存在且加载成功。**没有因为缺数据而编造任何数字**；
若文件缺失，脚本会写 `status=missing` 且不产出该受试的任何数字。

---

## 5. 判定规则（**可拒不可放**）

`GateThresholds` 当前取值：

| 阈值字段 | 通过条件 | 本轮取值 |
|---|---|---|
| `min_cv_kappa` | CV Kappa >= 该值 | `null`（**留空**） |
| `max_majority_prediction_share` | 最多类预测占比 **<** 该值（严格小于） | **`1.0`**（只拦完全塌缩） |
| `min_minority_class_share` | 最小类 trial 占比 >= 该值 | `null`（**留空**，冗余） |
| `max_artifact_window_rate` | 脏窗口比例 <= 该值 | `null`（**留空**） |
| `min_trials_per_class` | 每类可用 trial 数 >= 该值 | **`20`** |
| `min_windows_per_class` | 每类窗口数 >= 该值 | `null`（**留空**） |

判定规则（`calibration_gate.evaluate_gate`）：

1. **任一「已设阈值」的检查不通过 → `verdict = "fail"`（拒绝）**，不必等其余阈值齐备；
   `verdict_reason` 会同时列出未设定的阈值，声明其检查不参与判定。
2. 否则，只要还有检查处于 `undetermined`（阈值未设 **或** 指标不可得）→ `verdict = "undetermined"`（待定），
   并明确写「本门当前**只拒不放**（不得判 pass）」。
3. **仅当全部阈值已设且全部检查通过**才可能 `verdict = "pass"`。
   → 在四项留空项补齐之前，**本门永远不会放行**。
4. 阈值已设但指标不可得（例如 CV 不可用）→ 该检查 `undetermined`，**不得判通过**。
5. 阈值齐备时的比较逻辑有单测覆盖（`test_comparison_logic_when_all_thresholds_given`），
   但单测里的数字**只是夹具，不是任何阈值定值**。

**与上一版（`GATE_VERSION 0.1.0`）的差异**：旧规则是「任一阈值未设 → 一律 undetermined，既不通过也不拒绝」；
新规则只**增加**了 fail 的可能，**不产生**任何新的 pass，因此安全性不降低、可用性提高。
`GATE_VERSION` 已升为 `0.2.0`，阈值与脚本版本绑定。

`calibrate.py` 集成行为（**不改变现有部署行为**）：

- 仍然产出四件套（`classifier.joblib` / `csp.joblib` / `online.yaml` / `metadata.json`）；
- `online.yaml` 内容**不变**（单测逐字段比对，除 `model_path` 外与基础配置一致）；
- `metadata.json` **只新增** `quality_gate` 字段，原有字段（`subject_id` / `created_utc` / `source` /
  `n_trials` / `n_features` / `classes` / `config` / `files`）**保持不变**（单测覆盖）；
- 打印人读摘要；判定为 `fail` 时明确打印「已设阈值的检查未通过」；
- 门评估异常**不阻断**产物生成，只在 `metadata.json` 里如实记录失败原因（`verdict=undetermined`）；
- **是否阻止部署留给后续拍板**，本轮不阻止；
- **未改动 `bci_decoder/` 在线链路任何代码，未改动 9 字段消息契约**。
- 注意：`calibrate.py` 默认 `--n-per-class 20`；若用更少的每类 trial 做自检（例如 6），
  门会记为 `fail`（样本量不足），但产物照常生成。

---

## 6. 阈值定值依据、取舍与留空理由

> 定值来源：本次由 AI 研判 + 用户授权定值（依据见本节）；**拍板人 / 复核人 / 签署人 / 签署日期留空待签**。
> 任何阈值改动都必须同时更新本节与 `GATE_VERSION`，并留下依据与拍板记录。

### 6.1 已定值（2 项）

**`min_trials_per_class = 20`**

- 依据：① 项目规格的校准量为 20–30 trial/类（`calibrate.py --n-per-class` 默认 20，注释即「对应规格书 20–30」）；
  ② D1 校准梯度 N=10/20/30 = 0.27 / 0.36 / 0.35，**N=20 达峰、N=30 边际趋缓**；
  ③ 外部 MI 跨会话迁移研究常以 **n_cal = 20 /类** 作为主评估预算
  （MOABB 多数据集、8–30 Hz、跨会话协议；<https://www.mdpi.com/2073-8994/18/12/1952/pdf>）。
- 取舍：取**下界 20** 而非 30——30 的边际收益趋缓且会误拒已达峰的校准；不取 10——D1 显示 N=10 档不稳
  （S09 −0.13、S03 异常高）。即「宁可拒绝数据量不足的校准，也不让它进入在线链路」。
- 影响：本批 14 例（均 20/类）全部通过；低于 20 的校准会被判 `fail`。

**`max_majority_prediction_share = 1.0`，比较方向为「严格小于」**

- 依据：**没有学界定例**（手挑「占比阈值」无出处）。因此只拦**无争议的退化情形**：全部预测同一类。
- 取舍：若改用更严的阈值（如 0.9，或对 OOF 预测做二项检验 α=0.01），本批 **2a S07**
  （占比 0.655，CV Kappa 0.19 但**并非塌缩**）会被判不通过 → 属**误拒**；而「偏置」与「塌缩」的界限
  需要更多数据才能定义。故取 1.0 + 严格小于，等价于「`all_predictions_same_class` 为真即 fail」。
- 实现注意：**必须用严格 `<`**（若用 `<=` 配 1.0，该检查永远不会触发）；已由单测
  `test_collapse_threshold_is_strict_less_than` 锁死。
- 风险：只拦**完全**塌缩，不拦「几乎塌缩」（如 0.95）。收紧需与 `min_cv_kappa` 一并决定。

### 6.2 留空（4 项）——因此本门当前只拒不放

**`min_cv_kappa` = 留空**

- ① **无学界定例**：Landis & Koch 的 Kappa 分档（<0 poor / 0.21–0.40 fair / 0.41–0.60 moderate …；
  <https://www.nature.com/articles/s41598-025-09019-6/tables/1>）
  评的是**评阅者一致性**，不是分类器性能；用它给分类器 CV Kappa 背书属范畴拉伸。
- ② **点估计噪声大**：本批折间标准差最高 0.34（OpenBMI S03）。用单次 5 折点估计卡阈值，误拒/误受都会很多；
  规范做法是用重复 CV 或 bootstrap 区间、并以**下界**比较。
- ③ **循环性**：14 例的弱/强标签来自**同一批数据**的既有结论（M4/T3），再用它「验证」门、进而定阈值，
  等于同批数据自证；「门能分开弱/强」这句话本身证据强度弱，**不能作为定值依据**。
- ④ **已知盲区**：OpenBMI S02 跨会话 100/100 单类崩溃，但校准集内部 CV Kappa = 0.66、塌缩指标正常
  → 任何 CV 阈值都会给出**虚假安全感**。
- 定值前必须补：重复 CV / bootstrap 区间、按**用途分档**（游戏档 vs 轮椅档，误拒与误受代价相反）、
  并在任何表述中同时写明「本门不覆盖跨会话塌缩」。
- **硬约束**：不得用 session2 / E session 反推阈值。

**`min_windows_per_class` = 留空（本轮新发现的坑）**

- 该值**依赖 trial 段长度口径**：本证据口径为 4.0 s 试次段 → 每 trial 5 窗 → 20×5 = **100**；
  但 `calibrate.py` 默认 `--trial-seconds 2.0` → 每 trial **1 窗** → 20 窗/类。
- 若定 100，会**误拒默认口径下完全合规的校准**；若定 20，则与 `min_trials_per_class` 完全冗余。
  故留空，等 trial 段口径正式统一后再定。

**`min_minority_class_share` = 留空（冗余）**

- 与 `min_trials_per_class` 冗余：两类 + 每类 ≥ 20 已经限定了不平衡程度；
  且本批恒为 0.5（取样规则决定），**无区分度**。若将来取样规则变化再启用。

**`max_artifact_window_rate` = 留空**

- ① N1 已证 ptp 口径在 BCI IV 2a 上**失效**（与数据集自带 246 个伪迹标记交集 0、原始数据限幅约 ±100 µV）；
  ② 本批 14 例中 13 例为 0，**无区分度**；③ autoreject（Jas et al., 2017；
  <https://pubmed.ncbi.nlm.nih.gov/28645840/>）的定例主张 ptp 阈值由**数据估计**
  而非手选。
- 后续方向：改成「**可用试次比例下限**」（文献更常用受试级规则，例如剩余试次 < 50% 则排除该受试），
  并先解决口径失效问题。**本轮不改形式、不定值。**

### 6.3 签署（留白）

| 项 | 值 |
|---|---|
| `min_trials_per_class` | **20**（已定值） |
| `max_majority_prediction_share` | **1.0，严格小于**（已定值） |
| `min_cv_kappa` | ______（留空，待补前置条件后拍板） |
| `min_minority_class_share` | ______（留空，冗余） |
| `max_artifact_window_rate` | ______（留空，待改形式后拍板） |
| `min_windows_per_class` | ______（留空，待 trial 段口径统一后拍板） |
| 阈值拍板依据 | 见 §6.1 / §6.2；补充依据：______（待签） |
| 拍板人 | ______（待签） |
| 复核人 | ______（待签） |
| 签署人 | ______（待签） |
| 签署日期 | ______（待签） |
| 是否允许对外引用 | ______（待签；**默认不允许**） |

> 在上述各项签署之前，本目录数字**仅限内部工程使用**；本门判定**不得**作为「可以上线 / 可以放行」的依据。

---

## 7. 不能证明什么（必读）

1. **门通过 ≠ 真人可用**。门指标全部来自校准数据本身，没有真人试玩、没有跨天、没有在线闭环。
2. **本门当前根本不会判 pass**（4 项阈值留空），因此**任何「门通过」的表述都不成立**；
   它现在只能提供「拒绝」与「待定」两种结果。
3. **门不通过 ≠ 该用户永远不可用**。可重采、可增加校准量、可换时段后复测。
4. **内部 CV 识别不了跨会话/跨天塌缩**：OpenBMI S02 就是反例（校准集 Kappa 0.66，
   跨会话却 100/100 单类）。**不要**把「门指标好」解读为「跨会话可用」。
5. **门指标是代理指标，不是信噪比，也不构成任何性能结论**；本目录**不含准确率数字**。
6. **与 `sosfiltfilt` 离线脚本口径不可混用**：`scripts/t3/*`、`scripts/m4_calibration.py`、
   `scripts/multiregion_ablation.py` 用的是零相位滤波，与本门的因果口径不是同一把尺子。
7. **伪迹率不能单独作为质量依据**：本批 14 例中 13 例为 0（N1 已证 2a 的 ptp 口径与数据集自带
   伪迹标记交集为 0，且 2a 原始数据被限幅在约 ±100 µV）；「ptp 没标脏」**不等于**「数据干净」。
8. **2a 只命中契约 8 通道中的 5 个**（缺 P3/P4/Oz），CAR 在 5 通道子集上计算，
   与在线 8 通道 CAR **不是同一口径**，跨数据集比较需注意。
9. **本门不是安全层**：即使将来阈值齐备、门判 pass，也不替代急停 / 看门狗 / 速度限幅等安全机制。
10. **synth 数据只用于验证门逻辑本身**（单元测试），绝不可用于评估算法性能或对外报告；
    本目录的公开数据数字也仅限内部工程证据。

---

## 8. 文件清单与数字追溯

| 文件 | 内容 | 追溯 |
|---|---|---|
| `gate_metrics_per_subject.csv` | 14 行，每个受试×校准集一行，含全部门指标、verdict、未设阈值列表 | 由 `scripts/calibration_gate.py` 写出 |
| `gate_data_status.csv` | 14 行，每个受试的数据状态（`ok` / `missing` / `load_error:*`）、路径与备注 | 同上 |
| `run_log.txt` | 完整运行日志（含每受试的人读摘要与逐折 Kappa） | 同上 |
| `run_manifest.json` | 运行环境、参数、阈值（2 项已定值 / 4 项 `null`）、耗时 | 同上 |
| `README.md` | 本文件 | — |

**代码侧**：
`bci-decoder/scripts/calibration_gate.py`（新增）、`bci-decoder/scripts/calibrate.py`（修改）、
`bci-decoder/tests/test_calibration_gate.py`（新增）。
**未修改**：`bci-decoder/bci_decoder/**`（在线链路）、`scripts/quality_metrics.py`、
`scripts/multiregion_ablation.py`、其他既有测试文件。

---

## 9. 测试结果

- `python -m pytest tests\test_calibration_gate.py` → **24 项通过**；
  覆盖：可分数据、单类塌缩（注入恒定预测器）、退化常数特征如实记为 CV 不可用、
  全部窗口判脏、类别严重不平衡、**默认阈值 2 项已定值 + 4 项留空**、
  **无失败且有留空 → undetermined（不得 pass）**、**完全塌缩 → fail（即使其余阈值留空）**、
  **每类 trial < 20 → fail**、**塌缩阈值为严格小于**、阈值齐备时的比较逻辑（夹具）、
  因果滤波锁死、窗口不跨 trial、输入校验、加载器拒绝测试集文件、
  calibrate 集成（metadata 新字段存在 + 原字段不变 + `online.yaml` 不变）。
- `python -m pytest`（全量）→ **153 项通过**（129 项基线 + 24 项），无失败。
- 既有 `tests/test_calibrate.py` 5 项保持全绿。

---

## 10. 已知问题 / 未完成项

1. **4 项阈值未定值**（`min_cv_kappa` / `min_minority_class_share` / `max_artifact_window_rate` /
   `min_windows_per_class`），因此本门**只能拒绝、不能放行**；补齐前置条件见 §6.2。
2. **塌缩检查在本批数据上无区分度**（无任何一例塌缩）；真实塌缩案例（OpenBMI S02）发生在跨会话，
   **本门在只读校准集的约束下无法覆盖**。后续若要覆盖，需要新增「校准集内时间块留出」或
   「二次采集复测」类指标（**不得**用测试集去补）。
3. **`estimator_factory` 为单测注入点**：真实链路的塌缩无法用合成数据稳定复现，
   故单测用注入的恒定预测器验证「门对塌缩的识别能力」；真实链路的塌缩证据仍需靠公开数据/采集数据。
4. **伪迹率口径粒度差异**：本门按 2.0 s 窗口判定，在线引擎按 chunk 判定，两者不可直接互换。
5. **塌缩阈值只拦完全塌缩**（1.0 + 严格小于），不拦「几乎塌缩」；收紧需与 `min_cv_kappa` 一并决定。
6. 本轮未对 OpenBMI 做 62 通道全量分析（只取契约 8 通道），也未做任何跨 session 评估。
7. `calibrate.py` 对 `calibration_gate` 是**模块级 import**：门评估异常不阻断产物，但**导入失败会阻断**
   （如需更强韧性可改为防御式导入，本轮未做）。
