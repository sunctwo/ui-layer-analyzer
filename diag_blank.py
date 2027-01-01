#!/usr/bin/env python3
"""诊断：对每个候选元素测量 4 个"是否空白"指标"""
import sys, os, json
import cv2, numpy as np
sys.path.insert(0, '/workspace/img-hierarchy')
import analyze_ui as A

WORK_W = A.WORK_W


def metrics(sm, box, bgmap):
    H, W = sm.shape[:2]
    x, y, w, h = box
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    reg = g[y0:y1, x0:x1]
    base = float(np.median(reg))
    # 1 内容密度：偏离底色的像素占比
    dens = float((np.abs(reg - base) > 12).mean())
    # 2 内部平坦度：标准差
    std = float(reg.std())
    # 3 内外对比：边框内 4px vs 框外 4px
    pad = 4
    xi0, yi0 = max(0, x0 + pad), max(0, y0 + pad)
    xi1, yi1 = min(W, x1 - pad), min(H, y1 - pad)
    inner = g[yi0:yi1, xi0:xi1]
    ring = []
    if y0 - pad >= 0: ring.append(g[y0 - pad:y0, x0:x1].ravel())
    if y1 + pad <= H: ring.append(g[y1:y1 + pad, x0:x1].ravel())
    if x0 - pad >= 0: ring.append(g[y0:y1, x0 - pad:x0].ravel())
    if x1 + pad <= W: ring.append(g[y0:y1, x1:x1 + pad].ravel())
    if ring and inner.size > 20:
        r = np.concatenate(ring)
        contrast = abs(float(np.median(inner)) - float(np.median(r)))
    else:
        contrast = -1.0
    # 4 背景占比：区域内被判为背景的像素比例
    bgr = float((bgmap[y0:y1, x0:x1] > 0).mean()) if bgmap is not None else 0.0
    return dict(dens=dens, std=std, contrast=contrast, bgr=bgr)


def bg_map(sm, grad_thresh=6):
    """泛洪背景：从四边种子出发，梯度阈值内连通即背景"""
    H, W = sm.shape[:2]
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g3 = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
    mask = np.zeros((H + 2, W + 2), np.uint8)
    seeds = []
    for x in range(0, W, 6):
        seeds += [(x, 0), (x, H - 1)]
    for y in range(0, H, 6):
        seeds += [(0, y), (W - 1, y)]
    for (sx, sy) in seeds:
        if mask[sy + 1, sx + 1] == 0:
            cv2.floodFill(g3, mask, (sx, sy), 0, grad_thresh, grad_thresh,
                          cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    return mask[1:-1, 1:-1]


if __name__ == '__main__':
    path = sys.argv[1]
    img = cv2.imread(path)
    s = WORK_W / img.shape[1]
    sm = cv2.resize(img, (WORK_W, int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    elems, edges = A.extract_elements(sm)
    bg = bg_map(sm)
    print('%-3s %-9s %-20s %6s %6s %6s %6s' % ('id', 'src', 'box', 'dens', 'std', 'contr', 'bg%'))
    for i, el in enumerate(elems):
        m = metrics(sm, el['box'], bg)
        if m is None:
            continue
        b = el['box']
        print('%-3d %-9s %-20s %6.3f %6.1f %6.1f %6.2f' % (
            i, el['src'], '%d,%d %dx%d' % (b[0], b[1], b[2], b[3]),
            m['dens'], m['std'], m['contrast'], m['bgr']))
    cv2.imwrite(sys.argv[2] if len(sys.argv) > 2 else 'bgmap.png',
                (bg > 0).astype(np.uint8) * 255)
