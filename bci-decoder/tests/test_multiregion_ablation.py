# -*- coding: utf-8 -*-
"""multiregion_ablation.py 的单元测试（纯 numpy/sklearn 逻辑，**不需要 mne**）。

覆盖：通道分组定义与嵌套完整性、子集映射保序、缺通道/重名/顺序错显式报错、
冻结窗口口径（2.0 s / 0.5 s）、trial-major 窗口化顺序、子集内 CAR、
trial 级投票、逐组评测骨架与汇总 Δ。

红线相关：通道顺序即语义（AGENTS.md 红线 4）——顺序错必须报错，不得静默重排。
"""

from __future__ import annotations

import importlib.util
import os

import numpy as np
import pytest

# scripts/ 不是包，用 importlib 从文件加载（与 test_calibrate.py 一致）
_SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
_SPEC = importlib.util.spec_from_file_location(
    "multiregion_ablation", os.path.join(_SCRIPTS, "multiregion_ablation.py")
)
ma = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ma)

CONTRACT = list(ma.CONTRACT_CHANNELS)


# ---------------------------------------------------------------- 分组定义


def test_contract_is_frozen_eight_channels_in_order():
    assert CONTRACT == ["C3", "Cz", "C4", "CP3", "CP4", "P3", "P4", "Oz"]
    assert len(CONTRACT) == 8


def test_three_groups_present_and_nested():
    assert list(ma.GROUPS) == ["motor", "motor_parietal", "motor_parietal_occipital"]
    motor = ma.GROUPS["motor"]
    mp = ma.GROUPS["motor_parietal"]
    mpo = ma.GROUPS["motor_parietal_occipital"]
    assert len(motor) == 5
    assert len(mp) == 7
    assert len(mpo) == 8
    assert set(motor) < set(mp) < set(mpo)


def test_group_order_follows_contract_order_no_reorder():
    for name, chans in ma.GROUPS.items():
        idx = [CONTRACT.index(c) for c in chans]
        assert idx == sorted(idx), f"{name} 违反契约顺序（不得重排）"
        assert set(chans) <= set(CONTRACT), f"{name} 含契约外通道"


def test_full_group_equals_contract():
    assert list(ma.GROUPS["motor_parietal_occipital"]) == CONTRACT


def test_group_labels_cover_all_groups():
    assert set(ma.GROUP_LABELS) == set(ma.GROUPS)


def test_resolve_group_unknown_raises():
    with pytest.raises(ma.ChannelContractError):
        ma.resolve_group("frontal")


def test_resolve_group_returns_copy():
    got = ma.resolve_group("motor")
    assert got == ma.GROUPS["motor"]
    assert isinstance(got, tuple)


# ---------------------------------------------------------------- 子集映射


def test_contract_positions_keeps_order():
    assert ma.contract_positions(["C3", "Cz", "C4", "CP3", "CP4"]) == (0, 1, 2, 3, 4)
    assert ma.contract_positions(["C3", "Cz", "C4", "CP3", "CP4", "P3", "P4"]) == (0, 1, 2, 3, 4, 5, 6)
    assert ma.contract_positions(CONTRACT) == tuple(range(8))


def test_contract_positions_rejects_out_of_contract_channel():
    with pytest.raises(ma.ChannelContractError):
        ma.contract_positions(["C3", "Fz"])  # 不允许加前额通道


def test_pick_indices_basic():
    assert ma.pick_indices(CONTRACT, ["C3", "Oz"]) == (0, 7)


def test_pick_indices_missing_channel_raises():
    with pytest.raises(ma.ChannelContractError, match="缺通道"):
        ma.pick_indices(["C3", "Cz", "C4", "CP3", "CP4", "P1", "Pz", "POz"], CONTRACT)


def test_pick_indices_duplicate_raises():
    with pytest.raises(ma.ChannelContractError, match="重名"):
        ma.pick_indices(["C3", "C3", "Cz"], ["C3"])


def test_assert_contract_order_ok():
    ma.assert_contract_order(CONTRACT)  # 不抛


def test_assert_contract_order_swapped_raises():
    bad = list(CONTRACT)
    bad[0], bad[1] = bad[1], bad[0]  # C3 <-> Cz
    with pytest.raises(ma.ChannelContractError, match="顺序"):
        ma.assert_contract_order(bad)


def test_assert_contract_order_wrong_name_raises():
    bad = list(CONTRACT)
    bad[-1] = "POz"
    with pytest.raises(ma.ChannelContractError):
        ma.assert_contract_order(bad)


def test_select_channels_picks_right_columns():
    X = np.arange(2 * 8 * 4, dtype=float).reshape(2, 8, 4)
    sub = ma.select_channels(X, ["C3", "P4", "Oz"], CONTRACT)
    assert sub.shape == (2, 3, 4)
    assert np.array_equal(sub[:, 0], X[:, 0])
    assert np.array_equal(sub[:, 1], X[:, 6])
    assert np.array_equal(sub[:, 2], X[:, 7])


def test_select_channels_channel_count_mismatch_raises():
    X = np.zeros((2, 7, 4))
    with pytest.raises(ma.ChannelContractError):
        ma.select_channels(X, ["C3"], CONTRACT)


def test_bci2a_has_no_parietal_occipital_contract_channels():
    # 2a 无 P3/P4/Oz → 完整契约分组必然报错
    assert "P3" not in ma.BCI2A_CH_NAMES
    assert "P4" not in ma.BCI2A_CH_NAMES
    assert "Oz" not in ma.BCI2A_CH_NAMES
    with pytest.raises(ma.ChannelContractError, match="缺通道"):
        ma.pick_indices(ma.BCI2A_CH_NAMES, CONTRACT)


def test_bci2a_groups_are_motor_only():
    assert set(ma.BCI2A_GROUPS) == {"motor_core", "motor"}
    for chans in ma.BCI2A_GROUPS.values():
        assert "P3" not in chans and "P4" not in chans and "Oz" not in chans
        assert set(chans) <= set(ma.BCI2A_CH_NAMES)


# ---------------------------------------------------------------- 冻结口径


def test_window_and_step_are_frozen_contract():
    assert ma.SFREQ == 250.0
    assert ma.WINDOW_SECONDS == 2.0 and ma.STEP_SECONDS == 0.5
    assert ma.WINDOW == 500 and ma.STEP == 125


def test_window_starts():
    assert list(ma.window_starts()) == [250, 375, 500]
    assert len(ma.window_starts()) == 3  # 每 trial 3 窗


def test_trials_to_windows_is_trial_major():
    X = np.zeros((2, 8, ma.N_EPOCH))
    X[0] = 1.0
    X[1] = 2.0
    W = ma.trials_to_windows(X)
    assert W.shape == (2 * len(ma.window_starts()), 8, ma.WINDOW)
    # 前 3 个窗口来自 trial0，后 3 个来自 trial1（与 np.repeat(y, n_win) 对齐）
    n = len(ma.window_starts())
    assert np.allclose(W[:n], 1.0)
    assert np.allclose(W[n:], 2.0)


def test_trials_to_windows_wrong_length_raises():
    with pytest.raises(ma.ChannelContractError):
        ma.trials_to_windows(np.zeros((2, 8, ma.N_EPOCH - 1)))


def test_car_removes_channel_mean():
    X = np.random.default_rng(0).standard_normal((3, 5, 100))
    Y = ma.car(X)
    assert np.allclose(Y.mean(axis=-2), 0.0, atol=1e-12)


def test_prepare_windows_car_is_within_subset():
    X = np.random.default_rng(1).standard_normal((4, 8, ma.N_EPOCH))
    W = ma.prepare_windows(X, ma.GROUPS["motor"], CONTRACT)
    assert W.shape == (4 * 3, 5, ma.WINDOW)
    assert np.allclose(W.mean(axis=1), 0.0, atol=1e-12)  # 子集内 CAR


# ---------------------------------------------------------------- 指标


def test_trial_vote_majority():
    pred = np.array([0, 0, 1, 1, 1, 0])  # trial0: 0,0,1 -> 0 ; trial1: 1,1,0 -> 1
    y = np.array([0, 1])
    assert list(ma.trial_vote(pred, 3, y)) == [0, 1]


def test_trial_vote_size_mismatch_raises():
    with pytest.raises(ma.ChannelContractError):
        ma.trial_vote(np.zeros(5, int), 3, np.zeros(2, int))


# ---------------------------------------------------------------- 评测骨架


class _Recorder:
    """记录 fit/predict 收到的形状，返回固定预测（避免真实建模，测试更快）。"""

    def __init__(self, store):
        self.store = store

    def fit(self, X, y):
        self.store.append(("fit", X.shape[1], X.shape[0]))
        return self

    def predict(self, X):
        self.store.append(("predict", X.shape[1], X.shape[0]))
        return np.zeros(X.shape[0], dtype=int)


def _toy(n_tr=6, n_te=6):
    rng = np.random.default_rng(0)
    Xtr = rng.standard_normal((n_tr, 8, ma.N_EPOCH))
    Xte = rng.standard_normal((n_te, 8, ma.N_EPOCH))
    ytr = np.array([0, 1] * (n_tr // 2))
    yte = np.array([0, 1] * (n_te // 2))
    return Xtr, ytr, Xte, yte


def test_evaluate_groups_runs_every_group_with_expected_channel_count():
    Xtr, ytr, Xte, yte = _toy()
    store = []
    rows = ma.evaluate_groups(
        Xtr, ytr, Xte, yte, pipeline_factory=lambda: _Recorder(store)
    )
    assert [r["group"] for r in rows] == list(ma.GROUPS)
    assert [r["n_channels"] for r in rows] == [5, 7, 8]
    assert [r["channels"] for r in rows] == ["+".join(g) for g in ma.GROUPS.values()]
    fit_ch = [s[1] for s in store if s[0] == "fit"]
    assert fit_ch == [5, 7, 8]
    for r in rows:
        assert r["n_test_windows"] == len(yte) * 3
        assert r["n_train_windows"] == len(ytr) * 3
        assert -1.0 <= r["kappa_window"] <= 1.0
        assert 0.0 <= r["acc_window"] <= 1.0


def test_evaluate_groups_rejects_wrong_channel_count():
    Xtr, ytr, Xte, yte = _toy()
    with pytest.raises(ma.ChannelContractError):
        ma.evaluate_groups(
            Xtr[:, :7], ytr, Xte, yte, pipeline_factory=lambda: _Recorder([])
        )


def test_evaluate_groups_rejects_non_3d():
    Xtr, ytr, Xte, yte = _toy()
    with pytest.raises(ma.ChannelContractError):
        ma.evaluate_groups(
            Xtr[0], ytr, Xte, yte, pipeline_factory=lambda: _Recorder([])
        )


def test_summarize_deltas_against_baseline():
    rows = [
        {"group": "motor", "kappa_window": 0.10, "kappa_trial": 0.20},
        {"group": "motor", "kappa_window": 0.30, "kappa_trial": 0.40},
        {"group": "motor_parietal", "kappa_window": 0.20, "kappa_trial": 0.50},
        {"group": "motor_parietal", "kappa_window": 0.40, "kappa_trial": 0.70},
    ]
    out = {s["group"]: s for s in ma.summarize(rows, baseline="motor")}
    assert out["motor"]["mean_kappa_window"] == pytest.approx(0.20)
    assert out["motor"]["delta_kappa_window"] == pytest.approx(0.0)
    assert out["motor_parietal"]["mean_kappa_window"] == pytest.approx(0.30)
    assert out["motor_parietal"]["delta_kappa_window"] == pytest.approx(0.10)
    assert out["motor_parietal"]["delta_kappa_trial"] == pytest.approx(0.30)


def test_few_shot_train_idx_takes_first_n_per_class():
    y = np.array([0, 0, 0, 1, 1, 1])
    idx = ma._few_shot_train_idx(y, n_per_class=2)
    assert list(idx) == [0, 1, 3, 4]


def test_paired_deltas_aligns_by_subject():
    rows = [
        {"subject": 1, "group": "motor", "kappa_window": 0.2},
        {"subject": 2, "group": "motor", "kappa_window": 0.4},
        {"subject": 1, "group": "motor_parietal", "kappa_window": 0.3},
        {"subject": 2, "group": "motor_parietal", "kappa_window": 0.1},
    ]
    d = ma.paired_deltas(rows, "motor", "motor_parietal", "kappa_window")
    assert list(d) == pytest.approx([0.1, -0.3])


def test_paired_deltas_only_uses_shared_subjects():
    rows = [
        {"subject": 1, "group": "a", "kappa_window": 0.2},
        {"subject": 1, "group": "b", "kappa_window": 0.5},
        {"subject": 2, "group": "b", "kappa_window": 0.9},
    ]
    d = ma.paired_deltas(rows, "a", "b", "kappa_window")
    assert d.size == 1 and d[0] == pytest.approx(0.3)


def test_bootstrap_mean_ci_brackets_mean_and_is_deterministic():
    d = np.array([0.1, 0.2, 0.3, -0.1, 0.0])
    mean, lo, hi = ma.bootstrap_mean_ci(d, n_boot=2000, seed=0)
    assert mean == pytest.approx(0.1)
    assert lo <= mean <= hi
    assert ma.bootstrap_mean_ci(d, n_boot=2000, seed=0) == (mean, lo, hi)


def test_bootstrap_mean_ci_empty_returns_nan():
    assert all(np.isnan(v) for v in ma.bootstrap_mean_ci([]))


def test_build_pipeline_requires_mne():
    """build_pipeline 只在建模时导入 mne；.venv 下应给出明确环境提示。"""
    try:
        import mne  # noqa: F401
    except ImportError:
        with pytest.raises(RuntimeError, match="mne"):
            ma.build_pipeline()
    else:  # 含 mne 的环境下只验证返回的管线结构
        pipe = ma.build_pipeline()
        assert len(pipe.steps) == 2
