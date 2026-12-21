# -*- coding: utf-8 -*-
"""读取训练 loss 日志并绘制损失曲线（供报告/README 使用）。

用法：
  python training/plot_loss.py
输出：
  training/outputs/loss_curve.png
  docs/images/finetune_loss_1.5b.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    log_path = ROOT / "training" / "outputs" / "loss_log.jsonl"
    if not log_path.exists():
        print(f"缺少 loss 日志: {log_path}")
        return 1
    rows = [json.loads(l) for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    steps = [r["step"] for r in rows]
    loss = [r["loss"] for r in rows]
    lr = [r.get("lr", 0) for r in rows]
    # 从 train_config.json 读取实际超参（epochs / lr / 样本数），标题动态生成
    epochs, n_samples, base_lr = None, None, None
    train_cfg = ROOT / "training" / "outputs" / "adapter_1.5b" / "train_config.json"
    if train_cfg.exists():
        try:
            tc = json.loads(train_cfg.read_text(encoding="utf-8"))
            epochs, n_samples, base_lr = tc.get("epochs"), tc.get("n_samples"), tc.get("lr")
        except Exception:
            pass
    cfg_txt = ""
    if epochs and n_samples:
        cfg_txt = f"{n_samples} course samples, {epochs} epochs"
        if base_lr:
            cfg_txt += f", lr={base_lr:g}"
    else:
        cfg_txt = f"{len(rows)} optimizer steps"
    # 滑动平均（窗口 3）
    smooth = []
    for i in range(len(loss)):
        lo = max(0, i - 2)
        smooth.append(sum(loss[lo:i + 1]) / (i - lo + 1))

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax1 = plt.subplots(figsize=(9, 4.6), dpi=150)
    ax1.plot(steps, loss, color="#9AA7B8", lw=1.2, marker="o", ms=3, label="step loss")
    ax1.plot(steps, smooth, color="#2563EB", lw=2.2, label="moving avg (3)")
    ax1.set_xlabel("optimizer step")
    ax1.set_ylabel("training loss (assistant tokens, cross-entropy)")
    ax1.grid(alpha=0.3, linestyle="--")
    ax2 = ax1.twinx()
    ax2.plot(steps, lr, color="#F59E0B", lw=1.4, linestyle="--", label="learning rate")
    ax2.set_ylabel("learning rate", color="#B45309")
    ax2.tick_params(axis="y", colors="#B45309")
    ax2.set_ylim(0, max(lr) * 1.15 if max(lr) > 0 else 1)
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper right", fontsize=8)
    ax1.set_title(
        f"QLoRA fine-tune (Qwen2.5-Coder-1.5B-Instruct, {cfg_txt})\n"
        f"final loss {loss[-1]:.4f} @ step {steps[-1]}")
    fig.tight_layout()
    out1 = ROOT / "training" / "outputs" / "loss_curve.png"
    fig.savefig(out1)
    out2 = ROOT / "docs" / "images" / "finetune_loss_1.5b.png"
    out2.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out2)
    print(f"loss curve: {out1}\ncopy: {out2} | points={len(rows)} first={loss[0]:.4f} final={loss[-1]:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
