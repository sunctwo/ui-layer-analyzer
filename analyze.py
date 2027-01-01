#!/usr/bin/env python3
"""
单图层级分析器
输入：一张图
输出：按景深切分的图层（RGBA 抠图）+ 最小描述文件（DSL）+ 深度图

用法：python3 analyze.py <图片> [层数=4] [输出目录=out]
"""
import sys, os, json
import numpy as np, cv2
from PIL import Image

import os
MODEL = os.environ.get('DEPTH_MODEL', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models', 'dav2s'))


def depth_map(img):
    """单目深度估计。返回 HxW float32，归一化到 0..1，1 = 离相机最近"""
    from transformers import pipeline
    pipe = pipeline('depth-estimation', model=MODEL)
    d = np.array(pipe(img)['depth'], dtype=np.float32)
    d = cv2.resize(d, img.size, interpolation=cv2.INTER_CUBIC)
    return (d - d.min()) / max(1e-6, d.max() - d.min())


def split_layers(d, k):
    """按深度值聚类成 k 层。返回按近→远排序的 (mask, 平均深度) 列表"""
    v = d.reshape(-1, 1).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01)
    _, lab, cen = cv2.kmeans(v, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    lab = lab.reshape(d.shape)
    cen = cen.flatten()
    order = np.argsort(-cen)                      # 近 → 远
    out = []
    for i in order:
        m = (lab == i).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        if m.mean() < 0.002:                      # 丢弃碎片
            continue
        out.append((m, float(cen[i])))
    return out


def inpaint_behind(rgb, mask):
    """把被前景挡住的部分补上，让该层单独拿出来时没有洞"""
    hole = cv2.dilate((1 - mask).astype(np.uint8), np.ones((7, 7), np.uint8))
    return cv2.inpaint(rgb, hole, 5, cv2.INPAINT_TELEA)


def analyze(path, k=4, out='out'):
    os.makedirs(out, exist_ok=True)
    img = Image.open(path).convert('RGB')
    rgb = np.array(img)
    d = depth_map(img)
    layers = split_layers(d, k)

    stem = os.path.splitext(os.path.basename(path))[0]
    cv2.imwrite(os.path.join(out, f'{stem}-depth.png'), (d * 255).astype(np.uint8))

    rows = []
    for i, (m, z) in enumerate(layers):
        # 该层像素 + 补洞后的底图，保证单独显示时完整
        base = inpaint_behind(rgb, m)
        rgba = np.dstack([base, m * 255])
        fn = f'{stem}-L{i+1}.png'
        Image.fromarray(rgba).save(os.path.join(out, fn))

        ys, xs = np.nonzero(m)
        rows.append({
            'file': fn,
            'z': round(z, 3),
            'area': round(float(m.mean()), 4),
            'cx': round(float(xs.mean() / m.shape[1]), 2),
            'cy': round(float(ys.mean() / m.shape[0]), 2),
        })

    # 最小描述文件
    lines = [f'# {os.path.basename(path)}  {img.width}x{img.height}',
             '# 层级按景深排序：z 越大离相机越近；带 .png 的词 = 该层抠图',
             f'{os.path.basename(path)} {stem}-depth.png']
    for i, r in enumerate(rows):
        lines.append(f'  L{i+1} {r["file"]} z={r["z"]} 占比={r["area"]:.1%} 位置={r["cx"]},{r["cy"]}')
    dsl = '\n'.join(lines) + '\n'
    open(os.path.join(out, f'{stem}.dsl'), 'w', encoding='utf-8').write(dsl)

    json.dump({'image': path, 'size': list(img.size), 'layers': rows},
              open(os.path.join(out, f'{stem}.json'), 'w'), ensure_ascii=False, indent=1)
    return dsl, rows


if __name__ == '__main__':
    p = sys.argv[1]
    k = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    o = sys.argv[3] if len(sys.argv) > 3 else 'out'
    dsl, rows = analyze(p, k, o)
    print(dsl)
    for r in rows:
        print(r)
