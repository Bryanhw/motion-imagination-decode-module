# -*- coding: utf-8 -*-
"""N2 · 校准质量门（试玩门）——把「校准跑完」升级为「质量可判定」。

背景
----
``scripts/calibrate.py`` 原本只把「跑完校准」当作成功，产出的 ``metadata.json`` 不含任何
质量结论。但已有内部证据表明**校准后仍可能不可用**（BCI IV 2a 的 S02/S05/S06 校准后 Kappa≈0；
OpenBMI S02 跨会话 100/100 全预测同一类）。本模块提供一个**可复现的校准质量门**：
产出「指标 + 判定 + 人读报告」，并让弱校准**能够被识别出来**（指标层面）。

**阈值：2 项已定值、4 项留空；判定为「可拒不可放」。**

* 已定值（依据与取舍见 ``docs/evidence/N2_calibration_gate_20261230/README.md`` §6）：
  ``min_trials_per_class = 20``；``max_majority_prediction_share = 1.0``（**严格小于**，
  即「全部预测同一类」才判不通过）。
* 留空（``None``，对应检查不参与判定）：``min_cv_kappa``、``min_minority_class_share``、
  ``max_artifact_window_rate``、``min_windows_per_class``。
* 判定规则：任一**已设阈值**的检查不通过 → ``"fail"``；否则只要还有阈值未设或指标不可得
  → ``"undetermined"``（待定）；**仅当全部阈值已设且全部检查通过**才可能 ``"pass"``。
  → 在留空项补齐之前，本门**只能拒绝、不能放行**。

门指标（全部只用**校准数据本身**）
--------------------------------
* 校准集内部交叉验证 Kappa（按 **trial 分组**划分折，CSP 只在折内训练集上 fit，杜绝折内泄漏）；
* 预测塌缩：交叉验证 out-of-fold 预测中「单一类别预测占比」与「是否全部预测同一类」；
* 类别平衡：每类 trial 数 / 窗口数与占比；
* 伪迹率：复用 ``scripts/quality_metrics.py`` 的**因果** ptp 口径
  （窗口内任一通道 ``ptp >= artifact_ptp_uv`` 判脏；阈值取自 ``configs/default.yaml``
  的 ``preprocess.artifact_ptp_uv``，**不是**本模块新定）；
* 有效样本量：trial 数 / 窗口数。

口径（必须与离线零相位脚本区分）
--------------------------------
* 预处理**复用在线** ``bci_decoder.pipeline.preprocess.Preprocessor``：
  陷波 → 带通 → CAR，**因果** ``sosfilt`` + 跨 chunk 保持 state（红线 2），trial 之间 reset；
  **禁止** ``filtfilt`` / ``sosfiltfilt``。
* 因此本模块的数字**不可**与使用 ``sosfiltfilt`` 的离线脚本
  （``scripts/t3/*``、``scripts/m4_calibration.py``、``scripts/multiregion_ablation.py``）混用。
* 滑窗 2.0 s / 步长 0.5 s 为冻结契约，本模块只读不改；窗口只在 trial 内滑动，不跨 trial 边界。
* 通道顺序即语义（红线 4）：本模块**不重排、不近似替换**任何通道，通道集合由调用方给定。

明确边界（写进证据 README，不要外传）
--------------------------------------
* 门通过 ≠ 真人可用；门不通过 ≠ 该用户永远不可用（可重采）。
* 门指标是**代理指标**，不是信噪比，也不构成任何性能结论；本模块**不产出准确率数字**
  （headline 用 Kappa / 塌缩率 / 伪迹率）。
* N1 已证：在线 200 µV 峰峰值口径在 BCI IV 2a 上一个脏窗口都标不出来（与数据集自带
  246 个伪迹标记试次交集为 0），且 2a 原始数据被限幅在约 ±100 µV —— **质量门不能只依赖 ptp 阈值**。
* ``mock`` / ``synth`` 数据只用于验证门逻辑本身，绝不可用于评估算法性能或对外报告。

用法（``bci-decoder/`` 目录下）::

    # 作为库：calibrate.py 已集成
    from calibration_gate import evaluate_gate, format_report

    # 公开数据内部证据（**只读校准集**：2a 的 T session / OpenBMI 的 session1）
    python scripts/calibration_gate.py --datasets bci2a,openbmi --out-dir ..\\docs\\evidence\\N2_calibration_gate_<YYYYMMDD>
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import gc
import json
import platform
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

# ---- 让脚本能 import 冻结契约与在线流水线（bci-decoder/ 根目录 + scripts/） ----
_SCRIPT_PATH = Path(__file__).resolve()
_BCI_ROOT = _SCRIPT_PATH.parents[1]          # .../bci-decoder
_SCRIPTS_DIR = _SCRIPT_PATH.parent           # .../bci-decoder/scripts
_REPO_ROOT = _SCRIPT_PATH.parents[2]         # 仓库根（公开数据在 .deepworks/mne_data）
for _p in (str(_BCI_ROOT), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bci_decoder.config import Config, DEFAULT_CH_NAMES  # noqa: E402
from bci_decoder.pipeline.features import CSPExtractor, build_feature_extractor  # noqa: E402
from bci_decoder.pipeline.preprocess import Preprocessor  # noqa: E402
import quality_metrics as qm  # noqa: E402  （只读复用：因果 ptp 口径的伪迹判定）

GATE_NAME = "calibration_quality_gate"
GATE_VERSION = "0.2.0"

VERDICT_UNDETERMINED = "undetermined"
VERDICT_PASS = "pass"
VERDICT_FAIL = "fail"

STATUS_PASS = "pass"
STATUS_FAIL = "fail"
STATUS_UNDETERMINED = "undetermined"

CALIBER_NOTE = (
    "预处理为在线同款因果 sosfilt（陷波→带通→CAR，trial 间 reset）；"
    "与使用 sosfiltfilt 的离线脚本（scripts/t3/*、scripts/m4_calibration.py、"
    "scripts/multiregion_ablation.py）口径不可混用。"
)
ARTIFACT_NOTE = (
    "伪迹率为窗口级 ptp 口径（因果滤波后窗口内任一通道 ptp >= artifact_ptp_uv 判脏），"
    "复用 scripts/quality_metrics.py 的 artifact_flags；注意在线引擎的 is_clean 是按 chunk 判定的，"
    "两者不是同一个粒度。N1 已证该口径在 BCI IV 2a 上标不出脏窗口（数据被限幅在约 ±100 µV）。"
)


# ==========================================================================
# 1) 阈值（**本轮全部留空，待人工拍板**）
# ==========================================================================
@dataclass
class GateThresholds:
    """质量门阈值。**2 项已定值、4 项留空（留空项的检查不参与判定）。**

    ================================  ====================  ==========================
    字段                              通过条件              本轮取值
    ================================  ====================  ==========================
    ``min_cv_kappa``                  CV Kappa >= 该值       ``None``（留空）
    ``max_majority_prediction_share`` 最多类占比 **<** 该值    ``1.0``（只拦完全塌缩）
    ``min_minority_class_share``      最小类占比 >= 该值     ``None``（留空，冗余）
    ``max_artifact_window_rate``      脏窗口比例 <= 该值     ``None``（留空）
    ``min_trials_per_class``          每类 trial 数 >= 该值  ``20``（已定值）
    ``min_windows_per_class``         每类窗口数 >= 该值     ``None``（留空）
    ================================  ====================  ==========================

    定值与留空的取舍理由见证据 README §6。阈值与 ``GATE_VERSION`` 绑定：
    任何改动都必须同时更新证据目录的阈值记录（依据 / 拍板人 / 日期）。
    """

    min_cv_kappa: Optional[float] = None
    max_majority_prediction_share: Optional[float] = 1.0
    min_minority_class_share: Optional[float] = None
    max_artifact_window_rate: Optional[float] = None
    min_trials_per_class: Optional[int] = 20
    min_windows_per_class: Optional[int] = None

    def as_dict(self) -> Dict[str, Optional[float]]:
        return {k: (None if v is None else v) for k, v in dataclasses.asdict(self).items()}

    def unset_fields(self) -> List[str]:
        return [k for k, v in dataclasses.asdict(self).items() if v is None]

    def all_set(self) -> bool:
        return not self.unset_fields()


# ==========================================================================
# 2) 纯 numpy / scipy / sklearn 的门逻辑
# ==========================================================================
def _jsonable(obj):
    """把 numpy 标量/数组转成可 json.dump 的原生类型。"""
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _jsonable(obj.tolist())
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return None if not np.isfinite(v) else v
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, float):
        return None if not np.isfinite(obj) else obj
    return obj


def preprocess_trials(trials: Sequence[np.ndarray], cfg: Config) -> List[np.ndarray]:
    """对每个 trial 独立跑一遍**在线同款**因果预处理（陷波 → 带通 → CAR），trial 之间 reset。

    与 ``scripts/bootstrap_demo.extract_features`` 的口径一致（训练/推理一致）。
    **禁止** filtfilt / sosfiltfilt：在线链路是因果的，门指标必须同口径（红线 2）。
    """
    n_ch = int(np.asarray(trials[0]).shape[0])
    pre = Preprocessor(cfg.preprocess, n_ch, cfg.source.sfreq)
    out: List[np.ndarray] = []
    for tr in trials:
        clean, _ = pre.process(np.asarray(tr, dtype=np.float64))
        out.append(clean)
        pre.reset()
    return out


def trial_windows(
    clean_trials: Sequence[np.ndarray], window: int, step: int
) -> Tuple[np.ndarray, np.ndarray, List[int]]:
    """把每个（已因果预处理的）trial 切成滑窗。窗口不跨 trial 边界。

    返回 (windows (n_win, n_ch, window), trial_idx (n_win,), skipped_trials)。
    """
    wins: List[np.ndarray] = []
    tidx: List[int] = []
    skipped: List[int] = []
    for k, tr in enumerate(clean_trials):
        starts = qm.sliding_starts(int(tr.shape[1]), window, step)
        if starts.size == 0:
            skipped.append(k)
            continue
        for s in starts:
            wins.append(tr[:, s : s + window])
            tidx.append(k)
    if not wins:
        return np.zeros((0, 0, 0)), np.zeros(0, dtype=int), skipped
    return np.stack(wins), np.asarray(tidx, dtype=int), skipped


def artifact_metrics(
    clean_trials: Sequence[np.ndarray],
    usable_trials: Sequence[int],
    window: int,
    step: int,
    threshold_uv: float,
) -> Dict[str, object]:
    """窗口级 / 试次级伪迹统计（**复用 quality_metrics 的因果 ptp 口径**）。"""
    ptps: List[np.ndarray] = []
    per_trial: List[np.ndarray] = []
    for k in usable_trials:
        tr = clean_trials[k]
        starts = qm.sliding_starts(int(tr.shape[1]), window, step)
        p = qm.window_ptp(tr, window, step, starts)      # (n_win_k, n_ch)
        ptps.append(p)
        per_trial.append(p)
    if not ptps:
        return {
            "threshold_uv": float(threshold_uv),
            "n_windows": 0, "n_dirty_windows": 0, "dirty_window_rate": None,
            "n_trials": 0, "n_dirty_trials": 0, "dirty_trial_rate": None,
            "all_windows_dirty": False, "max_window_ptp_uv": None,
        }
    all_ptp = np.concatenate(ptps, axis=0)
    rate = qm.artifact_rate(all_ptp, float(threshold_uv))
    flags = qm.artifact_flags(all_ptp, float(threshold_uv))
    n_dirty_trials = 0
    for p in per_trial:
        f = qm.artifact_flags(p, float(threshold_uv))
        n_dirty_trials += int(bool(np.any(f)))
    n_trials = len(per_trial)
    return {
        "threshold_uv": float(threshold_uv),
        "n_windows": int(rate["n_windows"]),
        "n_dirty_windows": int(rate["n_dirty"]),
        "dirty_window_rate": float(rate["rate"]),
        "n_trials": int(n_trials),
        "n_dirty_trials": int(n_dirty_trials),
        "dirty_trial_rate": float(n_dirty_trials / n_trials) if n_trials else None,
        "all_windows_dirty": bool(rate["n_windows"] > 0 and rate["n_dirty"] == rate["n_windows"]),
        "max_window_ptp_uv": float(np.max(all_ptp)) if all_ptp.size else None,
    }


def collapse_metrics(y_true: Sequence, y_pred: Sequence, classes: Sequence) -> Dict[str, object]:
    """预测塌缩：单一类别预测占比 / 是否全部预测同一类。"""
    y_pred = np.asarray(y_pred)
    n = int(y_pred.size)
    if n == 0:
        return {
            "n_predictions": 0, "prediction_counts": {}, "majority_prediction_share": None,
            "all_same_class": None, "n_predicted_classes": 0,
        }
    counts = {str(c): int(np.sum(y_pred == c)) for c in classes}
    present = [c for c in classes if counts[str(c)] > 0]
    majority = max(counts.values()) if counts else 0
    return {
        "n_predictions": n,
        "prediction_counts": counts,
        "majority_prediction_share": float(majority / n),
        "all_same_class": bool(len(present) <= 1),
        "n_predicted_classes": int(len(present)),
    }


def _kappa(y_true: Sequence, y_pred: Sequence, classes: Sequence) -> Optional[float]:
    from sklearn.metrics import cohen_kappa_score

    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    if y_true.size == 0:
        return None
    if np.unique(y_true).size < 2 and np.unique(y_pred).size < 2:
        # 两边都只有同一类：Kappa 无定义（sklearn 会给 nan），如实记为 None
        return None
    k = float(cohen_kappa_score(y_true, y_pred, labels=list(classes)))
    return None if not np.isfinite(k) else k


def _build_extractor(cfg: Config):
    """与 bootstrap_demo.extract_features 一致：训练阶段总是从零学习（忽略已训练 model_path）。"""
    fcfg = dataclasses.replace(cfg.features, model_path="")
    return build_feature_extractor(fcfg, cfg.source.sfreq)


def _transform_all(extractor, windows: np.ndarray) -> np.ndarray:
    return np.asarray([extractor.transform(w) for w in windows])


def internal_cv(
    windows: np.ndarray,
    y_win: np.ndarray,
    trial_idx: np.ndarray,
    y_trial: np.ndarray,
    cfg: Config,
    cv_folds: int = 5,
    random_state: int = 0,
    estimator_factory=None,
) -> Dict[str, object]:
    """校准集**内部**交叉验证（按 trial 分组划分折；**不使用任何测试集**）。

    * 每一折：CSP（若有状态特征）只在**该折训练窗口**上 fit，再 transform 训练/验证窗口，
      最后在训练特征上 fit ``StandardScaler + LDA``；
    * 汇报 pooled out-of-fold 窗口级 Kappa、各折 Kappa、预测塌缩；
    * 任何一折失败（如数值奇异）→ 整个 CV 记为不可用并写明原因，**不编造数字**。

    ``estimator_factory``：**仅供单测注入**（例如「恒定预测同一类」的桩分类器，
    用来验证门对塌缩的识别能力）。默认 ``None`` → 真实链路 ``StandardScaler + LDA``。
    """
    from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
    from sklearn.model_selection import StratifiedKFold
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    classes = [c for c in np.unique(y_trial)]
    out: Dict[str, object] = {
        "available": False,
        "reason": None,
        "degenerate_features": False,
        "n_folds_requested": int(cv_folds),
        "n_folds_used": 0,
        "split_unit": "trial（同一 trial 的全部窗口必在同一折）",
        "kappa_pooled_window": None,
        "kappa_per_fold": [],
        "kappa_fold_mean": None,
        "kappa_fold_std": None,
        "n_oof_windows": 0,
        "window_level": None,
        "trial_level": None,
    }

    if len(classes) < 2:
        out["reason"] = f"校准集只有 {len(classes)} 个类别，无法做内部交叉验证"
        return out

    counts = {c: int(np.sum(y_trial == c)) for c in classes}
    min_count = min(counts.values())
    n_splits = int(min(int(cv_folds), min_count))
    if n_splits < 2:
        out["reason"] = f"最小类 trial 数={min_count}，不足 2 折，无法做内部交叉验证"
        return out

    skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=int(random_state))
    trial_ids = np.arange(len(y_trial))

    y_win_arr = np.asarray(y_win)
    # out-of-fold 预测必须与 y_true **同 dtype**：sklearn 的 type_of_target 对
    # 「int 标签 + object 预测」会直接报 "mix of binary and unknown targets"。
    oof_pred = np.empty(len(y_win_arr), dtype=y_win_arr.dtype)
    oof_filled = np.zeros(len(y_win_arr), dtype=bool)
    fold_kappas: List[Optional[float]] = []

    try:
        for train_t, test_t in skf.split(trial_ids, y_trial):
            train_mask = np.isin(trial_idx, train_t)
            test_mask = np.isin(trial_idx, test_t)
            if not np.any(test_mask) or not np.any(train_mask):
                continue
            ex = _build_extractor(cfg)
            if isinstance(ex, CSPExtractor):
                ex.fit(windows[train_mask], y_win_arr[train_mask])
            f_tr = _transform_all(ex, windows[train_mask])
            f_te = _transform_all(ex, windows[test_mask])
            if not np.any(np.ptp(np.asarray(f_tr, dtype=np.float64), axis=0) > 0):
                out["reason"] = (
                    "折内训练特征在全部维度上都是常数（校准数据不含任何可分信息），"
                    "线性分类器无法拟合；内部交叉验证不可用"
                )
                out["degenerate_features"] = True
                return out
            pipe = (estimator_factory() if estimator_factory is not None
                    else Pipeline([("scaler", StandardScaler()),
                                   ("lda", LinearDiscriminantAnalysis())]))
            pipe.fit(f_tr, y_win_arr[train_mask])
            pred = pipe.predict(f_te)
            oof_pred[test_mask] = np.asarray(pred).astype(oof_pred.dtype, copy=False)
            oof_filled[test_mask] = True
            fold_kappas.append(_kappa(y_win_arr[test_mask], pred, classes))
    except Exception as exc:  # 数值/形状问题：如实记录，不编造
        out["reason"] = f"内部交叉验证失败：{type(exc).__name__}: {exc}"
        return out

    if not np.all(oof_filled):
        out["reason"] = "部分窗口没有被任何一折覆盖（划分异常），CV 结果作废"
        return out

    y_true = y_win_arr
    y_pred = np.asarray(oof_pred)
    k_pooled = _kappa(y_true, y_pred, classes)
    fk = [k for k in fold_kappas if k is not None]

    out.update({
        "available": True,
        "reason": None,
        "n_folds_used": int(n_splits),
        "kappa_pooled_window": k_pooled,
        "kappa_per_fold": [None if k is None else float(k) for k in fold_kappas],
        "kappa_fold_mean": float(np.mean(fk)) if fk else None,
        "kappa_fold_std": float(np.std(fk)) if fk else None,
        "n_oof_windows": int(len(y_true)),
        "window_level": collapse_metrics(y_true, y_pred, classes),
    })

    # trial 级：同一 trial 内窗口预测多数投票
    trial_pred: List[object] = []
    trial_true: List[object] = []
    for k in np.unique(trial_idx):
        m = trial_idx == k
        p = y_pred[m]
        vals, cnt = np.unique(p, return_counts=True)
        trial_pred.append(vals[int(np.argmax(cnt))])
        trial_true.append(y_trial[k])
    out["trial_level"] = {
        "n_trials": int(len(trial_true)),
        "kappa_pooled_trial_vote": _kappa(trial_true, trial_pred, classes),
        **collapse_metrics(trial_true, trial_pred, classes),
    }
    return out


def _check(name: str, metric: str, value, threshold, comparison: str, note: str = "") -> Dict[str, object]:
    """单项检查。阈值未设定 → undetermined（**不判通过也不判拒绝**）。"""
    if threshold is None:
        status = STATUS_UNDETERMINED
    elif value is None:
        status = STATUS_UNDETERMINED      # 阈值已设但指标不可得 → 无法判定
    else:
        v = float(value)
        t = float(threshold)
        if comparison == ">=":
            ok = v >= t
        elif comparison == "<=":
            ok = v <= t
        elif comparison == "<":
            ok = v < t
        elif comparison == ">":
            ok = v > t
        else:
            raise ValueError(f"未知比较方向：{comparison}")
        status = STATUS_PASS if ok else STATUS_FAIL
    return {
        "name": name,
        "metric": metric,
        "value": (None if value is None else float(value)),
        "threshold": (None if threshold is None else float(threshold)),
        "comparison": comparison,
        "status": status,
        "note": note,
    }


def evaluate_gate(
    trials: Sequence[np.ndarray],
    labels: Sequence,
    cfg: Optional[Config] = None,
    thresholds: Optional[GateThresholds] = None,
    *,
    cv_folds: int = 5,
    random_state: int = 0,
    data_source: str = "unknown",
    estimator_factory=None,
) -> Dict[str, object]:
    """对一次校准数据跑质量门，返回结构化结果（指标 + checks + verdict + 使用的阈值）。

    参数
    ----
    trials : 每个元素形状 (n_ch, n_t)，单位 µV；**顺序即语义**，本函数不重排通道。
    labels : 长度 = trial 数。
    cfg : 在线配置（提供 sfreq / preprocess / features / window）。缺省用 ``Config()``。
    thresholds : :class:`GateThresholds`；缺省全 ``None``（未拍板）。
    data_source : 仅作记录（``synth`` / ``real`` / 公开数据集名），不影响判定。
    estimator_factory : **仅供单测注入**（默认 ``None`` → 真实 ``StandardScaler + LDA``）。

    返回
    ----
    dict（可直接 json.dump）：``thresholds``（未设的显式为 ``null``）、``metrics``、
    ``checks``、``verdict``、``verdict_reason``、``flags``、``notes``、``caliber``。
    """
    cfg = cfg or Config()
    thresholds = thresholds or GateThresholds()

    labels = np.asarray(labels)
    if labels.ndim != 1:
        raise ValueError(f"labels 必须是一维数组，当前 shape={labels.shape}")
    if len(trials) != len(labels):
        raise ValueError(f"trials 数({len(trials)}) 与 labels 数({len(labels)}) 不一致")
    if len(trials) == 0:
        raise ValueError("trials 为空，无法评估质量门")
    for i, tr in enumerate(trials):
        a = np.asarray(tr)
        if a.ndim != 2:
            raise ValueError(f"trials[{i}] 必须是二维 (n_ch, n_t)，当前 shape={a.shape}")
        if a.shape[0] != np.asarray(trials[0]).shape[0]:
            raise ValueError(
                f"trials[{i}] 通道数 {a.shape[0]} 与 trials[0] 的 "
                f"{np.asarray(trials[0]).shape[0]} 不一致（通道顺序即语义，禁止错位）"
            )

    n_ch = int(np.asarray(trials[0]).shape[0])
    window = cfg.window_samples()
    step = cfg.step_samples()

    clean = preprocess_trials(trials, cfg)
    windows, trial_idx, skipped = trial_windows(clean, window, step)

    usable = [k for k in range(len(trials)) if k not in set(skipped)]
    y_trial = labels[usable]
    y_win = labels[trial_idx] if windows.size else np.asarray([], dtype=object)

    # ---- 类别平衡 / 有效样本量 ----
    classes = [c for c in np.unique(y_trial)] if y_trial.size else []
    class_counts = {str(c): int(np.sum(y_trial == c)) for c in classes}
    n_trials_usable = int(len(usable))
    class_shares = {k: (v / n_trials_usable if n_trials_usable else None)
                    for k, v in class_counts.items()}
    window_counts = {str(c): int(np.sum(y_win == c)) for c in classes}
    min_class_count = min(class_counts.values()) if class_counts else 0
    min_class_share = (min_class_count / n_trials_usable) if n_trials_usable else None
    min_window_count = min(window_counts.values()) if window_counts else 0

    balance = {
        "n_classes": int(len(classes)),
        "classes": [str(c) for c in classes],
        "class_trial_counts": class_counts,
        "class_trial_shares": class_shares,
        "min_class_trial_count": int(min_class_count),
        "min_class_trial_share": min_class_share,
        "class_window_counts": window_counts,
        "min_class_window_count": int(min_window_count),
    }
    effective = {
        "n_trials_input": int(len(trials)),
        "n_trials_usable": n_trials_usable,
        "n_trials_skipped_too_short": int(len(skipped)),
        "n_windows": int(windows.shape[0]) if windows.size else 0,
        "windows_per_trial": (float(windows.shape[0] / n_trials_usable) if n_trials_usable else None),
        "window_samples": int(window),
        "step_samples": int(step),
    }

    artifact = artifact_metrics(clean, usable, window, step, float(cfg.preprocess.artifact_ptp_uv))

    if windows.size and n_trials_usable:
        cv = internal_cv(windows, y_win, trial_idx, y_trial, cfg,
                         cv_folds=cv_folds, random_state=random_state,
                         estimator_factory=estimator_factory)
    else:
        cv = {
            "available": False,
            "reason": "没有任何可用窗口（trial 短于滑窗长度），无法做内部交叉验证",
            "degenerate_features": False,
            "n_folds_requested": int(cv_folds), "n_folds_used": 0,
            "split_unit": "trial（同一 trial 的全部窗口必在同一折）",
            "kappa_pooled_window": None, "kappa_per_fold": [],
            "kappa_fold_mean": None, "kappa_fold_std": None,
            "n_oof_windows": 0, "window_level": None, "trial_level": None,
        }

    # ---- 塌缩指标（取窗口级 out-of-fold 预测） ----
    win_level = cv.get("window_level") or {}
    majority_share = win_level.get("majority_prediction_share")
    all_same = win_level.get("all_same_class")

    metrics = {
        "class_balance": balance,
        "effective_sample": effective,
        "artifact": artifact,
        "cv": cv,
        "collapse": {
            "window_level_majority_prediction_share": majority_share,
            "window_level_all_same_class": all_same,
            "trial_level_majority_prediction_share":
                (cv.get("trial_level") or {}).get("majority_prediction_share"),
            "trial_level_all_same_class":
                (cv.get("trial_level") or {}).get("all_same_class"),
        },
    }

    checks = [
        _check("cv_kappa", "cv.kappa_pooled_window", cv.get("kappa_pooled_window"),
               thresholds.min_cv_kappa, ">=",
               "校准集内部交叉验证 Kappa（仅校准数据内部划分，未使用任何测试集）"),
        _check("prediction_collapse", "collapse.window_level_majority_prediction_share",
               majority_share, thresholds.max_majority_prediction_share, "<",
               "CV out-of-fold 窗口预测中最多类占比；**严格小于**阈值——阈值 1.0 表示"
               "「只有全部预测同一类（完全塌缩）才判不通过」"),
        _check("class_balance", "class_balance.min_class_trial_share",
               min_class_share, thresholds.min_minority_class_share, ">=",
               "校准集中最小类 trial 占比"),
        _check("artifact_rate", "artifact.dirty_window_rate",
               artifact.get("dirty_window_rate"), thresholds.max_artifact_window_rate, "<=",
               f"窗口级伪迹率（因果 ptp >= {float(cfg.preprocess.artifact_ptp_uv)} µV 判脏）"),
        _check("trials_per_class", "class_balance.min_class_trial_count",
               min_class_count, thresholds.min_trials_per_class, ">=",
               "每类可用 trial 数（有效样本量）"),
        _check("windows_per_class", "class_balance.min_class_window_count",
               min_window_count, thresholds.min_windows_per_class, ">=",
               "每类窗口数（有效样本量）"),
    ]

    flags: List[str] = []
    if len(classes) < 2:
        flags.append("single_class_calibration_set")
    if not cv.get("available"):
        flags.append("cv_unavailable")
    if cv.get("degenerate_features"):
        flags.append("degenerate_constant_features")
    if artifact.get("all_windows_dirty"):
        flags.append("all_windows_dirty")
    if all_same is True:
        flags.append("all_predictions_same_class")
    if skipped:
        flags.append("some_trials_too_short_for_window")

    unset = thresholds.unset_fields()
    failed = [c["name"] for c in checks if c["status"] == STATUS_FAIL]
    pending = [c["name"] for c in checks if c["status"] == STATUS_UNDETERMINED]
    if failed:
        # 「可拒不可放」：已设阈值的检查不通过即可判 fail，不必等所有阈值齐备。
        verdict = VERDICT_FAIL
        verdict_reason = "已设阈值的检查未通过：" + ", ".join(failed)
        if unset:
            verdict_reason += "（另有阈值未设定：" + ", ".join(unset) + "，其检查不参与判定）"
    elif pending:
        verdict = VERDICT_UNDETERMINED
        if unset:
            verdict_reason = (
                "下列阈值未设定，对应检查不参与判定：" + ", ".join(unset)
                + "；无已设阈值检查失败，判定待定——本门当前**只拒不放**（不得判 pass）。"
            )
        else:
            verdict_reason = "阈值齐备，但下列指标不可得，无法判定：" + ", ".join(pending)
    else:
        verdict = VERDICT_PASS
        verdict_reason = "阈值齐备且全部检查通过"

    notes = [CALIBER_NOTE, ARTIFACT_NOTE,
             "门指标为代理指标，不是信噪比；本结果不含任何准确率数字。"]
    if data_source == "synth":
        notes.append("数据来源=synth：仅用于验证门逻辑本身，绝不可用于评估算法性能或对外报告。")

    return _jsonable({
        "gate": GATE_NAME,
        "gate_version": GATE_VERSION,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "data_source": str(data_source),
        "thresholds": thresholds.as_dict(),
        "thresholds_all_set": bool(thresholds.all_set()),
        "metrics": metrics,
        "checks": checks,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "flags": flags,
        "notes": notes,
        "caliber": {
            "sfreq": float(cfg.source.sfreq),
            "window_seconds": float(cfg.window.window_seconds),
            "step_seconds": float(cfg.window.step_seconds),
            "artifact_ptp_uv": float(cfg.preprocess.artifact_ptp_uv),
            "preprocess": dataclasses.asdict(cfg.preprocess),
            "features_kind": str(cfg.features.kind),
            "n_channels": n_ch,
            "ch_names": list(cfg.source.ch_names),
            "contract_ch_names": list(DEFAULT_CH_NAMES),
            "cv_folds": int(cv_folds),
            "random_state": int(random_state),
            "preprocessing": "在线同款因果 sosfilt（Preprocessor），trial 间 reset；未使用 filtfilt",
        },
    })


def _fmt_num(v, nd: int = 3) -> str:
    if v is None:
        return "n/a"
    return f"{float(v):.{nd}f}"


def format_report(result: Dict[str, object]) -> str:
    """人读摘要（简体中文）。有阈值未设定时必须明确打印「本门当前只拒不放」。"""
    m = result["metrics"]
    bal = m["class_balance"]
    eff = m["effective_sample"]
    art = m["artifact"]
    cv = m["cv"]
    col = m["collapse"]

    lines: List[str] = []
    lines.append(f"[quality-gate] 校准质量门（试玩门）· 判定 = {result['verdict']}")
    if not result["thresholds_all_set"]:
        lines.append("[quality-gate] 部分阈值未设定，本门当前只拒不放（可判 fail，不判 pass）")
    lines.append(f"[quality-gate] 判定说明：{result['verdict_reason']}")
    lines.append(
        f"[quality-gate] 样本：{eff['n_trials_usable']} trial / {eff['n_windows']} 窗口"
        f"（输入 {eff['n_trials_input']} trial，过短被跳过 {eff['n_trials_skipped_too_short']}）"
    )
    counts = ", ".join(f"{k}={v}" for k, v in bal["class_trial_counts"].items()) or "无"
    lines.append(
        f"[quality-gate] 类别平衡：{bal['n_classes']} 类（{counts}）；"
        f"最小类占比={_fmt_num(bal['min_class_trial_share'])}；"
        f"最小类窗口数={bal['min_class_window_count']}"
    )
    lines.append(
        f"[quality-gate] 伪迹率（因果 ptp >= {art['threshold_uv']} µV）："
        f"窗口 {art['n_dirty_windows']}/{art['n_windows']} = {_fmt_num(art['dirty_window_rate'])}；"
        f"试次 {art['n_dirty_trials']}/{art['n_trials']} = {_fmt_num(art['dirty_trial_rate'])}"
    )
    if cv.get("available"):
        folds = ", ".join("n/a" if k is None else f"{k:+.3f}" for k in cv["kappa_per_fold"])
        lines.append(
            f"[quality-gate] 校准集内部 {cv['n_folds_used']} 折 CV（仅校准数据）："
            f"Kappa(窗口级 pooled)={_fmt_num(cv['kappa_pooled_window'])}；各折=[{folds}]；"
            f"trial 级投票 Kappa={_fmt_num((cv.get('trial_level') or {}).get('kappa_pooled_trial_vote'))}"
        )
    else:
        lines.append(f"[quality-gate] 校准集内部 CV 不可用：{cv.get('reason')}")
    lines.append(
        f"[quality-gate] 预测塌缩：窗口级最多类预测占比="
        f"{_fmt_num(col['window_level_majority_prediction_share'])}；"
        f"是否全部预测同一类={col['window_level_all_same_class']}"
    )
    if result["flags"]:
        lines.append("[quality-gate] 事实标记（非判定）：" + ", ".join(result["flags"]))
    for c in result["checks"]:
        thr = "未设定" if c["threshold"] is None else f"{c['comparison']} {c['threshold']}"
        lines.append(
            f"[quality-gate]   - {c['name']}: 值={_fmt_num(c['value'])} 阈值={thr} → {c['status']}"
        )
    return "\n".join(lines)


# ==========================================================================
# 3) 公开数据加载（**隔离在此**：只读校准集，测试集一律不碰）
# ==========================================================================
def _assert_calibration_only(path: Path) -> None:
    """硬性防泄漏：拒绝加载任何测试集文件（2a 的 E session / OpenBMI 的 session2）。"""
    name = path.name.lower()
    if name.endswith("e.mat") or "sess02" in name or "session2" in str(path).lower():
        raise ValueError(
            f"质量门只允许使用校准集，拒绝加载测试集文件：{path}"
            "（2a 的 E session / OpenBMI 的 session2 不得用于计算或调整门指标）"
        )


def load_bci2a_calibration(
    path: Path, n_per_class: int = 20, cfg: Optional[Config] = None
) -> Tuple[List[np.ndarray], np.ndarray, Dict[str, object]]:
    """BCI IV 2a 校准集（T session = ``0train``）每类前 N 个 trial。

    * 试次段 = ``[onset + 2.0 s, onset + 6.0 s)``（与 N1 ``quality_metrics`` 一致）；
    * 只取 ``y ∈ {1, 2}``（left / right hand）；
    * 通道 = 契约 8 通道中**按名字命中**的子集，顺序严格保持契约顺序（红线 4，不近似替换）；
      2a 只命中 5 个（C3, Cz, C4, CP3, CP4），CAR 在命中子集上计算。
    """
    path = Path(path)
    _assert_calibration_only(path)
    if not path.is_file():
        raise FileNotFoundError(f"BCI IV 2a 校准集文件不存在：{path}")
    cfg = cfg or Config()
    segs = qm.load_bci2a_file(path)
    sfreq = float(segs[0].sfreq)
    hits = [c for c in DEFAULT_CH_NAMES if c in segs[0].ch_names]
    if not hits:
        raise ValueError(f"{path.name}: 契约通道一个都没命中，无法评估")
    trial_len = int(round(qm.TRIAL_SECONDS * sfreq))
    offset = int(round(qm.BCI2A_TRIAL_OFFSET_SECONDS * sfreq))

    trials: List[np.ndarray] = []
    labels: List[int] = []
    per_class: Dict[int, int] = {}
    for seg in segs:
        idx = [seg.ch_names.index(c) for c in hits]
        for on, y in zip(seg.onsets, seg.labels):
            if int(y) not in qm.BCI2A_LEFT_RIGHT:
                continue
            if per_class.get(int(y), 0) >= int(n_per_class):
                continue
            s = int(on) + offset
            e = s + trial_len
            if s < 0 or e > seg.x.shape[1]:
                continue
            trials.append(np.ascontiguousarray(seg.x[idx, s:e]))
            labels.append(int(y))
            per_class[int(y)] = per_class.get(int(y), 0) + 1
    del segs
    gc.collect()
    info = {
        "dataset": "bci2a",
        "path": str(path),
        "session": "0train（校准集；未使用 1test/E session）",
        "sfreq": sfreq,
        "ch_names": hits,
        "n_contract_hits": len(hits),
        "n_per_class_requested": int(n_per_class),
        "class_counts": {str(k): v for k, v in sorted(per_class.items())},
        "trial_segment": "[onset+2.0s, onset+6.0s)",
        "label_map": {"1": "left", "2": "right"},
    }
    return trials, np.asarray(labels), info


def load_openbmi_calibration(
    path: Path, n_per_class: int = 20, cfg: Optional[Config] = None
) -> Tuple[List[np.ndarray], np.ndarray, Dict[str, object]]:
    """OpenBMI（Lee2019 MI）校准集（session1）每类前 N 个 trial。

    * 1000 Hz → 用 ``scipy.signal.resample_poly`` 重采样到 250 Hz（不经 mne）；
    * 试次段 = ``[onset, onset + 4.0 s)``；
    * 只取 ``y_dec ∈ {1, 2}``（right=1, left=2，与 ``scripts/t3`` 一致）；
    * 契约 8 通道 8/8 命中，顺序严格按契约（红线 4）。
    """
    from scipy.io import loadmat
    from scipy.signal import resample_poly

    path = Path(path)
    _assert_calibration_only(path)
    if not path.is_file():
        raise FileNotFoundError(f"OpenBMI 校准集文件不存在：{path}")
    cfg = cfg or Config()
    target = float(cfg.source.sfreq)

    mat = loadmat(str(path), variable_names=["EEG_MI_train"], squeeze_me=False)
    st = mat["EEG_MI_train"]
    fs = float(np.ravel(st["fs"][0, 0])[0])
    t = np.ravel(st["t"][0, 0]).astype(int) - 1          # 1-indexed → 0-indexed
    y = np.ravel(st["y_dec"][0, 0]).astype(int)
    ch = [str(np.squeeze(c).item()) for c in np.ravel(st["chan"][0, 0])]
    hits = [c for c in DEFAULT_CH_NAMES if c in ch]
    if len(hits) != len(DEFAULT_CH_NAMES):
        raise ValueError(f"{path.name}: 契约通道命中 {len(hits)}/8（{hits}），不做近似替换，直接拒绝")
    picks = [ch.index(c) for c in hits]
    x_all = st["x"][0, 0]
    n_samples_raw = int(x_all.shape[0])

    # 只取需要的试次范围（前后各留 2 s 余量），避免对整段 62 通道做重采样
    keep_idx: List[int] = []
    per_class: Dict[int, int] = {}
    for i, lab in enumerate(y):
        if int(lab) not in qm.OPENBMI_LEFT_RIGHT:
            continue
        if per_class.get(int(lab), 0) >= int(n_per_class):
            continue
        keep_idx.append(i)
        per_class[int(lab)] = per_class.get(int(lab), 0) + 1
    if not keep_idx:
        raise ValueError(f"{path.name}: 没有可用的 left/right 试次")

    trial_len_raw = int(round(qm.TRIAL_SECONDS * fs))
    pad = int(round(2.0 * fs))
    lo = max(0, int(t[min(keep_idx)]) - pad)
    hi = min(n_samples_raw, int(t[max(keep_idx)]) + trial_len_raw + pad)
    x = np.asarray(x_all[lo:hi, :], dtype=np.float64)[:, picks]      # (n_t, 8)
    del x_all, st, mat
    gc.collect()

    up, down = int(round(target)), int(round(fs))
    g = int(np.gcd(up, down))
    up, down = up // g, down // g
    x = resample_poly(x, up, down, axis=0)                            # (n_t', 8)
    scale = float(target) / fs

    trial_len = int(round(qm.TRIAL_SECONDS * target))
    trials: List[np.ndarray] = []
    labels: List[int] = []
    for i in keep_idx:
        s = int(round((int(t[i]) - lo) * scale))
        e = s + trial_len
        if s < 0 or e > x.shape[0]:
            continue
        trials.append(np.ascontiguousarray(x[s:e].T))                 # (8, n_t)
        labels.append(int(y[i]))

    info = {
        "dataset": "openbmi",
        "path": str(path),
        "session": "session1（校准集；未使用 session2 测试集）",
        "sfreq_raw": fs,
        "sfreq": target,
        "ch_names": hits,
        "n_contract_hits": len(hits),
        "n_per_class_requested": int(n_per_class),
        "class_counts": {str(k): v for k, v in sorted(per_class.items())},
        "trial_segment": "[onset, onset+4.0s)",
        "label_map": {"1": "right", "2": "left"},
    }
    return trials, np.asarray(labels), info


# ==========================================================================
# 4) 命令行：公开数据上的弱/强受试门指标对照（**只读校准集**）
# ==========================================================================
# 先验分组**仅来自既有内部证据**（M4/T3），只用于对照展示，**不参与任何判定**。
PRIOR_GROUPS = {
    "bci2a": {2: "weak", 5: "weak", 6: "weak", 1: "strong", 3: "strong", 8: "strong", 9: "strong"},
    "openbmi": {2: "weak", 4: "weak"},
}

DATASET_SPECS = {
    "bci2a": {
        "loader": load_bci2a_calibration,
        "default_subjects": [1, 2, 3, 4, 5, 6, 7, 8, 9],
        "path": lambda root, s: (root / "MNE-bnci-data" / "~bci" / "database" / "001-2014" /
                                 f"A{s:02d}T.mat"),
    },
    "openbmi": {
        "loader": load_openbmi_calibration,
        "default_subjects": [1, 2, 3, 4, 5],
        "path": lambda root, s: (root / "MNE-lee2019-mi-data" / "gigadb-datasets" / "live" / "pub" /
                                 "10.5524" / "100001_101000" / "100542" / "session1" / f"s{s}" /
                                 f"sess01_subj{s:02d}_EEG_MI.mat"),
    },
}

CSV_COLUMNS = [
    "dataset", "subject", "session", "prior_group", "status", "note",
    "n_channels", "ch_names", "n_trials", "n_windows",
    "class_trial_counts", "min_class_trial_share", "min_class_window_count",
    "artifact_threshold_uv", "n_dirty_windows", "dirty_window_rate",
    "n_dirty_trials", "dirty_trial_rate", "all_windows_dirty",
    "cv_available", "cv_reason", "cv_folds", "cv_kappa_pooled_window",
    "cv_kappa_fold_mean", "cv_kappa_fold_std", "cv_kappa_trial_vote",
    "majority_prediction_share", "all_predictions_same_class",
    "trial_majority_prediction_share", "trial_all_predictions_same_class",
    "verdict", "verdict_reason", "thresholds_unset", "flags",
]


def _row_from_result(dataset: str, subject: int, info: Dict[str, object],
                     result: Dict[str, object], prior_group: str) -> Dict[str, object]:
    m = result["metrics"]
    bal, eff, art, cv = m["class_balance"], m["effective_sample"], m["artifact"], m["cv"]
    col = m["collapse"]
    tl = cv.get("trial_level") or {}
    return {
        "dataset": dataset,
        "subject": f"S{subject:02d}",
        "session": info.get("session", ""),
        "prior_group": prior_group,
        "status": "ok",
        "note": "",
        "n_channels": info.get("n_contract_hits", ""),
        "ch_names": "|".join(info.get("ch_names", [])),
        "n_trials": eff["n_trials_usable"],
        "n_windows": eff["n_windows"],
        "class_trial_counts": json.dumps(bal["class_trial_counts"], ensure_ascii=False),
        "min_class_trial_share": bal["min_class_trial_share"],
        "min_class_window_count": bal["min_class_window_count"],
        "artifact_threshold_uv": art["threshold_uv"],
        "n_dirty_windows": art["n_dirty_windows"],
        "dirty_window_rate": art["dirty_window_rate"],
        "n_dirty_trials": art["n_dirty_trials"],
        "dirty_trial_rate": art["dirty_trial_rate"],
        "all_windows_dirty": art["all_windows_dirty"],
        "cv_available": cv.get("available"),
        "cv_reason": cv.get("reason") or "",
        "cv_folds": cv.get("n_folds_used"),
        "cv_kappa_pooled_window": cv.get("kappa_pooled_window"),
        "cv_kappa_fold_mean": cv.get("kappa_fold_mean"),
        "cv_kappa_fold_std": cv.get("kappa_fold_std"),
        "cv_kappa_trial_vote": tl.get("kappa_pooled_trial_vote"),
        "majority_prediction_share": col["window_level_majority_prediction_share"],
        "all_predictions_same_class": col["window_level_all_same_class"],
        "trial_majority_prediction_share": col["trial_level_majority_prediction_share"],
        "trial_all_predictions_same_class": col["trial_level_all_same_class"],
        "verdict": result["verdict"],
        "verdict_reason": result["verdict_reason"],
        "thresholds_unset": "|".join(
            [k for k, v in result["thresholds"].items() if v is None]),
        "flags": "|".join(result["flags"]),
    }


def _fmt(v):
    if isinstance(v, float):
        if not np.isfinite(v):
            return ""
        return f"{v:.6g}"
    return v


def write_csv(path: Path, columns: Sequence[str], rows: Sequence[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(list(columns))
        for r in rows:
            w.writerow([_fmt(r.get(c, "")) for c in columns])


def main(argv: Optional[Sequence[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="N2 校准质量门：公开数据校准集上的门指标（2 项阈值已定值、4 项留空 → 可拒不可放）")
    parser.add_argument("--datasets", default="bci2a,openbmi", help="逗号分隔：bci2a,openbmi")
    parser.add_argument("--subjects", default="", help="逗号分隔的受试号；留空用各数据集默认")
    parser.add_argument("--n-per-class", type=int, default=20, help="每类取前 N 个校准 trial")
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument("--random-state", type=int, default=0)
    parser.add_argument("--data-root", default=str(_REPO_ROOT / ".deepworks" / "mne_data"))
    parser.add_argument("--config", default=str(_BCI_ROOT / "configs" / "default.yaml"))
    parser.add_argument("--out-dir", default="")
    args = parser.parse_args(argv)

    cfg = Config.load(args.config) if Path(args.config).is_file() else Config()
    datasets = [d.strip() for d in args.datasets.split(",") if d.strip()]
    for d in datasets:
        if d not in DATASET_SPECS:
            print(f"[ERR] 未知数据集 {d}（可选：{','.join(DATASET_SPECS)}）", file=sys.stderr)
            return 2

    if args.out_dir:
        out_dir = Path(args.out_dir).resolve()
    else:
        out_dir = (_REPO_ROOT / "docs" / "evidence" /
                   f"N2_calibration_gate_{time.strftime('%Y%m%d')}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    lines: List[str] = []

    def log(msg):
        print(msg)
        lines.append(str(msg))

    log("=" * 74)
    log("[N2] 校准质量门（试玩门）——门指标仅在**校准集**上计算；"
        "2 项阈值已定值、4 项留空 → 可拒不可放")
    log(f"[N2] out_dir = {out_dir}")
    log(f"[N2] 配置来源 = {args.config}")
    log(f"[N2] 阈值 = {GateThresholds().as_dict()}"
        f"（min_trials_per_class=20、max_majority_prediction_share=1.0 已定值；其余留空）")
    log(f"[N2] {CALIBER_NOTE}")
    log(f"[N2] python={platform.python_version()} numpy={np.__version__} "
        f"scipy={__import__('scipy').__version__} sklearn={__import__('sklearn').__version__}")
    log("=" * 74)

    rows: List[dict] = []
    status_rows: List[dict] = []
    t_all = time.time()
    data_root = Path(args.data_root)

    for ds in datasets:
        spec = DATASET_SPECS[ds]
        subjects = ([int(s) for s in args.subjects.split(",") if s.strip()]
                    if args.subjects else spec["default_subjects"])
        log(f"[N2] === 数据集 {ds}，受试 {subjects}，每类前 {args.n_per_class} 个校准 trial ===")
        for subj in subjects:
            path = spec["path"](data_root, subj)
            prior = PRIOR_GROUPS.get(ds, {}).get(subj, "unknown")
            t0 = time.time()
            if not path.is_file():
                log(f"[N2] {ds} S{subj:02d}: 校准集文件缺失 -> {path}（如实记录，不产出任何数字）")
                status_rows.append({"dataset": ds, "subject": f"S{subj:02d}", "status": "missing",
                                    "path": str(path), "note": "本地数据缺失，未产出任何数字"})
                rows.append({**{c: "" for c in CSV_COLUMNS},
                             "dataset": ds, "subject": f"S{subj:02d}",
                             "prior_group": prior, "status": "missing",
                             "note": "本地数据缺失，未产出任何数字"})
                continue
            try:
                trials, labels, info = spec["loader"](path, args.n_per_class, cfg)
            except Exception as exc:
                log(f"[N2] {ds} S{subj:02d}: 加载失败 {type(exc).__name__}: {exc}")
                status_rows.append({"dataset": ds, "subject": f"S{subj:02d}",
                                    "status": f"load_error:{type(exc).__name__}",
                                    "path": str(path), "note": str(exc)[:300]})
                rows.append({**{c: "" for c in CSV_COLUMNS},
                             "dataset": ds, "subject": f"S{subj:02d}",
                             "prior_group": prior, "status": f"load_error:{type(exc).__name__}",
                             "note": str(exc)[:300]})
                continue

            # 契约通道数与在线配置不同（如 2a 只命中 5 个）时，按实际通道集合评估，
            # **不重排、不近似替换**（红线 4）。
            run_cfg = cfg
            if list(info["ch_names"]) != list(cfg.source.ch_names):
                run_cfg = dataclasses.replace(
                    cfg, source=dataclasses.replace(cfg.source, ch_names=list(info["ch_names"])))

            result = evaluate_gate(trials, labels, run_cfg, None,
                                   cv_folds=args.cv_folds,
                                   random_state=args.random_state,
                                   data_source=f"{ds}:calibration_only")
            log(f"[N2] {ds} S{subj:02d}（先验分组={prior}，仅用于对照）"
                f" 通道 {info['n_contract_hits']}/8 加载 {time.time()-t0:.1f}s")
            for line in format_report(result).splitlines():
                log("    " + line)
            rows.append(_row_from_result(ds, subj, info, result, prior))
            status_rows.append({"dataset": ds, "subject": f"S{subj:02d}", "status": "ok",
                                "path": str(path),
                                "note": f"channels={info['n_contract_hits']}/8 "
                                        f"trials={len(trials)}"})
            del trials, labels
            gc.collect()

    write_csv(out_dir / "gate_metrics_per_subject.csv", CSV_COLUMNS, rows)
    write_csv(out_dir / "gate_data_status.csv",
              ["dataset", "subject", "status", "path", "note"], status_rows)

    manifest = {
        "script": str(_SCRIPT_PATH),
        "gate_version": GATE_VERSION,
        "out_dir": str(out_dir),
        "datasets": datasets,
        "data_root": str(data_root.resolve()),
        "config_source": args.config,
        "n_per_class": int(args.n_per_class),
        "cv_folds": int(args.cv_folds),
        "random_state": int(args.random_state),
        "thresholds": GateThresholds().as_dict(),
        "thresholds_note": "2 项已定值（min_trials_per_class=20；max_majority_prediction_share=1.0，"
                           "严格小于，即只有全部预测同一类才判不通过）；4 项留空"
                           "（min_cv_kappa / min_minority_class_share / max_artifact_window_rate / "
                           "min_windows_per_class）→ 可拒不可放：已设阈值检查失败即 fail，"
                           "否则 undetermined，永不 pass",
        "calibration_only": "只读 2a 的 T session（0train）与 OpenBMI 的 session1；"
                            "加载器会拒绝任何测试集文件（E session / session2）",
        "prior_groups_note": "先验弱/强分组仅来自既有内部证据，只用于对照展示，不参与任何判定",
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": __import__("scipy").__version__,
        "sklearn": __import__("sklearn").__version__,
        "platform": platform.platform(),
        "n_rows": len(rows),
        "elapsed_seconds": round(time.time() - t_all, 1),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "门指标为内部工程证据的代理指标；不含任何准确率数字；阈值部分留空 → 本门当前只拒不放。",
    }
    (out_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    log("-" * 74)
    log(f"[N2] 写出：gate_metrics_per_subject.csv（{len(rows)} 行）")
    log(f"[N2] 写出：gate_data_status.csv（{len(status_rows)} 行）")
    log("[N2] 写出：run_manifest.json")
    log(f"[N2] 总用时 {time.time()-t_all:.1f}s")
    (out_dir / "run_log.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
