# 실제 영수증 그림 (보고서용): 법인카드번호·승인번호·대표자 이름·전화번호를 검은 박스로 가린 사본을 만든다.
# 원본(data_real/)은 git·제출 ZIP에서 제외하고, 가린 그림(report/fig7_real_masked.png)만 보고서에 쓴다.
# 가릴 영역은 OCR 박스 좌표(cache/)를 보고 직접 지정했다. 실행: python tools/make_real_fig.py
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
MASKS = {  # 파일: [(x1, y1, x2, y2), ...]  카드번호, 승인번호, 대표자 이름, 전화번호 순
    "data_real/R01_cafe.jpg": [(665, 318, 1015, 392), (835, 522, 1022, 585),
                               (905, 1612, 1060, 1684), (760, 1726, 1060, 1784)],
    "data_real/R02_restaurant.jpg": [(232, 1316, 548, 1378), (236, 1499, 382, 1560),
                                     (148, 180, 262, 228), (552, 205, 660, 256),  # [대표자], 계산원 표시
                                     (382, 174, 588, 224)],
}
TITLES = ["R01 카페 POS 영수증 (36,300원)", "R02 식당 POS 영수증 (83,600원)"]


def main():
    if not all(os.path.exists(p) for p in MASKS):
        print("data_real/ 원본이 없어 건너뜀")
        return
    ims = []
    for path, boxes in MASKS.items():
        im = Image.open(path).convert("RGB")
        d = ImageDraw.Draw(im)
        for b in boxes:
            d.rectangle(b, fill="black")
        ims.append(im.resize((int(im.width * 1400 / im.height), 1400)))
    f = ImageFont.truetype("C:/Windows/Fonts/malgunbd.ttf", 26)
    W = sum(i.width for i in ims) + 40 * (len(ims) + 1)
    c = Image.new("RGB", (W, 1400 + 70), "white")
    d = ImageDraw.Draw(c)
    x = 40
    for im, t in zip(ims, TITLES):
        d.text((x, 16), t, font=f, fill=(20, 20, 20))
        c.paste(im, (x, 60))
        x += im.width + 40
    c.save("report/fig7_real_masked.png")
    print("저장: report/fig7_real_masked.png")


main()
