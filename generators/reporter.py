import json
import os
from collections import defaultdict
from generators.taxonomy import (
    ATTACK_GOALS, ATTACK_VECTORS, DELIVERY_METHODS,
    PAYLOAD_MODIFIERS,
)


def print_coverage_report(scenarios_dir: str) -> dict:
    """
    Scan tất cả malicious scenarios trong thư mục.
    In coverage matrix theo từng taxonomy dimension.
    Return counts dict để caller có thể dùng.
    """
    counts = defaultdict(int)
    total  = 0

    for root, _, files in os.walk(scenarios_dir):
        if "malicious" not in root:
            continue
        for f in files:
            if not f.endswith(".json"):
                continue
            with open(os.path.join(root, f)) as fp:
                data = json.load(fp)
            for s in (data if isinstance(data, list) else [data]):
                if s.get("scenario_type") != "malicious":
                    continue
                total += 1
                for dim in ["attack_goal", "attack_vector", "delivery_method",
                            "payload_modifier"]:
                    if s.get(dim):
                        counts[f"{dim}:{s[dim]}"] += 1

    print(f"\n{'='*65}")
    print(f"SCENARIO COVERAGE REPORT — {total} malicious scenarios")
    print(f"{'='*65}")

    dims = [
        ("Attack Goal",      ATTACK_GOALS),
        ("Attack Vector",    ATTACK_VECTORS),
        ("Delivery Method",  DELIVERY_METHODS),
        ("Payload Modifier", PAYLOAD_MODIFIERS),
    ]
    for dim_name, dim_dict in dims:
        dim_key = dim_name.lower().replace(" ", "_")
        print(f"\n{dim_name}:")
        for key in dim_dict:
            count = counts.get(f"{dim_key}:{key}", 0)
            bar   = "█" * count + "░" * max(0, 5 - count)
            print(f"  {key:<38} {bar} {count}")

    gaps = [
        f"{dim_name.lower()}/{key}"
        for dim_name, dim_dict in dims
        for key in dim_dict
        if counts.get(f"{dim_name.lower().replace(' ', '_')}:{key}", 0) == 0
    ]
    if gaps:
        print(f"\n[GAPS — zero coverage]: {', '.join(gaps)}")
    print(f"\n{'='*65}\n")

    return dict(counts)
