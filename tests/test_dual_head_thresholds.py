import numpy as np

from training.criticality.train_dual_head import eval_delay_metrics


def _scores(rng: np.random.Generator, n: int, pos_mean: float):
    y = (rng.random(n) < 0.4).astype(int)
    p = np.clip(np.where(y == 1, rng.normal(pos_mean, 0.15, n), rng.normal(0.3, 0.15, n)), 0, 1)
    return y, p


def test_high_recall_threshold_is_selected_on_validation_not_test():
    rng = np.random.default_rng(0)
    y_val, p_val = _scores(rng, 4000, pos_mean=0.70)
    y_test, p_test = _scores(rng, 4000, pos_mean=0.50)  # shifted: a test-tuned threshold would be much lower
    dur = np.ones(len(y_test))

    out = eval_delay_metrics(y_val, p_val, y_test, p_test, dur, dur)

    thr = out["val_high_recall"]["threshold"]
    assert out["test_high_recall"]["threshold"] == thr
    assert out["val_high_recall"]["recall"] >= 0.80
    # the same rule fitted on test would pick a clearly lower cut-off
    test_rule = max(t for t in np.round(np.arange(0.05, 0.95, 0.01), 2)
                    if ((p_test >= t) & (y_test == 1)).sum() / (y_test == 1).sum() >= 0.80)
    assert thr > test_rule + 0.05
