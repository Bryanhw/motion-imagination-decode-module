# -*- coding: utf-8 -*-
"""N1 · 信号质量与伪迹量化（**代理指标 / proxy**，不是信噪比）。

本脚本回答一个工程问题：**现有公开数据上，在线预处理链（陷波 → 带通 → CAR）
到底改变了哪些可测量的信号性质？** 结论只以「可复现的代理指标」形式给出：

* 伪迹率：与在线 ``bci_decoder/pipeline/preprocess.py`` 完全一致的峰峰值口径
  （窗口内任一通道 ``ptp >= artifact_ptp_uv`` → 该窗口判为不干净）；
* 坏道/异常通道：平坦（方差极小）、异常高幅/低幅（log-std 的稳健 z）、通道间相关异常；
* 频段功率：8–30 Hz（mu/beta）与 50 Hz 线噪频段的**绝对功率**与**固定分母的相对占比**；
* 分阶段对比：``raw`` → ``notch`` → ``bandpass`` → ``bandpass_car``。

**明确边界**（写进证据 README，不要外传成 SNR）：
  这些指标没有噪声真值模型，**不是**信噪比（SNR），也**不能**证明解码性能；
  跨阶段的"占比上升"只说明带外能量被滤除，不等于"信噪比提升"。

实现约束：
  * 指标函数只用 numpy / scipy（标准 ``.venv`` 可直接单测），**不依赖 mne**；
  * 滤波一律使用**因果** ``sosfilt``（零初值、整段一次处理），
    这与在线链路「跨 chunk 保持 state」的整体结果等价；**不使用** ``filtfilt``；
  * 数据加载只用 ``scipy.io.loadmat``，同样不需要 mne；缺文件给出清晰报错。
  * 不引入 ICA/ASR，不修改在线预处理链，不改动 2.0 s / 0.5 s 冻结契约。
  * 本脚本不产生任何准确率/性能数字；``synth`` 数据只在 tests 里用于验证指标函数本身。

命令行（在 ``bci-decoder/`` 目录下执行）::

    python scripts/quality_metrics.py --datasets bci2a --out-dir ..\\docs\\evidence\\N1_signal_quality_<YYYYMMDD>
    python scripts/quality_metrics.py --datasets openbmi --out-dir <同上>
    python scripts/quality_metrics.py --datasets bci2a,openbmi --out-dir <同上>
"""

from __future__ import annotations

import argparse
import csv
import gc
import json
import platform
import sys
import time
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.io import loadmat
from scipy.signal import butter, iirnotch, resample_poly, sosfilt, tf2sos, welch

# ---- 让脚本能 import 冻结契约常量（bci-decoder/ 根目录） ----
_SCRIPT_PATH = Path(__file__).resolve()
_BCI_ROOT = _SCRIPT_PATH.parents[1]          # .../bci-decoder
_REPO_ROOT = _SCRIPT_PATH.parents[2]         # 仓库根（数据在 .deepworks/mne_data）
if str(_BCI_ROOT) not in sys.path:
    sys.path.insert(0, str(_BCI_ROOT))

from bci_decoder.config import DEFAULT_CH_NAMES, PreprocessConfig  # noqa: E402

# --------------------------------------------------------------------------
# 冻结契约 / 口径常量
# --------------------------------------------------------------------------
SFREQ = 250.0                 # 契约采样率
WINDOW_SECONDS = 2.0          # 冻结：滑窗 2.0 s
STEP_SECONDS = 0.5            # 冻结：步长 0.5 s
TRIAL_SECONDS = 4.0           # 试次级统计用的固定试次段长度（两个数据集统一）
SETTLE_SECONDS = 2.0          # 每个连续段开头丢弃的时长（排除因果滤波器启动瞬态）

STAGES = ("raw", "notch", "bandpass", "bandpass_car")

# 报告的频段（Hz）。total 采用固定分母 0.5–Nyquist，四个阶段同一分母，便于跨阶段对比。
BANDS: Dict[str, Tuple[float, float]] = {
    "low_0p5_8": (0.5, 8.0),
    "mi_8_30": (8.0, 30.0),
    "hf_30_45": (30.0, 45.0),
    "line_49_51": (49.0, 51.0),
    "line_48_52": (48.0, 52.0),
    "vhf_55_nyq": (55.0, 125.0),
}
TOTAL_BAND = (0.5, 125.0)
PSD_SEGMENT_SECONDS = 4.0     # Welch 分段长度（频率分辨率 0.25 Hz）

CONTRACT_CH_NAMES = list(DEFAULT_CH_NAMES)   # C3, Cz, C4, CP3, CP4, P3, P4, Oz（顺序即语义）

# BCI IV 2a：.mat 的 25 列 = 22 EEG + 3 EOG；本报告只取前 22 列 EEG
BCI2A_EEG_CH_NAMES = [
    "Fz", "FC3", "FC1", "FCz", "FC2", "FC4", "C5", "C3", "C1", "Cz", "C2",
    "C4", "C6", "CP3", "CP1", "CPz", "CP2", "CP4", "P1", "Pz", "P2", "POz",
]
BCI2A_EEG_COLS = 22
BCI2A_LEFT_RIGHT = (1, 2)     # data.classes = [left hand, right hand, feet, tongue]
BCI2A_TRIAL_OFFSET_SECONDS = 2.0   # moabb BNCI2014-001 的 artifact_interval=(2, 6)：试次段 = [onset+2s, onset+6s)
OPENBMI_TRIAL_OFFSET_SECONDS = 0.0  # OpenBMI 试次段 = [onset, onset+4s)
OPENBMI_LEFT_RIGHT = (1, 2)        # y_dec: right=1, left=2（与 t3_openbmi_baseline.py 一致）


# --------------------------------------------------------------------------
# 阈值（工程默认初值，需人工拍板后才能作为正式口径）
# --------------------------------------------------------------------------
@dataclass
class BadChannelThresholds:
    """坏道判定阈值。**这些是工程默认初值，正式定值需人工拍板。**"""

    flat_abs_floor_uv: float = 1e-6   # 平坦：std 低于该绝对下限（µV）
    flat_rel: float = 0.01            # 平坦：std 低于全体通道中位数的该倍数
    amp_z: float = 3.0                # 幅度异常：log10(std) 稳健 z 超过该值（高幅/低幅）
    corr_z: float = 3.0               # 相关异常：mean|r| 稳健 z 绝对值超过该值
    min_scale: float = 0.05           # 稳健 z 的尺度下限（防止 MAD 退化造成假阳性）


@dataclass
class Segment:
    """一段连续数据（一个 run / 一整个 session 录制）。"""

    x: np.ndarray                 # (n_ch, n_t)，单位 µV
    ch_names: List[str]
    sfreq: float
    onsets: np.ndarray            # 试次起点（0-indexed，采样点，按本段 sfreq）
    labels: np.ndarray            # 数据集自带标签（仅记录，不做任何性能结论）
    artifact_flags: np.ndarray    # 数据集自带试次级伪迹标记（没有则为空数组）
    name: str


# ==========================================================================
# 1) 纯 numpy / scipy 的指标函数（标准 .venv 可单测）
# ==========================================================================
def _trapz(y: np.ndarray, x: np.ndarray, axis: int = -1) -> np.ndarray:
    """np.trapz 在 numpy>=2 已移除，这里做兼容。"""
    fn = getattr(np, "trapezoid", None)
    if fn is None:  # pragma: no cover - 老版本 numpy
        fn = np.trapz
    return fn(y, x, axis=axis)


def welch_psd(
    x: np.ndarray,
    sfreq: float,
    nperseg_seconds: float = PSD_SEGMENT_SECONDS,
    noverlap_ratio: float = 0.5,
) -> Tuple[np.ndarray, np.ndarray]:
    """Welch 功率谱密度。

    参数
    ----
    x : (n_ch, n_t) 或 (n_t,)
    返回
    ----
    f : (n_f,) 频率轴；psd : (n_ch, n_f)，单位 µV²/Hz
    """
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    n_t = x.shape[-1]
    nperseg = int(round(nperseg_seconds * sfreq))
    nperseg = max(8, min(nperseg, n_t))
    noverlap = int(nperseg * noverlap_ratio)
    f, psd = welch(
        x, fs=float(sfreq), nperseg=nperseg, noverlap=noverlap,
        detrend="constant", axis=-1,
    )
    return f, psd


def band_power(f: np.ndarray, psd: np.ndarray, fmin: float, fmax: float) -> np.ndarray:
    """对 PSD 在 [fmin, fmax] 上积分，得到每通道绝对功率（µV²）。"""
    psd = np.atleast_2d(np.asarray(psd, dtype=np.float64))
    mask = (f >= fmin) & (f <= fmax)
    if int(mask.sum()) < 2:
        raise ValueError(f"频段 [{fmin}, {fmax}] Hz 内的频率点不足 2 个，无法积分")
    return _trapz(psd[..., mask], f[mask], axis=-1)


def absolute_band_powers(
    x: np.ndarray,
    sfreq: float,
    bands: Optional[Dict[str, Tuple[float, float]]] = None,
    total_band: Tuple[float, float] = TOTAL_BAND,
    nperseg_seconds: float = PSD_SEGMENT_SECONDS,
) -> Dict[str, np.ndarray]:
    """返回 {频段名: (n_ch,) 绝对功率 µV²}，外加 ``total``。"""
    bands = dict(BANDS if bands is None else bands)
    f, psd = welch_psd(x, sfreq, nperseg_seconds=nperseg_seconds)
    out: Dict[str, np.ndarray] = {}
    for name, (lo, hi) in bands.items():
        hi_eff = min(hi, float(sfreq) / 2.0)
        if hi_eff <= lo:
            continue
        out[name] = band_power(f, psd, lo, hi_eff)
    lo, hi = total_band
    out["total"] = band_power(f, psd, lo, min(hi, float(sfreq) / 2.0))
    return out


def relative_band_power(
    x: np.ndarray,
    sfreq: float,
    band: Tuple[float, float],
    total_band: Tuple[float, float] = TOTAL_BAND,
    nperseg_seconds: float = PSD_SEGMENT_SECONDS,
) -> np.ndarray:
    """固定分母的相对功率占比（每通道一个数，0–1）。分母恒为 total_band。"""
    powers = absolute_band_powers(
        x, sfreq, bands={"_band": band}, total_band=total_band,
        nperseg_seconds=nperseg_seconds,
    )
    num = powers["_band"]
    den = powers["total"]
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.where(den > 0, num / den, 0.0)
    return rel


def line_noise_ratio(
    x: np.ndarray,
    sfreq: float,
    f0: float = 50.0,
    half_width: float = 1.0,
    total_band: Tuple[float, float] = TOTAL_BAND,
    nperseg_seconds: float = PSD_SEGMENT_SECONDS,
) -> np.ndarray:
    """线噪频段占比：P(f0±half_width) / P(total)。**代理指标**，不是 SNR。"""
    return relative_band_power(
        x, sfreq, (f0 - half_width, f0 + half_width), total_band, nperseg_seconds
    )


def line_peak_ratio(
    x: np.ndarray,
    sfreq: float,
    f0: float = 50.0,
    neighbor_half_width: float = 3.0,
    guard_half_width: float = 1.0,
    nperseg_seconds: float = PSD_SEGMENT_SECONDS,
) -> np.ndarray:
    """**线噪峰存在性**指标：PSD(f0) / 邻近频段 [f0±1, f0±3] Hz 的 PSD 中位数。

    为什么要它：频段功率占比（:func:`line_noise_ratio`）**分不清**「真有一条 50 Hz
    窄带线噪」与「这一段本来就是宽带噪声底」。本比值用来区分：

    * 远大于 1 → 该频点存在可辨识的窄带线噪峰；
    * 约等于 1 → 该频段是平坦的宽带噪声，没有可辨识线噪峰；
    * 远小于 1 → 该频点被陷波器挖出凹口（陷波后的典型结果）。

    保护带 ``guard_half_width`` 默认 1.0 Hz，大于陷波器（Q=30）的 -3 dB 半带宽
    （约 0.83 Hz），因此邻近频段不含陷波凹口。
    """
    f, psd = welch_psd(x, sfreq, nperseg_seconds=nperseg_seconds)
    if f.size < 4:
        return np.zeros(psd.shape[0], dtype=np.float64)
    res = float(f[1] - f[0])
    idx = np.where(np.abs(f - f0) <= res / 2.0 + 1e-9)[0]
    if idx.size == 0:
        raise ValueError(f"频率轴上没有 {f0} Hz 附近的频点（分辨率 {res} Hz）")
    i0 = int(idx[0])
    nb = ((f >= f0 - neighbor_half_width) & (f <= f0 - guard_half_width)) | \
         ((f >= f0 + guard_half_width) & (f <= f0 + neighbor_half_width))
    if int(nb.sum()) < 2:
        raise ValueError("邻近频段的频点不足，无法求中位数")
    denom = np.median(psd[:, nb], axis=1)
    peak = psd[:, i0]
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(denom > 0, peak / denom, 0.0)
    return ratio


def sliding_starts(n_samples: int, window: int, step: int, settle: int = 0) -> np.ndarray:
    """滑窗起点（不含越界窗口）。settle 用于跳过开头瞬态。"""
    window = int(window)
    step = int(step)
    if window <= 0 or step <= 0:
        raise ValueError("window / step 必须为正整数")
    if n_samples < window:
        return np.zeros(0, dtype=int)
    start = max(0, int(settle))
    if start + window > n_samples:
        return np.zeros(0, dtype=int)
    return np.arange(start, n_samples - window + 1, step, dtype=int)


def window_ptp(x: np.ndarray, window: int, step: int, starts: Optional[np.ndarray] = None) -> np.ndarray:
    """每个滑窗内各通道的峰峰值。返回 (n_win, n_ch)。"""
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    if starts is None:
        starts = sliding_starts(x.shape[1], window, step)
    starts = np.asarray(starts, dtype=int)
    out = np.empty((starts.size, x.shape[0]), dtype=np.float64)
    for i, s in enumerate(starts):
        out[i] = np.ptp(x[:, s:s + int(window)], axis=1)
    return out


def artifact_flags(ptp: np.ndarray, threshold_uv: float) -> np.ndarray:
    """窗口级不干净标记，口径与在线 ``Preprocessor.process`` 完全一致：

    在线是 ``clean = np.all(ptp < threshold)``，因此「不干净」等价于
    「任一通道 ``ptp >= threshold``」。
    """
    ptp = np.atleast_2d(np.asarray(ptp, dtype=np.float64))
    if ptp.size == 0:
        return np.zeros(0, dtype=bool)
    return np.any(ptp >= float(threshold_uv), axis=1)


def artifact_rate(ptp: np.ndarray, threshold_uv: float) -> Dict[str, float]:
    """窗口级伪迹率：{n_windows, n_dirty, rate}。"""
    flags = artifact_flags(ptp, threshold_uv)
    n = int(flags.size)
    n_dirty = int(flags.sum())
    return {"n_windows": n, "n_dirty": n_dirty, "rate": (n_dirty / n) if n else float("nan")}


def trial_window_table(
    onsets: Sequence[int],
    trial_len: int,
    window: int,
    step: int,
    n_samples: int,
) -> Tuple[np.ndarray, np.ndarray, int]:
    """试次段内、完全落在段内的滑窗表。

    返回 (starts, trial_idx, n_skipped_trials)。
    """
    starts: List[int] = []
    trial_idx: List[int] = []
    n_skipped = 0
    for k, on in enumerate(onsets):
        on = int(on)
        if on < 0 or on + trial_len > n_samples:
            n_skipped += 1
            continue
        for s in range(on, on + trial_len - window + 1, step):
            starts.append(s)
            trial_idx.append(k)
    return np.asarray(starts, dtype=int), np.asarray(trial_idx, dtype=int), n_skipped


def trial_artifact_stats(
    x: np.ndarray,
    onsets: Sequence[int],
    trial_seconds: float,
    sfreq: float,
    window_seconds: float = WINDOW_SECONDS,
    step_seconds: float = STEP_SECONDS,
    threshold_uv: float = 200.0,
    return_per_trial: bool = False,
) -> Dict[str, object]:
    """试次级伪迹统计（窗口不跨试次边界）。

    返回：n_trials（有效试次）、n_dirty_trials（含 ≥1 个脏窗口的试次）、
    dirty_trial_rate、n_windows / n_dirty_windows / dirty_window_rate、
    mean_dirty_window_frac（每个试次内脏窗口比例的均值）、n_skipped_trials。
    ``return_per_trial=True`` 时额外返回 ``valid_trial_idx``（有效试次在 onsets 中的下标）
    与 ``dirty_per_trial``（每个有效试次是否含脏窗口）。
    """
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    window = int(round(window_seconds * sfreq))
    step = int(round(step_seconds * sfreq))
    trial_len = int(round(trial_seconds * sfreq))
    starts, tidx, n_skipped = trial_window_table(onsets, trial_len, window, step, x.shape[1])
    if starts.size == 0:
        empty: Dict[str, object] = {
            "n_trials": 0, "n_dirty_trials": 0, "dirty_trial_rate": float("nan"),
            "n_windows": 0, "n_dirty_windows": 0, "dirty_window_rate": float("nan"),
            "mean_dirty_window_frac": float("nan"), "n_skipped_trials": int(n_skipped),
        }
        if return_per_trial:
            empty["valid_trial_idx"] = np.zeros(0, dtype=int)
            empty["dirty_per_trial"] = np.zeros(0, dtype=bool)
        return empty
    ptp = window_ptp(x, window, step, starts)
    flags = artifact_flags(ptp, threshold_uv)
    uniq = np.unique(tidx)
    n_trials = int(uniq.size)
    n_slots = int(tidx.max()) + 1
    per_trial_windows = np.bincount(tidx, minlength=n_slots).astype(float)[uniq]
    per_trial_dirty = np.bincount(tidx, weights=flags.astype(float), minlength=n_slots)[uniq]
    n_dirty_trials = int(np.sum(per_trial_dirty > 0))
    frac = np.divide(per_trial_dirty, per_trial_windows, out=np.zeros_like(per_trial_dirty),
                     where=per_trial_windows > 0)
    out: Dict[str, object] = {
        "n_trials": n_trials,
        "n_dirty_trials": n_dirty_trials,
        "dirty_trial_rate": n_dirty_trials / n_trials if n_trials else float("nan"),
        "n_windows": int(flags.size),
        "n_dirty_windows": int(flags.sum()),
        "dirty_window_rate": float(flags.mean()),
        "mean_dirty_window_frac": float(frac.mean()) if n_trials else float("nan"),
        "n_skipped_trials": int(n_skipped),
    }
    if return_per_trial:
        out["valid_trial_idx"] = uniq
        out["dirty_per_trial"] = per_trial_dirty > 0
    return out


def robust_z(v: np.ndarray, min_scale: float = 0.0) -> np.ndarray:
    """稳健 z 分数（中位数 / MAD，1.4826 归一）。

    * MAD 退化（=0，常见于「多数通道数值几乎相同」）时：
      若给了 ``min_scale`` 就直接用该下限做尺度（否则回落到标准差，
      回落标准差会被单个离群点自身撑大，从而漏检离群点）；
    * ``min_scale`` 是尺度下限：样本很少（通道数只有个位数）且多数通道数值几乎相同
      时 MAD 会退化成极小值，从而把正常通道也判成异常。给尺度加一个绝对下限可避免
      这种假阳性。默认 0.0（不加下限）。
    """
    v = np.asarray(v, dtype=np.float64)
    med = np.median(v)
    mad = np.median(np.abs(v - med))
    scale = 1.4826 * mad
    if scale <= 1e-12 and float(min_scale) <= 0.0:
        scale = float(np.std(v))
    scale = max(scale, float(min_scale))
    if scale <= 1e-12:
        return np.zeros_like(v)
    return (v - med) / scale


def channel_std(x: np.ndarray) -> np.ndarray:
    """每通道标准差（µV）。"""
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    return np.std(x, axis=1)


def flat_channel_mask(std: np.ndarray, abs_floor_uv: float = 1e-6, rel: float = 0.01) -> np.ndarray:
    """平坦通道：std 低于 max(abs_floor, rel × 全体中位数)。"""
    std = np.asarray(std, dtype=np.float64)
    med = float(np.median(std)) if std.size else 0.0
    floor = max(float(abs_floor_uv), float(rel) * med)
    return std <= floor


def amplitude_outlier_mask(
    std: np.ndarray,
    z_thresh: float = 3.0,
    min_scale: float = 0.05,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """幅度异常通道（对 log10(std) 做稳健 z）。

    返回 (high_mask, low_mask, z)。high = 异常高幅/高噪，low = 异常低幅。
    ``min_scale`` 是稳健 z 的尺度下限（log10 单位），见 :func:`robust_z`。
    """
    std = np.asarray(std, dtype=np.float64)
    with np.errstate(divide="ignore"):
        log_std = np.log10(np.where(std > 0, std, np.finfo(float).tiny))
    z = robust_z(log_std, min_scale=min_scale)
    return z > float(z_thresh), z < -float(z_thresh), z


def correlation_matrix(x: np.ndarray) -> np.ndarray:
    """通道间皮尔逊相关矩阵；零方差通道对应的行/列为 NaN。"""
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        cm = np.corrcoef(x)
    return np.atleast_2d(cm)


def mean_abs_correlation(x: np.ndarray) -> np.ndarray:
    """每通道与其余通道的 |r| 均值（NaN 记为 0，用于标记平坦/无相关通道）。"""
    cm = correlation_matrix(x)
    n = cm.shape[0]
    if n < 2:
        return np.zeros(n, dtype=np.float64)
    cm = np.where(np.isfinite(cm), cm, 0.0)
    np.fill_diagonal(cm, 0.0)
    return np.sum(np.abs(cm), axis=1) / (n - 1)


def correlation_outlier_mask(
    x: np.ndarray,
    z_thresh: float = 3.0,
    min_scale: float = 0.05,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """通道间相关异常（mean|r| 的稳健 z，双向）。返回 (mask, mean_abs_r, z)。"""
    mar = mean_abs_correlation(x)
    z = robust_z(mar, min_scale=min_scale) if mar.size >= 3 else np.zeros_like(mar)
    return np.abs(z) > float(z_thresh), mar, z


def bad_channel_report(
    x: np.ndarray,
    thresholds: Optional[BadChannelThresholds] = None,
) -> Dict[str, np.ndarray]:
    """坏道/异常通道一次算全（单段数据）。

    返回 per-channel 数组：std、mean_abs_r、z_std、flag_flat、flag_high_amp、
    flag_low_amp、flag_corr_outlier、flag_any。
    """
    th = thresholds or BadChannelThresholds()
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    std = channel_std(x)
    flat = flat_channel_mask(std, th.flat_abs_floor_uv, th.flat_rel)
    high, low, z_std = amplitude_outlier_mask(std, th.amp_z, th.min_scale)
    corr_flag, mar, _ = correlation_outlier_mask(x, th.corr_z, th.min_scale)
    any_flag = flat | high | low | corr_flag
    return {
        "std": std,
        "mean_abs_r": mar,
        "z_std": z_std,
        "flag_flat": flat,
        "flag_high_amp": high,
        "flag_low_amp": low,
        "flag_corr_outlier": corr_flag,
        "flag_any": any_flag,
    }


# ==========================================================================
# 2) 分阶段处理（与在线一致的因果滤波）
# ==========================================================================
def design_filters(sfreq: float, cfg: PreprocessConfig) -> Tuple[np.ndarray, np.ndarray]:
    """与在线 ``Preprocessor.__init__`` 相同的设计：iirnotch(Q) + butter(4 阶带通)。"""
    b, a = iirnotch(cfg.notch_freq, cfg.notch_q, fs=float(sfreq))
    sos_notch = tf2sos(b, a)
    nyq = float(sfreq) / 2.0
    h = min(cfg.h_freq, nyq * 0.95)
    l = max(cfg.l_freq, 0.1)
    sos_band = butter(int(cfg.filter_order), [l, h], btype="bandpass",
                      fs=float(sfreq), output="sos")
    return sos_notch, sos_band


def causal_filter(x: np.ndarray, sos: np.ndarray) -> np.ndarray:
    """因果滤波（零初值）。**禁止** filtfilt：在线链路是因果的，本报告必须同口径。"""
    return sosfilt(np.asarray(sos, dtype=np.float64), np.asarray(x, dtype=np.float64), axis=-1)


def common_average_reference(x: np.ndarray) -> np.ndarray:
    """共平均参考（与在线 ``y - y.mean(axis=0)`` 一致，作用在当前通道集合上）。"""
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    return x - x.mean(axis=0, keepdims=True)


def build_stages(x: np.ndarray, sfreq: float, cfg: PreprocessConfig) -> Dict[str, np.ndarray]:
    """一次性返回四个阶段的信号（单段）。"""
    sos_n, sos_b = design_filters(sfreq, cfg)
    y_n = causal_filter(x, sos_n)
    y_b = causal_filter(y_n, sos_b)
    return {
        "raw": np.atleast_2d(np.asarray(x, dtype=np.float64)),
        "notch": y_n,
        "bandpass": y_b,
        "bandpass_car": common_average_reference(y_b),
    }


# ==========================================================================
# 3) 数据加载（scipy.io.loadmat，不需要 mne）
# ==========================================================================
def load_bci2a_file(path: Path, drop_trial_less_runs: bool = True) -> List[Segment]:
    """读取一个 BCI IV 2a ``A0x{T,E}.mat``，返回若干连续段（run）。

    * ``data`` 是 1×9 的 cell；每个 cell 含 ``X (n_t, 25)``、``trial``（**1-indexed**，
      MATLAB 约定）、``y``、``fs``、``classes``、``artifacts``。
    * 只取前 22 列 EEG（后 3 列为 EOG，本报告不纳入），单位 µV。
    * 没有试次标记的 run（前 3 个）默认丢弃：它们不属于本项目用到的 MI 录制。
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"BCI IV 2a 数据文件不存在：{path}\n"
            "请确认 .deepworks/mne_data/MNE-bnci-data/~bci/database/001-2014/ 已在本地（本脚本不联网下载）。"
        )
    mat = loadmat(str(path), squeeze_me=False)
    cells = np.ravel(mat["data"])
    segs: List[Segment] = []
    for i, el in enumerate(cells):
        trial = np.ravel(el["trial"][0, 0]).astype(int)
        if drop_trial_less_runs and trial.size == 0:
            continue
        X = np.asarray(el["X"][0, 0], dtype=np.float64)
        fs = float(np.ravel(el["fs"][0, 0])[0])
        if X.shape[1] < BCI2A_EEG_COLS:
            raise ValueError(f"{path.name} run{i}: 列数 {X.shape[1]} < 22，无法取 EEG 通道")
        x = np.ascontiguousarray(X[:, :BCI2A_EEG_COLS].T)      # (22, n_t) µV
        onsets = trial - 1                                     # MATLAB 1-indexed → 0-indexed
        labels = np.ravel(el["y"][0, 0]).astype(int)
        art = np.ravel(el["artifacts"][0, 0]).astype(int) if "artifacts" in el.dtype.names else np.zeros(0, int)
        segs.append(Segment(x=x, ch_names=list(BCI2A_EEG_CH_NAMES), sfreq=fs,
                            onsets=onsets, labels=labels, artifact_flags=art,
                            name=f"run{i}"))
    del mat, cells
    if not segs:
        raise ValueError(f"{path.name}: 没有可用的 run（全部没有试次标记）")
    return segs


def load_openbmi_file(
    path: Path,
    variable: str = "EEG_MI_train",
    target_sfreq: float = SFREQ,
) -> List[Segment]:
    """读取一个 OpenBMI（Lee2019 MI）``.mat``，返回单段连续数据。

    * ``EEG_MI_train`` / ``EEG_MI_test`` 是 1×1 struct；``x`` 形状 (n_t, 62)，单位 µV，
      ``t`` 为**试次起点**（1-indexed），``fs`` = 1000 Hz。
    * 用 ``scipy.signal.resample_poly`` 重采样到 250 Hz（**不经过 mne**）；
      重采样本身只做 125 Hz 抗混叠低通，不触及 8–30 Hz 与 50 Hz 频段。
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"OpenBMI 数据文件不存在：{path}\n"
            "请确认 .deepworks/mne_data/MNE-lee2019-mi-data/... 已在本地（本脚本不联网下载）。"
        )
    mat = loadmat(str(path), variable_names=[variable], squeeze_me=False)
    st = mat[variable]
    fs = float(np.ravel(st["fs"][0, 0])[0])
    x = np.asarray(st["x"][0, 0], dtype=np.float64)            # (n_t, n_ch) µV
    t = np.ravel(st["t"][0, 0]).astype(int) - 1                # 1-indexed → 0-indexed
    y = np.ravel(st["y_dec"][0, 0]).astype(int)
    ch = [str(np.squeeze(c).item()) for c in np.ravel(st["chan"][0, 0])]
    del st, mat
    gc.collect()

    if abs(fs - float(target_sfreq)) > 1e-9:
        up = int(round(target_sfreq))
        down = int(round(fs))
        g = np.gcd(up, down)
        up, down = up // g, down // g
        x = resample_poly(x, up, down, axis=0)
        onsets = np.floor(t * float(target_sfreq) / fs).astype(int)
        fs = float(target_sfreq)
    else:
        onsets = t
    x = np.ascontiguousarray(x.T)                              # (n_ch, n_t) µV
    return [Segment(x=x, ch_names=ch, sfreq=fs, onsets=onsets, labels=y,
                    artifact_flags=np.zeros(0, int), name=variable)]


# ==========================================================================
# 4) 汇总分析
# ==========================================================================
def _weighted_mean(values: Sequence[np.ndarray], weights: Sequence[float]) -> np.ndarray:
    w = np.asarray(weights, dtype=np.float64)
    v = np.stack([np.asarray(a, dtype=np.float64) for a in values], axis=0)
    if w.sum() <= 0:
        return np.nanmean(v, axis=0)
    return np.tensordot(w, v, axes=(0, 0)) / w.sum()


def analyze_segments(
    segments: Sequence[Segment],
    sfreq: float,
    cfg: PreprocessConfig,
    thresholds: BadChannelThresholds,
    trial_offset_seconds: float,
    trial_seconds: float = TRIAL_SECONDS,
    window_seconds: float = WINDOW_SECONDS,
    step_seconds: float = STEP_SECONDS,
    settle_seconds: float = SETTLE_SECONDS,
    label_keep: Optional[Tuple[int, ...]] = None,
) -> Tuple[List[dict], List[dict]]:
    """对一个（受试, session）的若干连续段做全部分阶段统计。

    返回 (summary_rows, channel_rows)。每个元素是可直接写 CSV 的 dict。
    """
    window = int(round(window_seconds * sfreq))
    step = int(round(step_seconds * sfreq))
    settle = int(round(settle_seconds * sfreq))
    trial_len = int(round(trial_seconds * sfreq))
    trial_offset = int(round(trial_offset_seconds * sfreq))

    summary_rows: List[dict] = []
    channel_rows: List[dict] = []

    for scope in ("all", "contract"):
        seg_x: List[np.ndarray] = []
        seg_onsets: List[np.ndarray] = []
        seg_labels: List[np.ndarray] = []
        seg_flags: List[np.ndarray] = []
        seg_names: List[str] = []
        ch_names: List[str] = []
        for seg in segments:
            if scope == "contract":
                idx = [seg.ch_names.index(c) for c in CONTRACT_CH_NAMES if c in seg.ch_names]
                names = [c for c in CONTRACT_CH_NAMES if c in seg.ch_names]
            else:
                idx = list(range(len(seg.ch_names)))
                names = list(seg.ch_names)
            if not idx:
                continue
            x = seg.x[idx]
            if x.shape[1] <= settle + window:
                continue
            x = np.ascontiguousarray(x[:, settle:])           # 丢弃开头瞬态（四阶段同一口径）
            on = seg.onsets - settle + trial_offset
            lab = seg.labels
            keep = np.ones(lab.size, dtype=bool)
            if label_keep is not None and lab.size:
                keep = np.isin(lab, np.asarray(label_keep))
            seg_x.append(x)
            seg_onsets.append(on[keep])
            seg_labels.append(lab[keep])
            seg_flags.append(seg.artifact_flags[keep] if seg.artifact_flags.size == lab.size
                             else np.zeros(0, int))
            seg_names.append(seg.name)
            ch_names = names
        if not seg_x:
            continue

        n_ch = len(ch_names)
        raw_value_min = float(min(float(a.min()) for a in seg_x))
        raw_value_max = float(max(float(a.max()) for a in seg_x))
        sos_n, sos_b = design_filters(sfreq, cfg)
        cur = seg_x
        for stage in STAGES:
            if stage == "notch":
                cur = [causal_filter(a, sos_n) for a in cur]
            elif stage == "bandpass":
                cur = [causal_filter(a, sos_b) for a in cur]
            elif stage == "bandpass_car":
                cur = [common_average_reference(a) for a in cur]

            # ---- 功率谱：按段时长加权聚合绝对功率，再算占比 ----
            dur = [float(a.shape[1]) for a in cur]
            per_seg_powers = [absolute_band_powers(a, sfreq) for a in cur]
            band_names = list(per_seg_powers[0].keys())
            pooled = {
                bn: _weighted_mean([p[bn] for p in per_seg_powers], dur)
                for bn in band_names
            }
            peak_ratio = _weighted_mean([line_peak_ratio(a, sfreq) for a in cur], dur)
            total = pooled["total"]
            with np.errstate(divide="ignore", invalid="ignore"):
                rel_mi = np.where(total > 0, pooled["mi_8_30"] / total, 0.0)
                rel_line_narrow = np.where(total > 0, pooled["line_49_51"] / total, 0.0)
                rel_line_wide = np.where(total > 0, pooled["line_48_52"] / total, 0.0)

            # ---- 通道级统计（std / 相关）----
            stds = [channel_std(a) for a in cur]
            var_pooled = _weighted_mean([s ** 2 for s in stds], dur)
            std_pooled = np.sqrt(var_pooled)
            mar = _weighted_mean([mean_abs_correlation(a) for a in cur], dur)
            flat = flat_channel_mask(std_pooled, thresholds.flat_abs_floor_uv, thresholds.flat_rel)
            high, low, z_std = amplitude_outlier_mask(std_pooled, thresholds.amp_z, thresholds.min_scale)
            z_mar = (robust_z(mar, min_scale=thresholds.min_scale)
                     if mar.size >= 3 else np.zeros_like(mar))
            corr_flag = np.abs(z_mar) > float(thresholds.corr_z)
            flag_any = flat | high | low | corr_flag

            # ---- 伪迹率：录制内滑窗 + 试次段内滑窗 ----
            n_win_rec = n_dirty_rec = 0
            n_win_tri = n_dirty_tri = 0
            n_trials = n_dirty_trials = n_skipped = 0
            per_ch_dirty = np.zeros(n_ch, dtype=np.int64)
            per_ch_ptp_max = np.zeros(n_ch, dtype=np.float64)
            mean_dirty_frac_num = 0.0
            n_ds_flag = n_both = n_ptp_only = n_ds_only = 0
            for a, on, dflags in zip(cur, seg_onsets, seg_flags):
                ptp = window_ptp(a, window, step)
                st_rec = artifact_rate(ptp, cfg.artifact_ptp_uv)
                n_win_rec += st_rec["n_windows"]
                n_dirty_rec += st_rec["n_dirty"]
                if ptp.size:
                    per_ch_dirty += np.sum(ptp >= cfg.artifact_ptp_uv, axis=0)
                    per_ch_ptp_max = np.maximum(per_ch_ptp_max, np.max(ptp, axis=0))
                ts = trial_artifact_stats(a, on, trial_seconds, sfreq, window_seconds,
                                          step_seconds, cfg.artifact_ptp_uv,
                                          return_per_trial=True)
                n_win_tri += int(ts["n_windows"])
                n_dirty_tri += int(ts["n_dirty_windows"])
                n_trials += int(ts["n_trials"])
                n_dirty_trials += int(ts["n_dirty_trials"])
                n_skipped += int(ts["n_skipped_trials"])
                if np.isfinite(float(ts["mean_dirty_window_frac"])):
                    mean_dirty_frac_num += float(ts["mean_dirty_window_frac"]) * int(ts["n_trials"])
                if dflags.size:
                    vi = np.asarray(ts["valid_trial_idx"], dtype=int)
                    dp = np.asarray(ts["dirty_per_trial"], dtype=bool)
                    if vi.size:
                        df = dflags[vi] > 0
                        n_ds_flag += int(df.sum())
                        n_both += int(np.sum(df & dp))
                        n_ptp_only += int(np.sum(~df & dp))
                        n_ds_only += int(np.sum(df & ~dp))

            row = {
                "scope": scope,
                "stage": stage,
                "n_channels": n_ch,
                "n_segments": len(cur),
                "n_samples": int(sum(dur)),
                "raw_value_min_uv": raw_value_min,
                "raw_value_max_uv": raw_value_max,
                "n_windows_recording": n_win_rec,
                "n_dirty_windows_recording": n_dirty_rec,
                "artifact_rate_windows_recording": (n_dirty_rec / n_win_rec) if n_win_rec else float("nan"),
                "n_windows_trial": n_win_tri,
                "n_dirty_windows_trial": n_dirty_tri,
                "artifact_rate_windows_trial": (n_dirty_tri / n_win_tri) if n_win_tri else float("nan"),
                "n_trials": n_trials,
                "n_dirty_trials": n_dirty_trials,
                "artifact_rate_trials": (n_dirty_trials / n_trials) if n_trials else float("nan"),
                "mean_dirty_window_frac_per_trial": (mean_dirty_frac_num / n_trials) if n_trials else float("nan"),
                "n_skipped_trials": n_skipped,
                "n_trials_dataset_flagged": n_ds_flag,
                "n_trials_both_flagged": n_both,
                "n_trials_ptp_only": n_ptp_only,
                "n_trials_dataset_only": n_ds_only,
                "n_flat": int(flat.sum()),
                "n_high_amp": int(high.sum()),
                "n_low_amp": int(low.sum()),
                "n_corr_outlier": int(corr_flag.sum()),
                "n_bad_any": int(flag_any.sum()),
            }
            for bn in band_names:
                row[f"p_{bn}_mean"] = float(np.mean(pooled[bn]))
            row["rel_mi_8_30_mean"] = float(np.mean(rel_mi))
            row["rel_line_49_51_mean"] = float(np.mean(rel_line_narrow))
            row["rel_line_48_52_mean"] = float(np.mean(rel_line_wide))
            row["line_peak_ratio_50hz_mean"] = float(np.mean(peak_ratio))
            summary_rows.append(row)

            for ci, cname in enumerate(ch_names):
                channel_rows.append({
                    "scope": scope,
                    "stage": stage,
                    "channel": cname,
                    "std_uv": float(std_pooled[ci]),
                    "p_total": float(total[ci]),
                    "p_low_0p5_8": float(pooled["low_0p5_8"][ci]),
                    "p_mi_8_30": float(pooled["mi_8_30"][ci]),
                    "p_line_49_51": float(pooled["line_49_51"][ci]),
                    "p_line_48_52": float(pooled["line_48_52"][ci]),
                    "rel_mi_8_30": float(rel_mi[ci]),
                    "rel_line_49_51": float(rel_line_narrow[ci]),
                    "line_peak_ratio_50hz": float(peak_ratio[ci]),
                    "mean_abs_r": float(mar[ci]),
                    "z_std": float(z_std[ci]),
                    "flag_flat": int(flat[ci]),
                    "flag_high_amp": int(high[ci]),
                    "flag_low_amp": int(low[ci]),
                    "flag_corr_outlier": int(corr_flag[ci]),
                    "flag_any": int(flag_any[ci]),
                    "n_windows_channel_dirty": int(per_ch_dirty[ci]),
                    "ptp_max_window_uv": float(per_ch_ptp_max[ci]),
                })

    return summary_rows, channel_rows


# ==========================================================================
# 5) 数据集驱动
# ==========================================================================
def _bci2a_paths(data_root: Path, subject: int) -> Dict[str, Path]:
    base = data_root / "MNE-bnci-data" / "~bci" / "database" / "001-2014"
    return {"0train": base / f"A{subject:02d}T.mat", "1test": base / f"A{subject:02d}E.mat"}


def _openbmi_paths(data_root: Path, subject: int) -> Dict[str, Path]:
    base = (data_root / "MNE-lee2019-mi-data" / "gigadb-datasets" / "live" / "pub" /
            "10.5524" / "100001_101000" / "100542")
    return {
        "session1": base / "session1" / f"s{subject}" / f"sess01_subj{subject:02d}_EEG_MI.mat",
        "session2": base / "session2" / f"s{subject}" / f"sess02_subj{subject:02d}_EEG_MI.mat",
    }


DATASETS = {
    "bci2a": {
        "paths": _bci2a_paths,
        "loader": load_bci2a_file,
        "trial_offset": BCI2A_TRIAL_OFFSET_SECONDS,
        "label_keep": BCI2A_LEFT_RIGHT,
        "default_subjects": [1, 2, 3, 4, 5, 6, 7, 8, 9],
    },
    "openbmi": {
        "paths": _openbmi_paths,
        "loader": load_openbmi_file,
        "trial_offset": OPENBMI_TRIAL_OFFSET_SECONDS,
        "label_keep": OPENBMI_LEFT_RIGHT,
        "default_subjects": [1, 2, 3, 4, 5],
    },
}


def run_dataset(
    dataset: str,
    subjects: Sequence[int],
    data_root: Path,
    cfg: PreprocessConfig,
    thresholds: BadChannelThresholds,
    log=print,
) -> Tuple[List[dict], List[dict], List[dict]]:
    """跑一个数据集，返回 (summary_rows, channel_rows, status_rows)。"""
    spec = DATASETS[dataset]
    summary_rows: List[dict] = []
    channel_rows: List[dict] = []
    status_rows: List[dict] = []
    for subj in subjects:
        for session, path in spec["paths"](data_root, subj).items():
            t0 = time.time()
            if not path.is_file():
                log(f"[{dataset}] S{subj:02d} {session}: 文件缺失 -> {path}")
                status_rows.append({
                    "dataset": dataset, "subject": subj, "session": session,
                    "status": "missing", "path": str(path), "note": "本地数据缺失，未产出任何数字",
                })
                continue
            try:
                segs = spec["loader"](path)
            except Exception as exc:  # 加载失败如实记录，不编造
                log(f"[{dataset}] S{subj:02d} {session}: 加载失败 {type(exc).__name__}: {exc}")
                status_rows.append({
                    "dataset": dataset, "subject": subj, "session": session,
                    "status": f"load_error:{type(exc).__name__}", "path": str(path), "note": str(exc)[:300],
                })
                continue
            hits = [c for c in CONTRACT_CH_NAMES if c in segs[0].ch_names]
            log(f"[{dataset}] S{subj:02d} {session}: {len(segs)} 段, "
                f"通道 {len(segs[0].ch_names)}, 契约命中 {len(hits)}/8, "
                f"试次 {sum(s.onsets.size for s in segs)}, 加载 {time.time()-t0:.1f}s")
            s_rows, c_rows = analyze_segments(
                segs, sfreq=segs[0].sfreq, cfg=cfg, thresholds=thresholds,
                trial_offset_seconds=spec["trial_offset"], label_keep=spec["label_keep"],
            )
            for r in s_rows:
                r.update({"dataset": dataset, "subject": subj, "session": session,
                          "contract_hits": "|".join(hits), "n_contract_hits": len(hits)})
            for r in c_rows:
                r.update({"dataset": dataset, "subject": subj, "session": session})
            summary_rows.extend(s_rows)
            channel_rows.extend(c_rows)
            status_rows.append({
                "dataset": dataset, "subject": subj, "session": session,
                "status": "ok", "path": str(path),
                "note": f"segments={len(segs)} channels={len(segs[0].ch_names)} "
                        f"contract_hits={len(hits)}/8",
            })
            del segs
            gc.collect()
            log(f"[{dataset}] S{subj:02d} {session}: 完成，用时 {time.time()-t0:.1f}s")
    return summary_rows, channel_rows, status_rows


# ==========================================================================
# 6) 输出
# ==========================================================================
SUMMARY_COLUMNS = [
    "dataset", "subject", "session", "scope", "stage", "n_channels", "n_contract_hits",
    "contract_hits", "n_segments", "n_samples", "raw_value_min_uv", "raw_value_max_uv",
    "n_windows_recording", "n_dirty_windows_recording", "artifact_rate_windows_recording",
    "n_windows_trial", "n_dirty_windows_trial", "artifact_rate_windows_trial",
    "n_trials", "n_dirty_trials", "artifact_rate_trials",
    "mean_dirty_window_frac_per_trial", "n_skipped_trials",
    "n_trials_dataset_flagged", "n_trials_both_flagged", "n_trials_ptp_only",
    "n_trials_dataset_only",
    "p_low_0p5_8_mean", "p_mi_8_30_mean", "p_hf_30_45_mean", "p_line_49_51_mean",
    "p_line_48_52_mean", "p_vhf_55_nyq_mean", "p_total_mean",
    "rel_mi_8_30_mean", "rel_line_49_51_mean", "rel_line_48_52_mean",
    "line_peak_ratio_50hz_mean",
    "n_flat", "n_high_amp", "n_low_amp", "n_corr_outlier", "n_bad_any",
]

CHANNEL_COLUMNS = [
    "dataset", "subject", "session", "scope", "stage", "channel",
    "std_uv", "p_total", "p_low_0p5_8", "p_mi_8_30", "p_line_49_51", "p_line_48_52",
    "rel_mi_8_30", "rel_line_49_51", "line_peak_ratio_50hz", "mean_abs_r", "z_std",
    "flag_flat", "flag_high_amp", "flag_low_amp", "flag_corr_outlier", "flag_any",
    "n_windows_channel_dirty", "ptp_max_window_uv",
]


def _fmt(v):
    if isinstance(v, float):
        if np.isnan(v):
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


def build_stage_delta(rows: Sequence[dict]) -> List[dict]:
    """按 (dataset, subject, session, scope) 抽出 raw 与最终阶段的对比行。

    **只是代理指标的差值/比值，不是 SNR 变化。**
    """
    keys = ("dataset", "subject", "session", "scope")
    grouped: Dict[tuple, Dict[str, dict]] = {}
    for r in rows:
        k = tuple(r[c] for c in keys)
        grouped.setdefault(k, {})[r["stage"]] = r
    out: List[dict] = []
    metrics = [
        "artifact_rate_windows_recording", "artifact_rate_windows_trial", "artifact_rate_trials",
        "rel_mi_8_30_mean", "rel_line_49_51_mean", "rel_line_48_52_mean",
        "line_peak_ratio_50hz_mean",
        "p_mi_8_30_mean", "p_line_49_51_mean", "p_total_mean",
        "n_bad_any",
    ]
    for k, stages in grouped.items():
        if "raw" not in stages or "bandpass_car" not in stages:
            continue
        a, b = stages["raw"], stages["bandpass_car"]
        row = {c: v for c, v in zip(keys, k)}
        row["n_channels"] = a["n_channels"]
        row["n_contract_hits"] = a.get("n_contract_hits", "")
        for m in metrics:
            va, vb = a.get(m), b.get(m)
            row[f"{m}__raw"] = va
            row[f"{m}__final"] = vb
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)) \
                    and np.isfinite(va) and np.isfinite(vb):
                row[f"{m}__delta"] = vb - va
                row[f"{m}__ratio_final_over_raw"] = (vb / va) if va != 0 else float("nan")
            else:
                row[f"{m}__delta"] = float("nan")
                row[f"{m}__ratio_final_over_raw"] = float("nan")
        out.append(row)
    return out


def build_summary(rows: Sequence[dict]) -> List[dict]:
    """按 (dataset, scope, stage) 对受试×session 求均值/中位数。"""
    grouped: Dict[tuple, List[dict]] = {}
    for r in rows:
        grouped.setdefault((r["dataset"], r["scope"], r["stage"]), []).append(r)
    metrics = [
        "artifact_rate_windows_recording", "artifact_rate_windows_trial", "artifact_rate_trials",
        "rel_mi_8_30_mean", "rel_line_49_51_mean", "rel_line_48_52_mean",
        "line_peak_ratio_50hz_mean",
        "p_mi_8_30_mean", "p_line_49_51_mean", "p_total_mean",
        "n_bad_any", "n_flat", "n_high_amp", "n_low_amp", "n_corr_outlier",
    ]
    out: List[dict] = []
    for (ds, scope, stage), rs in sorted(grouped.items()):
        row = {"dataset": ds, "scope": scope, "stage": stage,
               "n_subject_sessions": len(rs),
               "subjects": ",".join(sorted({str(r["subject"]) for r in rs}))}
        for m in metrics:
            vals = np.asarray([r[m] for r in rs], dtype=np.float64)
            vals = vals[np.isfinite(vals)]
            row[f"{m}__mean"] = float(vals.mean()) if vals.size else float("nan")
            row[f"{m}__median"] = float(np.median(vals)) if vals.size else float("nan")
            row[f"{m}__min"] = float(vals.min()) if vals.size else float("nan")
            row[f"{m}__max"] = float(vals.max()) if vals.size else float("nan")
        out.append(row)
    return out


def make_figures(summary_rows: Sequence[dict], out_dir: Path, log=print) -> List[Path]:
    """出图（matplotlib，可选）。图题一律标注「代理指标，非 SNR」。"""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as exc:  # pragma: no cover
        log(f"[fig] 跳过绘图：{type(exc).__name__}: {exc}")
        return []
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
    plt.rcParams["axes.unicode_minus"] = False

    agg = {(r["dataset"], r["scope"], r["stage"]): r for r in summary_rows}
    datasets = sorted({r["dataset"] for r in summary_rows})
    scopes = ["all", "contract"]
    made: List[Path] = []

    def _bars(ax, metric, title, ylabel, scope):
        width = 0.8 / max(1, len(datasets))
        xs = np.arange(len(STAGES))
        for i, ds in enumerate(datasets):
            vals = []
            for st in STAGES:
                r = agg.get((ds, scope, st))
                vals.append(np.nan if r is None else r[f"{metric}__mean"])
            ax.bar(xs + i * width - 0.4 + width / 2, vals, width=width, label=ds)
        ax.set_xticks(xs)
        ax.set_xticklabels(list(STAGES))
        ax.set_ylabel(ylabel)
        ax.set_title(f"{title}（scope={scope}；代理指标，非 SNR）", fontsize=10)
        ax.grid(alpha=0.3, axis="y")
        ax.legend(fontsize=8)

    for scope in scopes:
        fig, axes = plt.subplots(1, 4, figsize=(19, 4.2))
        _bars(axes[0], "rel_mi_8_30_mean", "8–30 Hz 相对功率占比", "P(8–30)/P(total)", scope)
        _bars(axes[1], "rel_line_49_51_mean", "50 Hz 线噪频段(49–51)相对占比", "P(49–51)/P(total)", scope)
        _bars(axes[2], "line_peak_ratio_50hz_mean", "50 Hz 线噪峰存在性",
               "PSD(50)/邻近中位数", scope)
        _bars(axes[3], "artifact_rate_windows_recording", "窗口级伪迹率(ptp≥阈值)", "不干净窗口比例", scope)
        fig.tight_layout()
        p = out_dir / f"fig_stage_power_artifact_{scope}.png"
        fig.savefig(p, dpi=150)
        plt.close(fig)
        made.append(p)

        fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
        _bars(axes[0], "artifact_rate_trials", "试次级伪迹率", "含脏窗口的试次比例", scope)
        _bars(axes[1], "n_bad_any", "被标记的异常通道数", "通道数", scope)
        _bars(axes[2], "p_total_mean", "全频段绝对功率", "µV²", scope)
        fig.tight_layout()
        p = out_dir / f"fig_stage_trial_badchannel_{scope}.png"
        fig.savefig(p, dpi=150)
        plt.close(fig)
        made.append(p)

    for p in made:
        log(f"[fig] 写入 {p}")
    return made


# ==========================================================================
# 7) 命令行入口
# ==========================================================================
def load_preprocess_config(config_path: Optional[str]) -> Tuple[PreprocessConfig, str]:
    """优先读在线配置文件（configs/default.yaml），缺失时回落到 dataclass 默认值。"""
    if config_path:
        from bci_decoder.config import Config

        return Config.load(config_path).preprocess, config_path
    default = _BCI_ROOT / "configs" / "default.yaml"
    if default.is_file():
        from bci_decoder.config import Config

        return Config.load(str(default)).preprocess, str(default)
    return PreprocessConfig(), "PreprocessConfig dataclass 默认值（未找到 configs/default.yaml）"


def main(argv: Optional[Sequence[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="N1 信号质量与伪迹量化（代理指标，非 SNR；不产出任何准确率）")
    parser.add_argument("--datasets", default="bci2a,openbmi",
                        help="逗号分隔：bci2a,openbmi")
    parser.add_argument("--subjects", default="",
                        help="逗号分隔的受试号；留空用各数据集默认受试")
    parser.add_argument("--data-root", default=str(_REPO_ROOT / ".deepworks" / "mne_data"))
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--config", default="", help="在线配置文件路径（默认 configs/default.yaml）")
    parser.add_argument("--no-figures", action="store_true")
    parser.add_argument("--flat-abs-floor-uv", type=float, default=BadChannelThresholds.flat_abs_floor_uv)
    parser.add_argument("--flat-rel", type=float, default=BadChannelThresholds.flat_rel)
    parser.add_argument("--amp-z", type=float, default=BadChannelThresholds.amp_z)
    parser.add_argument("--corr-z", type=float, default=BadChannelThresholds.corr_z)
    parser.add_argument("--min-scale", type=float, default=BadChannelThresholds.min_scale)
    args = parser.parse_args(argv)

    cfg, cfg_src = load_preprocess_config(args.config or None)
    thresholds = BadChannelThresholds(
        flat_abs_floor_uv=args.flat_abs_floor_uv, flat_rel=args.flat_rel,
        amp_z=args.amp_z, corr_z=args.corr_z, min_scale=args.min_scale,
    )
    datasets = [d.strip() for d in args.datasets.split(",") if d.strip()]
    for d in datasets:
        if d not in DATASETS:
            print(f"[ERR] 未知数据集 {d}（可选：{','.join(DATASETS)}）", file=sys.stderr)
            return 2

    if args.out_dir:
        out_dir = Path(args.out_dir).resolve()
    else:
        out_dir = (_REPO_ROOT / "docs" / "evidence" /
                   f"N1_signal_quality_{time.strftime('%Y%m%d')}").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    lines: List[str] = []

    def log(msg):
        print(msg)
        lines.append(str(msg))

    log("=" * 74)
    log("[N1] 信号质量与伪迹量化 —— 代理指标（proxy），不是 SNR；不产出任何准确率")
    log(f"[N1] out_dir = {out_dir}")
    log(f"[N1] 预处理配置来源 = {cfg_src}")
    log(f"[N1] preprocess = {asdict(cfg)}")
    log(f"[N1] 坏道阈值（工程默认初值，待人工拍板） = {asdict(thresholds)}")
    log(f"[N1] 滑窗 {WINDOW_SECONDS}s / 步长 {STEP_SECONDS}s（冻结契约）；"
        f"试次段 {TRIAL_SECONDS}s；每段丢弃开头 {SETTLE_SECONDS}s 瞬态")
    log(f"[N1] python={platform.python_version()} numpy={np.__version__} "
        f"scipy={__import__('scipy').__version__}")
    log("=" * 74)

    all_summary: List[dict] = []
    all_channel: List[dict] = []
    all_status: List[dict] = []
    t_all = time.time()
    for ds in datasets:
        subjects = ([int(s) for s in args.subjects.split(",") if s.strip()]
                    if args.subjects else DATASETS[ds]["default_subjects"])
        log(f"[N1] === 数据集 {ds}，受试 {subjects} ===")
        s_rows, c_rows, st_rows = run_dataset(
            ds, subjects, Path(args.data_root), cfg, thresholds, log=log)
        all_summary.extend(s_rows)
        all_channel.extend(c_rows)
        all_status.extend(st_rows)

    write_csv(out_dir / "quality_per_subject_stage.csv", SUMMARY_COLUMNS, all_summary)
    write_csv(out_dir / "quality_per_channel.csv", CHANNEL_COLUMNS, all_channel)
    status_cols = ["dataset", "subject", "session", "status", "path", "note"]
    write_csv(out_dir / "quality_data_status.csv", status_cols, all_status)

    delta_rows = build_stage_delta(all_summary)
    if delta_rows:
        delta_cols = list(delta_rows[0].keys())
        write_csv(out_dir / "quality_stage_delta.csv", delta_cols, delta_rows)
    summary_rows = build_summary(all_summary)
    if summary_rows:
        write_csv(out_dir / "quality_summary.csv", list(summary_rows[0].keys()), summary_rows)

    if not args.no_figures and all_summary:
        make_figures(summary_rows, out_dir, log=log)

    manifest = {
        "script": str(_SCRIPT_PATH),
        "out_dir": str(out_dir),
        "datasets": datasets,
        "data_root": str(Path(args.data_root).resolve()),
        "preprocess_config_source": cfg_src,
        "preprocess_config": asdict(cfg),
        "bad_channel_thresholds": asdict(thresholds),
        "window_seconds": WINDOW_SECONDS,
        "step_seconds": STEP_SECONDS,
        "trial_seconds": TRIAL_SECONDS,
        "settle_seconds": SETTLE_SECONDS,
        "stages": list(STAGES),
        "bands": {k: list(v) for k, v in BANDS.items()},
        "total_band": list(TOTAL_BAND),
        "psd_segment_seconds": PSD_SEGMENT_SECONDS,
        "contract_channels": CONTRACT_CH_NAMES,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": __import__("scipy").__version__,
        "platform": platform.platform(),
        "n_summary_rows": len(all_summary),
        "n_channel_rows": len(all_channel),
        "n_status_rows": len(all_status),
        "elapsed_seconds": round(time.time() - t_all, 1),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "所有数字均为内部工程证据的代理指标（proxy），不是 SNR，不含任何准确率。",
    }
    (out_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    log("-" * 74)
    log(f"[N1] 写出：quality_per_subject_stage.csv（{len(all_summary)} 行）")
    log(f"[N1] 写出：quality_per_channel.csv（{len(all_channel)} 行）")
    log(f"[N1] 写出：quality_data_status.csv（{len(all_status)} 行）")
    log(f"[N1] 写出：quality_stage_delta.csv（{len(delta_rows)} 行）")
    log(f"[N1] 写出：quality_summary.csv（{len(summary_rows)} 行）")
    log("[N1] 写出：run_manifest.json")
    log(f"[N1] 总用时 {time.time()-t_all:.1f}s")
    (out_dir / "run_log.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
