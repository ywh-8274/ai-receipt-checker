# 과제6 보고서용 실행 화면 그림 생성
#   fig5: 같은 주문확인서(E20)를 v1, v2로 실행한 실제 출력 (report/run_E20_v1.txt, run_E20_v2.txt)
#   fig6: 90도 돌아간 E12 원본 vs v2가 방향을 바로잡아 읽은 박스 이미지 (report/fig4_E12_after_rotation.png)
# 실행: python tools/make_capture_figs.py
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
FONT = "C:/Windows/Fonts/malgun.ttf"
FONT_B = "C:/Windows/Fonts/malgunbd.ttf"
BG, FG, DIM, GREEN, RED = (30, 30, 30), (225, 225, 225), (140, 140, 140), (110, 210, 120), (240, 110, 100)


def font(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def terminal(title, cmd, lines, verdict_color, width=900):
    f, fb = font(19), font(19, True)
    lh = 28
    h = 70 + lh * (len(lines) + 2) + 20
    im = Image.new("RGB", (width, h), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, width, 40], fill=(55, 55, 55))
    d.text((16, 8), title, font=font(18, True), fill=FG)
    y = 56
    d.text((16, y), "> " + cmd, font=fb, fill=(120, 180, 255))
    y += lh + 6
    for ln in lines:
        color = FG
        if ln.startswith("▶"):
            color = verdict_color
        elif ln.startswith(("=", "신뢰도", "모델")):
            color = DIM
        d.text((16, y), ln, font=fb if ln.startswith("▶") else f, fill=color)
        y += lh
    return im


def fig5():
    blocks = []
    for v, cmd in [("v1", "python v1/main_v1.py data_eval/E20_kiosk_order.png 18000"),
                   ("v2", "python main.py data_eval/E20_kiosk_order.png 18000")]:
        lines = open(f"report/run_E20_{v}.txt", encoding="utf-8").read().rstrip("\n").split("\n")
        title = "v1 (과제5) — 오답: 주문확인서를 정상으로 통과" if v == "v1" else "v2 (개선) — 정답: 추가 증빙 필요"
        blocks.append(terminal(title, cmd, lines, RED if v == "v1" else GREEN))
    src = Image.open("data_eval/E20_kiosk_order.png").convert("RGB")
    th = blocks[0].height + blocks[1].height + 20
    src = src.resize((420, int(src.height * 420 / src.width)))
    W = src.width + 30 + blocks[0].width
    canvas = Image.new("RGB", (W + 40, th + 80), "white")
    d = ImageDraw.Draw(canvas)
    d.text((20, 14), "입력: E20 키오스크 주문확인서 (정답: 추가 증빙 필요)", font=font(22, True), fill=(20, 20, 20))
    canvas.paste(src, (20, 60 + max(0, (th - src.height) // 2)))
    canvas.paste(blocks[0], (20 + src.width + 30, 60))
    canvas.paste(blocks[1], (20 + src.width + 30, 60 + blocks[0].height + 20))
    canvas.save("report/fig5_run_E20_v1_v2.png")


def fig6():
    a = Image.open("data_eval/E12_slip_rot90.png").convert("RGB")
    b = Image.open("report/fig4_E12_after_rotation.png").convert("RGB")
    a = a.resize((1000, int(a.height * 1000 / a.width)))
    b = b.resize((int(b.width * 1000 / b.height), 1000))
    W, H = 40 + a.width + 60 + b.width + 40, 1000 + 120
    c = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(c)
    d.text((40, 20), "① 입력: 90도 돌아간 매출전표 (E12)", font=font(24, True), fill=(20, 20, 20))
    d.text((40, 58), "v1: 글자를 거의 못 읽음(평균 신뢰도 0.60) → 추가 증빙 필요 (오답)", font=font(20), fill=(200, 50, 40))
    c.paste(a, (40, 100 + (1000 - a.height) // 2))
    x = 40 + a.width + 60
    d.text((x - 40, 20), "② v2: 270도로 보정 후 판독", font=font(24, True), fill=(20, 20, 20))
    d.text((x - 40, 58), "→ 정상 (정답)", font=font(20), fill=(30, 140, 60))
    c.paste(b, (x, 100))
    d.line([(40 + a.width + 15, 560), (x - 15, 560)], fill=(80, 80, 80), width=5)
    d.polygon([(x - 15, 548), (x - 15, 572), (x - 2, 560)], fill=(80, 80, 80))
    c.save("report/fig6_E12_before_after.png")


fig5()
fig6()
print("저장: report/fig5_run_E20_v1_v2.png, report/fig6_E12_before_after.png")
