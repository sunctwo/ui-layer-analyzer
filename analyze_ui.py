#!/usr/bin/env python3
"""
UI 遮挡层级分析器 —— 纯像素，不依赖 UI 树。

原理：界面元素之间的上下层关系会在像素上留下三类可测证据
  1. 边界截断 (truncation)  A 的某条边在 B 的范围内消失      -> B 盖住 A
  2. 阴影     (shadow)      B 外侧紧邻处有暗带              -> B 浮起
  3. 轮廓完整 (closure)     A 的轮廓闭合且被 B 完整包含      -> A 在 B 之上

候选筛选（"空白不是元素"）参考三类公开做法：
  - UIED 的 compo_filter / is_block：极端长宽比丢弃；检查边框内侧是否空白
  - 阿里 UI2Code 版面分析：从屏幕边缘泛洪得到背景连通区域
  - Screen Content Image Segmentation：块内标准差极小 -> 纯背景块

输出：elements.json（元素 + 层级 + 被排除的空白区域）、overlay.png、layers/*.png
"""
import sys, json, os
import cv2
import numpy as np

WORK_W = 720          # 统一工作宽度


# ---------------------------------------------------------------- 工具
def iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    x0, y0 = max(ax, bx), max(ay, by)
    x1, y1 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    return inter / float(aw * ah + bw * bh - inter)


def inter_area(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    x0, y0 = max(ax, bx), max(ay, by)
    x1, y1 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    if x1 <= x0 or y1 <= y0:
        return 0
    return (x1 - x0) * (y1 - y0)


def contains(outer, inner, tol=0.02):
    """inner 是否几乎完全落在 outer 内"""
    ox, oy, ow, oh = outer; ix, iy, iw, ih = inner
    m = tol * min(ow, oh)
    return (ix >= ox - m and iy >= oy - m and
            ix + iw <= ox + ow + m and iy + ih <= oy + oh + m)


# ---------------------------------------------------------------- 背景泛洪
def background_mask(sm, grad_thresh=6):
    """
    阿里 UI2Code 版面分析的思路：从屏幕四边撒种子做梯度阈值泛洪，
    得到"与屏幕边缘连通、且内部平滑"的大片区域 —— 这就是背景。
    """
    H, W = sm.shape[:2]
    g3 = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
    mask = np.zeros((H + 2, W + 2), np.uint8)
    seeds = []
    for x in range(0, W, 6):
        seeds += [(x, 0), (x, H - 1)]
    for y in range(0, H, 6):
        seeds += [(0, y), (W - 1, y)]
    for sx, sy in seeds:
        if mask[sy + 1, sx + 1] == 0:
            cv2.floodFill(g3, mask, (sx, sy), 0, grad_thresh, grad_thresh,
                          cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    return mask[1:-1, 1:-1]


# ---------------------------------------------------------------- 区域度量
def region_metrics(sm, box, edges, bgmask=None, band=3):
    """
    测量一个候选区域"是不是空白"的四类指标：
      dens    内容密度：偏离区域内中位亮度的像素占比
      std     块内标准差（Screen Content Segmentation 的纯背景块判据）
      steps   四条边各自的内外亮度阶跃（边界是否真实存在）
      covs    四条边各自的边缘响应覆盖率
      bgr     区域内被泛洪判为背景的像素占比
    """
    H, W = sm.shape[:2]
    x, y, w, h = box
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return None
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    reg = g[y0:y1, x0:x1]
    base = float(np.median(reg))
    dens = float((np.abs(reg - base) > 12).mean())
    std = float(reg.std())

    steps = [None] * 4
    if y0 - band >= 0:
        steps[0] = abs(float(np.median(g[y0 - band:y0, x0 + 3:x1 - 3]) -
                             np.median(g[y0:y0 + band, x0 + 3:x1 - 3])))
    if y1 + band <= H:
        steps[1] = abs(float(np.median(g[y1:y1 + band, x0 + 3:x1 - 3]) -
                             np.median(g[y1 - band:y1, x0 + 3:x1 - 3])))
    if x0 - band >= 0:
        steps[2] = abs(float(np.median(g[y0 + 3:y1 - 3, x0 - band:x0]) -
                             np.median(g[y0 + 3:y1 - 3, x0:x0 + band])))
    if x1 + band <= W:
        steps[3] = abs(float(np.median(g[y0 + 3:y1 - 3, x1:x1 + band]) -
                             np.median(g[y0 + 3:y1 - 3, x1 - band:x1])))

    covs = []
    for side in ('top', 'bottom', 'left', 'right'):
        p = side_profile(edges, box, side)
        covs.append(float((p > 0).mean()) if len(p) else 0.0)

    bgr = float((bgmask[y0:y1, x0:x1] > 0).mean()) if bgmask is not None else 0.0
    return dict(dens=dens, std=std, steps=steps, covs=covs, bgr=bgr)


def closed_sides(m, step_th=8, cov_th=0.5):
    """有几条边存在真实边界（亮度阶跃明显 或 边缘响应充分）"""
    n = 0
    for s, c in zip(m['steps'], m['covs']):
        if (s is not None and s >= step_th) or c >= cov_th:
            n += 1
    return n


def is_blank_region(box, m, src, W, H):
    """
    判定一个候选区域是"空白/背景切片"而非真实元素。
    返回 (是否空白, 原因列表)
    """
    x, y, w, h = box
    why = []
    area_pct = w * h / float(W * H) * 100

    # ---- R1 极端长宽比 / 细长条（UIED compo_filter）
    r = max(w, h) / float(max(1, min(w, h)))
    if r > 40 or (min(w, h) < 16 and r > 12):
        why.append('细长条 长宽比%.0f' % r)

    # ---- R2 容器边界线阶跃太弱：那是列表项之间的分隔线，不是面板边
    if src == 'container':
        line_steps = [m['steps'][0], m['steps'][1]]
        ls = [v for v in line_steps if v is not None]
        if ls and max(ls) < 18:
            why.append('容器边界线阶跃仅%.0f，是分隔线而非面板边' % max(ls))

    closed = closed_sides(m)

    # ---- R3 闭合边不足 + 内部没有内容 -> 由一条线延伸出来的背景切片
    #     贴边容器只考核非贴边的那一侧，豁免本条（由 R2 的边界线阶跃把关）
    if closed < 2 and m['dens'] < 0.5 and src not in ('fab', 'container'):
        why.append('仅%d条边有边界，内部无内容(密度%.2f)' % (closed, m['dens']))

    # ---- R4 块内平坦（Screen Content Segmentation 的纯背景块判据）
    #     四边闭合的纯色块是真实按钮/输入框，不算空白
    if m['std'] < 8 and m['dens'] < 0.03 and closed < 3:
        why.append('块内标准差%.1f、密度%.3f，纯色平坦' % (m['std'], m['dens']))

    # ---- R5 泛洪背景占比极高且边界严重不足
    #     注意：列表项的底色常与页面底色相同，泛洪会漏进去，
    #     所以必须配合"闭合边数"，不能单靠背景占比。
    if m['bgr'] > 0.85 and closed <= 1 and m['dens'] < 0.5 and src not in ('fab', 'container'):
        why.append('%.0f%%像素属于泛洪背景且仅%d条边有边界' % (m['bgr'] * 100, closed))

    # ---- R6 超大而低内容的背景板（四边闭合的大卡片是真实容器，豁免）
    if area_pct > 35 and m['dens'] < 0.35 and closed < 3 and src not in ('fab', 'container'):
        why.append('占屏%.0f%%且内容密度仅%.2f，是背景板' % (area_pct, m['dens']))

    return bool(why), why


# ---------------------------------------------------------------- 元素提取
def extract_elements(sm):
    """返回候选元素列表：轮廓法 + 颜色连通域法"""
    h, w = sm.shape[:2]
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
    area = w * h

    # --- 多阈值 Canny，照顾深色/浅色主题
    edges = np.zeros((h, w), np.uint8)
    for lo, hi in [(15, 50), (40, 110), (80, 200)]:
        edges |= cv2.Canny(g, lo, hi)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, k, iterations=1)

    cands = []

    cnts, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for c in cnts:
        a = cv2.contourArea(c)
        if a < 0.0012 * area:
            continue
        x, y, ww, hh = cv2.boundingRect(c)
        if ww < 14 or hh < 14 or ww * hh > 0.98 * area:
            continue
        if a / (ww * hh) < 0.5:          # 矩形度
            continue
        cands.append(dict(box=(x, y, ww, hh), contour=c, src='edge'))

    # --- 颜色连通域：抓"弹窗/卡片/底栏"这类大色块容器
    lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB)
    data = lab.reshape(-1, 3).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, labels, _ = cv2.kmeans(data, 12, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    lmap = labels.reshape(h, w)
    for i in range(12):
        m = (lmap == i).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        n, cc, stats, _ = cv2.connectedComponentsWithStats(m, 8)
        for j in range(1, n):
            x, y, ww, hh, a = stats[j]
            if a < 0.02 * area or ww < 40 or hh < 30:
                continue
            if ww * hh > 0.98 * area:
                continue
            if a / (ww * hh) < 0.82:      # 色块应接近矩形
                continue
            if ww > 0.97 * w and hh > 0.97 * h:
                continue
            cands.append(dict(box=(int(x), int(y), int(ww), int(hh)),
                              mask=(cc == j).astype(np.uint8), src='color'))

    # --- 贴边容器（弹窗/底栏/顶栏）
    for c in detect_containers(sm, edges):
        cands.append(c)

    # --- 居中对话框（四边闭合）
    for c in detect_dialogs(sm, edges):
        cands.append(c)

    # --- 悬浮件（FAB/圆形按钮）
    for c in detect_fab(sm, edges):
        cands.append(c)

    # --- NMS 去重（容器/悬浮件优先：它们的语义比通用轮廓更可靠）
    RANK = {'container': 0, 'fab': 1, 'color': 2, 'edge': 3}
    cands.sort(key=lambda c: (RANK.get(c.get('src'), 9), -c['box'][2] * c['box'][3]))
    keep = []
    for c in cands:
        dup = False
        for kc in keep:
            if iou(c['box'], kc['box']) > 0.82:
                dup = True
                break
        if not dup:
            keep.append(c)
    # 面积从大到小，供后续包含判定使用
    keep.sort(key=lambda c: -c['box'][2] * c['box'][3])

    # --- 容器去嵌套：同一张图里，真正的贴边容器只有一个主面板。
    #     被大容器完全包含的小"容器"是卡片/列表项，降级为普通元素。
    conts = [c for c in keep if c.get('src') == 'container']
    conts.sort(key=lambda c: -c['box'][2] * c['box'][3])
    for i, c in enumerate(conts):
        for big in conts[:i]:
            if contains(big['box'], c['box']):
                c['src'] = 'card'
                c.pop('line_y', None)
                c.pop('line_y2', None)
                break

    # --- 空白剔除：背景泛洪 + 边界闭合性 + 内容密度
    bgm = background_mask(sm)
    final, dropped = [], []
    for c in keep:
        m = region_metrics(sm, c['box'], edges, bgm)
        if m is None:
            continue
        blank, why = is_blank_region(c['box'], m, c.get('src'), w, h)
        if blank:
            dropped.append(dict(box=list(c['box']), src=c.get('src'), why=why))
        else:
            c['metrics'] = m
            final.append(c)
    return final, edges, dropped


# ---------------------------------------------------------------- 贴边容器
def _trace_corner(e, x_end, y_line, direction, max_dy=70, max_dx=80):
    """
    从边界线端点出发，沿边缘向下追踪圆角弧线。
    返回 (是否成弧, 弧的水平跨度, 弧的垂直跨度)
    direction: -1 表示端点在线左端（弧向左下），+1 表示右端
    """
    H, W = e.shape
    pts = []
    for dy in range(1, max_dy, 2):
        yy = y_line + dy
        if yy >= H:
            break
        if direction < 0:
            seg = e[yy, max(0, x_end - max_dx):x_end + 1]
            off = max(0, x_end - max_dx)
        else:
            seg = e[yy, x_end:min(W, x_end + max_dx)]
            off = x_end
        idx = np.where(seg > 0)[0]
        if len(idx) == 0:
            if pts:
                break
            continue
        x = off + int(idx[0] if direction < 0 else idx[-1])
        pts.append((x, yy))
    if len(pts) < 5:
        return False, 0, 0
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    dx = abs(xs[-1] - xs[0])
    dy = ys[-1] - ys[0]
    # 圆角：水平和垂直都应明显延伸，且单调
    mono = all(pts[i + 1][1] >= pts[i][1] for i in range(len(pts) - 1))
    ok = dx >= 8 and dy >= 8 and mono
    return ok, dx, dy


def detect_containers(sm, e):
    """
    弹窗/底栏/顶栏这类容器贴着屏幕边缘，轮廓永不闭合，轮廓法抓不到。
    判定三要素：
      1. 一条横贯屏幕的长直线（宽度 > 55%）
      2. 线的至少一端有圆角弧线（Material 组件的标志）
      3. 线的一侧是大片同质色块
    """
    H, W = sm.shape[:2]
    row = (e > 0).sum(axis=1) / float(W)
    ys = [y for y in range(H) if row[y] > 0.55]
    segs = []
    for y in ys:
        if segs and y - segs[-1][-1] <= 3:
            segs[-1].append(y)
        else:
            segs.append([y])

    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    out = []
    for s in segs:
        y0, y1 = s[0], s[-1]
        band = (e[y0:y1 + 1] > 0).any(axis=0)
        xs = np.where(band)[0]
        if len(xs) == 0:
            continue
        xl, xr = int(xs.min()), int(xs.max())
        span = xr - xl
        if span < 0.55 * W:
            continue

        # ---- 边界线必须是连续实线：文字行的边缘是断续的
        band2 = (e[y0:y1 + 1] > 0).any(axis=0)[xl:xr + 1]
        runs = np.diff(np.concatenate(([0], band2.astype(np.int8), [0])))
        seg_len = np.where(runs == -1)[0] - np.where(runs == 1)[0]
        longest = int(seg_len.max()) if len(seg_len) else 0
        if longest < 0.80 * span:          # 最长连续段必须占线长的 80% 以上
            continue

        # ---- 圆角验证
        ok_l, dxl, dyl = _trace_corner(e, xl, y0, -1)
        ok_r, dxr, dyr = _trace_corner(e, xr, y0, +1)
        if not (ok_l and ok_r):          # 两端都必须成弧，单端命中多为误判
            continue

        # ---- 朝向判定：圆角弧线往哪边弯，容器就在哪边
        #   弧线是"边界线 -> 容器内侧"的过渡，dy>0 表示容器在线下方
        #   用整条线的弧线像素统计，而不是单点追踪
        H_, W_ = e.shape
        below = (e[y0 + 2:min(H_, y0 + 70), max(0, xl - 40):min(W_, xl + 40)] > 0).sum()
        above = (e[max(0, y0 - 70):max(1, y0 - 2), max(0, xl - 40):min(W_, xl + 40)] > 0).sum()
        # 容器内部亮度（取贴近边界线的一薄层，避开圆角区）
        gf = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
        def patch(yy0, yy1):
            reg = gf[max(0, yy0):min(H_, yy1), xl + 60:max(xl + 61, xr - 60)]
            return float(reg.mean()) if reg.size > 20 else 0.0
        mb = patch(y1 + 3, y1 + 14)
        ma = patch(max(0, y0 - 14), max(1, y0 - 3))
        # 屏幕外沿：容器通常延伸到屏幕边缘
        touch_bottom = (y1 > 0.80 * H_)
        touch_top = (y0 < 0.20 * H_)

        if touch_bottom or (mb < ma - 6):
            # 容器底色 = 紧贴边界线下方的中位色
            base = np.median(gf[y1 + 4:min(H_, y1 + 16), xl + 60:max(xl + 61, xr - 60)])
            yend = y1
            for yy in range(y1 + 8, H_, 8):
                reg = gf[yy:min(H_, yy + 8), xl:xr]
                if reg.size == 0:
                    break
                if abs(float(np.median(reg)) - base) > 22:   # 底色变了 -> 容器结束
                    break
                yend = yy
            box = (xl, y0, span, max(20, yend - y0))
            if box[3] < 0.08 * H_:
                continue
            out.append(dict(box=box, src='container', dir='below', line_y=y0,
                            corner=(ok_l, ok_r), arc=(int(below), int(above))))
        elif touch_top or (ma < mb - 6):
            base = np.median(gf[max(0, y0 - 16):max(1, y0 - 4), xl + 60:max(xl + 61, xr - 60)])
            ystart = y0
            for yy in range(y0 - 8, 0, -8):
                reg = gf[max(0, yy - 8):yy, xl:xr]
                if reg.size == 0:
                    break
                if abs(float(np.median(reg)) - base) > 22:
                    break
                ystart = yy
            box = (xl, ystart, span, max(20, y1 - ystart))
            if box[3] < 0.08 * H_:
                continue
            out.append(dict(box=box, src='container', dir='above', line_y=y1,
                            corner=(ok_l, ok_r), arc=(int(below), int(above))))
    return out



def detect_dialogs(sm, e):
    """
    居中对话框/弹窗：四条边围成闭合圆角矩形，可能不贴屏幕边。
    与贴边容器的区别：左右两条竖边同时存在且覆盖率极高。
    """
    H, W = sm.shape[:2]
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    out = []
    # 找长横线
    row = (e > 0).sum(axis=1) / float(W)
    ys = [y for y in range(H) if row[y] > 0.45]
    segs = []
    for y in ys:
        if segs and y - segs[-1][-1] <= 3:
            segs[-1].append(y)
        else:
            segs.append([y])
    lines = []
    for s in segs:
        y0, y1 = s[0], s[-1]
        band = (e[y0:y1 + 1] > 0).any(axis=0)
        xs = np.where(band)[0]
        if len(xs) == 0:
            continue
        xl, xr = int(xs.min()), int(xs.max())
        if xr - xl < 0.6 * W:
            continue
        lines.append((y0, y1, xl, xr))

    # 两两配对：上下两条线 + 左右竖边闭合
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            ya, yb = lines[i][1], lines[j][0]
            if yb - ya < 0.08 * H:
                continue
            xl = max(lines[i][2], lines[j][2])
            xr = min(lines[i][3], lines[j][3])
            if xr - xl < 0.6 * W:
                continue
            # 左右竖边验证
            sub = e[ya + 12:yb - 12, :]
            if sub.shape[0] < 20:
                continue
            col = (sub > 0).sum(axis=0) / float(sub.shape[0])
            left_ok = any(col[x] > 0.8 for x in range(max(0, xl - 25), xl + 30))
            right_ok = any(col[x] > 0.8 for x in range(max(0, xr - 30), min(W, xr + 25)))
            if not (left_ok and right_ok):
                continue
            # 内部底色一致性
            reg = g[ya + 10:yb - 10, xl + 10:xr - 10]
            if reg.size < 100:
                continue
            base = float(np.median(reg))
            inside = g[ya:yb, xl:xr]
            frac = float((np.abs(inside - base) > 30).mean())
            if frac > 0.45:          # 太花 -> 不是单一容器
                continue
            out.append(dict(box=(xl, ya, xr - xl, yb - ya), src='container',
                            dir='dialog', line_y=ya, line_y2=yb,
                            corner=(True, True), arc=(0, 0)))
    return out


# ---------------------------------------------------------------- 悬浮件 (FAB)
def detect_fab(sm, e):
    """
    FAB / 悬浮按钮：Material 规范里 FAB 是高饱和强调色 + 圆形 + 浮在内容之上。
    用饱和色块定位，比轮廓法稳（FAB 常被父容器轮廓包裹，轮廓法抓不到）。
    """
    H, W = sm.shape[:2]
    hsv = cv2.cvtColor(sm, cv2.COLOR_BGR2HSV)
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    m = (hsv[:, :, 1] > 140).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n_, cc, st, cen = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n_):
        x, y, w, h, a = st[i]
        if a < 1500 or a > 0.05 * W * H:
            continue
        if w < 40 or h < 40 or abs(w - h) > max(w, h) * 0.3:
            continue
        sub = (cc[y:y + h, x:x + w] == i).astype(np.uint8)
        cnts, _ = cv2.findContours(sub, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            continue
        c = max(cnts, key=cv2.contourArea)
        per = cv2.arcLength(c, True)
        if per <= 0:
            continue
        circ = 4 * np.pi * cv2.contourArea(c) / (per * per)
        if circ < 0.72:
            continue
        # 必须在屏幕下半部（FAB 惯例位置），排除顶部头像/图标
        if y < 0.35 * H:
            continue
        # 外圈有投影：外环暗于内部
        full = np.zeros((H, W), np.uint8)
        full[y:y + h, x:x + w] = sub * 255
        ring = cv2.dilate(full, np.ones((11, 11), np.uint8)) - cv2.dilate(full, np.ones((3, 3), np.uint8))
        if ring.sum() < 40:
            continue
        mi = float(g[full > 0].mean())
        mr = float(g[ring > 0].mean())
        if mi - mr < 20:
            continue
        out.append(dict(box=(int(x), int(y), int(w), int(h)), src='fab',
                        circ=round(float(circ), 2), lift=round(mi - mr, 0)))
    out.sort(key=lambda c: -c['circ'])
    keep = []
    for c in out:
        if not any(iou(c['box'], k['box']) > 0.6 for k in keep):
            keep.append(c)
    return keep


# ---------------------------------------------------------------- 边缘响应
def edge_map_for(sm):
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
    e = np.zeros(sm.shape[:2], np.uint8)
    for lo, hi in [(15, 50), (40, 110), (80, 200)]:
        e |= cv2.Canny(g, lo, hi)
    return e


def side_profile(e, box, side, band=3):
    """取 box 某条边上的边缘响应一维剖面"""
    x, y, w, h = box
    if side == 'top':
        sl = e[max(0, y - 1):y + band, x:x + w]
    elif side == 'bottom':
        sl = e[max(0, y + h - band):y + h + 1, x:x + w]
    elif side == 'left':
        sl = e[y:y + h, max(0, x - 1):x + band]
    else:
        sl = e[y:y + h, max(0, x + w - band):x + w + 1]
    if sl.size == 0:
        return np.zeros(1, np.float32)
    return (sl > 0).mean(axis=0).astype(np.float32) if side in ('top', 'bottom') \
        else (sl > 0).mean(axis=1).astype(np.float32)


# ---------------------------------------------------------------- 遮挡判定
def occlusion_evidence(A, B, e, sm):
    """
    判断 B 是否盖在 A 之上。返回 (score, reasons)
    score > 0  => B 在上；score < 0 => A 在上
    """
    ab, bb = A['box'], B['box']
    ax, ay, aw, ah = ab; bx, by, bw, bh = bb
    tol = 8
    if (ax > bx + bw + tol or bx > ax + aw + tol or
            ay > by + bh + tol or by > ay + ah + tol):
        return 0.0, []

    reasons = []
    score = 0.0

    # ---- 证据 1：边界截断
    #   A 的某条边，在 B 覆盖的区间内边缘响应显著低于 B 之外的区间
    x, y, w, h = ab
    bx, by, bw, bh = bb
    for side in ('top', 'bottom', 'left', 'right'):
        prof = side_profile(e, ab, side)
        n = len(prof)
        if n < 8:
            continue
        if side in ('top', 'bottom'):
            yy = y if side == 'top' else y + h - 1
            if not (by - 2 <= yy <= by + bh + 2):
                continue
            inside = np.zeros(n, bool)
            lo, hi = max(0, bx - x), min(n, bx + bw - x)
            if hi - lo < 4:
                continue
            inside[lo:hi] = True
        else:
            xx = x if side == 'left' else x + w - 1
            if not (bx - 2 <= xx <= bx + bw + 2):
                continue
            inside = np.zeros(n, bool)
            lo, hi = max(0, by - y), min(n, by + bh - y)
            if hi - lo < 4:
                continue
            inside[lo:hi] = True

        pin = prof[inside].mean() if inside.any() else 1.0
        pout = prof[~inside].mean() if (~inside).any() else 0.0
        if pout > 0.25 and pin < pout * 0.55:
            score += 1.6
            reasons.append('截断:%s边 内%.2f/外%.2f' % (side, pin, pout))

    # ---- 证据 2：阴影
    #   真投影是"贴着边缘处最暗、向外逐渐变亮"的渐变带；
    #   仅内外亮度差（深色容器里的浅色按钮）不算。
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    H, W = g.shape
    for side in ('bottom', 'right'):
        px, py, pw, ph = bb
        if side == 'bottom':
            y0 = py + ph
            if y0 + 14 >= H:
                continue
            # 三条带：紧贴 / 中间 / 远离
            b1 = g[y0 + 1:y0 + 4, px + 6:px + pw - 6]
            b2 = g[y0 + 5:y0 + 9, px + 6:px + pw - 6]
            b3 = g[y0 + 11:y0 + 15, px + 6:px + pw - 6]
        else:
            x0 = px + pw
            if x0 + 14 >= W:
                continue
            b1 = g[py + 6:py + ph - 6, x0 + 1:x0 + 4]
            b2 = g[py + 6:py + ph - 6, x0 + 5:x0 + 9]
            b3 = g[py + 6:py + ph - 6, x0 + 11:x0 + 15]
        if min(b1.size, b2.size, b3.size) < 30:
            continue
        m1, m2, m3 = float(b1.mean()), float(b2.mean()), float(b3.mean())
        # 渐变条件：紧贴处最暗，且向外单调变亮
        if m1 < m2 < m3 and (m3 - m1) > 8:
            score += 1.0
            reasons.append('阴影:%s 渐变 %.0f→%.0f→%.0f' % (side, m1, m2, m3))

    # ---- 证据 3：包含 + 轮廓闭合 -> 小元素浮在容器上
    if contains(bb, ab):
        # A 完全在 B 内
        prof_ok = 0
        for side in ('top', 'bottom', 'left', 'right'):
            prof = side_profile(e, ab, side)
            if len(prof) > 4 and (prof > 0).mean() > 0.3:
                prof_ok += 1
        if prof_ok >= 3:
            score -= 0.6                  # A 轮廓完整 -> A 在 B 上（弱证据）
            reasons.append('包含:A在容器内且轮廓完整(%d/4边)' % prof_ok)
    elif contains(ab, bb):
        prof_ok = 0
        for side in ('top', 'bottom', 'left', 'right'):
            prof = side_profile(e, bb, side)
            if len(prof) > 4 and (prof > 0).mean() > 0.3:
                prof_ok += 1
        if prof_ok >= 3:
            score += 0.6
            reasons.append('包含:B在容器内且轮廓完整(%d/4边)' % prof_ok)

    # ---- 证据 3b：悬浮件自带投影 -> 盖在内容之上
    if B.get('src') == 'fab' and A.get('src') != 'fab':
        score += 2.6
        reasons.append('悬浮件 圆度%.2f 投影Δ%.0f' % (B.get('circ', 0), B.get('lift', 0)))
    if A.get('src') == 'fab' and B.get('src') != 'fab':
        score -= 2.6
        reasons.append('该元素是悬浮件(圆度%.2f)，被对方压住' % A.get('circ', 0))

    # ---- 证据 4：容器边界线截断
    #   B 是容器，其边界线横穿 A 的外接矩形 -> B 盖住 A
    def _lines_of(el):
        return [v for k, v in el.items() if k in ('line_y', 'line_y2') and v is not None]

    def _cut_by(container, other, tol=6):
        """container 的边界线是否截断或紧贴 other 的边缘"""
        cx, cy, cw, ch = container['box']
        ox, oy, ow, oh = other['box']
        for ly in _lines_of(container):
            # 横向覆盖：容器线要盖住 other 的大部分宽度
            if inter_area((cx, ly - 1, cw, 2), other['box']) < 0.35 * ow:
                continue
            if oy - tol <= ly <= oy + oh + tol:
                return ly
        return None

    if B.get('src') == 'container' and A.get('src') != 'container':
        ly = _cut_by(B, A)
        if ly is not None:
            score += 3.0
            reasons.append('容器边界线 y=%d 截断/紧贴该元素' % ly)
    if A.get('src') == 'container' and B.get('src') != 'container':
        ly = _cut_by(A, B)
        if ly is not None:
            score -= 3.0
            reasons.append('该元素被容器边界线 y=%d 截断' % ly)

    return score, reasons


# ---------------------------------------------------------------- 层级求解
def solve_layers(elems, edges, sm):
    n = len(elems)
    rel = {}   # (i,j) -> score 表示 j 盖在 i 上；每对元素只结算一次
    why = {}
    def _touch(a, b, tol=8):
        """两元素是否相交或边界相接（遮挡常表现为紧贴）"""
        ax, ay, aw, ah = a['box']; bx, by, bw, bh = b['box']
        return not (ax > bx + bw + tol or bx > ax + aw + tol or
                    ay > by + bh + tol or by > ay + ah + tol)

    for i in range(n):
        for j in range(i + 1, n):
            if not _touch(elems[i], elems[j]):
                continue
            s, r = occlusion_evidence(elems[i], elems[j], edges, sm)
            if abs(s) > 0.5:
                rel[(i, j)] = s
                why[(i, j)] = r

    # 净胜场 -> 层级分
    #   容器只与"外部元素"结算：容器内部的子元素本来就浮在容器上，
    #   让它们给容器投反对票会把整个容器压到最底层。
    def _is_container(el):
        return el.get('src') in ('container', 'dialog')

    net = [0.0] * n
    for (i, j), s in rel.items():
        a, b = elems[i], elems[j]
        up, down = (j, i) if s > 0 else (i, j)
        w = abs(s)
        # 容器 vs 其内部子元素：只给子元素加分，容器不扣分
        if _is_container(elems[down]) and contains(elems[down]['box'], elems[up]['box']):
            net[up] += w
            continue
        net[up] += w
        net[down] -= w
    # 容器内部的子元素，层级必须严格高于"最内层包含它的容器"。
    #   逐层抬升（子 -> 父 -> 祖父），而不是一律抬到 net 最大值。
    depth = [0] * n
    conts = [i for i, a in enumerate(elems) if _is_container(a)]
    for j, b in enumerate(elems):
        enclosing = [i for i in conts if i != j and contains(elems[i]['box'], b['box'])]
        depth[j] = len(enclosing)
    base = min((net[i] for i in range(n)), default=0.0)
    for j in range(n):
        if depth[j]:
            # 找出直接父容器（面积最小的包含者），层级 = 父 + 0.5
            parents = [i for i in conts if i != j and contains(elems[i]['box'], elems[j]['box'])]
            p = min(parents, key=lambda i: elems[i]['box'][2] * elems[i]['box'][3])
            net[j] = max(net[j], net[p] + 0.5)

    order = sorted(range(n), key=lambda i: net[i])
    return net, order, rel, why


# ---------------------------------------------------------------- 抠图
def cut_layer(sm, box, pad=0):
    x, y, w, h = box
    H, W = sm.shape[:2]
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(W, x + w + pad), min(H, y + h + pad)
    return sm[y0:y1, x0:x1].copy()


def inpaint_under(sm, box):
    """把 box 区域挖掉，用周围内容补洞，得到"被遮挡者"的完整外观"""
    x, y, w, h = box
    H, W = sm.shape[:2]
    m = np.zeros((H, W), np.uint8)
    m[max(0, y):min(H, y + h), max(0, x):min(W, x + w)] = 255
    return cv2.inpaint(sm, m, 5, cv2.INPAINT_TELEA)


# ---------------------------------------------------------------- 主流程
def analyze(path, outdir):
    os.makedirs(outdir, exist_ok=True)
    img = cv2.imread(path)
    if img is None:
        raise SystemExit('无法读取 ' + path)
    s = WORK_W / img.shape[1]
    sm = cv2.resize(img, (WORK_W, int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    H, W = sm.shape[:2]

    elems, edges, dropped = extract_elements(sm)
    net, order, rel, why = solve_layers(elems, edges, sm)

    # 归一化层级：净胜场相近的归为同层
    vals = sorted(set(round(v, 1) for v in net))
    def level(v):
        return vals.index(round(v, 1))

    res = []
    for i, el in enumerate(elems):
        res.append(dict(
            id=i, box=list(el['box']), src=el['src'],
            net=round(float(net[i]), 2), level=level(net[i]),
            w=int(el['box'][2]), h=int(el['box'][3]),
            area_pct=round(el['box'][2] * el['box'][3] / float(W * H) * 100, 1),
        ))
    res.sort(key=lambda r: -r['net'])

    rels = []
    for (i, j), sc in rel.items():
        if abs(sc) < 2.0:            # 弱证据只参与内部排序，不输出
            continue
        up, down = (j, i) if sc > 0 else (i, j)
        # 容器与其内部子元素的关系不作为"遮挡"输出（那是包含，不是遮挡）
        if elems[up].get('src') == 'container' and contains(elems[up]['box'], elems[down]['box']):
            continue
        rels.append(dict(upper=up, lower=down,
                         score=round(abs(sc), 2), why=why[(i, j)]))
    # 去重：同一对元素只保留证据最强的一条
    seen = {}
    for r in rels:
        k = (r['upper'], r['lower'])
        if k not in seen or r['score'] > seen[k]['score']:
            seen[k] = r
    rels = sorted(seen.values(), key=lambda r: -r['score'])

    # ---- 标注图
    vis = sm.copy()
    PAL = [(60, 76, 255), (60, 200, 255), (80, 230, 120), (255, 200, 60),
           (230, 120, 255), (255, 140, 80), (140, 255, 220), (200, 200, 200)]
    # 先画低层，后画高层（高层压住低层，视觉上符合遮挡语义）
    for r in sorted(res, key=lambda r: r['level']):
        x, y, w, h = r['box']
        col = PAL[r['level'] % len(PAL)]
        thick = 3 if r['src'] in ('container', 'fab') else 2
        cv2.rectangle(vis, (x, y), (x + w, y + h), col, thick)
        tag = 'L%d #%d %s' % (r['level'], r['id'], r['src'])
        cv2.rectangle(vis, (x, y), (x + 8 + 7 * len(tag), y + 18), (0, 0, 0), -1)
        cv2.putText(vis, tag, (x + 4, y + 13),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1, cv2.LINE_AA)
    for rl in rels[:12]:                       # 最多画 12 条最强的
        a = elems[rl['upper']]['box']; b = elems[rl['lower']]['box']
        p1 = (int(a[0] + a[2] / 2), int(a[1] + a[3] / 2))
        p2 = (int(b[0] + b[2] / 2), int(b[1] + b[3] / 2))
        cv2.arrowedLine(vis, p1, p2, (255, 255, 255), 2, cv2.LINE_AA, tipLength=0.06)
    # ---- 标注图：被剔除的空白区域用虚线灰框画出，便于人工复核
    for d in dropped:
        x, y, w, h = d['box']
        for k in range(0, w, 12):
            cv2.line(vis, (x + k, y), (min(x + w, x + k + 6), y), (120, 120, 120), 1)
            cv2.line(vis, (x + k, y + h - 1), (min(x + w, x + k + 6), y + h - 1), (120, 120, 120), 1)
        for k in range(0, h, 12):
            cv2.line(vis, (x, y + k), (x, min(y + h, y + k + 6)), (120, 120, 120), 1)
            cv2.line(vis, (x + w - 1, y + k), (x + w - 1, min(y + h, y + k + 6)), (120, 120, 120), 1)
    cv2.imwrite(os.path.join(outdir, 'overlay.png'), vis)
    cv2.imwrite(os.path.join(outdir, 'input.png'), sm)

    # ---- 抠图
    for r in res:
        cv2.imwrite(os.path.join(outdir, 'el-%d.png' % r['id']), cut_layer(sm, r['box']))

    json.dump(dict(size=[W, H], elements=res, relations=rels, dropped=dropped),
              open(os.path.join(outdir, 'elements.json'), 'w'), ensure_ascii=False, indent=1)

    print('元素 %d 个，遮挡关系 %d 条，剔除空白区域 %d 个' % (len(res), len(rels), len(dropped)))
    for r in res[:14]:
        print('  L%d #%-3d x=%4d y=%4d %4dx%-4d %5.1f%%  net=%+.1f (%s)' % (
            r['level'], r['id'], r['box'][0], r['box'][1], r['w'], r['h'],
            r['area_pct'], r['net'], r['src']))
    for d in dropped:
        print('  [剔除] %-9s x=%4d y=%4d %4dx%-4d  %s' % (
            d['src'], d['box'][0], d['box'][1], d['box'][2], d['box'][3], '; '.join(d['why'])))
    return res, rels


if __name__ == '__main__':
    analyze(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'out')
