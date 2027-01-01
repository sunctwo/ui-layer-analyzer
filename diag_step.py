#!/usr/bin/env python3
"""测量每个候选的边界阶跃强度，用于区分真实元素与空白切片"""
import sys
import cv2, numpy as np
sys.path.insert(0, '/workspace/img-hierarchy')
import analyze_ui as A


def step_profile(g, box, band=3):
    """四条边各自的内/外亮度阶跃。返回 (各边阶跃值列表, 各边边缘覆盖率列表)"""
    H, W = g.shape
    x, y, w, h = box
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    steps, covs = [], []
    # top
    if y0 - band >= 0 and x1 - x0 > 6:
        out = np.median(g[y0 - band:y0, x0 + 3:x1 - 3])
        inn = np.median(g[y0:y0 + band, x0 + 3:x1 - 3])
        steps.append(abs(float(out - inn)))
    else:
        steps.append(None)
    if y1 + band <= H and x1 - x0 > 6:
        out = np.median(g[y1:y1 + band, x0 + 3:x1 - 3])
        inn = np.median(g[y1 - band:y1, x0 + 3:x1 - 3])
        steps.append(abs(float(out - inn)))
    else:
        steps.append(None)
    if x0 - band >= 0 and y1 - y0 > 6:
        out = np.median(g[y0 + 3:y1 - 3, x0 - band:x0])
        inn = np.median(g[y0 + 3:y1 - 3, x0:x0 + band])
        steps.append(abs(float(out - inn)))
    else:
        steps.append(None)
    if x1 + band <= W and y1 - y0 > 6:
        out = np.median(g[y0 + 3:y1 - 3, x1:x1 + band])
        inn = np.median(g[y0 + 3:y1 - 3, x1 - band:x1])
        steps.append(abs(float(out - inn)))
    else:
        steps.append(None)
    for side in ('top', 'bottom', 'left', 'right'):
        p = A.side_profile(e_global, box, side)
        covs.append(float((p > 0).mean()) if len(p) else 0.0)
    return steps, covs


if __name__ == '__main__':
    path = sys.argv[1]
    img = cv2.imread(path)
    s = A.WORK_W / img.shape[1]
    sm = cv2.resize(img, (A.WORK_W, int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    elems, edges = A.extract_elements(sm)
    e_global = edges
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    H, W = g.shape
    print('%-3s %-9s %-20s %5s %5s %-26s %-22s' % (
        'id', 'src', 'box', 'dens', 'std', 'steps(t,b,l,r)', 'covs(t,b,l,r)'))
    for i, el in enumerate(elems):
        x, y, w, h = el['box']
        reg = g[max(0, y):min(H, y + h), max(0, x):min(W, x + w)]
        if reg.size < 16:
            continue
        base = float(np.median(reg))
        dens = float((np.abs(reg - base) > 12).mean())
        std = float(reg.std())
        steps, covs = step_profile(g, el['box'])
        ss = '/'.join('--' if v is None else '%2.0f' % v for v in steps)
        cc = '/'.join('%.2f' % v for v in covs)
        print('%-3d %-9s %-20s %5.3f %5.1f %-26s %-22s' % (
            i, el['src'], '%d,%d %dx%d' % (x, y, w, h), dens, std, ss, cc))
