# SPDX-License-Identifier: GPL-3.0-or-later
"""IK制御スカート（脚の振りでスカートの1段目を外側へ開く）を1クリックで作る。

「ＩＫ制御スカート」の手本（sm27071033 とサンプルモデル）と同じ組み方:
  脚の付与(legC) → ねじれを除いた脚の振り(legQ, IK) → 股関節の位置へ戻す(legQC)
  列ごとに
    S_01  列の向き（輪の接線を X 軸にする。IK で向ける）
    S_02  脚と一緒に動く裾の点(S_02K, legQC の子)へ向く
    S_03  S_02 の回転 ×0.25（付与）
    S_04  S_03 の子の点へ向く。X 軸の片側だけ回せる（外側へだけ開く）
    S_05  S_04 の回転 ×4（付与）。外へ押された分だけの回転になる
    前後の列は、反対の脚でも同じ組み(B)を作り、S_06 で「大きいほう」を取る
    S_07  最後に裾の点(S_07K)へ向く。スカートの1段目はこの回転を付与で受け取る
物理は使わない。1段目より下は、これまでどおり物理やボーンで動かせる。
mmd_tools は改変せず、ボーン・mmd_bone の属性・IK 制約（mmd_tools の取り込みと同じ形）を書くだけ。
"""
import math

import bpy
from bpy.types import Operator
from mathutils import Vector

from .utils import (_pmxe_root, _model_armature, _build_ik_from_csv, _tag_redraw_view3d)
from .ops_semistd import _Names, _fn_bone

# 作ったボーンの目印（Bone のカスタムプロパティ）。値は接頭語（脚の補助ボーンは "*leg"）
_IKS_KEY = "mmd_pbe_ikskirt"
# スカート1段目に付けた付与の目印（値は付与親にした S_07 の名前）
_IKS_TOP_KEY = "mmd_pbe_ikskirt_top"
_LEG_TAG = "*leg"

# 参考モデルの寸法を、股関節〜ひざの長さ(k)で割った値
_R_S01 = 0.0352          # 列の向きボーンの長さ
_R_LEG_OFS = (0.84, 0.775, 0.26)   # 脚の付与ボーンを置く場所（外・後ろ・上）
_R_LEGQ_TIP = 0.454
_R_LEGQ_IK = 0.641
_R_HEM_UP = 0.0336       # 裾の点の高さ（ひざより上）
_R_MID_DOWN = 0.981      # 途中の点の高さ（根元から下）
_R_TIPS = {"02": 0.19, "02B": 0.184, "04": 0.289, "04B": 0.28, "06": 0.365, "07": 0.6}
_R_OTHER_LEG = 0.465     # 反対の脚の表面までの距離（左右の脚の間隔に対して）
_IK_LOOP = 3
_IK_UNIT_DEG = 114.5916  # 2 rad
_LIMIT_DEG = 170.0
_BOTH_LEGS_NX = 0.866    # 横向きの成分がこれ未満の列（前後の列）は両脚で押す


def _real_pbs(arm):
    return [pb for pb in arm.pose.bones if not getattr(pb, "is_mmd_shadow_bone", False)]


def _leg_bone(names, base, side):
    """左足/右足 などを探す（左足/足_L/足.L）。"""
    return names.pb(("左" if side == "L" else "右") + base)


def _column_tops(arm, sel_names):
    """選んだボーンのうち、選んだほかのボーンの子孫でないもの（＝各列の1段目）。"""
    sel = set(sel_names)
    tops = []
    for nm in sel_names:
        b = arm.data.bones.get(nm)
        if b is None or b.get(_IKS_KEY):
            continue
        p = b.parent
        under = False
        while p is not None:
            if p.name in sel:
                under = True
                break
            p = p.parent
        if not under:
            tops.append(nm)
    return tops


def _descendants(arm, names):
    out = []
    seen = set()
    stack = [arm.data.bones[n] for n in names if arm.data.bones.get(n) is not None]
    while stack:
        b = stack.pop()
        if b.name in seen:
            continue
        seen.add(b.name)
        out.append(b.name)
        stack.extend(b.children)
    return out


class _B:
    """作るボーン1本（Blender のアーマチュア座標）。"""

    def __init__(self, name, head, parent, tail=None, tail_bone=None, rot=True, mov=True,
                 append=None, tip=False, tag=""):
        self.name = name
        self.head = Vector(head)
        self.parent = parent          # Blender のボーン名
        self.tail = Vector(tail) if tail is not None else None
        self.tail_bone = tail_bone    # 表示先（ボーン名）
        self.rot, self.mov = rot, mov
        self.append = append          # (付与親, 付与率)
        self.tip = tip                # 先端（表示先なし・操作なし）
        self.tag = tag


def _plan(arm, names, tops, prefix, both_legs, report):
    """作るボーン・IK・スカート1段目の付与を決める。
    戻り値: (ボーン[_B], IK[(IK名, 先端名, リンク名, 制限(lo,hi) or None)], {1段目: S_07名}, 脚の補助を作るか)"""
    lower = names.pb("下半身")
    legs = {s: _leg_bone(names, "足", s) for s in "LR"}
    knees = {s: _leg_bone(names, "ひざ", s) for s in "LR"}
    if lower is None or legs["L"] is None or legs["R"] is None:
        report.append("下半身・左足・右足が見つかりません")
        return None
    bones = arm.data.bones
    hip = {s: bones[legs[s].name].head_local.copy() for s in "LR"}
    if knees["L"] is not None and knees["R"] is not None:
        knee_z = 0.5 * (bones[knees["L"].name].head_local.z + bones[knees["R"].name].head_local.z)
    else:
        knee_z = 0.5 * (bones[legs["L"].name].tail_local.z + bones[legs["R"].name].tail_local.z)
    k = max(1e-4, 0.5 * (hip["L"].z + hip["R"].z) - knee_z)
    gap = (hip["L"] - hip["R"]).to_2d().length
    cx = 0.5 * (hip["L"].x + hip["R"].x)
    cy = 0.5 * (hip["L"].y + hip["R"].y)
    hem_z = knee_z + _R_HEM_UP * k
    lower_n = lower.name
    P = prefix
    tag = P

    out, iks = [], []
    # ---- 脚の補助（左右で1回。ほかの接頭語ですでにあれば使い回す）----
    # legC: 脚の回転をそのまま受け取る / legQ: legC の子の点へ向く（脚のねじれを除いた振り）/
    # legQC: 股関節の位置で legQ の回転を受け取る（裾の点はこの子にする）
    leg_names = {}
    made = {}
    for s in "LR":
        sx = 1.0 if s == "L" else -1.0
        nm = {"C": "legC_" + s, "Q": "legQ_" + s, "QT": "legQ_%s_" % s, "QIK": "legQ_IK_" + s,
              "QC": "legQC_" + s}
        leg_names[s] = nm
        if all(bones.get(v) is not None and bones[v].get(_IKS_KEY) for v in nm.values()):
            continue                     # 前に作った脚の補助がそのまま使える
        base = hip[s] + Vector((sx * _R_LEG_OFS[0] * k, _R_LEG_OFS[1] * k, _R_LEG_OFS[2] * k))
        made[s] = dict(
            C=_B(nm["C"], base, lower_n, tail_bone=nm["QIK"], append=(legs[s].name, 1.0), tag=_LEG_TAG),
            Q=_B(nm["Q"], base, lower_n, tail_bone=nm["QT"], tag=_LEG_TAG),
            QT=_B(nm["QT"], base + Vector((0, 0, -_R_LEGQ_TIP * k)), nm["Q"], tip=True, tag=_LEG_TAG),
            QIK=_B(nm["QIK"], base + Vector((0, 0, -_R_LEGQ_IK * k)), nm["C"], tag=_LEG_TAG),
            QC=_B(nm["QC"], hip[s], lower_n, tail=hip[s] + Vector((0, 0, -0.3 * k)),
                  append=(nm["Q"], 1.0), tag=_LEG_TAG))
        iks.append((nm["QIK"], nm["QT"], nm["Q"], None))
    make_leg = bool(made)
    # 並び: legC 左右 → legQ 左 → legQ 右 → legQC 左右（参考モデルと同じ）
    for key in ("C",):
        out += [made[s][key] for s in "LR" if s in made]
    for s in "LR":
        if s in made:
            out += [made[s]["Q"], made[s]["QT"], made[s]["QIK"]]
    out += [made[s]["QC"] for s in "LR" if s in made]

    # ---- 列 ----
    cols = []
    for nm in tops:
        h = bones[nm].head_local.copy()
        dx, dy = h.x - cx, h.y - cy
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            report.append("%s は体の中心にあるので飛ばしました" % nm)
            continue
        side = "L" if dx >= -1e-4 * k else "R"
        n = Vector((dx, dy, 0.0)).normalized()
        cols.append([nm, h, side, n])
    if not cols:
        report.append("スカートの1段目が見つかりません")
        return None
    # 左右ごとに、前（-Y）から後ろへ番号を振る
    for s in "LR":
        cs = [c for c in cols if c[2] == s]
        cs.sort(key=lambda c: math.atan2(abs(c[3].x), -c[3].y))
        for i, c in enumerate(cs):
            c.append("%02d" % (i + 1))

    stage = {k_: [] for k_ in ("01K", "01", "01T", "02K", "02", "02T", "03", "04K", "04", "04T",
                              "05", "06K", "06", "06T", "07K", "07", "07T")}
    top_append = {}
    for nm, h, s, n, idx in cols:
        sx = 1.0 if s == "L" else -1.0
        other = "R" if s == "L" else "L"
        sdir = Vector((sx, 0.0, 0.0))
        # 輪の接線（前→後ろ向き）。脚の外向き(sdir)と同じ側を X 軸にする。逆向きにした列は制限も逆
        t_fb = Vector((-n.y, n.x, 0.0)) * sx
        if t_fb.dot(sdir) >= -1e-6:
            tan, lim = t_fb, (0.0, _LIMIT_DEG)
        else:
            tan, lim = -t_fb, (-_LIMIT_DEG, 0.0)
        # 参考モデルの列の向きは、接線より脚の前後（脚の外向き sdir）寄り。接線の角度 θ を θ×|θ|/90 にする
        # （真横の列は接線のまま、前後の列ほど脚の外向きに近い）。脚を前に出したとき、横前の列も押される
        th = math.atan2(sdir.cross(tan).z, sdir.dot(tan))
        th2 = th * abs(th) / (0.5 * math.pi)
        tan = Vector((math.cos(th2) * sdir.x - math.sin(th2) * sdir.y,
                      math.sin(th2) * sdir.x + math.cos(th2) * sdir.y, 0.0))
        two = both_legs and abs(n.x) < _BOTH_LEGS_NX
        nmf = lambda st, b="": "%s_%s%s-%s_%s" % (P, st, b, idx, s)
        par = bones[nm].parent.name if bones[nm].parent is not None else lower_n
        down = lambda r: h + Vector((0, 0, -r * k))
        mid = Vector((h.x, h.y, h.z - _R_MID_DOWN * k))
        hem = Vector((h.x, h.y, hem_z))
        qc, qc_o = leg_names[s]["QC"], leg_names[other]["QC"]

        s01, s01t, s01k = nmf("01"), nmf("01") + "_", "%s_01K-%s_%s" % (P, idx, s)
        stage["01K"].append(_B(s01k, h + tan * (_R_S01 * k), par, tag=tag))
        stage["01"].append(_B(s01, h, par, tail_bone=s01t, tag=tag))
        stage["01T"].append(_B(s01t, h + sdir * (_R_S01 * k), s01, tip=True, tag=tag))
        iks.append((s01k, s01t, s01, None))

        chains = [("", qc, hem)]
        if two:
            ho = hip[other]
            v = Vector((h.x - ho.x, h.y - ho.y, 0.0))
            v = v.normalized() if v.length > 1e-6 else Vector((-sx, 0, 0))
            p_b = Vector((ho.x, ho.y, hem_z)) + v * (_R_OTHER_LEG * gap)
            chains.append(("B", qc_o, p_b))
        for b, legqc, target in chains:
            s02, s02t, s02k = nmf("02", b), nmf("02", b) + "_", "%s_02%sK-%s_%s" % (P, b, idx, s)
            s03 = nmf("03", b)
            s04, s04t, s04k = nmf("04", b), nmf("04", b) + "_", "%s_04%sK-%s_%s" % (P, b, idx, s)
            s05 = nmf("05", b)
            stage["02K"].append(_B(s02k, target, legqc, tag=tag))
            stage["02"].append(_B(s02, h, s01, tail_bone=s02t, tag=tag))
            stage["02T"].append(_B(s02t, down(_R_TIPS["02" + b]), s02, tip=True, tag=tag))
            stage["03"].append(_B(s03, h, s01, tail=down(0.2), append=(s02, 0.25), tag=tag))
            stage["04K"].append(_B(s04k, mid, s03, tag=tag))
            stage["04"].append(_B(s04, h, s01, tail_bone=s04t, tag=tag))
            stage["04T"].append(_B(s04t, down(_R_TIPS["04" + b]), s04, tip=True, tag=tag))
            stage["05"].append(_B(s05, h, s01, tail=down(0.2), append=(s04, 4.0), tag=tag))
            iks.append((s02k, s02t, s02, None))
            iks.append((s04k, s04t, s04, lim))
        s05, s05b = nmf("05"), nmf("05", "B")
        if two:
            s06, s06t, s06k = nmf("06"), nmf("06") + "_", "%s_06K-%s_%s" % (P, idx, s)
            stage["06K"].append(_B(s06k, mid, s05b, tag=tag))
            stage["06"].append(_B(s06, h, s05, tail_bone=s06t, tag=tag))
            stage["06T"].append(_B(s06t, down(_R_TIPS["06"]), s06, tip=True, tag=tag))
            iks.append((s06k, s06t, s06, lim))
            k_par = s06
        else:
            k_par = s05
        s07, s07t, s07k = nmf("07"), nmf("07") + "_", "%s_07K-%s_%s" % (P, idx, s)
        stage["07K"].append(_B(s07k, hem, k_par, tag=tag))
        stage["07"].append(_B(s07, h, par, tail_bone=s07t, tag=tag))
        stage["07T"].append(_B(s07t, down(_R_TIPS["07"]), s07, tip=True, tag=tag))
        iks.append((s07k, s07t, s07, None))
        top_append[nm] = s07
    for st in stage.values():
        out.extend(st)
    return out, iks, top_append, make_leg, leg_names


def _set_bone_order(root, arm, order):
    """bone_id を order の順に振り直す。付与親・表示先・ボーンモーフの参照は名前で控えて戻す。"""
    pbs = _real_pbs(arm)
    refs = {pb.name: (pb.mmd_bone.additional_transform_bone, pb.mmd_bone.display_connection_bone)
            for pb in pbs}
    morph_refs = []
    try:
        for m in root.mmd_root.bone_morphs:
            for d in m.data:
                morph_refs.append((d, d.bone))
    except Exception:
        pass
    for i, nm in enumerate(order):
        pb = arm.pose.bones.get(nm)
        if pb is not None:
            pb.mmd_bone.bone_id = i
    for nm, (at, dc) in refs.items():
        mb = arm.pose.bones[nm].mmd_bone
        try:
            if at and mb.additional_transform_bone != at:
                mb.additional_transform_bone = at
        except Exception:
            pass
        try:
            if dc and mb.display_connection_bone != dc:
                mb.display_connection_bone = dc
        except Exception:
            pass
    for d, bn in morph_refs:
        try:
            if d.bone != bn:
                d.bone = bn
        except Exception:
            pass


def _current_order(arm, exclude=()):
    ex = set(exclude)
    pbs = [pb for pb in _real_pbs(arm) if pb.name not in ex]
    pbs.sort(key=lambda b: (b.mmd_bone.bone_id if b.mmd_bone.bone_id >= 0 else 1 << 30, b.name))
    return [pb.name for pb in pbs]


def _remove_rig(context, root, arm, prefix=None):
    """作った IK制御スカートのボーンを消す。prefix=None なら全部。
    スカート1段目の付与（S_07 から受け取るもの）も外す。消した本数を返す。"""
    bones = arm.data.bones
    gone = set()
    for b in bones:
        t = b.get(_IKS_KEY)
        if not t or t == _LEG_TAG:
            continue
        if prefix is None or t == prefix:
            gone.add(b.name)
    rest = {b.get(_IKS_KEY) for b in bones if b.get(_IKS_KEY) and b.name not in gone} - {_LEG_TAG}
    if not rest:                            # どのスカートも使わなくなった脚の補助も消す
        gone |= {b.name for b in bones if b.get(_IKS_KEY) == _LEG_TAG}
    if not gone:
        return 0
    for pb in _real_pbs(arm):
        mb = pb.mmd_bone
        if pb.bone.get(_IKS_TOP_KEY) is not None and mb.additional_transform_bone in gone:
            mb.has_additional_rotation = False
            mb.additional_transform_bone = ""
            mb.additional_transform_influence = 1.0
            mb.is_additional_transform_dirty = True
            try:
                del pb.bone[_IKS_TOP_KEY]
            except Exception:
                pass
        for c in list(pb.constraints):
            if pb.name in gone:
                continue
            if getattr(c, "subtarget", "") in gone and c.type in {"IK", "DAMPED_TRACK"}:
                pb.constraints.remove(c)
    order = _current_order(arm, exclude=gone)
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    for nm in gone:
        eb = ebs.get(nm)
        if eb is not None:
            ebs.remove(eb)
    bpy.ops.object.mode_set(mode="OBJECT")
    _set_bone_order(root, arm, order)
    _apply_append(arm)
    return len(gone)


def _build(context, root, arm, tops, prefix, both_legs, report):
    names = _Names(arm)
    res = _plan(arm, names, tops, prefix, both_legs, report)
    if res is None:
        return None
    specs, iks, top_append, make_leg, leg_names = res
    taken = {b.name for b in arm.data.bones}
    clash = [b.name for b in specs if b.name in taken]
    if clash:
        report.append("同じ名前のボーンがすでにあります（%s ほか）。接頭語を変えてください" % clash[0])
        return None

    # ---- ボーンを作る ----
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    for b in specs:
        eb = ebs.new(b.name)
        eb.head = b.head
        eb.tail = b.head + Vector((0, 0, 0.05))
        eb.use_connect = False
        eb.use_deform = False
        eb.inherit_scale = "NONE"
        eb[_IKS_KEY] = b.tag
    spec_of = {b.name: b for b in specs}
    for b in specs:
        eb = ebs[b.name]
        if b.parent and ebs.get(b.parent) is not None:
            eb.parent = ebs[b.parent]
        if b.tail_bone and b.tail_bone in spec_of:
            tail = spec_of[b.tail_bone].head
        elif b.tail is not None:
            tail = b.tail
        elif b.tip and eb.parent is not None:
            d = (b.head - eb.parent.head)
            tail = b.head + (d.normalized() * max(0.02, 0.25 * d.length) if d.length > 1e-6
                             else Vector((0, 0, -0.05)))
        else:
            tail = b.head + Vector((0, 0, -0.1))
        if (tail - b.head).length < 1e-5:
            tail = b.head + Vector((0, 0, -0.1))
        eb.tail = tail
        eb.roll = 0.0
    bpy.ops.object.mode_set(mode="OBJECT")

    # ---- mmd_bone の属性（番号を先に振ってから、表示先・付与の参照を入れる）----
    FnBone = _fn_bone()
    if FnBone is not None:
        for b in specs:
            try:
                FnBone.get_or_assign_bone_id(arm.pose.bones[b.name])
            except Exception:
                pass
    for b in specs:
        pb = arm.pose.bones[b.name]
        mb = pb.mmd_bone
        mb.name_j = b.name
        mb.name_e = b.name
        mb.transform_order = 0
        mb.transform_after_dynamics = False
        mb.is_controllable = not b.tip
        if b.tail_bone:
            mb.display_connection_type = "BONE"
            mb.display_connection_bone = b.tail_bone
            mb.is_tip = False
        else:
            mb.display_connection_type = "OFFSET"
            mb.is_tip = True
        pb.lock_rotation = (b.tip or not b.rot,) * 3
        pb.lock_location = (b.tip or not b.mov,) * 3
        pb.lock_scale = (True, True, True)
        # 補助ボーンなので隠す（PMX でも非表示。IK と付与は隠れていても効く）
        try:
            pb.hide = True
        except Exception:
            pass
        try:
            pb.bone.hide = True
        except Exception:
            pass
    for b in specs:
        if b.append:
            mb = arm.pose.bones[b.name].mmd_bone
            mb.has_additional_rotation = True
            mb.has_additional_location = False
            mb.additional_transform_bone = b.append[0]
            mb.additional_transform_influence = float(b.append[1])
            mb.is_additional_transform_dirty = True
    # スカート1段目は S_07 の回転を受け取る
    for top, s07 in top_append.items():
        pb = arm.pose.bones[top]
        mb = pb.mmd_bone
        mb.has_additional_rotation = True
        mb.has_additional_location = False
        mb.additional_transform_bone = s07
        mb.additional_transform_influence = 1.0
        mb.is_additional_transform_dirty = True
        pb.bone[_IKS_TOP_KEY] = s07

    # ---- IK（mmd_tools の取り込みと同じ形。制限は PMX の向きで渡す）----
    data = [{"ik": 1, "name": ik, "ik_target": tip, "ik_loop": _IK_LOOP, "ik_angle": _IK_UNIT_DEG}
            for ik, tip, _link, _lim in iks]
    links = {}
    for ik, _tip, link, lim in iks:
        if lim is None:
            links[ik] = [(link, False, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))]
        else:
            links[ik] = [(link, True, (math.radians(lim[0]), 0.0, 0.0), (math.radians(lim[1]), 0.0, 0.0))]
    n_ik = _build_ik_from_csv(arm, arm, data, links, lambda n: n)

    # ---- ボーン順: 補助ボーンは、スカートより前・脚のIKより後 ----
    new = [b.name for b in specs]
    order = _current_order(arm, exclude=new)
    chain = set(_descendants(arm, tops))
    after_names = [lower.name if (lower := names.pb("下半身")) else ""]
    for base in ("足", "ひざ", "足首", "足ＩＫ", "足IK", "つま先ＩＫ", "つま先IK"):
        for s in "LR":
            pb = _leg_bone(names, base, s)
            if pb is not None:
                after_names.append(pb.name)
    for s in "LR":
        after_names += list(leg_names[s].values())
    for top in tops:
        p = arm.data.bones[top].parent
        if p is not None:
            after_names.append(p.name)
    must = max([order.index(n) for n in after_names if n in order], default=-1)
    first = min([order.index(n) for n in chain if n in order], default=len(order))
    if first > must:
        order = order[:first] + new + order[first:]
    else:
        # スカートが脚のIKより前に並んでいる: スカートの列を補助ボーンの後ろへ移す
        cut = must + 1
        before = [n for n in order[:cut] if n not in chain]
        after = [n for n in order[cut:] if n not in chain]
        order = before + new + [n for n in order if n in chain] + after
        report.append("スカートのボーン順を、脚のIKより後ろへ移しました")
    _set_bone_order(root, arm, order)

    err = _apply_append(arm)
    if err:
        report.append("付与の適用に失敗しました: %s" % err)
    return dict(bones=len(specs), ik=n_ik, cols=len(top_append), legs=make_leg,
                both=sum(1 for b in specs if b.name.startswith(prefix + "_06K")))


def _apply_append(arm):
    """mmd_tools の付与を適用する。付与の影ボーンを入れるボーンコレクション（mmd_shadow / mmd_dummy）が
    消されているモデルでは適用が途中で止まるので、mmd_tools の関数で先に用意する。失敗したら理由を返す。"""
    FnBone = _fn_bone()
    if FnBone is None:
        return "mmd_tools が見つかりません"
    try:
        FnBone.setup_special_bone_collections(arm)
    except Exception:
        pass
    try:
        FnBone.apply_additional_transformation(arm)
    except Exception as e:
        return str(e)
    return None


def _rigid_dynamic_tops(root, tops):
    """1段目に、物理で動く剛体が付いている列の数。"""
    n = 0
    try:
        from .utils import _iter_descendants, _mmd_type
        ts = set(tops)
        for o in _iter_descendants(root):
            if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.bone in ts and o.mmd_rigid.type != "0":
                n += 1
    except Exception:
        pass
    return n


def _enter(context, arm):
    """オブジェクトモードでアーマチュアをアクティブにする。戻すための (active, mode) を返す。"""
    prev_active = context.view_layer.objects.active
    prev_mode = prev_active.mode if prev_active is not None else "OBJECT"
    if prev_active is not None and prev_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    arm.hide_set(False)
    arm.hide_viewport = False
    context.view_layer.objects.active = arm
    return prev_active, prev_mode


def _leave(context, prev_active, prev_mode):
    try:
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            bpy.ops.object.mode_set(mode=prev_mode)
    except Exception:
        pass


class MMDPBE_OT_ik_skirt_build(Operator):
    bl_idname = "mmd_pbe.ik_skirt_build"
    bl_label = "IK制御スカートを作る"
    bl_description = ("選んだスカートの1段目（各列の一番上のボーン）に、脚の振りで外側へ開くIKを付ける。"
                      "列ごとに補助ボーンとIKを作り、1段目はその回転を付与で受け取る（物理は使わない）。"
                      "同じ接頭語で作り直すと、前に作ったものは消してから作る")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _pmxe_root(context) is not None

    def execute(self, context):
        from .ops_autophys import _ap_selected_bone_names
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            self.report({"ERROR"}, "MMDモデルのアーマチュアが見つかりません")
            return {"CANCELLED"}
        prefix = (s.ik_skirt_prefix or "S").strip() or "S"
        sel = _ap_selected_bone_names(context, arm, s)
        tops = _column_tops(arm, sel)
        if not tops:
            self.report({"ERROR"}, "スカートの1段目のボーンを選んでください（列ごとの一番上）")
            return {"CANCELLED"}
        # すでにほかの付与を持っている1段目は、上書きしない
        busy = [t for t in tops
                if arm.pose.bones[t].mmd_bone.has_additional_rotation
                and not arm.data.bones[t].get(_IKS_TOP_KEY)]
        if busy:
            self.report({"ERROR"}, "%s ほか %d 本は、すでに回転付与があります。外してから作ってください"
                        % (busy[0], len(busy)))
            return {"CANCELLED"}
        prev = _enter(context, arm)
        report = []
        try:
            removed = _remove_rig(context, root, arm, prefix)
            res = _build(context, root, arm, tops, prefix, s.ik_skirt_both_legs, report)
        finally:
            _leave(context, *prev)
        if res is None:
            self.report({"ERROR"}, "。".join(report) or "作れませんでした")
            return {"CANCELLED"}
        msg = "IK制御スカート: %d 列（両脚で押す列 %d）、補助ボーン %d 本、IK %d 個" % (
            res["cols"], res["both"], res["bones"], res["ik"])
        if removed:
            msg += "（前に作った %d 本は消して作り直し）" % removed
        dyn = _rigid_dynamic_tops(root, tops)
        if dyn:
            msg += "。1段目に物理で動く剛体が %d 個あります。IKで動かすには1段目をボーン追従にしてください" % dyn
        if report:
            msg += "。" + "。".join(report)
        self.report({"WARNING"} if (dyn or any("失敗" in x for x in report)) else {"INFO"}, msg)
        try:
            bpy.ops.mmd_pbe.pmxe_refresh_bones()
        except Exception:
            pass
        _tag_redraw_view3d()
        return {"FINISHED"}


class MMDPBE_OT_ik_skirt_remove(Operator):
    bl_idname = "mmd_pbe.ik_skirt_remove"
    bl_label = "IK制御スカートを消す"
    bl_description = "この接頭語で作ったIK制御スカートの補助ボーンを消し、スカート1段目の付与を外す"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _pmxe_root(context) is not None

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            self.report({"ERROR"}, "MMDモデルのアーマチュアが見つかりません")
            return {"CANCELLED"}
        prefix = (s.ik_skirt_prefix or "S").strip() or "S"
        prev = _enter(context, arm)
        try:
            n = _remove_rig(context, root, arm, prefix)
        finally:
            _leave(context, *prev)
        if not n:
            self.report({"INFO"}, "接頭語「%s」で作ったIK制御スカートはありません" % prefix)
            return {"CANCELLED"}
        self.report({"INFO"}, "IK制御スカートの補助ボーン %d 本を消しました" % n)
        try:
            bpy.ops.mmd_pbe.pmxe_refresh_bones()
        except Exception:
            pass
        _tag_redraw_view3d()
        return {"FINISHED"}


classes = (
    MMDPBE_OT_ik_skirt_build,
    MMDPBE_OT_ik_skirt_remove,
)
