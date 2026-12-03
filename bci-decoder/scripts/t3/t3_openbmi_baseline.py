# -*- coding: utf-8 -*-
"""T3 OpenBMI 外部效度基线: session1 训练(N=20/类) -> session2 测试.

口径(沿用 M4 D1): notch50 + bp8-30(4) + CAR; 窗 2.0s/0.5s (CUE_IDX=250, WINDOW=500, STEP=125, N_EPOCH=1001);
CSP(4, log=True) + LDA(lsqr, shrinkage='auto'); 窗口级 Kappa + trial 级投票 Kappa.

数据: 直连 scipy.io.loadmat 读取 OpenBMI (Lee2019 MI), 完全绕开 moabb/nemar 下载层。
数据目录: 环境变量 OPENBMI_DIR, 缺省为仓库内 .deepworks/mne_data/... (不入库, 需自行下载)。

红线: Kappa 为内部工程证据, 不对外报告准确率 (AGENTS.md 红线 5/6)。

用法:
    python scripts/t3/t3_openbmi_baseline.py                 # 自动发现已下载受试
    python scripts/t3/t3_openbmi_baseline.py 1 2 3 4 5       # 指定受试
    python scripts/t3/t3_openbmi_baseline.py 1 2 3 4 5 --csv out.csv
"""
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')

import numpy as np
from scipy.io import loadmat
from scipy.signal import iirnotch, tf2sos, butter, sosfiltfilt
from sklearn.metrics import accuracy_score, cohen_kappa_score
from sklearn.pipeline import make_pipeline
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis as LDA
from mne.decoding import CSP
import mne

mne.set_log_level('WARNING')

# ---- 契约与口径常量 (与 M4 对齐) ----
CONTRACT = ['C3', 'Cz', 'C4', 'CP3', 'CP4', 'P3', 'P4', 'Oz']
EVENT_ID = {'left_hand': 2, 'right_hand': 1}   # OpenBMI y_dec: left=2, right=1
SFREQ = 250.0
WINDOW = 500
STEP = 125
CUE_IDX = 250
N_EPOCH = 1001
N_PER_CLASS = 20

_DEFAULT_BASE = (Path(__file__).resolve().parents[3] / '.deepworks' / 'mne_data' /
                 'MNE-lee2019-mi-data' / 'gigadb-datasets' / 'live' / 'pub' /
                 '10.5524' / '100001_101000' / '100542')
BASE = os.environ.get('OPENBMI_DIR', str(_DEFAULT_BASE))


def _sos_notch(sfreq=SFREQ):
    b, a = iirnotch(50.0, 30.0, fs=sfreq)
    return tf2sos(b, a)


def _sos_band(sfreq=SFREQ):
    return butter(4, [8.0, 30.0], btype='bandpass', fs=sfreq, output='sos')


def _offline_epoch(x, sos_n, sos_b):
    y = sosfiltfilt(sos_n, x, axis=-1)
    y = sosfiltfilt(sos_b, y, axis=-1)
    return y - y.mean(axis=0, keepdims=True)  # CAR


def _windows(x, starts):
    return np.stack([x[:, s:s + WINDOW] for s in starts])


def _starts():
    return np.arange(CUE_IDX, N_EPOCH - WINDOW + 1, STEP, dtype=int)


def _trials_to_windows(X, sos_n, sos_b):
    wins = np.concatenate(
        [_windows(_offline_epoch(x, sos_n, sos_b), _starts()) for x in X], axis=0
    )
    return wins


def _build_pipe():
    # 8 通道 CAR 后协方差必然秩亏(空间去均值->秩<=7), reg=None 会奇异导致 eigh 非正定.
    # 加 Ledoit-Wolf 收缩(shrinkage) 保证数值稳定, 不改变 CSP(4,log) 本质.
    return make_pipeline(CSP(n_components=4, log=True, reg='oas'),
                         LDA(solver='lsqr', shrinkage='auto'))


def load_run(session, subject=1):
    p = os.path.join(BASE, f'session{session}', f's{subject}',
                     f'sess{session:02d}_subj{subject:02d}_EEG_MI.mat')
    data = loadmat(p)['EEG_MI_train'][0, 0]
    sfreq_orig = int(data['fs'].item())
    t = data['t'].squeeze().astype(int)
    y = data['y_dec'].squeeze().astype(int)
    x = data['x']
    ch = [np.squeeze(c).item() for c in np.ravel(data['chan'])]
    picks = [ch.index(c) for c in CONTRACT]
    x8 = x[:, picks]
    info = mne.create_info(ch_names=list(CONTRACT), sfreq=sfreq_orig, ch_types='eeg')
    raw = mne.io.RawArray(data=x8.T * 1e-6, info=info, verbose='WARNING')
    raw = raw.resample(SFREQ, verbose='WARNING')
    t250 = (t / (sfreq_orig / SFREQ)).astype(int)
    events = np.c_[t250, np.zeros(t250.size, int), y]
    epochs = mne.Epochs(raw, events, event_id=EVENT_ID, tmin=0.0, tmax=(N_EPOCH-1)/SFREQ,
                        baseline=None, preload=True, verbose='WARNING')
    labels = np.array([0 if e[-1] == 2 else 1 for e in epochs.events])  # 0=left, 1=right
    return epochs.get_data(), labels


def trial_vote_kappa(pipe, Xte_w, starts_len, y_te_int):
    """每 trial 的 n_wpt 个窗口 argmax 投票 -> trial 级标签, 计算 Kappa."""
    pc_win = pipe.predict(Xte_w)
    n_wpt = len(_starts())
    votes = pc_win.reshape(-1, n_wpt)
    trial_pred = np.array([np.bincount(v, minlength=2).argmax() for v in votes])
    return cohen_kappa_score(y_te_int, trial_pred), accuracy_score(y_te_int, trial_pred), pc_win


def discover_subjects():
    return sorted({
        int(p.name[1:]) for p in os.scandir(os.path.join(BASE, 'session1'))
        if p.is_dir() and p.name[1:].isdigit()
    })


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    csv_path = None
    if '--csv' in argv:
        i = argv.index('--csv')
        csv_path = argv[i + 1]
        del argv[i:i + 2]
    subjects = [int(a) for a in argv] if argv else discover_subjects()
    if not subjects:
        print(f'[ERR] 未发现已下载受试, 请检查 OPENBMI_DIR={BASE}', file=sys.stderr)
        return 2

    print('=' * 70)
    print('[T3-OpenBMI] multi-subject baseline: session1 训练 N=20/类 -> session2 测试')
    print(f'data: {BASE}')
    print('=' * 70)
    results = []
    for subj in subjects:
        print(f'\n--- subject {subj} ---')
        Xtr, ytr = load_run(1, subj)
        Xte, yte = load_run(2, subj)
        print(f'  train: session1 trials={Xtr.shape[0]} '
              f'(left={int((ytr==0).sum())}, right={int((ytr==1).sum())})')
        print(f'  test : session2 trials={Xte.shape[0]} '
              f'(left={int((yte==0).sum())}, right={int((yte==1).sum())})')

        idx = [np.where(ytr == c)[0][:N_PER_CLASS] for c in (0, 1)]
        tr_idx = np.concatenate(idx)
        Xtr_n, ytr_n = Xtr[tr_idx], ytr[tr_idx]
        print(f'  训练子集: {len(tr_idx)} trials ({N_PER_CLASS}/类)')

        sos_n, sos_b = _sos_notch(), _sos_band()
        starts = _starts()
        n_wpt = len(starts)

        Xtr_w = _trials_to_windows(Xtr_n, sos_n, sos_b)
        Ytr_w = np.repeat(ytr_n, n_wpt)
        Xte_w = _trials_to_windows(Xte, sos_n, sos_b)
        Yte_w = np.repeat(yte, n_wpt)
        print(f'  窗口化: train={Xtr_w.shape}, test={Xte_w.shape}')

        np.random.seed(0)
        pipe = _build_pipe()
        pipe.fit(Xtr_w, Ytr_w)

        pc = pipe.predict(Xte_w)
        k_win = cohen_kappa_score(Yte_w, pc)
        a_win = accuracy_score(Yte_w, pc)
        k_tri, a_tri, _ = trial_vote_kappa(pipe, Xte_w, n_wpt, yte)

        print(f'  [S{subj:02d}] 窗口级:  acc={a_win:.3f}  kappa={k_win:+.3f}')
        print(f'  [S{subj:02d}] trial-级投票: acc={a_tri:.3f}  kappa={k_tri:+.3f}')
        results.append((subj, k_win, a_win, k_tri, a_tri))

    print('=' * 70)
    print('汇总 (每受试: session1 训20/类 -> session2 测):')
    print(f'  {"Subj":>5}  {"Kappa_win":>10}  {"Acc_win":>8}  {"Kappa_trial":>12}  {"Acc_trial":>9}')
    for subj, kw, aw, kt, at in results:
        print(f'  {subj:>5}  {kw:+10.3f}  {aw:8.3f}  {kt:+12.3f}  {at:9.3f}')
    if results:
        kw = np.mean([r[1] for r in results]); aw = np.mean([r[2] for r in results])
        kt = np.mean([r[3] for r in results]); at = np.mean([r[4] for r in results])
        print(f'  {"MEAN":>5}  {kw:+10.3f}  {aw:8.3f}  {kt:+12.3f}  {at:9.3f}')
        print(f'  kappa>=0.30: window {sum(r[1] >= 0.30 for r in results)}/{len(results)}, '
              f'trial {sum(r[3] >= 0.30 for r in results)}/{len(results)}')
        print(f'  median kappa: window {np.median([r[1] for r in results]):+.3f}, '
              f'trial {np.median([r[3] for r in results]):+.3f}')

    if csv_path:
        Path(csv_path).parent.mkdir(parents=True, exist_ok=True)
        with open(csv_path, 'w', encoding='utf-8', newline='') as f:
            f.write('subject,kappa_window,acc_window,kappa_trial,acc_trial\n')
            for row in results:
                f.write(f'{row[0]},{row[1]:.4f},{row[2]:.4f},{row[3]:.4f},{row[4]:.4f}\n')
        print(f'  CSV -> {csv_path}')

    print('-' * 70)
    print('口径: notch50+bp8-30(4)+CAR | 窗 2.0s/0.5s (cue后250点起) | CSP(4,log)+LDA(lsqr,shrinkage)')
    print('线索: Kappa>0.3 为 M3/M4 达标线; 本数字为内部工程证据, 不对外报告。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
