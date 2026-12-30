"""N2 校准质量门（scripts/calibration_gate.py）的单元测试。

**只验证门逻辑本身在「已知性质的合成数据」上的正确性**，不对任何算法/解码性能下结论
（红线 5：synth 数据不可用于评估算法性能，也不可对外报告准确率）。

覆盖：
  * 可分数据 → 内部 CV Kappa 高、不塌缩；
  * 单类塌缩（两类数据完全相同、无任何可分信息）→ 全部预测同一类；
  * 全部窗口判脏（大幅信号）→ 伪迹率 1.0；
  * 类别严重不平衡 → 计数/占比正确、折数自动下调；
  * 默认阈值 = 2 项已定值（min_trials_per_class=20、max_majority_prediction_share=1.0 严格小于）
    + 4 项留空；判定「可拒不可放」：已设阈值检查失败即 fail，否则 undetermined，永不 pass；
  * 阈值齐备时的比较逻辑（**仅验证比较逻辑，不代表任何阈值定值**）；
  * 预处理为在线同款因果 sosfilt（锁死「不得用 filtfilt」）；
  * calibrate.py 集成：metadata 新增 quality_gate 字段、原有字段不变、online.yaml 不变；
  * 公开数据加载器拒绝测试集文件（防泄漏）。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys

import numpy as np
import pytest
import yaml

from bci_decoder.config import Config, DEFAULT_CH_NAMES

_BCI_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS = os.path.join(_BCI_ROOT, "scripts")


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_SCRIPTS, f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    # 必须先登记到 sys.modules：模块用了 @dataclass + postponed annotations
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load("calibration_gate")
calibrate = _load("calibrate")

SFREQ = 250.0
N_CH = 8
TRIAL_SECONDS = 2.0
N_SAMPLES = int(SFREQ * TRIAL_SECONDS)      # 500 → 每个 trial 恰好 1 个 2.0 s 窗口
T = np.arange(N_SAMPLES) / SFREQ


# ------------------------------------------------------------------ 合成数据
def _cfg() -> Config:
    c = Config()
    c.source.sfreq = SFREQ
    c.source.ch_names = list(DEFAULT_CH_NAMES)
    c.window.window_seconds = 2.0
    c.window.step_seconds = 0.5
    c.features.kind = "csp"
    return c


def _separable(n_per_class: int = 12, seed: int = 0):
    """可分数据：left 类前 4 通道 12 Hz 强、后 4 通道弱；right 类相反。

    峰峰值远低于 200 µV（干净），CSP 的 log-方差特征天然可分。
    """
    rng = np.random.default_rng(seed)
    trials, labels = [], []
    for cls, (strong, weak) in (("left", (20.0, 2.0)), ("right", (2.0, 20.0))):
        for _ in range(n_per_class):
            x = np.zeros((N_CH, N_SAMPLES))
            for c in range(N_CH):
                amp = strong if c < 4 else weak
                phase = rng.uniform(0, 2 * np.pi)
                x[c] = amp * np.sin(2 * np.pi * 12.0 * T + phase) \
                    + rng.normal(0, 0.5, size=N_SAMPLES)
            trials.append(x)
            labels.append(cls)
    return trials, np.asarray(labels)


def _identical(n_per_class: int = 10, seed: int = 3):
    """无任何可分信息：所有 trial 波形完全相同，仅标签不同（必然单类塌缩）。"""
    rng = np.random.default_rng(seed)
    base = np.zeros((N_CH, N_SAMPLES))
    for c in range(N_CH):
        phase = rng.uniform(0, 2 * np.pi)
        base[c] = 8.0 * np.sin(2 * np.pi * 12.0 * T + phase)
    trials, labels = [], []
    for cls in ("left", "right"):
        for _ in range(n_per_class):
            trials.append(base.copy())
            labels.append(cls)
    return trials, np.asarray(labels)


def _all_dirty(n_per_class: int = 4, seed: int = 5):
    """全部窗口判脏：通道 0 注入 300 µV 的 12 Hz 大幅信号（ptp ≫ 200 µV）。"""
    rng = np.random.default_rng(seed)
    trials, labels = [], []
    for cls in ("left", "right"):
        for _ in range(n_per_class):
            x = np.zeros((N_CH, N_SAMPLES))
            for c in range(N_CH):
                x[c] = rng.normal(0, 0.5, size=N_SAMPLES)
            x[0] += 300.0 * np.sin(2 * np.pi * 12.0 * T)
            trials.append(x)
            labels.append(cls)
    return trials, np.asarray(labels)


# ------------------------------------------------------------------ 模块性质
def test_module_has_no_mne_dependency():
    """门逻辑只用 numpy/scipy/sklearn + 在线流水线：不依赖 mne。"""
    assert not hasattr(gate, "mne")
    assert gate.GATE_NAME == "calibration_quality_gate"


def test_default_thresholds_two_set_four_unset():
    """默认阈值：2 项已定值、4 项留空（留空项的检查不参与判定）。"""
    th = gate.GateThresholds()
    assert th.as_dict() == {
        "min_cv_kappa": None,
        "max_majority_prediction_share": 1.0,
        "min_minority_class_share": None,
        "max_artifact_window_rate": None,
        "min_trials_per_class": 20,
        "min_windows_per_class": None,
    }
    assert th.all_set() is False
    assert set(th.unset_fields()) == {
        "min_cv_kappa", "min_minority_class_share",
        "max_artifact_window_rate", "min_windows_per_class",
    }


# ------------------------------------------------------------------ 指标正确性
def test_separable_data_gives_high_kappa_and_no_collapse():
    trials, labels = _separable()
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")

    cv = res["metrics"]["cv"]
    assert cv["available"] is True
    assert cv["n_folds_used"] == 5
    assert cv["kappa_pooled_window"] > 0.6
    assert res["metrics"]["collapse"]["window_level_all_same_class"] is False
    assert res["metrics"]["collapse"]["window_level_majority_prediction_share"] < 1.0
    assert res["metrics"]["artifact"]["n_dirty_windows"] == 0
    assert "all_predictions_same_class" not in res["flags"]


def test_identical_data_reports_degenerate_features():
    """两类数据完全相同 → 折内训练特征全是常数，线性分类器无法拟合。

    门必须**如实**记为 CV 不可用（不编造 Kappa/塌缩数字），并打上事实标记。
    """
    trials, labels = _identical()
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")

    cv = res["metrics"]["cv"]
    assert cv["available"] is False
    assert cv["degenerate_features"] is True
    assert "常数" in cv["reason"]
    assert "degenerate_constant_features" in res["flags"]
    assert "cv_unavailable" in res["flags"]
    assert res["metrics"]["collapse"]["window_level_all_same_class"] is None
    assert res["metrics"]["collapse"]["window_level_majority_prediction_share"] is None


class _AlwaysFirstClass:
    """桩分类器：无论输入是什么，永远预测训练集里排序最靠前的那一类。"""

    def fit(self, X, y):
        self.cls = np.unique(np.asarray(y))[0]
        return self

    def predict(self, X):
        return np.full(len(X), self.cls)


def test_constant_classifier_is_detected_as_collapse():
    """单类塌缩：注入「恒定预测同一类」的桩分类器 → 门必须识别出来。

    ``estimator_factory`` 仅供单测注入（真实链路的塌缩案例见公开数据证据，
    如 OpenBMI S02 跨会话单类崩溃）；这里验证的是**门对塌缩的识别能力**本身。
    """
    trials, labels = _separable()
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth",
                             estimator_factory=_AlwaysFirstClass)

    cv = res["metrics"]["cv"]
    assert cv["available"] is True
    assert res["metrics"]["collapse"]["window_level_all_same_class"] is True
    assert res["metrics"]["collapse"]["window_level_majority_prediction_share"] == pytest.approx(1.0)
    assert res["metrics"]["collapse"]["trial_level_all_same_class"] is True
    assert cv["kappa_pooled_window"] == pytest.approx(0.0, abs=1e-9)
    assert "all_predictions_same_class" in res["flags"]


def test_all_windows_dirty_is_detected():
    trials, labels = _all_dirty()
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")

    art = res["metrics"]["artifact"]
    assert art["n_windows"] == len(trials)
    assert art["n_dirty_windows"] == len(trials)
    assert art["dirty_window_rate"] == pytest.approx(1.0)
    assert art["all_windows_dirty"] is True
    assert art["n_dirty_trials"] == len(trials)
    assert "all_windows_dirty" in res["flags"]
    # 阈值取自配置，不是门自己定的
    assert art["threshold_uv"] == pytest.approx(_cfg().preprocess.artifact_ptp_uv)


def test_severe_class_imbalance_is_reported():
    trials, labels = _separable(n_per_class=24, seed=1)
    # 额外制造严重不平衡：只保留 3 个 right
    keep = [i for i, v in enumerate(labels) if v == "left"] + \
           [i for i, v in enumerate(labels) if v == "right"][:3]
    trials = [trials[i] for i in keep]
    labels = labels[keep]

    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")
    bal = res["metrics"]["class_balance"]
    assert bal["class_trial_counts"]["left"] == 24
    assert bal["class_trial_counts"]["right"] == 3
    assert bal["min_class_trial_count"] == 3
    assert bal["min_class_trial_share"] == pytest.approx(3 / 27)
    assert bal["min_class_window_count"] == 3
    # 折数不能超过最小类 trial 数
    assert res["metrics"]["cv"]["n_folds_used"] == 3


def test_single_class_labels_make_cv_unavailable():
    trials, labels = _separable(n_per_class=4)
    labels = np.asarray(["left"] * len(labels))
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")

    assert res["metrics"]["cv"]["available"] is False
    assert res["metrics"]["cv"]["kappa_pooled_window"] is None
    assert "single_class_calibration_set" in res["flags"]
    assert "cv_unavailable" in res["flags"]
    # CV 不可用时塌缩指标必须是 None，不能编造
    assert res["metrics"]["collapse"]["window_level_all_same_class"] is None


def test_trials_shorter_than_window_are_skipped_not_crashed():
    cfg = _cfg()
    trials = [np.zeros((N_CH, 100)) for _ in range(4)]     # 100 点 < 500 点窗口
    labels = np.asarray(["left", "right", "left", "right"])
    res = gate.evaluate_gate(trials, labels, cfg, data_source="synth")

    eff = res["metrics"]["effective_sample"]
    assert eff["n_trials_input"] == 4
    assert eff["n_trials_usable"] == 0
    assert eff["n_trials_skipped_too_short"] == 4
    assert eff["n_windows"] == 0
    assert res["metrics"]["cv"]["available"] is False
    assert "some_trials_too_short_for_window" in res["flags"]


def test_effective_sample_counts_windows_per_trial():
    """4 s trial + 2.0 s 窗 / 0.5 s 步长 → 每 trial 5 个窗口。"""
    cfg = _cfg()
    n = int(SFREQ * 4.0)
    t = np.arange(n) / SFREQ
    trials = [np.stack([np.sin(2 * np.pi * f * t + c) for c in range(N_CH)])
              for f in (10.0, 12.0, 14.0, 16.0)]
    labels = np.asarray(["left", "right", "left", "right"])
    res = gate.evaluate_gate(trials, labels, cfg, data_source="synth")

    eff = res["metrics"]["effective_sample"]
    assert eff["n_trials_usable"] == 4
    assert eff["n_windows"] == 20
    assert eff["windows_per_trial"] == pytest.approx(5.0)


# ------------------------------------------------------------------ 阈值与判定
def test_no_failure_with_unset_thresholds_is_undetermined_never_pass():
    """样本量达标且无塌缩，但仍有阈值留空 → 必须是待定，**不得判 pass**。"""
    trials, labels = _separable(n_per_class=20)
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")

    assert res["verdict"] == gate.VERDICT_UNDETERMINED
    assert res["thresholds_all_set"] is False
    by_name = {c["name"]: c for c in res["checks"]}
    assert by_name["trials_per_class"]["status"] == gate.STATUS_PASS
    assert by_name["prediction_collapse"]["status"] == gate.STATUS_PASS
    for name in ("cv_kappa", "class_balance", "artifact_rate", "windows_per_class"):
        assert by_name[name]["status"] == gate.STATUS_UNDETERMINED
        assert by_name[name]["threshold"] is None
    assert "只拒不放" in res["verdict_reason"]


def test_collapse_is_rejected_even_with_unset_thresholds():
    """「可拒不可放」：完全塌缩（全部预测同一类）在默认阈值下必须判 fail，
    不必等其余阈值齐备。"""
    trials, labels = _separable(n_per_class=20)
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth",
                             estimator_factory=_AlwaysFirstClass)

    assert res["verdict"] == gate.VERDICT_FAIL
    by_name = {c["name"]: c for c in res["checks"]}
    assert by_name["prediction_collapse"]["status"] == gate.STATUS_FAIL
    assert by_name["prediction_collapse"]["comparison"] == "<"
    assert by_name["trials_per_class"]["status"] == gate.STATUS_PASS
    assert "prediction_collapse" in res["verdict_reason"]
    assert "all_predictions_same_class" in res["flags"]


def test_insufficient_trials_per_class_is_rejected():
    """每类 trial 少于 20 → 判 fail（样本量不足，属已定值检查）。"""
    trials, labels = _separable(n_per_class=12)
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")

    assert res["verdict"] == gate.VERDICT_FAIL
    by_name = {c["name"]: c for c in res["checks"]}
    assert by_name["trials_per_class"]["status"] == gate.STATUS_FAIL
    assert by_name["trials_per_class"]["threshold"] == pytest.approx(20.0)
    assert "trials_per_class" in res["verdict_reason"]


def test_collapse_threshold_is_strict_less_than():
    """塌缩检查用**严格小于**：占比恰为 1.0（全部同一类）判不通过，0.99 判通过。"""
    assert gate._check("c", "m", 1.0, 1.0, "<")["status"] == gate.STATUS_FAIL
    assert gate._check("c", "m", 0.99, 1.0, "<")["status"] == gate.STATUS_PASS
    assert gate._check("c", "m", 1.0, None, "<")["status"] == gate.STATUS_UNDETERMINED
    assert gate._check("c", "m", None, 1.0, "<")["status"] == gate.STATUS_UNDETERMINED
    with pytest.raises(ValueError, match="未知比较方向"):
        gate._check("c", "m", 1.0, 1.0, "==")


def test_comparison_logic_when_all_thresholds_given():
    """**仅验证比较逻辑**：阈值齐备时可分数据 pass、塌缩数据 fail。

    这里的数字只是单测夹具，**不是**任何阈值定值。
    """
    trials, labels = _separable()
    th = gate.GateThresholds(
        min_cv_kappa=0.2, max_majority_prediction_share=0.9,
        min_minority_class_share=0.3, max_artifact_window_rate=0.5,
        min_trials_per_class=5, min_windows_per_class=5,
    )
    res = gate.evaluate_gate(trials, labels, _cfg(), th, data_source="synth")
    assert res["verdict"] == gate.VERDICT_PASS
    assert res["thresholds_all_set"] is True
    assert all(c["status"] == gate.STATUS_PASS for c in res["checks"])

    res2 = gate.evaluate_gate(trials, labels, _cfg(), th, data_source="synth",
                              estimator_factory=_AlwaysFirstClass)
    assert res2["verdict"] == gate.VERDICT_FAIL
    failed = {c["name"] for c in res2["checks"] if c["status"] == gate.STATUS_FAIL}
    assert "prediction_collapse" in failed


def test_threshold_set_but_metric_unavailable_is_undetermined():
    """阈值齐备但指标不可得（如 CV 不可用）→ 仍为待定，不得判通过。"""
    trials, labels = _separable(n_per_class=4)
    labels = np.asarray(["left"] * len(labels))
    th = gate.GateThresholds(
        min_cv_kappa=0.1, max_majority_prediction_share=0.9,
        min_minority_class_share=0.1, max_artifact_window_rate=0.9,
        min_trials_per_class=1, min_windows_per_class=1,
    )
    res = gate.evaluate_gate(trials, labels, _cfg(), th, data_source="synth")
    assert res["verdict"] == gate.VERDICT_UNDETERMINED


def test_result_is_json_serializable():
    trials, labels = _separable(n_per_class=4)
    res = gate.evaluate_gate(trials, labels, _cfg(), data_source="synth")
    s = json.dumps(res, ensure_ascii=False)
    assert "undetermined" in s
    # 不得出现任何准确率字段
    assert "accuracy" not in s.lower()


# ------------------------------------------------------------------ 口径
def test_preprocessing_is_causal_not_filtfilt():
    """门预处理必须等于在线因果 sosfilt 的结果，且不等于零相位结果。"""
    from scipy.signal import sosfiltfilt

    cfg = _cfg()
    trials, _ = _separable(n_per_class=2)
    clean = gate.preprocess_trials(trials, cfg)

    from bci_decoder.pipeline.preprocess import Preprocessor
    pre = Preprocessor(cfg.preprocess, N_CH, cfg.source.sfreq)
    ref, _ = pre.process(trials[0])
    assert np.allclose(clean[0], ref)

    sos_n, sos_b = __import__("quality_metrics").design_filters(SFREQ, cfg.preprocess)
    zero_phase = sosfiltfilt(sos_b, sosfiltfilt(sos_n, trials[0], axis=-1), axis=-1)
    assert not np.allclose(clean[0], zero_phase)


def test_collapse_metrics_unit():
    classes = ["left", "right"]
    m = gate.collapse_metrics(["left", "right", "left"], ["left", "left", "left"], classes)
    assert m["all_same_class"] is True
    assert m["majority_prediction_share"] == pytest.approx(1.0)
    assert m["n_predicted_classes"] == 1

    m2 = gate.collapse_metrics(["left", "right", "left"], ["left", "right", "right"], classes)
    assert m2["all_same_class"] is False
    assert m2["majority_prediction_share"] == pytest.approx(2 / 3)
    assert m2["prediction_counts"] == {"left": 1, "right": 2}


def test_windows_never_cross_trial_boundary():
    cfg = _cfg()
    n = int(SFREQ * 4.0)
    trials = [np.zeros((N_CH, n)), np.ones((N_CH, n))]
    wins, tidx, skipped = gate.trial_windows(trials, cfg.window_samples(), cfg.step_samples())
    assert skipped == []
    assert wins.shape == (10, N_CH, cfg.window_samples())
    assert set(tidx.tolist()) == {0, 1}
    assert np.all(wins[tidx == 0] == 0.0)
    assert np.all(wins[tidx == 1] == 1.0)


# ------------------------------------------------------------------ 输入校验
def test_input_validation():
    cfg = _cfg()
    with pytest.raises(ValueError, match="一维"):
        gate.evaluate_gate([np.zeros((N_CH, 500))], np.zeros((1, 1)), cfg)
    with pytest.raises(ValueError, match="不一致"):
        gate.evaluate_gate([np.zeros((N_CH, 500))], np.asarray(["left", "right"]), cfg)
    with pytest.raises(ValueError, match="通道数"):
        gate.evaluate_gate(
            [np.zeros((N_CH, 500)), np.zeros((N_CH - 1, 500))],
            np.asarray(["left", "right"]), cfg)
    with pytest.raises(ValueError, match="二维"):
        gate.evaluate_gate([np.zeros(500)], np.asarray(["left"]), cfg)
    with pytest.raises(ValueError, match="为空"):
        gate.evaluate_gate([], np.asarray([]), cfg)


# ------------------------------------------------------------------ 公开数据加载器
def test_loader_refuses_test_session_files():
    """硬性防泄漏：测试集文件（2a 的 E session / OpenBMI 的 session2）必须被拒绝。"""
    from pathlib import Path

    for bad in ("A01E.mat", "sess02_subj01_EEG_MI.mat"):
        with pytest.raises(ValueError, match="拒绝加载测试集"):
            gate._assert_calibration_only(Path("/data") / bad)
    with pytest.raises(ValueError, match="拒绝加载测试集"):
        gate._assert_calibration_only(Path("/data/session2/s1/sess01_subj01_EEG_MI.mat"))
    # 校准集文件名必须放行
    gate._assert_calibration_only(Path("/data/A01T.mat"))
    gate._assert_calibration_only(Path("/data/session1/s1/sess01_subj01_EEG_MI.mat"))


def test_loader_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        gate.load_bci2a_calibration(tmp_path / "A99T.mat", 5, _cfg())
    with pytest.raises(FileNotFoundError):
        gate.load_openbmi_calibration(tmp_path / "sess01_subj99_EEG_MI.mat", 5, _cfg())


# ------------------------------------------------------------------ calibrate 集成
def test_calibrate_metadata_has_quality_gate_and_keeps_original_fields(tmp_path, monkeypatch):
    cfg_path = os.path.join(_BCI_ROOT, "configs", "default.yaml")
    out_dir = tmp_path / "users"
    argv = [
        "calibrate.py",
        "--subject-id", "gatetest",
        "--config", cfg_path,
        "--n-per-class", "6",
        "--out-dir", str(out_dir),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert calibrate.main() == 0

    root = out_dir / "gatetest"
    for name in ("classifier.joblib", "csp.joblib", "online.yaml", "metadata.json"):
        assert (root / name).is_file(), name

    meta = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    original_keys = {"subject_id", "created_utc", "source", "n_trials",
                     "n_features", "classes", "config", "files"}
    assert original_keys.issubset(meta.keys())
    assert meta["subject_id"] == "gatetest"
    assert meta["source"] == "synth"
    assert meta["n_trials"] == 12
    assert meta["classes"] == ["left", "right"]
    assert meta["config"] == cfg_path
    assert set(meta["files"].keys()) == {"classifier", "csp", "online_yaml"}

    # 新增字段：质量门结果。本例 --n-per-class 6 < 20 → 已设阈值检查失败 → fail
    qg = meta["quality_gate"]
    assert qg["gate"] == gate.GATE_NAME
    assert qg["verdict"] == gate.VERDICT_FAIL
    assert qg["thresholds_all_set"] is False
    assert qg["thresholds"]["min_trials_per_class"] == 20
    assert qg["thresholds"]["max_majority_prediction_share"] == 1.0
    for k in ("min_cv_kappa", "min_minority_class_share",
              "max_artifact_window_rate", "min_windows_per_class"):
        assert qg["thresholds"][k] is None
    assert qg["metrics"]["cv"]["available"] is True
    assert any("synth" in n for n in qg["notes"])

    # online.yaml 内容不受质量门影响：除 model_path 外与基础配置一致
    base = Config.load(cfg_path).to_dict()
    online = yaml.safe_load((root / "online.yaml").read_text(encoding="utf-8"))
    assert set(online.keys()) == set(base.keys())
    assert online["classifier"]["model_path"] == meta["files"]["classifier"]
    assert online["features"]["model_path"] == meta["files"]["csp"]
    for k in base:
        if k in ("classifier", "features"):
            continue
        assert online[k] == base[k], k
    assert "quality_gate" not in online
