# -*- coding: utf-8 -*-
"""N3 · 多脑区消融（**通道子集消融**，不是分区融合）。

要回答的问题：在现有契约 8 通道内，顶叶（P3/P4）与枕叶（Oz）通道是否带来增益？
**不**回答"多脑区融合有效"——8 通道一起进 CSP 属于**数据层混合**，本脚本只做
通道子集消融，不做分区特征/决策融合。

口径与 `scripts/t3/t3_openbmi_baseline.py` 对齐（同一预处理、同一划分、同一模型）：
  * 预处理：50 Hz 陷波 + 8–30 Hz 带通(4 阶) + **子集内 CAR**（零相位 sosfiltfilt，仅离线评测；
    在线链路仍必须因果滤波，见 AGENTS.md 红线 2）；
  * 划分：session1 每类前 20 trial 训练 → session2 全部 trial 测试（跨会话，下界口径）；
  * 模型：CSP(n_components=4, log=True, reg='oas') + LDA(solver='lsqr', shrinkage='auto')；
  * 窗口：2.0 s 窗 / 0.5 s 步（250 Hz 下 500 / 125 点），cue 后 250 点起，共 3 窗/trial；
  * 指标：窗口级 Kappa（主口径）+ trial 级 3 窗投票 Kappa（附口径，CSV 中已分列）。

红线：Kappa 为**内部工程证据**，不对外报告任何准确率；`mock`/`synth` 数据不得用于性能评估
（本脚本没有合成数据评测模式）。类别固定 2 类（left/right）。

数据集：
  * openbmi（主数据集）：Lee2019 MI / OpenBMI，62 通道，1000 Hz → 250 Hz；
    契约 8 通道按名字 **8/8 命中** → 唯一能跑完整三组消融的数据集。
  * bci4_2a（可选补充）：BCI Competition IV 2a，22 通道，250 Hz；
    **无 P3 / P4 / Oz**，只能做运动区内部子集（motor_core vs motor），结论**不能**推及顶叶/枕叶。

用法（在 bci-decoder/ 目录下，需要含 mne 的环境）：
    ..\\.deepworks\\venv_e1\\Scripts\\python.exe scripts\\multiregion_ablation.py
    ..\\.deepworks\\venv_e1\\Scripts\\python.exe scripts\\multiregion_ablation.py --subjects 1 2 3
    ..\\.deepworks\\venv_e1\\Scripts\\python.exe scripts\\multiregion_ablation.py --dataset bci4_2a
    ..\\.deepworks\\venv_e1\\Scripts\\python.exe scripts\\multiregion_ablation.py --csv out.csv
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos
from sklearn.metrics import accuracy_score, cohen_kappa_score

# --------------------------------------------------------------------------
# 冻结契约与口径常量（与 t3_openbmi_baseline.py 一致，不得改动）
# --------------------------------------------------------------------------

#: 契约 8 通道，**顺序即语义**（AGENTS.md 红线 4）：不得重排、不得增删。
CONTRACT_CHANNELS = ("C3", "Cz", "C4", "CP3", "CP4", "P3", "P4", "Oz")

SFREQ = 250.0
WINDOW_SECONDS = 2.0   # 冻结
STEP_SECONDS = 0.5     # 冻结
WINDOW = int(SFREQ * WINDOW_SECONDS)  # 500
STEP = int(SFREQ * STEP_SECONDS)      # 125
CUE_IDX = 250          # cue 后 1.0 s 起窗（与 t3 一致）
N_EPOCH = 1001         # 每 trial 4.0 s @250 Hz
N_PER_CLASS = 20       # 少样本校准场景：session1 每类前 20 trial

EVENT_ID = {"left_hand": 2, "right_hand": 1}  # OpenBMI y_dec: left=2, right=1

# --------------------------------------------------------------------------
# 通道分组（消融组）
# --------------------------------------------------------------------------

#: 三组消融：运动区 → +顶叶 → +枕叶（完整 8 通道）。
#: 每组都**保持契约顺序**（子集在契约里的相对顺序不变），不做重排。
GROUPS = {
    "motor": ("C3", "Cz", "C4", "CP3", "CP4"),
    "motor_parietal": ("C3", "Cz", "C4", "CP3", "CP4", "P3", "P4"),
    "motor_parietal_occipital": ("C3", "Cz", "C4", "CP3", "CP4", "P3", "P4", "Oz"),
}

GROUP_LABELS = {
    "motor": "运动区 (C3,Cz,C4,CP3,CP4)",
    "motor_parietal": "运动区+顶叶 (+P3,P4)",
    "motor_parietal_occipital": "运动区+顶叶+枕叶 (+Oz, 完整8通道)",
}

#: BCI IV 2a 补充消融：2a **无 P3/P4/Oz**，只能在运动区内部做子集对比。
BCI2A_GROUPS = {
    "motor_core": ("C3", "Cz", "C4"),
    "motor": ("C3", "Cz", "C4", "CP3", "CP4"),
}

BCI2A_GROUP_LABELS = {
    "motor_core": "运动区核心 (C3,Cz,C4)",
    "motor": "运动区完整 (C3,Cz,C4,CP3,CP4)",
}

#: moabb BNCI2014-001 硬编码的通道名（22 EEG + 3 EOG）；
#: A0xT.mat / A0xE.mat 文件内**没有**通道标签字段，X 只有 25 列，通道名只能来自该表。
BCI2A_CH_NAMES = (
    "Fz", "FC3", "FC1", "FCz", "FC2", "FC4", "C5", "C3", "C1", "Cz", "C2",
    "C4", "C6", "CP3", "CP1", "CPz", "CP2", "CP4", "P1", "Pz", "P2", "POz",
    "EOG1", "EOG2", "EOG3",
)  # fmt: skip

#: 2a 的 `trial` 字段是 fixation 起点（1-indexed），cue 在其后 2.0 s；
#: 与 t3 口径一致：事件对齐到 cue，窗从 cue 后 1.0 s 起。
BCI2A_CUE_OFFSET = int(SFREQ * 2.0)  # 500


class ChannelContractError(ValueError):
    """通道契约被破坏（缺通道 / 顺序错 / 未知分组）。"""


# --------------------------------------------------------------------------
# 纯函数：通道子集映射（可独立单元测试，不依赖 mne）
# --------------------------------------------------------------------------


def resolve_group(name: str, groups=None) -> tuple:
    """取分组通道名（返回元组副本）。未知分组显式报错。"""
    groups = GROUPS if groups is None else groups
    if name not in groups:
        raise ChannelContractError(f"未知通道分组: {name!r}；可用: {sorted(groups)}")
    return tuple(groups[name])


def contract_positions(wanted) -> tuple:
    """把通道名映射成**契约 8 通道轴上的下标**（保持契约顺序，不重排）。

    若 wanted 含契约外通道 → 报错（消融只在契约 8 通道内做，不加前额等通道）。
    """
    unknown = [c for c in wanted if c not in CONTRACT_CHANNELS]
    if unknown:
        raise ChannelContractError(f"通道不在契约 8 通道内: {unknown}；契约={list(CONTRACT_CHANNELS)}")
    return tuple(CONTRACT_CHANNELS.index(c) for c in wanted)


def pick_indices(available, wanted) -> tuple:
    """按名字从 available 里取 wanted 的下标（顺序 = wanted 的顺序）。

    缺通道 / 重名 / 空列表一律显式报错，绝不静默错位。
    """
    avail = [str(c) for c in available]
    dup = sorted({c for c in avail if avail.count(c) > 1})
    if dup:
        raise ChannelContractError(f"可用通道列表存在重名: {dup}")
    missing = [c for c in wanted if c not in avail]
    if missing:
        raise ChannelContractError(f"数据缺通道: {missing}；可用={avail}")
    return tuple(avail.index(c) for c in wanted)


def assert_contract_order(ch_names) -> None:
    """校验通道轴与契约**顺序完全一致**；顺序错必须报错而非静默重排。"""
    got = [str(c) for c in ch_names]
    want = list(CONTRACT_CHANNELS)
    if got != want:
        raise ChannelContractError(
            "通道顺序与契约不一致（顺序即语义，禁止重排）: "
            f"got={got} want={want}"
        )


def select_channels(X, wanted, available) -> np.ndarray:
    """按名字选通道子集；X 的通道轴必须与 available 声明一致。"""
    X = np.asarray(X)
    idx = pick_indices(available, wanted)
    if X.shape[-2] != len(available):
        raise ChannelContractError(
            f"数据通道数 {X.shape[-2]} 与声明的通道名数量 {len(available)} 不符"
        )
    return X[..., list(idx), :]


# --------------------------------------------------------------------------
# 纯函数：预处理 / 窗口化 / 指标
# --------------------------------------------------------------------------


def sos_notch(sfreq: float = SFREQ):
    b, a = iirnotch(50.0, 30.0, fs=sfreq)
    return tf2sos(b, a)


def sos_band(sfreq: float = SFREQ):
    return butter(4, [8.0, 30.0], btype="bandpass", fs=sfreq, output="sos")


def filter_trials(X, sfreq: float = SFREQ) -> np.ndarray:
    """50 Hz 陷波 + 8–30 Hz 带通，逐通道零相位（**仅离线评测**）。

    滤波是逐通道的线性运算，因此"先滤波再取子集"与"先取子集再滤波"等价；
    CAR 不是逐通道运算，必须在子集内做（见 car_in_subset）。
    """
    X = np.asarray(X, dtype=float)
    y = sosfiltfilt(sos_notch(sfreq), X, axis=-1)
    return sosfiltfilt(sos_band(sfreq), y, axis=-1)


def car(X) -> np.ndarray:
    """Common Average Reference：在**当前通道子集内**去均值。"""
    X = np.asarray(X, dtype=float)
    return X - X.mean(axis=-2, keepdims=True)


def window_starts() -> np.ndarray:
    """每 trial 的窗口起点（样本点）：cue 后 1.0 s 起，2.0 s 窗 / 0.5 s 步。"""
    return np.arange(CUE_IDX, N_EPOCH - WINDOW + 1, STEP, dtype=int)


def trials_to_windows(X) -> np.ndarray:
    """(n_trials, n_ch, N_EPOCH) → (n_trials * n_win, n_ch, WINDOW)。

    顺序为 **trial-major**（trial0 的全部窗口、trial1 的全部窗口……），
    与 `np.repeat(y, n_win)` 的标签展开顺序一致（对齐 t3._trials_to_windows）。
    """
    X = np.asarray(X)
    if X.shape[-1] != N_EPOCH:
        raise ChannelContractError(f"trial 长度 {X.shape[-1]} != 口径 {N_EPOCH}")
    starts = window_starts()
    return np.concatenate(
        [np.stack([x[..., s : s + WINDOW] for s in starts], axis=0) for x in X], axis=0
    )


def prepare_windows(X_trials, wanted, available) -> np.ndarray:
    """子集 → 子集内 CAR → 窗口化。"""
    return trials_to_windows(car(select_channels(X_trials, wanted, available)))


def trial_vote(window_pred, n_win_per_trial: int, y_trial):
    """每 trial 的 n_win_per_trial 个窗口 argmax 投票 → trial 级预测。"""
    wp = np.asarray(window_pred).ravel()
    y_trial = np.asarray(y_trial).ravel()
    if wp.size != y_trial.size * n_win_per_trial:
        raise ChannelContractError(
            f"窗口数 {wp.size} != trial 数 {y_trial.size} × {n_win_per_trial}"
        )
    votes = wp.reshape(-1, n_win_per_trial)
    return np.array([np.bincount(v, minlength=2).argmax() for v in votes])


def build_pipeline():
    """CSP(4, log, reg='oas') + LDA —— 与 t3_openbmi_baseline._build_pipe 一致。

    mne 只在真正建模时导入（单元测试环境 .venv 无 mne 也能 import 本模块）。
    """
    _import_mne()
    from mne.decoding import CSP
    from sklearn.discriminant_analysis import LinearDiscriminantAnalysis as LDA
    from sklearn.pipeline import make_pipeline

    # 子集内 CAR 后协方差必然秩亏（5 通道 → 秩 ≤ 4），reg=None 会奇异；
    # 加 OAS 收缩保证数值稳定，不改变 CSP(4,log) 本质（与 t3 相同）。
    return make_pipeline(
        CSP(n_components=4, log=True, reg="oas"),
        LDA(solver="lsqr", shrinkage="auto"),
    )


def evaluate_groups(
    Xtr,
    ytr,
    Xte,
    yte,
    groups=None,
    available=CONTRACT_CHANNELS,
    pipeline_factory=None,
    already_filtered: bool = False,
):
    """对每个通道子集跑同一条管线，返回逐组结果行。

    Xtr/Xte: (n_trials, n_ch, N_EPOCH)，通道轴顺序 = available（声明即语义）。
    """
    groups = GROUPS if groups is None else groups
    pipeline_factory = build_pipeline if pipeline_factory is None else pipeline_factory

    Xtr = np.asarray(Xtr, dtype=float)
    Xte = np.asarray(Xte, dtype=float)
    ytr = np.asarray(ytr).ravel()
    yte = np.asarray(yte).ravel()
    if Xtr.ndim != 3 or Xte.ndim != 3:
        raise ChannelContractError(f"期望 3 维 trial 数组, got {Xtr.shape} / {Xte.shape}")
    if Xtr.shape[1] != len(available) or Xte.shape[1] != len(available):
        raise ChannelContractError(
            f"通道数 {Xtr.shape[1]}/{Xte.shape[1]} 与 available({len(available)}) 不符"
        )

    if not already_filtered:
        Xtr = filter_trials(Xtr)
        Xte = filter_trials(Xte)

    n_wpt = len(window_starts())
    rows = []
    for gname in groups:
        wanted = resolve_group(gname, groups)
        Xtr_w = prepare_windows(Xtr, wanted, available)
        Xte_w = prepare_windows(Xte, wanted, available)
        if Xtr_w.shape[0] != ytr.size * n_wpt or Xte_w.shape[0] != yte.size * n_wpt:
            raise ChannelContractError("窗口数与 trial 数不匹配（窗口化顺序异常）")
        Ytr_w = np.repeat(ytr, n_wpt)
        Yte_w = np.repeat(yte, n_wpt)

        np.random.seed(0)
        pipe = pipeline_factory()
        pipe.fit(Xtr_w, Ytr_w)
        pred = pipe.predict(Xte_w)
        trial_pred = trial_vote(pred, n_wpt, yte)

        rows.append(
            {
                "group": gname,
                "channels": "+".join(wanted),
                "n_channels": len(wanted),
                "kappa_window": float(cohen_kappa_score(Yte_w, pred)),
                "acc_window": float(accuracy_score(Yte_w, pred)),
                "kappa_trial": float(cohen_kappa_score(yte, trial_pred)),
                "acc_trial": float(accuracy_score(yte, trial_pred)),
                "n_train_windows": int(Xtr_w.shape[0]),
                "n_test_windows": int(Xte_w.shape[0]),
                "n_test_trials": int(yte.size),
            }
        )
    return rows


def paired_deltas(rows, group_a: str, group_b: str, metric: str) -> np.ndarray:
    """逐受试配对差 (group_b - group_a)，按受试编号对齐（只取两组都有的受试）。"""
    a = {r["subject"]: r[metric] for r in rows if r["group"] == group_a}
    b = {r["subject"]: r[metric] for r in rows if r["group"] == group_b}
    subs = sorted(set(a) & set(b))
    return np.array([b[s] - a[s] for s in subs], dtype=float)


def bootstrap_mean_ci(values, n_boot: int = 10000, seed: int = 0, alpha: float = 0.05):
    """配对差均值的百分位 bootstrap 区间（描述性证据，**不是**判定阈值）。

    受试数很少（本任务 5 人）时区间很宽——这正是"证据不足"的量化表达。
    """
    v = np.asarray(values, dtype=float).ravel()
    if v.size == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, v.size, size=(n_boot, v.size))
    means = v[idx].mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2, 1 - alpha / 2])
    return float(v.mean()), float(lo), float(hi)


def summarize(rows, baseline: str = "motor"):
    """按组求均值，并给出相对基线组的 Δ（描述性，不预设阈值）。"""
    names = []
    for r in rows:
        if r["group"] not in names:
            names.append(r["group"])
    out = []
    base_rows = [r for r in rows if r["group"] == baseline]
    for g in names:
        sel = [r for r in rows if r["group"] == g]
        kw = float(np.mean([r["kappa_window"] for r in sel]))
        kt = float(np.mean([r["kappa_trial"] for r in sel]))
        entry = {
            "group": g,
            "n": len(sel),
            "mean_kappa_window": kw,
            "mean_kappa_trial": kt,
        }
        if base_rows:
            entry["delta_kappa_window"] = kw - float(
                np.mean([r["kappa_window"] for r in base_rows])
            )
            entry["delta_kappa_trial"] = kt - float(
                np.mean([r["kappa_trial"] for r in base_rows])
            )
        out.append(entry)
    return out


# --------------------------------------------------------------------------
# 数据加载（mne 相关，隔离在此；不触发任何联网下载）
# --------------------------------------------------------------------------


def _import_mne():
    try:
        import mne
    except ImportError as exc:  # pragma: no cover - 环境提示
        raise RuntimeError(
            "本脚本的数据加载/CSP 需要 mne；bci-decoder/.venv 不含 mne，"
            "请用 .deepworks/venv_e1 或 venv_m3 运行。"
        ) from exc
    mne.set_log_level("WARNING")
    return mne


def _default_openbmi_base() -> str:
    env = os.environ.get("OPENBMI_DIR")
    if env:
        return env
    return str(
        Path(__file__).resolve().parents[2]
        / ".deepworks"
        / "mne_data"
        / "MNE-lee2019-mi-data"
        / "gigadb-datasets"
        / "live"
        / "pub"
        / "10.5524"
        / "100001_101000"
        / "100542"
    )


def _default_bci2a_base() -> str:
    env = os.environ.get("BCI2A_DIR")
    if env:
        return env
    return str(
        Path(__file__).resolve().parents[2]
        / ".deepworks"
        / "mne_data"
        / "MNE-bnci-data"
        / "~bci"
        / "database"
        / "001-2014"
    )


def load_openbmi_epochs(session: int, subject: int, base: str | None = None):
    """读 OpenBMI 单 session 的**契约 8 通道** trial（与 t3.load_run 同口径）。

    返回 (X[n_trials, 8, N_EPOCH], y[0=left,1=right])，通道轴 = 契约顺序。
    """
    mne = _import_mne()
    base = base or _default_openbmi_base()
    p = os.path.join(
        base, f"session{session}", f"s{subject}", f"sess{session:02d}_subj{subject:02d}_EEG_MI.mat"
    )
    data = loadmat(p)["EEG_MI_train"][0, 0]
    sfreq_orig = int(data["fs"].item())
    t = data["t"].squeeze().astype(int)
    y = data["y_dec"].squeeze().astype(int)
    x = data["x"]
    ch = [str(np.squeeze(c).item()) for c in np.ravel(data["chan"])]
    picks = list(pick_indices(ch, CONTRACT_CHANNELS))  # 缺通道直接报错
    x8 = x[:, picks]
    del x
    assert_contract_order(CONTRACT_CHANNELS)  # 载入顺序即契约顺序（自检）

    info = mne.create_info(ch_names=list(CONTRACT_CHANNELS), sfreq=sfreq_orig, ch_types="eeg")
    raw = mne.io.RawArray(data=x8.T * 1e-6, info=info, verbose="WARNING")
    raw = raw.resample(SFREQ, verbose="WARNING")
    t250 = (t / (sfreq_orig / SFREQ)).astype(int)
    events = np.c_[t250, np.zeros(t250.size, int), y]
    epochs = mne.Epochs(
        raw,
        events,
        event_id=EVENT_ID,
        tmin=0.0,
        tmax=(N_EPOCH - 1) / SFREQ,
        baseline=None,
        preload=True,
        verbose="WARNING",
    )
    labels = np.array([0 if e[-1] == 2 else 1 for e in epochs.events])  # 0=left, 1=right
    return epochs.get_data(), labels


def load_bci2a_epochs(kind: str, subject: int, base: str | None = None):
    """读 BCI IV 2a 单 session（'T' 训练 / 'E' 评测）的 **22 通道** trial。

    直接 scipy.io.loadmat 读手工下载的 A0xT.mat / A0xE.mat，绕开 moabb 下载层。
    事件对齐到 cue = trial 起点 + 2.0 s，之后与 OpenBMI 口径完全一致（窗从 cue 后 1.0 s 起）。
    返回 (X[n_trials, 22, N_EPOCH], y[0=left,1=right], info)。
    """
    base = base or _default_bci2a_base()
    path = Path(base) / f"A{subject:02d}{kind}.mat"
    mat = loadmat(str(path), struct_as_record=False, squeeze_me=True)
    data = mat["data"]
    runs = data if isinstance(data, np.ndarray) else [data]

    eeg_names = BCI2A_CH_NAMES[:22]
    Xs, ys = [], []
    n_skipped = 0
    n_artifact = 0
    for run in runs:
        trial = np.atleast_1d(run.trial)
        if trial.size == 0:
            continue  # 无事件的基线 run
        X = np.asarray(run.X, dtype=float)  # (samples, 25)
        yrun = np.atleast_1d(run.y).astype(int)
        art = np.atleast_1d(run.artifacts).astype(int)
        for i, (t0, lab) in enumerate(zip(trial, yrun)):
            if lab not in (1, 2):  # 1=left hand, 2=right hand
                continue
            cue = int(t0) - 1 + BCI2A_CUE_OFFSET  # trial 为 1-indexed
            seg = X[cue : cue + N_EPOCH]
            if seg.shape[0] < N_EPOCH:
                n_skipped += 1
                continue
            if art.size > i and art[i]:
                n_artifact += 1
            Xs.append(seg[:, :22].T)  # 只取 22 个 EEG 通道
            ys.append(0 if lab == 1 else 1)
    if not Xs:
        raise RuntimeError(f"{path} 未取到任何 left/right trial")
    info = {
        "n_skipped": n_skipped,
        "n_artifact_flagged": n_artifact,
        "channels": eeg_names,
    }
    return np.stack(Xs), np.array(ys), info


# --------------------------------------------------------------------------
# 缓存（仅原始 trial 数组，避免每次重读 600 MB .mat）
# --------------------------------------------------------------------------


def cached_load(loader, cache_dir, dataset, subject, session, *args, **kwargs):
    """load → npz 缓存；已存在则直接读回。缓存只存**原始** trial 数组，不影响口径。"""
    if not cache_dir:
        return loader(*args, **kwargs)
    cache_path = Path(cache_dir) / f"{dataset}_s{subject:02d}_sess{session}.npz"
    if cache_path.exists():
        z = np.load(cache_path, allow_pickle=False)
        return z["X"], z["y"]
    out = loader(*args, **kwargs)
    X, y = out[0], out[1]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(cache_path, X=X, y=y)
    return X, y


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _few_shot_train_idx(y, n_per_class: int = N_PER_CLASS):
    """session1 每类**前** n_per_class 个 trial（与 t3 完全一致）。"""
    idx = [np.where(y == c)[0][:n_per_class] for c in (0, 1)]
    return np.concatenate(idx)


def run_dataset(dataset: str, subjects, cache_dir=None, csv_path=None, base=None):
    if dataset == "openbmi":
        groups = GROUPS
        labels = GROUP_LABELS
        baseline = "motor"
    elif dataset == "bci4_2a":
        groups = BCI2A_GROUPS
        labels = BCI2A_GROUP_LABELS
        baseline = "motor_core"
    else:
        raise ChannelContractError(f"未知数据集: {dataset}")

    print("=" * 78)
    print(f"[N3-ablation] dataset={dataset} | 通道子集消融（不是分区融合）")
    print(f"分组: {list(groups)}")
    print("=" * 78)

    all_rows = []
    for subj in subjects:
        if dataset == "openbmi":
            Xtr_all, ytr_all = cached_load(
                load_openbmi_epochs, cache_dir, dataset, subj, 1, 1, subj, base
            )
            Xte, yte = cached_load(
                load_openbmi_epochs, cache_dir, dataset, subj, 2, 2, subj, base
            )
            available_here = CONTRACT_CHANNELS
        else:
            Xtr_all, ytr_all = cached_load(
                load_bci2a_epochs, cache_dir, dataset, subj, 1, "T", subj, base
            )
            Xte, yte = cached_load(
                load_bci2a_epochs, cache_dir, dataset, subj, 2, "E", subj, base
            )
            available_here = BCI2A_CH_NAMES[:22]

        tr_idx = _few_shot_train_idx(ytr_all)
        Xtr, ytr = Xtr_all[tr_idx], ytr_all[tr_idx]
        print(
            f"\n--- S{subj:02d} ---  train={Xtr.shape} (left={int((ytr == 0).sum())}, "
            f"right={int((ytr == 1).sum())})  test={Xte.shape} "
            f"(left={int((yte == 0).sum())}, right={int((yte == 1).sum())})"
        )
        rows = evaluate_groups(
            Xtr, ytr, Xte, yte, groups=groups, available=available_here
        )
        for r in rows:
            r["subject"] = subj
            r["dataset"] = dataset
            all_rows.append(r)
            print(
                f"  [{labels[r['group']]:<34}] kappa_win={r['kappa_window']:+.3f} "
                f"acc_win={r['acc_window']:.3f} | kappa_trial={r['kappa_trial']:+.3f} "
                f"acc_trial={r['acc_trial']:.3f}"
            )

    print("\n" + "=" * 78)
    print(f"汇总（均值，基线组 = {baseline}）")
    print(
        f"  {'group':<32}{'n':>3}{'Kappa_win':>11}{'Δ_win':>9}"
        f"{'Kappa_trial':>13}{'Δ_trial':>9}"
    )
    for s in summarize(all_rows, baseline=baseline):
        print(
            f"  {s['group']:<32}{s['n']:>3}{s['mean_kappa_window']:+11.3f}"
            f"{s.get('delta_kappa_window', float('nan')):+9.3f}"
            f"{s['mean_kappa_trial']:+13.3f}"
            f"{s.get('delta_kappa_trial', float('nan')):+9.3f}"
        )

    # 逐受试配对 Δ + bootstrap 区间（描述性证据；受试少 → 区间宽）
    chain = list(groups)
    pairs = [(chain[i], chain[i + 1]) for i in range(len(chain) - 1)]
    if len(chain) > 2:
        pairs.append((chain[0], chain[-1]))
    delta_rows = []
    print("\n逐受试配对 Δ（后一组 − 前一组；均值与 95% bootstrap 区间，n_boot=10000）")
    for ga, gb in pairs:
        for metric in ("kappa_window", "kappa_trial"):
            d = paired_deltas(all_rows, ga, gb, metric)
            mean, lo, hi = bootstrap_mean_ci(d)
            delta_rows.append(
                {
                    "group_a": ga,
                    "group_b": gb,
                    "metric": metric,
                    "n_subjects": int(d.size),
                    "mean_delta": mean,
                    "ci_lo": lo,
                    "ci_hi": hi,
                    "per_subject": ";".join(f"{v:+.4f}" for v in d),
                }
            )
            print(
                f"  {ga:<28}→ {gb:<28} {metric:<13} "
                f"Δ={mean:+.3f} [95%CI {lo:+.3f}, {hi:+.3f}]  逐受试="
                f"{np.array2string(d, precision=3, separator=',')}"
            )

    if csv_path:
        path = Path(csv_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        cols = [
            "dataset", "subject", "group", "n_channels", "channels",
            "kappa_window", "acc_window", "kappa_trial", "acc_trial",
            "n_train_windows", "n_test_windows", "n_test_trials",
        ]  # fmt: skip
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(",".join(cols) + "\n")
            for r in all_rows:
                f.write(
                    ",".join(
                        f"{r[c]:.4f}" if isinstance(r[c], float) else str(r[c]) for c in cols
                    )
                    + "\n"
                )
        print(f"  CSV -> {path}")

        dpath = path.with_name(path.stem + "_deltas.csv")
        dcols = [
            "group_a", "group_b", "metric", "n_subjects",
            "mean_delta", "ci_lo", "ci_hi", "per_subject",
        ]  # fmt: skip
        with open(dpath, "w", encoding="utf-8", newline="") as f:
            f.write(",".join(dcols) + "\n")
            for r in delta_rows:
                f.write(
                    ",".join(
                        f"{r[c]:.4f}" if isinstance(r[c], float) else str(r[c]) for c in dcols
                    )
                    + "\n"
                )
        print(f"  Δ CSV -> {dpath}")

    print("-" * 78)
    print(
        "口径: notch50 + bp8-30(4) + 子集内 CAR | 窗 2.0s/0.5s (cue后1.0s起, 3窗/trial) | "
        "CSP(4,log,reg=oas) + LDA(lsqr,shrinkage=auto) | session1 前20/类 训 → session2 全测"
    )
    if dataset == "bci4_2a":
        print("注意: BCI IV 2a **无 P3/P4/Oz**，本结果只涉及运动区内部子集，不能推及顶叶/枕叶。")
    print("红线: Kappa 为内部工程证据，不对外报告准确率；本消融不是分区特征/决策融合。")
    return all_rows


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="N3 多脑区通道子集消融")
    parser.add_argument("--dataset", default="openbmi", choices=["openbmi", "bci4_2a"])
    parser.add_argument("--subjects", type=int, nargs="*", default=None)
    parser.add_argument("--csv", default=None)
    parser.add_argument("--cache-dir", default=None, help="原始 trial 数组缓存目录（可选）")
    parser.add_argument("--base", default=None, help="数据目录（默认按数据集自动定位）")
    args = parser.parse_args(argv)

    subjects = args.subjects
    if not subjects:
        subjects = [1, 2, 3, 4, 5] if args.dataset == "openbmi" else list(range(1, 10))
    run_dataset(args.dataset, subjects, args.cache_dir, args.csv, args.base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
