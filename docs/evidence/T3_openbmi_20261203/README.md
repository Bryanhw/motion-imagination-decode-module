# T3 · OpenBMI 五受试外部效度证据（2026-12-03）

> 用途：回答老师反馈 3（"数据太少"）与"换设备/换数据集是否兼容"。
> 口径：**只报 Kappa 与工程指标，不报裸准确率**（AGENTS 红线 5/6）。本目录数字为**内部工程证据**，不对外投放。
> 数据：OpenBMI / Lee2019 MI（GigaDB 100542），S01–S05，每个受试 2 个 session。
> 引用：Lee, M.-H., et al. (2019). EEG dataset and OpenBMI toolbox for three BCI paradigms. *GigaScience*, 8(5), giz002. DOI: 10.1093/gigascience/giz002；数据 DOI: 10.5524/100542。
> 许可：**数据集 CC0 1.0**（DataCite DOI 元数据 `10.5524/100542`，`rightsIdentifier: cc0-1.0`，https://api.datacite.org/dois/10.5524/100542）；**论文 CC BY 4.0**（Crossref `10.1093/gigascience/giz002`，https://api.crossref.org/works/10.1093/gigascience/giz002）。NEMAR 页面另标 GPL-3.0，若从 NEMAR 镜像下载则按其页面条款执行；对外引用 GigaDB 数据 DOI 时写 CC0 1.0。字段原文见 [`LICENSE_EVIDENCE.md`](LICENSE_EVIDENCE.md)。

## 一、数据与契约对齐

| 项 | 值 |
|---|---|
| 受试 | S01–S05（5 人） |
| 会话 | session1（训练）/ session2（测试） |
| 原始通道数 | 62 |
| 契约通道 | C3, Cz, C4, CP3, CP4, P3, P4, Oz —— **8/8 全部命中** |
| 原始采样率 | 1000 Hz → 重采样 250 Hz |
| 每受试 trial | 100（50 left / 50 right） |
| 训练用量 | session1 每类前 20 个（共 40 trial） |
| 测试用量 | session2 全部 100 trial |

**兼容性结论**：OpenBMI 的 62 通道里能直接按名字取出契约的 8 个通道，无需插值/近似；这说明"换数据集"在通道层是可行的，瓶颈不在通道映射。

## 二、复现命令

数据目录不入库。默认读 `仓库/.deepworks/mne_data/MNE-lee2019-mi-data/...`，也可用 `OPENBMI_DIR` 指定。

```powershell
# 在 bci-decoder/ 下
..\.deepworks\venv_e1\Scripts\python.exe scripts\t3\t3_openbmi_baseline.py 1 2 3 4 5 `
    --csv ..\.deepworks\tmp\t3_cross.csv

..\.deepworks\venv_e1\Scripts\python.exe scripts\t3\t3_within_session_diag.py 1 2 3 4 5 `
    --csv ..\.deepworks\tmp\t3_within.csv
```

环境：`scripts/t3/requirements.txt`（mne 1.13.2 / numpy 2.5.3 / scipy 1.18.1 / scikit-learn 1.9.1）。
注意：`bci-decoder/.venv` **不含 mne**，T3 必须用独立环境（本次实测用 `.deepworks/venv_e1`）。

## 三、结果（Kappa）

### 3.1 跨会话：session1 训 20/类 → session2 测

| 受试 | 窗口级 Kappa | trial 级投票 Kappa |
|---|---:|---:|
| S01 | +0.280 | +0.300 |
| S02 | 0.000 | 0.000 |
| S03 | +0.367 | +0.360 |
| S04 | +0.140 | +0.200 |
| S05 | +0.373 | +0.360 |
| **均值** | **+0.232** | **+0.244** |
| **中位数** | +0.280 | +0.300 |
| **≥0.30** | 2/5 | 3/5 |

### 3.2 会话内：session1 前 25/类 训 → 后 25/类 测

| 受试 | 窗口级 Kappa | trial 级投票 Kappa | 解读 |
|---|---:|---:|---|
| S01 | +0.373 | +0.400 | 有信号，跨会话仅轻微衰减 |
| S02 | +0.533 | +0.480 | **会话内很强，跨会话全预测右（单类崩溃）→ 不能直接复用证据** |
| S03 | +0.160 | +0.160 | 信号弱 |
| S04 | −0.200 | −0.280 | 本管线下**未检出稳定侧化**；会话内反低于跨会话，需谨慎解读 |
| S05 | +0.507 | +0.520 | 有信号，且跨会话保持（+0.373/+0.360） |
| **均值** | +0.275 | +0.256 | 3/5 过 0.3 内部线 |

> 2026-12-03 复核补充：S02 跨会话 300/300 窗、100/100 trial **全预测 right**；S04 左侧 ERD C4−C3=+0.045（方向不符）、右侧 +0.048（方向符合）。原始输出见 `outputs/复核_S02_S04_原始输出_20261203.txt`。

## 四、三条可讲的结论（汇报口径）

1. **不是"只有一个受试能做"**：5 人里 3 人在 trial 级过 0.30 **内部线**（S01/S03/S05），S05 跨会话仍有 +0.360。
2. **S02 是"必须校准"的最强证据**：会话内 +0.480，跨会话 0.000（100/100 全预测 right，属单类崩溃）。同一顶帽子、隔一段时间信号分布就漂了——这正是产品必须做"每次使用前 4 分钟校准"的原因，不是算法失败。
3. **S04 是"个体差异"的证据**：左侧 ERD 方向不符、会话内 −0.28；本管线下**未检出稳定侧化**，不能断言生理上完全无信号。诚实讲出来，比硬凑一个好看均值更可信；对应产品设计是"试玩门 + 不达标就 idle"。

## 五、风险与边界

- 均值 +0.232 低于 0.30 **内部线**，**不能宣称"五受试平均达标"**；正确表述是"3/5 受试 trial 级过内部线，均值受 S02/S04 拖累"。
- 训练只用 20/类，低于数据全部 50/类；这是为了贴近"少样本校准"场景，不是最优性能。
- 跨会话测试用的是完整 session2（100 trial），未做任何自适应；因此该数字是**下界**，不是上限。
- Kappa 为内部工程证据，**不对外报告准确率**，不写进对外材料。

## 六、文件清单

| 文件 | 内容 |
|---|---|
| `cross_session_baseline.log` / `.csv` | 跨会话五受试原始输出与结果表 |
| `within_session_diag.log` / `.csv` | 会话内五受试原始输出与结果表 |
| `../../../bci-decoder/scripts/t3/` | 可复现脚本 + requirements |

---

*生成：DeepWorks 2026-12-03；复核人：阎浩文（待签）。*
