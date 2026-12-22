"""Training-failure labs: learning rate, exploding gradients, train/eval mode layers, seeds. Registered through aiml_labs_ml.add()."""
from __future__ import annotations

from aiml_labs_ml import _LCG, add

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# learning-rate schedule + range test + run diagnosis
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_LR_WORLD = '''
import math


def train(lr, steps=40, beta=0.5):
    """Heavy-ball SGD on an ill-conditioned bowl f(w) = 0.5 * (w0^2 + 10 * w1^2). Returns the loss at every step
    (inf once the run has blown up). The usable learning-rate window is narrow: too small barely moves, too large explodes."""
    w, v, hist = [1.0, 1.0], [0.0, 0.0], []
    for _ in range(steps):
        loss = 0.5 * (w[0] ** 2 + 10.0 * w[1] ** 2)
        if not math.isfinite(loss) or loss > 1e12:
            hist.append(float("inf"))
            continue
        hist.append(loss)
        g = [w[0], 10.0 * w[1]]
        for i in range(2):
            v[i] = beta * v[i] - lr * g[i]
            w[i] += v[i]
    return hist


LRS = [1e-4, 3e-4, 1e-3, 3e-3, 1e-2, 3e-2, 1e-1, 3e-1, 1.0]
'''

_LR_STARTER = '''"""Three runs of the same model, three different learning rates, one team guessing. Make the tooling decide.

Edit the functions in this section. Run prints the loss curve summary for every learning rate in the range test.
"""
import math


def lr_at(step, total_steps, base_lr, warmup_steps=0, min_lr=0.0):
    """Schedule: linear warm-up then cosine decay.

    step < warmup_steps  -> base_lr * (step + 1) / warmup_steps
    warmup <= step < total -> min_lr + 0.5 * (base_lr - min_lr) * (1 + cos(pi * progress)),
                              progress = (step - warmup_steps) / (total_steps - warmup_steps)
    step >= total_steps  -> min_lr
    ValueError for step < 0, total_steps <= 0 or warmup_steps >= total_steps.
    """
    return base_lr


def suggest_lr(lrs, losses):
    """Learning-rate range test: pair every lr with the loss its run ended on. Ignore non-finite losses, take the lr with the
    lowest loss (a tie goes to the SMALLER lr) and return one tenth of it, a safety margin below the edge of stability.
    ValueError when no loss is finite."""
    return max(lrs)


def classify_run(history):
    """Label a loss history, checked in this order:
    "diverging" if any value is not finite or the last value is above the first;
    "flat" if the loss improved by less than 5% of its first value;
    "noisy" if more than 30% of the step-to-step changes are increases;
    otherwise "ok". ValueError for fewer than two values."""
    return "ok"
'''

_LR_REF = '''"""Three runs of the same model, three different learning rates, one team guessing. Make the tooling decide.

Edit the functions in this section. Run prints the loss curve summary for every learning rate in the range test.
"""
import math


def lr_at(step, total_steps, base_lr, warmup_steps=0, min_lr=0.0):
    if step < 0 or total_steps <= 0 or warmup_steps >= total_steps:
        raise ValueError("bad schedule arguments")
    if step < warmup_steps:
        return base_lr * (step + 1) / warmup_steps
    if step >= total_steps:
        return min_lr
    progress = (step - warmup_steps) / (total_steps - warmup_steps)
    return min_lr + 0.5 * (base_lr - min_lr) * (1 + math.cos(math.pi * progress))


def suggest_lr(lrs, losses):
    pairs = [(loss, lr) for lr, loss in zip(lrs, losses) if math.isfinite(loss)]
    if not pairs:
        raise ValueError("no finite loss in the range test")
    return min(pairs)[1] / 10.0


def classify_run(history):
    if len(history) < 2:
        raise ValueError("need at least two loss values")
    if any(not math.isfinite(v) for v in history) or history[-1] > history[0]:
        return "diverging"
    if history[0] - history[-1] < 0.05 * history[0]:
        return "flat"
    ups = sum(1 for a, b in zip(history, history[1:]) if b > a)
    if ups > 0.3 * (len(history) - 1):
        return "noisy"
    return "ok"
'''

_LR_DEMO = '''
for lr in LRS:
    h = train(lr)
    print("lr=%-7g first=%-8.4g last=%-10.4g classify_run -> %s" % (lr, h[0], h[-1], classify_run(h)))
losses = [train(lr)[-1] for lr in LRS]
pick = suggest_lr(LRS, losses)
print("suggest_lr ->", pick, "| schedule at steps 0, 5, 50, 99:", [round(lr_at(s, 100, pick, 5, 1e-4), 6) for s in (0, 5, 50, 99)])
'''

add(dict(
    slug="ml-lr-schedule-range", title="Learning rate: warm-up and cosine schedule, a range test and a run doctor", category="Fix",
    difficulty="medium", minutes=30, xp=170,
    summary="Implement a warm-up plus cosine learning-rate schedule, pick a starting rate from a range test that survives diverged runs, and classify loss curves as diverging, flat, noisy or ok.",
    symptom="Nobody trusts the learning rate: runs at 1.0 blow up, runs at 1e-4 look frozen, and the shared schedule helper ignores warm-up.",
    instructions=(
        "Implement in solution.py (docstrings hold the exact rules):\n"
        "  lr_at(step, total_steps, base_lr, warmup_steps=0, min_lr=0.0): linear warm-up, then cosine decay to min_lr.\n"
        "  suggest_lr(lrs, losses): lowest finite final loss (ties to the smaller lr), divided by 10.\n"
        "  classify_run(history): 'diverging', 'flat', 'noisy' or 'ok' (checked in that order).\n"
        "Success = exact schedule values, a range test that skips blown-up runs, and a suggested rate that really trains."),
    learner_starter=_LR_STARTER, learner_ref=_LR_REF, world=_LR_WORLD, demo=_LR_DEMO,
    visible=[
        ("the schedule warms up linearly and reaches base_lr at the end of warm-up", '''
            assert abs(lr_at(0, 100, 0.1, warmup_steps=5) - 0.02) < 1e-12
            assert abs(lr_at(4, 100, 0.1, warmup_steps=5) - 0.1) < 1e-12
            assert abs(lr_at(5, 100, 0.1, warmup_steps=5) - 0.1) < 1e-12
        '''),
        ("classify_run labels the four shapes", '''
            assert classify_run([5, 4, 3, 2, 1]) == "ok"
            assert classify_run([5, 6, 9, float("inf")]) == "diverging"
            assert classify_run([5.0, 4.99, 4.98, 4.97]) == "flat"
        '''),
    ],
    hidden=[
        ("cosine decay: midpoint, floor and end of training", '''
            import math
            mid = lr_at(55, 105, 0.1, warmup_steps=5, min_lr=0.0)
            assert abs(mid - 0.05) < 1e-9, mid
            assert abs(lr_at(7, 100, 0.2, 5, 0.02) - (0.02 + 0.5 * 0.18 * (1 + math.cos(math.pi * 2 / 95)))) < 1e-12
            assert lr_at(100, 100, 0.1, 5, 0.001) == 0.001 and lr_at(5000, 100, 0.1, 5, 0.001) == 0.001
            assert lr_at(99, 100, 0.1, 0, 0.001) < 0.0011
        '''),
        ("the schedule never exceeds base_lr and falls monotonically after warm-up", '''
            vals = [lr_at(s, 60, 0.3, 6, 0.003) for s in range(60)]
            assert max(vals) <= 0.3 + 1e-12
            assert all(a <= b + 1e-12 for a, b in zip(vals[:6], vals[1:6]))
            assert all(a >= b - 1e-12 for a, b in zip(vals[6:], vals[7:]))
        '''),
        ("bad schedule arguments raise ValueError", '''
            for args in ((-1, 100, 0.1), (0, 0, 0.1), (0, 100, 0.1, 100), (0, 100, 0.1, 120)):
                try:
                    lr_at(*args)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError for %r" % (args,))
        '''),
        ("suggest_lr skips non-finite runs, breaks ties to the smaller lr and divides by ten", '''
            assert abs(suggest_lr([0.01, 0.1, 1.0], [0.5, 0.2, float("inf")]) - 0.01) < 1e-12
            assert abs(suggest_lr([0.001, 0.01, 0.1], [0.3, 0.3, 0.9]) - 0.0001) < 1e-12
            assert abs(suggest_lr([1.0, 10.0], [float("nan"), 2.0]) - 1.0) < 1e-12
            try:
                suggest_lr([0.1, 1.0], [float("inf"), float("nan")])
            except ValueError:
                pass
            else:
                raise AssertionError("expected ValueError when every run diverged")
        '''),
        ("classify_run boundaries: flat at 5%, noisy above 30% increases, errors", '''
            assert classify_run([10.0, 9.4, 9.0, 8.0]) == "ok"
            assert classify_run([10.0, 9.6, 9.51]) == "flat"
            assert classify_run([10, 8, 9, 7, 8, 6, 7, 5]) == "noisy"
            assert classify_run([10, 9, 8, 9, 7, 6, 5.5, 5, 4, 3]) == "ok"
            assert classify_run([1.0, 2.0]) == "diverging" and classify_run([2.0, 2.0]) == "flat"
            try:
                classify_run([1.0])
            except ValueError:
                pass
            else:
                raise AssertionError("expected ValueError for a one-point history")
        '''),
        ("on the real range test the extremes are diagnosed correctly", '''
            assert classify_run(W.train(1.0)) == "diverging"
            assert classify_run(W.train(1e-4)) == "ok", classify_run(W.train(1e-4))
            assert classify_run(W.train(3e-1)) in ("diverging", "noisy")
        '''),
        ("the suggested rate comes from the range test and trains cleanly", '''
            losses = [W.train(lr)[-1] for lr in W.LRS]
            lr = suggest_lr(W.LRS, losses)
            assert 1e-3 <= lr <= 3e-2, lr
            h = W.train(lr)
            assert classify_run(h) in ("ok", "noisy") and h[-1] < 0.05 * h[0], (lr, h[0], h[-1])
        '''),
    ],
    hints=[
        (0, "Run it. The range test prints every learning rate with the same label and suggest_lr just returns the largest rate, which is the one that explodes. All three helpers are stubs."),
        (10, "A learning-rate range test is: train briefly at many rates, record the final loss, ignore runs that blew up, and start BELOW the best one. The best rate sits at the edge of stability, which is why the margin is a factor of ten."),
        (25, "suggest_lr: build pairs of (loss, lr) for finite losses only (math.isfinite), take min(pairs) so a tie on loss is broken by the smaller lr, and return lr / 10.0. Raise ValueError when pairs is empty."),
        (40, "lr_at: warm-up branch base_lr * (step + 1) / warmup_steps, floor branch for step >= total_steps, and in between min_lr + 0.5 * (base_lr - min_lr) * (1 + math.cos(math.pi * progress)) with progress = (step - warmup_steps) / (total_steps - warmup_steps)."),
        (60, "classify_run: first test any(not math.isfinite(v)) or history[-1] > history[0] for 'diverging', then history[0] - history[-1] < 0.05 * history[0] for 'flat', then count increases with zip(history, history[1:]) and compare with 0.3 * (len(history) - 1) for 'noisy'."),
    ],
    explanation=("Learning rate is the one hyper-parameter that fails loudly. A range test finds the edge of stability by sweeping rates and "
                 "keeping the best finite run; the working rate sits an order of magnitude below it. A warm-up avoids early blow-ups when "
                 "adaptive statistics are still cold and cosine decay anneals into a minimum. Classifying the loss curve (diverging, flat, noisy, "
                 "ok) turns 'it looks wrong' into a check a pipeline can run on every job."),
    learn=["Warm-up plus cosine decay, exactly", "Reading a learning-rate range test and surviving diverged runs",
           "Why the working rate sits below the best swept rate", "Turning loss curves into machine-checkable labels"],
    limits=["The 'model' is a two-parameter quadratic bowl trained with heavy-ball momentum; real networks have noisier curves but the same failure modes.",
            "Thresholds (5% flat, 30% noisy) are course conventions, not universal constants."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# exploding gradients: clip by GLOBAL norm and skip non-finite steps
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_GC_WORLD = '''
import math


def identity_clip(grads, max_norm):
    return grads, math.sqrt(sum(g * g for row in grads for g in row))


def train(clip_fn, max_norm=1.0, lr=0.001, steps=400, bad_step=7):
    """A 25-step linear recurrence h_T = a * w**25, loss (h_T - 1)^2. The gradient w.r.t. w contains w**24 so a small
    error in w becomes an enormous gradient. Step `bad_step` also receives a NaN gradient (a corrupt batch).
    clip_fn(grads, max_norm) -> (clipped_grads or None, norm); None means 'skip this step'."""
    w, a, T = 1.2, 1.0, 25
    hist, norms, skipped = [], [], 0
    for step in range(steps):
        try:
            h = a * w ** T
            loss = (h - 1.0) ** 2
        except OverflowError:
            loss = float("inf")
        hist.append(loss)
        if not math.isfinite(loss):
            break
        gw = 2 * (h - 1.0) * a * T * w ** (T - 1)
        ga = 2 * (h - 1.0) * w ** T
        grads = [[gw], [ga]]
        if step == bad_step:
            grads = [[float("nan")], [float("nan")]]
        clipped, norm = clip_fn(grads, max_norm)
        norms.append(norm)
        if clipped is None:
            skipped += 1
            continue
        w -= lr * clipped[0][0]
        a -= lr * clipped[1][0]
    return {"loss_history": hist, "norms": norms, "skipped": skipped, "w": w, "a": a}
'''

_GC_STARTER = '''"""A recurrent model's loss shoots to 1e30 within a handful of steps, then NaN. Clip the gradient the way the framework does.

Edit the functions in this section. Run trains the toy recurrence unclipped and with your clipping.
"""
import math


def global_norm(grads):
    """grads is a list of per-parameter lists of floats. Return the L2 norm over ALL numbers together."""
    return max(abs(g) for row in grads for g in row)


def clip_by_global_norm(grads, max_norm):
    """Return (clipped_grads, norm).

    * norm = global_norm(grads); max_norm must be > 0 (ValueError otherwise)
    * if norm is not finite return (None, norm): the caller skips the whole step
    * if norm <= max_norm return an unchanged COPY of grads
    * otherwise multiply EVERY number by max_norm / norm (the direction is preserved, the new global norm is max_norm)
    Never modify `grads` in place.
    """
    return grads, global_norm(grads)
'''

_GC_REF = '''"""A recurrent model's loss shoots to 1e30 within a handful of steps, then NaN. Clip the gradient the way the framework does.

Edit the functions in this section. Run trains the toy recurrence unclipped and with your clipping.
"""
import math


def global_norm(grads):
    return math.sqrt(sum(g * g for row in grads for g in row))


def clip_by_global_norm(grads, max_norm):
    if max_norm <= 0:
        raise ValueError("max_norm must be positive")
    norm = global_norm(grads)
    if not math.isfinite(norm):
        return None, norm
    if norm <= max_norm:
        return [list(row) for row in grads], norm
    scale = max_norm / norm
    return [[g * scale for g in row] for row in grads], norm
'''

_GC_DEMO = '''
raw = train(identity_clip)
print("unclipped: losses", ["%.3g" % v for v in raw["loss_history"][:6]], "... steps run:", len(raw["loss_history"]))
res = train(clip_by_global_norm, max_norm=1.0)
print("clipped:   steps", len(res["loss_history"]), "skipped", res["skipped"], "final loss %.3g" % res["loss_history"][-1])
print("largest gradient norm seen: %.3g" % max(n for n in res["norms"] if math.isfinite(n)))
'''

add(dict(
    slug="ml-grad-clip-explode", title="Exploding gradients: clip by global norm and skip corrupt steps", category="Fix",
    difficulty="hard", minutes=30, xp=200,
    summary="Implement global-norm gradient clipping (direction preserved, no in-place edits) and the skip-on-non-finite rule so a recurrent model trains through a corrupt batch.",
    symptom="Loss reaches 1e30 in a few steps and then NaN; the per-element clamp somebody added does not help, and one corrupt batch poisons every weight.",
    instructions=(
        "Implement in solution.py:\n"
        "  global_norm(grads): L2 norm over every number of every parameter.\n"
        "  clip_by_global_norm(grads, max_norm): (clipped, norm). Scale all numbers by max_norm / norm when the norm is above "
        "max_norm, return a copy when it is not, return (None, norm) when the norm is not finite, ValueError for max_norm <= 0.\n"
        "Run shows the unclipped and clipped training runs."),
    learner_starter=_GC_STARTER, learner_ref=_GC_REF, world=_GC_WORLD, demo=_GC_DEMO,
    visible=[
        ("global_norm is the L2 norm over all numbers", '''
            assert abs(global_norm([[3.0], [4.0]]) - 5.0) < 1e-12
            assert abs(global_norm([[1.0, 2.0], [2.0]]) - 3.0) < 1e-12
        '''),
        ("training with your clipping stays finite and learns", '''
            import math
            r = W.train(clip_by_global_norm, max_norm=1.0)
            assert all(math.isfinite(v) for v in r["loss_history"]), "loss became non-finite"
            assert r["loss_history"][-1] < 1e-3, r["loss_history"][-1]
        '''),
    ],
    hidden=[
        ("a large gradient is rescaled to exactly max_norm with its direction preserved", '''
            clipped, norm = clip_by_global_norm([[30.0, 0.0], [40.0]], 5.0)
            assert abs(norm - 50.0) < 1e-9
            assert abs(global_norm(clipped) - 5.0) < 1e-9
            assert abs(clipped[0][0] - 3.0) < 1e-9 and clipped[0][1] == 0.0 and abs(clipped[1][0] - 4.0) < 1e-9
        '''),
        ("a small gradient is returned unchanged as a copy", '''
            g = [[0.3, 0.4], [0.0]]
            clipped, norm = clip_by_global_norm(g, 1.0)
            assert abs(norm - 0.5) < 1e-12 and clipped == g and clipped is not g and clipped[0] is not g[0]
            exact, _ = clip_by_global_norm([[3.0], [4.0]], 5.0)
            assert exact == [[3.0], [4.0]]
        '''),
        ("the input is never modified", '''
            import copy
            g = [[30.0, 10.0], [40.0]]
            snap = copy.deepcopy(g)
            clip_by_global_norm(g, 1.0)
            assert g == snap
        '''),
        ("non-finite gradients mean 'skip the step'", '''
            import math
            for bad in (float("nan"), float("inf"), float("-inf")):
                clipped, norm = clip_by_global_norm([[1.0, bad], [2.0]], 1.0)
                assert clipped is None and not math.isfinite(norm), bad
        '''),
        ("max_norm must be positive", '''
            for bad in (0, -1.0):
                try:
                    clip_by_global_norm([[1.0]], bad)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError")
        '''),
        ("the corrupt batch is skipped exactly once and the run converges", '''
            r = W.train(clip_by_global_norm, max_norm=1.0)
            assert r["skipped"] == 1, r["skipped"]
            assert abs(r["w"] - 1.0) < 0.05 and r["loss_history"][-1] < 1e-3
            assert max(n for n in r["norms"] if n == n) > 100, "world sanity: gradients really are huge"
        '''),
        ("a tighter or looser clip still trains; the identity clip does not", '''
            import math
            for m in (1.0, 2.0, 5.0):
                r = W.train(clip_by_global_norm, max_norm=m)
                assert all(math.isfinite(v) for v in r["loss_history"]) and r["loss_history"][-1] < 1e-2, m
            raw = W.train(W.identity_clip)
            assert not all(math.isfinite(v) for v in raw["loss_history"]) or raw["loss_history"][-1] > 1.0
        '''),
    ],
    hints=[
        (0, "Run it. global_norm returns the largest absolute value and clip_by_global_norm never clips, so the unclipped and the 'clipped' run explode identically and the NaN batch is applied."),
        (10, "Clipping by GLOBAL norm treats all parameters as one vector: measure one length, then shrink every number by the same factor so the direction of the update is unchanged. Per-element clamping bends the direction."),
        (25, "global_norm is math.sqrt(sum(g * g for row in grads for g in row)). Use g * g, not g ** 2: for huge floats the power raises OverflowError while the product becomes inf, which you want to detect."),
        (40, "In clip_by_global_norm check max_norm <= 0 first (ValueError), then `if not math.isfinite(norm): return None, norm`, then `if norm <= max_norm: return [list(row) for row in grads], norm`."),
        (60, "Final branch: scale = max_norm / norm and return [[g * scale for g in row] for row in grads], norm. W.train treats a None result as a skipped step, which is how the NaN batch at step 7 is survived."),
    ],
    explanation=("Exploding gradients are a numerical fact of deep or recurrent products: a modest error in a weight is raised to a large "
                 "power. Clipping by global norm caps the length of the update while keeping its direction, which is why frameworks "
                 "implement torch.nn.utils.clip_grad_norm_ this way; per-element clamping changes the direction. A non-finite norm means the "
                 "batch is corrupt, and the safe action is to skip the optimiser step entirely and count it."),
    learn=["Global-norm clipping versus per-element clamping", "Why the update direction must be preserved",
           "Skipping optimiser steps on non-finite gradients", "Avoiding in-place edits of gradient buffers"],
    limits=["The model is a scalar recurrence h = a * w**25, chosen because its gradient explodes analytically; it is not an LSTM.",
            "Real training also logs the pre-clip norm and alerts when many steps are skipped."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# batch-norm and dropout in the wrong mode
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_EM_WORLD = '''
def make_batch():
    """Eight 2-feature samples used to warm up the running statistics."""
    return [[1.0, 10.0], [2.0, 12.0], [3.0, 14.0], [4.0, 16.0], [5.0, 18.0], [6.0, 20.0], [7.0, 22.0], [8.0, 24.0]]
'''

_EM_STARTER = '''"""A model that is perfect on the validation notebook gives a different answer for the same input depending on what else is
in the request batch, and drops values at random in production. A layer is in training mode while serving.

Edit the classes in this section. Run shows the same row scored alone and inside a bigger batch.
"""
import math
import random


class BatchNorm1d:
    """Normalise each feature of a batch (a list of equal-length lists). No learnable scale/shift.

    train mode: use the batch mean and BIASED variance (divide by n) to normalise and update the running statistics:
        running_mean = (1 - momentum) * running_mean + momentum * batch_mean
        running_var  = (1 - momentum) * running_var  + momentum * batch_var * n / (n - 1)      (unbiased)
        a training batch with one row raises ValueError
    eval mode: normalise with running_mean and running_var and change nothing.
    out = (x - mean) / sqrt(var + eps). Initial running_mean = 0, running_var = 1 per feature.
    """

    def __init__(self, features, momentum=0.1, eps=1e-5):
        self.features, self.momentum, self.eps = features, momentum, eps
        self.running_mean = [0.0] * features
        self.running_var = [1.0] * features
        self.training = True

    def forward(self, batch):
        n = len(batch)
        cols = list(zip(*batch))
        mean = [sum(c) / n for c in cols]
        var = [sum((v - m) ** 2 for v in c) / n for c, m in zip(cols, mean)]
        return [[(x - m) / math.sqrt(v + self.eps) for x, m, v in zip(row, mean, var)] for row in batch]


def dropout(x, p, training, rng):
    """Inverted dropout on a list of floats. Training: drop an element (0.0) when rng.random() < p, scale survivors by
    1 / (1 - p). Eval, or p == 0: return a plain copy. ValueError unless 0 <= p < 1."""
    return [0.0 if rng.random() < p else v / (1 - p) for v in x]


class Net:
    """BatchNorm1d followed by dropout. train(mode) and eval() must switch EVERY layer."""

    def __init__(self, features, p=0.5):
        self.bn = BatchNorm1d(features)
        self.p = p
        self.training = True

    def train(self, mode=True):
        self.training = mode
        return self

    def eval(self):
        return self.train(False)

    def forward(self, batch, rng):
        return [dropout(row, self.p, True, rng) for row in self.bn.forward(batch)]
'''

_EM_REF = '''"""A model that is perfect on the validation notebook gives a different answer for the same input depending on what else is
in the request batch, and drops values at random in production. A layer is in training mode while serving.

Edit the classes in this section. Run shows the same row scored alone and inside a bigger batch.
"""
import math
import random


class BatchNorm1d:
    def __init__(self, features, momentum=0.1, eps=1e-5):
        self.features, self.momentum, self.eps = features, momentum, eps
        self.running_mean = [0.0] * features
        self.running_var = [1.0] * features
        self.training = True

    def forward(self, batch):
        if self.training:
            n = len(batch)
            if n < 2:
                raise ValueError("need more than one row per batch in training mode")
            cols = list(zip(*batch))
            mean = [sum(c) / n for c in cols]
            var = [sum((v - m) ** 2 for v in c) / n for c, m in zip(cols, mean)]
            mo = self.momentum
            self.running_mean = [(1 - mo) * r + mo * m for r, m in zip(self.running_mean, mean)]
            self.running_var = [(1 - mo) * r + mo * v * n / (n - 1) for r, v in zip(self.running_var, var)]
        else:
            mean, var = self.running_mean, self.running_var
        return [[(x - m) / math.sqrt(v + self.eps) for x, m, v in zip(row, mean, var)] for row in batch]


def dropout(x, p, training, rng):
    if not 0 <= p < 1:
        raise ValueError("p must satisfy 0 <= p < 1")
    if not training or p == 0:
        return list(x)
    return [0.0 if rng.random() < p else v / (1 - p) for v in x]


class Net:
    def __init__(self, features, p=0.5):
        self.bn = BatchNorm1d(features)
        self.p = p
        self.training = True

    def train(self, mode=True):
        self.training = mode
        self.bn.training = mode
        return self

    def eval(self):
        return self.train(False)

    def forward(self, batch, rng):
        return [dropout(row, self.p, self.training, rng) for row in self.bn.forward(batch)]
'''

_EM_DEMO = '''
batch = make_batch()
net = Net(2, p=0.5)
for _ in range(30):
    net.forward(batch, random.Random(0))
net.eval()
row = [4.5, 17.0]
alone = net.forward([row], random.Random(1))[0]
inside = net.forward([row] + batch, random.Random(2))[0]
print("running_mean:", [round(m, 2) for m in net.bn.running_mean], "(true feature means 4.5 and 17.0)")
print("same row scored alone    :", [round(v, 3) for v in alone])
print("same row inside a batch  :", [round(v, 3) for v in inside])
print("deterministic in eval?   :", alone == inside)
'''

add(dict(
    slug="ml-eval-mode-layers", title="Serving in training mode: batch-norm statistics and dropout in eval", category="Fix",
    difficulty="hard", minutes=35, xp=220,
    summary="Implement batch-norm with running statistics (momentum and unbiased variance), inverted dropout, and a model whose eval() switches every layer so serving is deterministic and independent of the batch.",
    symptom="The same request returns different scores depending on what else is in the batch, and a fraction of features are randomly zeroed in production.",
    instructions=(
        "Fix solution.py (docstrings hold the exact rules):\n"
        "  BatchNorm1d.forward: batch statistics + running-statistics update in training, running statistics only in eval.\n"
        "  dropout(x, p, training, rng): inverted dropout, identity in eval, ValueError unless 0 <= p < 1.\n"
        "  Net.train(mode)/eval(): switch the BatchNorm layer too, and forward must respect the mode.\n"
        "Success = in eval mode a row's output does not depend on the batch around it and nothing is randomly dropped."),
    learner_starter=_EM_STARTER, learner_ref=_EM_REF, world=_EM_WORLD, demo=_EM_DEMO,
    visible=[
        ("eval output for a row does not depend on its batch neighbours", '''
            import random
            net = Net(2, p=0.5)
            for _ in range(20):
                net.forward(W.make_batch(), random.Random(0))
            net.eval()
            row = [4.5, 17.0]
            a = net.forward([row], random.Random(1))[0]
            b = net.forward([row] + W.make_batch(), random.Random(2))[0]
            assert a == b, (a, b)
        '''),
        ("dropout is the identity in eval mode", '''
            import random
            assert dropout([1.0, 2.0, 3.0], 0.5, False, random.Random(0)) == [1.0, 2.0, 3.0]
        '''),
    ],
    hidden=[
        ("training mode normalises with the batch (zero mean, unit variance) and updates running stats", '''
            bn = BatchNorm1d(2)
            out = bn.forward(W.make_batch())
            for f in range(2):
                col = [r[f] for r in out]
                assert abs(sum(col) / len(col)) < 1e-9
                assert abs(sum(v * v for v in col) / len(col) - 1) < 1e-4
            assert abs(bn.running_mean[0] - 0.45) < 1e-9 and abs(bn.running_mean[1] - 1.7) < 1e-9, bn.running_mean
            assert abs(bn.running_var[0] - (0.9 * 1.0 + 0.1 * 5.25 * 8 / 7)) < 1e-9, bn.running_var
        '''),
        ("running statistics converge to the data statistics with momentum", '''
            bn = BatchNorm1d(2, momentum=0.2)
            for _ in range(200):
                bn.forward(W.make_batch())
            assert abs(bn.running_mean[0] - 4.5) < 1e-6 and abs(bn.running_mean[1] - 17.0) < 1e-6
            assert abs(bn.running_var[0] - 6.0) < 1e-4 and abs(bn.running_var[1] - 24.0) < 1e-3
        '''),
        ("eval mode uses and never changes the running statistics", '''
            bn = BatchNorm1d(2)
            bn.running_mean, bn.running_var = [4.5, 17.0], [6.0, 24.0]
            bn.training = False
            before = (list(bn.running_mean), list(bn.running_var))
            out = bn.forward([[4.5, 17.0], [10.5, 17.0 + 24.0 ** 0.5]])
            assert abs(out[0][0]) < 1e-9 and abs(out[0][1]) < 1e-9
            assert abs(out[1][0] - 6.0 / (6.0 + 1e-5) ** 0.5) < 1e-9 and abs(out[1][1] - 24.0 ** 0.5 / (24.0 + 1e-5) ** 0.5) < 1e-9
            assert (bn.running_mean, bn.running_var) == before
        '''),
        ("a one-row training batch is rejected (variance is undefined)", '''
            bn = BatchNorm1d(2)
            try:
                bn.forward([[1.0, 2.0]])
            except ValueError:
                pass
            else:
                raise AssertionError("expected ValueError")
        '''),
        ("inverted dropout keeps the expected value in training and validates p", '''
            import random
            rnd = random.Random(0)
            x = [2.0] * 4000
            y = dropout(x, 0.25, True, rnd)
            assert set(y) == {0.0, 2.0 / 0.75}
            assert abs(sum(y) / len(y) - 2.0) < 0.1
            assert dropout(x[:3], 0.0, True, rnd) == [2.0, 2.0, 2.0]
            for bad in (-0.1, 1.0, 1.5):
                try:
                    dropout([1.0], bad, True, rnd)
                except ValueError:
                    continue
                raise AssertionError("expected ValueError for p=%r" % bad)
        '''),
        ("dropout never consumes randomness in eval and returns a copy", '''
            import random
            rnd = random.Random(5)
            state = rnd.getstate()
            x = [1.0, 2.0]
            y = dropout(x, 0.5, False, rnd)
            assert y == x and y is not x and rnd.getstate() == state
        '''),
        ("Net.eval() switches every layer and train() switches them back", '''
            import random
            net = Net(2, p=0.5)
            net.eval()
            assert net.training is False and net.bn.training is False
            net.train()
            assert net.training is True and net.bn.training is True
            net.eval()
            rnd = random.Random(0)
            out = net.forward(W.make_batch(), rnd)
            assert len(out) == 8 and all(v != 0.0 for row in out for v in row), "dropout still active in eval"
            assert net.forward(W.make_batch(), random.Random(1)) == net.forward(W.make_batch(), random.Random(2))
        '''),
        ("serving the same row twice, with different random seeds and neighbours, gives one answer", '''
            import random
            net = Net(2, p=0.5)
            for i in range(30):
                net.forward(W.make_batch(), random.Random(i))
            net.eval()
            outs = {tuple(net.forward([[3.0, 14.0]] + W.make_batch()[:k], random.Random(k))[0]) for k in range(0, 8)}
            assert len(outs) == 1, outs
        '''),
    ],
    hints=[
        (0, "Run it. The row scored alone differs from the same row inside a batch, and eval() changes nothing. Two layers ignore the mode: BatchNorm1d always uses the current batch and dropout is always active."),
        (10, "Both layers have two behaviours. Training: batch statistics, random masks, running statistics updated. Eval: running statistics only, no randomness, no state change. The mode must reach every layer, not only the model object."),
        (25, "BatchNorm1d.forward: if self.training compute mean and biased var over the batch, update running_mean/running_var with the momentum rule (unbiased: var * n / (n - 1)) and raise ValueError for n < 2; else use self.running_mean and self.running_var."),
        (40, "dropout: validate `0 <= p < 1` first, return list(x) when `not training or p == 0`, otherwise zero an element when rng.random() < p and divide survivors by (1 - p) so the expected value is unchanged."),
        (60, "Net.train(mode) must set self.training AND self.bn.training; Net.forward passes self.training (not a hard-coded True) to dropout. That propagation is the classic bug behind model.eval() 'not working'."),
    ],
    explanation=("model.eval() exists because two common layers behave differently at training and serving time. BatchNorm normalises with batch "
                 "statistics while training and with running estimates while serving; if the layer stays in training mode a request's answer depends "
                 "on its batch neighbours and the running statistics keep drifting. Dropout must be the identity at serving time, and training-time "
                 "dropout is scaled by 1/(1-p) so the expected activation is unchanged. The mode has to be propagated to every sub-module."),
    learn=["What BatchNorm does differently in train and eval", "Momentum updates and unbiased running variance",
           "Inverted dropout and why training scales by 1/(1-p)", "Propagating train()/eval() to child layers"],
    limits=["Layers operate on Python lists of floats; no learnable scale and shift, no autograd.",
            "The momentum/unbiased-variance conventions follow PyTorch's BatchNorm1d."],
))

# ─────────────────────────────────────────────────────────────────────────────────────────────────
# seeds and reproducibility
# ─────────────────────────────────────────────────────────────────────────────────────────────────
_SD_WORLD = _LCG + '''
def make_data():
    g = LCG(3)
    out = []
    for _ in range(40):
        x = round(g.rand() * 4 - 2, 4)
        out.append((x, round(2 * x + 1 + (g.rand() - 0.5) * 0.4, 4)))
    return out


def train(rngs, data, steps=30, lr=0.1):
    """SGD on y = w*x + b. Randomness comes ONLY from the generators in `rngs` (init, shuffle, dropout)."""
    w = rngs["init"].uniform(-1, 1)
    b = rngs["init"].uniform(-1, 1)
    for _ in range(steps):
        order = list(range(len(data)))
        rngs["shuffle"].shuffle(order)
        for i in order[:8]:
            if rngs["dropout"].random() < 0.1:
                continue
            x, y = data[i]
            err = w * x + b - y
            w -= lr * err * x
            b -= lr * err
    return {"w": w, "b": b}
'''

_SD_STARTER = '''"""Two runs with the "same seed" give different weights, and re-running a notebook cell changes the result of the cell above it.

Edit the functions in this section. Run trains twice and prints both results.
"""
import hashlib
import random

STREAMS = ("init", "shuffle", "dropout", "augment")


def derive_seed(base_seed, name):
    """A stable 32-bit seed for stream `name`: int.from_bytes(blake2b(f"{base_seed}:{name}".encode(), digest_size=4).digest(), "big").
    It must not depend on the process (Python's hash() of a str is randomised per process)."""
    return hash((base_seed, name)) & 0xFFFFFFFF


def make_rngs(base_seed):
    """One INDEPENDENT random.Random per name in STREAMS, each seeded with derive_seed(base_seed, name).
    Consuming one stream must never change another, and nothing may touch the global random module."""
    random.seed(base_seed)
    return {name: random for name in STREAMS}


def run_experiment(base_seed, data):
    """Train with make_rngs(base_seed) and return {"w": ..., "b": ...}. Must be reproducible and must not read or change
    the global random state."""
    return train(make_rngs(base_seed), data)
'''

_SD_REF = '''"""Two runs with the "same seed" give different weights, and re-running a notebook cell changes the result of the cell above it.

Edit the functions in this section. Run trains twice and prints both results.
"""
import hashlib
import random

STREAMS = ("init", "shuffle", "dropout", "augment")


def derive_seed(base_seed, name):
    digest = hashlib.blake2b(f"{base_seed}:{name}".encode(), digest_size=4).digest()
    return int.from_bytes(digest, "big")


def make_rngs(base_seed):
    return {name: random.Random(derive_seed(base_seed, name)) for name in STREAMS}


def run_experiment(base_seed, data):
    return train(make_rngs(base_seed), data)
'''

_SD_DEMO = '''
data = make_data()
a = run_experiment(7, data)
random.random()
b = run_experiment(7, data)
print("run 1:", {k: round(v, 6) for k, v in a.items()})
print("run 2:", {k: round(v, 6) for k, v in b.items()})
print("identical:", a == b)
print("derive_seed(7, 'init') =", derive_seed(7, "init"))
'''

add(dict(
    slug="ml-seeds-reproducible", title="Reproducibility: per-stream seeds that survive process restarts and neighbouring code", category="Fix",
    difficulty="medium", minutes=25, xp=150,
    summary="Replace the global random state and process-dependent hash() with named, independent random streams seeded from a stable digest, so an experiment is reproducible alone and next to other code.",
    symptom="The same seed gives different weights on every run and in every worker; adding a data-augmentation line shifts the weights of an unrelated experiment.",
    instructions=(
        "Fix in solution.py:\n"
        "  derive_seed(base_seed, name): blake2b(f'{base_seed}:{name}', digest_size=4) as a big-endian int (stable across processes).\n"
        "  make_rngs(base_seed): one independent random.Random per name in STREAMS, never the global module.\n"
        "  run_experiment(base_seed, data): reproducible and isolated from the global random state.\n"
        "The training loop (train, in the lab world) only uses the generators it is given."),
    learner_starter=_SD_STARTER, learner_ref=_SD_REF, world=_SD_WORLD, demo=_SD_DEMO,
    visible=[
        ("derive_seed follows the documented digest", '''
            import hashlib
            want = int.from_bytes(hashlib.blake2b(b"7:init", digest_size=4).digest(), "big")
            assert derive_seed(7, "init") == want, (derive_seed(7, "init"), want)
        '''),
        ("two runs with the same seed give identical weights, even with global random use in between", '''
            import random
            a = run_experiment(7, W.make_data())
            random.seed(99); random.random()
            b = run_experiment(7, W.make_data())
            assert a == b, (a, b)
        '''),
    ],
    hidden=[
        ("different names and different base seeds give different seeds", '''
            seeds = {derive_seed(b, n) for b in (1, 2, 3) for n in STREAMS}
            assert len(seeds) == 12
            assert all(0 <= s < 2 ** 32 for s in seeds)
            assert derive_seed(1, "init") == derive_seed(1, "init")
        '''),
        ("make_rngs returns one independent random.Random per stream", '''
            import random
            r = make_rngs(7)
            assert set(r) == set(STREAMS)
            assert all(isinstance(v, random.Random) for v in r.values())
            assert len({id(v) for v in r.values()}) == len(STREAMS)
            assert r["init"].random() == random.Random(derive_seed(7, "init")).random()
        '''),
        ("consuming one stream does not shift another (adding code elsewhere must not change an experiment)", '''
            a = make_rngs(11)
            b = make_rngs(11)
            for _ in range(1000):
                a["shuffle"].random()
                a["augment"].random()
            assert a["init"].random() == b["init"].random()
            assert a["dropout"].random() == b["dropout"].random()
        '''),
        ("the experiment neither reads nor writes the global random state", '''
            import random
            random.seed(5)
            expected = random.random()
            random.seed(5)
            run_experiment(7, W.make_data())
            assert random.random() == expected, "run_experiment consumed or reseeded the global generator"
            random.seed(1); x = run_experiment(3, W.make_data())
            random.seed(2); y = run_experiment(3, W.make_data())
            assert x == y
        '''),
        ("different base seeds really differ", '''
            data = W.make_data()
            results = {round(run_experiment(s, data)["w"], 9) for s in range(1, 6)}
            assert len(results) == 5, results
        '''),
        ("run_experiment equals training with the named streams, and a derived stream order is stable", '''
            data = W.make_data()
            assert run_experiment(21, data) == W.train(make_rngs(21), data)
            assert run_experiment(21, data) == run_experiment(21, list(data))
        '''),
        ("make_rngs called twice gives the same first draws, and the generators are fresh each call", '''
            a, b = make_rngs(4), make_rngs(4)
            assert [a["init"].random() for _ in range(3)] == [b["init"].random() for _ in range(3)]
            c = make_rngs(4)
            assert c["init"].random() == make_rngs(4)["init"].random()
        '''),
    ],
    hints=[
        (0, "Run it. The two 'identical' runs differ because make_rngs seeds and shares the global random module and derive_seed uses hash(), which Python randomises for strings in every process."),
        (10, "Reproducibility has three rules: seeds must be stable across processes, every consumer of randomness gets its own generator so unrelated code cannot shift it, and nothing may touch the global random state."),
        (25, "derive_seed: hashlib.blake2b(f\"{base_seed}:{name}\".encode(), digest_size=4).digest() converted with int.from_bytes(digest, \"big\"). blake2b is deterministic everywhere, unlike hash()."),
        (40, "make_rngs: {name: random.Random(derive_seed(base_seed, name)) for name in STREAMS}. Separate Random objects mean drawing from 'shuffle' cannot change the next value of 'init'."),
        (60, "run_experiment just calls train(make_rngs(base_seed), data) once the generators are isolated; delete the random.seed(base_seed) line, which reseeds the global generator for every caller in the process."),
    ],
    explanation=("Seed everything is not a plan. hash() of strings changes with PYTHONHASHSEED, the global random module is shared by every library "
                 "in the process, and a single shared stream couples unrelated code: one extra draw in an augmentation changes the weight "
                 "initialisation. The robust pattern is a stable digest per named stream, one generator per consumer and no global state."),
    learn=["Why hash() is not a stable seed", "Independent named random streams", "Keeping experiments isolated from global RNG state",
           "Testing reproducibility, not just hoping for it"],
    limits=["A single-process stub: real GPU training also needs deterministic kernels and fixed data-loader worker seeds.",
            "numpy/torch generators follow the same pattern (Generator per stream) but are not available in this sandbox."],
))
