# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_autobone module
#
# 自動ボーン＋ウェイト（試作）
#   選んだ頂点（髪の房・リボン・スカートなど）から、根元→先端の向きを求めてボーンの列を作り、
#   なめらかなウェイトを入れる。作ったボーンは、そのまま「自動物理」の対象にできる。
#
#   房（1本ずつ）: つながった頂点のかたまり（アイランド）ごとに 1 列
#       根元 = 親ボーンに近い端。先端 = そこから面に沿って一番遠い頂点。
#       先端からの「面に沿った距離」で根元 0〜先端 1 の位置 t を決め、t を等分した輪切りの中心に関節を置く
#   スカート（輪）: 上端を根元にして、真上から見た角度で列に分け、列ごとに上→下へ並べる
#
#   ウェイト: 段方向は隣り合う 2 本のボーンで線形に混ぜ、スカートは列方向にも混ぜる（最大 4 本）。
#   根元は、いまのウェイト（または親ボーン）へなじませる。

import heapq
import math

import bpy
from bpy.types import Operator
from mathutils import Vector

from .utils import (_find_root, _mmd_type, _import_mmd_tools_api, _tag_redraw_view3d,
                    _rebuild_pmxe_bones, _frame_bones_to_group)

_INF = float("inf")


_AB_SEPS = {"HYPHEN": "-", "UNDER": "_", "DOT": "."}
_AB_PRESET_LOADING = [False]                # プリセットの値を入れている間（列数・段数の変更でケージを作り直さない）


def _ab_lr_sep():
    """L/R の前の文字（アドオンの設定。「_」か「.」）。"""
    try:
        from .utils import _preview_prefs
        p = _preview_prefs()
        return "." if (p is not None and getattr(p, "lr_sep", "UNDER") == "DOT") else "_"
    except Exception:
        return "_"


def _ab_naming(s):
    """名前の付け方（番号のつなぎ文字, 名前と番号の間にも入れるか, 接尾詞に L/R を付けるか, 真ん中の列の扱い,
    L/R の前の文字）。設定が無ければ「-」・入れない・付けない。"""
    try:
        sep = _AB_SEPS.get(s.ab_sep)
        if sep is None:
            sep = (s.ab_sep_custom or "").strip() or "-"
        return (sep, bool(s.ab_sep_base), bool(getattr(s, "ab_lr", False)), str(getattr(s, "ab_lr_center", "NONE")),
                _ab_lr_sep())
    except Exception:
        return "-", False, False, "NONE", "_"


def _ab_name(base, ci, r, single, naming=None, label=None):
    """ボーンの名前。列が 1 本だけなら「名前＋段」、複数なら「名前＋列＋つなぎ＋段」。
    「名前と番号の間にも入れる」がオンなら、名前の後ろにもつなぎ文字を入れる（例: スカート_1_2）。
    label = (列の番号, 接尾詞) を渡すと、列の番号をそれにして、最後に接尾詞（_L / _R）を付ける（例: スカート1-2_L）。"""
    sep, sep_base = (naming or ("-", False))[:2]
    head = base + (sep if sep_base else "")
    col, suf = (label if label is not None else (ci + 1, ""))
    if single:
        return "%s%d%s" % (head, r + 1, suf)
    return "%s%d%s%d%s" % (head, col, sep, r + 1, suf)


def _ab_col_labels(xy, naming, span=1.0):
    """列ごとの (番号, 接尾詞)。接尾詞に L/R を付ける設定でなければ None。
    xy は列の根元の位置（アーマチュアの空間の x, y）。モデルの左（+X）が _L、右が _R。
    左右それぞれ、正面（-Y）に近い列から 1, 2, … と数える（左右で同じ番号が鏡の位置になる）。
    真ん中（x がほぼ 0）の列は、設定どおり 左 / 右 に入れるか、接尾詞なしで真ん中だけで数える。"""
    if not naming or len(naming) < 4 or not naming[2] or not xy:
        return None
    center = naming[3]
    ls = naming[4] if len(naming) > 4 else "_"          # L/R の前の文字（アドオンの設定）
    eps = max(1e-6, 0.004 * span)
    cy = sum(p[1] for p in xy) / len(xy)
    side = []
    for x, _y in xy:
        sd = "L" if x > eps else ("R" if x < -eps else "C")
        if sd == "C" and center in ("L", "R"):
            sd = center
        side.append(sd)
    labels = [None] * len(xy)
    for sd, suf in (("L", ls + "L"), ("R", ls + "R"), ("C", "")):
        idx = [i for i in range(len(xy)) if side[i] == sd]
        idx.sort(key=lambda i: (math.atan2(abs(xy[i][0]), -(xy[i][1] - cy)), i))
        for k, i in enumerate(idx):
            labels[i] = (k + 1, suf)
    return labels


def _ab_tip_name(last, numbered):
    """列の最後のボーン名から、先ボーンの名前を決める。
    連番: 段の番号を 1 つ進める（髪1-5 → 髪1-6、髪1-5_L → 髪1-6_L）。
    連番でない: 最後のボーン名＋「先」（L/R の接尾詞があればその前。「先ボーンを作成」と同じ決まり）"""
    import re
    m = re.match(r"^(.*?)(\d+)((?:[._][LR])?)$", last)
    if numbered and m:
        return "%s%d%s" % (m.group(1), int(m.group(2)) + 1, m.group(3))
    for suf in ("_L", "_R", ".L", ".R"):
        if last.endswith(suf):
            return last[:-len(suf)] + "先" + suf
    return last + "先"


def _ab_make_tips(context, arm, cols, s):
    """列（根元→先のボーン名のリスト）ごとに、最後のボーンの先へ先ボーンを作る。オブジェクトモードで呼ぶ。
    設定「先ボーンを作る」がオフなら何もしない。「連番にする」なら段の続きの名前で作る
    （自動物理で列の続きとして扱われる）。連番でなければ「先」の付いた名前にする。どちらも隠さない。
    どちらもティップボーン（is_tip、表示先タイプ=ボーン、接続先は空）にする。
    戻り値: (作った全部の名前, そのうち表示枠・グループへ入れる名前)"""
    if not getattr(s, "ab_tip", False):
        return [], []
    numbered = bool(getattr(s, "ab_tip_numbered", False))
    cols = [c for c in cols if c and arm.data.bones.get(c[-1]) is not None]
    if not cols:
        return [], []
    hidden = arm.hide_get()
    if hidden:
        arm.hide_set(False)
    context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    made = []                               # (先ボーン, 最後のボーン)
    for c in cols:
        pe = eb.get(c[-1])
        if pe is None:
            continue
        d = pe.tail - pe.head
        d = d.normalized() if d.length > 1e-9 else Vector((0.0, 0.0, -1.0))
        t = eb.new(_ab_tip_name(c[-1], numbered))
        t.head = pe.tail.copy()
        t.tail = pe.tail + d * max(pe.length * 0.4, 1e-4)
        t.roll = pe.roll
        t.parent = pe
        t.use_connect = True
        t.use_deform = False                # 先ボーンにはウェイトを入れない
        made.append((t.name, c[-1]))
    bpy.ops.object.mode_set(mode="OBJECT")
    pbs = arm.pose.bones
    nxt = max([pb.mmd_bone.bone_id for pb in pbs] + [-1]) + 1
    for tip, last in made:
        pb, lp = pbs.get(tip), pbs.get(last)
        if pb is None:
            continue
        mb = pb.mmd_bone
        mb.name_j = tip
        mb.bone_id = nxt
        nxt += 1
        if lp is not None:
            mb.transform_order = lp.mmd_bone.transform_order
            mb.transform_after_dynamics = lp.mmd_bone.transform_after_dynamics
            lp.mmd_bone.display_connection_type = "BONE"
            lp.mmd_bone.display_connection_bone = tip       # 最後のボーンの表示先を先ボーンへ
        pb.lock_location = (True, True, True)
        # 先ボーンの決まり: ティップ・表示先タイプ=ボーン・接続先は空（連番でも同じ。連番は表示したまま）
        mb.is_tip = True
        mb.display_connection_type = "BONE"
        mb.display_connection_bone = ""
        # 連番でなくても隠さない。隠すと、作ったのに見えず「先ボーンが作られない」と見えた（ユーザー指摘 2026-11-27）
    if hidden:
        arm.hide_set(True)
    names = [t for t, _l in made]
    return names, (names if numbered else [])


def _ab_register_bones(arm, made, s, base, old_names=(), cage=None):
    """作ったボーンを、表示枠とボーングループへ入れる（無ければ作る）。オブジェクトモードで呼ぶ。
    cage を渡すと、前回このケージから入れた枠とグループを覚えておき、入れ先の名前を変えて作り直したときに移す。
    戻り値: dict(frame=枠名 or "", frame_added=入れた数, frame_new=作ったか, group=グループ名 or "", group_added=入れた数)"""
    out = dict(frame="", frame_added=0, frame_new=False, group="", group_added=0)
    made_set = set(made)
    root = _find_root(arm)
    frames = root.mmd_root.display_item_frames if root is not None else None
    try:
        want_f = ((s.ab_frame or "").strip() or base) if s.ab_add_frame else ""
        want_g = ((s.ab_group or "").strip() or base) if s.ab_add_group else ""
    except Exception:
        want_f = want_g = ""
    prev_f = str(cage.get("frame", "")) if cage is not None else ""
    prev_g = str(cage.get("group", "")) if cage is not None else ""
    if frames is not None and prev_f and prev_f != want_f:
        # 入れ先の枠を変えて作り直した: 前回の枠に入れた分を外す（空になった枠は消す。あとで新しい枠へ入れ直す）
        ours = set(old_names) | made_set
        for fi in range(len(frames) - 1, -1, -1):
            f = frames[fi]
            if f.name != prev_f:
                continue
            for i in range(len(f.data) - 1, -1, -1):
                if f.data[i].type == "BONE" and f.data[i].name in ours:
                    f.data.remove(i)
            if len(f.data) == 0 and not getattr(f, "is_special", False):
                frames.remove(fi)
    if prev_g and prev_g != want_g and hasattr(arm.data, "collections_all"):
        # 入れ先のグループを変えて作り直した: 前回のグループから外す（空になったグループは消す）
        oc = arm.data.collections_all.get(prev_g)
        if oc is not None:
            for nm in made:
                b = arm.data.bones.get(nm)
                if b is not None:
                    try:
                        oc.unassign(b)
                    except Exception:
                        pass
            try:
                if len(oc.bones) == 0 and len(oc.children) == 0:
                    arm.data.collections.remove(oc)
            except Exception:
                pass
    if frames is not None:
        # 作り直しで無くなったボーンの項目は、どの枠からも外す（残すと、書き出しで中身のない項目になる）
        gone = set(old_names) - made_set
        if gone:
            for f in frames:
                for i in range(len(f.data) - 1, -1, -1):
                    d = f.data[i]
                    if d.type == "BONE" and d.name in gone:
                        f.data.remove(i)
    try:
        add_frame, add_group = bool(s.ab_add_frame), bool(s.ab_add_group)
        fname = (s.ab_frame or "").strip() or base
        gname = (s.ab_group or "").strip() or base
    except Exception:
        return out
    if add_frame and frames is not None and fname and fname not in ("Root", "表情"):
        frame = next((f for f in frames if f.name == fname), None)
        if frame is None:
            frame = frames.add()
            frame.name = fname
            out["frame_new"] = True
        # もうどこかの枠に入っているボーンは、そのままにする（1 本のボーンは 1 つの枠にだけ入れる）
        placed = {d.name for f in frames for d in f.data if d.type == "BONE"}
        for nm in made:
            if nm in placed:
                continue
            d = frame.data.add()
            d.type = "BONE"
            d.name = nm
            out["frame_added"] += 1
        out["frame"] = fname
    if add_group and gname:
        out["group_added"] = _frame_bones_to_group(arm, gname, made)
        out["group"] = gname
    if cage is not None:
        cage["frame"], cage["group"] = out["frame"], out["group"]
    return out


def _ab_register_text(reg):
    """表示枠とボーングループへ入れた結果を、報告の文にする。"""
    if not reg:
        return ""
    parts = []
    if reg.get("frame"):
        parts.append("表示枠「%s」%sに %d 本" % (reg["frame"], "（新規）" if reg.get("frame_new") else "", reg.get("frame_added", 0)))
    if reg.get("group"):
        parts.append("ボーングループ「%s」に %d 本" % (reg["group"], reg.get("group_added", 0)))
    return ("。" + "、".join(parts) + "を登録") if parts else ""


def _ab_dijkstra(adj, sources):
    """面に沿った距離（辺の長さの合計）。sources からの最短距離のリストを返す。届かない頂点は inf。"""
    dist = [_INF] * len(adj)
    heap = []
    for s in sources:
        dist[s] = 0.0
        heap.append((0.0, s))
    heapq.heapify(heap)
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                heapq.heappush(heap, (nd, v))
    return dist


def _ab_islands(adj):
    """つながった頂点のかたまりごとの番号リスト。"""
    n = len(adj)
    seen = [False] * n
    out = []
    for i in range(n):
        if seen[i]:
            continue
        comp = [i]
        seen[i] = True
        k = 0
        while k < len(comp):
            for v, _w in adj[comp[k]]:
                if not seen[v]:
                    seen[v] = True
                    comp.append(v)
            k += 1
        out.append(comp)
    return out


def _ab_fit(points, area, dt, sigma, extra=None):
    """位置 t の輪切りの中心。t の近い頂点を面積の重みつきで平均し、t に対する傾きで端の片寄りを直す。"""
    import numpy as np
    e = (dt / sigma) ** 2
    if extra is not None:
        e = e + extra
    e = e - e.min()
    w = np.exp(-e) * area
    W = w.sum()
    if W <= 0.0:
        return points.mean(axis=0)
    S1 = (w * dt).sum()
    S2 = (w * dt * dt).sum()
    M0 = (w[:, None] * points).sum(axis=0)
    M1 = ((w * dt)[:, None] * points).sum(axis=0)
    den = W * S2 - S1 * S1
    cen = M0 / W
    if den > (0.05 * sigma) ** 2 * W * W:
        fit = (S2 * M0 - S1 * M1) / den
        # 直しすぎ（外へ大きく飛ぶ）を防ぐ: ただの平均から、近い頂点の広がりより遠くへは動かさない
        spread = math.sqrt(max(0.0, float((w * ((points - cen) ** 2).sum(axis=1)).sum() / W)))
        d = fit - cen
        dl = float(np.linalg.norm(d))
        if dl > spread > 0.0:
            fit = cen + d * (spread / dl)
        return fit
    return cen


def _ab_row_weights(sv, n_rows):
    """段方向のウェイト。sv = t×段数。ボーン r は [r, r+1] を受け持ち、関節の前後半段ずつで隣と混ざる。
    戻り値: [(段, 重み), ...]（1〜2 個）"""
    if n_rows <= 1 or sv <= 0.5:
        return [(0, 1.0)]
    if sv >= n_rows - 0.5:
        return [(n_rows - 1, 1.0)]
    x = sv - 0.5
    r0 = int(math.floor(x))
    f = x - r0
    if f <= 1e-6:
        return [(r0, 1.0)]
    return [(r0, 1.0 - f), (r0 + 1, f)]


def _ab_len_pct(s):
    """段数が自動のときの「1 本の長さ」。形が布のときは布用の値（ab_len_pct_cloth）。"""
    if getattr(s, "ab_mode", "") == "CLOTH":
        return float(s.ab_len_pct_cloth)
    return float(s.ab_len_pct)


def _ab_auto_rows(length, height, pct):
    """長さと身長から段数を決める（ボーン 1 本の長さ ≒ 身長 × pct%）。"""
    unit = max(1e-6, height * pct / 100.0)
    return max(1, min(24, int(round(length / unit))))


def _ab_strands(co, area, adj, seeds_fn, s, height, base, log):
    """房（1本ずつ）。アイランドごとに 1 列。
    戻り値: (chains, vert)。chains: [dict(names, pts, comp, rows)]、vert: {頂点: (t×段数, [(列, 段, 重み)])}"""
    import numpy as np
    comps = [c for c in _ab_islands(adj) if len(c) >= 3]
    chains = []
    for comp in comps:
        seed = seeds_fn(comp)
        d_seed = _ab_dijkstra(adj, [seed])
        tip = max(comp, key=lambda i: d_seed[i])
        length = d_seed[tip]
        if not (0.0 < length < _INF):
            continue
        d_tip = _ab_dijkstra(adj, [tip])
        idx = np.array(comp, dtype=np.int64)
        dt_arr = np.array([d_tip[i] for i in comp])
        mx = float(dt_arr.max())
        t = 1.0 - dt_arr / mx                       # 根元 0 〜 先端 1
        n = s.ab_rows if s.ab_rows > 0 else _ab_auto_rows(mx, height, _ab_len_pct(s))
        pts = [_ab_fit(co[idx], area[idx], t - r / n, 0.25 / n) for r in range(n + 1)]
        if s.ab_root == "TOP" and float(pts[0][2]) < float(pts[-1][2]):
            # 「一番上」のときは、必ず上から下へ並べる（一番高い頂点が房の端に無い形だと、逆になることがある）
            t = 1.0 - t
            pts = pts[::-1]
        chains.append(dict(comp=comp, t=t, rows=n, pts=pts, root=pts[0]))
    # 列の順番: 真上から見て、正面（-Y）から左回り
    if chains:
        cx = float(np.mean([c["root"][0] for c in chains]))
        cy = float(np.mean([c["root"][1] for c in chains]))
        chains.sort(key=lambda c: math.atan2(c["root"][0] - cx, -(c["root"][1] - cy)) % (2 * math.pi))
    vert = {}
    nm_ = _ab_naming(s)
    labels = _ab_col_labels([(float(c["root"][0]), float(c["root"][1])) for c in chains], nm_, height)
    for ci, c in enumerate(chains):
        n = c["rows"]
        c["names"] = [_ab_name(base, ci, r, len(chains) == 1, nm_, labels[ci] if labels else None) for r in range(n)]
        for k, i in enumerate(c["comp"]):
            sv = float(c["t"][k]) * n
            vert[i] = (sv, [(ci, r, w) for r, w in _ab_row_weights(sv, n)])
    log["islands"] = len(comps)
    return chains, vert


def _ab_wpct(values, weights, q):
    """重みつきの分位点（q=0〜1）。"""
    import numpy as np
    o = np.argsort(values)
    cw = np.cumsum(weights[o])
    return float(values[o][min(len(o) - 1, int(np.searchsorted(cw, q * cw[-1])))])


def _ab_ring_fill(vals, has):
    """輪になった列の値で、求められなかった列を両隣から埋める。"""
    import numpy as np
    K = len(vals)
    out = vals.copy()
    idx = [i for i in range(K) if has[i]]
    for c in range(K):
        if has[c]:
            continue
        a = max((i for i in idx), key=lambda i: -((c - i) % K))      # 手前で一番近い列
        b = max((i for i in idx), key=lambda i: -((i - c) % K))      # 先で一番近い列
        da, db = (c - a) % K, (b - c) % K
        out[c] = vals[a] if da + db == 0 else (vals[a] * db + vals[b] * da) / (da + db)
    return out


def _ab_ring_smooth(a, k=0.2):
    """輪になった列の値を、両隣と少しならす。"""
    import numpy as np
    return a * (1.0 - 2.0 * k) + k * (np.roll(a, 1) + np.roll(a, -1))


def _ab_open_fill(vals, has):
    """開いた輪（両端のある列の並び）の値で、求められなかった列を両隣から埋める。端は一番近い値のまま。"""
    import numpy as np
    idx = np.nonzero(has)[0]
    return np.interp(np.arange(len(vals)), idx, vals[idx])


def _ab_open_smooth(a, k=0.2):
    """開いた輪の値を、両隣と少しならす（端は自分を隣とみなす）。"""
    import numpy as np
    left = np.concatenate([a[:1], a[:-1]])
    right = np.concatenate([a[1:], a[-1:]])
    return a * (1.0 - 2.0 * k) + k * (left + right)


def _ab_skirt_gap(ang, adj=None):
    """真上から見た頂点の角度 ang（0〜2π）から、スカートが途切れている所を探す。
    いちばん広いすき間が 15° 以上で、次のどちらかなら途切れているとみなす:
      ・そのすき間をまたぐ辺が 1 本も無く（布がつながっていない）、2 番目のすき間の 1.5 倍以上
      ・2 番目のすき間の 3 倍以上（辺が分からないとき。ふつうの輪のスカートは、すき間がどこもだいたい同じ）
    頂点の少ないスカートは、輪でも縦の線どうしの間が 15° 以上あく。そこは輪をまわる辺がまたいでいるので、
    辺を見れば、途切れているすき間と見分けられる。
    adj は頂点ごとの [(となりの頂点, 長さ)]（メッシュの辺）。
    戻り値: (布の始まりの角度（すき間の終わり）, すき間の幅) か None"""
    import numpy as np
    if len(ang) < 8:
        return None
    a = np.sort(ang)
    g = np.diff(np.concatenate([a, [a[0] + 2 * math.pi]]))
    j = int(np.argmax(g))
    g1 = float(g[j])
    g2 = float(np.partition(g, -2)[-2])
    if g1 < math.radians(15.0):
        return None
    crossed = None
    if adj is not None:
        I, J = [], []
        for i, nb in enumerate(adj):
            for k, _w in nb:
                if k > i:
                    I.append(i)
                    J.append(k)
        if I:
            I, J = np.array(I), np.array(J)
            mid = (float(a[j]) + 0.5 * g1) % (2 * math.pi)
            d = (ang[J] - ang[I] + math.pi) % (2 * math.pi) - math.pi        # 短いほうの向きの角度差
            start = np.where(d >= 0.0, ang[I], ang[J])
            crossed = bool((((mid - start) % (2 * math.pi)) < np.abs(d)).any())
    if crossed is False and g1 >= 1.5 * g2:
        pass                                    # 布がつながっていない、目立って広いすき間
    elif g1 < 3.0 * g2 or crossed:
        return None
    return float(a[(j + 1) % len(a)]), g1


def _ab_skirt_edges(th, z, ztop, zmin, bands=6):
    """開いたスカートの両端の角度を、高さごとに求める（裾へ向かって斜めに切れている形にも合わせる）。
    th は布の始まりから測った角度。戻り値: (高さ → 始まりの端の角度, 高さ → 終わりの端の角度) の 2 つの関数"""
    import numpy as np
    H = max(ztop - zmin, 1e-9)
    zs, los, his = [], [], []
    for b in range(bands):
        z1 = ztop - H * b / bands
        z0 = ztop - H * (b + 1) / bands
        m = (z <= z1 + 1e-9) & (z >= z0 - 1e-9)
        if int(m.sum()) < 3:
            continue
        zs.append(0.5 * (z0 + z1))
        los.append(float(th[m].min()))
        his.append(float(th[m].max()))
    if not zs:
        lo0, hi0 = float(th.min()), float(th.max())
        return (lambda q: np.full_like(np.asarray(q, dtype=float), lo0)), (lambda q: np.full_like(np.asarray(q, dtype=float), hi0))
    o_ = np.argsort(zs)
    zs, los, his = np.array(zs)[o_], np.array(los)[o_], np.array(his)[o_]
    if len(zs) >= 3:
        # 帯ごとの外れ値をならす（隣の帯と少し混ぜる）
        los = _ab_open_smooth(los, 0.25)
        his = _ab_open_smooth(his, 0.25)
    return (lambda q: np.interp(q, zs, los)), (lambda q: np.interp(q, zs, his))


def _ab_ll_grid(co, area, u, t, K, n, hu, ht):
    """布の格子の点。列 c（u=c）・段 r（t=r/n）ごとに、近い頂点の位置を (u, t) の 1 次式で重みつき最小二乗にあてはめ、
    その点の値を取る（局所線形回帰）。重みは面積 × ガウス（幅 hu 列・ht）。端では片側の頂点しか無いが、
    傾きの分を外へ延ばすので、平均と違って内側へ寄らない。行き過ぎは、近い頂点の広がりの 1.5 倍までに抑える。
    戻り値: K × (n+1) × 3 の numpy"""
    import numpy as np
    G = np.zeros((K, n + 1, 3))
    for c in range(K):
        du = u - c
        wu = np.exp(-(du / hu) ** 2)
        for r in range(n + 1):
            dt = t - r / n
            w = area * wu * np.exp(-(dt / ht) ** 2)
            W = float(w.sum())
            if W <= 1e-20:
                w = area * np.exp(-(du / (3 * hu)) ** 2 - (dt / (3 * ht)) ** 2)      # 頂点が無ければ広げる
                W = float(w.sum())
            mean = (w[:, None] * co).sum(axis=0) / max(W, 1e-20)
            X = np.stack([np.ones_like(du), du, dt], axis=1)
            Xw = X * w[:, None]
            A = Xw.T @ X
            p = mean
            try:
                A = A + np.eye(3) * (1e-9 * max(float(A[0, 0]), 1e-20))
                beta = np.linalg.solve(A, Xw.T @ co)
                p = beta[0]
                spread = math.sqrt(max(0.0, float((w * ((co - mean) ** 2).sum(axis=1)).sum() / max(W, 1e-20))))
                dv = p - mean
                dl = float(np.linalg.norm(dv))
                if dl > 1.5 * spread > 0.0:
                    p = mean + dv * (1.5 * spread / dl)
            except Exception:
                p = mean
            G[c, r] = p
    return G


def _ab_cloth_snap_edges(G, co, area, u, t, z, K, n, H):
    """布の格子 G の外周の点を、その場所でいちばん外にある頂点（の平均）へ動かす。
    上端の段: 列の近くでいちばん高い頂点 / 裾の段: いちばん低い頂点 / 両端の列: 段の近くでいちばん端の頂点。
    角は、高さ（低さ）と端の両方で選ぶ。u は列の番号（布の端の外も切り詰めない値）、t は上端 0〜裾 1。"""
    import numpy as np
    hu = max(0.5, 0.05 * (K - 1))          # 列の近く（列の番号の幅）
    ht = max(0.5 / n, 0.06)                # 段の近く
    dz = 0.02 * H                          # 「いちばん高い／低い」とみなす幅
    du = max(0.02 * (K - 1), 0.02)         # 「いちばん端」とみなす幅（列の番号）

    def mean_of(m):
        w = area[m]
        return (co[m] * w[:, None]).sum(axis=0) / max(float(w.sum()), 1e-20)

    def extreme(m, vals, low, width):
        if not m.any():
            return m
        v = vals[m]
        lim = (v.min() + width) if low else (v.max() - width)
        return m & ((vals <= lim) if low else (vals >= lim))

    for c in range(K):
        near = np.abs(np.clip(u, 0.0, K - 1) - c) < hu
        edge_col = c in (0, K - 1)
        # 上端はいちばん高い頂点。裾は両端の角だけ（いちばん低い頂点）。
        # 途中の列の裾は動かさない（裾が V 字に切れ込んだ布で、隣の低い所へ引っぱられて列が折れる）
        for r, low_z in ((0, False), (n, True)):
            if r == n and not edge_col:
                continue
            m = extreme(near, z, low_z, dz)
            if c == 0:
                m = extreme(m, u, True, du)
            elif c == K - 1:
                m = extreme(m, u, False, du)
            if int(m.sum()) >= 1:
                p = mean_of(m)
                if c in (0, K - 1):
                    G[c, r] = p                     # 角は位置ごと
                else:
                    # 途中の列は高さだけ（横まで動かすと、列が多いとき隣の列と交差する）
                    G[c, r] = np.array([G[c, r][0], G[c, r][1], p[2]])
    for c, low_u in ((0, True), (K - 1, False)):
        for r in range(1, n):
            near = np.abs(t - r / n) < ht
            m = extreme(near, u, low_u, du)
            if int(m.sum()) >= 1:
                p = mean_of(m)
                # 高さは段の位置のまま（端の頂点の平均で段が上下にずれないように）
                G[c, r] = np.array([p[0], p[1], G[c, r][2]])
    # 両端の列で、1 段だけ飛び出したりへこんだりした点（角度でいちばん端の頂点が、たまたま内側の頂点だったときなど）は、
    # 上下の段の真ん中へ戻す（布の端は、なめらかに続くはず）
    for c in (0, K - 1):
        if n < 2:
            continue
        dev = [float(np.linalg.norm((G[c, r] - 0.5 * (G[c, r - 1] + G[c, r + 1]))[:2])) for r in range(1, n)]
        lim = max(4.0 * float(np.median(dev)), 0.01 * H)
        for r in range(1, n):
            if dev[r - 1] > lim:
                mid = 0.5 * (G[c, r - 1] + G[c, r + 1])
                G[c, r] = np.array([mid[0], mid[1], G[c, r][2]])


def _ab_max_gap(ang):
    """真上から見た角度 ang のいちばん広いすき間。戻り値: (すき間の終わりの角度, 幅) か None（頂点が少ない）"""
    import numpy as np
    if len(ang) < 2:
        return None
    a = np.sort(ang)
    g = np.diff(np.concatenate([a, [a[0] + 2 * math.pi]]))
    j = int(np.argmax(g))
    return float(a[(j + 1) % len(a)]), float(g[j])


def _ab_skirt_fit_surface(R, Z, ang_of, co, faces, cx, cy, K, open_ring, k_smooth):
    """スカートの格子の半径 R[列, 段] を、その角度・高さでの面の半径に合わせる（書き換える）。合わせた点の数を返す。

    R は、列の扇形の中の頂点の平均と、輪の方向のならし（だ円や 3 次式）で決まるので、
    プリーツ（ひだの山と谷の間になる）や、円から大きく外れた形・途切れた輪の端では、面から離れる
    （モデル Iのプリーツスカートで平均 0.09・最大 0.33。ユーザー指摘 2026-11-22）。
    ここでは角度と高さは変えずに、軸から外向きのレイを面に当てて、半径だけを面に合わせる。
    ・いちばん近い面へ寄せる方法は使わない（ひだの折り目へ寄って関節がガタつき、布の伸びが増えた）
    ・レイは列の間隔の ±15% に 5 本。重なった布やひだでは、いちばん外の面を取り、5 本の中央値を使う
    ・途切れた輪の端の列は、レイを少しずつずらして、その高さでの本当の布の端を探し、角度も端に合わせる
      （端の角度は高さを 6 つの帯に分けて決めているので、斜めに切れた端では、帯の中で数度ずれる）。
      合わせた角度は ang_over[(列, 段)] に入れて返す
    ・面に当たらなかった点は、同じ列の当たった点のずれから補う
    ・最後に、列の方向だけをなめらかにする（k_smooth。段々のフリルで列の線が階段状にならないように）"""
    import numpy as np
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    if not faces:
        return 0, {}
    try:
        tree = BVHTree.FromPolygons([Vector(p) for p in co], faces)
    except Exception:
        return 0, {}
    n1 = R.shape[1]
    far = float(np.hypot(co[:, 0] - cx, co[:, 1] - cy).max()) * 2.0 + 1.0
    hit = np.zeros(R.shape, dtype=bool)
    Rn = R.copy()
    ang_over = {}

    def cast(a, zq):
        """角度 a・高さ zq で、軸から外向きに当たる、いちばん外の面までの距離。当たらなければ None。"""
        d = Vector((math.sin(a), -math.cos(a), 0.0))
        org = Vector((cx, cy, zq))
        o2, best = org, None
        for _i in range(32):
            h = tree.ray_cast(o2, d, far)
            if h[0] is None:
                break
            best = (h[0] - org).length
            o2 = h[0] + d * 1e-4
        return best

    for c in range(K):
        for r in range(n1):
            a0, w = ang_of(c, r)
            zq = float(Z[c, r])
            edge = open_ring and c in (0, K - 1)
            if edge:
                sgn = 1.0 if c == 0 else -1.0               # 布のある側
                # 本当の端を探す: 当たるなら外へ、当たらないなら内へ、列の間隔の 4% ずつ動かす（最大 60%）
                step, f = 0.25, 0.0
                if cast(a0, zq) is not None:
                    while f > -4.0 and cast(a0 + sgn * (f - step) * w, zq) is not None:
                        f -= step
                    lo_f, hi_f = f - step, f                # lo は外れ、hi は当たり
                else:
                    while f < 4.0 and cast(a0 + sgn * (f + step) * w, zq) is None:
                        f += step
                    if f >= 4.0:
                        continue                            # この高さには、近くに布が無い
                    lo_f, hi_f = f, f + step
                for _i in range(5):                         # 端を細かく詰める
                    mid = 0.5 * (lo_f + hi_f)
                    if cast(a0 + sgn * mid * w, zq) is None:
                        lo_f = mid
                    else:
                        hi_f = mid
                a_edge = a0 + sgn * hi_f * w
                outer = [x for x in (cast(a_edge + sgn * g * w, zq) for g in (0.0, 0.25, 0.5)) if x is not None]
                if outer:
                    ang_over[(c, r)] = a_edge
            else:
                outer = [x for x in (cast(a0 + g * w, zq) for g in (-1.0, -0.5, 0.0, 0.5, 1.0)) if x is not None]
            if outer:
                Rn[c, r] = float(np.median(outer))
                hit[c, r] = True
    if not hit.any():
        return 0, {}
    # 当たらなかった点: 同じ列の当たった点のずれ（面の半径 − 元の半径）を、段の位置で補って足す
    x = np.arange(n1, dtype=float)
    for c in range(K):
        m = hit[c]
        if m.all():
            continue
        if m.any():
            Rn[c, ~m] = R[c, ~m] + np.interp(x[~m], x[m], (Rn[c] - R[c])[m])
    # 列の方向だけ、なめらかな曲線（上端と裾はそのまま、間を 3 次式）に寄せる
    k = min(1.0, max(0.0, float(k_smooth)))
    if k > 0.0 and n1 >= 4:
        xs = np.linspace(0.0, 1.0, n1)
        lin = Rn[:, :1] * (1.0 - xs)[None, :] + Rn[:, -1:] * xs[None, :]
        G = np.stack([xs * (1.0 - xs), xs * xs * (1.0 - xs)], axis=1)
        coef = np.linalg.lstsq(G, (Rn - lin).T, rcond=None)[0]
        Rn = Rn * (1.0 - k) + (lin + (G @ coef).T) * k
    R[:] = Rn
    return int(hit.sum()), ang_over


def _ab_skirt(co, area, adj, s, height, base, log, center=None, cloth=False, faces=None):
    """スカート（輪）。必ず格子になるように並べる。
    布（cloth=True）: 筒になっていない 1 枚の布（前掛け・垂れ布・マントなど）。軸の中心は体の中心（center）にして、
    布のある角度だけに、両端を含めて列を並べる（いつも開いた輪として扱う）。ケージは板（格子の面）になる。

    ・軸は真上向き。中心は、上のほう 3 割の頂点の重心
    ・列は、真上から見て等間隔の角度に固定する（列どうしが交わらない）
    ・列ごとに、軸からの距離と高さの平面で「上端からの距離」を測り、上端 0〜裾 1 の位置を決める
      （面のつながりは使わないので、ばらばらのパーツや段々のフリルでも同じように測れる）
    ・列に沿って等間隔に取り直し、隣の列と少しならす
    戻り値: (chains, {})。ウェイトは、この格子（ケージ）を基準に別の処理で決める"""
    import numpy as np
    z = co[:, 2]
    ztop, zmin = float(z.max()), float(z.min())
    H = ztop - zmin
    if H < 1e-6:
        return [], {}
    topm = z >= ztop - 0.3 * H
    wt = area[topm]
    if center is not None:
        cx, cy = float(center[0]), float(center[1])
    else:
        cx = float((co[topm, 0] * wt).sum() / wt.sum())
        cy = float((co[topm, 1] * wt).sum() / wt.sum())
    K = max(2 if cloth else 3, int(s.ab_cols))
    dx, dy = co[:, 0] - cx, co[:, 1] - cy
    rho = np.hypot(dx, dy)
    # 角度: 正面（-Y）が 0、モデルの左（+X）へ増える。u = 列の番号（小数）
    ang = np.arctan2(dx, -dy) % (2 * math.pi)
    # 途中で途切れたスカート（前が開いたスカートなど）: 布のある所だけに、両端を含めて列を並べる。
    # 途切れた所には列（ボーン）を作らない。両端の列は、高さごとの布の端に沿わせる
    if cloth:
        gap = _ab_skirt_gap(ang, adj) or _ab_max_gap(ang)      # 布はいつも開いた輪
    else:
        gap = _ab_skirt_gap(ang, adj) if getattr(s, "ab_skirt_open", True) else None
    # 左右で分ける: 正面と真後ろに列を置かず、列の中心を半列ずらす（列 c は角度 (c+0.5)×360°/K）。
    # 列数が偶数なら、左右がちょうど同じ数の鏡写しになる
    split = gap is None and not cloth and bool(getattr(s, "ab_skirt_split", False))
    if split:
        log["split"] = 1
    if gap is None:
        u = ang / (2 * math.pi / K) - (0.5 if split else 0.0)
        fill, smooth = _ab_ring_fill, _ab_ring_smooth

        def du_of(c):
            return np.abs((u - c + K / 2.0) % K - K / 2.0)
    else:
        a_e = gap[0]
        th = (ang - a_e) % (2 * math.pi)            # 布の始まりから測った角度
        lo_f, hi_f = _ab_skirt_edges(th, z, ztop, zmin)
        lo, hi = lo_f(z), hi_f(z)
        u = np.clip((th - lo) / np.maximum(hi - lo, 1e-6), 0.0, 1.0) * (K - 1)
        fill, smooth = _ab_open_fill, _ab_open_smooth
        log["open"] = round(math.degrees(gap[1]), 1)

        def du_of(c):
            return np.abs(u - c)

    # 列ごとに測る範囲（列の番号の幅）。スカートは列の間隔の半分。
    # 布は、列が多いと範囲が細くなって頂点が足りず、段が波打つ（列数 14 で上端が布の真ん中で下がった）ので、
    # 布の幅の 6% より細くしない
    hw = max(0.5, 0.06 * (K - 1)) if cloth else 0.5
    # 列ごとの上端（高さと、軸からの距離）
    zt, rt, has = np.zeros(K), np.zeros(K), np.zeros(K, dtype=bool)
    for c in range(K):
        m = du_of(c) < hw
        if int(m.sum()) < 3:
            continue
        zc = _ab_wpct(z[m], area[m], 0.97)
        b = m & (z >= zc - 0.05 * H)
        rt[c] = float((rho[b] * area[b]).sum() / area[b].sum())
        zt[c] = zc
        has[c] = True
    if not has.any():
        return [], {}
    zt = smooth(fill(zt, has))
    rt = smooth(fill(rt, has))
    if gap is None:
        c0 = np.floor(u).astype(np.int64) % K
        f = u - np.floor(u)
        c1 = (c0 + 1) % K
    else:
        c0 = np.clip(np.floor(u).astype(np.int64), 0, K - 2)
        f = u - c0
        c1 = c0 + 1
    # 上端からの距離（軸からの距離と高さの平面で測る）→ 上端 0〜裾 1
    q = np.hypot(rho - (rt[c0] * (1 - f) + rt[c1] * f), z - (zt[c0] * (1 - f) + zt[c1] * f))
    qm = np.zeros(K)
    for c in range(K):
        m = du_of(c) < hw
        if has[c]:
            qm[c] = _ab_wpct(q[m], area[m], 0.98)
    qm = np.maximum(smooth(fill(qm, has)), 1e-9)
    t = np.clip(q / (qm[c0] * (1 - f) + qm[c1] * f), 0.0, 1.0)
    n = s.ab_rows if s.ab_rows > 0 else _ab_auto_rows(float(np.median(qm)), height, _ab_len_pct(s))
    if cloth:
        # 布: 格子の点を、布の頂点の位置そのものから局所的な直線あてはめで求める（列 u・段 t の 2 方向）。
        # 平均だけだと、端の列が布の内側へ寄る（列数 3 で布の幅の 19%）。直線あてはめなら端まで届く
        G = _ab_ll_grid(co, area, u, t, K, n, max(0.45, 0.05 * (K - 1)), max(0.35 / n, 0.05))
        # なめらかさ: 点ごとのあてはめの細かいジグザグを、隣の列・隣の段と混ぜてならす。
        # 両端の列（布の端）と、上端・裾の段の高さ方向は動かさない
        k = min(1.0, max(0.0, float(getattr(s, "ab_cage_smooth", 1.0))))
        # 列が少ないときは、隣の列が遠いので混ぜない（真ん中の列が布の外へ引っぱられる。3 列で離れが 2 倍になった）
        kc = 0.25 * k * min(1.0, max(0.0, (K - 5) / 5.0))
        if k > 0.0:
            for _it in range(3):
                if kc > 0.0:
                    for r in range(n + 1):
                        G[1:-1, r] = _ab_open_smooth(G[:, r], kc)[1:-1]
                if n >= 2:
                    for c in range(K):
                        G[c, 1:-1] = _ab_open_smooth(G[c], 0.2 * k)[1:-1]
        # 外周（上端の段・裾の段・両端の列）を、布のいちばん外の頂点に合わせる。
        # あてはめは周りの頂点との釣り合いなので、端や角では内側に入る（3 列で左上の角が 0.15 下、左右 0.08〜0.1 内側）
        u_raw = (th - lo) / np.maximum(hi - lo, 1e-6) * (K - 1)       # 布の端の外も負・K-1 超えのまま
        _ab_cloth_snap_edges(G, co, area, u_raw, t, z, K, n, H)
        chains = [dict(rows=n, pts=[G[c, r].copy() for r in range(n + 1)],
                       names=[_ab_name(base, c, r, False, _ab_naming(s)) for r in range(n)]) for c in range(K)]
        labels = _ab_col_labels([(float(G[c, 0, 0]), float(G[c, 0, 1])) for c in range(K)], _ab_naming(s), H)
        if labels:
            for c, ch in enumerate(chains):
                ch["names"] = [_ab_name(base, c, r, False, _ab_naming(s), labels[c]) for r in range(n)]
        log["islands"] = 1
        return chains, {}
    prof = np.stack([rho, z], axis=1)
    R, Z = np.zeros((K, n + 1)), np.zeros((K, n + 1))
    for c in range(K):
        extra = (du_of(c) / 0.5) ** 2
        pts = np.array([[rt[c], zt[c]]] + [list(_ab_fit(prof, area, t - r / n, 0.25 / n, extra)) for r in range(1, n + 1)])
        if n >= 2:
            pts[1:-1] = 0.25 * pts[:-2] + 0.5 * pts[1:-1] + 0.25 * pts[2:]
        # 列に沿って等間隔に取り直す（頂点の少ないメッシュで、段が一か所に固まらないように）
        seg = np.maximum(np.linalg.norm(np.diff(pts, axis=0), axis=1), 1e-9)
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        if cum[-1] > 1e-6 * H:
            tg = np.linspace(0.0, cum[-1], n + 1)
            R[c] = np.interp(tg, cum, pts[:, 0])
            Z[c] = np.interp(tg, cum, pts[:, 1])
        else:
            R[c] = pts[0, 0]
            Z[c] = pts[0, 1] - np.arange(n + 1) * (H / n)
    for r in range(n + 1):
        R[:, r] = smooth(R[:, r])
        Z[:, r] = smooth(Z[:, r])
    # ガタつきをならす（なめらかさ 0〜1）。段々のフリルやパーツの継ぎ目を拾うと、列の線が階段状に波打つため
    k = min(1.0, max(0.0, float(getattr(s, "ab_cage_smooth", 1.0))))
    if k > 0.0:
        x = np.linspace(0.0, 1.0, n + 1)
        for arr in (R, Z):
            if gap is None:
                # 輪の方向: ゆるやかな変化（平行移動・傾き・だ円）だけを残す
                F = np.fft.rfft(arr, axis=0)
                F[(3 if K >= 6 else 2):] = 0.0
                arr[:] = arr * (1.0 - k) + np.fft.irfft(F, n=K, axis=0) * k
            elif K >= 4:
                # 開いた輪の方向: 列の並びに沿って、なめらかな曲線（3 次式まで）にする
                xs = np.linspace(-1.0, 1.0, K)
                V = np.vander(xs, min(3, K - 2) + 1)
                coef = np.linalg.lstsq(V, arr, rcond=None)[0]
                arr[:] = arr * (1.0 - k) + (V @ coef) * k
            # 列の方向: 上端と裾はそのままにして、間をなめらかな曲線（3 次式）にする
            if n >= 3:
                lin = arr[:, :1] * (1.0 - x)[None, :] + arr[:, -1:] * x[None, :]
                G = np.stack([x * (1.0 - x), x * x * (1.0 - x)], axis=1)
                coef = np.linalg.lstsq(G, (arr - lin).T, rcond=None)[0]
                arr[:] = arr * (1.0 - k) + (lin + (G @ coef).T) * k
    R = np.maximum(R, 1e-4 * H)

    def ang_of(c, r):
        """格子の点 (列 c, 段 r) の角度と、レイをずらす幅（列の間隔の 15%）。"""
        if gap is None:
            return 2 * math.pi * (c + (0.5 if split else 0.0)) / K, 0.15 * 2 * math.pi / K
        # 開いた輪: その高さの布の端から端までを、等間隔に分ける
        zq = float(Z[c, r])
        l_, h_ = float(lo_f(zq)), float(hi_f(zq))
        return a_e + l_ + (h_ - l_) * c / (K - 1), 0.15 * (h_ - l_) / (K - 1)

    # 半径を、その角度・高さの面に合わせる（プリーツや、円から外れた形でも面に乗るように）
    if faces and getattr(s, "ab_cage_fit", True):
        nfit, ang_over = _ab_skirt_fit_surface(R, Z, ang_of, co, faces, cx, cy, K, gap is not None,
                                               getattr(s, "ab_cage_smooth", 1.0))
        if nfit:
            log["fit_surface"] = nfit
        R = np.maximum(R, 1e-4 * H)
    else:
        ang_over = {}
    chains = []
    for c in range(K):
        pts = []
        for r in range(n + 1):
            a = ang_over.get((c, r), ang_of(c, r)[0])
            pts.append(np.array([cx + R[c, r] * math.sin(a), cy - R[c, r] * math.cos(a), Z[c, r]]))
        chains.append(dict(rows=n, pts=pts, names=[_ab_name(base, c, r, False, _ab_naming(s)) for r in range(n)]))
    # 名前（L/R の接尾詞の設定どおり）。ボーンはケージを読んで作るので、ここは解析の表示用
    labels = _ab_col_labels([(float(ch["pts"][0][0]), float(ch["pts"][0][1])) for ch in chains], _ab_naming(s), H)
    if labels:
        for c, ch in enumerate(chains):
            ch["names"] = [_ab_name(base, c, r, False, _ab_naming(s), labels[c]) for r in range(n)]
    log["islands"] = 1
    return chains, {}


def _ab_select_bones(arm, names):
    """作ったボーンだけを選んだ状態にする（Blender 5 はポーズボーン、4.x はボーンの select）。"""
    want = set(names)
    for pb in arm.pose.bones:
        try:
            if hasattr(pb, "select"):
                pb.select = pb.name in want
            else:
                pb.bone.select = pb.name in want
        except Exception:
            pass


def _ab_armature_of(obj):
    """メッシュのアーマチュア（モディファイアーか、MMD モデルのもの）。無ければ None。"""
    arm = obj.find_armature()
    if arm is None:
        model_mod, _rb, _mo = _import_mmd_tools_api()
        root = _find_root(obj)
        if model_mod is not None and root is not None:
            arm = model_mod.FnModel.find_armature_object(root)
    return arm


def _ab_gather_targets(context):
    """作成の対象にするメッシュと、その選んでいる頂点を集める。オブジェクトモードへ切り替える。
    編集モードなら編集中のメッシュ全部、オブジェクトモードなら選択中のメッシュ全部（アクティブなメッシュは必ず含める）。
    アクティブなメッシュと同じアーマチュアのものだけを使う。
    戻り値: dict(targets=[(obj, [頂点番号])], arm, active, was_edit, skipped=外した数) か dict(error=文)"""
    ao = context.active_object
    if ao is None or ao.type != "MESH" or _ab_cage_from(ao) is not None:
        return dict(error="モデルのメッシュを選び、編集モードで頂点を選んでから押してください")
    was_edit = ao.mode == "EDIT"
    try:
        if was_edit:
            cand = [o for o in context.objects_in_mode_unique_data if o.type == "MESH"]
        else:
            cand = [o for o in context.selected_objects if o.type == "MESH"]
    except Exception:
        cand = []
    objs, seen = [], set()
    for o in [ao] + list(cand):
        key = o.data.as_pointer()
        if key in seen or _ab_cage_from(o) is not None:
            continue                        # 同じメッシュを共有するものは 1 回だけ。ケージやハンドルは対象にしない
        seen.add(key)
        objs.append(o)
    arm = _ab_armature_of(ao)
    if arm is None:
        return dict(error="このメッシュのアーマチュアが見つかりません")
    same = [o for o in objs if _ab_armature_of(o) == arm]
    if context.object is not None and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")      # 編集中の選択を確定させる
    targets = []
    for o in same:
        sel = [v.index for v in o.data.vertices if v.select and not v.hide]
        if sel:
            targets.append((o, sel))
    if not targets:
        return dict(error="頂点が選ばれていません（編集モードで頂点を選んでください）")
    return dict(targets=targets, arm=arm, active=ao, was_edit=was_edit, skipped=len(objs) - len(same))


_AB_LEG_NAMES = ("足_L", "足_R", "左足", "右足", "足D_L", "足D_R", "左足D", "右足D")


def _ab_start_need(arm):
    """スカート・布の物理を始めるべき高さ（アーマチュアの空間の Z）を返す。足のボーンが無ければ None。
    物理の講座「物理設定ミスや傾向と対策」: しゃがんだ時の太もも貫通は、物理の始まりを足剛体より高くするだけで大抵解決する。
    しゃがむと太ももは足の付け根を中心に前へ倒れるので、太ももの剛体の上面＝足の付け根の高さ＋太ももの半径。
    半径は足の基礎剛体（球・カプセル）から取り、無ければ身長の 4.5%。
    戻り値: dict(need=高さ, hip=足の付け根, knee=ひざ, r=半径)"""
    bones = arm.data.bones
    legs = [bones[n] for n in _AB_LEG_NAMES if n in bones]
    if not legs:
        return None
    hip = max(b.head_local.z for b in legs)
    knee = min(b.tail_local.z for b in legs)
    zs = [b.head_local.z for b in bones] + [b.tail_local.z for b in bones]
    height = max(1e-6, max(zs) - min(zs))
    r = 0.0
    root = arm.parent
    if root is not None:
        names = {b.name for b in legs}
        stack = list(root.children)
        while stack:
            o = stack.pop()
            stack.extend(o.children)
            try:
                if o.mmd_type == "RIGID_BODY" and o.mmd_rigid.bone in names and o.mmd_rigid.shape in ("SPHERE", "CAPSULE"):
                    # 「貫通を直す」で細くなっていても、最初の太さで測る
                    ref = o.get("mmd_pbe_size0")
                    r = max(r, float(ref[0]) if ref is not None and len(ref) else 0.0, float(o.mmd_rigid.size[0]))
            except Exception:
                pass
    if r <= 0.0:
        r = height * 0.045
    return dict(need=hip + r, hip=hip, knee=knee, r=r)


def _ab_start_fix(targets, arm, s):
    """スカート・布の対象の上端が、太ももの剛体の上面より低ければ、つながっている上の頂点を対象に足す。
    足すのは、いまの上端より上・必要な高さ以下で、選んだ頂点の上端あたりの横の範囲に収まり、辺でつながっている頂点だけ
    （ワンピースのように体までつながったメッシュで、腰まわり全部へ広がらないように）。
    設定 ab_start_extend がオフなら足さずに、足りないことだけを返す。
    戻り値: (targets, info)。info は None（対象外）か dict(need, top0, top1, added, short)"""
    if getattr(s, "ab_mode", "") not in ("SKIRT", "CLOTH"):
        return targets, None
    need = _ab_start_need(arm)
    if need is None:
        return targets, None
    Mi = arm.matrix_world.inverted()
    top0 = None
    per = []
    for obj, sel in targets:
        M = Mi @ obj.matrix_world
        co = [M @ v.co for v in obj.data.vertices]
        per.append((obj, sel, co))
        if sel:
            t = max(co[i].z for i in sel)
            top0 = t if top0 is None else max(top0, t)
    zs = [b.head_local.z for b in arm.data.bones] + [b.tail_local.z for b in arm.data.bones]
    height = max(1e-6, max(zs) - min(zs))
    eps = height * 0.003
    # 足のあたりから下がっている布だけ（上端がひざより上で、必要な高さより下）
    if top0 is None or top0 >= need["need"] - eps or top0 <= need["knee"]:
        return targets, None
    info = dict(need=need["need"], top0=top0, top1=top0, added=0, short=True)
    if not getattr(s, "ab_start_extend", True):
        return targets, info
    out = []
    top1 = top0
    for obj, sel, co in per:
        me = obj.data
        selset = set(sel)
        if not sel:
            out.append((obj, sel))
            continue
        zmax = max(co[i].z for i in sel)
        zmin = min(co[i].z for i in sel)
        band = [i for i in sel if co[i].z >= zmax - max(eps * 4.0, (zmax - zmin) * 0.15)]
        pad = height * 0.02
        x0, x1 = min(co[i].x for i in band) - pad, max(co[i].x for i in band) + pad
        y0, y1 = min(co[i].y for i in band) - pad, max(co[i].y for i in band) + pad
        adj = {}
        for e in me.edges:
            a, b = e.vertices
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
        seen = set(selset)
        st = list(band)
        new = []
        while st:
            x = st.pop()
            for y in adj.get(x, ()):
                if y in seen or me.vertices[y].hide:
                    continue
                p = co[y]
                if p.z < zmax - eps * 2.0 or p.z > need["need"] + eps:
                    continue
                if not (x0 <= p.x <= x1 and y0 <= p.y <= y1):
                    continue
                seen.add(y)
                new.append(y)
                st.append(y)
        if new:
            for i in new:
                me.vertices[i].select = True
            top1 = max(top1, max(co[i].z for i in new))
            info["added"] += len(new)
            out.append((obj, sorted(seen)))
        else:
            out.append((obj, sel))
    info["top1"] = top1
    info["short"] = top1 < need["need"] - height * 0.01
    return out, info


def _ab_start_text(info):
    """開始位置の結果を、報告の文にする。"""
    if not info:
        return ""
    t = ""
    if info["added"]:
        t += "（開始位置を太ももの上まで広げました: 頂点 +%d 個、上端 %.2f → %.2f）" % (info["added"], info["top0"], info["top1"])
    if info["short"]:
        t += ("。注意: 開始位置（上端 %.2f）が、太ももの剛体の上面（%.2f）より低いです。足を上げると貫通しやすいので、"
              "もっと上の頂点も選んでください" % (info["top1"], info["need"]))
    return t


def _ab_restore_targets(context, objs, active, mode):
    """複数の対象を選び直して、元のモードへ戻す（編集モードなら、全部まとめて編集モードになる）。"""
    try:
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in context.view_layer.objects:
            try:
                o.select_set(False)
            except Exception:
                pass
        for o in objs:
            try:
                o.select_set(True)
            except Exception:
                pass
        context.view_layer.objects.active = active
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)
    except Exception:
        pass
    _ab_lock_watch(context.scene)


def _ab_bridge_islands(co, adj, reach):
    """近くにある別のかたまりどうしを、見えない辺でつなぐ。つないだ数を返す。
    頂点どうしの近さで探すと、頂点の細かいかたまり（鎖の輪）では同じかたまりの頂点ばかり見つかるので、
    かたまりの中心と大きさで近さを見て、いちばん近い頂点どうしを結ぶ。"""
    import numpy as np
    from mathutils import kdtree
    comps = _ab_islands(adj)
    if len(comps) < 2:
        return 0
    cen = np.array([co[c].mean(axis=0) for c in comps])
    rad = np.array([float(np.linalg.norm(co[c] - cen[i], axis=1).max()) for i, c in enumerate(comps)])
    kd = kdtree.KDTree(len(comps))
    for i in range(len(comps)):
        kd.insert(Vector(cen[i]), i)
    kd.balance()
    rmax = float(rad.max())
    made = 0
    for i, ci in enumerate(comps):
        for _p, j, d in kd.find_range(Vector(cen[i]), float(rad[i]) + rmax + reach):
            if j <= i or d - rad[i] - rad[j] > reach:
                continue
            cj = comps[j]
            a = ci[int(np.argmin(np.linalg.norm(co[ci] - cen[j], axis=1)))]
            b = cj[int(np.argmin(np.linalg.norm(co[cj] - co[a], axis=1)))]
            a = ci[int(np.argmin(np.linalg.norm(co[ci] - co[b], axis=1)))]
            w = max(float(np.linalg.norm(co[a] - co[b])), 1e-6)
            adj[a].append((b, w))
            adj[b].append((a, w))
            made += 1
    return made


def _ab_touch_index(arm, exclude):
    """このアーマチュアで変形するメッシュの頂点（アーマチュアの空間）。exclude = {(オブジェクト名, 頂点番号)} は入れない。
    戻り値: (位置 N×3, [(オブジェクト, 頂点番号)])。ケージ・ハンドル・剛体は入れない。"""
    import numpy as np
    Mi = arm.matrix_world.inverted()
    pos, refs = [], []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.data is None or _AB_CAGE_KEY in ob or _AB_HANDLE_KEY in ob:
            continue
        try:
            if not (ob.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers)):
                continue
        except Exception:
            continue
        me = ob.data
        nv = len(me.vertices)
        if nv == 0:
            continue
        c = np.empty(nv * 3)
        me.vertices.foreach_get("co", c)
        Mx = np.array([list(r) for r in (Mi @ ob.matrix_world)])
        c = c.reshape(-1, 3) @ Mx[:3, :3].T + Mx[:3, 3]
        keep = [i for i in range(nv) if (ob.name, i) not in exclude] if exclude else list(range(nv))
        if not keep:
            continue
        pos.append(c[keep])
        refs += [(ob, i) for i in keep]
    if not pos:
        return None, []
    return np.concatenate(pos), refs


def _ab_touch_parent(arm, index, p, height, skip=(), own=""):
    """点 p（房の根元、アーマチュアの空間）が触れている物のボーン。見つからなければ空文字。
    ・p のすぐそばにある、ほかのメッシュの頂点のウェイトで決める（近いほど重く数える）
      スカートの裾から垂れ下がる部品なら、裾の頂点のウェイト＝裾のボーンになる
    ・skip のボーン（作り直すボーン・これから作るボーン）は数えない
    ・見つかったボーンの「根元のほう」に p があるとき（となりの房の付け根どうしが触れているだけ）は使わない
    ・own（選んだ頂点のいまのウェイトでいちばん多いボーン）があって、見つかったボーンがその子孫でなければ使わない
      （髪を頭のウェイトのまま選んだときに、となりの房のボーンが親にならないように）"""
    import numpy as np
    pos, refs = index
    if pos is None or not len(pos):
        return ""
    pp = np.array(tuple(p), dtype=float)
    d = np.sqrt(((pos - pp) ** 2).sum(axis=1))
    k = np.argsort(d)[:24]
    dmin = float(d[k[0]])
    if dmin > 0.05 * height:
        return ""                           # 何にも触れていない
    lim = max(1.5 * dmin, 0.01 * height)
    bones = arm.data.bones
    vote = {}
    gcache = {}
    for i in k:
        if d[i] > lim:
            break
        ob, vi = refs[int(i)]
        gn = gcache.get(ob.name)
        if gn is None:
            gn = gcache[ob.name] = {g.index: g.name for g in ob.vertex_groups}
        for g in ob.data.vertices[vi].groups:
            nm = gn.get(g.group)
            if not nm or g.weight <= 0.0 or nm in skip or nm not in bones or nm.startswith(("_dummy_", "_shadow_")):
                continue
            vote[nm] = vote.get(nm, 0.0) + g.weight / (float(d[i]) + 0.002 * height)
    if not vote:
        return ""
    best = max(vote, key=vote.get)
    b = bones[best]
    ax = b.tail_local - b.head_local
    if ax.length_squared > 1e-12:
        t = (Vector(tuple(pp)) - b.head_local).dot(ax) / ax.length_squared
        if t < 0.3:
            return ""                       # そのボーンの付け根に触れているだけ（となりの房の根元など）
    if own and own in bones and own != best:
        q = b.parent
        while q is not None and q.name != own:
            q = q.parent
        if q is None:
            return ""                       # 自分のウェイトのボーンの子孫ではない
    return best


def _ab_touch_parent_same(arm, index, objs, p, nxt, height, skip=()):
    """布の列の根元 p の親（nxt = その列の 2 つ目の関節）。
    ・列をさかのぼる向き（nxt → p の先）にある頂点だけを数える。横にある頂点（となりの枝の付け根）は数えない
    ・まず同じメッシュの選んでいない頂点（枝分かれする前の部分）から探し、
      見つからなければ、ほかのメッシュも含めて探す（となりの服の頂点に引っぱられないように）"""
    import numpy as np
    pos, refs = index
    if pos is None or not len(pos):
        return ""
    pp = np.array(tuple(p), dtype=float)
    up = pp - np.array(tuple(nxt), dtype=float)
    ln = float(np.linalg.norm(up))
    rel = pos - pp
    dist = np.sqrt((rel ** 2).sum(axis=1))
    if ln > 1e-9:
        # 根元から見て、列をさかのぼる向きから 70° 以内（すぐそばの頂点は向きを問わない）
        ok = ((rel @ (up / ln)) >= 0.34 * dist) | (dist < 0.002 * height)
    else:
        ok = np.ones(len(pos), dtype=bool)
    skips = [set(skip)]
    if abs(pp[0]) > 0.002 * height:
        # 根元が左右どちらかにあるなら、真ん中を越えた反対側の頂点と、反対側だけにあるボーンは使わない
        # （真ん中の継ぎ目では左右のボーンのウェイトが混ざっているので、左の枝が右のボーンにつながらないように）
        sg = float(np.sign(pp[0]))
        tol = 0.002 * height
        ok &= pos[:, 0] * sg >= -tol
        other = {b.name for b in arm.data.bones if max(b.head_local.x * sg, b.tail_local.x * sg) < -tol}
        skips = [set(skip) | other, set(skip)]
    same = np.array([ob.name in objs for ob, _vi in refs], dtype=bool)
    for sk in skips:
        for mask in (ok & same, ok):
            keep = np.nonzero(mask)[0]
            if len(keep):
                par = _ab_touch_parent(arm, (pos[keep], [refs[int(k)] for k in keep]), p, height, sk, "")
                if par:
                    return par
    return ""


def _ab_analyze(context, targets, arm, s):
    """対象 [(メッシュ, [頂点番号])] から、ボーンの列と関節の位置、頂点ごとの受け持ちを求める（何も書き換えない）。
    複数のメッシュは、アーマチュアの空間でひとまとめにして扱う（通し番号 → owner で元のメッシュと頂点へ戻せる）。
    戻り値: dict(chains, vert, targets, owner, old, bone_names, height, log, parent, base) か dict(error=文)"""
    import numpy as np
    log = {}
    tg = []
    for obj, sel in targets:
        sel = sorted(set(int(i) for i in sel))
        if sel:
            tg.append((obj, sel))
    n = sum(len(sl) for _o, sl in tg)
    if n < 3:
        return dict(error="頂点を 3 個以上選んでください")
    co = np.empty((n, 3))
    adj = [[] for _ in range(n)]
    area = np.full(n, 1e-9)
    faces = []                              # 選んだ頂点だけでできた面（通し番号）。スカートのケージを面に合わせるのに使う
    old = {}
    owner = []                              # 通し番号 → (対象の番号, 頂点番号)
    bone_names = {b.name for b in arm.data.bones}
    Mi = arm.matrix_world.inverted()
    off = 0
    for ti, (obj, sel) in enumerate(tg):
        me = obj.data
        local = {v: off + k for k, v in enumerate(sel)}
        # 座標はアーマチュアの空間で持つ
        co_all = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co_all)
        M = np.array([list(r) for r in (Mi @ obj.matrix_world)])
        co[off:off + len(sel)] = co_all.reshape(-1, 3)[sel] @ M[:3, :3].T + M[:3, 3]
        # 選んだ頂点どうしを結ぶ辺
        ev = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ev)
        for a, b in ev.reshape(-1, 2):
            ia, ib = local.get(int(a)), local.get(int(b))
            if ia is not None and ib is not None:
                w = float(np.linalg.norm(co[ia] - co[ib]))
                adj[ia].append((ib, w))
                adj[ib].append((ia, w))
        # 頂点の受け持つ面積（頂点の密度が片寄っていても、輪切りの中心がずれないように）。
        # メッシュごとに拡大率が違っても比べられるよう、アーマチュアの空間の面積にそろえる
        sc = abs(float(np.linalg.det(M[:3, :3]))) ** (2.0 / 3.0)
        for p in me.polygons:
            vs = [local.get(v) for v in p.vertices]
            if all(v is not None for v in vs):
                a = p.area * sc / len(vs)
                for v in vs:
                    area[v] += a
                faces.append(tuple(vs))
        # いまのウェイト（アーマチュアのボーンと同じ名前の頂点グループだけ。ほかの頂点グループには触らない）
        gname = {g.index: g.name for g in obj.vertex_groups}
        for v in sel:
            d = {}
            for g in me.vertices[v].groups:
                nm = gname.get(g.group)
                if nm in bone_names and g.weight > 0.0:
                    d[nm] = d.get(nm, 0.0) + g.weight
            tot = sum(d.values())
            old[local[v]] = {k: w / tot for k, w in d.items()} if tot > 0 else {}
        owner += [(ti, v) for v in sel]
        off += len(sel)
    if area.max() <= 1e-8:
        area[:] = 1.0
    zs = [b.head_local.z for b in arm.data.bones] + [b.tail_local.z for b in arm.data.bones]
    height = max(1e-6, max(zs) - min(zs))
    # 房をまとめる: 近くにある別のアイランドどうしを見えない辺でつなぎ、1 本の房として扱う
    # （髪の束は、板ポリや細い房がたくさん重なってできていることが多い。別のオブジェクトどうしでもつながる）
    if s.ab_mode == "CHAIN":
        # 鎖は、輪（細かい頂点のかたまり）がたくさん並んでいる。かたまりの中心と大きさで近さを見てつなぐ
        _ab_bridge_islands(co, adj, height * s.ab_merge_pct / 100.0)
    if s.ab_mode == "STRAND" and s.ab_merge:
        from mathutils import kdtree
        comp_of = [0] * n
        for ci, comp in enumerate(_ab_islands(adj)):
            for i in comp:
                comp_of[i] = ci
        kd = kdtree.KDTree(n)
        for i in range(n):
            kd.insert(Vector(co[i]), i)
        kd.balance()
        reach = height * s.ab_merge_pct / 100.0
        for i in range(n):
            for _p, j, d in kd.find_n(Vector(co[i]), 12):
                if j > i and d <= reach and comp_of[j] != comp_of[i]:
                    w = max(d, 1e-6)
                    adj[i].append((j, w))
                    adj[j].append((i, w))

    def dominant(indices):
        acc = {}
        for i in indices:
            for k, w in old[i].items():
                acc[k] = acc.get(k, 0.0) + w
        return max(acc, key=acc.get) if acc else ""

    parent_all = s.ab_parent if s.ab_parent in bone_names else dominant(range(n))
    touch = (s.ab_mode == "STRAND" and s.ab_parent not in bone_names and getattr(s, "ab_parent_touch", True))
    # 布: 列ごとに、根元の近くのボーンを親にする（枝分かれした布の枝を、分かれる前の部分のボーンにつなぐ）
    cloth_touch = (s.ab_mode == "CLOTH" and s.ab_parent not in bone_names and getattr(s, "ab_cloth_touch", False))
    if not parent_all and not touch and not cloth_touch:
        return dict(error="親ボーンを決められません（「親ボーン」を指定してください）")
    base = (s.ab_name or "").strip() or "物理"

    if s.ab_mode == "CHAIN":
        # チェーン（両端固定）: 中心線と、両端それぞれの親ボーンを決める
        line, t = _ab_chain_line(co, area, adj)
        if line is None:
            return dict(error=t)
        pa = s.ab_parent if s.ab_parent in bone_names else (dominant([i for i in range(n) if t[i] < 0.15]) or parent_all)
        pb = s.ab_parent_b if s.ab_parent_b in bone_names else (dominant([i for i in range(n) if t[i] > 0.85]) or parent_all)
        return dict(kind="CHAIN", line=line, t=t, targets=tg, owner=owner, old=old, bone_names=bone_names,
                    height=height, log=log, parent=pa, parents=(pa, pb), base=base)

    if s.ab_mode in ("SKIRT", "CLOTH"):
        center = None
        if s.ab_mode == "CLOTH":
            # 布: 体の中心（下半身、無ければ親ボーン）を軸にする。布の上では角度が測れないため
            cb = arm.data.bones.get("下半身") or arm.data.bones.get(parent_all)
            if cb is not None:
                center = (cb.head_local.x, cb.head_local.y)
            else:
                center = (0.0, 0.0)
        chains, vert = _ab_skirt(co, area, adj, s, height, base, log, center=center, cloth=s.ab_mode == "CLOTH",
                                 faces=faces)
        if cloth_touch and chains:
            # 列の根元ごとに、選んでいない頂点のウェイトから親を探す（ボーンを作るときにケージの根元で決め直す）
            index = _ab_touch_index(arm, {(tg[ti][0].name, v) for ti, v in owner})
            skip = {nm for c in chains for nm in c["names"]}
            got = []
            for c in chains:
                par = _ab_touch_parent_same(arm, index, {o.name for o, _sl in tg}, c["pts"][0], c["pts"][1],
                                            height, skip)
                if par:
                    got.append(par)
            log["touch"] = got
            if not parent_all:
                parent_all = max(set(got), key=got.count) if got else ""
            if not parent_all:
                return dict(error="親ボーンを決められません（列の根元の近くにボーンのウェイトがありません。「親ボーン」を指定してください）")
        for c in chains:
            c["parent"] = parent_all
    else:
        cur = arm.matrix_world.inverted() @ context.scene.cursor.location

        def seed_of(comp):
            # 根元側の頂点（先端は、ここから面に沿って一番遠い頂点）
            if s.ab_root == "TOP":
                return max(comp, key=lambda i: co[i][2])
            if s.ab_root == "CURSOR":
                return min(comp, key=lambda i: (Vector(co[i]) - cur).length_squared)
            par = s.ab_parent if s.ab_parent in bone_names else (dominant(comp) or parent_all)
            if par not in bone_names:
                return max(comp, key=lambda i: co[i][2])        # 親が分からない（ウェイトが無い）ときは、一番上を根元に
            b = arm.data.bones[par]
            h, tl = b.head_local, b.tail_local
            ax = tl - h
            l2 = max(1e-12, ax.length_squared)

            def dist(i):
                p = Vector(co[i])
                k = max(0.0, min(1.0, (p - h).dot(ax) / l2))
                return (p - (h + ax * k)).length_squared
            return min(comp, key=dist)

        chains, vert = _ab_strands(co, area, adj, seed_of, s, height, base, log)
        index = None
        if touch and chains:
            # 根元が触れている物のボーンを親にする（選んだ頂点そのものは探さない）
            index = _ab_touch_index(arm, {(tg[ti][0].name, v) for ti, v in owner})
            skip = {nm for c in chains for nm in c["names"]}
        for c in chains:
            own = dominant(c["comp"])
            par = ""
            if s.ab_parent in bone_names:
                par = s.ab_parent
            elif index is not None:
                par = _ab_touch_parent(arm, index, c["pts"][0], height, skip, own)
                if par:
                    log.setdefault("touch", []).append(par)
                    c["touch"] = True
            c["parent"] = par or own or parent_all
        if touch and chains:
            got = [c["parent"] for c in chains if c["parent"]]
            if not parent_all:
                parent_all = max(set(got), key=got.count) if got else ""
            if any(not c["parent"] for c in chains) or not parent_all:
                return dict(error="親ボーンを決められません（根元が何にも触れていません。「親ボーン」を指定してください）")
    if not chains:
        return dict(error="ボーンを作れる形が見つかりません（つながった頂点を選んでください）")
    if s.ab_mode == "STRAND" and len({c["parent"] for c in chains}) == 1:
        parent_all = chains[0]["parent"]            # 房が全部同じ親なら、ケージにもそれを持たせる
    return dict(chains=chains, vert=vert, targets=tg, owner=owner, old=old, bone_names=bone_names, height=height,
                log=log, parent=parent_all, base=base, touch=bool(touch), cloth=s.ab_mode == "CLOTH")


class _AbOverride:
    """設定（scene.mmd_pbe）の一部の値だけを差し替えて見せる入れ物。読むときは差し替えた値を、
    ほかの項目と書き込みは元の設定へ回す（シーンの設定そのものは変えない）。"""

    def __init__(self, s, **kw):
        object.__setattr__(self, "_s", s)
        object.__setattr__(self, "_kw", kw)

    def __getattr__(self, name):
        kw = object.__getattribute__(self, "_kw")
        if name in kw:
            return kw[name]
        return getattr(object.__getattribute__(self, "_s"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_s"), name, value)


def _ab_branch_split(targets, arm, H_root=None):
    """布が途中で枝分かれしているかを調べる。
    上から高さを下げながら水平に切り、切った所より下が、十分に長い 2 つ以上のかたまりに分かれる一番上の高さを探す。
    ・近い頂点どうし（別のアイランド・別のオブジェクト）も、つながっているとみなす（重ねた板でも分かれ目を見つけられるように）
    ・枝は、全体の高さ（H_root）の 2 割以上の長さと、頂点の 1 割以上があるものだけ（裾の小さな切れ込みは枝にしない）
    ・分かれる前の部分（幹）にも、高さの 1 割以上と頂点の 5% 以上が要る
    戻り値: None か dict(trunk=[(メッシュ, [頂点番号])], branches=[[(メッシュ, [頂点番号])], ...], cut=高さ)"""
    import numpy as np
    from mathutils import kdtree
    Mi = arm.matrix_world.inverted()
    co, owner, local = [], [], {}
    for ti, (obj, sel) in enumerate(targets):
        me = obj.data
        M = Mi @ obj.matrix_world
        for v in sel:
            local[(ti, v)] = len(co)
            co.append(tuple(M @ me.vertices[v].co))
            owner.append((ti, v))
    n = len(co)
    if n < 60:
        return None
    P = np.array(co)
    zmin, zmax = float(P[:, 2].min()), float(P[:, 2].max())
    H = zmax - zmin
    if H <= 1e-6:
        return None
    H_root = H_root or H
    adj = [[] for _ in range(n)]
    for ti, (obj, sel) in enumerate(targets):
        for e in obj.data.edges:
            a, b = local.get((ti, e.vertices[0])), local.get((ti, e.vertices[1]))
            if a is not None and b is not None:
                adj[a].append(b)
                adj[b].append(a)
    # 近い頂点どうしをつなぐ（重なった板・別オブジェクト）。高さの 0.5% 以内
    kd = kdtree.KDTree(n)
    for i, p in enumerate(co):
        kd.insert(p, i)
    kd.balance()
    reach = 0.005 * H_root
    for i, p in enumerate(co):
        for _q, j, _d in kd.find_range(p, reach):
            if j > i:
                adj[i].append(j)
                adj[j].append(i)

    def comps(mask):
        seen = np.zeros(n, dtype=bool)
        out = []
        for v in range(n):
            if not mask[v] or seen[v]:
                continue
            st, c = [v], []
            seen[v] = True
            while st:
                x = st.pop()
                c.append(x)
                for y in adj[x]:
                    if mask[y] and not seen[y]:
                        seen[y] = True
                        st.append(y)
            out.append(c)
        return out

    def big(c):
        z = P[c, 2]
        return len(c) >= max(15, 0.1 * n) and float(z.max() - z.min()) >= 0.2 * H_root

    # 選んだ頂点が、もともと離れた 2 つ以上のかたまりなら、枝分かれではない（別々の布）
    if sum(1 for c in comps(np.ones(n, dtype=bool)) if len(c) >= max(15, 0.1 * n)) != 1:
        return None
    for f in np.linspace(0.92, 0.08, 85):
        z = zmin + H * float(f)
        below = P[:, 2] < z
        cs = comps(below)
        bs = [c for c in cs if big(c)]
        if len(bs) < 2:
            continue
        trunk = np.nonzero(~below)[0].tolist()
        if len(trunk) < max(15, 0.05 * n) or (zmax - z) < 0.1 * H_root:
            return None                     # 幹がほとんど無い（上の端でつながっているだけ）
        # 小さなかたまり（切れ端）は、重心がいちばん近い枝へ入れる
        groups = [list(c) for c in bs]
        cen = [P[c].mean(axis=0) for c in bs]
        for c in cs:
            if big(c):
                continue
            m = P[c].mean(axis=0)
            k = min(range(len(bs)), key=lambda q: float(((cen[q] - m) ** 2).sum()))
            groups[k] += c

        def to_targets(ids):
            per = {}
            for i in ids:
                ti, v = owner[i]
                per.setdefault(ti, []).append(v)
            return [(targets[ti][0], sorted(vs)) for ti, vs in sorted(per.items())]
        return dict(trunk=to_targets(trunk), branches=[to_targets(g) for g in groups], cut=z,
                    H=H_root, P=P, groups=groups, trunk_ids=trunk, adj=adj)
    return None


def _ab_branch_tips(P, ids, adj):
    """枝の先端（いくつかに割れていれば、割れた先ごと）。枝の上の端から面に沿って測った距離が、まわりより遠い所。
    戻り値: [位置 (Vector)]（遠い順。いちばん遠い距離の半分より近いもの、近すぎて同じ先のものは入れない）"""
    import heapq
    ids = list(ids)
    inside = set(ids)
    z = P[ids, 2]
    top = float(z.max())
    h = max(1e-6, float(z.max() - z.min()))
    dist = {}
    heap = []
    for i in ids:
        if P[i, 2] >= top - 0.05 * h:
            dist[i] = 0.0
            heap.append((0.0, i))
    heapq.heapify(heap)
    while heap:
        d, v = heapq.heappop(heap)
        if d > dist.get(v, 1e30):
            continue
        for w in adj[v]:
            if w not in inside:
                continue
            nd = d + float(((P[w] - P[v]) ** 2).sum()) ** 0.5
            if nd < dist.get(w, 1e30):
                dist[w] = nd
                heapq.heappush(heap, (nd, w))
    if not dist:
        return []
    dmax = max(dist.values())
    peaks = [v for v in dist if dist[v] >= 0.5 * dmax
             and all(dist[v] >= dist.get(w, -1.0) for w in adj[v] if w in inside)]
    peaks.sort(key=lambda v: -dist[v])
    out = []
    for v in peaks:
        p = Vector(P[v])
        if all((p - q).length > 0.15 * h for q in out):
            out.append(p)
    return out


def _ab_band_width(P, ids, top):
    """頂点 ids の、上の端（top=True）か下の端の帯（高さの 15%）の、横の幅（水平面での一番長い向きの長さ）。"""
    import numpy as np
    Q = P[ids]
    z = Q[:, 2]
    h = float(z.max() - z.min())
    m = z >= z.max() - 0.15 * h if top else z <= z.min() + 0.15 * h
    xy = Q[m][:, :2]
    if len(xy) < 2:
        return 0.0
    xy = xy - xy.mean(axis=0)
    _w, vec = np.linalg.eigh(xy.T @ xy)
    proj = xy @ vec[:, -1]
    return float(proj.max() - proj.min())


def _ab_branch_cage_data(context, targets, arm, s, sp):
    """枝分かれした布を 1 枚のケージにするための解析。
    ・幹（分かれる前）を布として解析し、列ごとの関節を決める
    ・幹の列を、下の端の関節がいちばん近い枝へ割り当てる（枝の上の端から離れた列は、幹で止める）
    ・枝は、割り当てた列の数で布として解析し、枝の列の根元を、割り当てた幹の列の下の端の関節に置き換えてつなぐ
      → 幹の列がそのまま枝へ続く（ボーンも 1 本の列として続く）
    戻り値: dict（_ab_cage_create に渡せる解析の形）＋ face_ok（面を張るか）、branches（枝ごとの列の番号） か dict(error=文)"""
    import numpy as np
    tdata = _ab_analyze(context, sp["trunk"], arm, _AbOverride(s, ab_cloth_branch=False))
    if tdata.get("error"):
        return dict(error="枝分かれする前の部分: " + tdata["error"])
    tch = tdata["chains"]
    P = sp["P"]
    H = sp["H"]
    # 枝ごとの上の端の頂点（枝の高さの上 15%）
    tops = []
    for g in sp["groups"]:
        z = P[g, 2]
        h = float(z.max() - z.min())
        tops.append(P[g][z >= z.max() - 0.15 * h])
    # 幹の列ごとに、下の端の関節から各枝の上の端までの距離
    dist = []
    for c in tch:
        b = np.array(tuple(c["pts"][-1]), dtype=float)
        dist.append([float(np.sqrt(((T[:, :2] - b[:2]) ** 2).sum(axis=1)).min()) for T in tops])
    # 列数が奇数で枝が 2 本なら、真ん中の列（両方の枝の間にいちばん近い列）は分かれ目で止め、
    # 左右の枝の一番内側の列は、どちらもその列の下の関節から始める（真ん中のボーンの子になる）
    shared = None
    if len(tch) % 2 == 1 and len(tops) == 2:
        jc = min(range(len(tch)), key=lambda j: max(dist[j]))
        if max(dist[jc]) < 0.08 * H:
            shared = jc
    assign = {}                             # 幹の列の番号 → 枝の番号
    for j in range(len(tch)):
        if j == shared:
            continue
        k = int(np.argmin(dist[j]))
        if dist[j][k] < 0.08 * H:
            assign[j] = k
    names = ["左" if float(P[g, 0].mean()) > 0 else "右" for g in sp["groups"]]
    lines = {}                              # (幹の列の番号, 枝の番号) → 枝の線（根元＝幹の列の下の関節）
    branch_cols = []                        # 枝ごとの [(幹の列の番号, 枝の番号)]（枝の中の並び順）
    for k, tg in enumerate(sp["branches"]):
        js = sorted(j for j, kk in assign.items() if kk == k) + ([shared] if shared is not None else [])
        if len(js) < 2:
            return dict(error="枝（%s）の上に、幹の列が %d 本しかありません。枝ごとに 2 列以上要るので、「列数」を増やしてください"
                        % (names[k], len(js)))
        bd = _ab_analyze(context, tg, arm, _AbOverride(s, ab_cols=len(js), ab_parent=tdata["parent"],
                                                       ab_cloth_touch=False, ab_cloth_branch=False))
        if bd.get("error"):
            return dict(error="枝（%s）: %s" % (names[k], bd["error"]))
        bch = bd["chains"]
        if len(bch) != len(js):
            return dict(error="枝（%s）の列を %d 本に分けられませんでした" % (names[k], len(js)))
        # 幹の列と枝の列を、並びの向きをそろえて組にする（枝の根元を結んだ向きに沿って並べる）
        r0, r1 = Vector(bch[0]["pts"][0]), Vector(bch[-1]["pts"][0])
        ax = r1 - r0
        ax.z = 0.0
        ts = sorted(js, key=lambda j: Vector(tch[j]["pts"][-1]).dot(ax))
        for j, bc in zip(ts, bch):
            lines[(j, k)] = [Vector(tch[j]["pts"][-1])] + [Vector(p) for p in bc["pts"][1:]]
        branch_cols.append([(j, k) for j in ts])
    # 枝の先が割れている（先端が 2 つ以上ある）なら、枝の両端の列の一番下の関節を、外側と内側の先端に合わせ、
    # 間の列は 2 つの先端を結んだ線の上に等しく並べる（列の線は、いまの終わりから先端まで延ばす）
    auto_b = max(len(v) - 1 for v in lines.values())    # 自動の段数は、延ばす前の枝の段数で数える
    adj = sp.get("adj")
    for k, cols_k in enumerate(branch_cols):
        if adj is None or len(cols_k) < 2:
            continue
        tips = _ab_branch_tips(P, sp["groups"][k], adj)
        if len(tips) < 2:
            continue
        e0, e1 = lines[cols_k[0]][-1], lines[cols_k[-1]][-1]
        axis = e1 - e0
        if axis.length < 1e-9:
            continue
        ta = min(tips, key=lambda q: (q - e0).dot(axis))
        tb = max(tips, key=lambda q: (q - e0).dot(axis))
        n_ = len(cols_k)
        for i, key in enumerate(cols_k):
            tgt = ta.lerp(tb, i / (n_ - 1))
            ln = lines[key]
            d_ = ln[-1] - ln[-2] if len(ln) >= 2 else Vector((0.0, 0.0, -1.0))
            if (tgt - ln[-1]).length < 1e-6:
                continue
            if (tgt - ln[-1]).dot(d_) < 0.0 and len(ln) > 2:
                ln[-1] = tgt                # 先端が今の終わりより手前なら、終わりを先端に置き換える
            else:
                ln.append(tgt)              # 先へ延ばす
    # 段数: 幹と枝を合わせた 1 本の列の段数（「段数」が 0 なら、自動で決まった幹と枝の段数の合計）を、
    # 幹と枝の長さの比で分け、それぞれの中は等間隔にする（幹と枝で 1 段の長さがそろう）
    trunk_line = [[Vector(p) for p in c["pts"]] for c in tch]
    lt = sum(_ab_line_len(trunk_line[j]) for j, _k in lines) / len(lines)
    lb = sum(_ab_line_len(v) for v in lines.values()) / len(lines)
    auto = max(len(c["pts"]) - 1 for c in tch) + auto_b
    n_all = max(2, int(s.ab_rows) if int(s.ab_rows) > 0 else auto)
    nt = min(n_all - 1, max(1, int(round(n_all * lt / max(1e-9, lt + lb)))))
    nb = n_all - nt
    # ケージの列: 幹の列（続く枝があれば枝まで）と、真ん中の列から分かれる枝の列
    cage_cols = []                          # dict(start=始まりの段, pts=[位置], share=最初の点を共有する列の番号)
    col_of = {}                             # (幹の列の番号, 枝の番号) → ケージの列の番号
    for j in range(len(tch)):
        pts = _ab_resample_even(trunk_line[j], nt)
        k = assign.get(j)
        if k is not None:
            pts = pts + _ab_resample_even(lines[(j, k)], nb)[1:]
            col_of[(j, k)] = j
        cage_cols.append(dict(start=0, pts=[tuple(p) for p in pts], share=None))
    if shared is not None:
        for k in range(len(tops)):
            pts = _ab_resample_even(lines[(shared, k)], nb)
            col_of[(shared, k)] = len(cage_cols)
            cage_cols.append(dict(start=nt, pts=[tuple(p) for p in pts], share=shared))
    # 面: 幹の段は、隣り合う幹の列どうし。枝の段は、同じ枝の中で隣り合う列どうし（枝と枝の間には張らない）
    faces = [(j, j + 1, 0, nt) for j in range(len(tch) - 1)]
    for cols_k in branch_cols:
        idx = [col_of[x] for x in cols_k]
        faces += [(a, b, nt, nt + nb) for a, b in zip(idx[:-1], idx[1:])]
    data = dict(tdata)
    data["chains"] = [dict(pts=c["pts"], rows=len(c["pts"]) - 1 + c["start"]) for c in cage_cols]
    data["targets"] = targets
    data["cage_cols"] = cage_cols
    data["cage_faces"] = faces
    data["branching"] = len(branch_cols)
    data["trunk_rows"] = nt
    data["trunk_cols"] = len(tch)
    data["shared"] = shared is not None
    return data


def _ab_build_branching(context, targets, arm, s, sp):
    """枝分かれした布: 幹の列が枝へ続く 1 枚のケージを内部で作り、ケージと同じ方法でボーンとウェイトを作る（ケージは残さない）。
    戻り値は _ab_build と同じ形＋ branches（枝の数）"""
    data = _ab_branch_cage_data(context, targets, arm, s, sp)
    if data.get("error"):
        return data
    cage = _ab_cage_create(context, arm, data, s)
    try:
        res = _ab_cage_build(context, cage, s)
    finally:
        cme = cage.data
        bpy.data.objects.remove(cage, do_unlink=True)
        bpy.data.meshes.remove(cme)
        _ab_coll_cleanup(context.scene)
    if res.get("error"):
        return res
    return dict(bones=res["bones"], cols=res["cols"], rows=[c["rows"] for c in data["chains"]], verts=res["verts"],
                parent=[res["parent"]], islands=1, reg=res.get("reg"), branches=data["branching"])


def _ab_build(context, targets, arm, s):
    """対象 [(メッシュ, [頂点番号])] に、ボーンの列とウェイトを付ける。オブジェクトモードで呼ぶ。
    戻り値: dict(bones=[名前], cols, rows, verts, parent) か dict(error=文)"""
    if s.ab_mode == "CLOTH" and getattr(s, "ab_cloth_branch", False):
        # 布が途中で枝分かれしていれば、幹と枝に分けて作る
        sp = _ab_branch_split(targets, arm)
        if sp is not None:
            return _ab_build_branching(context, targets, arm, s, sp)
    data = _ab_analyze(context, targets, arm, s)
    if data.get("error"):
        return data
    if data.get("kind") == "CHAIN":
        # チェーンはカーブのケージを内部で作り、ケージと同じ方法で作る（作ったケージは残さない）
        cage = _ab_chain_cage_create(context, arm, data, s)
        try:
            res = _ab_chain_build(context, cage, s)
        finally:
            cu = cage.data
            bpy.data.objects.remove(cage, do_unlink=True)
            bpy.data.curves.remove(cu)
            _ab_coll_cleanup(context.scene)
        if res.get("error"):
            return res
        return dict(bones=res["bones"], cols=2, rows=list(res["chain"]), verts=res["verts"],
                    parent=[res["parent"]], islands=1, reg=res.get("reg"))
    chains, vert, old = data["chains"], data["vert"], data["old"]
    tg, owner = data["targets"], data["owner"]
    bone_names, height, log = data["bone_names"], data["height"], data["log"]
    if s.ab_mode in ("SKIRT", "CLOTH"):
        # スカート・布は格子のケージを内部で作り、ケージと同じ方法でボーンとウェイトを作る（作ったケージは残さない）
        cage = _ab_cage_create(context, arm, data, s)
        try:
            res = _ab_cage_build(context, cage, s)
        finally:
            cme = cage.data
            bpy.data.objects.remove(cage, do_unlink=True)
            bpy.data.meshes.remove(cme)
            _ab_coll_cleanup(context.scene)
        if res.get("error"):
            return res
        return dict(bones=res["bones"], cols=res["cols"], rows=[c["rows"] for c in chains], verts=res["verts"],
                    parent=[res["parent"]], islands=1, reg=res.get("reg"))

    # --- ボーンを作る（編集モード） ---
    hidden = arm.hide_get()
    if hidden:
        arm.hide_set(False)
    for o in context.view_layer.objects:
        try:
            o.select_set(False)
        except Exception:
            pass
    arm.select_set(True)
    context.view_layer.objects.active = arm
    try:
        bpy.ops.object.mode_set(mode="EDIT")
    except Exception as e:
        return dict(error="アーマチュアを編集モードにできません: %s" % e)
    eb = arm.data.edit_bones
    eps = height * 1e-4
    for c in chains:
        prev = eb.get(c["parent"])
        real = []
        for r in range(c["rows"]):
            h = Vector(c["pts"][r])
            t = Vector(c["pts"][r + 1])
            if (t - h).length < eps:
                t = h + Vector((0.0, 0.0, -max(eps, height * 0.005)))
            b = eb.new(c["names"][r])
            b.head = h
            b.tail = t
            b.parent = prev
            # 2 段目以降は前のボーンの先につなぐ（関節の位置が同じなので、形は変わらない）
            b.use_connect = r > 0 and (Vector(prev.tail) - h).length < eps
            real.append(b.name)
            prev = b
        c["names"] = real
    bpy.ops.object.mode_set(mode="OBJECT")
    # --- MMD のボーン設定 ---
    pbs = arm.pose.bones
    nxt = max([pb.mmd_bone.bone_id for pb in pbs] + [-1]) + 1
    made = []
    for c in chains:
        par = pbs.get(c["parent"])
        for r, nm in enumerate(c["names"]):
            pb = pbs[nm]
            mb = pb.mmd_bone
            mb.name_j = nm
            mb.bone_id = nxt
            nxt += 1
            if par is not None:
                mb.transform_order = par.mmd_bone.transform_order
                mb.transform_after_dynamics = par.mmd_bone.transform_after_dynamics
            pb.lock_location = (True, True, True)       # 揺れものは回転だけ
            made.append(nm)
    for c in chains:
        for r, nm in enumerate(c["names"]):
            mb = pbs[nm].mmd_bone
            if r + 1 < len(c["names"]):
                mb.display_connection_type = "BONE"
                mb.display_connection_bone = c["names"][r + 1]
            else:
                mb.display_connection_type = "OFFSET"
    # 先ボーン（設定でオンのとき）
    tips, tips_reg = _ab_make_tips(context, arm, [c["names"] for c in chains], s)
    if hidden:
        arm.hide_set(True)

    # --- ウェイトを書く（オブジェクトモード。編集モードのまま書くと元に戻すが効かない） ---
    blend = max(0.0, float(s.ab_blend))
    final = {}
    for i, (sv, parts) in vert.items():
        w = {}
        for ci, r, x in parts:
            nm = chains[ci]["names"][r]
            w[nm] = w.get(nm, 0.0) + x
        # 根元のなじませ: 根元でいまのウェイト（無ければ親ボーン）100%、blend 段ぶん進むと 0
        wp = max(0.0, 1.0 - sv / blend) if blend > 0.0 else 0.0
        if wp > 0.0:
            ci0 = parts[0][0]
            # 触れている物から親を決めた房は、いまのウェイト（下半身など）を残さず、親のボーンへなじませる
            keep = (old[i] if (s.ab_keep_root and old[i] and not chains[ci0].get("touch"))
                    else {chains[ci0]["parent"]: 1.0})
            w = {k: x * (1.0 - wp) for k, x in w.items()}
            for k, x in keep.items():
                w[k] = w.get(k, 0.0) + x * wp
        top = sorted(w.items(), key=lambda kv: -kv[1])[:4]      # MMD は 1 頂点 4 本まで
        tot = sum(x for _k, x in top)
        final[i] = [(k, x / tot) for k, x in top if x / tot > 1e-5]
    per = {}                                # 対象の番号 → [(頂点番号, ウェイト)]
    for i, lst in final.items():
        ti, v = owner[i]
        per.setdefault(ti, []).append((v, lst))
    for ti, rows_ in per.items():
        obj = tg[ti][0]
        idx_all = [v for v, _lst in rows_]
        for g in obj.vertex_groups:
            if g.name in bone_names:
                g.remove(idx_all)
        groups = {}
        for v, lst in rows_:
            for k, x in lst:
                g = groups.get(k)
                if g is None:
                    g = obj.vertex_groups.get(k) or obj.vertex_groups.new(name=k)
                    groups[k] = g
                g.add([v], x, "REPLACE")
        obj.data.update()
    _ab_select_bones(arm, made + tips)
    try:
        reg = _ab_register_bones(arm, made + tips_reg, s, data["base"])
    except Exception:
        reg = None
    try:
        _rebuild_pmxe_bones(context)
    except Exception:
        pass
    made = made + tips
    return dict(bones=made, cols=len(chains), tips=len(tips), rows=[c["rows"] for c in chains], verts=len(final),
                parent=sorted({c["parent"] for c in chains}), islands=log.get("islands", 0), reg=reg)


# ---------------------------------------------------------------------
# ケージ（ワイヤー）: 関節の位置に頂点を置いたメッシュ。ユーザーが編集モードで自由に動かし、
# その形からボーンとウェイトを作る。
#   ・頂点 = 関節。頂点グループ「根元」の頂点が列の始まり
#   ・根元から辺を何本たどったか（段）が 1 つ増える辺が、ボーン 1 本になる（同じ段どうしの辺は横のつながり）
#   ・面があれば（スカート）面の上で、無ければ（房）一番近い線で、頂点がどのボーンに付くかを決める
#   モデルの下には入れない（入れると PMX へ一緒に書き出されてしまう）
# ---------------------------------------------------------------------

_AB_CAGE_KEY = "mmd_pbe_cage"
_AB_ROOT_GROUP = "根元"


def _ab_is_cage(o):
    """ケージか（メッシュのケージか、チェーン用のカーブのケージ）。"""
    try:
        if o is None or not o.get(_AB_CAGE_KEY):
            return False
        return o.type == "MESH" or (o.type == "CURVE" and o.get("kind") in ("CHAIN", "STRAND"))
    except Exception:
        return False


def _ab_cage_targets(cage):
    """ケージの対象のリスト: [(メッシュ, [頂点番号], 頂点の数が作ったときと同じか)]。見つからないメッシュは飛ばす。"""
    import json
    items = None
    try:
        raw = cage.get("targets")
        if raw:
            items = json.loads(raw)
    except Exception:
        items = None
    if not items:
        # 前の版のケージ（対象は 1 つ）
        items = [dict(name=cage.get("target", ""), verts=[int(i) for i in cage.get("verts", [])],
                      nverts=int(cage.get("nverts", -1)))]
    out = []
    for it in items:
        o = bpy.data.objects.get(it.get("name", ""))
        if o is None or o.type != "MESH":
            continue
        out.append((o, [int(i) for i in it.get("verts", [])], int(it.get("nverts", -1)) == len(o.data.vertices)))
    return out


def _ab_cage_create(context, arm, data, s):
    """解析の結果（列ごとの関節の位置）から、ケージのメッシュを作って返す。"""
    import json
    chains = data["chains"]
    verts, edges, faces, cols = [], [], [], []
    root_vs = []
    is_open = bool(data.get("log", {}).get("open"))
    if data.get("cage_cols") is not None:
        # 枝分かれした布: 列ごとに始まりの段があり（真ん中の列から分かれる枝の列は、その列の下の関節を共有する）、
        # 面は渡された組 (列 a, 列 b, 段の始め, 段の終わり) だけに張る（枝と枝の間には張らない）
        grid = []                           # 列ごとの {段: 頂点番号}
        for c in data["cage_cols"]:
            g_ = {}
            r = c["start"]
            pts = c["pts"]
            if c.get("share") is not None:
                g_[r] = grid[c["share"]][r]
                pts = pts[1:]
                r += 1
            for p in pts:
                g_[r] = len(verts)
                verts.append((float(p[0]), float(p[1]), float(p[2])))
                r += 1
            rs = sorted(g_)
            edges += [(g_[rs[i]], g_[rs[i + 1]]) for i in range(len(rs) - 1)]
            if c["start"] == 0:
                root_vs.append(g_[0])
            grid.append(g_)
            cols.append([g_[x] for x in rs])
        for a, b, r_lo, r_hi in data.get("cage_faces", []):
            ga, gb = grid[a], grid[b]
            for r in range(r_lo, r_hi):
                if r in ga and r + 1 in ga and r in gb and r + 1 in gb:
                    faces.append((ga[r], ga[r + 1], gb[r + 1], gb[r]))
    else:
        for c in chains:
            row = []
            for p in c["pts"]:
                row.append(len(verts))
                verts.append((float(p[0]), float(p[1]), float(p[2])))
            cols.append(row)
            root_vs.append(row[0])
            edges += [(row[r], row[r + 1]) for r in range(len(row) - 1)]
        if s.ab_mode in ("SKIRT", "CLOTH"):
            # スカートは隣の列と面でつなぐ（輪）。ループカットで列や段を増やせる。
            # 途切れたスカート（開いた輪）は、両端の列どうしをつながない
            K = len(cols)
            for c in range(K - 1 if is_open else K):
                a, b = cols[c], cols[(c + 1) % K]
                for r in range(min(len(a), len(b)) - 1):
                    faces.append((a[r], a[r + 1], b[r + 1], b[r]))
    name = _AB_CAGE_PREFIX + data["base"]
    me = bpy.data.meshes.new(name)
    if data.get("cage_cols") is not None:
        # 枝分かれ: 面の無い所の列の辺も要るので、列の辺も入れる（面の辺と重なる分は validate でまとめる）
        me.from_pydata(verts, edges, faces)
        me.validate()
    else:
        me.from_pydata(verts, [] if faces else edges, faces)
    me.update()
    # 作った直後は何も選んでいない状態にする（全選択だと面が塗られて、ワイヤーに見えない）
    me.vertices.foreach_set("select", [False] * len(me.vertices))
    me.edges.foreach_set("select", [False] * len(me.edges))
    me.polygons.foreach_set("select", [False] * len(me.polygons))
    cage = bpy.data.objects.new(name, me)
    _ab_coll_link(context, cage)                     # ケージ用のコレクションへ入れる
    cage.matrix_world = arm.matrix_world.copy()      # ケージの座標 = アーマチュアの空間
    cage.display_type = "WIRE"
    cage.show_in_front = True
    _ab_cage_no_render(cage)                         # レンダー表示でも面を塗らない（線だけ）
    g = cage.vertex_groups.new(name=_AB_ROOT_GROUP)
    g.add(root_vs, 1.0, "REPLACE")
    cage[_AB_CAGE_KEY] = 1
    tg = data["targets"]
    cage["target"] = tg[0][0].name          # 1 つ目（前の版と同じ場所にも入れておく）
    cage["armature"] = arm.name
    cage["parent"] = data["parent"]
    if data.get("touch"):
        cage["parent_touch"] = 1            # 房: ボーンを作るとき、根元ごとに触れている物のボーンを親にする
    # 布のケージか（「列ごとに、根元の近くのボーンを親にする」はボーンを作るときの設定で決める）
    cage["cloth"] = 1 if data.get("cloth") else 0
    if data.get("branching"):
        cage["branching"] = int(data["branching"])      # 枝分かれした布（幹の列が枝へ続く）。列数・段数の作り直しはしない
        cage["trunk_rows"] = int(data.get("trunk_rows", 0))
    cage["base"] = data["base"]
    cage["verts"] = [int(i) for i in tg[0][1]]
    cage["nverts"] = len(tg[0][0].data.vertices)
    cage["targets"] = json.dumps([dict(name=o.name, verts=[int(i) for i in sl], nverts=len(o.data.vertices))
                                  for o, sl in tg], ensure_ascii=False)
    cage["ntargets"] = len(tg)
    cage["bones"] = "[]"
    # 列数と段数（列ごとに段数が違うときは 0）。パネルの表示用
    cage["grid_k"] = len(cols)
    cage["grid_r"] = (len(cols[0]) - 1) if len({len(c) for c in cols}) == 1 else 0
    if data.get("cage_cols") is not None:
        # 枝分かれ: 幹の列数と、根元から枝の先までの段数（パネルの表示用）
        cage["grid_k"] = int(data.get("trunk_cols", len(cols)))
        cage["grid_r"] = max(c["rows"] for c in chains)
    if is_open:
        cage["open"] = 1
    if data.get("log", {}).get("split"):
        cage["split"] = 1                   # 左右で分けた輪（列数を変えても、正面に列を置かない）
    return cage


def _ab_order_roots(co, roots):
    """列の順番: 真上から見て、正面（-Y）から左回り（モデルの左 +X へ）。
    ・根元がほぼ一直線（平らな布）: 中心がその線の上に来て角度が使えないので、線に沿って並べる（向きは左回り）
    ・開いた並び（布や途切れたスカート）: いちばん広く空いた所の次から並べる（両端が列の最初と最後になる）
    ・輪: これまでどおり正面から"""
    import numpy as np
    if len(roots) < 2:
        return list(roots)
    xy = np.array([[co[r].x, co[r].y] for r in roots])
    cen = xy.mean(axis=0)
    if len(roots) >= 3:
        cov = np.cov((xy - cen).T)
        ev, evec = np.linalg.eigh(cov)
        if ev[1] > 1e-12 and ev[0] / ev[1] < 0.004:
            ax = evec[:, 1]
            order = sorted(range(len(roots)), key=lambda i: (float((xy[i] - cen) @ ax), roots[i]))
            a, b = xy[order[0]], xy[order[-1]]
            if a[0] * b[1] - a[1] * b[0] < 0.0:        # 体の中心から見て左回りになる向き
                order = order[::-1]
            return [roots[i] for i in order]
    ang = np.arctan2(xy[:, 0] - cen[0], -(xy[:, 1] - cen[1])) % (2 * math.pi)
    order = sorted(range(len(roots)), key=lambda i: (float(ang[i]), roots[i]))
    if len(roots) >= 3:
        a = ang[order]
        g = np.diff(np.concatenate([a, [a[0] + 2 * math.pi]]))
        j = int(np.argmax(g))
        g2 = float(np.partition(g, -2)[-2])
        if float(g[j]) >= max(math.radians(60.0), 2.0 * g2):
            order = order[j + 1:] + order[:j + 1]
    return [roots[i] for i in order]


def _ab_cage_parse(cage, arm, base, coords=None, naming=None):
    """ケージの形から、関節とボーンの木を読み取る。coords を渡すと、その位置（ハンドルで変形した後の形）を使う。
    戻り値: dict か dict(error=文)"""
    me = cage.data
    M = arm.matrix_world.inverted() @ cage.matrix_world
    co = [M @ c for c in coords] if coords is not None else [M @ v.co for v in me.vertices]
    g = cage.vertex_groups.get(_AB_ROOT_GROUP)
    roots = []
    if g is not None:
        for v in me.vertices:
            if any(x.group == g.index and x.weight > 0.75 for x in v.groups):
                roots.append(v.index)
    if not roots:
        return dict(error="ケージに「根元」の頂点がありません（根元にする頂点を選んで「選択を根元に」を押してください）")
    nbr = [[] for _ in co]
    for e in me.edges:
        a, b = e.vertices
        nbr[a].append(b)
        nbr[b].append(a)
    # 段 = 根元から辺を何本たどったか
    level = {r: 0 for r in roots}
    queue = list(roots)
    k = 0
    while k < len(queue):
        v = queue[k]
        k += 1
        for n in nbr[v]:
            if n not in level:
                level[n] = level[v] + 1
                queue.append(n)
    parent, children = {}, {}
    for v in queue:
        if level[v] == 0:
            continue
        cands = [n for n in nbr[v] if level.get(n) == level[v] - 1]
        p = min(cands, key=lambda n: (co[n] - co[v]).length_squared)
        parent[v] = p
        children.setdefault(p, []).append(v)
    if not parent:
        return dict(error="ケージにボーンになる辺がありません（根元の頂点から辺を伸ばしてください）")
    roots = _ab_order_roots(co, roots)
    # 枝分かれした布: 分かれる関節で列を止め、子はどれも新しい列にする（房のカーブの仮のケージには get が無い）
    split_all = bool(cage.get("branching")) if hasattr(cage, "get") else False
    chains = []                         # [(始まりの関節, [ボーンの終わりの関節, ...])]
    for r in roots:
        pending = [(r, c) for c in sorted(children.get(r, []))]
        while pending:
            a, v = pending.pop(0)
            vs = [v]
            prev = a
            while children.get(v):
                kids = children[v]
                if split_all and len(kids) > 1:
                    # 真ん中の列から左右の枝が分かれる所: 列はここまで。左右の枝の列は、この関節から始める
                    pending = [(v, c) for c in sorted(kids)] + pending
                    break
                d0 = (co[v] - co[prev]).normalized() if (co[v] - co[prev]).length > 0 else Vector((0, 0, -1))
                # まっすぐ続く子を同じ列にし、ほかの子は枝として別の列にする
                main = max(kids, key=lambda c: (co[c] - co[v]).normalized().dot(d0) if (co[c] - co[v]).length > 0 else -2)
                pending = [(v, c) for c in sorted(kids) if c != main] + pending
                prev, v = v, main
                vs.append(v)
            chains.append((a, vs))
    name_of, chain_of = {}, {}
    rootset = set(roots)
    for ci, (_a, vs) in enumerate(chains):
        for v in vs:
            chain_of[v] = ci
    zs_ = [p.z for p in co]
    span_ = max(1e-6, max(zs_) - min(zs_)) if zs_ else 1.0
    if not split_all:
        # ふつうのケージ: 接尾詞に L/R を付ける設定なら、列の根元の左右で番号と接尾詞を決める
        labels = _ab_col_labels([(co[a].x, co[a].y) for a, _vs in chains], naming, span_)
        for ci, (_a, vs) in enumerate(chains):
            for r, v in enumerate(vs):
                name_of[v] = _ab_name(base, ci, r, len(chains) == 1, naming, labels[ci] if labels else None)
        return dict(co=co, level=level, parent=parent, children=children, chains=chains, name_of=name_of,
                    chain_of=chain_of, roots=roots, me=me)
    # 枝分かれした布: 番号と接尾詞は、根元から始まる列だけで数える
    top = [ci for ci, (a, _vs) in enumerate(chains) if a in rootset]
    lab_top = _ab_col_labels([(co[chains[ci][0]].x, co[chains[ci][0]].y) for ci in top], naming, span_)
    labels = [None] * len(chains)
    for i, ci in enumerate(top):
        labels[ci] = lab_top[i] if lab_top else (i + 1, "")
    nxt_col = len(top) + 1
    offset = [0] * len(chains)
    for ci, (a, vs) in enumerate(chains):
        if a in rootset:
            continue
        # 途中の関節から分かれた列: 段の番号は分かれた所から続け、
        # L/R を付けるなら、枝の向き（先の関節の左右）の接尾詞で、その側の列の続きの番号（一番内側の列になる）。
        # 付けないなら新しい列の番号
        offset[ci] = level.get(a, 0)
        if lab_top:
            ls = naming[4] if len(naming) > 4 else "_"
            suf = ls + ("L" if co[vs[-1]].x > 0 else "R")
            used = [l_[0] for l_ in labels if l_ is not None and l_[1] == suf]
            labels[ci] = ((max(used) if used else 0) + 1, suf)
        else:
            labels[ci] = (nxt_col, "")
            nxt_col += 1
    use_lab = bool(lab_top) or any(a not in rootset for a, _vs in chains)
    for ci, (_a, vs) in enumerate(chains):
        for r, v in enumerate(vs):
            name_of[v] = _ab_name(base, ci, r + offset[ci], len(chains) == 1, naming, labels[ci] if use_lab else None)
    return dict(co=co, level=level, parent=parent, children=children, chains=chains, name_of=name_of,
                chain_of=chain_of, roots=roots, me=me)


def _ab_cage_weights(P, pts, blend, mix, band=1.0, joint_mode=False):
    """ケージ基準のウェイト。pts: アーマチュア空間の頂点の位置（N×3 の numpy）。
    band: 面（スカート・布）で、段の境目と列の境目のまわりをぼかす幅（ボーン 1 本・列の間隔に対する割合）。
    それより内側は 1 つのボーンに 100%。1.0 で全体をぼかす（前の版と同じ）。線（房）は常に 1.0。
    戻り値: [{ボーンの終わりの関節 or "ROOT": 重み}, ...]"""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    co, level, parent, children, chain_of = P["co"], P["level"], P["parent"], P["children"], P["chain_of"]
    me = P["me"]

    def rowj(a, b, f):
        # 柔軟剤式（物理の講座）: ボーンの位置（根元の関節 a）の頂点が、そのボーンに 100%。
        # 次の関節 b へ向かって、次の段のボーン（根元が b）へ直線で移る。次の段が無ければ最後まで 100%
        w = {}
        kids = children.get(b)
        if kids and f > 0.0:
            w[b] = 1.0 - f
            for c in kids:
                w[c] = w.get(c, 0.0) + f / len(kids)
        else:
            w[b] = 1.0
        # 根元のなじませ（講座の「最上段はボーン追従」に当たる）: 布のいちばん上の境目は、体のボーン（元のウェイト）に 100%。
        # ここが物理で動くと、すぐ上の動かない布との境目で、布だけが肌に対して動き、肌（下着）が透ける
        wp = max(0.0, 1.0 - (level[a] + f) / blend) if blend > 0.0 else 0.0
        if wp > 0.0:
            w = {k: x * (1.0 - wp) for k, x in w.items()}
            w["ROOT"] = wp
        return w

    def rowf(a, b, f, hw=0.5):
        if joint_mode and hw is not None:
            return rowj(a, b, f)
        # ボーン (a→b) の上の位置 f（0=a、1=b）でのウェイト。関節から hw（ボーンの長さに対する割合）の内側だけ、
        # 隣のボーンと直線で混ざる（関節の上でちょうど半々）。hw=0.5 なら、ボーンの真ん中まで混ざる（前の版と同じ）
        w = {}
        if hw is None:
            hw = 0.5
        if f < hw:
            if a in parent:
                x = 0.5 + 0.5 * f / hw
                w[a] = 1.0 - x
                w[b] = x
            else:
                w[b] = 1.0
        elif f > 1.0 - hw:
            kids = children.get(b)
            if kids:
                x = 0.5 + 0.5 * (1.0 - f) / hw
                w[b] = x
                for c in kids:
                    w[c] = w.get(c, 0.0) + (1.0 - x) / len(kids)
            else:
                w[b] = 1.0
        else:
            w[b] = 1.0
        wp = max(0.0, 1.0 - (level[a] + f) / blend) if blend > 0.0 else 0.0
        if wp > 0.0:
            w = {k: x * (1.0 - wp) for k, x in w.items()}
            w["ROOT"] = wp
        return w

    def add(dst, src, k):
        for key, x in src.items():
            dst[key] = dst.get(key, 0.0) + x * k

    hw_face = 0.5 if joint_mode else max(0.025, min(0.5, 0.5 * float(band)))

    def sharpen(edge_w):
        # 列の境目のまわり（幅 band）だけ横に混ぜ、それより内側は近い列の辺だけにする
        if hw_face >= 0.5 or len(edge_w) < 2:
            return edge_w
        out = {e: min(1.0, max(0.0, (x - (0.5 - hw_face)) / (2.0 * hw_face))) for e, x in edge_w.items()}
        tot = sum(out.values())
        if tot <= 1e-9:
            return edge_w
        return {e: x / tot for e, x in out.items() if x > 0.0}

    # --- 面（スカートなど）: 面の上の一番近い点で決める ---
    tris, tctx, in_face = [], [], set()
    for p in me.polygons:
        pv = list(p.vertices)
        ps = set(pv)
        ctx = {}
        for v in pv:
            if parent.get(v) in ps:
                a = parent[v]
                in_face.add((a, v))
                ctx.setdefault(a, (a, v, 0.0))
                ctx.setdefault(v, (a, v, 1.0))
        for v in pv:
            if v in ctx:
                continue
            if v in parent:
                ctx[v] = (parent[v], v, 1.0)
            elif children.get(v):
                ctx[v] = (v, children[v][0], 0.0)
        for i in range(1, len(pv) - 1):
            tris.append((pv[0], pv[i], pv[i + 1]))
            tctx.append(ctx)
    bvh = BVHTree.FromPolygons([tuple(c) for c in co], tris) if tris else None

    # --- 線（房など）: 面に入っていないボーンの辺。一番近い線で決める ---
    segs = [(a, v) for v, a in parent.items() if (a, v) not in in_face]
    if segs:
        A = np.array([list(co[a]) for a, _v in segs])
        B = np.array([list(co[v]) for _a, v in segs])
        AB = B - A
        L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)
        seg_chain = np.array([chain_of[v] for _a, v in segs])
        chain_ids = sorted(set(seg_chain.tolist()))

    out = []
    n = len(pts)
    step = 2000
    for s0 in range(0, n, step):
        chunk = pts[s0:s0 + step]
        if segs:
            AP = chunk[:, None, :] - A[None, :, :]
            T = np.clip((AP * AB[None, :, :]).sum(axis=2) / L2[None, :], 0.0, 1.0)
            D = np.linalg.norm(AP - T[:, :, None] * AB[None, :, :], axis=2)
        for k in range(len(chunk)):
            p = Vector(chunk[k])
            best_d, w = None, None
            if bvh is not None:
                loc, _nrm, ti, dist = bvh.find_nearest(p)
                if loc is not None:
                    t0, t1, t2 = tris[ti]
                    a, b, c = co[t0], co[t1], co[t2]
                    v0, v1, v2 = b - a, c - a, loc - a
                    d00, d01, d11, d20, d21 = v0.dot(v0), v0.dot(v1), v1.dot(v1), v2.dot(v0), v2.dot(v1)
                    den = d00 * d11 - d01 * d01
                    if abs(den) > 1e-20:
                        lb = (d11 * d20 - d01 * d21) / den
                        lc = (d00 * d21 - d01 * d20) / den
                    else:
                        lb = lc = 0.0
                    lam = {t0: max(0.0, 1.0 - lb - lc), t1: max(0.0, lb), t2: max(0.0, lc)}
                    ctx = tctx[ti]
                    tot = sum(x for v, x in lam.items() if v in ctx)
                    if tot > 0.0:
                        f = sum(x * ctx[v][2] for v, x in lam.items() if v in ctx) / tot
                        edge_w = {}
                        for v, x in lam.items():
                            if v in ctx:
                                e = ctx[v][:2]
                                edge_w[e] = edge_w.get(e, 0.0) + x / tot
                        w = {}
                        for (ea, eb), x in sharpen(edge_w).items():
                            add(w, rowf(ea, eb, min(1.0, max(0.0, f)), hw_face), x)
                        best_d = dist
            if segs:
                d = D[k]
                i1 = int(np.argmin(d))
                d1 = float(d[i1])
                if best_d is None or d1 < best_d:
                    w = {}
                    parts = [(i1, 1.0)]
                    if mix and len(chain_ids) > 1 and d1 > 1e-9:
                        # 別の列の線が近ければ、距離に応じて混ぜる（2 倍より遠い列は混ぜない）
                        other = np.where(seg_chain != seg_chain[i1], d, np.inf)
                        i2 = int(np.argmin(other))
                        d2 = float(other[i2])
                        if d2 < 2.0 * d1:
                            w2 = (1.0 - d2 / (2.0 * d1)) ** 2
                            parts = [(i1, 0.25 / (0.25 + w2)), (i2, w2 / (0.25 + w2))]
                    for i, x in parts:
                        add(w, rowf(segs[i][0], segs[i][1], float(T[k, i]), None), x)
            out.append(w or {})
    return out


def _ab_snap_joints(arm, items, co, chains, max_dist):
    """関節（ケージの点）を、対象の布の面のいちばん近い点へ寄せる。寄せる距離は max_dist まで。
    面は、選んだ頂点だけでできた面。座標はアーマチュアの空間。寄せた数を返す。"""
    import bmesh
    from mathutils.bvhtree import BVHTree
    Mi = arm.matrix_world.inverted()
    bm = bmesh.new()
    for obj, sel in items:
        sset = set(sel)
        me = obj.data
        M = Mi @ obj.matrix_world
        vmap = {}
        for poly in me.polygons:
            vs = list(poly.vertices)
            if not all(v in sset for v in vs):
                continue
            bv = []
            for v in vs:
                if v not in vmap:
                    vmap[v] = bm.verts.new(M @ me.vertices[v].co)
                bv.append(vmap[v])
            try:
                bm.faces.new(bv)
            except Exception:
                pass
    if not bm.faces:
        bm.free()
        return 0
    tree = BVHTree.FromBMesh(bm)
    bm.free()
    keys = set()
    for a, vs in chains:
        keys.add(a)
        keys.update(vs)
    n = 0
    for k in keys:
        try:
            p = co[k]
        except Exception:
            continue
        q, _nrm, _i, d = tree.find_nearest(Vector(p))
        if q is None or d is None or d < 1e-6 or d > max_dist:
            continue
        co[k] = Vector(q)
        n += 1
    return n


def _ab_align_cloth_rolls(context, arm, chains, real, pts, final, par_name, items=None):
    """布・スカートのボーンのロールを、ローカル Z が布の面の外向きになるようにそろえる。

    面の向きは、そのボーンのウェイト 0.5 以上の頂点を 2 つ以上含む面の法線（面積つき）の主成分。
    向き（表裏）を問わずに足すので、表と裏の面がある布でも打ち消し合わない。
    頂点の並びの主成分（いちばん薄い向き）で決めると、1 列ぶんの細い帯では向きが定まらず、
    板が布から 90° 回った（モデル A の前垂れで 2 枚。ユーザー指摘 2026-11-15「面の向きでそろえられていない」）。
    面が取れないボーンだけ、上下の段も含めた頂点の主成分を使う。
    外か内かは、親ボーン（体の側）の位置から見た向きで決め、列に沿って裏返らないようにつなぐ。
    pts はアーマチュアの空間の頂点、final はその頂点ごとの [(ボーン名, ウェイト)]、items は [(メッシュ, 頂点番号)]。"""
    import numpy as np
    by = {}
    for i, w in enumerate(final):
        for k, x in w:
            if x >= 0.5:
                by.setdefault(k, []).append(i)
    # 面の法線（アーマチュアの空間）を、ボーンごとに集める
    tens = {}
    if items:
        Mi = arm.matrix_world.inverted()
        base_i = 0
        for obj, sel in items:
            me = obj.data
            idx_of = {v: base_i + j for j, v in enumerate(sel)}
            base_i += len(sel)
            R = (Mi @ obj.matrix_world).to_3x3()
            Rn = R.inverted_safe().transposed()
            for poly in me.polygons:
                cnt = {}
                for v in poly.vertices:
                    i = idx_of.get(v)
                    if i is None:
                        continue
                    for k, x in final[i]:
                        if x >= 0.5:
                            cnt[k] = cnt.get(k, 0) + 1
                if not cnt:
                    continue
                nv = (Rn @ poly.normal)
                if nv.length < 1e-9:
                    continue
                nv = nv.normalized() * poly.area
                a = np.array((nv.x, nv.y, nv.z))
                for k, c in cnt.items():
                    if c >= 2:
                        tens[k] = tens.get(k, 0.0) + np.outer(a, a)
    pb_par = arm.pose.bones.get(par_name)
    body = (np.array(pb_par.head) if pb_par is not None else None)
    want = {}
    for _a, vs in chains:
        names = [real[v] for v in vs]
        last = None
        for j, nm in enumerate(names):
            n = None
            T = tens.get(nm)
            if T is not None:
                w_, v_ = np.linalg.eigh(T)
                if w_[2] > 1e-12:
                    n = v_[:, 2]
            if n is None:
                idx = []
                for k in (j - 1, j, j + 1):
                    if 0 <= k < len(names):
                        idx += by.get(names[k], [])
                if len(idx) < 6:
                    continue
                Q = pts[idx] - pts[idx].mean(axis=0)
                _w, _v = np.linalg.eigh(Q.T @ Q)
                n = _v[:, 0]
            if last is not None:
                if float(n @ last) < 0.0:
                    n = -n
            else:
                ii = by.get(nm) or []
                c = pts[ii].mean(axis=0) if ii else None
                if c is not None:
                    ref = (c - body) if body is not None else c
                    ref = ref - np.array([0.0, 0.0, ref[2]])        # 横向きの成分で外か内かを決める
                    if float(n @ ref) < 0.0:
                        n = -n
            last = n
            want[nm] = Vector((float(n[0]), float(n[1]), float(n[2])))
    if not want:
        return 0
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    done = 0
    for nm, n in want.items():
        b = eb.get(nm)
        if b is None:
            continue
        ax = (b.tail - b.head)
        if ax.length < 1e-9:
            continue
        ax = ax.normalized()
        n2 = n - ax * n.dot(ax)                 # ボーンの軸と直角な成分だけ使う
        if n2.length < 1e-6:
            continue
        b.align_roll(n2.normalized())
        done += 1
    bpy.ops.object.mode_set(mode="OBJECT")
    return done


def _ab_cage_build(context, cage, s):
    """ケージからボーンとウェイトを作る。前にこのケージから作ったボーンは作り直す。オブジェクトモードで呼ぶ。"""
    import json
    import numpy as np
    arm = bpy.data.objects.get(cage.get("armature", ""))
    tgs = _ab_cage_targets(cage)
    if arm is None or arm.type != "ARMATURE" or not tgs:
        return dict(error="ケージの対象（メッシュとアーマチュア）が見つかりません。ケージを作り直してください")
    par_name = cage.get("parent", "")
    if par_name not in arm.data.bones:
        return dict(error="親ボーン「%s」が見つかりません" % par_name)
    base = (cage.get("base", "") or "物理")
    if _ab_is_strand_curve(cage):
        # 房のカーブ: カーブを関節に取り直した線（メッシュの代わり）から読む
        fake = _ab_strand_fake(cage, arm, s)
        if fake is None:
            return dict(error="カーブに点が 2 つ以上必要です")
        P = _ab_cage_parse(fake, arm, base, None, _ab_naming(s))
    else:
        P = _ab_cage_parse(cage, arm, base, _ab_cage_coords(context, cage), _ab_naming(s))
    if P.get("error"):
        return P
    co, parent, children, chains, name_of = P["co"], P["parent"], P["children"], P["chains"], P["name_of"]
    # 対象の頂点: ケージを作ったときの頂点。メッシュの頂点数が変わっていたら、いま選んでいる頂点
    note = ""
    items = []                              # [(メッシュ, [頂点番号])]
    for obj, sel, same in tgs:
        if not sel or not same:
            sel = [v.index for v in obj.data.vertices if v.select and not v.hide]
            note = "メッシュの頂点数が変わったので、いま選んでいる頂点を対象にしました"
        if sel:
            items.append((obj, sel))
    if not items:
        return dict(error="対象の頂点がありません（メッシュで頂点を選んでください）")
    try:
        old_names = [n for n in json.loads(cage.get("bones", "[]")) if isinstance(n, str)]
    except Exception:
        old_names = []
    # 前に作った分の頂点グループを消してから、残っているウェイト（根元のなじませに使う）を読む
    keep_names = {b.name for b in arm.data.bones} - set(old_names)
    old = []
    for obj, sel in items:
        for nm in old_names:
            g = obj.vertex_groups.get(nm)
            if g is not None:
                obj.vertex_groups.remove(g)
        gname = {g.index: g.name for g in obj.vertex_groups}
        me = obj.data
        for v in sel:
            d = {}
            for g in me.vertices[v].groups:
                nm = gname.get(g.group)
                if nm in keep_names and g.weight > 0.0:
                    d[nm] = d.get(nm, 0.0) + g.weight
            tot = sum(d.values())
            old.append({k: w / tot for k, w in d.items()} if tot > 0 else {})
    zs = [b.head_local.z for b in arm.data.bones] + [b.tail_local.z for b in arm.data.bones]
    height = max(1e-6, max(zs) - min(zs))
    eps = height * 1e-4
    # 列ごとの親: 房のケージは、根元が触れている物のボーン（ケージを動かしたあとの根元の位置で決める）
    par_of = {a: par_name for a, _vs in chains}
    touched = set()                     # 触れている物から親を決めた列（根元の頂点）
    # 布のケージ: 「列ごとに、根元の近くのボーンを親にする」がオンなら、房と同じく列ごとに親を探す
    # （印の無い前の版のケージも、いまの種類が布ならそう扱う）
    cloth_touch = (cage.type == "MESH" and cage.get("cloth", 1 if s.ab_mode == "CLOTH" else 0)
                   and getattr(s, "ab_cloth_touch", False))
    if (cage.get("parent_touch") or cloth_touch) and not (s.ab_parent in arm.data.bones):
        index = _ab_touch_index(arm, {(obj.name, v) for obj, sel in items for v in sel})
        skip = set(old_names) | set(name_of.values())
        objs = {obj.name for obj, _sel in items}
        for a, _vs in chains:
            if cloth_touch and not cage.get("parent_touch"):
                p = _ab_touch_parent_same(arm, index, objs, co[a], co[_vs[0]] if _vs else co[a], height, skip)
            else:
                p = _ab_touch_parent(arm, index, co[a], height, skip, "")
            if p:
                par_of[a] = p
                touched.add(a)
    elif s.ab_parent in arm.data.bones and cage.get("parent_touch"):
        par_of = {a: s.ab_parent for a, _vs in chains}

    # --- 関節を布の面へ寄せる（スカート・布） ---
    # ケージの関節は、その段・列の頂点の「平均」なので、曲がった布（腰に回り込む前垂れの上の段など）では
    # 面の内側（体の中）に入る。ボーンが布から離れると、ボーンに沿って置く剛体が最初から布や体に刺さる
    # （モデル A の前垂れの上の段で 0.17〜0.25 離れていた。ユーザー指摘 2026-11-15）
    snapped = 0
    # スカート（輪）は寄せない。ひだのある輪では、いちばん近い面がひだの折り目になって関節がガタつき、
    # 布の伸びが増えた（回帰テストのモデル F のスカートで 1.59 → 1.78）
    if (cage.type == "MESH" and getattr(s, "ab_snap_surface", True)
            and cage.get("cloth", 1 if s.ab_mode == "CLOTH" else 0)):
        try:
            snapped = _ab_snap_joints(arm, items, co, chains, height * 0.05)
        except Exception:
            snapped = 0

    # --- ボーンを作る（編集モード） ---
    hidden = arm.hide_get()
    if hidden:
        arm.hide_set(False)
    for o in context.view_layer.objects:
        try:
            o.select_set(False)
        except Exception:
            pass
    arm.select_set(True)
    context.view_layer.objects.active = arm
    try:
        bpy.ops.object.mode_set(mode="EDIT")
    except Exception as e:
        return dict(error="アーマチュアを編集モードにできません: %s" % e)
    eb = arm.data.edit_bones
    for nm in old_names:
        b = eb.get(nm)
        if b is not None:
            eb.remove(b)
    real = {}                           # 終わりの関節 → 実際のボーン名
    for a, vs in chains:
        prev_v = a
        for v in vs:
            h, t = co[prev_v].copy(), co[v].copy()
            if (t - h).length < eps:
                t = h + Vector((0.0, 0.0, -max(eps, height * 0.005)))
            b = eb.new(name_of[v])
            b.head = h
            b.tail = t
            pb = eb.get(real[prev_v]) if prev_v in real else eb.get(par_of.get(a, par_name))
            b.parent = pb
            b.use_connect = prev_v in real and (Vector(pb.tail) - h).length < eps
            real[v] = b.name
            prev_v = v
    bpy.ops.object.mode_set(mode="OBJECT")
    # --- MMD のボーン設定 ---
    pbs = arm.pose.bones
    nxt = max([pb.mmd_bone.bone_id for pb in pbs] + [-1]) + 1
    made = []
    for _a, vs in chains:
        par = pbs.get(par_of.get(_a, par_name))
        for v in vs:
            pb = pbs[real[v]]
            mb = pb.mmd_bone
            mb.name_j = real[v]
            mb.bone_id = nxt
            nxt += 1
            if par is not None:
                mb.transform_order = par.mmd_bone.transform_order
                mb.transform_after_dynamics = par.mmd_bone.transform_after_dynamics
            pb.lock_location = (True, True, True)
            made.append(real[v])
    for _a, vs in chains:
        for v in vs:
            mb = pbs[real[v]].mmd_bone
            kids = children.get(v)
            if kids:
                mb.display_connection_type = "BONE"
                mb.display_connection_bone = real[kids[0]]
            else:
                mb.display_connection_type = "OFFSET"
    # 先ボーン（設定でオンのとき）。枝分かれは、枝の先ごとに作る
    # （枝分かれした布の真ん中の列のように、先で左右の列が続く列には作らない）
    # 柔軟剤式のウェイト（スカート・布）では、布の先にも剛体を置けるよう、先ボーンを連番で必ず作る
    # （スカートの輪は、物理のプリセットがまだ曲面式なので対象外。布だけ）
    _jm = (cage.type == "MESH" and getattr(s, "ab_weight_mode", "SEGMENT") == "JOINT"
           and bool(cage.get("cloth", 1 if s.ab_mode == "CLOTH" else 0)))
    _tip0 = (s.ab_tip, s.ab_tip_numbered)
    if _jm:
        s.ab_tip, s.ab_tip_numbered = True, True
    try:
        tips, tips_reg = _ab_make_tips(context, arm, [[real[v] for v in vs] for _a, vs in chains
                                                      if not children.get(vs[-1])], s)
    finally:
        if _jm:
            s.ab_tip, s.ab_tip_numbered = _tip0
    if hidden:
        arm.hide_set(True)

    # --- ウェイト（ケージ基準） ---
    Mi = arm.matrix_world.inverted()
    parts = []
    for obj, sel in items:
        me = obj.data
        co_all = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co_all)
        Mx = np.array([list(r) for r in (Mi @ obj.matrix_world)])
        parts.append(co_all.reshape(-1, 3)[sel] @ Mx[:3, :3].T + Mx[:3, 3])
    pts = np.concatenate(parts)             # 全部の対象の頂点を、アーマチュアの空間でひと続きにする
    wmaps = _ab_cage_weights(P, pts, max(0.0, float(s.ab_blend)), bool(s.ab_cage_mix), float(s.ab_weight_band),
                             joint_mode=_jm)
    final = []
    for i, w in enumerate(wmaps):
        out = {}
        # この頂点の列の親（根元のなじませに使う）
        ci_ = next((P["chain_of"][k_] for k_ in w if k_ != "ROOT" and k_ in P["chain_of"]), None)
        par_i = par_of.get(chains[ci_][0], par_name) if ci_ is not None else par_name
        touch_i = ci_ is not None and chains[ci_][0] in touched
        for key, x in w.items():
            if key == "ROOT":
                keep = old[i] if (s.ab_keep_root and old[i] and not touch_i) else {par_i: 1.0}
                for k2, x2 in keep.items():
                    out[k2] = out.get(k2, 0.0) + x * x2
            else:
                out[real[key]] = out.get(real[key], 0.0) + x
        if not out:
            out = {par_i: 1.0}
        top = sorted(out.items(), key=lambda kv: -kv[1])[:4]
        tot = sum(x for _k, x in top)
        final.append([(k, x / tot) for k, x in top if x / tot > 1e-5])
    bone_names = {b.name for b in arm.data.bones}
    i = 0
    for obj, sel in items:
        for g in obj.vertex_groups:
            if g.name in bone_names:
                g.remove(sel)
        groups = {}
        for v in sel:
            for k, x in final[i]:
                g = groups.get(k)
                if g is None:
                    g = obj.vertex_groups.get(k) or obj.vertex_groups.new(name=k)
                    groups[k] = g
                g.add([v], x, "REPLACE")
            i += 1
        obj.data.update()
    # --- ロール: ボーンのローカル Z を布の面の外向きにそろえる（スカート・布） ---
    # 物理の板は、既定でボーンのロール（ローカル Z）を厚みの向きにする。そろえないと、板が布から傾く
    # （モデル A の前垂れで 39 枚中 13 枚が 30° 以上。ユーザー指摘 2026-11-15「ボーンのロールを調整していない」）
    if cage.type == "MESH" and getattr(s, "ab_align_roll", True):
        try:
            _ab_align_cloth_rolls(context, arm, chains, real, pts, final, par_name, items)
        except Exception:
            pass
    cage["bones"] = json.dumps(made + tips, ensure_ascii=False)       # 作り直しで消す分（先ボーンも）
    _ab_select_bones(arm, made + tips)
    try:
        reg = _ab_register_bones(arm, made + tips_reg, s, base, old_names, cage)
    except Exception:
        reg = None
    made = made + tips
    try:
        _rebuild_pmxe_bones(context)
    except Exception:
        pass
    pars = sorted(set(par_of.values()))
    return dict(bones=made, cols=len(chains), verts=len(pts), replaced=len(old_names), note=note,
                parent="・".join(pars[:4]) + (" ほか" if len(pars) > 4 else ""), parents=par_of,
                reg=reg, objects=len(items))


_AB_COLL_KEY = "mmd_pbe_cage_coll"          # ケージ用のコレクションに付ける印
_AB_COLL_NAME = "Cage"
_AB_COLL_OLD_NAME = "ケージ"                 # 4.112 までの名前（見つけたら Cage へ改める）
_AB_CAGE_PREFIX = "Cage_"                   # ケージのオブジェクト名の頭（4.112 までは「ケージ_」）


def _ab_cage_coll(scene, create=True):
    """ケージとハンドルを入れておくコレクション（このシーンの中）。無ければ作る（create=False なら None を返す）。
    名前ではなく印で探すので、名前を変えたり、ほかのコレクションの下へ動かしたりしてもよい。"""
    try:
        for c in scene.collection.children_recursive:
            if c.get(_AB_COLL_KEY):
                if c.name.startswith(_AB_COLL_OLD_NAME) and create:
                    try:
                        c.name = _AB_COLL_NAME          # 前の版の「ケージ」を「Cage」へ
                    except Exception:
                        pass
                return c
    except Exception:
        pass
    if not create:
        return None
    c = bpy.data.collections.new(_AB_COLL_NAME)
    c[_AB_COLL_KEY] = 1
    scene.collection.children.link(c)
    return c


def _ab_coll_layer(lc, coll):
    # ビューレイヤー側のコレクション（除外や非表示はこちらに付く）
    if lc.collection == coll:
        return lc
    for ch in lc.children:
        r = _ab_coll_layer(ch, coll)
        if r is not None:
            return r
    return None


def _ab_coll_link(context, *objs):
    """objs（ケージやハンドル）を、ケージ用のコレクションだけに入れる。コレクションを返す。"""
    coll = _ab_cage_coll(context.scene)
    # 除外・非表示・選択不可になっていたら戻す（入れたものが見えない・選べないと、編集に入れない）
    try:
        if coll.hide_viewport:
            coll.hide_viewport = False
        if coll.hide_select:
            coll.hide_select = False
        lc = _ab_coll_layer(context.view_layer.layer_collection, coll)
        if lc is not None:
            if lc.exclude:
                lc.exclude = False
            if lc.hide_viewport:
                lc.hide_viewport = False
    except Exception:
        pass
    for x in objs:
        if x is None:
            continue
        try:
            if coll not in x.users_collection:
                coll.objects.link(x)
            for c in list(x.users_collection):
                if c != coll:
                    c.objects.unlink(x)
        except Exception:
            pass
    return coll


def _ab_coll_gather(context):
    """このシーンにあるケージとハンドルを、ケージ用のコレクションへ集める（前の版で作ったものも）。集めた数を返す。"""
    try:
        coll = _ab_cage_coll(context.scene, create=False)
        objs = [x for x in context.scene.objects
                if (_ab_is_cage(x) or (_AB_HANDLE_KEY in x and _ab_cage_from(x) is not None))
                and (coll is None or list(x.users_collection) != [coll])]
        if objs:
            _ab_coll_link(context, *objs)
        # 前の版の名前（ケージ_名前 / ケージ_名前_ハンドル）を Cage_名前 / Cage_名前_Handle へ
        for x in context.scene.objects:
            try:
                if _ab_is_cage(x) and x.name.startswith("ケージ_"):
                    x.name = _AB_CAGE_PREFIX + x.name[len("ケージ_"):]
                elif _AB_HANDLE_KEY in x and x.name.startswith("ケージ_"):
                    x.name = (_AB_CAGE_PREFIX + x.name[len("ケージ_"):]).replace("_ハンドル", "_Handle")
            except Exception:
                pass
        return len(objs)
    except Exception:
        return 0


def _ab_coll_cleanup(scene):
    """ケージ用のコレクションが空になっていたら消す。"""
    try:
        c = _ab_cage_coll(scene, create=False)
        if c is not None and not len(c.objects) and not len(c.children):
            bpy.data.collections.remove(c)
    except Exception:
        pass


def _ab_show_in_local_views(context, *objs):
    """ローカルビュー中の 3D ビューにも、作ったオブジェクトを表示する（入れないと、編集中でないときに見えない）。"""
    try:
        context.view_layer.update()
        for win in context.window_manager.windows:
            for area in win.screen.areas:
                if area.type != "VIEW_3D":
                    continue
                sp = area.spaces.active
                if sp is None or sp.local_view is None:
                    continue
                for o in objs:
                    try:
                        o.local_view_set(sp, True)
                    except Exception:
                        pass
    except Exception:
        pass


def _ab_restore(context, obj, mode):
    """操作の前にアクティブだったオブジェクトとモードへ戻す。隠れていたら出す（作成後に隠したケージを編集するときなど）。"""
    try:
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            if obj.hide_get():
                obj.hide_set(False)
        except Exception:
            pass
        for o in context.view_layer.objects:
            try:
                o.select_set(False)
            except Exception:
                pass
        obj.select_set(True)
        context.view_layer.objects.active = obj
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)
    except Exception:
        pass
    _ab_lock_watch(context.scene)


def _ab_release_select_lock(context):
    """ボーンを作ったあと、オブジェクトを選べる状態へ戻す。
    「ジョイントの動く範囲」を表示している間は、ジョイント以外が「選択を無効」になる（ケージを作るとオブジェクトが増えるので、
    そのたびに掛け直される）。表示をオフにすると、元の状態へ戻る。外したら True。"""
    try:
        s = context.scene.mmd_pbe
        if s.jr_show:
            s.jr_show = False
            return True
    except Exception:
        pass
    return False


def _ab_existing_cage(s, arm):
    """いまの「名前」とアーマチュアで、前に「ケージを作る」で作ったケージ（隠れていても）。無ければ None。"""
    if arm is None:
        return None
    base = (s.ab_name or "").strip() or "物理"
    for o in bpy.data.objects:
        try:
            if _ab_is_cage(o) and o.get("armature", "") == arm.name and o.get("base", "") == base:
                return o
        except Exception:
            pass
    return None


def _ab_targets_from_cage(context, cage):
    """ケージ（かそのハンドル）を選んでいるときの「作り直す」の対象: ケージを作ったときのメッシュと頂点。
    戻り値は _ab_gather_targets と同じ形（restore_objs: 失敗したときに選び直すもの）か dict(error=文)"""
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None or arm.type != "ARMATURE":
        return dict(error="ケージのアーマチュアが見つかりません。メッシュで頂点を選んで「ケージを作る」を押してください")
    tgs = _ab_cage_targets(cage)
    if not tgs:
        return dict(error="ケージの対象のメッシュが見つかりません。メッシュで頂点を選んで「ケージを作る」を押してください")
    if any(not same for _o, _v, same in tgs):
        return dict(error="ケージを作ったあとにメッシュの頂点の数が変わりました。メッシュで頂点を選び直して押してください")
    try:
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    return dict(targets=[(o, list(v)) for o, v, _same in tgs if v], arm=arm, active=cage, was_edit=True,
                restore_objs=[cage])


def _ab_take_over(context, old):
    """作り直す前のケージから引き継ぐもの（前に作ったボーンの名前・表示枠・グループ）を控えて、そのケージを消す。"""
    carry = {k: old[k] for k in ("bones", "frame", "group") if k in old}
    _ab_cage_delete(old)
    _AB_PT.clear()
    _AB_WP.update(key=None, data=None, want=None)
    _AB_OCT.update(key=None, bones=None)
    _AB_GRID_MSG[0] = ""
    return carry


def _ab_auto_mirror(cage):
    """作ったばかりのケージが左右対称に近い（どの列にも左右の相手がいる）なら、ぴったり対称にそろえて、
    ミラー編集（Blender の X ミラー）をオンにする。メッセージに足す文を返す（しなかったら空）。"""
    try:
        if cage is None or cage.type != "MESH":
            return ""
        zs = [v.co.z for v in cage.data.vertices]
        h = max(1e-6, max(zs) - min(zs)) if zs else 1.0
        chk = _ab_cage_symmetrize(cage, apply=False)
        if chk["alone"] != 0 or chk["pairs"] + chk["centers"] == 0 or chk["moved"] > 0.05 * h:
            return ""
        _ab_cage_symmetrize(cage)
        cage.data.use_mirror_x = True
        cage.data.use_mirror_topology = False
        return "。左右対称なので、ミラー編集をオンにしました（片側を動かすと反対側も動きます）"
    except Exception:
        return ""


def _ab_mirror_cols(cols, closed, src="AVG"):
    """列の並び cols（列ごとの点 [Vector]、アーマチュアの空間）を、強制的に左右対称（X 反転）の形にして返す。
    アクセサリーなどで片側だけ形が違っても、列の並び順だけで左右の組を決める（位置が合わなくても必ず組にする）:
      閉じた輪（closed）は「列 i の相手は列 (k - i)」の K 通りのうち、列の平均の位置がいちばん合う k。
      開いた並びは、端から数えて同じ番目どうし（列 i の相手は列 K-1-i）。
    src: "AVG" 左右の平均 / "L" 左（+X）の形を右へ写す / "R" 右（-X）の形を左へ写す。
    自分が相手の列（真ん中の列）は X=0 へ。段数が違う組は、写す側の段数（平均は多い方）にそろえる。
    戻り値: (新しい列のリスト, dict(pairs=組の数, centers=真ん中の列の数, moved=いちばん大きく動いた量))"""
    K = len(cols)
    cols = [[Vector(p) for p in c] for c in cols]
    if K == 0:
        return cols, dict(pairs=0, centers=0, moved=0.0)

    def mir(p):
        return Vector((-p.x, p.y, p.z))
    means = [sum(c, Vector()) / len(c) for c in cols]
    if closed and K > 2:
        def cost(k):
            return sum((means[i] - mir(means[(k - i) % K])).length for i in range(K))
        k = min(range(K), key=cost)
        mate = [(k - i) % K for i in range(K)]
    else:
        mate = [K - 1 - i for i in range(K)]
    out = [None] * K
    n_pairs = n_centers = 0
    for i in range(K):
        j = mate[i]
        if j == i:
            out[i] = [Vector((0.0, p.y, p.z)) for p in cols[i]]
            n_centers += 1
        elif i < j:
            a, b = cols[i], cols[j]
            # 左（+X）にある方を a にする
            if means[i].x < means[j].x:
                a, b = b, a
            if src == "L":
                new_a = [p.copy() for p in a]
            elif src == "R":
                new_a = [mir(p) for p in b]
            else:
                n = max(len(a), len(b)) - 1
                ra, rb = _ab_resample_line(a, n), _ab_resample_line(b, n)
                new_a = [(p + mir(q)) * 0.5 for p, q in zip(ra, rb)]
            new_b = [mir(p) for p in new_a]
            if means[i].x < means[j].x:
                out[i], out[j] = new_b, new_a
            else:
                out[i], out[j] = new_a, new_b
            n_pairs += 1
    moved = 0.0
    for c0, c1 in zip(cols, out):
        if len(c0) == len(c1):
            moved = max([moved] + [(p - q).length for p, q in zip(c0, c1)])
    return out, dict(pairs=n_pairs, centers=n_centers, moved=moved)


def _ab_force_mirror_data(data, s):
    """解析の結果（列ごとの関節の位置）を、設定（ケージを左右対称に作る）どおりに強制的に左右対称にする。
    メッシュのケージ（スカート・布。枝分かれした布は除く）だけ。メッセージに足す文を返す（しなかったら空）。"""
    src = getattr(s, "ab_cage_mirror", "AUTO")
    if src not in ("AVG", "L", "R") or s.ab_mode not in ("SKIRT", "CLOTH"):
        return ""
    chains = data.get("chains") or []
    if data.get("cage_cols") is not None or len(chains) < 2:
        return ""
    closed = s.ab_mode == "SKIRT" and not data.get("log", {}).get("open")
    new, info = _ab_mirror_cols([c["pts"] for c in chains], closed, src)
    for c, pts in zip(chains, new):
        c["pts"] = pts
        c["rows"] = len(pts) - 1
    how = {"AVG": "左右の平均", "L": "左（+X）の形を右へ写す", "R": "右（-X）の形を左へ写す"}[src]
    return "。強制的に左右対称にしました（%s。左右の組 %d、真ん中 %d）" % (how, info["pairs"], info["centers"])


def _ab_cage_no_render(o):
    """ケージ（とハンドル）を、レンダーに映らない設定にする。
    「ワイヤー表示」は、ソリッド表示でしか効かない。レンダー表示（EEVEE・Cycles）ではケージの面が塗られてしまうので、
    カメラ・影・反射などに映らないようにして、線だけが見えるようにする。レンダリングの結果にも出さない。"""
    try:
        o.display_type = "WIRE"
        for k in ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission",
                  "visible_volume_scatter", "visible_shadow"):
            setattr(o, k, False)
        o.hide_render = True
    except Exception:
        pass


def _ab_give_over(cage, carry):
    """作り直したケージへ、前のケージの控えを入れる（ボーンを作ると、前に作ったボーンを置き換える）。"""
    for k, v in (carry or {}).items():
        cage[k] = v


class MMDPBE_OT_cage_create(Operator):
    bl_idname = "mmd_pbe.cage_create"
    bl_label = "ケージを作る"
    bl_description = ("選んだ頂点から、関節の位置に頂点を置いたワイヤーのケージを作り、その編集モードに入る。"
                      "ケージの頂点を動かしたり、辺を増やしたりして形を決めてから「ケージからボーンとウェイトを作成」を押す。"
                      "この時点では、モデルのボーンとウェイトは変わらない。"
                      "同じ名前のケージがあれば、それを作り直す（前のケージで作ったボーンは、次にボーンを作るときに置き換える）")

    @classmethod
    def description(cls, context, properties):
        try:
            s = context.scene.mmd_pbe
            ao = context.active_object
            if _ab_cage_from(ao) is not None:
                return ("選んでいるケージを消して、ケージを作ったときのメッシュの頂点から、同じ名前で作り直す。"
                        "前のケージで作ったボーンは、次に「ケージからボーンとウェイトを作成」を押したときに置き換える")
            arm = _ab_armature_of(ao) if ao is not None and ao.type == "MESH" else None
            if _ab_existing_cage(s, arm) is not None:
                return ("同じ名前のケージを消して、選んだ頂点から作り直す。"
                        "前のケージで作ったボーンは、次に「ケージからボーンとウェイトを作成」を押したときに置き換える")
        except Exception:
            pass
        return cls.bl_description
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        # ケージ（かそのハンドル）を選んでいるなら、そのケージを、作ったときの頂点から同じ名前で作り直す
        src = _ab_cage_from(context.active_object)
        if src is not None:
            got = _ab_targets_from_cage(context, src)
            if not got.get("error"):
                s = _AbOverride(s, ab_name=src.get("base", "") or s.ab_name)
                got["old"] = src
        else:
            got = _ab_gather_targets(context)
            if not got.get("error"):
                got["targets"], got["start"] = _ab_start_fix(got["targets"], got["arm"], s)
        if got.get("error"):
            self.report({"ERROR"}, got["error"])
            return {"CANCELLED"}
        arm = got["arm"]
        MMDPBE_OT_cage_create._start_text = _ab_start_text(got.get("start"))
        if s.ab_mode == "CLOTH" and getattr(s, "ab_cloth_branch", False):
            # 布が途中で枝分かれしていれば、幹のケージと枝ごとのケージを作る
            sp = _ab_branch_split(got["targets"], arm)
            if sp is not None:
                return self._branching(context, s, got, arm, sp)
        data = _ab_analyze(context, got["targets"], arm, s)
        if data.get("error"):
            _ab_restore_targets(context, got.get("restore_objs") or [o for o, _sl in got["targets"]], got["active"],
                                "EDIT" if got["was_edit"] else "OBJECT")
            self.report({"ERROR"}, data["error"])
            return {"CANCELLED"}
        is_chain = data.get("kind") == "CHAIN"
        is_strand = s.ab_mode == "STRAND"           # 房はチェーンと同じベジエカーブのケージ
        # 「ケージを左右対称に作る」: 片側だけ形が違っても（アクセサリーなど）、強制的に左右対称の形にする
        forced = "" if (is_chain or is_strand) else _ab_force_mirror_data(data, s)
        # 同じ名前のケージがあれば消して作り直す（前のケージで作ったボーンの名前などを引き継ぐ）
        old = got.get("old") or _ab_existing_cage(s, arm)
        carry = _ab_take_over(context, old) if old is not None else None
        if is_chain:
            cage = _ab_chain_cage_create(context, arm, data, s)
        elif is_strand:
            cage = _ab_strand_cage_create(context, arm, data, s)
        else:
            cage = _ab_cage_create(context, arm, data, s)
        _ab_give_over(cage, carry)
        _ab_coll_gather(context)
        s.ab_cage = cage
        _ab_touch_cage(context.scene, cage)
        _ab_show_in_local_views(context, cage)
        _ab_restore(context, cage, "EDIT")
        _tag_redraw_view3d()
        if is_strand:
            rows = [c["rows"] for c in data["chains"]]
            msg = "房のケージ（ベジエカーブ）を作りました: %d 本（親: %s）" % (len(rows), data["parent"] or "根元ごと")
        elif is_chain:
            lay = _ab_chain_layout(cage, arm, s)
            msg = "チェーンのケージ（ベジエカーブ）を作りました: 始点側 %d 本 ＋ 終点側 %d 本（親: %s / %s）" % (
                lay.get("k", 0), lay.get("n", 0) - lay.get("k", 0), data["parents"][0], data["parents"][1])
        else:
            rows = [c["rows"] for c in data["chains"]]
            msg = "ケージを作りました: %d 列 × %s 段（親: %s）" % (
                len(rows), ("%d" % rows[0]) if len(set(rows)) == 1 else "%d〜%d" % (min(rows), max(rows)), data["parent"])
            if s.ab_mode == "CLOTH":
                msg += "。布のある所だけに、両端を含めて列を並べた板のケージです"
            elif data.get("log", {}).get("open"):
                msg += "。途切れた所（約 %d°）には列を作らず、布のある所だけに並べました" % int(round(data["log"]["open"]))
            if forced:
                # 強制的に左右対称にしたケージ: ミラー編集もオンにする
                msg += forced
                if _ab_auto_mirror(cage):
                    msg += "。ミラー編集もオンにしました"
            else:
                msg += _ab_auto_mirror(cage)
                if not cage.data.use_mirror_x and getattr(s, "ab_cage_mirror", "AUTO") == "AUTO":
                    msg += "。左右対称ではありません（対称にするには「ケージを左右対称に作る」を「自動」以外にして作り直す）"
        if len(data["targets"]) > 1:
            msg += " / 対象 %d オブジェクト" % len(data["targets"])
        if got.get("skipped"):
            msg += "（アーマチュアが違う %d 個は外しました）" % got["skipped"]
        if carry is not None:
            msg = msg.replace("を作りました", "を作り直しました", 1)
        self.report({"INFO"}, msg + getattr(MMDPBE_OT_cage_create, "_start_text", "") + "。形を整えてから「ケージからボーンとウェイトを作成」")
        return {"FINISHED"}

    def _branching(self, context, s, got, arm, sp):
        data = _ab_branch_cage_data(context, got["targets"], arm, s, sp)
        if data.get("error"):
            _ab_restore_targets(context, got.get("restore_objs") or [o for o, _sl in got["targets"]], got["active"],
                                "EDIT" if got["was_edit"] else "OBJECT")
            self.report({"ERROR"}, data["error"])
            return {"CANCELLED"}
        old = got.get("old") or _ab_existing_cage(s, arm)
        carry = _ab_take_over(context, old) if old is not None else None
        cage = _ab_cage_create(context, arm, data, s)
        _ab_give_over(cage, carry)
        _ab_coll_gather(context)
        s.ab_cage = cage
        _ab_touch_cage(context.scene, cage)
        _ab_show_in_local_views(context, cage)
        _ab_restore(context, cage, "EDIT")
        _tag_redraw_view3d()
        rows = [c["rows"] for c in data["chains"]]
        msg = ("枝分かれした布のケージを作りました: 幹 %d 列 × %d 段、枝の先まで %d 段、枝 %d 本。"
               "幹の列がそのまま枝へ続き、枝の根元は幹の列の下の関節です"
               % (data["trunk_cols"], data["trunk_rows"], max(rows), data["branching"]))
        if data.get("shared"):
            msg += "。真ん中の列は分かれ目で止め、左右の枝の一番内側の列はその列の下の関節から始めます"
        msg += _ab_auto_mirror(cage)
        if carry is not None:
            msg = msg.replace("を作りました", "を作り直しました", 1)
        self.report({"INFO"}, msg + getattr(MMDPBE_OT_cage_create, "_start_text", "") + "。形を整えてから「ケージからボーンとウェイトを作成」")
        return {"FINISHED"}


class MMDPBE_OT_cage_root(Operator):
    bl_idname = "mmd_pbe.cage_root"
    bl_label = "根元の設定"
    bl_options = {"REGISTER", "UNDO"}
    add: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        if properties.add:
            return "ケージで選んでいる頂点を「根元」にする（ボーンの列は根元から始まる）"
        return "ケージで選んでいる頂点を「根元」から外す"

    def execute(self, context):
        cage = context.active_object
        if not _ab_is_cage(cage):
            self.report({"ERROR"}, "ケージを選び、編集モードで頂点を選んでから押してください")
            return {"CANCELLED"}
        mode = cage.mode
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        idx = [v.index for v in cage.data.vertices if v.select]
        g = cage.vertex_groups.get(_AB_ROOT_GROUP) or cage.vertex_groups.new(name=_AB_ROOT_GROUP)
        if self.add:
            g.add(idx, 1.0, "REPLACE")
        else:
            g.remove(idx)
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode=mode)
        self.report({"INFO"}, "%d 個の頂点を根元%s" % (len(idx), "にしました" if self.add else "から外しました"))
        return {"FINISHED"}


class MMDPBE_OT_cage_build(Operator):
    bl_idname = "mmd_pbe.cage_build"
    bl_label = "ケージからボーンとウェイトを作成"
    bl_description = ("ケージの形どおりにボーンを作り、ケージを基準にウェイトを入れる。"
                      "前にこのケージから作ったボーンは作り直す（ケージを直して何度でも押せる）")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        ao = context.active_object
        cage = _ab_cage_from(ao) or s.ab_cage
        if not _ab_is_cage(cage):
            self.report({"ERROR"}, "ケージがありません（先に「ケージを作る」を押してください）")
            return {"CANCELLED"}
        prev, mode = ao, (ao.mode if ao is not None else "OBJECT")
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")      # ケージの編集内容を確定させる
        _ab_coll_gather(context)
        res = (_ab_chain_build if _ab_is_chain(cage) else _ab_cage_build)(context, cage, s)
        if not res.get("error"):
            # 作り終えたら、カーブ・ハンドルの操作を終えて、ケージ（とハンドル）を隠す。
            # 対象のメッシュをオブジェクトモードで選んだ状態にする（続きは「カーブを編集」「ハンドルで変形」で、ケージがまた出る）
            if _ab_is_curve(cage):
                cage[_AB_FREE_KEY] = 1
            tgs = _ab_cage_targets(cage)
            nxt = tgs[0][0] if tgs else None
            if nxt is None or not nxt.visible_get():
                nxt = bpy.data.objects.get(cage.get("armature", "")) or prev
            if nxt is not None:
                _ab_restore(context, nxt, "OBJECT")
            for x in (cage, _ab_handle_of(cage)):
                try:
                    if x is not None and not x.hide_get():
                        x.hide_set(True)
                except Exception:
                    pass
            _ab_lock_watch(context.scene)
        elif prev is not None:
            _ab_restore(context, prev, mode)
        _tag_redraw_view3d()
        if res.get("error"):
            self.report({"ERROR"}, res["error"])
            return {"CANCELLED"}
        s.ab_cage = cage
        _ab_touch_cage(context.scene, cage)
        msg = "ケージから: %d 列 / ボーン %d 本 / 頂点 %d 個にウェイト（親: %s）" % (
            res["cols"], len(res["bones"]), res["verts"], res["parent"])
        if res.get("chain"):
            msg += " / 始点側 %d 本 ＋ 終点側 %d 本が合流（自動物理で、合流点をジョイントでつなげます）" % tuple(res["chain"])
        if cage.get("branching"):
            msg += " / 枝分かれ: 幹の列が枝 %d 本へ続く" % int(cage["branching"])
        if res.get("objects", 1) > 1:
            msg += " / 対象 %d オブジェクト" % res["objects"]
        if res["replaced"]:
            msg += "。前の %d 本は作り直しました" % res["replaced"]
        if res["note"]:
            msg += "。" + res["note"]
        msg += _ab_register_text(res.get("reg"))
        if _ab_release_select_lock(context):
            msg += "。オブジェクトを選べるよう、「ジョイントの動く範囲」の表示をオフにしました"
        self.report({"WARNING"} if res["note"] else {"INFO"}, msg)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# ハンドル: ケージ全体を、少ない制御点で変形する（VRoid Studio のガイドのような操作）。
#   ・輪のケージ（スカート）: ケージの面の上に、白い制御点（周りの点 × 段）を並べる。
#     点を動かすと、まわりのケージがなめらかに付いてくる（点の真下のケージは、点と同じだけ動く）。
#     変形はその場でケージの頂点に書き込むので、ボーン作成はいつでも今の形を使う
#   ・それ以外（線のケージなど）: ケージを囲む箱（ラティス）
#   「ハンドルを適用」でハンドルを消す（箱のハンドルは、変形をケージに焼き込んでから消す）。
# ---------------------------------------------------------------------

_AB_HANDLE_KEY = "mmd_pbe_cage_handle"      # ハンドル側: どのケージのハンドルか
_AB_HANDLE_MOD = "mmd_pbe_handle"            # ケージ側のモディファイアーの名前（箱のハンドル）
_AB_HANDLE_MODS = {"LATTICE", "MESH_DEFORM"}  # MESH_DEFORM は 4.83 のハンドル（残っていても動くように）
_AB_POINTS_KEY = "mmd_pbe_points"            # 点のハンドルの印
_AB_PT = {}                                  # 点のハンドルの計算用の控え（ハンドル名 → dict）。消えても作り直せる
_AB_BUSY = [False]


def _ab_handle_of(cage):
    """ケージのハンドル（メッシュかラティス）。無ければ None。"""
    try:
        o = cage.get("handle")
        if o is not None and getattr(o, "type", "") in {"LATTICE", "MESH"} and o.name in bpy.data.objects:
            return o
    except Exception:
        pass
    return None


def _ab_cage_from(o):
    """o がケージならそのまま、ケージのハンドルならそのケージを返す。どちらでもなければ None。"""
    if _ab_is_cage(o):
        return o
    try:
        if o is not None and o.type in {"LATTICE", "MESH"}:
            c = o.get(_AB_HANDLE_KEY)
            return c if _ab_is_cage(c) else None
    except Exception:
        pass
    return None


def _ab_is_points(hd):
    """点のハンドル（ケージの上の制御点）か。"""
    try:
        return hd is not None and hd.type == "MESH" and bool(hd.get(_AB_POINTS_KEY))
    except Exception:
        return False


def _ab_cage_coords(context, cage):
    """ケージの頂点の位置（ケージのローカル座標）。ハンドルで変形していれば、変形後の位置。"""
    me = cage.data
    hd = _ab_handle_of(cage)
    if _ab_is_points(hd):
        _ab_points_sync(cage, hd)           # 点のハンドルは、変形をケージの頂点へ直接書き込む
        return [v.co.copy() for v in me.vertices]
    if any(m.type in _AB_HANDLE_MODS and m.show_viewport and m.object is not None for m in cage.modifiers):
        dg = context.evaluated_depsgraph_get()
        dg.update()
        ev = cage.evaluated_get(dg)
        if len(ev.data.vertices) == len(me.vertices):
            return [v.co.copy() for v in ev.data.vertices]
    return [v.co.copy() for v in me.vertices]


def _ab_ring_columns(cage):
    """輪のケージ（面があり、列が 3 本以上で輪になっている）なら、列ごとの頂点番号の並びを返す。違えば None。"""
    if len(cage.data.polygons) == 0:
        return None
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return None
    P = _ab_cage_parse(cage, arm, "x")
    if P.get("error"):
        return None
    cols = [[a] + vs for a, vs in P["chains"]]
    if len(cols) < 3 or len({a for a, _vs in P["chains"]}) != len(cols):
        return None                         # 枝分かれがある・列が少ないケージは対象外
    # 隣の列と辺でつながって輪になっているか（根元どうし）
    roots = [c[0] for c in cols]
    es = {tuple(sorted(e.vertices)) for e in cage.data.edges}
    links = [tuple(sorted((roots[i], roots[(i + 1) % len(roots)]))) in es for i in range(len(roots))]
    if all(links):
        # 1 列目は、根元の頂点番号が一番小さい列に固定する（作ったときの 1 列目）。
        # 角度だけで決めると、正面の列が 0° と 360° の境目にあって、形を少し変えただけで並びが 1 列ずれる
        k0 = min(range(len(cols)), key=lambda i: cols[i][0])
        return cols[k0:] + cols[:k0]
    if links.count(False) == 1:
        # 途切れたスカートの開いた輪: つながっていない所の次の列から並べる（両端のある列の並び）
        j = links.index(False)
        k0 = (j + 1) % len(cols)
        return cols[k0:] + cols[:k0]
    return None


def _ab_cols_open(cage, cols):
    """列の並び cols が、開いた輪（最後の列と最初の列の根元が辺でつながっていない）か。"""
    try:
        es = {tuple(sorted(e.vertices)) for e in cage.data.edges}
        return tuple(sorted((cols[-1][0], cols[0][0]))) not in es
    except Exception:
        return False


def _ab_cr(f):
    """点を通るなめらかな補間（キャットマル・ロム）の、前後 4 点の重み。"""
    f2, f3 = f * f, f * f * f
    return ((-f3 + 2 * f2 - f) * 0.5, (3 * f3 - 5 * f2 + 2) * 0.5, (-3 * f3 + 4 * f2 + f) * 0.5, (f3 - f2) * 0.5)


def _ab_branch_columns(cage):
    """枝分かれした布のケージを、上から枝の先まで通しの列に並べる（点のハンドル用）。
    真ん中の列から左右の枝が分かれるときは、その列の上の部分を共有する 2 本の列にする。
    戻り値: 列ごとの頂点番号のリスト（左の端から右の端の順。どの列も段数が同じ）か None"""
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return None
    P = _ab_cage_parse(cage, arm, "x")
    if P.get("error"):
        return None
    co = P["co"]
    rootset = set(P["roots"])
    forks = {}
    for a, vs in P["chains"]:
        if a not in rootset:
            forks.setdefault(a, []).append(vs)
    cols = []
    for a, vs in P["chains"]:
        if a not in rootset:
            continue
        col = [a] + list(vs)
        kids = forks.get(col[-1])
        if not kids:
            cols.append(col)
            continue
        # 左右の枝の列: 前の列（同じ側）に近いほうを先にする
        prev_x = co[cols[-1][-1]].x if cols else 0.0
        kids = sorted(kids, key=lambda k_: -co[k_[-1]].x if prev_x > 0 else co[k_[-1]].x)
        for k_ in kids:
            cols.append(col + list(k_))
    if len(cols) < 2 or len({len(c) for c in cols}) != 1:
        return None
    return cols


def _ab_points_prep(uv, K, M, N, open_=False):
    """ケージの頂点ごとの、制御点（M × N 個）から変形を求めるための下ごしらえ。
    uv は頂点ごとの (列の番号 0〜K, 列に沿った位置 0〜1)。
    輪の方向は点を通るなめらかな補間、上下の方向は行き過ぎない補間（_ab_points_eval）にする。"""
    import numpy as np
    nv = len(uv)
    Wu = np.zeros((nv, M))
    j0 = np.zeros(nv, dtype=int)
    H = np.zeros((nv, 4))
    for vi, (u, v) in enumerate(uv):
        if open_:
            # 開いた輪: 両端の列に、両端の制御点が乗る（端は折り返さない）
            t = (u / max(K - 1, 1)) * (M - 1)
            i0 = min(max(int(math.floor(t)), 0), M - 2)
            wu = _ab_cr(min(max(t - i0, 0.0), 1.0))
            for k in range(4):
                Wu[vi, min(max(i0 - 1 + k, 0), M - 1)] += wu[k]
        else:
            t = (u / K) * M
            i0 = int(math.floor(t))
            wu = _ab_cr(t - i0)
            for k in range(4):
                Wu[vi, (i0 - 1 + k) % M] += wu[k]
        tv = min(max(v, 0.0), 1.0) * (N - 1)
        j = min(int(math.floor(tv)), N - 2)
        g = tv - j
        j0[vi] = j
        g2, g3 = g * g, g * g * g
        H[vi] = (2 * g3 - 3 * g2 + 1, g3 - 2 * g2 + g, -2 * g3 + 3 * g2, g3 - g2)     # エルミート補間の重み
    return dict(Wu=Wu, j0=j0, H=H)


def _ab_points_eval(d, disp):
    """制御点の動いた量 disp（M*N 個 × 3）から、ケージの頂点ごとの動く量を求める。
    上下の方向は、行き過ぎない傾き（隣どうしの差の調和平均。向きが変わる所は 0）を使う。
    点を通る普通の補間だと、裾だけ広げたときに途中の段が少し内側へへこむため。"""
    import numpy as np
    M, N = d["m"], d["n"]
    D = disp.reshape(N, M, 3)
    T = np.zeros_like(D)
    if N >= 2:
        dd = D[1:] - D[:-1]                         # 段と段の差
        T[0], T[-1] = dd[0], dd[-1]
        if N >= 3:
            a, b = dd[:-1], dd[1:]
            ok = (a * b) > 0.0
            T[1:-1] = np.where(ok, 2.0 * a * b / np.where(ok, a + b, 1.0), 0.0)
    j0, H = d["j0"], d["H"]
    A = (H[:, 0, None, None] * D[j0] + H[:, 1, None, None] * T[j0]
         + H[:, 2, None, None] * D[j0 + 1] + H[:, 3, None, None] * T[j0 + 1])        # 頂点 × 周りの点 × 3
    return np.einsum("vi,vic->vc", d["Wu"], A)


def _ab_points_build(cage, cols, n_around, n_levels, open_=False, keep_first=False):
    """輪のケージの面の上に並べる制御点（位置）と、ケージの頂点ごとの (u, v)。座標はケージのローカル。
    keep_first: 同じ頂点が 2 本の列に入っているとき（枝分かれの真ん中の列の上の部分）、先の列の (u, v) を使う。"""
    co = [v.co.copy() for v in cage.data.vertices]
    K = len(cols)
    lines = []
    uv = [None] * len(co)
    for ci, c in enumerate(cols):
        pts = [co[i] for i in c]
        seg = [(pts[i + 1] - pts[i]).length for i in range(len(pts) - 1)]
        L = max(sum(seg), 1e-9)
        lines.append((pts, seg, L))
        t = 0.0
        for k, i in enumerate(c):
            if not (keep_first and uv[i] is not None):
                uv[i] = (float(ci), t / L)
            if k < len(seg):
                t += seg[k]
    # 列に入っていない頂点（あとから足した頂点など）は、一番近い列の頂点と同じ扱いにする
    known = [i for i in range(len(co)) if uv[i] is not None]
    for i in range(len(co)):
        if uv[i] is None:
            j = min(known, key=lambda k: (co[k] - co[i]).length_squared)
            uv[i] = uv[j]

    def col_point(ci, v):
        pts, seg, L = lines[ci]
        t = min(max(v, 0.0), 1.0) * L
        for i, sl in enumerate(seg):
            if t <= sl or i == len(seg) - 1:
                return pts[i].lerp(pts[i + 1], min(1.0, t / sl) if sl > 0 else 0.0)
            t -= sl
        return pts[-1].copy()

    M, N = max(3, int(n_around)), max(2, int(n_levels))
    rest = []
    for j in range(N):
        v = j / (N - 1)
        for i in range(M):
            if open_:
                # 開いた輪: 両端の列の上にも点を置き、間を等間隔に分ける
                u = i * (K - 1) / (M - 1)
                c0 = min(int(math.floor(u)), K - 2)
                rest.append(col_point(c0, v).lerp(col_point(c0 + 1, v), u - c0))
                continue
            u = i * K / M
            c0 = int(math.floor(u))
            # 列の間は、隣り合う列を結ぶ直線の上（＝ケージの面の上）に置く
            rest.append(col_point(c0 % K, v).lerp(col_point((c0 + 1) % K, v), u - c0))
    return rest, uv, K, M, N


def _ab_points_data(cage, hd):
    """点のハンドルの計算用の控え（重みの行列など）。無ければ、ハンドルに持たせた値から作り直す。合わなければ None。"""
    import numpy as np
    nv = len(cage.data.vertices)
    d = _AB_PT.get(hd.name)
    if d is not None and d["nv"] == nv and d["cage"] == cage.name:
        return d
    try:
        M, N, K = int(hd["m"]), int(hd["n"]), int(hd["k"])
        uv = np.array(hd["uv"], dtype=float).reshape(-1, 2)
        base = np.array(hd["base"], dtype=float).reshape(-1, 3)
        rest = np.array(hd["rest"], dtype=float).reshape(-1, 3)
    except Exception:
        return None
    if len(uv) != nv or len(base) != nv or len(rest) != M * N:
        return None
    d = dict(nv=nv, cage=cage.name, base=base, rest=rest, last=None, m=M, n=N)
    tw = list(hd.get("twins", []))
    d["twins"] = [(int(tw[i]), int(tw[i + 1])) for i in range(0, len(tw) - 1, 2)]
    d.update(_ab_points_prep(uv, K, M, N, bool(hd.get("open"))))
    _AB_PT[hd.name] = d
    return d


def _ab_points_ctrl(cage, hd):
    """制御点の今の位置（ケージのローカル座標）。編集モード中は、編集中の位置。"""
    import numpy as np
    if hd.mode == "EDIT":
        import bmesh
        bm = bmesh.from_edit_mesh(hd.data)
        pts = [v.co.copy() for v in bm.verts]
    else:
        pts = [v.co.copy() for v in hd.data.vertices]
    T = cage.matrix_world.inverted() @ hd.matrix_world      # ハンドルをオブジェクトごと動かした分も含める
    return np.array([tuple(T @ p) for p in pts], dtype=float).reshape(-1, 3)


def _ab_points_ok(cage, hd):
    """点のハンドルが、いまのケージと合っているか（ケージの頂点や制御点を増減すると合わなくなる）。"""
    try:
        if len(hd["base"]) != len(cage.data.vertices) * 3:
            return False
        if hd.mode != "EDIT" and len(hd.data.vertices) * 3 != len(hd["rest"]):
            return False
        return True
    except Exception:
        return False


def _ab_points_sync(cage, hd):
    """点のハンドルの今の位置から、ケージの頂点を動かす。動かしたら True。"""
    import numpy as np
    if cage.mode == "EDIT":
        return False                        # ケージ自身を編集している間は触らない
    d = _ab_points_data(cage, hd)
    if d is None:
        return False
    me = cage.data
    cur = np.empty(d["nv"] * 3)
    me.vertices.foreach_get("co", cur)
    cur = cur.reshape(-1, 3)
    if d["last"] is not None and float(np.abs(cur - d["last"]).max()) > 1e-6:
        # ケージの頂点を直接直していたら、その分を「変形前の形」に取り込む（ハンドルの変形と両立させる）
        d["base"] = d["base"] + (cur - d["last"])
        hd["base"] = d["base"].ravel().tolist()
    ctrl = _ab_points_ctrl(cage, hd)
    if len(ctrl) != len(d["rest"]):
        return False
    for k_, tw in d.get("twins", ()):
        # 枝分かれの真ん中の列の上の部分: 重なって隠した制御点は、見えている相手と同じだけ動かす
        ctrl[k_] = ctrl[tw] - d["rest"][tw] + d["rest"][k_]
    new = d["base"] + _ab_points_eval(d, ctrl - d["rest"])
    d["last"] = new
    if float(np.abs(new - cur).max()) > 1e-6:
        me.vertices.foreach_set("co", new.ravel())
        me.update()
        return True
    return False


def _ab_active_pair():
    """いま操作しているケージと、その点のハンドル。無ければ (None, None)。"""
    try:
        ao = bpy.context.view_layer.objects.active
    except Exception:
        return None, None
    if ao is None or ao.type != "MESH":
        return None, None
    cage = _ab_cage_from(ao)
    if cage is None:
        return None, None
    hd = _ab_handle_of(cage)
    return (cage, hd) if _ab_is_points(hd) else (None, None)


_AB_LOCK_KEY = "mmd_pbe_ab_lock_prev"       # 4.91.0 がシーンに付けた印（残っていたら元へ戻して消す）
_AB_SEL_KEY = "mmd_pbe_ab_sel"              # オブジェクトに付ける印: ハンドル操作のために選択不可にした
_AB_SEL_ON = "mmd_pbe_ab_sel_on"            # シーンに付ける印: いま選択不可にしている（値はハンドルの名前）
_AB_FREE_KEY = "mmd_pbe_free"               # チェーンのケージに付ける印: カーブの操作を終えた（ほかを選べる）


def _ab_guard_target(ao):
    """ao を選んでいる間、ほかのオブジェクトを選択不可にするか。
    ハンドル（制御点・箱）と、チェーンのケージ（ベジエカーブそのものがハンドル）が当てはまる。
    カーブは細い線なので、守らないとオブジェクトモードで少しずれた所をクリックしただけで、
    下にあるメッシュが選ばれてしまい、カーブを選び直すのも難しい。"""
    try:
        if ao is None:
            return False
        if _AB_HANDLE_KEY in ao and _ab_cage_from(ao) is not None:
            return True
        return _ab_is_curve(ao) and not ao.get(_AB_FREE_KEY)
    except Exception:
        return False


def _ab_guard_restore(sc=None):
    """ハンドル操作のために選択不可にしたオブジェクトを、元へ戻す。戻した数を返す。"""
    n = 0
    for o in bpy.data.objects:
        try:
            if _AB_SEL_KEY in o:
                o.hide_select = False
                del o[_AB_SEL_KEY]
                n += 1
        except Exception:
            pass
    try:
        if sc is not None and _AB_SEL_ON in sc:
            del sc[_AB_SEL_ON]
    except Exception:
        pass
    return n


def _ab_guard_on(scene=None):
    """いま、ハンドル操作のために選択を止めているか。"""
    try:
        sc = scene if scene is not None else bpy.context.scene
        return _AB_SEL_ON in sc
    except Exception:
        return False


_AB_FACES_PREV = {}         # 3D ビュー（の番地） → ケージを編集する前の「面」の表示（オーバーレイの show_faces）


def _ab_faces_watch():
    """ケージ（メッシュ）を編集モードで触っている間は、3D ビューの編集モードの面の塗りを止めて、ワイヤーだけにする。
    ケージの編集を抜けたら、元の設定へ戻す（ケージ以外のメッシュの編集には影響しない）。"""
    try:
        ao = bpy.context.view_layer.objects.active
        on = (ao is not None and ao.type == "MESH" and ao.mode == "EDIT" and _ab_is_cage(ao))
        wm = bpy.context.window_manager
        spaces = [sp for w in wm.windows for a in w.screen.areas if a.type == "VIEW_3D"
                  for sp in a.spaces if sp.type == "VIEW_3D"]
        if on:
            for sp in spaces:
                key = sp.as_pointer()
                if key in _AB_FACES_PREV:
                    continue
                _AB_FACES_PREV[key] = bool(sp.overlay.show_faces)
                if sp.overlay.show_faces:
                    sp.overlay.show_faces = False
        elif _AB_FACES_PREV:
            _ab_faces_restore(spaces)
    except Exception:
        pass


def _ab_faces_restore(spaces=None):
    """ケージの編集で止めた「面」の表示を、元へ戻す。"""
    try:
        if spaces is None:
            wm = bpy.context.window_manager
            spaces = [sp for w in wm.windows for a in w.screen.areas if a.type == "VIEW_3D"
                      for sp in a.spaces if sp.type == "VIEW_3D"]
        for sp in spaces:
            prev = _AB_FACES_PREV.get(sp.as_pointer())
            if prev is not None and sp.overlay.show_faces != prev:
                sp.overlay.show_faces = prev
    except Exception:
        pass
    _AB_FACES_PREV.clear()


def _ab_lock_watch(scene=None):
    """ハンドル（制御点・箱・チェーンのカーブ）がアクティブな間は、ほかのオブジェクトを選択できなくする。
    オブジェクトモードで制御点のあたりをクリックすると、ケージやモデルが選ばれてしまい、
    そのまま動かすと別のものが動く。ハンドルがアクティブでなくなったら（適用・削除・操作を終える・
    アウトライナーで別のものを選ぶ）、元へ戻す。元から選択不可だったものには触らない。"""
    try:
        sc = scene if scene is not None else bpy.context.scene
        # 4.91.0 の印が残っていたら、「オブジェクトモードをロック」を元の値へ戻す
        if _AB_LOCK_KEY in sc:
            prev = bool(sc[_AB_LOCK_KEY])
            del sc[_AB_LOCK_KEY]
            if sc.tool_settings.lock_object_mode != prev:
                sc.tool_settings.lock_object_mode = prev
        ao = bpy.context.view_layer.objects.active
        on = _ab_guard_target(ao)
        if on:
            if sc.get(_AB_SEL_ON) == ao.name:
                return                      # もう止めてある
            if _AB_SEL_ON in sc:
                _ab_guard_restore(sc)       # 別のハンドルへ移った
            for o in sc.objects:
                if o == ao or o.hide_select:
                    continue
                o[_AB_SEL_KEY] = 0
                try:
                    o.select_set(False)
                except Exception:
                    pass
                o.hide_select = True
            sc[_AB_SEL_ON] = ao.name
        elif _AB_SEL_ON in sc:
            _ab_guard_restore(sc)
    except Exception:
        pass


@bpy.app.handlers.persistent
def _ab_on_depsgraph(scene, depsgraph=None):
    # 制御点を動かしている間、ケージをその場で付いてこさせる
    if _AB_BUSY[0]:
        return
    _ab_lock_watch(scene)
    _ab_faces_watch()
    cage, hd = _ab_active_pair()
    if cage is None:
        return
    _AB_BUSY[0] = True
    try:
        _ab_points_sync(cage, hd)
    except Exception:
        pass
    finally:
        _AB_BUSY[0] = False


@bpy.app.handlers.persistent
def _ab_on_undo(*_args):
    # 元に戻す・やり直すのあとは控えを捨てて、ハンドルの位置からケージを作り直す
    _AB_PT.clear()
    _ab_on_depsgraph(None)


def _ab_coll_timer():
    # 前の版で作ったケージ（シーン直下にある）を、ケージ用のコレクションへ集める。
    # ファイルを開いたあと・アドオンを読み込んだあとに 1 回だけ（ハンドラーの中ではデータを変えないよう、タイマーで行う）
    try:
        _ab_coll_gather(bpy.context)
    except Exception:
        pass
    return None


@bpy.app.handlers.persistent
def _ab_on_load(*_args):
    try:
        if not bpy.app.background and not bpy.app.timers.is_registered(_ab_coll_timer):
            bpy.app.timers.register(_ab_coll_timer, first_interval=1.0)
    except Exception:
        pass


# ---- 表示: ケージを黄緑の格子で、制御点を白い点で、配置予定のボーンを線で描く ----

_AB_COL_GRID = (0.74, 0.88, 0.16, 0.90)
_AB_COL_BONE = (0.25, 0.72, 1.00, 0.95)
_AB_COL_JOINT = (0.85, 0.95, 1.00, 1.00)
_AB_COL_ROOT = (1.00, 0.55, 0.15, 1.00)
_AB_COL_PT = (1.00, 1.00, 1.00, 1.00)
_AB_COL_PT_SEL = (1.00, 0.70, 0.05, 1.00)
_AB_COL_EDGE = (0.05, 0.05, 0.05, 1.00)
_ab_draw_handlers = []


def _ab_cage_live(cage):
    """ケージの今の形（頂点の位置・辺・根元の頂点）。編集モード中は、編集中の形。"""
    me = cage.data
    g = cage.vertex_groups.get(_AB_ROOT_GROUP)
    if cage.mode == "EDIT":
        import bmesh
        bm = bmesh.from_edit_mesh(me)
        co = [v.co.copy() for v in bm.verts]
        edges = [(e.verts[0].index, e.verts[1].index) for e in bm.edges]
        roots = []
        dl = bm.verts.layers.deform.active
        if g is not None and dl is not None:
            roots = [v.index for v in bm.verts if v[dl].get(g.index, 0.0) > 0.75]
        return co, edges, roots
    co = [v.co.copy() for v in me.vertices]
    edges = [tuple(e.vertices) for e in me.edges]
    roots = []
    if g is not None:
        gi = g.index
        roots = [v.index for v in me.vertices if any(x.group == gi and x.weight > 0.75 for x in v.groups)]
    return co, edges, roots


def _ab_preview_bones(co, edges, roots):
    """配置予定のボーン（始まりと終わりの頂点番号）。根元から辺をたどって、段が 1 つ増える辺がボーンになる。"""
    nbr = [[] for _ in co]
    for a, b in edges:
        nbr[a].append(b)
        nbr[b].append(a)
    level = {r: 0 for r in roots}
    queue = list(roots)
    k = 0
    while k < len(queue):
        v = queue[k]
        k += 1
        for n in nbr[v]:
            if n not in level:
                level[n] = level[v] + 1
                queue.append(n)
    segs = []
    for v in queue:
        if level[v] == 0:
            continue
        cands = [n for n in nbr[v] if level.get(n) == level[v] - 1]
        segs.append((min(cands, key=lambda n: (co[n] - co[v]).length_squared), v))
    return segs


def _ab_draw_lines(gpu, batch_for_shader, pts, color, width):
    if not pts:
        return
    try:
        sh = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        batch = batch_for_shader(sh, "LINES", {"pos": pts})
        sh.bind()
        sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
        sh.uniform_float("lineWidth", width)
        sh.uniform_float("color", color)
        batch.draw(sh)
    except Exception:
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
        batch = batch_for_shader(sh, "LINES", {"pos": pts})
        sh.bind()
        sh.uniform_float("color", color)
        batch.draw(sh)


def _ab_draw_points(gpu, batch_for_shader, pts, color, size):
    if not pts:
        return
    gpu.state.point_size_set(size)
    try:
        sh = gpu.shader.from_builtin("POINT_UNIFORM_COLOR")
    except Exception:
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(sh, "POINTS", {"pos": pts})
    sh.bind()
    sh.uniform_float("color", color)
    batch.draw(sh)


def _ab_draw_target(context):
    """描く対象（設定とケージ）。描かないときは (None, None)。"""
    try:
        s = context.scene.mmd_pbe
    except Exception:
        return None, None
    if not (s.ab_preview or s.ab_cage_color or s.ab_weight_preview):
        return None, None
    cage = _ab_cage_from(context.active_object)
    if cage is None:
        cage = s.ab_cage if _ab_is_cage(s.ab_cage) else None    # 選んでいなくても、パネルで指定中のケージは見せる
    if cage is None:
        return None, None
    try:
        if not cage.visible_get(viewport=context.space_data):
            return None, None
    except Exception:
        return None, None
    return s, cage


# ---- ウェイトの予定の表示: ボーンごとに色を決め、頂点をウェイトの割合で混ぜた色で塗る（PMX エディタのウェイト表示風） ----

_AB_WP = {"key": None, "data": None, "want": None, "t": 0.0}
_AB_COL_KEEP = (0.24, 0.24, 0.27)           # 新しいボーン以外（親や元のウェイト）に残る分の色
_AB_OCT = {"key": None, "bones": None}      # 八面体の形の控え


def _ab_bone_color(ci, r, n_cols=0):
    """ボーンの色（列 ci・段 r）。隣のボーンとは色相を少しずつずらす（段で 50°、列で約 70°）。
    大きく飛ばすと、混ざった所が灰色に濁って割合が読めない。輪の最後の列と最初の列も同じ差になるようにする。"""
    import colorsys
    step = (max(1, round(0.2 * n_cols)) / n_cols) if n_cols >= 3 else 0.2
    return colorsys.hsv_to_rgb((ci * step + r * 0.14) % 1.0, 0.9, 1.0)


def _ab_wp_key(cage, s, co, edges, roots):
    return (cage.name, len(edges), tuple(roots), round(float(s.ab_blend), 4), bool(s.ab_cage_mix),
            round(float(s.ab_weight_band), 4), hash(tuple(round(x, 5) for p in co for x in p)))


def _ab_wp_compute(context, cage, s):
    """ケージから振られる予定のウェイトを計算し、描くためのデータにする。できなければ None。
    戻り値: dict(cage, chunks, hue, verts, tris)。chunks は対象のメッシュごとの dict(obj, pos, col, epos)で、
    pos/col は三角形の頂点ごとの位置（ワールド）と色、epos は辺の位置。"""
    import numpy as np
    if _ab_is_chain(cage):
        return _ab_chain_wp(context, cage, s)
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return None
    items = [(o, sel) for o, sel, same in _ab_cage_targets(cage) if sel and same and o.mode != "EDIT"]
    if not items:
        return None
    if cage.mode == "EDIT":
        cage.update_from_editmode()
    strand = _ab_is_strand_curve(cage)
    if strand:
        fake = _ab_strand_fake(cage, arm, s)
        if fake is None:
            return None
        P = _ab_cage_parse(fake, arm, "x")
    else:
        P = _ab_cage_parse(cage, arm, "x", _ab_cage_coords(context, cage))
    if P.get("error"):
        return None
    Mi = arm.matrix_world.inverted()
    raw = []
    for obj, sel in items:
        me = obj.data
        co_all = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co_all)
        co_all = co_all.reshape(-1, 3)
        Mx = np.array([list(r) for r in (Mi @ obj.matrix_world)])
        raw.append((co_all, co_all[sel] @ Mx[:3, :3].T + Mx[:3, 3]))
    wmaps = _ab_cage_weights(P, np.concatenate([p for _c, p in raw]), max(0.0, float(s.ab_blend)), bool(s.ab_cage_mix),
                             float(s.ab_weight_band))
    hue = {}
    ring = (not strand) and len(cage.data.polygons) > 0
    for ci, (_a, vs) in enumerate(P["chains"]):
        for r, v in enumerate(vs):
            hue[v] = _ab_bone_color(ci, r, len(P["chains"]) if ring else 0)
    try:
        dg = context.evaluated_depsgraph_get()
    except Exception:
        dg = None
    chunks = []
    i = 0
    n_tris = 0
    for (obj, sel), (co_all, _pts) in zip(items, raw):
        me = obj.data
        nv = len(me.vertices)
        col = np.zeros((nv, 4), dtype=np.float32)
        col[:, 3] = 1.0
        for v in sel:
            w = wmaps[i]
            i += 1
            top = sorted(w.items(), key=lambda kv: -kv[1])[:4]          # 実際に振るときと同じく、上位 4 本
            tot = sum(x for _k, x in top)
            c = [0.0, 0.0, 0.0]
            keep = 1.0
            if tot > 0.0:
                keep = 0.0
                for k, x in top:
                    f = x / tot
                    if k == "ROOT" or k not in hue:
                        keep += f
                        continue
                    kc = hue[k]
                    c[0] += kc[0] * f
                    c[1] += kc[1] * f
                    c[2] += kc[2] * f
            # 新しいボーンの分は、混ぜても暗くならないよう明るさをそろえる。残りの分は暗い灰色で混ぜる
            mx = max(c)
            if mx > 1e-6:
                k2 = (1.0 - keep) / mx
                c = [x * k2 for x in c]
            col[v, :3] = [c[j] + _AB_COL_KEEP[j] * keep for j in range(3)]
        # 描く位置は、いま見えている形（ポーズやモディファイアーの後）。頂点の数が違えば、元の形
        pos = co_all
        try:
            em = obj.evaluated_get(dg).data
            if len(em.vertices) == nv:
                pos = np.empty(nv * 3)
                em.vertices.foreach_get("co", pos)
                pos = pos.reshape(-1, 3)
        except Exception:
            pass
        Wm = np.array([list(r) for r in obj.matrix_world])
        wpos = (pos @ Wm[:3, :3].T + Wm[:3, 3]).astype(np.float32)
        mask = np.zeros(nv, dtype=bool)
        mask[sel] = True
        me.calc_loop_triangles()
        lt = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", lt)
        lt = lt.reshape(-1, 3)
        lt = lt[mask[lt].all(axis=1)].ravel()
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)
        ed = ed[mask[ed].all(axis=1)].ravel()
        if len(lt) == 0:
            continue
        n_tris += len(lt) // 3
        chunks.append(dict(obj=obj.name, pos=np.ascontiguousarray(wpos[lt]), col=np.ascontiguousarray(col[lt]),
                           epos=np.ascontiguousarray(wpos[ed])))
    if not chunks:
        return None
    return dict(cage=cage.name, chunks=chunks, hue=hue, verts=len(wmaps), tris=n_tris)


def _ab_wp_timer():
    # ケージの形が落ち着いてから計算する（動かしている最中に毎回計算すると重い）
    import time
    w = _AB_WP
    want = w.get("want")
    if want is None:
        return None
    if time.time() - w["t"] < 0.15:
        return 0.05
    w["want"] = None
    name, key = want
    data = None
    try:
        cage = bpy.data.objects.get(name)
        s = bpy.context.scene.mmd_pbe
        if cage is not None and s.ab_weight_preview:
            data = _ab_wp_compute(bpy.context, cage, s)
    except Exception:
        data = None
    w["key"], w["data"] = key, data
    _tag_redraw_view3d()
    # 計算している間に形が変わって、次の依頼が来ていたら、続けて計算する（ここで止めると、次に画面が描かれるまで色が出ない）
    return 0.05 if w.get("want") is not None else None


def _ab_draw_weights(gpu, batch_for_shader, data, space):
    """ウェイトの予定を、モデルの面の上に色で描く。面とちらつかないよう、奥行きを少しだけ手前にずらす。
    対象のメッシュごとに描き、隠しているメッシュの分は描かない。"""
    proj = gpu.matrix.get_projection_matrix()

    def nearer(e):
        p = proj.copy()
        for j in range(4):
            p[2][j] -= e * p[3][j]
        return p

    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(False)
    gpu.state.face_culling_set("NONE")
    with gpu.matrix.push_pop_projection():
        for d in data.get("chunks", []):
            try:
                o = bpy.data.objects.get(d["obj"])
                if o is None or not o.visible_get(viewport=space):
                    continue
            except Exception:
                continue
            gpu.matrix.load_projection_matrix(nearer(2e-4))
            sh = gpu.shader.from_builtin("SMOOTH_COLOR")
            if d.get("batch") is None:
                try:
                    d["batch"] = batch_for_shader(sh, "TRIS", {"pos": d["pos"], "color": d["col"]})
                except Exception:
                    d["batch"] = batch_for_shader(sh, "TRIS", {"pos": d["pos"].tolist(), "color": d["col"].tolist()})
            sh.bind()
            d["batch"].draw(sh)
            if len(d["epos"]):
                gpu.matrix.load_projection_matrix(nearer(3e-4))
                sh = gpu.shader.from_builtin("UNIFORM_COLOR")
                if d.get("ebatch") is None:
                    try:
                        d["ebatch"] = batch_for_shader(sh, "LINES", {"pos": d["epos"]})
                    except Exception:
                        d["ebatch"] = batch_for_shader(sh, "LINES", {"pos": d["epos"].tolist()})
                sh.bind()
                sh.uniform_float("color", (0.08, 0.08, 0.12, 0.55))
                d["ebatch"].draw(sh)
    gpu.state.depth_mask_set(True)


def _ab_octa(a, b):
    """ボーン a→b の八面体（Blender のボーンと同じ形）。戻り値: (三角形 8 枚の頂点 24 個, 面ごとの明るさ 8 個)。"""
    y = b - a
    L = y.length
    if L < 1e-9:
        return None
    y = y / L
    ref = Vector((1.0, 0.0, 0.0)) if abs(y.x) < 0.6 else Vector((0.0, 1.0, 0.0))
    x = y.cross(ref).normalized()
    z = x.cross(y)
    w = 0.1 * L
    mid = a + y * w
    cs = [mid + x * w + z * w, mid + x * w - z * w, mid - x * w - z * w, mid - x * w + z * w]
    cen = (a + b) * 0.5
    light = Vector((-0.35, -0.60, 0.72)).normalized()
    tris, shade = [], []
    for i in range(4):
        c0, c1 = cs[i], cs[(i + 1) % 4]
        for tri in ((a, c0, c1), (b, c1, c0)):
            n = (tri[1] - tri[0]).cross(tri[2] - tri[0])
            if n.dot((tri[0] + tri[1] + tri[2]) / 3.0 - mid.lerp(cen, 0.2)) < 0.0:
                tri = (tri[0], tri[2], tri[1])          # 面は外向きにそろえる（裏面を描かないため）
                n = -n
            n = n.normalized() if n.length > 0 else n
            tris += list(tri)
            shade.append(0.50 + 0.50 * (0.5 + 0.5 * n.dot(light)))
    return tris, shade


def _ab_draw_bones(gpu, batch_for_shader, context, wco, segs, hue, alpha):
    """配置予定のボーンを八面体で描く。奥のボーンから順に描き、裏面は描かない。"""
    key = hash(tuple(round(x, 5) for p in wco for x in p)) ^ hash(tuple(segs))
    if _AB_OCT["key"] != key:
        bones = []
        for a, b in segs:
            o = _ab_octa(wco[a], wco[b])
            if o is not None:
                bones.append(((wco[a] + wco[b]) * 0.5, o[0], o[1], (a, b)))
        _AB_OCT["key"], _AB_OCT["bones"] = key, bones
    bones = _AB_OCT["bones"]
    rv3d = getattr(context, "region_data", None)
    if rv3d is not None:
        vm = rv3d.view_matrix
        r2 = (vm[2][0], vm[2][1], vm[2][2])
        bones = sorted(bones, key=lambda t: t[0].x * r2[0] + t[0].y * r2[1] + t[0].z * r2[2])   # 奥 → 手前
    pos, col = [], []
    for _c, tris, shade, v in bones:
        # 色は (始まり, 終わり) の組か、終わりの関節で引く（チェーンは合流点で終わりが重なるので組で持つ）
        base = ((hue.get(v) or hue.get(v[1])) if hue else None) or _AB_COL_BONE[:3]
        pos += tris
        for k in shade:
            c = (base[0] * k, base[1] * k, base[2] * k, alpha)
            col += [c, c, c]
    if not pos:
        return
    gpu.state.face_culling_set("BACK")
    try:
        sh = gpu.shader.from_builtin("SMOOTH_COLOR")
        batch = batch_for_shader(sh, "TRIS", {"pos": pos, "color": col})
        sh.bind()
        batch.draw(sh)
    finally:
        gpu.state.face_culling_set("NONE")


def _ab_draw_view():
    # ウェイトの予定・ケージの格子・配置予定のボーン（3D の空間に描く）
    context = bpy.context
    s, cage = _ab_draw_target(context)
    if cage is None:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    if _ab_is_chain(cage):
        _ab_chain_draw(context, s, cage, gpu, batch_for_shader)
        return
    strand = _ab_is_strand_curve(cage)
    try:
        if strand:
            # 房のカーブ: カーブを関節に取り直した線で、ボーンとウェイトの予定を描く（線はカーブそのもの）
            if cage.mode == "EDIT" and not bpy.app.timers.is_registered(_ab_chain_edit_timer):
                bpy.app.timers.register(_ab_chain_edit_timer, first_interval=0.1)
            arm_ = bpy.data.objects.get(cage.get("armature", ""))
            fake = _ab_strand_fake(cage, arm_, s) if arm_ is not None else None
            if fake is None:
                return
            co = [v.co.copy() for v in fake.data.vertices]
            edges = [tuple(e.vertices) for e in fake.data.edges]
            roots = [v.index for v in fake.data.vertices if v.groups]
        else:
            co, edges, roots = _ab_cage_live(cage)
    except Exception:
        return
    editing = cage.mode == "EDIT"
    if strand:
        editing = False                     # 点の選択の色は、カーブの制御点（画面の上の丸）で見せる
    if not editing and not strand and any(m.type in _AB_HANDLE_MODS and m.show_viewport for m in cage.modifiers):
        # 箱のハンドル（モディファイアー）で変形しているときは、変形後の形で描く
        try:
            ev = cage.evaluated_get(context.evaluated_depsgraph_get())
            if len(ev.data.vertices) == len(co):
                co = [v.co.copy() for v in ev.data.vertices]
        except Exception:
            pass
    mw = cage.matrix_world
    wco = [mw @ p for p in co]
    # ウェイトの予定: ケージの形や設定が変わっていたら、少し待ってから計算し直す（その間は前の結果を描く）
    wp = None
    if s.ab_weight_preview and roots:
        import time
        key = _ab_wp_key(cage, s, co, edges, roots)
        if _AB_WP["key"] != key:
            want = _AB_WP.get("want")
            if want is None or want[1] != key:
                _AB_WP["want"], _AB_WP["t"] = (cage.name, key), time.time()
            if not bpy.app.timers.is_registered(_ab_wp_timer):
                bpy.app.timers.register(_ab_wp_timer, first_interval=0.05)
        wp = _AB_WP["data"]
        if wp is not None and wp.get("cage") != cage.name:
            wp = None
    gpu.state.blend_set("ALPHA")
    try:
        if wp is not None:
            try:
                _ab_draw_weights(gpu, batch_for_shader, wp, context.space_data)
            except Exception:
                pass
        gpu.state.depth_test_set("NONE")
        # ケージの格子: いつも、ハンドル操作時と同じ黄緑の線で描く（Blender の黒・オレンジの細い線の上に重ねる）。
        # 編集モード中は、選んでいる辺を選択の色にして、頂点も描く（選択が見えるように）
        sel_v, sel_e = None, None
        if editing:
            try:
                import bmesh
                bm = bmesh.from_edit_mesh(cage.data)
                sel_v = [v.select for v in bm.verts]
                sel_e = [e.select for e in bm.edges]
            except Exception:
                sel_v = sel_e = None
        if s.ab_cage_color and strand:
            # カーブの形そのもの（全部の房）を黄緑の線で
            lw = float(getattr(s, "ab_cage_wire_width", 2.0))
            pts = []
            for line in _ab_curve_lines(cage):
                wl = [mw @ p for p in line]
                for i in range(len(wl) - 1):
                    pts += [wl[i], wl[i + 1]]
            _ab_draw_lines(gpu, batch_for_shader, pts, _AB_COL_GRID, lw)
        elif s.ab_cage_color:
            lw = float(getattr(s, "ab_cage_wire_width", 2.0))          # ワイヤーの幅（設定）
            if sel_e is not None and len(sel_e) == len(edges):
                _ab_draw_lines(gpu, batch_for_shader, [wco[i] for k, e in enumerate(edges) if not sel_e[k] for i in e],
                               _AB_COL_GRID, lw)
                _ab_draw_lines(gpu, batch_for_shader, [wco[i] for k, e in enumerate(edges) if sel_e[k] for i in e],
                               _AB_COL_PT_SEL, lw * 1.2)
            else:
                _ab_draw_lines(gpu, batch_for_shader, [wco[i] for e in edges for i in e], _AB_COL_GRID, lw)
        # 配置予定のボーン: 八面体。ウェイトを表示中は、そのボーンのウェイトと同じ色にする
        if s.ab_preview and roots:
            segs = _ab_preview_bones(co, edges, roots)
            _ab_draw_bones(gpu, batch_for_shader, context, wco, segs, wp.get("hue") if wp is not None else None,
                           0.55 if editing else 0.95)
            _ab_draw_points(gpu, batch_for_shader, [wco[r] for r in roots], _AB_COL_ROOT, 7.0)
        if s.ab_cage_color and sel_v is not None and len(sel_v) == len(wco):
            # 編集モードの頂点（線の下に隠れないよう、最後に描く）。選んでいる頂点は選択の色
            lw = float(getattr(s, "ab_cage_wire_width", 2.0))
            _ab_draw_points(gpu, batch_for_shader, [p for k, p in enumerate(wco) if not sel_v[k]], _AB_COL_EDGE, max(5.0, lw + 3.0))
            _ab_draw_points(gpu, batch_for_shader, [p for k, p in enumerate(wco) if sel_v[k]], _AB_COL_PT_SEL, max(7.0, lw + 5.0))
    except Exception:
        pass
    finally:
        gpu.state.point_size_set(1.0)
        gpu.state.blend_set("NONE")
        gpu.state.depth_mask_set(True)
        gpu.state.face_culling_set("NONE")
        gpu.state.depth_test_set("LESS_EQUAL")


def _ab_draw_pixel():
    # 制御点（画面の上に、丸い白い点で描く。選んでいる点はオレンジ）
    context = bpy.context
    s, cage = _ab_draw_target(context)
    if cage is None or not s.ab_cage_color:
        return
    region = context.region
    rv3d = getattr(context, "region_data", None)
    if region is None or rv3d is None:
        return
    hlines = []
    if _ab_is_curve(cage):
        # チェーン・房のカーブ: カーブの点とハンドルを、スカートの制御点と同じ見た目で描く
        got = _ab_chain_ctrl_points(context, cage)
        if got is None:
            return
        pts, hlines = got
    else:
        hd = _ab_handle_of(cage)
        if not _ab_is_points(hd):
            return
        try:
            if not hd.visible_get(viewport=context.space_data):
                return
            hw = hd.matrix_world
            if hd.mode == "EDIT":
                import bmesh
                bm = bmesh.from_edit_mesh(hd.data)
                pts = [(hw @ v.co, v.select, True) for v in bm.verts if not v.hide]
            else:
                pts = [(hw @ v.co, False, True) for v in hd.data.vertices]
        except Exception:
            return
    import gpu
    from gpu_extras.batch import batch_for_shader
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    try:
        ui = context.preferences.system.ui_scale
    except Exception:
        ui = 1.0
    rpt = float(getattr(s, "ab_handle_point_size", 4.6))      # 制御点の半径（設定）
    ring = [(math.cos(2 * math.pi * k / 14), math.sin(2 * math.pi * k / 14)) for k in range(14)]
    tris = {"edge": [], "pt": [], "sel": []}

    def disc(key, x, y, r):
        out = tris[key]
        for k in range(14):
            c0, c1 = ring[k], ring[(k + 1) % 14]
            out += [(x, y), (x + c0[0] * r, y + c0[1] * r), (x + c1[0] * r, y + c1[1] * r)]

    for p, sl, big in pts:
        q = location_3d_to_region_2d(region, rv3d, p)
        if q is None:
            continue
        # big = 制御点（大きい丸）。カーブのハンドルの先は、ひと回り小さい丸。大きさは設定（半径）、黒いふちは 1.6
        rad = rpt if big else rpt * 0.67
        disc("edge", q.x, q.y, (rad + 1.6) * ui)
        disc("sel" if sl else "pt", q.x, q.y, rad * ui)
    seg = []
    for a, b in hlines:
        qa = location_3d_to_region_2d(region, rv3d, a)
        qb = location_3d_to_region_2d(region, rv3d, b)
        if qa is not None and qb is not None:
            seg += [(qa.x, qa.y, 0.0), (qb.x, qb.y, 0.0)]
    gpu.state.blend_set("ALPHA")
    try:
        if seg:
            # ハンドルの線（黒いふちの上に白い線）
            lw = float(getattr(s, "ab_cage_wire_width", 2.0))
            _ab_draw_lines(gpu, batch_for_shader, seg, _AB_COL_EDGE, (lw * 0.7 + 2.0) * ui)
            _ab_draw_lines(gpu, batch_for_shader, seg, (0.92, 0.92, 0.92, 1.0), lw * 0.7 * ui)
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
        for key, col in (("edge", _AB_COL_EDGE), ("pt", _AB_COL_PT), ("sel", _AB_COL_PT_SEL)):
            if tris[key]:
                batch = batch_for_shader(sh, "TRIS", {"pos": tris[key]})
                sh.bind()
                sh.uniform_float("color", col)
                batch.draw(sh)
    except Exception:
        pass
    finally:
        gpu.state.blend_set("NONE")


def _ab_register():
    """描画と、制御点に付いてこさせる処理を登録する。再読み込みで古いものが残らないよう、先に外す。"""
    import sys
    _ab_unregister()
    _AB_PT.clear()
    for lst, fn in ((bpy.app.handlers.depsgraph_update_post, _ab_on_depsgraph),
                    (bpy.app.handlers.undo_post, _ab_on_undo), (bpy.app.handlers.redo_post, _ab_on_undo),
                    (bpy.app.handlers.load_post, _ab_on_undo), (bpy.app.handlers.load_post, _ab_on_load)):
        lst.append(fn)
    _ab_on_load()               # 読み込み直したときも、いまのシーンのケージを集める
    if not bpy.app.background:
        try:
            _ab_draw_handlers.append(bpy.types.SpaceView3D.draw_handler_add(_ab_draw_view, (), "WINDOW", "POST_VIEW"))
            _ab_draw_handlers.append(bpy.types.SpaceView3D.draw_handler_add(_ab_draw_pixel, (), "WINDOW", "POST_PIXEL"))
        except Exception:
            pass
    rt = sys.modules.get("_mmd_pbe_runtime")
    if rt is not None:
        rt.ab_draw_handlers = list(_ab_draw_handlers)


def _ab_unregister():
    import sys
    _ab_faces_restore()
    rt = sys.modules.get("_mmd_pbe_runtime")
    old = list(_ab_draw_handlers) + list(getattr(rt, "ab_draw_handlers", None) or [])
    del _ab_draw_handlers[:]
    for h in old:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, "WINDOW")
        except Exception:
            pass
    if rt is not None:
        rt.ab_draw_handlers = []
    try:
        if bpy.app.timers.is_registered(_ab_wp_timer):
            bpy.app.timers.unregister(_ab_wp_timer)
        if bpy.app.timers.is_registered(_ab_coll_timer):
            bpy.app.timers.unregister(_ab_coll_timer)
    except Exception:
        pass
    _AB_WP.update(key=None, data=None, want=None)
    _AB_OCT.update(key=None, bones=None)
    # 名前で探して外す（読み込み直す前の古い関数も残さない）
    for lst in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.undo_post,
                bpy.app.handlers.redo_post, bpy.app.handlers.load_post):
        for fn in list(lst):
            if getattr(fn, "__name__", "") in {"_ab_on_depsgraph", "_ab_on_undo", "_ab_on_load"} and \
                    getattr(fn, "__module__", "").endswith("ops_autobone"):
                try:
                    lst.remove(fn)
                except Exception:
                    pass


_AB_LAST_KEY = "mmd_pbe_ab_last_cage"       # シーンに付ける印: 最後に触ったケージの名前


def _ab_touch_cage(scene, cage):
    """最後に触ったケージとして覚える（作る・ボーンを作る・ハンドルで変形）。"""
    try:
        if cage.type == "MESH" and cage.visible_camera:
            _ab_cage_no_render(cage)        # 前の版で作ったケージも、レンダー表示で面を塗らないようにする
        scene[_AB_LAST_KEY] = cage.name
    except Exception:
        pass


def _ab_last_cage(scene):
    """最後に触ったケージ。無ければ、このシーンにあるケージのうち最後のもの。"""
    try:
        o = bpy.data.objects.get(scene.get(_AB_LAST_KEY, ""))
        if _ab_is_cage(o):
            return o
        cages = [x for x in scene.objects if _ab_is_cage(x)]
        return cages[-1] if cages else None
    except Exception:
        return None


def _ab_handle_remove(cage, hd):
    """ハンドルを消す（モディファイアーとデータも）。"""
    for m in [m for m in cage.modifiers if m.type in _AB_HANDLE_MODS and (m.object == hd or m.name == _AB_HANDLE_MOD)]:
        cage.modifiers.remove(m)
    _AB_PT.pop(hd.name, None)
    data, kind = hd.data, hd.type
    bpy.data.objects.remove(hd, do_unlink=True)
    try:
        (bpy.data.lattices if kind == "LATTICE" else bpy.data.meshes).remove(data)
    except Exception:
        pass
    try:
        del cage["handle"]
    except Exception:
        pass


class MMDPBE_OT_cage_handle(Operator):
    bl_idname = "mmd_pbe.cage_handle"
    bl_label = "ハンドルで変形"
    bl_description = ("ケージを変形するためのハンドルを作り、その編集モードに入る。"
                      "ハンドルを選んでいる間は、ほかのオブジェクトを選択できなくする（「ハンドル操作を終える」で戻る）。"
                      "輪のケージ（スカート）は、ケージの上に白い制御点が並ぶ。点を動かす・拡大すると、まわりのケージがなめらかに付いてくる。"
                      "それ以外のケージは、ケージを囲む箱になる。もうハンドルがあれば、その編集モードに入るだけ")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from mathutils import Matrix
        s = context.scene.mmd_pbe
        # 対象: 選んでいるケージ（かハンドル）→ パネルで指定中のケージ → 最後に触ったケージ
        cage = _ab_cage_from(context.active_object) or s.ab_cage or _ab_last_cage(context.scene)
        if not _ab_is_cage(cage):
            self.report({"ERROR"}, "ケージがありません（先に「ケージを作る」を押してください）")
            return {"CANCELLED"}
        # ボーンを作ったあとに隠したケージ（とケージ用のコレクション）を、また出して編集できるようにする
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        _ab_coll_link(context, cage)
        try:
            if cage.hide_get():
                cage.hide_set(False)
        except Exception:
            pass
        s.ab_cage = cage
        _ab_touch_cage(context.scene, cage)
        if _ab_is_curve(cage):
            # チェーン・房のケージはベジエカーブそのものがハンドル。カーブの編集モードへ入る
            s.ab_cage = cage
            if context.object is not None and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            _ab_coll_gather(context)
            try:
                if _AB_FREE_KEY in cage:
                    del cage[_AB_FREE_KEY]          # カーブを選んでいる間は、ほかを選択不可にする
            except Exception:
                pass
            _ab_show_in_local_views(context, cage)
            _ab_restore(context, cage, "EDIT")
            _tag_redraw_view3d()
            self.report({"INFO"}, "カーブの編集に入りました（白い丸が点）。点やハンドルを動かすと、ボーンの位置が付いてきます。"
                                  "終えるまで、ほかのオブジェクトは選択できません")
            return {"FINISHED"}
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        _ab_coll_gather(context)
        try:
            if cage.hide_get():
                cage.hide_set(False)        # ボーンを作ったあとに隠したケージを、また出す
        except Exception:
            pass
        hd = _ab_handle_of(cage)
        info = ""
        if _ab_is_points(hd) and not _ab_points_ok(cage, hd):
            # ケージの頂点や制御点の数が変わって合わなくなったハンドルは、今の形から作り直す
            _ab_handle_remove(cage, hd)
            hd = None
            info = "ケージの形が変わっていたので、ハンドルを作り直しました。"
        if hd is None:
            if not len(cage.data.vertices):
                self.report({"ERROR"}, "ケージに頂点がありません")
                return {"CANCELLED"}
            for m in [m for m in cage.modifiers if m.name == _AB_HANDLE_MOD]:
                cage.modifiers.remove(m)
            name = cage.name + "_Handle"
            branch = bool(cage.get("branching"))
            cols = _ab_branch_columns(cage) if branch else _ab_ring_columns(cage)
            if cols is not None:
                # 輪のケージ: ケージの面の上に制御点を並べる（点だけのメッシュ）。途切れたスカートは開いた輪
                # 枝分かれした布: 上から枝の先まで通しの列の上に、列ごとに 1 列ずつ（枝と枝の間に点を置かない）
                open_ = True if branch else _ab_cols_open(cage, cols)
                rest, uv, K, M, N = _ab_points_build(cage, cols, len(cols) if branch else s.ab_handle_cols,
                                                     s.ab_handle_w, open_, keep_first=branch)
                hm = bpy.data.meshes.new(name)
                hm.from_pydata([tuple(p) for p in rest], [], [])
                hm.update()
                hm.vertices.foreach_set("select", [False] * len(hm.vertices))
                hd = bpy.data.objects.new(name, hm)
                _ab_coll_link(context, hd)
                hd.matrix_world = cage.matrix_world.copy()
                hd.show_in_front = True
                hd[_AB_POINTS_KEY] = 1
                hd["m"], hd["n"], hd["k"] = M, N, K
                if open_:
                    hd["open"] = 1
                hd["rest"] = [x for p in rest for x in p]
                hd["base"] = [x for v in cage.data.vertices for x in v.co]
                hd["uv"] = [x for t in uv for x in t]
                twins = []
                if branch:
                    # 真ん中の列の上の部分で重なる制御点: 後の方を隠し、前の方と同じだけ動かす
                    eps = 1e-6
                    for j in range(N):
                        for i in range(1, M):
                            k_ = j * M + i
                            for i2 in range(i):
                                if (rest[k_] - rest[j * M + i2]).length < eps:
                                    twins += [k_, j * M + i2]
                                    hm.vertices[k_].hide = True
                                    break
                    hd["twins"] = twins
                    info += "ケージの列の上に制御点を置きました（%d 列 × %d 段。枝と枝の間には置きません）。" % (M, N)
                else:
                    info += "ケージの上に制御点を置きました（周り %d 点 × %d 段）。" % (M, N)
            else:
                cos = [v.co for v in cage.data.vertices]
                lo = Vector((min(c.x for c in cos), min(c.y for c in cos), min(c.z for c in cos)))
                hi = Vector((max(c.x for c in cos), max(c.y for c in cos), max(c.z for c in cos)))
                size = hi - lo
                big = max(size.x, size.y, size.z, 1e-6)
                size = Vector((max(size.x, big * 0.05), max(size.y, big * 0.05), max(size.z, big * 0.05))) * 1.05
                ld = bpy.data.lattices.new(name)
                ld.points_u = ld.points_v = max(2, int(s.ab_handle_uv))
                ld.points_w = max(2, int(s.ab_handle_w))
                # 補間は B スプライン（Blender の標準）。点を通る方式は行き過ぎて波打つので使わない
                ld.interpolation_type_u = ld.interpolation_type_v = ld.interpolation_type_w = "KEY_BSPLINE"
                hd = bpy.data.objects.new(name, ld)
                _ab_coll_link(context, hd)
                # ケージと同じ向きで、ケージをちょうど囲む大きさにする。
                # ラティスの点は 1 単位おきに並ぶ（4 点なら -1.5〜1.5）ので、軸ごとに（点の数 - 1）で割る
                hd.matrix_world = (cage.matrix_world @ Matrix.Translation((lo + hi) * 0.5)
                                   @ Matrix.Diagonal((size.x / (ld.points_u - 1), size.y / (ld.points_v - 1),
                                                      size.z / (ld.points_w - 1), 1.0)))
                hd.show_in_front = True
                mod = cage.modifiers.new(_AB_HANDLE_MOD, "LATTICE")
                mod.object = hd
                info += "箱のハンドルを作りました（%d×%d×%d 点）。" % (ld.points_u, ld.points_v, ld.points_w)
            hd[_AB_HANDLE_KEY] = cage
            cage["handle"] = hd
            _AB_PT.pop(hd.name, None)       # 同じ名前の古い控えが残っていたら捨てる
            if cage.type == "MESH" and cage.data.use_mirror_x and _ab_is_points(hd):
                # ケージがミラー編集なら、制御点もそろえてミラーにする
                ok, _al = _ab_handle_symmetrize(cage, hd)
                if ok:
                    info += "ケージと同じく、制御点もミラー編集です。"
        else:
            info = "ハンドルの編集に入りました。"
        s.ab_cage = cage
        _ab_show_in_local_views(context, cage, hd)
        _ab_restore(context, hd, "EDIT")
        if _ab_is_points(hd):
            try:
                context.tool_settings.mesh_select_mode = (True, False, False)   # 点だけのメッシュは、頂点選択でないと選べない
            except Exception:
                pass
        _tag_redraw_view3d()
        self.report({"INFO"}, info + "点を動かす・拡大するとケージが変形します")
        return {"FINISHED"}


class MMDPBE_OT_cage_handle_end(Operator):
    bl_idname = "mmd_pbe.cage_handle_end"
    bl_label = "ハンドル操作を終える"
    bl_description = ("ハンドルの編集を抜けて、ほかのオブジェクトを選べる状態へ戻す。ハンドルと変形は残るので、"
                      "「ハンドルで変形」を押せば続きができる")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        cage = _ab_cage_from(context.active_object) or s.ab_cage
        if not _ab_is_cage(cage):
            _ab_guard_restore(context.scene)
            self.report({"WARNING"}, "ケージがありません（選択の制限だけ外しました）")
            return {"FINISHED"}
        chain = _ab_is_curve(cage)
        if chain:
            cage[_AB_FREE_KEY] = 1                  # 「カーブを編集」を押すまで、選んでいてもほかを選べる
        _ab_restore(context, cage, "OBJECT")
        _ab_lock_watch(context.scene)
        _tag_redraw_view3d()
        self.report({"INFO"}, "%sを終えました。ほかのオブジェクトを選べます" % ("カーブの操作" if chain else "ハンドル操作"))
        return {"FINISHED"}


class MMDPBE_OT_cage_handle_select(Operator):
    bl_idname = "mmd_pbe.cage_handle_select"
    bl_label = "制御点を選択"
    bl_description = "選んでいる制御点と同じ輪（同じ高さ）、または同じ列（縦の並び）の制御点をまとめて選ぶ"
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(
        items=[("RING", "輪", "選んでいる点と同じ高さの点を、1 周ぶん選ぶ"),
               ("COLUMN", "列", "選んでいる点と同じ縦の並びの点を、上から裾まで選ぶ"),
               ("ALL", "すべて", "すべての制御点を選ぶ")], default="RING")

    @classmethod
    def description(cls, context, properties):
        return {"RING": "選んでいる制御点と同じ輪（同じ高さ）の点を、1 周ぶん選ぶ",
                "COLUMN": "選んでいる制御点と同じ列（縦の並び）の点を、上から裾まで選ぶ",
                "ALL": "すべての制御点を選ぶ"}.get(properties.mode, cls.bl_description)

    def execute(self, context):
        import bmesh
        hd = context.active_object
        if not _ab_is_points(hd) or hd.mode != "EDIT":
            self.report({"ERROR"}, "制御点の編集中に使います（「ハンドルで変形」を押してください）")
            return {"CANCELLED"}
        M, N = int(hd["m"]), int(hd["n"])
        bm = bmesh.from_edit_mesh(hd.data)
        bm.verts.ensure_lookup_table()
        if len(bm.verts) != M * N:
            self.report({"ERROR"}, "制御点の数が変わっています。「ハンドルで変形」を押すと作り直します")
            return {"CANCELLED"}
        sel = [v.index for v in bm.verts if v.select]
        if self.mode != "ALL" and not sel:
            self.report({"WARNING"}, "先に制御点を 1 つ以上選んでください")
            return {"CANCELLED"}
        rows = {i // M for i in sel}
        cols = {i % M for i in sel}
        n = 0
        for v in bm.verts:
            on = (self.mode == "ALL" or (self.mode == "RING" and v.index // M in rows)
                  or (self.mode == "COLUMN" and v.index % M in cols))
            if on and not v.hide:
                v.select = True
                n += 1
        bm.select_flush_mode()
        bmesh.update_edit_mesh(hd.data, loop_triangles=False, destructive=False)
        _tag_redraw_view3d()
        self.report({"INFO"}, "制御点を %d 個選びました" % n)
        return {"FINISHED"}


class MMDPBE_OT_cage_handle_apply(Operator):
    bl_idname = "mmd_pbe.cage_handle_apply"
    bl_label = "ハンドルを適用"
    bl_description = "ハンドルでの変形をケージの頂点に残して、ハンドルを消す。そのあとは頂点を直接直せる"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        cage = _ab_cage_from(context.active_object) or s.ab_cage
        hd = _ab_handle_of(cage) if _ab_is_cage(cage) else None
        if hd is None:
            self.report({"ERROR"}, "適用するハンドルがありません")
            return {"CANCELLED"}
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")      # ハンドルの編集内容を確定させる
        coords = _ab_cage_coords(context, cage)
        for v, c in zip(cage.data.vertices, coords):
            v.co = c
        _ab_handle_remove(cage, hd)
        cage.data.update()
        _ab_restore(context, cage, "EDIT")
        _tag_redraw_view3d()
        self.report({"INFO"}, "ハンドルの変形をケージに残しました")
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 列数・段数の変更: ケージを作ったあとでも、いまの形を保ったまま格子を作り直す。
#   ケージ（かそのハンドル）を選んでいる間に「列数」「段数」の欄を変えると、その場で作り直す。
#   数を行き来しても形が崩れないよう、形を変えていない間は、最初の格子から取り直す。
# ---------------------------------------------------------------------

_AB_GRID_MSG = [""]         # 作り直せなかった理由（パネルに出す）


def _ab_cage_grid(cage):
    """ケージの格子（列ごとの頂点番号の並び）を読む。戻り値: ("RING" か "LINES", 列のリスト)。読めなければ (None, 理由)。"""
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return None, "ケージのアーマチュアが見つかりません"
    if cage.get("branching"):
        # 取り直すと枝と枝の間にも面が張られて、枝分かれが無くなる
        return None, "枝分かれした布のケージは、列数・段数を変えられません（変えるときは「ケージを作る」からやり直す）"
    cols = _ab_ring_columns(cage)
    if cols is not None:
        if len({len(c) for c in cols}) != 1:
            return None, "列ごとに段数が違うケージは、列数・段数を変えられません"
        return ("OPEN" if _ab_cols_open(cage, cols) else "RING"), cols
    if len(cage.data.polygons):
        return None, "格子の形が崩れているケージは、列数・段数を変えられません"
    P = _ab_cage_parse(cage, arm, "x")
    if P.get("error"):
        return None, P["error"]
    if len({a for a, _vs in P["chains"]}) != len(P["chains"]):
        return None, "枝分かれのあるケージは、段数を変えられません"
    return "LINES", [[a] + vs for a, vs in P["chains"]]


def _ab_line_len(pts):
    """折れ線の長さ。"""
    return sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1))


def _ab_resample_even(pts, n):
    """折れ線 pts を、なめらかな曲線の上で、長さが等しい n 本（n+1 点）に取り直す。両端はそのまま。"""
    if n < 1 or len(pts) < 2:
        return [p.copy() for p in pts]
    dense = _ab_resample_line(pts, max(64, 16 * (len(pts) - 1)))
    acc = [0.0]
    for i in range(len(dense) - 1):
        acc.append(acc[-1] + (dense[i + 1] - dense[i]).length)
    total = acc[-1]
    if total <= 1e-12:
        return [pts[0].copy() for _ in range(n + 1)]
    out = [pts[0].copy()]
    k = 0
    for r in range(1, n):
        L = total * r / n
        while k < len(acc) - 2 and acc[k + 1] < L:
            k += 1
        seg = max(1e-12, acc[k + 1] - acc[k])
        out.append(dense[k].lerp(dense[k + 1], (L - acc[k]) / seg))
    out.append(pts[-1].copy())
    return out


def _ab_resample_line(pts, n):
    """折れ線 pts を、n 本（n+1 点）に取り直す。なめらかな曲線の上に置き、両端はそのまま。"""
    m = len(pts) - 1
    if n == m or m < 1:
        return [p.copy() for p in pts]
    out = []
    for r in range(n + 1):
        t = r * m / n
        j = min(int(math.floor(t + 1e-9)), m - 1)
        w = _ab_cr(min(max(t - j, 0.0), 1.0))
        p = Vector()
        for k in range(4):
            p += pts[min(max(j - 1 + k, 0), m)] * w[k]
        out.append(p)
    out[0], out[-1] = pts[0].copy(), pts[-1].copy()
    return out


def _ab_resample_ring(grid, k_new, split=False):
    """輪に並んだ列 grid（列 × 段の位置）を、k_new 列に取り直す（輪の方向に、なめらかな曲線で補間）。
    split: 左右で分けた輪（列 c が (c+0.5)/K 周の所）。取り直しても半列ずれたままにする。"""
    K = len(grid)
    if k_new == K:
        return grid
    out = []
    for c in range(k_new):
        u = ((c + 0.5) * K / k_new - 0.5) if split else c * K / k_new
        c0 = int(math.floor(u + 1e-9))
        w = _ab_cr(min(max(u - c0, 0.0), 1.0))
        col = []
        for r in range(len(grid[0])):
            p = Vector()
            for k in range(4):
                p += grid[(c0 - 1 + k) % K][r] * w[k]
            col.append(p)
        out.append(col)
    return out


def _ab_resample_open(grid, k_new):
    """開いた輪に並んだ列 grid を、k_new 列に取り直す（両端の列はそのまま、間はなめらかな曲線で補間）。"""
    K = len(grid)
    if k_new == K or K < 2:
        return grid
    out = []
    for c in range(k_new):
        u = c * (K - 1) / max(k_new - 1, 1)
        c0 = min(int(math.floor(u + 1e-9)), K - 2)
        w = _ab_cr(min(max(u - c0, 0.0), 1.0))
        col = []
        for r in range(len(grid[0])):
            p = Vector()
            for k in range(4):
                p += grid[min(max(c0 - 1 + k, 0), K - 1)][r] * w[k]
            col.append(p)
        out.append(col)
    out[0] = [p.copy() for p in grid[0]]
    out[-1] = [p.copy() for p in grid[-1]]
    return out


def _ab_grid_uv(grid):
    """格子の頂点ごとの (列の番号, 列に沿った位置 0〜1)。頂点の並び（列ごと・上から）と同じ順の、平らなリスト。"""
    uv = []
    for ci, col in enumerate(grid):
        seg = [(col[i + 1] - col[i]).length for i in range(len(col) - 1)]
        L = max(sum(seg), 1e-9)
        t = 0.0
        for k in range(len(col)):
            uv += [float(ci), t / L]
            if k < len(seg):
                t += seg[k]
    return uv


def _ab_cage_regrid(context, cage, n_cols=None, n_rows=None):
    """ケージの列数・段数を変える。いまの形は保つ。None の方は今のまま。
    戻り値: dict(cols, rows, changed) か dict(error=文)。"""
    import json
    if _ab_is_curve(cage):
        return dict(cols=2, rows=0, changed=False)      # カーブのケージは、いつもカーブから取り直すので何もしない
    editing = cage.mode == "EDIT"
    if editing:
        cage.update_from_editmode()         # 編集中の形を読めるようにする
    hd = _ab_handle_of(cage)
    if any(m.type == "MESH_DEFORM" for m in cage.modifiers):
        return dict(error="先に「ハンドルを適用」を押してください（古い形式のハンドルは、頂点の数を変えると外れます）")
    kind, cols = _ab_cage_grid(cage)
    if kind is None:
        return dict(error=cols)
    me = cage.data
    cur = [[me.vertices[i].co.copy() for i in c] for c in cols]
    K = len(cur)
    rows_now = [len(c) - 1 for c in cur]
    ring_like = kind in ("RING", "OPEN")
    k_new = K if (n_cols is None or not ring_like) else max(3, int(n_cols))
    rows_new = rows_now if n_rows is None else [max(1, int(n_rows))] * K
    if ring_like:
        rows_new = [rows_new[0]] * k_new
    if k_new == K and rows_new == rows_now:
        return dict(cols=K, rows=rows_now[0], changed=False)
    # 取り直しの元: 前回の作り直しから形を変えていなければ、最初の格子を使う
    src = cur
    flat = [x for v in me.vertices for x in v.co]        # 頂点の番号順（前回の作り直しの結果と比べる）
    try:
        out = cage.get("grid_out")
        if out is not None and len(out) == len(flat) and max(abs(a - b) for a, b in zip(out, flat)) < 1e-5:
            old = [[Vector(p) for p in c] for c in json.loads(cage["grid_src"])]
            if ring_like or len(old) == K:
                src = old
    except Exception:
        src = cur
    if src is cur:
        cage["grid_src"] = json.dumps([[[round(x, 6) for x in p] for p in c] for c in cur])
    if kind == "RING":
        grid = _ab_resample_ring([_ab_resample_line(c, rows_new[0]) for c in src], k_new, bool(cage.get("split")))
    elif kind == "OPEN":
        grid = _ab_resample_open([_ab_resample_line(c, rows_new[0]) for c in src], k_new)
    else:
        grid = [_ab_resample_line(c, rows_new[i]) for i, c in enumerate(src)]
    verts, edges, faces, idx = [], [], [], []
    for col in grid:
        row = list(range(len(verts), len(verts) + len(col)))
        verts += [tuple(p) for p in col]
        idx.append(row)
        edges += [(row[r], row[r + 1]) for r in range(len(row) - 1)]
    if ring_like:
        for c in range(k_new if kind == "RING" else k_new - 1):
            a, b = idx[c], idx[(c + 1) % k_new]
            faces += [(a[r], a[r + 1], b[r + 1], b[r]) for r in range(len(a) - 1)]
    roots = [row[0] for row in idx]
    g = cage.vertex_groups.get(_AB_ROOT_GROUP) or cage.vertex_groups.new(name=_AB_ROOT_GROUP)
    _AB_BUSY[0] = True
    try:
        if editing:
            import bmesh
            bm = bmesh.from_edit_mesh(me)
            bmesh.ops.delete(bm, geom=list(bm.verts), context="VERTS")
            dl = bm.verts.layers.deform.verify()
            vs = [bm.verts.new(p) for p in verts]
            # 消した頂点の場所が使い回されて、並びが作った順にならない。番号を振って並べ直す
            for i, v in enumerate(vs):
                v.index = i
            bm.verts.sort()
            bm.verts.index_update()
            bm.verts.ensure_lookup_table()
            vs = [bm.verts[i] for i in range(len(verts))]      # 並べ直すと前の参照は別の頂点を指すので、取り直す
            for r in roots:
                vs[r][dl][g.index] = 1.0
            if faces:
                for fc in faces:
                    bm.faces.new([vs[i] for i in fc])
            else:
                for a, b in edges:
                    bm.edges.new((vs[a], vs[b]))
            bm.normal_update()
            bmesh.update_edit_mesh(me, loop_triangles=True, destructive=True)
        else:
            me.clear_geometry()
            me.from_pydata(verts, [] if faces else edges, faces)
            me.update()
            me.vertices.foreach_set("select", [False] * len(me.vertices))
            me.edges.foreach_set("select", [False] * len(me.edges))
            me.polygons.foreach_set("select", [False] * len(me.polygons))
            # 頂点グループの名前はメッシュ側にあり、clear_geometry で消えるので、取り直す
            g = cage.vertex_groups.get(_AB_ROOT_GROUP) or cage.vertex_groups.new(name=_AB_ROOT_GROUP)
            g.add(roots, 1.0, "REPLACE")
        new_flat = [x for v in verts for x in v]
        cage["grid_out"] = new_flat
        cage["grid_k"], cage["grid_r"] = k_new, (rows_new[0] if len(set(rows_new)) == 1 else 0)
        # 制御点のハンドルは、いまの位置を「動かす前」として付け直す（ケージの頂点の数が変わったため）
        if _ab_is_points(hd):
            hd["rest"] = [float(x) for p in _ab_points_ctrl(cage, hd) for x in p]
            hd["base"] = new_flat
            hd["uv"] = _ab_grid_uv(grid)
            hd["k"] = k_new
            _AB_PT.pop(hd.name, None)
    finally:
        _AB_BUSY[0] = False
    return dict(cols=k_new, rows=rows_new[0], changed=True)


def _ab_grid_prop_update(s, context, which):
    """「列数」「段数」の欄を変えたとき、ケージ（かそのハンドル）を選んでいれば、その場で格子を作り直す。"""
    import sys
    rt = sys.modules.get("_mmd_pbe_runtime")
    if getattr(rt, "ab_no_regrid", False):
        return                              # アドオンの読み込み直しで値を書き戻している間は、何もしない
    try:
        cage = _ab_cage_from(context.active_object)
    except Exception:
        cage = None
    if cage is None or _AB_PRESET_LOADING[0]:
        return                              # プリセットの読み込みで値を入れている間は、ケージを作り直さない
    if _ab_is_curve(cage):
        _tag_redraw_view3d()                # カーブのケージは表示を描き直すだけ（本数はカーブから取り直す）
        return
    if which == "rows" and s.ab_rows <= 0:
        return                              # 0（自動）は、作るときだけの指定
    try:
        res = _ab_cage_regrid(context, cage, n_cols=s.ab_cols if which == "cols" else None,
                              n_rows=s.ab_rows if which == "rows" else None)
        _AB_GRID_MSG[0] = res.get("error", "")
    except Exception as e:
        _AB_GRID_MSG[0] = "作り直しに失敗しました: %s" % e
    _tag_redraw_view3d()


def _ab_cage_counts(cage):
    """ケージの列数と段数（格子のまま保たれているときだけ）。分からなければ None。"""
    try:
        k, r = int(cage.get("grid_k", 0)), int(cage.get("grid_r", 0))
        if cage.mode == "EDIT":
            return (k, r) if k > 0 and r > 0 else None
        nv = len(cage.data.vertices)
        if k > 0 and r > 0 and nv == k * (r + 1):
            return k, r
        # 控えが無い・合わないケージ（前の版で作ったもの、手で直したもの）は、根元の頂点の数から数える
        g = cage.vertex_groups.get(_AB_ROOT_GROUP)
        if g is None:
            return None
        gi = g.index
        k = sum(1 for v in cage.data.vertices if any(x.group == gi and x.weight > 0.75 for x in v.groups))
        if k > 0 and nv % k == 0 and nv // k >= 2:
            return k, nv // k - 1
    except Exception:
        pass
    return None


class MMDPBE_OT_cage_regrid(Operator):
    bl_idname = "mmd_pbe.cage_regrid"
    bl_label = "この数にする"
    bl_description = "ケージの列数・段数を、上の「列数」「段数」の欄の数に合わせて作り直す。いまの形は保つ（段数が 0 のときは、段数は変えない）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        cage = _ab_cage_from(context.active_object) or s.ab_cage
        if not _ab_is_cage(cage):
            self.report({"ERROR"}, "ケージがありません")
            return {"CANCELLED"}
        res = _ab_cage_regrid(context, cage, n_cols=s.ab_cols, n_rows=s.ab_rows if s.ab_rows > 0 else None)
        _AB_GRID_MSG[0] = res.get("error", "")
        _tag_redraw_view3d()
        if res.get("error"):
            self.report({"ERROR"}, res["error"])
            return {"CANCELLED"}
        self.report({"INFO"}, "ケージを %d 列 × %d 段にしました" % (res["cols"], res["rows"]))
        return {"FINISHED"}


def _ab_cage_delete(cage):
    """ケージと、そのハンドルを消す（メッシュなどのデータも）。作ったボーンとウェイトは残る。"""
    hd = _ab_handle_of(cage)
    if hd is not None:
        _ab_handle_remove(cage, hd)
    me, kind = cage.data, cage.type
    bpy.data.objects.remove(cage, do_unlink=True)
    try:
        if me is not None and me.users == 0:
            (bpy.data.curves if kind == "CURVE" else bpy.data.meshes).remove(me)
    except Exception:
        pass


def _ab_local_space(context):
    """いまの 3D ビュー（パネルを押した所）。無ければ、いちばん大きい 3D ビュー。戻り値: (window, area, region, space)"""
    area = context.area if (context.area is not None and context.area.type == "VIEW_3D") else None
    win = context.window
    if area is None:
        best = None
        for w in context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == "VIEW_3D" and (best is None or a.width * a.height > best[1].width * best[1].height):
                    best = (w, a)
        if best is None:
            return None, None, None, None
        win, area = best
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    return win, area, region, area.spaces.active


class MMDPBE_OT_cage_local_view(Operator):
    bl_idname = "mmd_pbe.cage_local_view"
    bl_label = "ケージとモデルだけを表示"
    bl_description = ("ケージ（とそのハンドル）と、ケージを作ったモデル（対象のメッシュ）だけをローカル表示にする。"
                      "ローカル表示中に押すと、元の表示へ戻る")
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        win, area, region, sp = _ab_local_space(context)
        if sp is None or region is None:
            self.report({"ERROR"}, "3D ビューが見つかりません")
            return {"CANCELLED"}
        ov = dict(window=win, area=area, region=region)
        if sp.local_view is not None:
            # ローカル表示を抜ける（選択とモードはそのまま）
            with context.temp_override(**ov):
                bpy.ops.view3d.localview(frame_selected=False)
            _tag_redraw_view3d()
            self.report({"INFO"}, "元の表示へ戻しました")
            return {"FINISHED"}
        cage = _ab_cage_from(context.active_object) or (s.ab_cage if _ab_is_cage(s.ab_cage) else None)
        if cage is None:
            self.report({"ERROR"}, "ケージがありません（先に「ケージを作る」を押してください）")
            return {"CANCELLED"}
        objs = [cage]
        hd = _ab_handle_of(cage)
        if hd is not None:
            objs.append(hd)
        objs += [o_ for o_, _sl, _ok in _ab_cage_targets(cage) if o_ not in objs]
        objs = [o_ for o_ in objs if o_.name in context.view_layer.objects]
        prev_active = context.view_layer.objects.active
        prev_mode = prev_active.mode if prev_active is not None else "OBJECT"
        prev_sel = [o_ for o_ in context.view_layer.objects if o_.select_get()]
        # ハンドル操作中は、ケージも「選択不可」になっている。ローカル表示に入るには選んでいる必要があるので、少しだけ外す
        cage_hs = cage.hide_select
        entered = None
        _AB_BUSY[0] = True              # 途中で選択の見張り（ハンドル操作中の選択不可）が動かないように
        try:
            with context.temp_override(**ov):
                if context.object is not None and context.object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                for o_ in context.view_layer.objects:
                    try:
                        o_.select_set(False)
                    except Exception:
                        pass
                # ローカル表示に入れるのはケージだけ（選択できないオブジェクトがあっても入れられるように）。
                # ほかは、ローカル表示に入ってから足す
                cage.hide_select = False
                cage.hide_set(False)
                cage.select_set(True)
                context.view_layer.objects.active = cage
                entered = bpy.ops.view3d.localview(frame_selected=True)
                cage.hide_select = cage_hs
                for o_ in objs:
                    try:
                        o_.hide_set(False)
                        o_.local_view_set(sp, True)
                    except Exception:
                        pass
                # 選択とモードを元へ戻す
                for o_ in context.view_layer.objects:
                    try:
                        o_.select_set(o_ in prev_sel)
                    except Exception:
                        pass
                if prev_active is not None:
                    context.view_layer.objects.active = prev_active
                    if prev_mode != "OBJECT":
                        try:
                            bpy.ops.object.mode_set(mode=prev_mode)
                        except Exception:
                            pass
        finally:
            cage.hide_select = cage_hs
            _AB_BUSY[0] = False
        _tag_redraw_view3d()
        if sp.local_view is None:
            self.report({"ERROR"}, "ローカル表示に入れませんでした（%s）" % (entered,))
            return {"CANCELLED"}
        self.report({"INFO"}, "ケージと %s だけを表示しました（もう一度押すと元へ戻る）" % "・".join(
            o_.name for o_ in objs if o_ is not cage and o_ is not hd))
        return {"FINISHED"}


def _ab_mirror_pairs(co, tol):
    """位置 co（Vector のリスト、ケージの空間）の左右の組。X を反転した位置にいちばん近い頂点どうしで、互いにそうなっている組。
    戻り値: (組 [(i, j)]（i < j）, 真ん中の頂点 [i], 組にならない頂点 [i])"""
    from mathutils import kdtree
    n = len(co)
    kd = kdtree.KDTree(n)
    for i, p in enumerate(co):
        kd.insert(p, i)
    kd.balance()
    near = []
    for p in co:
        _q, j, d = kd.find(Vector((-p.x, p.y, p.z)))
        near.append((j, d))
    pairs, centers, alone = [], [], []
    for i in range(n):
        j, d = near[i]
        if 2.0 * abs(co[i].x) <= 0.1 * tol:
            centers.append(i)               # 真ん中の線の上（同じ位置に重なった点があっても、相手にしない）
            continue
        if d > tol:
            alone.append(i)
        elif j == i:
            centers.append(i)
        elif near[j][0] == i and near[j][1] <= tol and 2.0 * abs(co[j].x) > 0.1 * tol:
            if i < j:
                pairs.append((i, j))
        else:
            alone.append(i)
    return pairs, centers, alone


def _ab_cage_symmetrize(cage, apply=True):
    """ケージを左右対称にそろえる。頂点 1 つずつではなく、列どうしで左右の組を決める
    （列の頂点の平均を X で反転した位置にいちばん近い列が、互いにそうなっている組。真ん中の列は自分自身）。
    組になった列は、段ごとに、片方を X で反転した位置との平均へ。真ん中の列は X=0 へ。
    組にならない列がある（片側だけの布など）、組の段数が違うときは何も動かさない。
    戻り値: dict(pairs=頂点の組の数, centers=真ん中の頂点の数, alone=組にならない列の数, moved=いちばん大きく動いた量)"""
    import bmesh
    me = cage.data
    editing = cage.mode == "EDIT"
    if editing:
        cage.update_from_editmode()
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return dict(pairs=0, centers=0, alone=-1, moved=0.0)
    P = _ab_cage_parse(cage, arm, "x")
    if P.get("error"):
        return dict(pairs=0, centers=0, alone=-1, moved=0.0)
    co = [v.co.copy() for v in me.vertices]
    rootset = set(P["roots"])
    cols = [([a] if a in rootset else []) + list(vs) for a, vs in P["chains"]]
    means = [sum((co[i] for i in c), Vector()) / len(c) for c in cols]
    n = len(cols)
    # 列の間隔（列の平均どうしのいちばん近い距離の中ほど）。組にしてよい離れは、その 0.35 倍まで
    gaps = sorted(min((means[i] - means[j]).length for j in range(n) if j != i) for i in range(n)) if n > 1 else [1.0]
    tol = 0.35 * max(1e-6, gaps[len(gaps) // 2])
    mate = []
    for i in range(n):
        m = Vector((-means[i].x, means[i].y, means[i].z))
        j = min(range(n), key=lambda k: (means[k] - m).length)
        mate.append(j if (means[j] - m).length <= tol else None)
    vpairs, vcenters, alone = [], [], 0
    for i in range(n):
        j = mate[i]
        if j is None or mate[j] != i or len(cols[i]) != len(cols[j]):
            alone += 1
        elif j == i:
            vcenters += cols[i]
        elif i < j:
            vpairs += list(zip(cols[i], cols[j]))
    if alone:
        return dict(pairs=0, centers=0, alone=alone, moved=0.0)
    new = {}
    for i, j in vpairs:
        a, b = co[i], co[j]
        m = Vector(((a.x - b.x) * 0.5, (a.y + b.y) * 0.5, (a.z + b.z) * 0.5))
        new[i] = m
        new[j] = Vector((-m.x, m.y, m.z))
    for i in vcenters:
        new[i] = Vector((0.0, co[i].y, co[i].z))
    moved = max([(new[i] - co[i]).length for i in new] + [0.0])
    if apply and new:
        if editing:
            bm = bmesh.from_edit_mesh(me)
            bm.verts.ensure_lookup_table()
            for i, p in new.items():
                bm.verts[i].co = p
            bmesh.update_edit_mesh(me)
        else:
            for i, p in new.items():
                me.vertices[i].co = p
            me.update()
    return dict(pairs=len(vpairs), centers=len(vcenters), alone=0, moved=moved)


def _ab_handle_symmetrize(cage, hd):
    """点のハンドルを左右対称にそろえて、X ミラーを入れる（片側の制御点を動かすと、反対側も動く）。
    組は、変形前の位置（rest）を X で反転した位置にいちばん近い点どうし。いまの位置と rest の両方を平均でそろえる。
    戻り値: (そろえたか, 組にならない点の数)"""
    import bmesh
    import numpy as np
    if hd is None or not _ab_is_points(hd):
        return False, 0
    rest = [Vector(hd["rest"][i:i + 3]) for i in range(0, len(hd["rest"]), 3)]
    if len(rest) < 2:
        return False, 0
    gaps = sorted(min((rest[i] - rest[j]).length for j in range(len(rest)) if j != i) for i in range(len(rest)))
    gaps = [g for g in gaps if g > 1e-6] or [1.0]
    pairs, centers, alone = _ab_mirror_pairs(rest, 0.25 * gaps[len(gaps) // 2])
    if alone:
        return False, len(alone)
    editing = hd.mode == "EDIT"
    if editing:
        bm = bmesh.from_edit_mesh(hd.data)
        bm.verts.ensure_lookup_table()
        vs = list(bm.verts)
    else:
        vs = list(hd.data.vertices)
    if len(vs) != len(rest):
        return False, 0
    pos = [v.co.copy() for v in vs]

    def avg(a, b):
        return Vector(((a.x - b.x) * 0.5, (a.y + b.y) * 0.5, (a.z + b.z) * 0.5))
    for i, j in pairs:
        r = avg(rest[i], rest[j])
        rest[i], rest[j] = r, Vector((-r.x, r.y, r.z))
        q = avg(pos[i], pos[j])
        vs[i].co, vs[j].co = q, Vector((-q.x, q.y, q.z))
    for i in centers:
        rest[i] = Vector((0.0, rest[i].y, rest[i].z))
        vs[i].co = Vector((0.0, pos[i].y, pos[i].z))
    hd["rest"] = [x for p in rest for x in p]
    if editing:
        bmesh.update_edit_mesh(hd.data)
    else:
        hd.data.update()
    _AB_PT.pop(hd.name, None)               # 計算の控えは rest が変わったので作り直す
    hd.data.use_mirror_x = True
    hd.data.use_mirror_topology = False
    try:
        _ab_points_sync(cage, hd)           # そろえた分をケージへ
    except Exception:
        pass
    return True, 0


class MMDPBE_OT_cage_mirror(Operator):
    bl_idname = "mmd_pbe.cage_mirror"
    bl_label = "ミラー編集（左右）"
    bl_description = ("ケージの編集を左右対称にする（オン/オフ）。オンにすると、ケージを左右対称にそろえてから、"
                      "Blender の X ミラーを入れる。片側の頂点を動かすと、反対側も同じように動く。"
                      "ハンドル（制御点）が左右対称なら、ハンドルにも入れる")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        cage = _ab_cage_from(context.active_object) or (s.ab_cage if _ab_is_cage(s.ab_cage) else None)
        if cage is None or cage.type != "MESH":
            self.report({"ERROR"}, "ミラー編集は、メッシュのケージ（スカート・布）で使えます")
            return {"CANCELLED"}
        me = cage.data
        hd = _ab_handle_of(cage)
        if me.use_mirror_x:
            me.use_mirror_x = False
            if hd is not None and hd.type == "MESH":
                hd.data.use_mirror_x = False
            _tag_redraw_view3d()
            self.report({"INFO"}, "ミラー編集をオフにしました")
            return {"FINISHED"}
        r = _ab_cage_symmetrize(cage)
        if r["alone"] < 0:
            self.report({"ERROR"}, "ケージの列を読み取れません（根元の頂点を確かめてください）")
            return {"CANCELLED"}
        if r["alone"]:
            self.report({"ERROR"}, "左右対称でないケージなのでミラーできません（反対側に相手の無い列が %d 本。"
                        "片側だけの布などは、ふつうに編集してください）" % r["alone"])
            return {"CANCELLED"}
        me.use_mirror_x = True
        me.use_mirror_topology = False
        msg = "ミラー編集をオンにしました: 左右の組 %d、真ん中 %d" % (r["pairs"], r["centers"])
        if r["moved"] > 1e-5:
            msg += "（左右対称にそろえるため、いちばん大きく %.3f 動かしました）" % r["moved"]
        if hd is not None and _ab_is_points(hd):
            ok, h_alone = _ab_handle_symmetrize(cage, hd)
            if ok:
                msg += "。ハンドルの制御点も左右対称にそろえて、ミラーします"
            else:
                msg += "。ハンドルの制御点は左右の相手が無い点があるので、ミラーしません（「ハンドルを適用」してから作り直すと対称になります）"
        _tag_redraw_view3d()
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_cage_delete(Operator):
    bl_idname = "mmd_pbe.cage_delete"
    bl_label = "ケージを削除"
    bl_description = ("ケージと、そのハンドル（制御点・箱）を削除する。作ったボーンとウェイトは残る。"
                      "削除すると、このケージからの作り直し（前のボーンの置き換え）はできなくなる")
    bl_options = {"REGISTER", "UNDO"}

    all: bpy.props.BoolProperty(name="すべて", default=False,
                                description="このシーンにあるケージを、隠しているものも含めてすべて削除する")

    @classmethod
    def description(cls, context, properties):
        if properties.all:
            return ("このファイルにあるケージとハンドルを、隠しているものも含めてすべて削除する。"
                    "作ったボーンとウェイトは残る")
        return cls.bl_description

    def execute(self, context):
        s = context.scene.mmd_pbe
        cur = _ab_cage_from(context.active_object) or (s.ab_cage if _ab_is_cage(s.ab_cage) else None)
        if self.all:
            cages = [o for o in bpy.data.objects if _ab_is_cage(o)]
        else:
            cages = [cur] if cur is not None else []
        if not cages:
            self.report({"ERROR"}, "削除するケージがありません")
            return {"CANCELLED"}
        # 削除のあとにアクティブにするもの: ケージのアーマチュア（無ければ対象のメッシュ）
        ref = cur if cur is not None else cages[0]
        nxt = bpy.data.objects.get(ref.get("armature", "")) or bpy.data.objects.get(ref.get("target", ""))
        try:
            if context.object is not None and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        n = nh = 0
        for c in cages:
            nh += 1 if _ab_handle_of(c) is not None else 0
            _ab_cage_delete(c)
            n += 1
        # ハンドルだけ残っているもの（ケージを手で消したあと）も片づける
        if self.all:
            for o in [o for o in bpy.data.objects if _AB_HANDLE_KEY in o and _ab_cage_from(o) is None]:
                data, kind = o.data, o.type
                bpy.data.objects.remove(o, do_unlink=True)
                try:
                    (bpy.data.lattices if kind == "LATTICE" else bpy.data.meshes).remove(data)
                except Exception:
                    pass
                nh += 1
        _AB_PT.clear()
        _AB_WP.update(key=None, data=None, want=None)
        _AB_OCT.update(key=None, bones=None)
        _AB_GRID_MSG[0] = ""
        _ab_coll_cleanup(context.scene)             # ケージが無くなったら、コレクションも片づける
        _ab_lock_watch(context.scene)
        try:
            if nxt is not None and nxt.name in context.view_layer.objects and nxt.visible_get():
                _ab_restore(context, nxt, "OBJECT")
        except Exception:
            pass
        _tag_redraw_view3d()
        self.report({"INFO"}, "ケージ %d 個とハンドル %d 個を削除しました（ボーンとウェイトは残ります）" % (n, nh))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# チェーン（両端固定）: 腰の鎖のように、両端がモデルにつながったもの。
#   ボーンの親子は輪にできないので、両端から 1 列ずつ伸ばして途中の 1 点で合流させる
#   （長い列＝始点側、短い列＝終点側。合流点は、自動物理がジョイントでつなぐ）。
#   形はベジエカーブのケージで決める。カーブの編集モードで点やハンドルを動かすと、
#   ボーンの位置がその場で付いてくる。
# ---------------------------------------------------------------------

_AB_CHAIN_KIND = "CHAIN"
_AB_CHAIN_SEEN = {}         # カーブ名 → 編集中に最後に読んだ形の目印（変わったら描き直す）


def _ab_is_chain(o):
    """チェーンのケージ（ベジエカーブ）か。"""
    try:
        return o is not None and o.type == "CURVE" and bool(o.get(_AB_CAGE_KEY)) and o.get("kind") == _AB_CHAIN_KIND
    except Exception:
        return False


# ---------------------------------------------------------------------
# 房（1本ずつ）のケージ: チェーンと同じベジエカーブ。房ごとに 1 本のスプライン（始点が根元）。
# ボーンを作るときは、スプラインを長さで等分して関節にし、線のケージ（メッシュ）と同じ方法で作る。
# ---------------------------------------------------------------------
_AB_STRAND_KIND = "STRAND"


def _ab_is_strand_curve(o):
    """房のケージ（ベジエカーブ）か。"""
    try:
        return o is not None and o.type == "CURVE" and bool(o.get(_AB_CAGE_KEY)) and o.get("kind") == _AB_STRAND_KIND
    except Exception:
        return False


def _ab_is_curve(o):
    """カーブのケージ（チェーンか房）か。カーブそのものがハンドルになる。"""
    return _ab_is_chain(o) or _ab_is_strand_curve(o)


def _ab_bezier_fill(sp, ctrl):
    """ベジエのスプライン sp に、点 ctrl（Vector）を通るなめらかな曲線を入れる。"""
    sp.bezier_points.add(len(ctrl) - len(sp.bezier_points))
    for i, bp in enumerate(sp.bezier_points):
        p = ctrl[i]
        prev = ctrl[i - 1] if i > 0 else None
        nxt = ctrl[i + 1] if i + 1 < len(ctrl) else None
        # ハンドルは、前後の点を結ぶ向きに 1/3 ずつ（点を通るなめらかな曲線になる）
        if prev is not None and nxt is not None:
            d = (nxt - prev) / 6.0
            hl, hr = p - d, p + d
        elif nxt is not None:
            hl, hr = p - (nxt - p) / 3.0, p + (nxt - p) / 3.0
        else:
            hl, hr = p - (p - prev) / 3.0, p + (p - prev) / 3.0
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "ALIGNED"
        bp.handle_left, bp.handle_right = hl, hr
        bp.select_control_point = bp.select_left_handle = bp.select_right_handle = False


def _ab_curve_lines(cage, res=24):
    """カーブのケージの全部のスプラインを、細かい折れ線（カーブのローカル座標）にする。"""
    from mathutils.geometry import interpolate_bezier
    out = []
    try:
        splines = list(cage.data.splines)
    except Exception:
        return out
    for sp in splines:
        line = []
        if sp.type == "BEZIER":
            bp = sp.bezier_points
            for i in range(len(bp) - 1):
                seg = interpolate_bezier(bp[i].co, bp[i].handle_right, bp[i + 1].handle_left, bp[i + 1].co, res + 1)
                line += [Vector(p) for p in (seg if i == 0 else seg[1:])]
        else:
            line = [Vector(p.co[:3]) for p in sp.points]
        if len(line) >= 2:
            out.append(line)
    return out


class _AbFake:
    """メッシュの代わり（線のケージを読む関数に渡す、頂点・辺・頂点グループだけの入れ物）。"""

    def __init__(self, **kw):
        self.__dict__.update(kw)


class _AbFakeGroups:
    def get(self, name, default=None):
        return _AbFake(index=0, name=name) if name == _AB_ROOT_GROUP else default


def _ab_strand_fake(cage, arm, s):
    """房のカーブを、関節に取り直した線のケージ（メッシュの代わり）にする。座標はカーブのローカル。
    段数は「段数」（0 なら長さと「1本の長さ」から）。スプラインの始点が根元。点が足りなければ None。"""
    lines = _ab_curve_lines(cage)
    if not lines:
        return None
    import json
    M = arm.matrix_world.inverted() @ cage.matrix_world
    zs = [b.head_local.z for b in arm.data.bones] + [b.tail_local.z for b in arm.data.bones]
    height = max(1e-6, max(zs) - min(zs)) if zs else 1.0
    # 作ったときの段数と長さ（スプラインの順）。段数が自動（0）なら、これを長さの比で増減する
    # （カーブは房の中心線なので、メッシュに沿って測った作るときの長さより短く、そのまま測ると段が減る）
    try:
        made = json.loads(cage.get("rows", "[]"))
    except Exception:
        made = []
    # あとから足した房（複製したスプラインなど）は、作ったときの房と同じ「1 本あたりの長さ」で数える
    units = [ln / r for r, ln in made if r > 0 and ln > 1e-9]
    unit = sum(units) / len(units) if units else None
    verts, edges = [], []
    for si, line in enumerate(lines):
        length = sum(((M @ line[i + 1]) - (M @ line[i])).length for i in range(len(line) - 1))
        if length <= 1e-9:
            continue
        if s.ab_rows > 0:
            n = int(s.ab_rows)
        elif si < len(made) and made[si][1] > 1e-9:
            n = max(1, min(24, int(round(made[si][0] * length / made[si][1]))))
        elif unit:
            n = max(1, min(24, int(round(length / unit))))
        else:
            n = _ab_auto_rows(length, height, _ab_len_pct(s))
        joints, _len = _ab_poly_resample(line, max(1, n))
        start = len(verts)
        for k, p in enumerate(joints):
            verts.append(_AbFake(index=len(verts), co=p.copy(),
                                 groups=[_AbFake(group=0, weight=1.0)] if k == 0 else []))
        edges += [_AbFake(vertices=(start + k, start + k + 1)) for k in range(len(joints) - 1)]
    if not edges:
        return None
    me = _AbFake(vertices=verts, edges=edges, polygons=[])
    return _AbFake(data=me, matrix_world=cage.matrix_world, vertex_groups=_AbFakeGroups())


def _ab_strand_cage_create(context, arm, data, s):
    """房の解析の結果（房ごとの関節）から、房ごとに 1 本のスプラインを持つベジエカーブのケージを作る。"""
    import json
    name = _AB_CAGE_PREFIX + data["base"]
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = 24
    nc_max = max(2, int(s.ab_chain_ctrl))
    rows = []
    for c in data["chains"]:
        line = [Vector(p) for p in c["pts"]]
        if len(line) < 2:
            continue
        # カーブの点の数は「カーブの点の数」まで（短い房は関節の数まで）
        ctrl, _len = _ab_poly_resample(line, max(1, min(nc_max, len(line)) - 1))
        sp = cu.splines.new("BEZIER")
        _ab_bezier_fill(sp, ctrl)
        rows.append([int(c["rows"]), 0.0])
    cage = bpy.data.objects.new(name, cu)
    _ab_coll_link(context, cage)                     # ケージ用のコレクションへ入れる
    cage.matrix_world = arm.matrix_world.copy()      # ケージの座標 = アーマチュアの空間
    cage.show_in_front = True
    tg = data["targets"]
    cage[_AB_CAGE_KEY] = 1
    cage["kind"] = _AB_STRAND_KIND
    # 房ごとの、作ったときの段数とカーブの長さ（アーマチュアの空間）。カーブを伸び縮みさせたら段数も比で変わる
    M = arm.matrix_world.inverted() @ cage.matrix_world
    for si, line in enumerate(_ab_curve_lines(cage)):
        if si < len(rows):
            rows[si][1] = float(sum(((M @ line[i + 1]) - (M @ line[i])).length for i in range(len(line) - 1)))
    cage["rows"] = json.dumps(rows)
    cage["target"] = tg[0][0].name
    cage["armature"] = arm.name
    cage["parent"] = data["parent"]
    if data.get("touch"):
        cage["parent_touch"] = 1            # ボーンを作るとき、根元ごとに触れている物のボーンを親にする
    cage["base"] = data["base"]
    cage["verts"] = [int(i) for i in tg[0][1]]
    cage["nverts"] = len(tg[0][0].data.vertices)
    cage["targets"] = json.dumps([dict(name=o.name, verts=[int(i) for i in sl], nverts=len(o.data.vertices))
                                  for o, sl in tg], ensure_ascii=False)
    cage["ntargets"] = len(tg)
    cage["bones"] = "[]"
    return cage


def _ab_chain_line(co, area, adj, samples=48):
    """点の集まり（鎖）の中心線。両端は、つながりに沿っていちばん遠い 2 点。
    戻り値: (中心線の点 [np.array]（始点 → 終点）, 頂点ごとの位置 t（0〜1 の np.array）) か (None, 理由)"""
    import numpy as np
    n = len(co)
    comps = _ab_islands(adj)
    big = max(comps, key=len)
    if len(big) < n * 0.6:
        return None, ("選んだ頂点がひとつながりになっていません（%d 個のかたまりに分かれています）。"
                      "「つなぐ距離%%」を広げてください" % len(comps))
    d0 = _ab_dijkstra(adj, [big[0]])
    a = max(big, key=lambda i: d0[i])
    da = _ab_dijkstra(adj, [a])
    b = max(big, key=lambda i: da[i])
    db = _ab_dijkstra(adj, [b])
    if not (0.0 < da[b] < _INF):
        return None, "鎖の両端を見つけられません"
    t = np.full(n, 0.5)
    ok = np.zeros(n, dtype=bool)
    for i in big:
        tot = da[i] + db[i]
        if tot > 0.0:
            t[i] = da[i] / tot
            ok[i] = True
    w = np.where(ok, area, 0.0)                 # つながっていない頂点は、中心線に使わない
    m = max(8, int(samples))
    line = [_ab_fit(co, w, t - k / m, 0.5 / m) for k in range(m + 1)]
    # 向き: 高い方の端を始点にする。高さがほぼ同じなら、前（-Y）にある方
    p0, p1 = line[0], line[-1]
    length = sum(float(np.linalg.norm(line[i + 1] - line[i])) for i in range(m))
    if abs(float(p0[2] - p1[2])) > 0.05 * length:
        flip = p1[2] > p0[2]
    else:
        flip = p1[1] < p0[1]
    if flip:
        line = line[::-1]
        t = 1.0 - t
    return line, t


def _ab_poly_resample(pts, n):
    """折れ線 pts（Vector のリスト）を、長さで等分して n+1 点に取り直す。戻り値: (点のリスト, 全長)"""
    seg = [(pts[i + 1] - pts[i]).length for i in range(len(pts) - 1)]
    total = sum(seg)
    if total <= 1e-12 or n < 1:
        return [pts[0].copy(), pts[-1].copy()], total
    out = [pts[0].copy()]
    i, acc = 0, 0.0
    for k in range(1, n):
        target = total * k / n
        while i < len(seg) - 1 and acc + seg[i] < target:
            acc += seg[i]
            i += 1
        f = (target - acc) / seg[i] if seg[i] > 0 else 0.0
        out.append(pts[i].lerp(pts[i + 1], min(1.0, max(0.0, f))))
    out.append(pts[-1].copy())
    return out, total


def _ab_chain_curve_pts(cage, res=24):
    """カーブのケージの形を、細かい折れ線（カーブのローカル座標の Vector）にする。編集モード中は、最後に確定した形。"""
    from mathutils.geometry import interpolate_bezier
    out = []
    try:
        sp = cage.data.splines[0]
    except Exception:
        return out
    if sp.type == "BEZIER":
        bp = sp.bezier_points
        for i in range(len(bp) - 1):
            seg = interpolate_bezier(bp[i].co, bp[i].handle_right, bp[i + 1].handle_left, bp[i + 1].co, res + 1)
            out += [Vector(p) for p in (seg if i == 0 else seg[1:])]
    else:
        out = [Vector(p.co[:3]) for p in sp.points]     # 折れ線や NURBS に変えてあれば、点を結ぶ
    return out


def _ab_chain_layout(cage, arm, s):
    """チェーンのケージから、関節の位置（アーマチュアの空間）と、列の分け方を決める。
    戻り値: dict(joints=[Vector], k=始点側の本数, n=全部の本数, length, parents=(始点側の親, 終点側の親), line=[Vector])
    か dict(error=文)"""
    pts = _ab_chain_curve_pts(cage)
    if len(pts) < 2:
        return dict(error="カーブに点が 2 つ以上必要です")
    M = arm.matrix_world.inverted() @ cage.matrix_world
    pts = [M @ p for p in pts]
    pa, pb = cage.get("parent", ""), cage.get("parent_b", "")
    if cage.get("flip"):
        pts = pts[::-1]
        pa, pb = pb, pa
    length = sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1))
    zs = [b.head_local.z for b in arm.data.bones] + [b.tail_local.z for b in arm.data.bones]
    height = max(1e-6, max(zs) - min(zs))
    n = int(s.ab_rows) if s.ab_rows > 0 else _ab_auto_rows(length, height, _ab_len_pct(s))
    n = max(2, n)                               # 両側に 1 本ずつは要る
    meet = min(max(1, int(s.ab_chain_meet)), n - 1)
    joints, _len = _ab_poly_resample(pts, n)
    return dict(joints=joints, k=n - meet, n=n, length=length, parents=(pa, pb), line=pts, height=height)


def _ab_chain_segs(lay):
    """ボーンの並び: [(始まりの関節, 終わりの関節, 列（0=始点側 / 1=終点側）, 列の中の番号)]。"""
    k, n = lay["k"], lay["n"]
    segs = [(i, i + 1, 0, i) for i in range(k)]
    segs += [(n - j, n - j - 1, 1, j) for j in range(n - k)]
    return segs


def _ab_chain_weights(lay, pts, blend):
    """チェーンのウェイト。pts: アーマチュア空間の位置（N×3 の numpy）。
    戻り値: [{(列, 番号) か "ROOT_A"（始点側の親）か "ROOT_B"（終点側の親）: 重み}, ...]"""
    import numpy as np
    J = np.array([list(p) for p in lay["joints"]])
    k, n = lay["k"], lay["n"]
    A, B = J[:-1], J[1:]
    AB = B - A
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)

    def key_of(seg):
        # 関節の間（0〜n-1）→ ボーン。始点側は前から、終点側は後ろから数える
        return (0, seg) if seg < k else (1, n - 1 - seg)

    out = []
    for s0 in range(0, len(pts), 4000):
        chunk = pts[s0:s0 + 4000]
        AP = chunk[:, None, :] - A[None, :, :]
        T = np.clip((AP * AB[None, :, :]).sum(axis=2) / L2[None, :], 0.0, 1.0)
        D = np.linalg.norm(AP - T[:, :, None] * AB[None, :, :], axis=2)
        idx = np.argmin(D, axis=1)
        for r in range(len(chunk)):
            i = int(idx[r])
            u = i + float(T[r, i])              # カーブに沿った位置（0〜n）
            w = {}
            if u <= 0.5:
                w[key_of(0)] = 1.0
            elif u >= n - 0.5:
                w[key_of(n - 1)] = 1.0
            else:
                x = u - 0.5
                r0 = int(math.floor(x))
                f = x - r0
                w[key_of(r0)] = 1.0 - f         # 関節の前後半分ずつで、隣のボーンと混ざる（合流点でも同じ）
                if f > 1e-6:
                    w[key_of(r0 + 1)] = w.get(key_of(r0 + 1), 0.0) + f
            if blend > 0.0:
                wa = max(0.0, 1.0 - u / blend)
                wb = max(0.0, 1.0 - (n - u) / blend)
                if wa > 0.0 or wb > 0.0:
                    keep = max(0.0, 1.0 - wa - wb)
                    w = {kk: x * keep for kk, x in w.items()}
                    if wa > 0.0:
                        w["ROOT_A"] = wa
                    if wb > 0.0:
                        w["ROOT_B"] = wb
            out.append(w)
    return out


def _ab_chain_items(cage, arm):
    """チェーンの対象 [(メッシュ, [頂点番号])] と、頂点の位置（アーマチュア空間、対象の順にひと続き）、注意書き。"""
    import numpy as np
    note = ""
    items, parts = [], []
    Mi = arm.matrix_world.inverted()
    for obj, sel, same in _ab_cage_targets(cage):
        if not sel or not same:
            sel = [v.index for v in obj.data.vertices if v.select and not v.hide]
            note = "メッシュの頂点数が変わったので、いま選んでいる頂点を対象にしました"
        if not sel:
            continue
        me = obj.data
        co_all = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co_all)
        Mx = np.array([list(r) for r in (Mi @ obj.matrix_world)])
        parts.append(co_all.reshape(-1, 3)[sel] @ Mx[:3, :3].T + Mx[:3, 3])
        items.append((obj, sel))
    pts = np.concatenate(parts) if parts else np.zeros((0, 3))
    return items, pts, note


def _ab_chain_link_groups(items):
    """対象の頂点を、つながったかたまり（鎖の輪 1 個ずつ）に分ける。戻り値: 通し番号のリストのリスト。"""
    groups = []
    off = 0
    for obj, sel in items:
        local = {v: k for k, v in enumerate(sel)}
        adj = [[] for _ in sel]
        for e in obj.data.edges:
            a, b = local.get(e.vertices[0]), local.get(e.vertices[1])
            if a is not None and b is not None:
                adj[a].append((b, 1.0))
                adj[b].append((a, 1.0))
        groups += [[off + i for i in comp] for comp in _ab_islands(adj)]
        off += len(sel)
    return groups


def _ab_chain_plan(cage, arm, s, lay=None):
    """チェーンのウェイトの予定。戻り値: dict(lay, items, wmaps, note) か dict(error=文)。
    「輪ごとに固める」がオンなら、輪 1 個ぶんの頂点は同じウェイトにする（輪が曲がらないように）。"""
    import numpy as np
    lay = lay or _ab_chain_layout(cage, arm, s)
    if lay.get("error"):
        return lay
    items, pts, note = _ab_chain_items(cage, arm)
    if not items:
        return dict(error="対象の頂点がありません（メッシュで頂点を選んでください）")
    blend = max(0.0, float(s.ab_blend))
    wmaps = _ab_chain_weights(lay, pts, blend)          # まず頂点ごと
    if s.ab_chain_rigid:
        # 輪（ボーン 1 本ぶんより小さいかたまり）だけを、同じウェイトに固める。
        # ひとつながりのベルトのような大きいかたまりは、頂点ごとのまま（固めると全体が 1 か所のボーンにしか付かない）
        seg = max(1e-6, float(lay["length"]) / max(1, int(lay["n"])))
        groups = [g for g in _ab_chain_link_groups(items)
                  if float(np.linalg.norm(pts[g].max(axis=0) - pts[g].min(axis=0))) <= 1.2 * seg]
        if groups:
            cen = np.array([pts[g].mean(axis=0) for g in groups])
            gw = _ab_chain_weights(lay, cen, blend)
            for g, w in zip(groups, gw):
                for i in g:
                    wmaps[i] = w
    return dict(lay=lay, items=items, wmaps=wmaps, note=note, pts=pts)


def _ab_chain_cage_create(context, arm, data, s):
    """解析の結果（中心線）から、ベジエカーブのケージを作って返す。"""
    import json
    line = [Vector(p) for p in data["line"]]
    nc = max(2, int(s.ab_chain_ctrl))
    ctrl, _len = _ab_poly_resample(line, nc - 1)
    name = _AB_CAGE_PREFIX + data["base"]
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = 24
    sp = cu.splines.new("BEZIER")
    _ab_bezier_fill(sp, ctrl)
    cage = bpy.data.objects.new(name, cu)
    _ab_coll_link(context, cage)                     # ケージ用のコレクションへ入れる
    cage.matrix_world = arm.matrix_world.copy()      # ケージの座標 = アーマチュアの空間
    cage.show_in_front = True
    tg = data["targets"]
    cage[_AB_CAGE_KEY] = 1
    cage["kind"] = _AB_CHAIN_KIND
    cage["target"] = tg[0][0].name
    cage["armature"] = arm.name
    cage["parent"], cage["parent_b"] = data["parents"]
    cage["base"] = data["base"]
    cage["verts"] = [int(i) for i in tg[0][1]]
    cage["nverts"] = len(tg[0][0].data.vertices)
    cage["targets"] = json.dumps([dict(name=o.name, verts=[int(i) for i in sl], nverts=len(o.data.vertices))
                                  for o, sl in tg], ensure_ascii=False)
    cage["ntargets"] = len(tg)
    cage["bones"] = "[]"
    cage["flip"] = 0
    return cage


def _ab_chain_build(context, cage, s):
    """チェーンのケージからボーンとウェイトを作る。前にこのケージから作ったボーンは作り直す。オブジェクトモードで呼ぶ。"""
    import json
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None or arm.type != "ARMATURE":
        return dict(error="ケージのアーマチュアが見つかりません。ケージを作り直してください")
    lay = _ab_chain_layout(cage, arm, s)
    if lay.get("error"):
        return lay
    pa, pb = lay["parents"]
    for nm in (pa, pb):
        if nm not in arm.data.bones:
            return dict(error="親ボーン「%s」が見つかりません" % nm)
    base = (cage.get("base", "") or "チェーン")
    naming = _ab_naming(s)
    try:
        old_names = [n for n in json.loads(cage.get("bones", "[]")) if isinstance(n, str)]
    except Exception:
        old_names = []
    # 前に作った分の頂点グループを消してから、残っているウェイト（両端のなじませに使う）を読む
    tgs = _ab_cage_targets(cage)
    if not tgs:
        return dict(error="ケージの対象のメッシュが見つかりません。ケージを作り直してください")
    for obj, _sel, _same in tgs:
        for nm in old_names:
            g = obj.vertex_groups.get(nm)
            if g is not None:
                obj.vertex_groups.remove(g)
    plan = _ab_chain_plan(cage, arm, s, lay)
    if plan.get("error"):
        return plan
    items, wmaps = plan["items"], plan["wmaps"]
    keep_names = {b.name for b in arm.data.bones} - set(old_names)
    old = []
    for obj, sel in items:
        gname = {g.index: g.name for g in obj.vertex_groups}
        me = obj.data
        for v in sel:
            d = {}
            for g in me.vertices[v].groups:
                nm = gname.get(g.group)
                if nm in keep_names and g.weight > 0.0:
                    d[nm] = d.get(nm, 0.0) + g.weight
            tot = sum(d.values())
            old.append({kk: w / tot for kk, w in d.items()} if tot > 0 else {})
    if s.ab_chain_rigid:
        # 輪ごとに固めるときは、残すウェイトも輪 1 個で同じにする
        for g in _ab_chain_link_groups(items):
            acc = {}
            for i in g:
                for kk, w in old[i].items():
                    acc[kk] = acc.get(kk, 0.0) + w
            tot = sum(acc.values())
            avg = {kk: w / tot for kk, w in acc.items()} if tot > 0 else {}
            for i in g:
                old[i] = avg
    height = lay["height"]
    eps = height * 1e-4
    joints = lay["joints"]
    segs = _ab_chain_segs(lay)

    # --- ボーンを作る（編集モード） ---
    hidden = arm.hide_get()
    if hidden:
        arm.hide_set(False)
    for o in context.view_layer.objects:
        try:
            o.select_set(False)
        except Exception:
            pass
    arm.select_set(True)
    context.view_layer.objects.active = arm
    try:
        bpy.ops.object.mode_set(mode="EDIT")
    except Exception as e:
        return dict(error="アーマチュアを編集モードにできません: %s" % e)
    eb = arm.data.edit_bones
    for nm in old_names:
        b = eb.get(nm)
        if b is not None:
            eb.remove(b)
    real = {}                           # (列, 番号) → 実際のボーン名
    for a, b_, col, r in segs:
        h, t = joints[a].copy(), joints[b_].copy()
        if (t - h).length < eps:
            t = h + Vector((0.0, 0.0, -max(eps, height * 0.005)))
        bone = eb.new(_ab_name(base, col, r, False, naming))
        bone.head = h
        bone.tail = t
        par = eb.get(real[(col, r - 1)]) if r > 0 else eb.get(pa if col == 0 else pb)
        bone.parent = par
        bone.use_connect = r > 0 and (Vector(par.tail) - h).length < eps
        real[(col, r)] = bone.name
    bpy.ops.object.mode_set(mode="OBJECT")
    # --- MMD のボーン設定 ---
    pbs = arm.pose.bones
    nxt = max([p.mmd_bone.bone_id for p in pbs] + [-1]) + 1
    made = []
    last = {0: lay["k"] - 1, 1: lay["n"] - lay["k"] - 1}
    for _a, _b, col, r in segs:
        nm = real[(col, r)]
        p = pbs[nm]
        mb = p.mmd_bone
        mb.name_j = nm
        mb.bone_id = nxt
        nxt += 1
        par = pbs.get(pa if col == 0 else pb)
        if par is not None:
            mb.transform_order = par.mmd_bone.transform_order
            mb.transform_after_dynamics = par.mmd_bone.transform_after_dynamics
        p.lock_location = (True, True, True)
        if r < last[col]:
            mb.display_connection_type = "BONE"
            mb.display_connection_bone = real[(col, r + 1)]
        else:
            mb.display_connection_type = "OFFSET"
        made.append(nm)
    if hidden:
        arm.hide_set(True)

    # --- ウェイト ---
    final = []
    for i, w in enumerate(wmaps):
        out = {}
        for key, x in w.items():
            if key in ("ROOT_A", "ROOT_B"):
                par_name = pa if key == "ROOT_A" else pb
                keep = old[i] if (s.ab_keep_root and old[i]) else {par_name: 1.0}
                for k2, x2 in keep.items():
                    out[k2] = out.get(k2, 0.0) + x * x2
            else:
                out[real[key]] = out.get(real[key], 0.0) + x
        if not out:
            out = {pa: 1.0}
        top = sorted(out.items(), key=lambda kv: -kv[1])[:4]
        tot = sum(x for _k, x in top)
        final.append([(kk, x / tot) for kk, x in top if x / tot > 1e-5])
    bone_names = {b.name for b in arm.data.bones}
    i = 0
    for obj, sel in items:
        for g in obj.vertex_groups:
            if g.name in bone_names:
                g.remove(sel)
        groups = {}
        for v in sel:
            for kk, x in final[i]:
                g = groups.get(kk)
                if g is None:
                    g = obj.vertex_groups.get(kk) or obj.vertex_groups.new(name=kk)
                    groups[kk] = g
                g.add([v], x, "REPLACE")
            i += 1
        obj.data.update()
    cage["bones"] = json.dumps(made, ensure_ascii=False)
    _ab_select_bones(arm, made)
    try:
        reg = _ab_register_bones(arm, made, s, base, old_names, cage)
    except Exception:
        reg = None
    try:
        _rebuild_pmxe_bones(context)
    except Exception:
        pass
    return dict(bones=made, cols=2, verts=len(final), replaced=len(old_names), note=plan["note"],
                parent="%s / %s" % (pa, pb), reg=reg, objects=len(items), chain=(lay["k"], lay["n"] - lay["k"]))


def _ab_chain_wp(context, cage, s):
    """チェーンのウェイトの予定を、描くためのデータにする（_ab_wp_compute と同じ形）。できなければ None。"""
    import numpy as np
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return None
    if cage.mode == "EDIT":
        cage.update_from_editmode()
    if any(o.mode == "EDIT" for o, _sl, _sm in _ab_cage_targets(cage)):
        return None
    plan = _ab_chain_plan(cage, arm, s)
    if plan.get("error"):
        return None
    lay, items, wmaps = plan["lay"], plan["items"], plan["wmaps"]
    hue = {}
    for a, b, col, r in _ab_chain_segs(lay):
        hue[(col, r)] = _ab_bone_color(col * 2, r, 0)
    try:
        dg = context.evaluated_depsgraph_get()
    except Exception:
        dg = None
    chunks, i, n_tris = [], 0, 0
    for obj, sel in items:
        me = obj.data
        nv = len(me.vertices)
        col = np.zeros((nv, 4), dtype=np.float32)
        col[:, 3] = 1.0
        for v in sel:
            w = wmaps[i]
            i += 1
            c = [0.0, 0.0, 0.0]
            keep = 0.0
            for key, x in w.items():
                if key in hue:
                    kc = hue[key]
                    c[0] += kc[0] * x
                    c[1] += kc[1] * x
                    c[2] += kc[2] * x
                else:
                    keep += x
            mx = max(c)
            if mx > 1e-6:
                k2 = (1.0 - keep) / mx
                c = [x * k2 for x in c]
            col[v, :3] = [c[j] + _AB_COL_KEEP[j] * keep for j in range(3)]
        co_all = np.empty(nv * 3)
        me.vertices.foreach_get("co", co_all)
        pos = co_all.reshape(-1, 3)
        try:
            em = obj.evaluated_get(dg).data
            if len(em.vertices) == nv:
                pos = np.empty(nv * 3)
                em.vertices.foreach_get("co", pos)
                pos = pos.reshape(-1, 3)
        except Exception:
            pass
        Wm = np.array([list(r) for r in obj.matrix_world])
        wpos = (pos @ Wm[:3, :3].T + Wm[:3, 3]).astype(np.float32)
        mask = np.zeros(nv, dtype=bool)
        mask[sel] = True
        me.calc_loop_triangles()
        lt = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", lt)
        lt = lt.reshape(-1, 3)
        lt = lt[mask[lt].all(axis=1)].ravel()
        if len(lt) == 0:
            continue
        n_tris += len(lt) // 3
        # 鎖は細かいので、辺の線は重ねない（色が見えなくなる）
        chunks.append(dict(obj=obj.name, pos=np.ascontiguousarray(wpos[lt]), col=np.ascontiguousarray(col[lt]),
                           epos=np.zeros((0, 3), dtype=np.float32)))
    if not chunks:
        return None
    # ボーンの色は、描くときに (始まりの関節, 終わりの関節) で引く
    seg_hue = {(a, b): hue[(col, r)] for a, b, col, r in _ab_chain_segs(lay)}
    return dict(cage=cage.name, chunks=chunks, hue=seg_hue, verts=len(wmaps), tris=n_tris)


def _ab_chain_key(cage, s):
    """チェーンの形と設定の目印（変わったら、ウェイトの予定を計算し直す）。"""
    vals = []
    try:
        for sp in cage.data.splines:        # 房のカーブは房ごとに 1 本ずつ
            if sp.type == "BEZIER":
                vals += [round(x, 5) for bp in sp.bezier_points for v in (bp.co, bp.handle_left, bp.handle_right) for x in v]
            else:
                vals += [round(x, 5) for p in sp.points for x in p.co[:3]]
            vals.append(None)
    except Exception:
        vals = []
    return (cage.name, int(s.ab_rows), int(s.ab_chain_meet), bool(cage.get("flip")), round(float(s.ab_blend), 4),
            bool(s.ab_chain_rigid), round(_ab_len_pct(s), 3), hash(tuple(vals)))


def _ab_chain_ctrl_points(context, cage):
    """チェーンのカーブの、点とハンドルの位置（ワールド座標）。
    戻り値: ([(位置, 選択中か, 制御点か)], [(制御点の位置, ハンドルの先の位置)])。描けないときは None。
    ハンドルは編集モードのときだけ、ビューの設定（オーバーレイ > ハンドル: なし / 選択 / すべて）どおりに出す
    （Blender が見せていないハンドルは、クリックしても選べないので）。"""
    try:
        if not cage.visible_get(viewport=context.space_data):
            return None
        mw = cage.matrix_world
        editing = cage.mode == "EDIT"
        show = "NONE"
        if editing:
            try:
                show = context.space_data.overlay.display_handle
            except Exception:
                show = "SELECTED"
        pts, lines = [], []
        for sp in cage.data.splines:
            if sp.type != "BEZIER":
                for p in sp.points:
                    if not (editing and p.hide):
                        pts.append((mw @ Vector(p.co[:3]), bool(editing and p.select), True))
                continue
            for bp in sp.bezier_points:
                if editing and bp.hide:
                    continue
                c = mw @ bp.co
                sel_c = bool(editing and bp.select_control_point)
                sel_any = editing and (sel_c or bp.select_left_handle or bp.select_right_handle)
                if show == "ALL" or (show == "SELECTED" and sel_any):
                    for h, hs in ((bp.handle_left, bp.select_left_handle), (bp.handle_right, bp.select_right_handle)):
                        w = mw @ h
                        lines.append((c, w))
                        pts.append((w, bool(hs), False))
                pts.append((c, sel_c, True))
        return pts, lines
    except Exception:
        return None


def _ab_chain_edit_timer():
    # カーブの編集中は、編集中の形を定期的に確定させて、ボーンの表示を付いてこさせる
    try:
        ao = bpy.context.view_layer.objects.active
        if not (_ab_is_curve(ao) and ao.mode == "EDIT"):
            return None
        ao.update_from_editmode()
        key = _ab_chain_key(ao, bpy.context.scene.mmd_pbe)[-1]
        try:
            # 選択も目印に入れる（選んだ点をオレンジで描くので、選択が変わったら描き直す）
            key = (key, tuple((bp.select_left_handle, bp.select_control_point, bp.select_right_handle, bp.hide)
                              for sp in ao.data.splines for bp in sp.bezier_points))
        except Exception:
            pass
        if _AB_CHAIN_SEEN.get(ao.name) != key:
            _AB_CHAIN_SEEN[ao.name] = key
            _tag_redraw_view3d()
        return 0.1
    except Exception:
        return None


def _ab_chain_draw(context, s, cage, gpu, batch_for_shader):
    """チェーンのケージの表示: カーブを黄緑の線で、配置予定のボーンを八面体で、合流点を点で描く。"""
    arm = bpy.data.objects.get(cage.get("armature", ""))
    if arm is None:
        return
    if cage.mode == "EDIT" and not bpy.app.timers.is_registered(_ab_chain_edit_timer):
        bpy.app.timers.register(_ab_chain_edit_timer, first_interval=0.1)
    lay = _ab_chain_layout(cage, arm, s)
    if lay.get("error"):
        return
    mw = arm.matrix_world
    wj = [mw @ p for p in lay["joints"]]
    segs = _ab_chain_segs(lay)
    wp = None
    if s.ab_weight_preview:
        import time
        key = _ab_chain_key(cage, s)
        if _AB_WP["key"] != key:
            want = _AB_WP.get("want")
            if want is None or want[1] != key:
                _AB_WP["want"], _AB_WP["t"] = (cage.name, key), time.time()
            if not bpy.app.timers.is_registered(_ab_wp_timer):
                bpy.app.timers.register(_ab_wp_timer, first_interval=0.05)
        wp = _AB_WP["data"]
        if wp is not None and wp.get("cage") != cage.name:
            wp = None
    gpu.state.blend_set("ALPHA")
    try:
        if wp is not None:
            try:
                _ab_draw_weights(gpu, batch_for_shader, wp, context.space_data)
            except Exception:
                pass
        gpu.state.depth_test_set("NONE")
        if s.ab_cage_color:
            wl = [mw @ p for p in lay["line"]]
            pts = []
            for i in range(len(wl) - 1):
                pts += [wl[i], wl[i + 1]]
            _ab_draw_lines(gpu, batch_for_shader, pts, _AB_COL_GRID, float(getattr(s, "ab_cage_wire_width", 2.0)))
        if s.ab_preview:
            hue = wp.get("hue") if wp is not None else None
            _ab_draw_bones(gpu, batch_for_shader, context, wj, [(a, b) for a, b, _c, _r in segs], hue,
                           0.6 if cage.mode == "EDIT" else 0.95)
            _ab_draw_points(gpu, batch_for_shader, [wj[0], wj[-1]], _AB_COL_ROOT, 8.0)       # 両端（親につながる所）
            _ab_draw_points(gpu, batch_for_shader, [wj[lay["k"]]], (1.0, 0.1, 0.5, 1.0), 10.0)   # 合流点
    except Exception:
        pass
    finally:
        gpu.state.point_size_set(1.0)
        gpu.state.blend_set("NONE")
        gpu.state.depth_mask_set(True)
        gpu.state.face_culling_set("NONE")
        gpu.state.depth_test_set("LESS_EQUAL")


class MMDPBE_OT_chain_flip(Operator):
    bl_idname = "mmd_pbe.chain_flip"
    bl_label = "向きを反転"
    bl_description = "チェーンの長い列と短い列を入れ替える（合流点が、反対側の端の近くへ移る）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        cage = _ab_cage_from(context.active_object) or s.ab_cage
        if not _ab_is_chain(cage):
            self.report({"ERROR"}, "チェーンのケージがありません")
            return {"CANCELLED"}
        cage["flip"] = 0 if cage.get("flip") else 1
        _tag_redraw_view3d()
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 自動ボーン＋ウェイトのプリセット: 設定（ab_ で始まる項目）を名前を付けて保存し、読み込む。
# 保存先は Blender の設定フォルダの mmd_setup_studio\ab_presets\<名前>.json（どのファイルでも使える）。
# モデルごとに違う親ボーン・ケージ・表示の切り替えは入れない。
# ---------------------------------------------------------------------
_AB_PRESET_SKIP = {"ab_cage", "ab_parent", "ab_parent_b", "ab_preview", "ab_weight_preview", "ab_cage_color",
                   "ab_cage_wire_width", "ab_handle_point_size", "ab_preset_last"}
_AB_PRESET_BAD = '\\/:*?"<>|'


def _ab_preset_dir(create=False):
    """保存フォルダ（config/mmd_setup_studio/ab_presets）。前の名前（mmd_physics_batch_editor）のフォルダから、
    新しいフォルダがまだ無いときだけ 1 回写す。"""
    import os
    new = bpy.utils.user_resource("CONFIG", path=os.path.join("mmd_setup_studio", "ab_presets"), create=False) or ""
    if new and not os.path.isdir(new):
        old = bpy.utils.user_resource("CONFIG", path=os.path.join("mmd_physics_batch_editor", "ab_presets"),
                                      create=False) or ""
        if old and os.path.isdir(old):
            try:
                import shutil
                shutil.copytree(old, new)
            except OSError:
                pass
    return bpy.utils.user_resource("CONFIG", path=os.path.join("mmd_setup_studio", "ab_presets"),
                                   create=create) or ""


def _ab_preset_path(name, create=False):
    import os
    nm = "".join("_" if (c in _AB_PRESET_BAD or ord(c) < 32) else c for c in (name or "")).strip().rstrip(".")
    d = _ab_preset_dir(create)
    return os.path.join(d, nm + ".json") if (nm and d) else ""


def _ab_preset_list():
    import os
    d = _ab_preset_dir()
    if not d or not os.path.isdir(d):
        return []
    return sorted(f[:-5] for f in os.listdir(d) if f.lower().endswith(".json"))


def _ab_preset_collect(s):
    """いまの自動ボーンの設定（保存する項目だけ）。"""
    vals = {}
    for p in s.bl_rna.properties:
        k = p.identifier
        if not k.startswith("ab_") or k in _AB_PRESET_SKIP or p.is_readonly:
            continue
        if p.type not in {"BOOLEAN", "INT", "FLOAT", "STRING", "ENUM"} or getattr(p, "is_array", False):
            continue
        if p.type == "ENUM" and getattr(p, "is_enum_flag", False):
            continue
        vals[k] = getattr(s, k)
    return vals


def _ab_preset_apply(s, vals):
    """保存した値を入れる。いまの版に無い項目・選べない値は飛ばす。入れた数を返す。
    入れている間は、列数・段数の欄の変更でケージを作り直さない。"""
    n = 0
    _AB_PRESET_LOADING[0] = True
    try:
        # 4.136.0 より前に保存した布のプリセットには、布用の長さ（ab_len_pct_cloth）が無い。
        # そのころは共通の値（ab_len_pct）で布も作っていたので、同じ段数になるよう写す
        if vals.get("ab_mode") == "CLOTH" and "ab_len_pct" in vals and "ab_len_pct_cloth" not in vals:
            vals = dict(vals, ab_len_pct_cloth=vals["ab_len_pct"])
        for k, v in vals.items():
            if k in _AB_PRESET_SKIP or not hasattr(s, k):
                continue
            try:
                setattr(s, k, v)
                n += 1
            except Exception:
                pass
    finally:
        _AB_PRESET_LOADING[0] = False
    return n


class MMDPBE_OT_ab_preset_save(Operator):
    bl_idname = "mmd_pbe.ab_preset_save"
    bl_label = "プリセットとして保存"
    bl_description = ("いまの自動ボーン＋ウェイトの設定（形・名前・列数・段数・L/R・先ボーンなど）を、名前を付けて保存する。"
                      "同じ名前があれば上書きする。親ボーンとケージは保存しない")
    bl_options = {"REGISTER"}

    name: bpy.props.StringProperty(name="名前", default="")

    def invoke(self, context, event):
        s = context.scene.mmd_pbe
        self.name = s.ab_preset_last or (s.ab_name or "").strip()
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        import json
        import os
        s = context.scene.mmd_pbe
        path = _ab_preset_path(self.name, create=True)
        if not path:
            self.report({"ERROR"}, "名前を入れてください")
            return {"CANCELLED"}
        existed = os.path.isfile(path)
        vals = _ab_preset_collect(s)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"format": 1, "values": vals}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        s.ab_preset_last = os.path.basename(path)[:-5]
        self.report({"INFO"}, "プリセット「%s」を%s（%d 項目）" % (
            s.ab_preset_last, "上書きしました" if existed else "保存しました", len(vals)))
        return {"FINISHED"}


class MMDPBE_OT_ab_preset_load(Operator):
    bl_idname = "mmd_pbe.ab_preset_load"
    bl_label = "プリセットを読み込む"
    bl_description = "保存したプリセットの設定を読み込む（親ボーンとケージはそのまま）"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(name="名前", default="")

    def execute(self, context):
        import json
        s = context.scene.mmd_pbe
        path = _ab_preset_path(self.name)
        try:
            with open(path, "r", encoding="utf-8") as f:
                vals = json.load(f).get("values", {})
        except Exception as e:
            self.report({"ERROR"}, "プリセット「%s」を読めません: %s" % (self.name, e))
            return {"CANCELLED"}
        n = _ab_preset_apply(s, vals if isinstance(vals, dict) else {})
        s.ab_preset_last = self.name
        _tag_redraw_view3d()
        self.report({"INFO"}, "プリセット「%s」を読み込みました（%d 項目）" % (self.name, n))
        return {"FINISHED"}


class MMDPBE_OT_ab_preset_delete(Operator):
    bl_idname = "mmd_pbe.ab_preset_delete"
    bl_label = "プリセットを削除"
    bl_description = "保存したプリセットのファイルを削除する（元に戻せない）"
    bl_options = {"REGISTER"}

    name: bpy.props.StringProperty(name="名前", default="")

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, title="プリセット「%s」を削除" % self.name,
                                                     message="ファイルを削除します。元に戻せません")

    def execute(self, context):
        import os
        s = context.scene.mmd_pbe
        path = _ab_preset_path(self.name)
        if not path or not os.path.isfile(path):
            self.report({"ERROR"}, "プリセット「%s」がありません" % self.name)
            return {"CANCELLED"}
        os.remove(path)
        if s.ab_preset_last == self.name:
            s.ab_preset_last = ""
        self.report({"INFO"}, "プリセット「%s」を削除しました" % self.name)
        return {"FINISHED"}


class MMDPBE_MT_ab_presets(bpy.types.Menu):
    bl_idname = "MMDPBE_MT_ab_presets"
    bl_label = "自動ボーンのプリセット"

    def draw(self, context):
        names = _ab_preset_list()
        if not names:
            self.layout.label(text="保存したプリセットはありません（＋で保存）", icon="INFO")
        for nm in names:
            self.layout.operator("mmd_pbe.ab_preset_load", text=nm, icon="PRESET").name = nm


class MMDPBE_MT_ab_presets_delete(bpy.types.Menu):
    bl_idname = "MMDPBE_MT_ab_presets_delete"
    bl_label = "プリセットを削除"

    def draw(self, context):
        names = _ab_preset_list()
        if not names:
            self.layout.label(text="保存したプリセットはありません", icon="INFO")
        for nm in names:
            self.layout.operator("mmd_pbe.ab_preset_delete", text=nm, icon="TRASH").name = nm


class MMDPBE_OT_auto_bones(Operator):
    bl_idname = "mmd_pbe.auto_bones"
    bl_label = "ボーンとウェイトを作成"
    bl_description = ("選んだ頂点（髪の房・リボン・スカートなど）に、根元から先端へ並ぶボーンの列を作り、"
                      "なめらかなウェイトを入れる（試作）。メッシュの編集モードで頂点を選んでから押す。"
                      "選んだ頂点のボーン用ウェイトは置き換わる")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        got = _ab_gather_targets(context)
        if got.get("error"):
            self.report({"ERROR"}, got["error"])
            return {"CANCELLED"}
        got["targets"], start = _ab_start_fix(got["targets"], got["arm"], s)
        res = _ab_build(context, got["targets"], got["arm"], s)
        # 元のメッシュ（複数なら全部）へ戻る
        _ab_restore_targets(context, [o for o, _sl in got["targets"]], got["active"],
                            "EDIT" if got["was_edit"] else "OBJECT")
        _tag_redraw_view3d()
        if res.get("error"):
            self.report({"ERROR"}, res["error"])
            return {"CANCELLED"}
        rows = res["rows"]
        msg = "自動ボーン: %d 列 × %s 段 = %d 本 / 頂点 %d 個にウェイト（親: %s）" % (
            res["cols"], ("%d" % rows[0]) if len(set(rows)) == 1 else "%d〜%d" % (min(rows), max(rows)),
            len(res["bones"]), res["verts"], "、".join(res["parent"]))
        if len(got["targets"]) > 1:
            msg += " / 対象 %d オブジェクト" % len(got["targets"])
        if got.get("skipped"):
            msg += "（アーマチュアが違う %d 個は外しました）" % got["skipped"]
        if res.get("branches"):
            msg += " / 枝分かれ: 幹 ＋ 枝 %d 本（枝の根元は、すぐ上のボーンの子）" % res["branches"]
        msg += _ab_register_text(res.get("reg"))
        msg += _ab_start_text(start)
        if _ab_release_select_lock(context):
            msg += "。オブジェクトを選べるよう、「ジョイントの動く範囲」の表示をオフにしました"
        self.report({"WARNING"} if (start and start["short"]) else {"INFO"}, msg)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_ab_preset_save,
    MMDPBE_OT_ab_preset_load,
    MMDPBE_OT_ab_preset_delete,
    MMDPBE_MT_ab_presets,
    MMDPBE_MT_ab_presets_delete,
    MMDPBE_OT_auto_bones,
    MMDPBE_OT_cage_create,
    MMDPBE_OT_cage_root,
    MMDPBE_OT_cage_build,
    MMDPBE_OT_cage_regrid,
    MMDPBE_OT_cage_handle,
    MMDPBE_OT_cage_handle_end,
    MMDPBE_OT_cage_handle_select,
    MMDPBE_OT_cage_handle_apply,
    MMDPBE_OT_cage_delete,
    MMDPBE_OT_cage_mirror,
    MMDPBE_OT_cage_local_view,
    MMDPBE_OT_chain_flip,
)
