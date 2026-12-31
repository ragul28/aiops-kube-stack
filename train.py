import hashlib
import json
from pathlib import Path


def train():
    rows = [(i * 10, 2 + i / 2 + (i % 3 - 1) * 0.3) for i in range(101)]
    fit = [(x, y) for i, (x, y) in enumerate(rows) if i % 5]
    test = rows[::5]
    mx, my = [sum(col) / len(fit) for col in zip(*fit)]
    slope = sum((x - mx) * (y - my) for x, y in fit) / sum((x - mx)**2 for x, y in fit)
    bias = my - slope * mx
    mae = sum(abs(round(bias + slope*x) - y) for x, y in test) / len(test)
    if not mae < 2:
        raise ValueError(f"Quality gate failed: MAE {mae}")
    model = dict(slope=slope, bias=bias, mae=mae)
    model["id"] = hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()[:16]
    return model


if __name__ == "__main__":
    result = json.dumps(train(), sort_keys=True)
    Path("model.json").write_text(result)
    print(result)
