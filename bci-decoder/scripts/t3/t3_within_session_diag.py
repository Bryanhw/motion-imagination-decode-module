# -*- coding: utf-8 -*-
"""T3 会话内诊断: 区分"受试无 MI 信号"与"跨会话漂移".

session1 前 25/类 训练 -> 后 25/类 测试, 管线与 t3_openbmi_baseline.py 完全一致。

用法:
    python scripts/t3/t3_within_session_diag.py            # 默认 S1-S5
    python scripts/t3/t3_within_session_diag.py 1 2 3 --csv out.csv

红线: 内部工程证据, 不对外报告准确率。
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from sklearn.metrics import accuracy_score, cohen_kappa_score

import t3_openbmi_baseline as B

HALF = 25  # per class within session1 (50/class total)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    csv_path = None
    if '--csv' in argv:
        i = argv.index('--csv')
        csv_path = argv[i + 1]
        del argv[i:i + 2]
    subjects = [int(a) for a in argv] if argv else [1, 2, 3, 4, 5]

    sos_n, sos_b = B._sos_notch(), B._sos_band()
    starts = B._starts()
    n_wpt = len(starts)

    print('=' * 70)
    print('[within-session] session1: 前25/类 训练 -> 后25/类 测试 (同管线)')
    print(f'data: {B.BASE}')
    print('=' * 70)
    rows = []
    for subj in subjects:
        X, y = B.load_run(1, subj)  # 100 trials, 50/class
        tr, te = [], []
        for c in (0, 1):
            idx = np.where(y == c)[0]
            tr.append(idx[:HALF])
            te.append(idx[HALF:2 * HALF])
        tr, te = np.concatenate(tr), np.concatenate(te)

        Xtr_w = B._trials_to_windows(X[tr], sos_n, sos_b)
        Xte_w = B._trials_to_windows(X[te], sos_n, sos_b)
        Ytr_w = np.repeat(y[tr], n_wpt)
        Yte_w = np.repeat(y[te], n_wpt)

        np.random.seed(0)
        pipe = B._build_pipe()
        pipe.fit(Xtr_w, Ytr_w)
        pc = pipe.predict(Xte_w)
        kw, aw = cohen_kappa_score(Yte_w, pc), accuracy_score(Yte_w, pc)
        kt, at, _ = B.trial_vote_kappa(pipe, Xte_w, n_wpt, y[te])
        print(f'[S{subj:02d}] within-session1: 窗口 kappa={kw:+.3f} acc={aw:.3f} | '
              f'trial投票 kappa={kt:+.3f} acc={at:.3f}')
        rows.append((subj, kw, aw, kt, at))

    print('-' * 70)
    kw = np.mean([r[1] for r in rows]); kt = np.mean([r[3] for r in rows])
    print(f'MEAN within-session: kappa_win={kw:+.3f} kappa_trial={kt:+.3f}')
    print(f'  kappa>=0.30: window {sum(r[1] >= 0.30 for r in rows)}/{len(rows)}, '
          f'trial {sum(r[3] >= 0.30 for r in rows)}/{len(rows)}')
    print('解读: 若某受试 within≈0 -> 该受试在本管线下无可分 MI 信号(个体差异);')
    print('      若 within>0 但 cross-session≈0 -> 跨会话漂移/校准失效。')
    print('内部工程证据, 不对外报告。')

    if csv_path:
        Path(csv_path).parent.mkdir(parents=True, exist_ok=True)
        with open(csv_path, 'w', encoding='utf-8', newline='') as f:
            f.write('subject,kappa_window,acc_window,kappa_trial,acc_trial\n')
            for row in rows:
                f.write(f'{row[0]},{row[1]:.4f},{row[2]:.4f},{row[3]:.4f},{row[4]:.4f}\n')
        print(f'  CSV -> {csv_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
