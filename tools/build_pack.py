#!/usr/bin/env python3
"""54 層拆件 → LangCore Live2D Studio 角色包（rig.json schema 2 ＋ 裁切好的 PNG）。

用法：
  python tools/build_pack.py --layers <layers 資料夾> --master <半身母圖.png> --out pack/teacher04

輸入是 3504x4672 的整張透明圖層；輸出放在 pack/（已列入 .gitignore，角色圖不進 repo）。
座標一律先用原圖像素，寫 rig.json 時再除以 S 換成引擎畫布（876x1168）。
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

W, H, S = 3504, 4672, 4
CHAR = "teacher04"
FACE_BOX = (1364, 470, 780, 990)


# ---------- 影像工具 ----------
def read_rgba(path):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None or im.ndim != 3 or im.shape[2] != 4 or im.shape[:2] != (H, W):
        raise SystemExit(f"{path}：需要 {W}x{H} 的 RGBA PNG")
    return im


def over(*layers):
    """由下往上疊（非預乘 alpha），只算有像素的範圍。"""
    out = layers[0].copy()
    for top in layers[1:]:
        x, y, w, h = cv2.boundingRect((top[..., 3] > 0).astype(np.uint8))
        if not w:
            continue
        sl = np.s_[y : y + h, x : x + w]
        t, b = top[sl].astype(np.float32), out[sl].astype(np.float32)
        ta, ba = t[..., 3:] / 255, b[..., 3:] / 255
        a = ta + ba * (1 - ta)
        rgb = (t[..., :3] * ta + b[..., :3] * ba * (1 - ta)) / np.maximum(a, 1e-6)
        out[sl] = np.dstack([rgb, a * 255]).round().astype(np.uint8)
    return out


def luma(im):
    return cv2.cvtColor(im[..., :3], cv2.COLOR_BGR2GRAY)


def components(mask, min_area=0, largest=False):
    """保留夠大的連通區塊（或只留最大的一塊）。"""
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if n <= 1:
        return np.zeros(mask.shape, bool)
    area = st[1:, cv2.CC_STAT_AREA]
    keep = [int(area.argmax()) + 1] if largest else [i + 1 for i, a in enumerate(area) if a >= min_area]
    return np.isin(lab, keep)


def keep_blobs(im, min_area=0, largest=False, grow=2):
    """去掉零碎雜點：只留大塊實心區，並保留它周圍 grow px 的柔邊。"""
    core = components(im[..., 3] > 90, min_area, largest)
    near = cv2.dilate(core.astype(np.uint8), disk(grow)) > 0
    out = im.copy()
    out[~near] = 0
    return out


def disk(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def ink_only(im, dark, light):
    """用明度當 alpha：比 dark 暗的保留，比 light 亮的（膚色殘邊）去掉。"""
    out = im.copy()
    k = np.clip((light - luma(im).astype(np.float32)) / (light - dark), 0, 1)
    out[..., 3] = (im[..., 3] * k).astype(np.uint8)
    return out


def split_x(im, y0, y1, x0, x1):
    """把矩形內的像素切出來，回傳（切出的, 剩下的）。"""
    a, b = np.zeros_like(im), im.copy()
    a[y0:y1, x0:x1] = im[y0:y1, x0:x1]
    b[y0:y1, x0:x1] = 0
    return a, b


def smooth_fill(rgb, hole, valid):
    """用周圍皮膚的低頻顏色補洞（多尺度正規化卷積），不會留下線條。"""
    good = (valid & ~hole).astype(np.float32)
    src = rgb.astype(np.float32) * good[..., None]
    out, done = rgb.astype(np.float32), np.zeros(hole.shape, np.float32)
    acc = np.zeros_like(out)
    for sigma in (10, 24, 60):
        w = cv2.GaussianBlur(good, (0, 0), sigma)
        c = cv2.GaussianBlur(src, (0, 0), sigma) / np.maximum(w, 1e-5)[..., None]
        k = np.clip((w - 0.12) / 0.25, 0, 1) * (1 - done)
        if sigma == 60:
            k = 1 - done
        acc += c * k[..., None]
        done += k
    soft = cv2.GaussianBlur(cv2.dilate(hole.astype(np.uint8), disk(3)).astype(np.float32), (0, 0), 2.5)[..., None]
    return np.clip(out * (1 - soft) + acc * soft, 0, 255).astype(np.uint8)


# ---------- 各部位 ----------
def build_face(L, master):
    """臉底：直接用母圖皮膚（保留眼袋、法令紋、痣），把會動的五官、眼鏡和頭髮補掉。"""
    face = L["Face"]
    y0, y1, x0, x1 = 470, 1460, 1380, 2130
    sl = np.s_[y0:y1, x0:x1]
    base, m = face[sl].copy(), master[sl]
    alpha = base[..., 3]
    cover = np.zeros(alpha.shape, np.uint8)
    for name, r in (("HairFront", 5), ("HairSide_L", 5), ("HairSide_R", 5), ("HairAhoge", 5)):
        cover |= cv2.dilate((L[name][sl][..., 3] > 20).astype(np.uint8), disk(r))
    # 頭髮蓋住的地方沿用原本補畫的臉底，其餘換成母圖
    use = (cover == 0) & (m[..., 3] > 250)
    base[..., :3][use] = m[..., :3][use]

    hole = np.zeros(alpha.shape, np.uint8)
    # 眼白、睫毛要連同鏡片裡的範圍一起補，但留下 y>960 的眼袋
    for name, r in (("GlassesFrame", 7), ("Brow_L", 9), ("Brow_R", 9), ("EyeWhite_L", 8), ("EyeWhite_R", 8),
                    ("LipUpper", 8), ("Iris_L", 6), ("Iris_R", 6)):
        hole |= cv2.dilate((L[name][sl][..., 3] > 20).astype(np.uint8), disk(r))
    for name in ("LashUpper_L", "LashUpper_R"):
        hole |= cv2.dilate((clean_lash(L[name])[sl][..., 3] > 20).astype(np.uint8), disk(6))
    # 鼻子整塊（鼻翼線、鼻孔、陰影）、上唇顏色、鼻墊
    hole |= cv2.dilate((L["Nose"][sl][..., 3] > 20).astype(np.uint8), disk(5))
    cv2.rectangle(hole, (1605 - x0, 1200 - y0), (1905 - x0, 1246 - y0), 1, -1)
    for cx in (1698, 1802):
        cv2.ellipse(hole, (cx - x0, 960 - y0), (26, 36), 0, 0, 360, 1, -1)
    # 髮際的黑線
    inner = cv2.erode((alpha > 250).astype(np.uint8), disk(16)) > 0
    ys = np.arange(y0, y1)[:, None]
    dark = (luma(base) < 120) & inner & (ys < 770)
    dark[720 - y0 : 748 - y0, 2008 - x0 : 2044 - x0] = False  # 額角的痣要留著
    hole |= cv2.dilate(dark.astype(np.uint8), disk(5))
    # 臉側殘留的黑髮（偏藍的黑；臉部輪廓線是偏紅的深棕，不會被選到）
    bluish = (luma(base) < 90) & (base[..., 0] >= base[..., 2]) & (alpha > 0)
    hole |= cv2.dilate(bluish.astype(np.uint8), disk(4))
    # 鏡腳穿過臉側的黑塊
    side = (luma(base) < 90) & (alpha > 0) & (ys > 835) & (ys < 945)
    hole |= cv2.dilate(side.astype(np.uint8), disk(5))
    hole = (hole > 0) & (alpha > 0)
    base[..., :3] = smooth_fill(base[..., :3], hole, (alpha > 250) & (luma(base) > 120))
    # 鬢角下緣到耳朵下方：被鏡腳和頭髮打斷的臉緣線補成連續
    rim = (alpha > 0) & (cv2.erode((alpha > 128).astype(np.uint8), disk(5)) == 0) & (ys > 880) & (ys < 1060)
    k = cv2.GaussianBlur(rim.astype(np.float32), (0, 0), 1.0)[..., None]
    base[..., :3] = (base[..., :3] * (1 - k) + np.array([22, 27, 62]) * k).astype(np.uint8)
    out = np.zeros_like(face)
    out[sl] = base
    return out


def build_nose(L):
    """鼻子：上半段淡出、邊緣羽化，轉頭時不會露出一塊方形皮膚。"""
    n = L["Nose"].copy()
    a = n[..., 3].astype(np.float32) / 255
    soft = cv2.GaussianBlur(cv2.erode((a > 0.9).astype(np.float32), disk(7)), (0, 0), 4)
    ink = np.clip((150 - luma(n).astype(np.float32)) / 40, 0, 1) * a
    y = np.arange(H, dtype=np.float32)[:, None]
    fade = np.clip((y - 985) / 60, 0, 1)
    n[..., 3] = (np.clip(np.maximum(soft, ink * (y > 1040)), 0, 1) * a * fade * 255).astype(np.uint8)
    return n


def clean_lash(im):
    return keep_blobs(ink_only(im, 70, 150), largest=True, grow=3)


def thicken_up(im, px):
    """往上加粗 px 像素：引擎閉眼時睫毛厚度只剩約六成，原本的厚度會變成一條髮絲。"""
    out = im.copy()
    for d in range(1, px + 1):
        up = np.zeros_like(im)
        up[:-d] = im[d:]
        more = up[..., 3] > out[..., 3]
        out[more] = up[more]
    return out


def build_eye(L, s):
    """一隻眼睛：重畫乾淨的眼白與下眼線，虹膜去掉殘留高光。"""
    sc = L[f"EyeWhite_{s}"]
    solid = cv2.morphologyEx((sc[..., 3] > 100).astype(np.uint8), cv2.MORPH_CLOSE, disk(9))
    # 眼白上緣收到睫毛下緣：引擎閉眼時會把「眼白上緣以下」壓扁，睫毛要整條在它上面才不會變細
    lash = clean_lash(L[f"LashUpper_{s}"])[..., 3] > 110
    for cx in np.nonzero(lash.any(axis=0) & solid.any(axis=0))[0]:
        solid[: np.nonzero(lash[:, cx])[0].max() - 2, cx] = 0
    x, y, w, h = cv2.boundingRect(solid)
    t = np.clip((np.arange(H, dtype=np.float32) - (y + 0.05 * h)) / (0.4 * h), 0, 1)
    t = (t * t * (3 - 2 * t))[:, None, None]
    shade, white = np.array([200, 186, 180], np.float32), np.array([245, 246, 247], np.float32)
    sclera = np.zeros_like(sc)
    sclera[..., :3] = np.broadcast_to(shade * (1 - t) + white * t, (H, W, 3))
    sclera[..., 3] = cv2.GaussianBlur(solid * 255, (0, 0), 1.0)

    iris = L[f"Iris_{s}"].copy()
    ix, iy, iw, ih = cv2.boundingRect((iris[..., 3] > 20).astype(np.uint8))
    roi = iris[iy : iy + ih, ix : ix + iw]
    ghost = cv2.dilate(((roi[..., :3].min(axis=2) > 62) & (roi[..., 3] > 0)).astype(np.uint8), disk(2))
    roi[..., :3] = cv2.inpaint(roi[..., :3], ghost, 5, cv2.INPAINT_TELEA)

    lower = np.zeros_like(sc)
    pts = [(cx, int(np.nonzero(solid[:, cx])[0].max()) + 1) for cx in range(x + 8, x + w - 7)]
    mask = np.zeros((H, W), np.uint8)
    cv2.polylines(mask, [np.array(pts, np.int32)], False, 90, 3, cv2.LINE_AA)
    lower[..., :3] = (62, 78, 128)
    lower[..., 3] = mask
    return {
        "sclera": sclera,
        "iris": iris,
        "highlight_main": keep_blobs(L[f"EyeHighlight_{s}"], largest=True, grow=2),
        "lashes_lower": lower,
        "lashes_upper": thicken_up(clean_lash(L[f"LashUpper_{s}"]), 5),
        "closed": keep_blobs(L[f"EyeClosed_{s}"], largest=True, grow=3),
    }


def build_mouth(L):
    cavity = keep_blobs(L["MouthInner"], largest=True)
    solid = (cavity[..., 3] > 127).astype(np.uint8)
    ring = cv2.dilate(solid, disk(3)) - cv2.erode(solid, disk(3))
    lip = np.zeros_like(cavity)
    lip[..., :3] = (38, 45, 100)
    lip[..., 3] = cv2.GaussianBlur(ring * 255, (0, 0), 1.0)
    teeth, _ = split_x(L["TeethUpper"], 1190, 1240, 1600, 1900)

    # 圓口形（ㄨ、ㄛ）：小橢圓口腔＋唇線
    pout = np.zeros_like(cavity)
    c, ax = (1752, 1240), (46, 38)
    edge, fill = np.zeros((H, W), np.uint8), np.zeros((H, W), np.uint8)
    cv2.ellipse(edge, c, (ax[0] + 6, ax[1] + 6), 0, 0, 360, 255, -1, cv2.LINE_AA)
    cv2.ellipse(fill, c, ax, 0, 0, 360, 255, -1, cv2.LINE_AA)
    k = fill[..., None] / 255
    dark = cavity[solid > 0][:, :3].mean(axis=0)
    pout[..., :3] = (np.array([70, 84, 160]) * (1 - k) + dark * k).astype(np.uint8)
    pout[..., 3] = edge

    lips, _ = split_x(L["LipLower"], 1190, 1246, 1600, 1905)
    return {
        "cavity": cavity,
        "tongue": keep_blobs(L["Tongue"], largest=True),
        "teeth": keep_blobs(teeth, largest=True),
        "lip_open": lip,
        "pout": pout,
        "closed": over(lips, L["LipUpper"]),
    }


def build_collar(L, master):
    """領口：以母圖為準，膚色歸脖子、其餘歸襯衫，靜止時的邊界跟原圖一致。

    回傳（襯衫, 脖子, 後領內側）。後領內側墊在脖子後面，轉頭時領口兩側不會透出背景。
    """
    y0, y1, x0, x1 = 1000, 1700, 1440, 2060
    sl = np.s_[y0:y1, x0:x1]
    shirt, neck = L["Shirt"].copy(), L["Neck"].copy()
    m = master[sl]
    ys, xs = np.mgrid[y0:y1, x0:x1]
    covered = np.zeros(m.shape[:2], np.uint8)
    for name in ("Face", "JacketBody", "JacketLapel_L", "JacketLapel_R", "Tie", "Lanyard", "Vest"):
        covered |= cv2.dilate((L[name][sl][..., 3] > 20).astype(np.uint8), disk(6))
    zone = (covered == 0) & (m[..., 3] > 250) & (ys > 1330) & (ys < 1600) & (xs > 1490) & (xs < 2015)
    skin = (m[..., 2].astype(int) - m[..., 0] > 45) & (luma(m) > 95)
    skin = cv2.morphologyEx(skin.astype(np.uint8), cv2.MORPH_OPEN, disk(3)) > 0

    cloth = zone & ~skin
    sh = shirt[sl]
    sh[..., :3][cloth] = m[..., :3][cloth]
    a = sh[..., 3].copy()
    a[cloth] = 255
    a[zone & skin] = 0
    edge = cv2.dilate((zone & skin).astype(np.uint8), disk(3)) > 0
    a[edge] = np.minimum(a, cv2.GaussianBlur(a, (0, 0), 1.2))[edge]
    sh[..., 3] = a

    nk = neck[sl]
    seen = cv2.erode((zone & skin).astype(np.uint8), disk(4)) > 0
    nk[..., :3] = smooth_fill(m[..., :3], ~seen, np.ones_like(seen))
    neck[..., 3] = keep_blobs(neck, largest=True)[..., 3]

    union = np.zeros((H, W), np.uint8)
    for name in ("Face", "Neck", "Shirt", "JacketBody", "JacketLapel_L", "JacketLapel_R"):
        union |= (L[name][..., 3] > 250).astype(np.uint8)
    union = cv2.erode(union, disk(3))
    back = np.zeros_like(shirt)
    shape = np.zeros((H, W), np.uint8)
    cv2.fillPoly(shape, [np.array([(1500, 1345), (1600, 1318), (1752, 1310), (1905, 1318), (2003, 1345),
                                   (1990, 1480), (1752, 1610), (1512, 1480)], np.int32)], 1)
    back[..., :3] = (168, 152, 144)
    back[..., 3] = cv2.GaussianBlur(cv2.erode(shape & union, disk(2)) * 255, (0, 0), 1.2)
    return shirt, neck, back


def build_sideburns(L, tails):
    """鬢角＋貼著頭皮的髮色襯底。跟臉一起剛性移動（roleAs face_base），短髮不會亂甩。"""
    burns = over(L["HairSide_R"], L["HairSide_L"], *tails)
    face = L["Face"][..., 3] > 200
    under = np.zeros((H, W), np.uint8)
    top = cv2.erode((over(L["HairFront"], L["HairAhoge"])[..., 3] > 200).astype(np.uint8), disk(9))
    under |= top
    solid = burns[..., 3] > 128
    for y in range(600, 960):  # 鬢角外側到臉緣之間補滿
        for lo, hi, left in ((1380, 1560, True), (1950, 2140, False)):
            hit = np.nonzero(solid[y, lo:hi])[0]
            if len(hit):
                if left:
                    under[y, lo : lo + hit[-1] - 2] = 1
                else:
                    under[y, lo + hit[0] + 3 : hi] = 1
    under[(~face)] = 0
    fill = np.zeros_like(burns)
    fill[..., :3] = (42, 34, 31)
    fill[..., 3] = cv2.GaussianBlur(under * 255, (0, 0), 1.0)
    return over(fill, burns)


# ---------- 組裝 ----------
def assemble(L, master):
    """回傳由下往上的部件清單：(id, 中文名, 群組, 圖, 支點, 網格, 縮小倍率, 其他欄位)。"""
    P = []

    def add(pid, zh, group, im, pivot, mesh, down=1, **extra):
        P.append((pid, zh, group, im, pivot, mesh, down, extra))

    tail_r, front = split_x(L["HairFront"], 590, 760, 1380, 1482)
    tail_l, front = split_x(front, 640, 760, 2040, 2150)
    shirt, neck, collar_back = build_collar(L, master)
    EL, ER, M = build_eye(L, "L"), build_eye(L, "R"), build_mouth(L)

    add("back_hair", "後髮", "hair", L["HairBack"], (1752, 520), (16, 14))
    add("arm_R", "右臂", "body", over(L["Hand_R"], L["UpperArm_R"], L["Forearm_R"]), (938, 1670), (12, 24), 2)
    add("arm_L", "左臂", "body", over(L["Hand_L"], L["UpperArm_L"], L["Forearm_L"]), (2529, 1662), (12, 24), 2)
    add("collar_back", "後領內側", "body", collar_back, (1752, 1500), (10, 6), 2)
    add("body_inner", "脖子與褲子", "body", over(neck, L["Trousers"]), (1752, 1500), (16, 36), 2)
    add("jacket_torso_inner", "襯衫、背心、皮帶", "body", over(L["Belt"], shirt, L["Tie"], L["Vest"]),
        (1752, 1560), (16, 24), 2)
    add("badge_lanyard", "識別證", "accessory", L["Lanyard"], (1752, 1560), (10, 20), 2, role="chest_accessory")
    add("jacket_torso", "西裝外套", "body", over(L["JacketBody"], L["JacketLapel_R"], L["JacketLapel_L"]),
        (1752, 1560), (18, 26), 2)
    for pose, zh in (("Point", "指黑板"), ("Palm", "攤手")):
        sleeve = keep_blobs(L[f"Arm_R_{pose}"], largest=True, grow=2)
        opened = cv2.morphologyEx((sleeve[..., 3] > 90).astype(np.uint8), cv2.MORPH_OPEN, disk(6))
        sleeve[cv2.dilate(components(opened, largest=True).astype(np.uint8), disk(5)) == 0] = 0
        hand = keep_blobs(L[f"Hand_R_{pose}"], largest=True, grow=2)
        add(f"arm_R_{pose.lower()}", f"右臂（{zh}）", "body", over(sleeve, hand), (938, 1670), (14, 20), 2,
            visible=False, role="arm_limb", side="R", followBody=1)
    add("ear_R", "右耳", "head", L["Ear_R"], (1420, 1010), (6, 10))
    add("ear_L", "左耳", "head", L["Ear_L"], (2084, 1010), (6, 10))
    add("face_base", "臉", "head", build_face(L, master), (1752, 1400), (16, 18))
    add("nose", "鼻子", "face", build_nose(L), (1752, 1090), (8, 8))
    names = {"sclera": ("眼白", (10, 8)), "iris": ("瞳孔", (8, 8)), "highlight_main": ("高光", (4, 4)),
             "lashes_lower": ("下眼線", (10, 4)), "lashes_upper": ("上睫毛", (20, 28)), "closed": ("閉眼線", (10, 4))}
    for s, eye, c, zh in (("R", ER, (1593, 913), "右"), ("L", EL, (1900, 912), "左")):
        for part, (label, mesh) in names.items():
            clip = {"clipBy": f"eye_{s}_sclera"} if part in ("iris", "highlight_main") else {}
            add(f"eye_{s}_{part}", zh + label, "face", eye[part], c, mesh, **clip)
    mouth_c = (1752, 1226)
    for part, zh, mesh in (("cavity", "口腔", (10, 8)), ("tongue", "舌頭", (6, 4)), ("teeth", "牙齒", (8, 3)),
                           ("lip_open", "開口唇線", (10, 8)), ("pout", "圓口形", (8, 6)), ("closed", "閉口線", (12, 4))):
        clip = {"clipBy": "mouth_cavity"} if part in ("tongue", "teeth") else {}
        add(f"mouth_{part}", zh, "face", M[part], mouth_c, mesh, **clip)
    for s, px, zh in (("R", 1585, "右眉"), ("L", 1916, "左眉")):
        add(f"brow_{s}", zh, "face", ink_only(L[f"Brow_{s}"], 135, 185), (px, 808), (10, 4))
    add("glasses", "眼鏡", "accessory", L["GlassesFrame"], (1752, 930), (16, 6))
    add("hair_sideburns", "鬢角", "hair", build_sideburns(L, (tail_r, tail_l)), (1752, 1400), (16, 18),
        roleAs="face_base")
    add("hair_bangs", "瀏海", "hair", over(front, L["HairAhoge"]), (1752, 400), (18, 14))
    return P


def write_pack(parts, out, master):
    pdir = out / "parts"
    pdir.mkdir(parents=True, exist_ok=True)
    for old in pdir.glob("*.png"):
        old.unlink()
    rig_parts = []
    for z, (pid, zh, group, im, pivot, mesh, down, extra) in enumerate(parts):
        x, y, w, h = cv2.boundingRect((im[..., 3] > 3).astype(np.uint8))
        if pid in ("face_base", "hair_sideburns"):  # 同一個外框才會有完全相同的網格變形
            x, y, w, h = FACE_BOX
        step = S * down  # 裁切框對齊格線，縮圖後不會有次像素位移
        x0, y0 = max(0, (x - 8) // step * step), max(0, (y - 8) // step * step)
        x1, y1 = min(W, -(-(x + w + 8) // step) * step), min(H, -(-(y + h + 8) // step) * step)
        crop = im[y0:y1, x0:x1]
        a = crop[..., 3:].astype(np.float32) / 255
        if down > 1:
            size = ((x1 - x0) // down, (y1 - y0) // down)
            pre = cv2.resize(crop[..., :3] * a, size, interpolation=cv2.INTER_AREA)
            a = cv2.resize(a, size, interpolation=cv2.INTER_AREA)[..., None]
            crop = np.dstack([pre / np.maximum(a, 1e-6), a * 255]).round().clip(0, 255).astype(np.uint8)
        cv2.imwrite(str(pdir / f"{pid}.png"), crop)
        extra = dict(extra)
        rig_parts.append({
            "id": pid, "name": pid.replace("_", " "), "nameZh": zh, "group": group, "zIndex": z,
            "pivot": [pivot[0] / S, pivot[1] / S], "meshCols": mesh[0], "meshRows": mesh[1],
            "src": f"./characters/{CHAR}/parts/{pid}.png",
            "bounds": {"x": x0 / S, "y": y0 / S, "w": (x1 - x0) / S, "h": (y1 - y0) / S},
            "visible": extra.pop("visible", True), "opacity": 1, **extra,
        })
    config = json.loads((Path(__file__).parent.parent / "character" / "rig.config.json").read_text("utf-8"))
    rig = {**config, "canvasWidth": W // S, "canvasHeight": H // S, "parts": rig_parts}
    (out / "rig.json").write_text(json.dumps(rig, ensure_ascii=False, indent=1), "utf-8")
    head = master[280:1480, 1152:2352].astype(np.float32)
    a = head[..., 3:] / 255
    avatar = head[..., :3] * a + np.array([246, 238, 230]) * (1 - a)
    cv2.imwrite(str(out / "avatar.png"), cv2.resize(avatar, (256, 256), interpolation=cv2.INTER_AREA).round().astype(np.uint8))
    return rig_parts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layers", type=Path, required=True)
    ap.add_argument("--master", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("pack") / CHAR)
    a = ap.parse_args()
    L = {p.stem.split("_", 1)[1]: read_rgba(p) for p in sorted(a.layers.glob("*.png")) if "FaceExp" not in p.stem}
    master = read_rgba(a.master)
    parts = write_pack(assemble(L, master), a.out, master)
    print(f"{len(parts)} 個部件 → {a.out}")


if __name__ == "__main__":
    main()
