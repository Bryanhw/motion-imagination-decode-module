# N1 · 信号质量与伪迹量化（内部工程证据）

> **一句话**：本目录给出 BCI IV 2a（9 受试 × 2 session）与 OpenBMI / Lee2019 MI（S01–S05 × 2 session）上，
> **在线预处理链（陷波 → 带通 → CAR）在可测量的信号性质上到底改变了什么** 的可复现代理指标。
>
> **全部数字都是代理指标（proxy），不是信噪比（SNR）。本目录不含、也不得被引用为任何准确率或性能数字。**
> 所有数字均为内部工程证据，不得写入对外材料。

- 执行日期：2026-12-30（目录名 `N1_signal_quality_20261230`）
- 脚本：`bci-decoder/scripts/quality_metrics.py`
- 测试：`bci-decoder/tests/test_quality_metrics.py`
- 本目录产物：`quality_per_subject_stage.csv`、`quality_per_channel.csv`、`quality_stage_delta.csv`、
  `quality_summary.csv`、`quality_data_status.csv`、`run_manifest.json`、`run_log.txt`、4 张 PNG

---

## 0. 结论摘要（每条都可追溯到 CSV）

1. **两个数据集的 50 Hz 情况完全不同，不能用同一个口径叙述**：
   BCI IV 2a 原始阶段 50 Hz 峰值比均值 **116**（`quality_summary.csv`，scope=all），存在明显窄带线噪峰；
   OpenBMI 原始阶段该比值均值 **1.00**，即 47–53 Hz 是平坦宽带噪声底，**没有可辨识的 50 Hz 窄带峰**。
   因此 OpenBMI 上「49–51 Hz 频段功率下降」**不能**解释为「线噪被抑制」。
2. **带通把 8–30 Hz 相对功率占比从 0.32 / 0.047（2a / OpenBMI，scope=all）推到 0.96 / 0.93**
   （`quality_summary.csv` 的 `rel_mi_8_30_mean__mean`）。**这只是带外能量被滤除的占比变化，不是信噪比提升**；
   同期 8–30 Hz 的**绝对功率**是下降的（2a：49.6 → 11.6 µV²；OpenBMI：40.8 → 22.6 µV²），
   其中 CAR 贡献了大部分（带通后 46.0 → CAR 后 11.6 µV²）。
3. **按在线同款 200 µV 峰峰值口径，窗口级伪迹率**：
   OpenBMI 从原始 **72.64%** 降到带通+CAR 后 **2.27%**（scope=all），试次级 **61.8% → 3.0%**；
   2a 全程为 0（原因见第 4 条）。该下降主要来自**慢漂移/大幅低频成分被带通滤除**，
   **不能**据此说「伪迹被去除了」。
4. **BCI IV 2a 的「原始阶段伪迹率 = 0」是数据本身的限幅造成的，不是数据干净的证据**：
   18 个受试×session 的 EEG 原始取值范围全部是 **[-100.000, +99.951] µV**（`quality_per_subject_stage.csv`
   的 `raw_value_min_uv` / `raw_value_max_uv`），窗口峰峰值上限恰约 200 µV，正好压在阈值上。
5. **在线 200 µV 口径远宽松于数据集自带伪迹标记**：2a 共 2592 个 left/right 试次中，数据集自带标记
   **246** 个，而在线口径（最终阶段）标出 **0** 个，交集 **0**（表 D）。
   说明「在线口径没标脏」**不等于**「该试次没有伪迹」。
6. **陷波不等于线噪被消除**：2a S05 1test 原始 50 Hz 峰值比 1.56e3，陷波后仍有 0.72，
   带通+CAR 后又回到 4.52（`quality_per_subject_stage.csv`）。陷波器（Q=30）只在 50.000 Hz 附近很窄的
   频带内衰减，对极强、且频率不严格落在 50.000 Hz 的线噪只能部分衰减。
7. **最终阶段被标记的异常通道**（scope=all，共 8 个受试×session 命中，表 E）：
   OpenBMI 的 Fp1 / Fp2 / AF7 / AF8（额区，共 6 处）与 2a 的 C2 / Cz（各 1 处）。
   **`amp_z = corr_z = 3.0` 已定值（FASTER ±3 口径，见 §7），但该清单对 z 阈值敏感**
   （`scope=all` 合计：z=2.5 → 36 处、z=3.0 → 9 处、z=3.5 → 4 处，见 §3.8），
   **引用必须连同 z 值与敏感性表一起给**。

---

## 1. 数据与口径

| 项 | BCI IV 2a | OpenBMI（Lee2019 MI） |
|---|---|---|
| 本地路径 | `.deepworks/mne_data/MNE-bnci-data/~bci/database/001-2014/A0{1..9}{T,E}.mat` | `.deepworks/mne_data/MNE-lee2019-mi-data/gigadb-datasets/live/pub/10.5524/100001_101000/100542/session{1,2}/s{1..5}/` |
| 受试 × session | 9 × 2（`0train`=T，`1test`=E）= 18 | 5 × 2（session1 / session2）= 10 |
| 通道 | 22 EEG（.mat 前 22 列；后 3 列 EOG **不纳入**） | 62 EEG（`EEG_MI_train` 变量） |
| 契约 8 通道命中 | **5/8**（C3, Cz, C4, CP3, CP4；缺 P3 / P4 / Oz） | **8/8** |
| 采样率 | 250 Hz（原始） | 1000 Hz → 用 `scipy.signal.resample_poly` 重采样到 250 Hz |
| 连续段 | 每 session 6 个有试次标记的 run（另外 3 个无试次标记的 run **丢弃**） | 每 session 1 段连续数据 |
| 试次段定义 | `[onset + 2.0 s, onset + 6.0 s)`，onset = `data.trial - 1`（MATLAB 1-indexed） | `[onset, onset + 4.0 s)`，onset = `t - 1` |
| 试次级统计用哪些试次 | 只用 `y ∈ {1, 2}`（left / right hand） | `y_dec ∈ {1, 2}`（全部试次） |
| 单位 | µV（未做任何缩放） | µV（未做任何缩放） |

**数据缺失情况**：本地 28 个受试×session 全部存在且加载成功，见 `quality_data_status.csv`
（28 行，status 全为 `ok`）。**没有因为缺数据而编造任何数字**；若某文件缺失，脚本会在
`quality_data_status.csv` 里写 `status=missing` 且不产出该 session 的任何数字。

**scope 两种口径**（每个受试×session 都算两遍）：

- `all`：数据集里的全部 EEG 通道（2a 22 个 / OpenBMI 62 个）——用于信号质量与坏道分析；
- `contract`：契约 8 通道中**按名字命中**的子集，顺序严格保持 `C3, Cz, C4, CP3, CP4, P3, P4, Oz`
  （红线 4：通道顺序即语义，**不做任何近似替换**，所以 2a 只有 5 个通道）。CAR 在该子集上重新计算，
  与在线「8 通道 CAR」的做法同构。

**处理链**（四个阶段，逐步累积）：

```
raw → notch(50 Hz, Q=30) → bandpass(8–30 Hz, 4 阶 Butterworth) → bandpass_car(+共平均参考)
```

- 滤波全部使用**因果** `scipy.signal.sosfilt`（零初值、整段一次处理）。这与在线链路
  「`sosfilt` + 跨 chunk 保持 state」在整段上的结果等价，**未使用零相位 `filtfilt`**（红线 2）。
  ⚠️ 因此本目录的数字**不能**与使用 `sosfiltfilt` 的离线脚本（`scripts/t3/*`、`scripts/m4_calibration.py`、
  `scripts/multiregion_ablation.py`）直接混用。
- 滤波器参数直接读取 `bci-decoder/configs/default.yaml` 的 `preprocess` 段（与在线同源），
  实际取值见 `run_manifest.json`：`l_freq=8.0, h_freq=30.0, notch_freq=50.0, notch_q=30.0,
  filter_order=4, car=true, artifact_ptp_uv=200.0`。
- 每个连续段**开头丢弃 2.0 s**（`settle_seconds`），用于排除因果滤波器启动瞬态；四个阶段同样丢弃，口径一致。
- 滑窗 **2.0 s / 步长 0.5 s**（冻结契约，未改动）；窗口只在连续段内滑动，不跨段、不跨试次边界。

---

## 2. 指标定义与公式

记号：$x_c(t)$ 为通道 $c$ 的信号（µV），$f_s=250$ Hz，$N$ 为每段样本数。
PSD 用 Welch：分段 4.0 s（1000 点）、50% 重叠、`detrend='constant'`，频率分辨率 0.25 Hz。

| 指标（CSV 列名） | 定义 | 说明 |
|---|---|---|
| 绝对频段功率 `p_<band>_mean` | $P_B=\int_{B}\mathrm{PSD}(f)\,df$（µV²），逐通道计算后对通道取均值 | 频段：`low_0p5_8`、`mi_8_30`、`hf_30_45`、`line_49_51`、`line_48_52`、`vhf_55_nyq`、`total`(=0.5–125 Hz) |
| 8–30 Hz 相对占比 `rel_mi_8_30_mean` | $P_{8\text{–}30}/P_{\text{total}}$，**分母固定为 0.5–125 Hz** | 四个阶段同一分母，才可跨阶段比较 |
| 49–51 Hz 相对占比 `rel_line_49_51_mean` | $P_{49\text{–}51}/P_{\text{total}}$ | 另有 48–52 Hz 的 `rel_line_48_52_mean` |
| **50 Hz 峰值比** `line_peak_ratio_50hz_mean` | $\mathrm{PSD}(50\,\text{Hz}) / \operatorname{median}\mathrm{PSD}([47,49]\cup[51,53])$ | ≫1 = 有窄带线噪峰；≈1 = 平坦宽带噪声底；≪1 = 被陷波挖出凹口 |
| 窗口级伪迹率 `artifact_rate_windows_recording` | 录制内全部滑窗中，「任一通道 $\mathrm{ptp}\ge 200\ \mu V$」的窗口比例 | 口径与在线 `Preprocessor.process` 完全一致：在线是 `clean = np.all(ptp < thr)`，故 `ptp == thr` 判为**不干净** |
| 试次内窗口伪迹率 `artifact_rate_windows_trial` | 只统计完全落在试次段内的滑窗（每试次 5 个） | 窗口不跨试次边界 |
| 试次级伪迹率 `artifact_rate_trials` | 含 ≥1 个脏窗口的试次比例 | `mean_dirty_window_frac_per_trial` 是每试次脏窗口比例的均值 |
| 数据集自带标记对照 `n_trials_dataset_flagged` / `n_trials_both_flagged` / `n_trials_ptp_only` / `n_trials_dataset_only` | 2a 的 `data.artifacts` 与本报告 ptp 口径的逐试次交叉表 | 仅 2a 有；OpenBMI 无自带标记（全 0） |
| 平坦通道 `flag_flat` | $\mathrm{std}_c \le \max(10^{-6}\ \mu V,\ 0.01\times\operatorname{median}\mathrm{std})$ | 脚本默认（`flat_abs_floor_uv=1e-6`、`flat_rel=0.01`），**未定值**（见 §7） |
| 幅度异常 `flag_high_amp` / `flag_low_amp` | 对 $\log_{10}\mathrm{std}_c$ 求稳健 $z$（中位数/MAD），$z>3$ / $z<-3$ | z 阈值 `amp_z=3.0` **已定值**（FASTER ±3 口径，见 §7、§3.8）；尺度下限 `min_scale=0.05` 仍为脚本默认、**未定值** |
| 相关异常 `flag_corr_outlier` | 每通道与其余通道的 $\overline{|r|}$ 的稳健 $z$，$|z|>3$ | z 阈值 `corr_z=3.0` **已定值**（见 §7、§3.8）；`min_scale` 同上；零方差通道的相关系数按 0 计 |
| 原始取值范围 `raw_value_min_uv` / `raw_value_max_uv` | 该受试×session 全部通道、全部段的最小/最大原始值 | 用来判断数据是否被限幅 |

**聚合方式**：多个连续段（2a 每 session 6 段）时，绝对功率与 std 按**段时长加权**聚合；
`rel_*` 由聚合后的绝对功率算出；`line_peak_ratio_50hz` 按段时长加权平均；伪迹率按窗口/试次计数汇总。
逐通道明细（每个通道的 std、功率、相关性、标记、脏窗口计数）见 `quality_per_channel.csv`。

---

## 3. 结果

### 3.1 逐受试（scope=all；raw → bandpass_car）

| 数据集 | 受试 | session | 窗口伪迹率 raw→final | 试次伪迹率 raw→final | 试次数/脏试次(final) | rel(8–30) raw→final | 50Hz 峰值比 raw→final | P(total) µV² raw→final | 异常通道数 raw→final |
|---|---|---|---|---|---|---|---|---|---|
| bci2a | S01 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.243 → 0.949 | 4.35 → 0.038 | 117 → 6.67 | 0 → 0 |
| bci2a | S01 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.254 → 0.951 | 6.11 → 0.0392 | 108 → 6.23 | 0 → 0 |
| bci2a | S02 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.331 → 0.948 | 21.5 → 0.0657 | 95.6 → 3.89 | 1 → 0 |
| bci2a | S02 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.293 → 0.95 | 12.4 → 0.0905 | 224 → 4.05 | 0 → 0 |
| bci2a | S03 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.327 → 0.972 | 5.94 → 0.0487 | 168 → 11 | 0 → 1 |
| bci2a | S03 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.384 → 0.971 | 6.43 → 0.04 | 129 → 11.5 | 0 → 0 |
| bci2a | S04 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.236 → 0.962 | 23.7 → 0.129 | 96 → 5.72 | 0 → 0 |
| bci2a | S04 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.176 → 0.963 | 8.61 → 0.0455 | 160 → 6.77 | 1 → 0 |
| bci2a | S05 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.188 → 0.914 | 5.15 → 0.0504 | 82.5 → 2.36 | 0 → 0 |
| bci2a | S05 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.173 → 0.923 | 1.56e+03 → 4.52 | 116 → 2.22 | 1 → 0 |
| bci2a | S06 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.345 → 0.949 | 5.94 → 0.0669 | 171 → 16.5 | 0 → 0 |
| bci2a | S06 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.32 → 0.941 | 31 → 0.175 | 164 → 14.6 | 0 → 0 |
| bci2a | S07 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.241 → 0.955 | 206 → 0.809 | 116 → 6.06 | 2 → 0 |
| bci2a | S07 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.353 → 0.967 | 11.7 → 0.0521 | 118 → 9.85 | 2 → 1 |
| bci2a | S08 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.496 → 0.979 | 3.47 → 0.0426 | 184 → 20.1 | 0 → 0 |
| bci2a | S08 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.439 → 0.98 | 8.23 → 0.104 | 184 → 17.5 | 0 → 0 |
| bci2a | S09 | 0train | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.487 → 0.975 | 141 → 0.517 | 209 → 33.6 | 0 → 0 |
| bci2a | S09 | 1test | 0.00% → 0.00% | 0.00% → 0.00% | 144 / 0 | 0.449 → 0.971 | 24.8 → 0.0854 | 231 → 37.3 | 0 → 0 |
| openbmi | S01 | session1 | 79.60% → 2.58% | 94.00% → 8.00% | 100 / 8 | 0.0473 → 0.918 | 0.951 → 0.036 | 1.45e+03 → 27.1 | 9 → 0 |
| openbmi | S01 | session2 | 86.34% → 4.42% | 98.00% → 10.00% | 100 / 10 | 0.0561 → 0.923 | 0.975 → 0.0404 | 1.16e+03 → 28.1 | 7 → 1 |
| openbmi | S02 | session1 | 62.82% → 0.28% | 28.00% → 0.00% | 100 / 0 | 0.059 → 0.945 | 0.905 → 0.0443 | 739 → 12.7 | 10 → 1 |
| openbmi | S02 | session2 | 50.95% → 0.00% | 22.00% → 0.00% | 100 / 0 | 0.0912 → 0.949 | 0.97 → 0.0435 | 515 → 12.8 | 10 → 0 |
| openbmi | S03 | session1 | 97.91% → 0.93% | 100.00% → 3.00% | 100 / 3 | 0.0462 → 0.93 | 0.995 → 0.04 | 1.86e+03 → 43.5 | 6 → 0 |
| openbmi | S03 | session2 | 92.94% → 6.07% | 100.00% → 5.00% | 100 / 5 | 0.0649 → 0.927 | 1.05 → 0.0411 | 1.85e+03 → 57.5 | 11 → 2 |
| openbmi | S04 | session1 | 65.89% → 1.05% | 35.00% → 1.00% | 100 / 1 | 0.036 → 0.931 | 1.04 → 0.0485 | 924 → 9.65 | 6 → 0 |
| openbmi | S04 | session2 | 48.27% → 0.00% | 18.00% → 0.00% | 100 / 0 | 0.0256 → 0.95 | 1.01 → 0.0451 | 1.19e+03 → 9.74 | 6 → 0 |
| openbmi | S05 | session1 | 59.82% → 1.51% | 40.00% → 0.00% | 100 / 0 | 0.0108 → 0.92 | 1.05 → 0.0421 | 2.82e+03 → 14.9 | 8 → 3 |
| openbmi | S05 | session2 | 81.81% → 5.82% | 83.00% → 3.00% | 100 / 3 | 0.0333 → 0.916 | 1.05 → 0.0428 | 2.27e+03 → 29.2 | 6 → 0 |

（完整 40 列见 `quality_per_subject_stage.csv`；`quality_stage_delta.csv` 给出每个受试×session 的
raw 与最终阶段的差值/比值，**这些差值/比值同样是代理指标，不是 SNR 变化**。）

### 3.2 汇总（受试×session 的均值）

| 数据集 | scope | stage | 窗口伪迹率 | 试次内窗口伪迹率 | 试次伪迹率 | rel(8–30) | rel(49–51) | 50Hz 峰值比 | P(8–30) µV² | P(total) µV² | 异常通道数 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| bci2a | all | raw | 0.00% | 0.00% | 0.00% | 0.319 | 0.00997 | 116 | 49.6 | 149 | 0.389 |
| bci2a | all | notch | 0.78% | 0.15% | 0.23% | 0.321 | 9.1e-05 | 0.0776 | 49.5 | 147 | 0.333 |
| bci2a | all | bandpass | 0.00% | 0.00% | 0.00% | 0.936 | 4.55e-07 | 0.0955 | 46 | 48.8 | 0.222 |
| bci2a | all | bandpass_car | 0.00% | 0.00% | 0.00% | 0.957 | 9.19e-07 | 0.384 | 11.6 | 12 | 0.111 |
| bci2a | contract | raw | 0.00% | 0.00% | 0.00% | 0.337 | 0.0155 | 190 | 51.6 | 143 | 0.0556 |
| bci2a | contract | notch | 0.12% | 0.08% | 0.12% | 0.341 | 0.0001 | 0.109 | 51.6 | 141 | 0 |
| bci2a | contract | bandpass | 0.00% | 0.00% | 0.00% | 0.939 | 4.72e-07 | 0.131 | 48.1 | 50.9 | 0 |
| bci2a | contract | bandpass_car | 0.00% | 0.00% | 0.00% | 0.965 | 4.15e-07 | 0.413 | 11.6 | 11.9 | 1 |
| openbmi | all | raw | 72.64% | 50.60% | 61.80% | 0.047 | 0.00218 | 1 | 40.8 | 1.48e+03 | 7.9 |
| openbmi | all | notch | 72.49% | 50.50% | 61.60% | 0.0472 | 0.000614 | 0.0345 | 40.8 | 1.47e+03 | 7.9 |
| openbmi | all | bandpass | 2.46% | 1.32% | 2.80% | 0.898 | 2.35e-05 | 0.0424 | 37.8 | 41.8 | 3.2 |
| openbmi | all | bandpass_car | 2.27% | 1.40% | 3.00% | 0.931 | 1.56e-05 | 0.0424 | 22.6 | 24.5 | 0.7 |
| openbmi | contract | raw | 24.66% | 9.74% | 15.90% | 0.0571 | 0.00218 | 0.997 | 43.8 | 944 | 0.3 |
| openbmi | contract | notch | 24.42% | 9.70% | 16.10% | 0.0573 | 0.000614 | 0.0347 | 43.7 | 942 | 0.3 |
| openbmi | contract | bandpass | 0.55% | 0.42% | 0.70% | 0.917 | 1.74e-05 | 0.0426 | 40.8 | 44.3 | 0.5 |
| openbmi | contract | bandpass_car | 0.22% | 0.04% | 0.10% | 0.957 | 8.21e-06 | 0.0413 | 12.7 | 13.3 | 0.4 |

（`quality_summary.csv` 里每个指标另有 median / min / max。）

### 3.3 原始取值范围与契约命中（scope=all, stage=raw）

| 数据集 | 受试 | session | 通道数 | 契约命中 | 原始最小值 µV | 原始最大值 µV | 滑窗数 | 试次数 |
|---|---|---|---|---|---|---|---|---|
| bci2a | S01–S09 | 0train / 1test（逐行见 CSV） | 22 | 5/8 | -100 | 99.951 | 4596 | 144 |
| openbmi | S01 | session1 | 62 | 8/8 | -1177.3 | 3286.1 | 2829 | 100 |
| openbmi | S01 | session2 | 62 | 8/8 | -1742.1 | 3321.6 | 3031 | 100 |
| openbmi | S02 | session1 | 62 | 8/8 | -673.47 | 1178.7 | 2862 | 100 |
| openbmi | S02 | session2 | 62 | 8/8 | -839.33 | 786.16 | 2740 | 100 |
| openbmi | S03 | session1 | 62 | 8/8 | -955.47 | 2517.1 | 2675 | 100 |
| openbmi | S03 | session2 | 62 | 8/8 | -2214.6 | 3414.1 | 2735 | 100 |
| openbmi | S04 | session1 | 62 | 8/8 | -1216.9 | 3547 | 2762 | 100 |
| openbmi | S04 | session2 | 62 | 8/8 | -717.19 | 1915 | 2745 | 100 |
| openbmi | S05 | session1 | 62 | 8/8 | -3287.7 | 3303 | 2842 | 100 |
| openbmi | S05 | session2 | 62 | 8/8 | -3315 | 3333.4 | 2853 | 100 |

BCI IV 2a 的 18 个受试×session 取值范围**完全一致**（`-100` / `99.951`，滑窗数 4596、试次数 144 也一致），
说明该数据集的 EEG 通道被限制在约 ±100 µV 内（详见 CSV 的 `raw_value_min_uv` / `raw_value_max_uv` 两列）。

### 3.4 BCI IV 2a：数据集自带伪迹标记 vs 在线 ptp 口径（最终阶段，scope=all）

| 合计 | 试次数 | 数据集标记 | 两者都标 | 仅 ptp | 仅数据集 |
|---|---|---|---|---|---|
| 18 个受试×session | 2592 | 246 | 0 | 0 | 246 |

逐受试明细见 `quality_per_subject_stage.csv` 的 `n_trials_dataset_flagged` / `n_trials_both_flagged` /
`n_trials_ptp_only` / `n_trials_dataset_only` 四列。

### 3.5 最终阶段被标记的异常通道（scope=all）

| 数据集 | 受试 | session | 通道 | std µV | z_std | mean\|r\| | 判据 |
|---|---|---|---|---|---|---|---|
| bci2a | S03 | 0train | C2 | 1.76 | -3.04 | 0.424 | 低幅 |
| bci2a | S07 | 1test | Cz | 2.3 | -1.32 | 0.265 | 相关异常 |
| openbmi | S01 | session2 | AF8 | 9.86 | 3.84 | 0.164 | 高幅 |
| openbmi | S02 | session1 | Fp1 | 6.72 | 3.11 | 0.26 | 高幅 |
| openbmi | S03 | session2 | Fp1 | 18.6 | 4.38 | 0.193 | 高幅 |
| openbmi | S03 | session2 | Fp2 | 19.2 | 4.53 | 0.179 | 高幅 |
| openbmi | S05 | session1 | Fp1 | 6.65 | 3.05 | 0.193 | 高幅 |
| openbmi | S05 | session1 | AF7 | 7.38 | 3.57 | 0.188 | 高幅 |
| openbmi | S05 | session1 | AF8 | 7.06 | 3.34 | 0.179 | 高幅 |

**全程 0 个平坦通道**（两个数据集、四个阶段、两个 scope 都没有）。全部标记明细（含 raw/notch/bandpass
三个阶段的标记）见 `quality_per_channel.csv`。

### 3.6 图

- `fig_stage_power_artifact_all.png` / `fig_stage_power_artifact_contract.png`：
  rel(8–30)、rel(49–51)、50 Hz 峰值比、窗口级伪迹率 × 四个阶段
- `fig_stage_trial_badchannel_all.png` / `fig_stage_trial_badchannel_contract.png`：
  试次级伪迹率、被标记异常通道数、全频段绝对功率 × 四个阶段

图题一律标注「代理指标，非 SNR」。

### 3.7 正式口径（本轮定值）

**① 坏道标记的正式口径 = 最终阶段 `bandpass_car`。**
FASTER 与 PREP 的惯例都是在**滤波 / 稳健参考之后**再判坏道（坏道判据依赖通道间相关与幅度，
在原始阶段判会被慢漂移与参考方式主导；FASTER 的公开流程即「数据降采样并滤波后」再判 deviant channels）。
因此本目录中 `raw` / `notch` / `bandpass` 三个阶段的坏道标记**仅作对照**，
正式口径只取 `stage == bandpass_car` 的标记。

**② 正式报告口径**（与在线冻结契约同源，实际取值见 `run_manifest.json`）：

| 项 | 取值 |
|---|---|
| 试次段 | **4.0 s**：2a 为 `[onset + 2.0 s, onset + 6.0 s)`，OpenBMI 为 `[onset, onset + 4.0 s)` |
| 每段丢弃开头（settle） | **2.0 s**（排除因果滤波器启动瞬态；四个阶段同样丢弃，口径一致） |
| 滑窗 / 步长 | **2.0 s / 0.5 s**（冻结契约，未改动） |
| 坏道阈值 | `amp_z = 3.0`、`corr_z = 3.0`（已定值，见 §7）；`flat_abs_floor_uv` / `flat_rel` / `min_scale` 仍为脚本默认、**未定值** |

**③ 仅报告用途。** 本目录的坏道标记**只用于报告**：**不改在线链路、不删通道、不插值**。
若将来要把坏道标记用于**删除或插值通道**，必须走 `docs/MVP规格说明书.md` 第 9 节的变更流程，
不得由本证据直接推导实现。

### 3.8 坏道 z 阈值敏感性（`amp_z` = `corr_z` = 2.5 / 3.0 / 3.5）

只改 CLI 参数 `--amp-z` / `--corr-z`，其余参数与本目录原运行完全一致
（`--datasets bci2a,openbmi --no-figures`，预处理配置仍读 `configs/default.yaml`），
**未改动任何代码、默认值与在线链路**。两档敏感性运行的产物写在
`.deepworks/tmp/n1_sens_z25` 与 `.deepworks/tmp/n1_sens_z35`（**不覆盖本目录**），确切命令：

```powershell
# 工作目录：D:\校企合作项目\bci-decoder   （Windows PowerShell 5.1，不要用 &&）
D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe scripts\quality_metrics.py --datasets bci2a,openbmi --no-figures --amp-z 2.5 --corr-z 2.5 --out-dir ..\.deepworks\tmp\n1_sens_z25
D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe scripts\quality_metrics.py --datasets bci2a,openbmi --no-figures --amp-z 3.5 --corr-z 3.5 --out-dir ..\.deepworks\tmp\n1_sens_z35
```

两档均运行成功（28 个受试×session 的 `status` 全为 `ok`，各写出 224 行
`quality_per_subject_stage.csv`）。下表只统计**最终阶段 `bandpass_car`** 的坏道标记；
`z = 3.0` 一列**直接取自本目录既有 `quality_per_subject_stage.csv`**，未重跑、未改动。
完整表见 `sensitivity_badchannel_z.csv`。

| dataset | scope | z | 受试×session | n_bad_any 合计 | n_flat 合计 | n_high_amp 合计 | n_low_amp 合计 | n_corr_outlier 合计 | n_bad_any 均值 |
|---|---|---|---|---|---|---|---|---|---|
| bci2a | all | 2.5 | 18 | 19 | 0 | 3 | 9 | 7 | 1.055556 |
| bci2a | all | **3.0** | 18 | 2 | 0 | 0 | 1 | 1 | 0.111111 |
| bci2a | all | 3.5 | 18 | 0 | 0 | 0 | 0 | 0 | 0.000000 |
| bci2a | contract | 2.5 | 18 | 20 | 0 | 2 | 4 | 18 | 1.111111 |
| bci2a | contract | **3.0** | 18 | 18 | 0 | 0 | 0 | 18 | 1.000000 |
| bci2a | contract | 3.5 | 18 | 18 | 0 | 0 | 0 | 18 | 1.000000 |
| openbmi | all | 2.5 | 10 | 17 | 0 | 14 | 0 | 3 | 1.700000 |
| openbmi | all | **3.0** | 10 | 7 | 0 | 7 | 0 | 0 | 0.700000 |
| openbmi | all | 3.5 | 10 | 4 | 0 | 4 | 0 | 0 | 0.400000 |
| openbmi | contract | 2.5 | 10 | 9 | 0 | 8 | 0 | 1 | 0.900000 |
| openbmi | contract | **3.0** | 10 | 4 | 0 | 3 | 0 | 1 | 0.400000 |
| openbmi | contract | 3.5 | 10 | 1 | 0 | 1 | 0 | 0 | 0.100000 |

（合计 = 该 `dataset` × `scope` 下全部受试×session 求和；均值 = 合计 ÷ 受试×session 数。
`n_bad_any` 是「任一判据命中」的通道数，同一通道命中多个判据只计一次，故 `n_bad_any` 合计 ≤ 四个分项之和。）

**结论：标记数随 z 增大单调下降，但幅度明显——`z = 3.0` 的具体标记清单对阈值敏感，不能脱离 z 值单独引用。**

- **方向与幅度**：`scope = all` 的 `n_bad_any` 合计为 **36（z=2.5）→ 9（z=3.0）→ 4（z=3.5）**，
  其中 2a 为 19 → 2 → 0、OpenBMI 为 17 → 7 → 4。z 从 3.0 放宽到 2.5 标记数约翻 4 倍，
  从 3.0 收紧到 3.5 约减半；**变化明显，不是「3.0 附近结论稳健」**。
- **标记集合严格嵌套**：阈值只参与比较、不参与 z 的计算，三档的 `z_std` / `mean_abs_r` 数值完全一致，
  因此 `z=3.5` 的标记 ⊂ `z=3.0` 的标记 ⊂ `z=2.5` 的标记（逐通道核对过 `quality_per_channel.csv`）。
- **对阈值稳健的部分**：OpenBMI 的高幅标记以额区/前部通道（Fp1 / Fp2 / AF7 / AF8）为主
  （z=3.0 的 7 处全部落在该区域），其中 `z_std ≥ 3.5` 的 4 处（S01 session2 AF8 3.84、
  S03 session2 Fp1 4.38、S03 session2 Fp2 4.53、S05 session1 AF7 3.57）在三档下都被标记；
  `n_flat` 在三档 × 两个数据集 × 两个 scope 上**全为 0**。
- **对阈值敏感的部分**：2a 在 `scope = all` 上 z=3.5 时标记**归零**（原 2 处的判据值分别为
  `z_std = −3.04` 与相关异常，均未达 3.5），z=2.5 时增至 19 处；
  OpenBMI 在 z=2.5 时新增枕区/颞区通道（PO10 / P8 / O1 / O2 / TPP10h）与 3 处相关异常。
- **`bci2a` × `contract` 行饱和、无区分度**：三档的 `n_corr_outlier` 都是 18（每个受试×session 恰好 1 个），
  与阈值无关——与 §4 第 7 条「通道数很少时稳健 z 判别力很弱」的说明一致，**只作参考**。
- 因此：**引用本目录任何坏道数字时，必须连同 z 值与本敏感性表一起给**，不得单独引用 §3.5 的通道清单。

---

## 4. 适用边界

1. **只覆盖这两个数据集 + 本脚本口径**（滑窗 2.0 s / 0.5 s、试次段 4.0 s、每段丢弃开头 2.0 s、
   Welch 分段 4.0 s、因果 `sosfilt`）。换口径数字会变。
2. **因果滤波 ≠ 零相位滤波**：本目录的阶段结果与 `scripts/t3/*`、`scripts/m4_calibration.py`、
   `scripts/multiregion_ablation.py`（用 `sosfiltfilt`）不可直接混用、不可互相印证。
3. **跨阶段比较的 200 µV 口径有局限**：阈值是给「带通 + CAR 后」的信号定的（在线口径）。
   把它套到 raw / notch 阶段只是「同一数值阈值的对照」，因为原始阶段的峰峰值主要由慢漂移决定
   （2a 原始各通道窗口峰峰值中位数约 200 µV、OpenBMI 约 790 µV，见 `quality_per_channel.csv` 的
   `ptp_max_window_uv`），**不等于同一把尺子**。
4. **陷波阶段伪迹率有时略高于原始阶段**（2a：0.00% → 0.78%）：陷波器对基线阶跃有 50 Hz 衰减振荡瞬态，
   瞬时峰峰值可以略大于输入——单测 `tests/test_quality_metrics.py::test_notch_transient_can_increase_ptp`
   用 150 µV 阶跃验证了这一点（输出峰峰值 > 输入）。**这不是「陷波引入伪迹」**，
   是「同一阈值套在不同阶段」的口径效应 + 2a 原始数据被限幅在 ±100 µV。
5. **BCI IV 2a 的契约通道只命中 5/8**，`scope=contract` 在 2a 上**不代表**在线 8 通道的真实构成；
   OpenBMI 8/8 命中，但它是 62 通道系统，参考方式与在线设备不同。
6. **绝对功率不可跨数据集直接比**：两套数据的采集链路、参考方式、通道数都不同；CAR 本身会大幅改变幅度
   （本目录中 8–30 Hz 绝对功率在 CAR 后明显下降）。
7. **坏道阈值分两类**：`amp_z = 3.0`、`corr_z = 3.0` **已定值**（FASTER ±3 口径，见 §7）；
   `flat_abs_floor_uv=1e-6`、`flat_rel=0.01`、`min_scale=0.05` 仍为**脚本默认、未定值**。
   但**已定值不等于结论稳健**：坏道标记清单对 z 阈值敏感（§3.8：`scope=all` 合计 36 → 9 → 4），
   引用必须连同 z 值与敏感性表一起给。通道数很少时（`scope=contract` 只有 5 或 8 个通道）
   稳健 z 的判别力很弱，`contract` 行的 `n_corr_outlier` 只作参考。
8. 本报告**不引入 ICA / ASR**，**未修改在线预处理链**，**未改动 2.0 s / 0.5 s 冻结契约**。

---

## 5. 不能证明什么（必须随数字一起引用）

1. **不能证明信噪比（SNR）提升。** 没有噪声真值模型；`rel(8–30)` 上升只说明带外能量被滤除，
   而 8–30 Hz 的**绝对功率在最终阶段是下降的**。任何「SNR 提升 X%」的说法都**没有依据**。
2. **不能证明解码性能、不能证明任何准确率。** 本目录不含任何分类/解码结果；`synth` 数据只用于
   单测验证指标函数本身（红线 5、6）。
3. **不能证明「伪迹被去除」。** 200 µV 峰峰值口径只回答「窗口内峰峰值是否超阈值」；
   OpenBMI 上伪迹率从 72.6% 降到 2.3% 主要来自慢漂移/大幅低频成分被带通滤除，
   眨眼、肌电等伪迹是否被去除**无法由该指标判断**。
4. **不能证明「数据干净」。** 2a 原始阶段伪迹率为 0 是因为数据被限幅在约 ±100 µV；
   且 2a 数据集自带的 246 个伪迹标记试次，在线 ptp 口径**一个都没有标出**（交集 0）。
5. **不能把 49–51 Hz 频段功率下降解释为「线噪被抑制」。** OpenBMI 原始 50 Hz 峰值比 ≈ 1.00，
   该频段是宽带噪声底；陷波只是在平坦谱上挖了一个凹口。
6. **不能证明陷波消除了线噪。** 2a S05 1test 陷波后 50 Hz 峰值比仍为 0.72、最终阶段 4.52。
7. **不能区分「线噪残余」与「带内宽带噪声」。** 本报告没有把 49–51 Hz 的残留功率拆开，
   因此**不给出**「线噪抑制了 X%」这类结论。
8. **不能推广到真实设备 / 临床。** 两套公开数据集的采集链路与本项目现场设备不同；
   本目录不是任何形式的临床或诊断依据。
9. **不能替代人工复核。** 坏道 z 阈值虽已定值 3.0，但标记清单对阈值敏感（§3.8）；
   平坦通道阈值、伪迹阈值是否合适仍需人拍板（见第 7 节）。

---

## 6. 复现命令

环境：**标准 `.venv` 即可，本脚本不需要 mne / moabb**（数据加载只用 `scipy.io.loadmat`）。

```powershell
# 工作目录：D:\校企合作项目\bci-decoder   （Windows PowerShell 5.1，不要用 &&）

# ① 只跑本任务的单测（26 项）
D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe -m pytest -q tests\test_quality_metrics.py

# ② 全量回归
D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe -m pytest -q

# ③ 复跑本证据目录的全部数字（bci2a 9 受试 + openbmi S01–S05，约 5 分钟，前台跑完）
D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe scripts\quality_metrics.py --datasets bci2a,openbmi --out-dir ..\docs\evidence\N1_signal_quality_20261230

# ④ 只跑一个数据集 / 少量受试（调试用）
D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe scripts\quality_metrics.py --datasets bci2a --subjects 1,2 --out-dir ..\.deepworks\tmp\n1_debug --no-figures
```

- 每次运行的参数、库版本、路径与耗时写入 `run_manifest.json`；控制台输出写入 `run_log.txt`。
- 数据根目录默认取仓库根的 `.deepworks/mne_data`（脚本按自身位置推导，不依赖中文路径传参）；
  需要时用 `--data-root` 覆盖。
- **数据文件不在库内**，需自备（`.deepworks/mne_data/...`）；本脚本**不联网下载**。
  缺文件时会在 `quality_data_status.csv` 记 `status=missing` 并明确报错，不会编造数字。

---

## 7. 阈值定值与签署（阈值已定值；签署留白待签）

| 项 | 值 |
|---|---|
| 伪迹阈值 `artifact_ptp_uv` | 200 µV（**沿用在线冻结配置 `configs/default.yaml`，非本轮新定**） |
| 坏道幅度阈值 `amp_z` | **3.0（已定值）** |
| 坏道相关阈值 `corr_z` | **3.0（已定值）** |
| 坏道阈值 `flat_abs_floor_uv` / `flat_rel` / `min_scale` | ______（**留空**：保持脚本默认 `1e-6` / `0.01` / `0.05`，**未经拍板**） |
| 窗口/试次段/settle 口径是否作为正式口径 | 正式口径见 §3.7：试次段 4.0 s（2a 为 `[onset + 2.0 s, onset + 6.0 s)`、OpenBMI 为 `[onset, onset + 4.0 s)`）、每段丢弃开头 2.0 s（settle）、滑窗 2.0 s / 0.5 s；坏道标记的正式口径 = 最终阶段 `bandpass_car`（`raw` / `notch` / `bandpass` 阶段的标记仅作对照） |
| 本证据是否可对外引用 | ______（待签；当前结论：**仅内部工程证据，不得对外**） |

**`amp_z` / `corr_z` 定值 3.0 的依据**

- **FASTER**（Nolan, Whelan & Reilly, 2010）把坏道判为「与邻近通道的平均相关系数、方差、Hurst 指数三者的
  z 分数超出 **±3**」的通道
  （[补充材料](https://pmc.ncbi.nlm.nih.gov/articles/instance/5858937/bin/NIHMS942738-supplement-Supplemental_Material.docx)）。
  本脚本的 `flag_high_amp` / `flag_low_amp`（对 `log10(std)` 求稳健 z）与 `flag_corr_outlier`
  （对平均 `|r|` 求稳健 z）与该判据同族：覆盖了「幅度/方差 + 相关」两个维度，**未实现 Hurst 指数**。
- **PREP**（Bigdely-Shamlo et al., 2015）的**常见实现用 z > 5、r < 0.4** 判坏道
  （[PMC8528493](https://pmc.ncbi.nlm.nih.gov/articles/PMC8528493/)），比 FASTER 宽松得多。
- 因此 **3.0 是方法族默认、不是唯一标准**。引用本目录的坏道数字时**必须连同 §3.8 的敏感性结果一起给**，
  不得单独引用 §3.5 的通道清单。

**`flat_abs_floor_uv` / `flat_rel` / `min_scale` 保持留空的理由**

1. **无文献锚点**：这三个参数是工程防退化保护（平坦通道的绝对下限 / 相对下限、稳健 z 的尺度下限），
   FASTER 与 PREP 的公开判据里没有对应项，找不到可引用的定值依据。
2. **本批数据无区分度**：两个数据集 × 四个阶段 × 两个 scope **全程 0 个平坦通道**（§3.5），
   `flat_abs_floor_uv` / `flat_rel` 取任何合理值都不改变结果，**现在定值收益为零**。
   `min_scale` 只在 MAD 退化（尺度接近 0）时起作用，同样无文献锚点。

**阈值定值来源**：本次由 **AI 研判 + 用户授权定值**（依据见本节）。
**拍板人**：______（待签）

| 角色 | 签署 |
|---|---|
| 复核人 | ______（待签） |
| 签署人 | ______（待签） |
| 签署日期 | ______（待签） |

---

## 8. 环境

- Windows（PowerShell 5.1），工作目录 `D:\校企合作项目\bci-decoder`
- Python 3.14.7（`D:\校企合作项目\bci-decoder\.venv\Scripts\python.exe`）
- numpy 2.5.3、scipy 1.18.1、matplotlib 3.11.2（出图用）
- **未使用** mne / moabb / pyriemann；未修改 `bci_decoder/` 任何在线链路代码；
  未修改 `scripts/`、`tests/` 下其他既有文件；未执行 git 提交。
- 实际运行版本与耗时以 `run_manifest.json` 为准。
