from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gold_pet.config import cache_dir, load_config  # noqa: E402
from gold_pet.data_source import data_source_from_config  # noqa: E402
from gold_pet.neural import FEATURE_NAMES, build_feature_table  # noqa: E402

MODEL_PATH = ROOT / "models" / "neural_daily.json"


def set_seed(seed: int) -> None:
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


class MLP(nn.Module):
    def __init__(self, input_dim: int, hidden: int = 32) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(input_dim, hidden),
            nn.ReLU(),
            nn.Dropout(0.15),
            nn.Linear(hidden, hidden // 2),
            nn.ReLU(),
            nn.Dropout(0.10),
            nn.Linear(hidden // 2, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


def make_tensors(
    dates: list[date],
    rows: np.ndarray,
    targets: np.ndarray,
    start: date | None,
    end: date | None,
) -> tuple[torch.Tensor, torch.Tensor, np.ndarray, np.ndarray]:
    mask = np.asarray(
        [
            (start is None or day >= start) and (end is None or day <= end)
            for day in dates
        ],
        dtype=bool,
    )
    selected_rows = rows[mask]
    selected_targets = targets[mask]
    return (
        torch.from_numpy(selected_rows.astype(np.float32)),
        torch.from_numpy(selected_targets.astype(np.float32)),
        selected_rows,
        selected_targets,
    )


def train_model(
    x_train: torch.Tensor,
    y_train: torch.Tensor,
    x_val: torch.Tensor,
    y_val: torch.Tensor,
    *,
    epochs: int = 500,
    seed: int = 7,
    device: torch.device,
    hidden: int = 32,
) -> tuple[MLP, int]:
    set_seed(seed)
    model = MLP(x_train.shape[1], hidden=hidden).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002, weight_decay=1e-4)
    loss_fn = nn.MSELoss()
    x_train = x_train.to(device)
    y_train = y_train.to(device)
    x_val = x_val.to(device)
    y_val = y_val.to(device)
    best_state: dict[str, torch.Tensor] | None = None
    best_loss = float("inf")
    best_epoch = 0
    patience = 60
    stale = 0
    for epoch in range(1, epochs + 1):
        model.train()
        optimizer.zero_grad()
        loss = loss_fn(model(x_train), y_train)
        loss.backward()
        optimizer.step()
        model.eval()
        with torch.no_grad():
            val_loss = float(loss_fn(model(x_val), y_val).item())
        if val_loss < best_loss - 1e-6:
            best_loss = val_loss
            best_epoch = epoch
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
            if stale >= patience:
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    return model, best_epoch


def fit_fixed_epochs(
    x: torch.Tensor,
    y: torch.Tensor,
    *,
    epochs: int,
    seed: int,
    device: torch.device,
    hidden: int,
) -> MLP:
    set_seed(seed)
    model = MLP(x.shape[1], hidden=hidden).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002, weight_decay=1e-4)
    loss_fn = nn.MSELoss()
    x = x.to(device)
    y = y.to(device)
    for _ in range(max(1, epochs)):
        model.train()
        optimizer.zero_grad()
        loss = loss_fn(model(x), y)
        loss.backward()
        optimizer.step()
    return model


def predict(model: MLP, rows: np.ndarray, device: torch.device) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        tensor = torch.from_numpy(rows.astype(np.float32)).to(device)
        return model(tensor).cpu().numpy()


def metrics(pred: np.ndarray, actual: np.ndarray) -> dict[str, float]:
    if len(actual) == 0:
        return {"n": 0.0}
    errors = pred - actual
    return {
        "n": float(len(actual)),
        "mae_pct": float(np.mean(np.abs(errors))),
        "rmse_pct": float(np.sqrt(np.mean(errors**2))),
        "corr": correlation(pred, actual),
        "hit_direction": float(np.mean(np.sign(pred) == np.sign(actual))),
        "mean_pred_pct": float(np.mean(pred)),
        "mean_actual_pct": float(np.mean(actual)),
        "corr_placeholder": corr,
    }


def correlation(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 3 or np.std(a) < 1e-12 or np.std(b) < 1e-12:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def trade_stats(pred: np.ndarray, actual: np.ndarray, threshold: float) -> dict[str, float]:
    chosen = pred >= threshold
    count = int(chosen.sum())
    if count == 0:
        return {"trades": 0.0, "sum_net_pct": 0.0, "avg_net_pct": 0.0}
    net = actual[chosen] - 0.4
    return {
        "trades": float(count),
        "sum_net_pct": float(net.sum()),
        "avg_net_pct": float(net.mean()),
    }


def export_layers(model: MLP, mean: np.ndarray, std: np.ndarray) -> list[dict]:
    layers: list[dict] = []
    linear_index = 0
    for module in model.net:
        if isinstance(module, nn.Linear):
            weight = module.weight.detach().cpu().numpy().T
            bias = module.bias.detach().cpu().numpy()
            activation = "linear"
            if linear_index == 0:
                activation = "relu"
            elif linear_index == 1:
                activation = "relu"
            layers.append(
                {
                    "W": weight.tolist(),
                    "b": bias.tolist(),
                    "activation": activation,
                }
            )
            linear_index += 1
    return layers


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--train-end", default="2026-12-13")
    parser.add_argument("--val-start", default="2026-11-01")
    parser.add_argument("--val-end", default="2026-12-13")
    parser.add_argument("--test-start", default="2026-12-14")
    parser.add_argument("--test-end", default="2026-12-21")
    parser.add_argument("--epochs", type=int, default=500)
    parser.add_argument("--hidden", type=int, default=32)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    ds = data_source_from_config(cfg, cache_dir())
    daily = ds.load_daily_cache()[0]
    dates, rows, targets = build_feature_table(daily)
    train_end = date.fromisoformat(args.train_end)
    val_start = date.fromisoformat(args.val_start)
    val_end = date.fromisoformat(args.val_end)
    test_start = date.fromisoformat(args.test_start)
    test_end = date.fromisoformat(args.test_end)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    # 先留出验证区间选轮数，再用全部训练区间重训。
    train_mask = [day < val_start and day <= train_end for day in dates]
    train_rows = rows[np.asarray(train_mask)]
    train_y = targets[np.asarray(train_mask)]
    mean = np.asarray(train_rows.mean(axis=0), dtype=float)
    std = np.asarray(train_rows.std(axis=0), dtype=float)
    std = np.where(std < 1e-8, 1.0, std)
    train_norm = (train_rows - mean) / std
    val_mask = [val_start <= day <= val_end for day in dates]
    val_rows = rows[np.asarray(val_mask)]
    val_y = targets[np.asarray(val_mask)]
    val_norm = (val_rows - mean) / std

    model, best_epoch = train_model(
        torch.from_numpy(train_norm.astype(np.float32)),
        torch.from_numpy(train_y.astype(np.float32)),
        torch.from_numpy(val_norm.astype(np.float32)),
        torch.from_numpy(val_y.astype(np.float32)),
        epochs=args.epochs,
        seed=args.seed,
        device=device,
        hidden=args.hidden,
    )
    val_pred = predict(model, val_norm, device)
    print("device", device, "best_epoch", best_epoch)
    print("val", metrics(val_pred, val_y))

    # 最终模型：用截至 train_end 的全部数据重训，验证集取最后一段时间做早停。
    fit_mask = [day <= train_end for day in dates]
    fit_rows = rows[np.asarray(fit_mask)]
    fit_y = targets[np.asarray(fit_mask)]
    final_mean = np.asarray(fit_rows.mean(axis=0), dtype=float)
    final_std = np.asarray(fit_rows.std(axis=0), dtype=float)
    final_std = np.where(final_std < 1e-8, 1.0, final_std)
    fit_norm = (fit_rows - final_mean) / final_std
    test_mask = [test_start <= day <= test_end for day in dates]
    test_rows = rows[np.asarray(test_mask)]
    test_y = targets[np.asarray(test_mask)]
    test_norm = (test_rows - final_mean) / final_std
    final_model = fit_fixed_epochs(
        torch.from_numpy(fit_norm.astype(np.float32)),
        torch.from_numpy(fit_y.astype(np.float32)),
        epochs=best_epoch,
        seed=args.seed,
        device=device,
        hidden=args.hidden,
    )
    test_pred = predict(final_model, test_norm, device)
    print("final_epoch", best_epoch)
    print("test", metrics(test_pred, test_y))
    for threshold in (0.4, 0.5, 0.6, 0.7, 0.8):
        print("threshold", threshold, trade_stats(test_pred, test_y, threshold))
    for day, pred_value, actual in zip(
        [day for day, mask in zip(dates, test_mask) if mask], test_pred, test_y
    ):
        print(day, f"pred={pred_value:.3f} actual={actual:.3f}")

    if args.save:
        layers = export_layers(final_model, final_mean, final_std)
        payload = {
            "version": 1,
            "model_type": "regression",
            "target": "same_day_open_to_close_return_pct",
            "feature_names": list(FEATURE_NAMES),
            "mean": final_mean.tolist(),
            "std": final_std.tolist(),
            "layers": layers,
            "threshold_pct": 0.55,
            "train_end": args.train_end,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "metrics": {
                "validation": metrics(val_pred, val_y),
                "test": metrics(test_pred, test_y),
            },
            "test_days": [str(day) for day in dates if test_start <= day <= test_end],
        }
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        MODEL_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("saved", MODEL_PATH)


if __name__ == "__main__":
    main()
