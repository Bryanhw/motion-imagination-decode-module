# -*- coding: utf-8 -*-
"""审校复核：S02 跨会话退化检查 + S04 负 Kappa 的 ERD 方向检查。"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, str(Path(r'D:\校企合作项目\bci-decoder\scripts\t3')))

import numpy as np
from scipy.signal import sosfiltfilt
from sklearn.metrics import confusion_matrix

import t3_openbmi_baseline as B

sos_n, sos_b = B._sos_notch(), B._sos_band()
starts = B._starts()
n_wpt = len(starts)


def cross(subj):
    Xtr, ytr = B.load_run(1, subj)
    Xte, yte = B.load_run(2, subj)
    idx = np.concatenate([np.where(ytr == c)[0][:20] for c in (0, 1)])
    Xtrw = B._trials_to_windows(Xtr[idx], sos_n, sos_b)
    Xtew = B._trials_to_windows(Xte, sos_n, sos_b)
    pipe = B._build_pipe()
    pipe.fit(Xtrw, np.repeat(ytr[idx], n_wpt))
    pw = pipe.predict(Xtew)
    pt = pw.reshape(-1, n_wpt)
    trial_pred = np.array([np.bincount(v, minlength=2).argmax() for v in pt])
    print(f'--- S{subj:02d} cross-session ---')
    print('  window pred counts (0=left,1=right):', np.bincount(pw, minlength=2).tolist())
    print('  trial  pred counts (0=left,1=right):', np.bincount(trial_pred, minlength=2).tolist())
    print('  trial  true counts:', np.bincount(yte, minlength=2).tolist())
    print('  trial  confusion [true x pred]:\n', confusion_matrix(yte, trial_pred, labels=[0, 1]))


def within(subj):
    X, y = B.load_run(1, subj)
    tr, te = [], []
    for c in (0, 1):
        i = np.where(y == c)[0]
        tr.append(i[:25]); te.append(i[25:50])
    tr, te = np.concatenate(tr), np.concatenate(te)
    Xtrw = B._trials_to_windows(X[tr], sos_n, sos_b)
    Xtew = B._trials_to_windows(X[te], sos_n, sos_b)
    pipe = B._build_pipe()
    pipe.fit(Xtrw, np.repeat(y[tr], n_wpt))
    pw = pipe.predict(Xtew)
    pt = pw.reshape(-1, n_wpt)
    trial_pred = np.array([np.bincount(v, minlength=2).argmax() for v in pt])
    print(f'--- S{subj:02d} within-session ---')
    print('  window pred counts:', np.bincount(pw, minlength=2).tolist())
    print('  trial  pred counts:', np.bincount(trial_pred, minlength=2).tolist())
    print('  trial  true counts:', np.bincount(y[te], minlength=2).tolist())
    print('  trial  confusion [true x pred]:\n', confusion_matrix(y[te], trial_pred, labels=[0, 1]))


def erd(subj):
    """同 session1：按真实标签比较 C3/C4 的 8-30Hz 对数功率；左手应在 C4 出现 ERD。"""
    X, y = B.load_run(1, subj)
    seg = X[:, :, 250:750].copy()
    for i in range(len(seg)):
        seg[i] = sosfiltfilt(sos_b, sosfiltfilt(sos_n, seg[i], axis=-1), axis=-1)
    lp = np.log(np.var(seg, axis=-1) + 1e-20)  # trials x 8
    c3, c4 = lp[:, 0], lp[:, 2]
    print(f'--- S{subj:02d} ERD check (session1) ---')
    for cls, name in ((0, 'left(0)'), (1, 'right(1)')):
        m = y == cls
        print(f'  {name}: C3 logpow={c3[m].mean():+.3f}  C4 logpow={c4[m].mean():+.3f}  C4-C3={c4[m].mean()-c3[m].mean():+.3f}')
    print(f'  expected: left hand -> C4 lower than C3 (C4-C3 < 0); right hand -> C4-C3 > 0')


cross(2); within(2); erd(2)
cross(4); within(4); erd(4)
