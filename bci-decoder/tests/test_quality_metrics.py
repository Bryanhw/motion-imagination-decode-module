"""quality_metrics.py 指标函数的单元测试。

**只验证指标函数本身在"已知性质的合成信号"上的正确性**，
不对任何算法/解码性能下结论（红线 5：synth 数据不可用于评估算法性能）。

覆盖：
  * 注入 50 Hz 正弦 → 因果陷波后 50 Hz 频段功率显著下降；
  * 注入大幅尖峰 → 该窗口被标记为不干净（口径与在线 preprocess.py 一致）；
  * 平坦通道 / 异常高幅通道 / 与其余通道不相关的通道 → 被对应判据识别；
  * 滑窗与试次窗口表不越界、不跨试次边界；
  * 指标函数本身不需要 mne（标准 .venv 可跑）。
"""

from __future__ import annotations

import importlib.util
import os
import sys

import numpy as np
import pytest

_SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
_SPEC = importlib.util.spec_from_file_location(
    "quality_metrics", os.path.join(_SCRIPTS, "quality_metrics.py")
)
qm = importlib.util.module_from_spec(_SPEC)
# 必须先登记到 sys.modules：脚本用了 @dataclass + postponed annotations，
# dataclasses 需要 sys.modules[cls.__module__] 才能解析注解。
sys.modules["quality_metrics"] = qm
_SPEC.loader.exec_module(qm)

SFREQ = 250.0
N = 250 * 20          # 20 s
T = np.arange(N) / SFREQ


def _mu_beta(n_ch=4, amp=10.0, seed=0):
    """一段"干净"的 mu/beta 合成信号（不含线噪、不含尖峰）。"""
    rng = np.random.default_rng(seed)
    x = np.zeros((n_ch, N))
    for c in range(n_ch):
        phase = rng.uniform(0, 2 * np.pi, size=2)
        x[c] = amp * np.sin(2 * np.pi * 12.0 * T + phase[0]) \
            + 0.5 * amp * np.sin(2 * np.pi * 20.0 * T + phase[1])
    return x


# ---------------------------------------------------------------- 基础性质
def test_module_has_no_mne_dependency():
    """指标函数只用 numpy/scipy：模块里不应出现 mne 符号。"""
    assert not hasattr(qm, "mne")
    assert qm.SFREQ == 250.0
    assert qm.WINDOW_SECONDS == 2.0        # 冻结契约
    assert qm.STEP_SECONDS == 0.5          # 冻结契约


def test_pure_mu_sine_relative_power_is_high():
    x = _mu_beta()
    rel = qm.relative_band_power(x, SFREQ, (8.0, 30.0))
    assert rel.shape == (4,)
    assert np.all(rel > 0.95), rel


def test_band_power_matches_analytic_amplitude():
    """单一 10 Hz 正弦，幅值 A → 功率 A²/2（Welch 积分应接近该值）。"""
    a = 8.0
    x = (a * np.sin(2 * np.pi * 10.0 * T))[None, :]
    powers = qm.absolute_band_powers(x, SFREQ)
    assert powers["mi_8_30"][0] == pytest.approx(a ** 2 / 2, rel=0.05)


def test_absolute_band_powers_keys_and_shapes():
    x = _mu_beta(n_ch=3)
    p = qm.absolute_band_powers(x, SFREQ)
    for key in ("low_0p5_8", "mi_8_30", "hf_30_45", "line_49_51", "line_48_52", "total"):
        assert key in p
        assert p[key].shape == (3,)
    # 分母固定为 total，各频段占比应在 [0, 1]
    rel = qm.relative_band_power(x, SFREQ, (8.0, 30.0))
    assert np.all((rel >= 0) & (rel <= 1))


# ---------------------------------------------------------------- 陷波
def test_line_peak_ratio_detects_real_line_and_flat_floor():
    """线噪峰存在性：有 50 Hz 窄带线噪 → 比值远大于 1；只有宽带噪声 → 约等于 1。"""
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 5.0, size=(2, N))
    with_line = noise + 15.0 * np.sin(2 * np.pi * 50.0 * T)[None, :]
    assert np.all(qm.line_peak_ratio(with_line, SFREQ) > 5.0)
    assert np.all(qm.line_peak_ratio(noise, SFREQ) < 2.0)


def test_line_peak_ratio_drops_after_notch():
    """陷波后 50 Hz 处变成凹口，比值远小于 1。"""
    rng = np.random.default_rng(8)
    x = rng.normal(0, 5.0, size=(2, N)) + 15.0 * np.sin(2 * np.pi * 50.0 * T)[None, :]
    cfg = qm.PreprocessConfig()
    sos_n, _ = qm.design_filters(SFREQ, cfg)
    assert np.all(qm.line_peak_ratio(qm.causal_filter(x, sos_n), SFREQ) < 0.2)


def test_notch_reduces_50hz_power():
    """注入 50 Hz 正弦 → 陷波后 49–51 Hz 频段的绝对功率与占比都显著下降。"""
    x = _mu_beta(amp=10.0) + 30.0 * np.sin(2 * np.pi * 50.0 * T)[None, :]
    cfg = qm.PreprocessConfig()
    stages = qm.build_stages(x, SFREQ, cfg)

    p_raw = qm.absolute_band_powers(stages["raw"], SFREQ)
    p_notch = qm.absolute_band_powers(stages["notch"], SFREQ)
    rel_raw = qm.line_noise_ratio(stages["raw"], SFREQ, 50.0, 1.0)
    rel_notch = qm.line_noise_ratio(stages["notch"], SFREQ, 50.0, 1.0)

    assert p_notch["line_49_51"][0] < 0.05 * p_raw["line_49_51"][0]
    assert np.all(rel_notch < 0.05 * rel_raw)


def test_bandpass_removes_out_of_band_power():
    """带通后 8–30 Hz 之外的绝对功率应远低于原始。

    注意：4 阶 Butterworth 带通是有限滚降，8 Hz 附近仍有少量泄漏，
    因此只要求带外功率下降一个量级以上（>85%），不要求归零。
    """
    rng = np.random.default_rng(1)
    x = _mu_beta() + rng.normal(0, 20.0, size=(4, N))     # 宽带噪声
    cfg = qm.PreprocessConfig()
    stages = qm.build_stages(x, SFREQ, cfg)
    p_raw = qm.absolute_band_powers(stages["raw"], SFREQ)
    p_band = qm.absolute_band_powers(stages["bandpass"], SFREQ)
    assert p_band["low_0p5_8"].sum() < 0.15 * p_raw["low_0p5_8"].sum()
    assert p_band["vhf_55_nyq"].sum() < 0.05 * p_raw["vhf_55_nyq"].sum()


def test_stages_are_causal_sosfilt_not_filtfilt():
    """阶段结果必须等于因果 sosfilt 的输出（零初值），不得是零相位结果。"""
    from scipy.signal import sosfilt, sosfiltfilt

    x = _mu_beta(n_ch=2)
    cfg = qm.PreprocessConfig()
    sos_n, sos_b = qm.design_filters(SFREQ, cfg)
    stages = qm.build_stages(x, SFREQ, cfg)
    assert np.allclose(stages["notch"], sosfilt(sos_n, x, axis=-1))
    assert np.allclose(stages["bandpass"], sosfilt(sos_b, sosfilt(sos_n, x, axis=-1), axis=-1))
    # 零相位结果与因果结果不同（本测试锁死"不得用 filtfilt"）
    assert not np.allclose(stages["bandpass"], sosfiltfilt(sos_b, x, axis=-1))


def test_notch_transient_can_increase_ptp():
    """陷波器对基线阶跃有 50 Hz 衰减振荡瞬态，瞬时峰峰值可略大于输入。

    这解释了「同一 200 µV 阈值下，陷波阶段的窗口级伪迹率有时略高于原始阶段」，
    属于同阈值跨阶段比较的口径局限，**不是**陷波引入了伪迹。
    """
    from scipy.signal import iirnotch, sosfilt, tf2sos

    x = np.zeros(N)
    x[N // 2:] = 150.0                       # 150 µV 基线阶跃
    b, a = iirnotch(50.0, 30.0, fs=SFREQ)
    y = sosfilt(tf2sos(b, a), x)
    assert np.ptp(x) == pytest.approx(150.0)
    assert np.ptp(y) > np.ptp(x)
    # 瞬态是衰减的：远端必须回到基线
    assert abs(y[-1] - 150.0) < 1.0


def test_car_matches_online_definition():
    x = _mu_beta(n_ch=4)
    y = qm.common_average_reference(x)
    assert np.allclose(y.mean(axis=0), 0.0, atol=1e-9)
    assert y.shape == x.shape


# ---------------------------------------------------------------- 伪迹
def test_spike_window_is_flagged():
    """注入 500 µV 尖峰 → 覆盖它的窗口被判为不干净，其余窗口干净。"""
    x = _mu_beta(n_ch=4, amp=10.0)          # 峰峰值约 30 µV，远低于阈值
    spike_at = int(6.0 * SFREQ)
    x[0, spike_at] += 500.0

    window, step = int(2.0 * SFREQ), int(0.5 * SFREQ)
    starts = qm.sliding_starts(N, window, step)
    ptp = qm.window_ptp(x, window, step, starts)
    flags = qm.artifact_flags(ptp, 200.0)

    dirty_starts = starts[flags]
    assert dirty_starts.size > 0
    # 每个脏窗口都必须覆盖尖峰所在采样点
    for s in dirty_starts:
        assert s <= spike_at < s + window
    # 干净窗口里不应有尖峰
    for s in starts[~flags]:
        assert not (s <= spike_at < s + window)

    stat = qm.artifact_rate(ptp, 200.0)
    assert stat["n_windows"] == starts.size
    assert stat["n_dirty"] == int(flags.sum())
    assert stat["rate"] == pytest.approx(int(flags.sum()) / starts.size)


def test_no_spike_means_zero_artifact_rate():
    x = _mu_beta(n_ch=4, amp=10.0)
    window, step = int(2.0 * SFREQ), int(0.5 * SFREQ)
    ptp = qm.window_ptp(x, window, step)
    stat = qm.artifact_rate(ptp, 200.0)
    assert stat["n_dirty"] == 0
    assert stat["rate"] == 0.0


def test_artifact_threshold_boundary_matches_online():
    """在线是 ``np.all(ptp < thr)``，因此 ptp == thr 判为不干净。"""
    ptp = np.array([[199.9], [200.0], [200.1]])
    flags = qm.artifact_flags(ptp, 200.0)
    assert flags.tolist() == [False, True, True]


def test_any_channel_triggers_window():
    """窗口内任一通道超阈值即判脏（与在线一致）。"""
    ptp = np.array([[10.0, 20.0, 250.0]])
    assert qm.artifact_flags(ptp, 200.0).tolist() == [True]


def test_trial_artifact_stats_counts_trials():
    """试次级统计：注入尖峰的试次被判脏，且窗口不跨试次边界。"""
    x = _mu_beta(n_ch=2, amp=10.0)
    onsets = [int(t * SFREQ) for t in (1.0, 6.0, 11.0)]
    x[0, onsets[1] + int(1.0 * SFREQ)] += 600.0     # 落在第 2 个试次内

    st = qm.trial_artifact_stats(x, onsets, trial_seconds=4.0, sfreq=SFREQ,
                                 window_seconds=2.0, step_seconds=0.5, threshold_uv=200.0)
    assert st["n_trials"] == 3
    assert st["n_dirty_trials"] == 1
    assert st["dirty_trial_rate"] == pytest.approx(1 / 3)
    # 4 s 试次、2 s 窗、0.5 s 步长 → 每试次 5 个窗口
    assert st["n_windows"] == 15
    assert 0.0 < st["mean_dirty_window_frac"] <= 1.0


def test_trial_windows_never_cross_trial_boundary():
    window, step, trial_len = int(2.0 * SFREQ), int(0.5 * SFREQ), int(4.0 * SFREQ)
    onsets = [0, 1000, 2000]
    starts, tidx, skipped = qm.trial_window_table(onsets, trial_len, window, step, 2500)
    assert skipped == 1                      # 最后一个试次越界被跳过
    for s, k in zip(starts, tidx):
        assert onsets[k] <= s
        assert s + window <= onsets[k] + trial_len
    assert set(tidx.tolist()) == {0, 1}


def test_sliding_starts_bounds():
    starts = qm.sliding_starts(n_samples=1000, window=500, step=125, settle=0)
    assert starts[0] == 0
    assert starts[-1] + 500 <= 1000
    assert np.all(np.diff(starts) == 125)
    assert qm.sliding_starts(n_samples=100, window=500, step=125).size == 0


# ---------------------------------------------------------------- 坏道
def test_flat_channel_detected():
    x = _mu_beta(n_ch=5)
    x[3] = 0.0                                  # 常量通道
    rep = qm.bad_channel_report(x)
    assert rep["flag_flat"][3]
    assert not rep["flag_flat"][[0, 1, 2, 4]].any()


def test_high_amplitude_channel_detected():
    x = _mu_beta(n_ch=6)
    x[2] = x[2] * 20.0                          # 幅度放大 20 倍
    rep = qm.bad_channel_report(x)
    assert rep["flag_high_amp"][2]
    assert not rep["flag_high_amp"][[0, 1, 3, 4, 5]].any()
    assert not rep["flag_low_amp"].any()


def test_uncorrelated_channel_detected():
    rng = np.random.default_rng(3)
    latent = rng.normal(0, 10.0, size=N)
    x = np.stack([latent + rng.normal(0, 1.0, size=N) for _ in range(7)])
    x = np.vstack([x, rng.normal(0, 10.0, size=N)])      # 第 8 个通道与其它无关
    rep = qm.bad_channel_report(x)
    assert rep["flag_corr_outlier"][7]
    assert not rep["flag_corr_outlier"][:7].any()
    assert rep["mean_abs_r"][7] < 0.2
    assert rep["mean_abs_r"][0] > 0.8


def test_healthy_channels_have_no_flags():
    rng = np.random.default_rng(5)
    latent = rng.normal(0, 10.0, size=N)
    x = np.stack([latent + rng.normal(0, 1.0, size=N) for _ in range(8)])
    rep = qm.bad_channel_report(x)
    assert not rep["flag_any"].any()


def test_flat_channel_mask_threshold():
    std = np.array([10.0, 10.0, 10.0, 0.0])
    assert qm.flat_channel_mask(std).tolist() == [False, False, False, True]


def test_robust_z_min_scale_prevents_false_positives():
    """多数通道数值几乎相同（MAD 退化）时，尺度下限避免把正常通道判成异常。"""
    v = np.array([0.900, 0.901, 0.899, 0.900, 0.902, 0.898, 0.900, 0.05])
    z = qm.robust_z(v, min_scale=0.05)
    assert abs(z[-1]) > 3.0
    assert np.all(np.abs(z[:-1]) < 3.0)


# ---------------------------------------------------------------- 数据加载
def test_missing_file_raises_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="不存在"):
        qm.load_bci2a_file(tmp_path / "A99T.mat")
    with pytest.raises(FileNotFoundError, match="不存在"):
        qm.load_openbmi_file(tmp_path / "nope.mat")


# ---------------------------------------------------------------- 端到端（合成）
def test_analyze_segments_smoke():
    """整条分析链在合成信号上能跑通，且字段齐全（不解读任何性能）。"""
    x = _mu_beta(n_ch=8, amp=10.0)
    x = np.vstack([x, x])                     # 16 通道
    ch = [f"Ch{i}" for i in range(15)] + ["C3"]
    seg = qm.Segment(x=x, ch_names=ch, sfreq=SFREQ,
                     onsets=np.array([int(1.0 * SFREQ), int(8.0 * SFREQ)]),
                     labels=np.array([1, 2]), artifact_flags=np.array([0, 1]), name="synth")
    s_rows, c_rows = qm.analyze_segments(
        [seg], sfreq=SFREQ, cfg=qm.PreprocessConfig(),
        thresholds=qm.BadChannelThresholds(),
        trial_offset_seconds=0.0, label_keep=(1, 2),
    )
    scopes = {r["scope"] for r in s_rows}
    assert scopes == {"all", "contract"}
    assert {r["stage"] for r in s_rows} == set(qm.STAGES)
    for r in s_rows:
        for key in ("n_windows_recording", "artifact_rate_windows_recording",
                    "n_trials", "artifact_rate_trials", "rel_mi_8_30_mean",
                    "rel_line_49_51_mean", "line_peak_ratio_50hz_mean",
                    "n_flat", "n_high_amp", "n_corr_outlier"):
            assert key in r
    # contract scope 只保留契约里存在的那一个通道（C3），顺序即语义
    contract_rows = [r for r in c_rows if r["scope"] == "contract"]
    assert {r["channel"] for r in contract_rows} == {"C3"}
    all_rows = [r for r in c_rows if r["scope"] == "all"]
    assert len(all_rows) == 16 * len(qm.STAGES)
