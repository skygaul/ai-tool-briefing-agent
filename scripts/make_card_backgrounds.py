"""카드뉴스 배경용 추상 SVG를 만든다(표준 라이브러리만 사용, 시드를 고정해 항상 같은 결과).

AI로 만든 그림이 아니라 코드로 그린 도형이다. 저작권 문제가 없고 외부 호출도 없다.
세트 3종(net=연결망, wave=물결, block=마름모 블록) × 변형 2장(a, b). 1080×1350, 글자는 넣지 않는다.
카드 쪽에서 글자가 올라가는 면을 테마 색으로 덮으므로, 그림은 중간 톤으로 만들고 디테일은 위쪽에 모은다.
실행: python scripts/make_card_backgrounds.py
"""
from __future__ import annotations

import math
import random
from pathlib import Path

W, H = 1080, 1350
OUT = Path(__file__).resolve().parent.parent / "assets" / "card-backgrounds"


def svg(body: str, base: str, glow: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
            f'<defs><radialGradient id="g" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="{glow}" stop-opacity=".55"/>'
            f'<stop offset="1" stop-color="{glow}" stop-opacity="0"/></radialGradient></defs>'
            f'<rect width="{W}" height="{H}" fill="{base}"/>{body}</svg>')


def net(seed: int, base: str, glow: str, ink: str) -> str:
    r = random.Random(seed)
    pts = [(r.randint(60, W - 60), r.randint(40, 760)) for _ in range(26)]
    parts = [f'<circle cx="{r.randint(200, 900)}" cy="{r.randint(80, 420)}" r="{r.randint(260, 380)}" fill="url(#g)"/>' for _ in range(2)]
    for i, (x, y) in enumerate(pts):
        near = sorted(pts, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[1:3]
        for nx, ny in near:
            parts.append(f'<line x1="{x}" y1="{y}" x2="{nx}" y2="{ny}" stroke="{ink}" stroke-opacity=".34" stroke-width="3"/>')
    for x, y in pts:
        rad = r.choice([6, 8, 10, 14])
        parts.append(f'<circle cx="{x}" cy="{y}" r="{rad}" fill="{ink}" fill-opacity=".62"/>')
    return svg("".join(parts), base, glow)


def wave(seed: int, base: str, glow: str, ink: str) -> str:
    r = random.Random(seed)
    parts = [f'<circle cx="{r.randint(700, 1000)}" cy="{r.randint(60, 300)}" r="{r.randint(300, 420)}" fill="url(#g)"/>']
    for k in range(9):
        y0 = 90 + k * 84 + r.randint(-14, 14)
        amp, ph, fr = r.randint(30, 80), r.random() * 6.28, r.uniform(1.1, 2.1)
        pts = [(x, y0 + amp * math.sin(ph + fr * x / W * 6.28)) for x in range(0, W + 40, 40)]
        d = "M0 %d " % H + " ".join(f"L{x} {y:.0f}" for x, y in pts) + f" L{W} {H} Z"
        parts.append(f'<path d="{d}" fill="{ink}" fill-opacity="{0.05 + k * 0.012:.3f}"/>')
    return svg("".join(parts), base, glow)


def block(seed: int, base: str, glow: str, ink: str) -> str:
    r = random.Random(seed)
    parts = [f'<circle cx="{r.randint(100, 500)}" cy="{r.randint(80, 360)}" r="{r.randint(260, 380)}" fill="url(#g)"/>']
    size = 120
    for gy in range(0, 7):
        for gx in range(-1, 9):
            cx, cy = gx * size + (size // 2 if gy % 2 else 0), gy * size * 0.62 + 60
            if r.random() < 0.42 + 0.06 * (6 - gy) / 6:
                op = r.choice([.08, .14, .22, .3])
                parts.append(f'<rect x="{cx - 38:.0f}" y="{cy - 38:.0f}" width="76" height="76" rx="12" '
                             f'transform="rotate(45 {cx:.0f} {cy:.0f})" fill="{ink}" fill-opacity="{op}"/>')
    return svg("".join(parts), base, glow)


SETS = {
    "net": (net, [("#2F4660", "#6C95BF", "#DCE8F5"), ("#35506B", "#7FA6CC", "#E6EFF8")]),
    "wave": (wave, [("#6B5A3E", "#E3BE6E", "#F6E7C2"), ("#7A6544", "#EBC980", "#FAF0D4")]),
    "block": (block, [("#2D5651", "#6BC1B3", "#D6F0EB"), ("#34625C", "#7BCDBF", "#E1F5F1")]),
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (fn, variants) in SETS.items():
        for i, (base, glow, ink) in enumerate(variants):
            path = OUT / f"{name}-{'ab'[i]}.svg"
            path.write_text(fn(100 + i * 7 + len(name), base, glow, ink), encoding="utf-8")
            print(path.name, path.stat().st_size, "bytes")
