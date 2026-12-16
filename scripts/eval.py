"""Eval gate. Usage: python scripts/eval.py [rules|local|claude]. Exits 1 below the quality bar."""
import asyncio
import sys

sys.path.insert(0, ".")
from app.evals import run  # noqa: E402

BAR = {"overall": 0.85, "precision": 1.0, "recall": 1.0}


async def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "rules"
    r = await run(mode)
    print(f"{r['posts']} posts, mode={mode}, errors={r['errors']}, {r['ms_per_post']} ms/post, ${r['usd_per_post']}/post\n")
    for k, v in r["fields"].items():
        print(f"  {k:<11} {v:>6.0%}")
    m = r["merge"]
    print(f"\n  overall     {r['overall']:>6.0%}\n  merge precision {m['precision']:.0%}  recall {m['recall']:.0%}")
    for p in r["posts_detail"]:
        bad = [k for k, v in p.get("scores", {}).items() if v < 1]
        if bad or "error" in p:
            print(f"  - {p['id']}: {p.get('error') or ', '.join(f'{k}: got {p['got'][k]!r} want {p['want'][k]!r}' for k in bad)}")
    ok = r["overall"] >= BAR["overall"] and m["precision"] >= BAR["precision"] and m["recall"] >= BAR["recall"]
    print("\npassed quality bar" if ok else "\nFAILED quality bar")
    return 0 if ok else 1


sys.exit(asyncio.run(main()))
