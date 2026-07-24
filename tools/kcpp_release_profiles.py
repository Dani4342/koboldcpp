#!/usr/bin/env python3
"""Create non-destructive UTF-8 KoboldCPP release profiles."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any


MODEL = (
    "C:/Users/Daniel/.lmstudio/models/empero-ai/"
    "Qwythos-9B-Claude-Mythos-5-1M-GGUF/"
    "Qwythos-9B-Claude-Mythos-5-1M-MTP-Q4_K_M.gguf"
)


def build(
    base: dict[str, Any],
    *,
    context: int,
    workers: int,
    use_mtp: bool,
    draft_amount: int | None,
    port: int,
) -> dict[str, Any]:
    profile = copy.deepcopy(base)
    profile.update(
        usecuda=None,
        usevulkan=[0],
        usecpu=False,
        model=[],
        model_param=MODEL,
        nomodel=False,
        host="127.0.0.1",
        launch=False,
        showgui=False,
        skiplauncher=True,
        port=port,
        port_param=port,
        gpulayers=34,
        contextsize=context,
        parallelrequests=workers,
        noshift=True,
        smartcontext=False,
        smartcache=0,
        usemtp=use_mtp,
        usemmap=True,
        noflashattention=False,
        batchsize=512,
        genlimit=16_765,
        defaultgenamt=16_765,
        reqtimeout=2_400,
        debugmode=1,
        admin=False,
        admindir="",
    )
    if draft_amount is None:
        profile.pop("draftamount", None)
    else:
        profile["draftamount"] = draft_amount
    return profile


def write(path: Path, profile: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(profile, indent=2, ensure_ascii=False).encode("utf-8"))
    if path.read_bytes().startswith(b"\xef\xbb\xbf"):
        raise AssertionError(f"{path} contains a BOM")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=5002)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--context", type=int, default=90_112)
    parser.add_argument("--fast-draft", type=int)
    parser.add_argument("--largest-context", type=int)
    args = parser.parse_args()
    base = json.loads(args.base.read_text(encoding="utf-8-sig"))
    specs = {
        "koboldcpp-mtp-off-baseline.kcpps": (False, 0, args.context),
        "koboldcpp-default-mtp.kcpps": (True, None, args.context),
        "koboldcpp-fastest-stable.kcpps": (True, args.fast_draft, args.context),
        "koboldcpp-largest-stable-context.kcpps": (
            True,
            args.fast_draft,
            args.largest_context or args.context,
        ),
    }
    for name, (use_mtp, draft_amount, context) in specs.items():
        write(
            args.output / name,
            build(
                base,
                context=context,
                workers=args.workers,
                use_mtp=use_mtp,
                draft_amount=draft_amount,
                port=args.port,
            ),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
