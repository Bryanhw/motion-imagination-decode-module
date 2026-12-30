# N2 · 校准质量门（试玩门）（内部工程证据）

> **一句话**：把「校准跑完」升级为「质量可判定」——在校准数据本身上算出**门指标**
> （内部 CV Kappa / 预测塌缩 / 类别平衡 / 伪迹率 / 有效样本量）并给出**判定**。
> **本轮阈值不拍板：所有判定一律为 `undetermined`（待定），既不判通过也不判拒绝。**
>
> **本目录全部数字都是内部工程证据的代理指标，不含、也不得被引用为任何准确率或性能数字；
> 不得写入对外材料。** 门指标 headline 为 Kappa / 塌缩率 / 伪迹率，**不报告裸准确率**。

- 执行日期：2026-12-30（目录名 `N2_calibration_gate_20261230`）
- 新增脚本：`bci-decoder/scripts/calibration_gate.py`
- 修改脚本：`bci-decoder/scripts/calibrate.py`（只新增 `metadata.json` 的 `quality_gate` 字段 + 打印摘要）
- 新增测试：`bci-decoder/tests/test_calibration_gate.py`（22 项）
- 本目录产物：`gate_metrics_per_subject.csv`、`gate_data_status.csv`、`run_manifest.json`、`run_log.txt`、本 README
- 运行环境：`.venv\Scripts\python.exe`（python 3.14.7 / numpy 2.5.3 / scipy 1.18.1 / sklearn 1.9.1），**未使用 mne / moabb，未联网下载**

---

## 0. 结论摘要（每条都可追溯到 CSV / run_log.txt）

1. **门指标在「只读校准集」的条件下能把已知弱样本与已知强样本分开**（`gate_metrics_per_subject.csv`
   的 `cv_kappa_pooled_window`）：
   - 已知弱：2a S02 = **-0.04**、S05 = **0.06**、S06 = **0.24**；OpenBMI S04 = **-0.09**；
   - 已知强：2a S01 = **0.42**、S03 = **0.71**、S08 = **0.97**、S09 = **0.38**。
   弱样本全部落在 ≤ 0.24，强样本全部 ≥ 0.38（**这是本批数据的观察，不是阈值建议**）。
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
6. **所有 14 例 verdict 一律 `undetermined`**，原因均为「阈值未拍板」（CSV 的
   `verdict_reason` / `thresholds_unset` 列）。

---

## 1. 复跑命令（Windows PowerShell 5.1，命令里不用 `&&`）

```powershell
cd D:\校企合作项目\bci-decoder

# ① 本目录的门指标（公开数据，**只读校准集**）
.\.venv\Scripts\python.exe scripts\calibration_gate.py `
    --datasets bci2a,openbmi `
    --n-per-class 20 --cv-folds 5 --random-state 0 `
    --out-dir ..\docs\evidence\N2_calibration_gate_20261230

# ② 单元测试（先跑自己的）
.\.venv\Scripts\python.exe -m pytest tests\test_calibration_gate.py

# ③ 全量回归（验收要求：129 项基线 + 新增 22 项 = 151 项必须全绿）
.\.venv\Scripts\python.exe -m pytest

# ④ 集成验证：跑一次校准，看 metadata.json 的 quality_gate 字段
.\.venv\Scripts\python.exe scripts\calibrate.py --subject-id demo --out-dir artifacts\users
```

- 单受试复跑：`--subjects 2,5,6`（2a 用受试号 1..9；OpenBMI 用 1..5）。
- **已知环境坑**：python 进程写 `docs\evidence\` 可能报 `PermissionError`。
  若遇到，先 `--out-dir D:\校企合作项目\.deepworks\tmp\N2_calibration_gate_20261230`，
  再用 PowerShell `Copy-Item` 拷进证据目录（本轮即用此方式）。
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
  `degenerate_constant_features`、`single_class_calibration_set`）只是**事实陈述**，**不构成判定**。

---

## 4. 弱 / 强受试门指标对照（**只用校准集**）

> `prior_group` 列来自**既有内部证据**（任务交接说明：2a S02/S05/S06 校准后 Kappa≈0；
> S01/S03/S08/S09 为强样本；OpenBMI S02 跨会话单类崩溃、S04 为弱样本），
> **本轮未复算这些既有结论**，该列**仅用于对照展示，不参与任何判定**。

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

## 5. verdict 在阈值未设时的行为

`GateThresholds` 的 6 个阈值**本轮全部留空（`None`）**：

| 阈值字段 | 通过条件 | 本轮取值 |
|---|---|---|
| `min_cv_kappa` | CV Kappa ≥ 该值 | `null`（待拍板） |
| `max_majority_prediction_share` | 最多类预测占比 ≤ 该值 | `null`（待拍板） |
| `min_minority_class_share` | 最小类 trial 占比 ≥ 该值 | `null`（待拍板） |
| `max_artifact_window_rate` | 脏窗口比例 ≤ 该值 | `null`（待拍板） |
| `min_trials_per_class` | 每类可用 trial 数 ≥ 该值 | `null`（待拍板） |
| `min_windows_per_class` | 每类窗口数 ≥ 该值 | `null`（待拍板） |

判定规则（`calibration_gate.evaluate_gate`）：

1. **只要有任一阈值未设定 → `verdict = "undetermined"`（待定）**，各 `checks` 的 `status` 也一律
   `undetermined`；**不擅自用默认值把弱样本判通过、也不把强样本判拒绝**；
   即使出现「全部预测同一类」「全部窗口判脏」这类硬事实，也只记进 `flags`，**不自动判定**。
2. 阈值齐备后：`fail`（有检查未过）> `undetermined`（有指标不可得）> `pass`。
3. 阈值齐备但指标不可得（例如 CV 不可用）→ 仍为 `undetermined`，**不得判通过**。
4. 阈值齐备时的**比较逻辑**已实现并有单测覆盖（`test_comparison_logic_when_all_thresholds_given`），
   但单测里的数字**只是夹具，不是任何阈值定值**。

`calibrate.py` 集成行为（**不改变现有部署行为**）：

- 仍然产出四件套（`classifier.joblib` / `csp.joblib` / `online.yaml` / `metadata.json`）；
- `online.yaml` 内容**不变**（单测逐字段比对，除 `model_path` 外与基础配置一致）；
- `metadata.json` **只新增** `quality_gate` 字段，原有字段（`subject_id` / `created_utc` / `source` /
  `n_trials` / `n_features` / `classes` / `config` / `files`）**保持不变**（单测覆盖）；
- 打印人读摘要，并在阈值未拍板时明确打印「**质量门阈值未拍板，判定待定**」；
- 门评估异常**不阻断**产物生成，只在 `metadata.json` 里如实记录失败原因（`verdict=undetermined`）；
- **是否阻止部署留给后续拍板**，本轮不阻止；
- **未改动 `bci_decoder/` 在线链路任何代码，未改动 9 字段消息契约**。

---

## 6. 阈值与签署（**全部留空待签**）

| 项 | 取值 |
|---|---|
| `min_cv_kappa` | ______（待拍板） |
| `max_majority_prediction_share` | ______（待拍板） |
| `min_minority_class_share` | ______（待拍板） |
| `max_artifact_window_rate` | ______（待拍板） |
| `min_trials_per_class` | ______（待拍板） |
| `min_windows_per_class` | ______（待拍板） |
| 阈值拍板依据 | ______（待签） |
| 复核人 | ______（待签） |
| 签署人 | ______（待签） |
| 签署日期 | ______（待签） |
| 是否允许对外引用 | ______（待签；**默认不允许**） |

> 在上述各项签署之前，本目录所有 `verdict` 保持 `undetermined`，本目录数字**仅限内部工程使用**。

---

## 7. 不能证明什么（必读）

1. **门通过 ≠ 真人可用**。门指标全部来自校准数据本身，没有真人试玩、没有跨天、没有在线闭环。
2. **门不通过 ≠ 该用户永远不可用**。可重采、可增加校准量、可换时段后复测。
3. **阈值未拍板前一切判定为待定**；本目录不构成任何「通过/拒绝」结论。
4. **内部 CV 识别不了跨会话/跨天塌缩**：OpenBMI S02 就是反例（校准集 Kappa 0.66，
   跨会话却 100/100 单类）。**不要**把「门指标好」解读为「跨会话可用」。
5. **门指标是代理指标，不是信噪比，也不构成任何性能结论**；本目录**不含准确率数字**。
6. **与 `sosfiltfilt` 离线脚本口径不可混用**：`scripts/t3/*`、`scripts/m4_calibration.py`、
   `scripts/multiregion_ablation.py` 用的是零相位滤波，与本门的因果口径不是同一把尺子。
7. **伪迹率不能单独作为质量依据**：本批 14 例中 13 例为 0（N1 已证 2a 的 ptp 口径与数据集自带
   伪迹标记交集为 0，且 2a 原始数据被限幅在约 ±100 µV）；「ptp 没标脏」**不等于**「数据干净」。
8. **2a 只命中契约 8 通道中的 5 个**（缺 P3/P4/Oz），CAR 在 5 通道子集上计算，
   与在线 8 通道 CAR **不是同一口径**，跨数据集比较需注意。
9. **synth 数据只用于验证门逻辑本身**（单元测试），绝不可用于评估算法性能或对外报告；
   本目录的公开数据数字也仅限内部工程证据。

---

## 8. 文件清单与数字追溯

| 文件 | 内容 | 追溯 |
|---|---|---|
| `gate_metrics_per_subject.csv` | 14 行，每个受试×校准集一行，含全部门指标、verdict、未设阈值列表 | 由 `scripts/calibration_gate.py` 写出 |
| `gate_data_status.csv` | 14 行，每个受试的数据状态（`ok` / `missing` / `load_error:*`）、路径与备注 | 同上 |
| `run_log.txt` | 完整运行日志（含每受试的人读摘要与逐折 Kappa） | 同上 |
| `run_manifest.json` | 运行环境、参数、阈值（全部 `null`）、耗时 | 同上 |
| `README.md` | 本文件 | — |

**代码侧**：
`bci-decoder/scripts/calibration_gate.py`（新增）、`bci-decoder/scripts/calibrate.py`（修改）、
`bci-decoder/tests/test_calibration_gate.py`（新增）。
**未修改**：`bci-decoder/bci_decoder/**`（在线链路）、`scripts/quality_metrics.py`、
`scripts/multiregion_ablation.py`、其他既有测试文件。

---

## 9. 测试结果

- `python -m pytest tests\test_calibration_gate.py` → **22 项通过**；
  覆盖：可分数据、单类塌缩（注入恒定预测器）、退化常数特征如实记为 CV 不可用、
  全部窗口判脏、类别严重不平衡、阈值未设 → `undetermined`、阈值齐备时的比较逻辑（夹具）、
  因果滤波锁死、窗口不跨 trial、输入校验、加载器拒绝测试集文件、
  calibrate 集成（metadata 新字段存在 + 原字段不变 + `online.yaml` 不变）。
- `python -m pytest`（全量）→ **151 项通过**（基线 129 项 + 新增 22 项），无失败。
- 既有 `tests/test_calibrate.py` 5 项保持全绿。

---

## 10. 已知问题 / 未完成项

1. **阈值未定值**：6 个门阈值全部留空，判定一律待定（按任务要求，不擅自定值）。
2. **塌缩检查在本批数据上无区分度**（无任何一例塌缩）；真实塌缩案例（OpenBMI S02）发生在跨会话，
   **本门在只读校准集的约束下无法覆盖**。后续若要覆盖，需要新增「校准集内时间块留出」或
   「二次采集复测」类指标（**不得**用测试集去补）。
3. **`estimator_factory` 为单测注入点**：真实链路的塌缩无法用合成数据稳定复现，
   故单测用注入的恒定预测器验证「门对塌缩的识别能力」；真实链路的塌缩证据仍需靠公开数据/采集数据。
4. **伪迹率口径粒度差异**：本门按 2.0 s 窗口判定，在线引擎按 chunk 判定，两者不可直接互换。
5. 本轮未对 OpenBMI 做 62 通道全量分析（只取契约 8 通道），也未做任何跨 session 评估。
