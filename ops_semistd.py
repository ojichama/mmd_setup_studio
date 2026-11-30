# SPDX-License-Identifier: GPL-3.0-or-later
"""準標準ボーンの作成（PMXE の準標準ボーン追加プラグインと同じ並び）。

作るもの（チェックで選ぶ）:
  全ての親 / 腕捩れ(+腕捩1〜3) / 手捩れ(+手捩1〜3) / 上半身2 / グルーブ / 腰(+腰キャンセル) /
  足IK親 / 操作中心 / 足先EX(+足D・ひざD・足首D) / 手持ちアクセサリ用ダミー /
  肩キャンセル(肩P・肩C) / 親指０
ウェイト置換:
  足→足D・ひざ→ひざD・足首→足首D（つま先側は足先EX）、腕→腕捩1〜3・腕捩、ひじ→手捩1〜3・手捩、
  上半身→上半身2（高さで分ける）、手首→親指０（親指の付け根）
mmd_tools は改変せず、mmd_bone の属性（付与・軸制限・表示先・bone_id）と表示枠を書くだけ。
"""
import bpy
import math
import re
from mathutils import Vector
from bpy.types import Operator
from .utils import (_pmxe_root, _model_armature, _model_meshes, _rebuild_pmxe_bones,
                    _tag_redraw_view3d, _import_mmd_tools_api, _frame_bones_to_group)


# ---------------------------------------------------------------------------
# 名前の解決
# ---------------------------------------------------------------------------
_SIDE_JP = {"L": "左", "R": "右"}


def _fn_bone():
    """mmd_tools の FnBone（無ければ None）。"""
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is None:
        return None
    try:
        import importlib
        base = model_mod.__name__.rsplit(".core.model", 1)[0]
        return importlib.import_module(base + ".core.bone").FnBone
    except Exception:
        return None


class _Names:
    """MMD名（name_j）⇔ Blenderボーン名 の対応。

    mmd_tools で読み込んだモデルは 左腕 が 腕_L になっていることが多い。
    モデルの 左腕 の Blender名を見て、新しく作るボーンも同じ流儀で名付ける。"""

    def __init__(self, arm):
        self.arm = arm
        self.by_j = {}
        for pb in arm.pose.bones:
            if getattr(pb, "is_mmd_shadow_bone", False):
                continue
            nj = pb.mmd_bone.name_j or pb.name
            self.by_j.setdefault(nj, pb)
            self.by_j.setdefault(pb.name, pb)
        self.underscore = False
        ref = self.by_j.get("左腕")
        if ref is not None and ref.name.endswith("_L"):
            self.underscore = True

    def pb(self, name_j):
        """MMD名からポーズボーン（無ければ None）。左腕 / 腕_L / 腕.L の揺れを吸収する。"""
        b = self.by_j.get(name_j)
        if b is not None:
            return b
        for side, jp in _SIDE_JP.items():
            if name_j.startswith(jp):
                base = name_j[1:]
                for cand in ("%s_%s" % (base, side), "%s.%s" % (base, side),
                             "%s_%s" % (base, side.lower()), "%s.%s" % (base, side.lower())):
                    b = self.arm.pose.bones.get(cand)
                    if b is not None and not getattr(b, "is_mmd_shadow_bone", False):
                        return b
        return None

    def bl(self, name_j):
        """新しいボーンに付ける Blender名。"""
        if self.underscore:
            for side, jp in _SIDE_JP.items():
                if name_j.startswith(jp):
                    return "%s_%s" % (name_j[1:], side)
        return name_j

    def refresh(self):
        self.__init__(self.arm)


_NAME_E = {
    "全ての親": "master", "操作中心": "view cnt", "グルーブ": "groove", "腰": "waist",
    "上半身2": "upper body2",
    "左腕捩": "arm twist_L", "右腕捩": "arm twist_R",
    "左手捩": "wrist twist_L", "右手捩": "wrist twist_R",
    "左足IK親": "leg IKP_L", "右足IK親": "leg IKP_R",
    "左足D": "leg_L D", "右足D": "leg_R D", "左ひざD": "knee_L D", "右ひざD": "knee_R D",
    "左足首D": "ankle_L D", "右足首D": "ankle_R D", "左足先EX": "toe2_L", "右足先EX": "toe2_R",
    "左ダミー": "dummy_L", "右ダミー": "dummy_R",
    "左肩P": "shoulderP_L", "右肩P": "shoulderP_R", "左肩C": "shoulderC_L", "右肩C": "shoulderC_R",
    "左親指０": "thumb0_L", "右親指０": "thumb0_R",
    "腰キャンセル左": "waist_cancel_L", "腰キャンセル右": "waist_cancel_R",
}


def _name_e(name_j):
    if name_j in _NAME_E:
        return _NAME_E[name_j]
    for k in ("左腕捩", "右腕捩", "左手捩", "右手捩"):
        if name_j.startswith(k) and name_j[len(k):].isdigit():
            return _NAME_E[k].replace("_", name_j[len(k):] + "_")
    return ""


# ---------------------------------------------------------------------------
# ボーン仕様の組み立て
# ---------------------------------------------------------------------------
class _Spec:
    """作るボーン1本ぶんの仕様（編集モードに入る前に全部決めておく）。"""

    def __init__(self, name_j, head, parent_j=None, tail=None, rot=True, move=False,
                 visible=True, control=True, order=0, add_rot=None, fixed_axis=None,
                 local_axes=None, disp_bone=None, disp_offset=None, is_tip=False,
                 frame=None, frame_before=None, frame_after=None,
                 id_before=None, id_after=None, reparent=()):
        self.name_j = name_j
        self.head = Vector(head)
        self.parent_j = parent_j          # MMD名（新規ボーンでも可）
        self.tail = Vector(tail) if tail is not None else None
        self.rot, self.move, self.visible, self.control = rot, move, visible, control
        self.order = order                # 変形階層
        self.add_rot = add_rot            # (付与親MMD名, 影響)
        self.fixed_axis = fixed_axis      # Blender方向ベクトル
        self.local_axes = local_axes      # (x方向, z方向) Blender
        self.disp_bone = disp_bone        # 表示先ボーン（MMD名）
        self.disp_offset = disp_offset    # 表示先オフセット（Blender）
        self.is_tip = is_tip
        self.frame = frame                # 表示枠名（None なら frame_before/after のボーンの枠）
        self.frame_before = frame_before  # この枠項目の前に入れる（MMD名）
        self.frame_after = frame_after
        self.id_before = id_before        # ボーン順：このボーンの前（MMD名）
        self.id_after = id_after          # ボーン順：このボーンの後（MMD名）。両方 None なら末尾
        self.reparent = tuple(reparent)   # (子MMD名, ...) このボーンを新しい親にする
        self.bl_name = None               # 作成後に決まる


def _pos(pb, arm):
    return arm.matrix_world @ pb.head


def _height_unit(arm):
    """モデルの大きさ（ボーンの高さ）÷20。標準的な身長のモデルで 1.0。オフセット量の基準。"""
    zs = [(arm.matrix_world @ pb.head).z for pb in arm.pose.bones]
    if not zs:
        return 1.0
    return max(1e-3, (max(zs) - min(zs)) / 20.0)


def _parent_j(pb, names):
    """ポーズボーンの親のMMD名（無ければ None）。"""
    p = pb.parent
    while p is not None and getattr(p, "is_mmd_shadow_bone", False):
        p = p.parent
    if p is None:
        return None
    return p.mmd_bone.name_j or p.name


def _build_specs(s, arm, names, report):
    """チェック内容から仕様の一覧を作る。無いボーンに依存するものは飛ばして理由を report。"""
    specs = []
    exists = lambda nj: names.pb(nj) is not None
    P = lambda nj: _pos(names.pb(nj), arm)
    unit = _height_unit(arm)
    planned = set()
    # 親子は同じ実行の中で付け替わっていく（全ての親→センター、上半身2→肩、腰キャンセル→足）ので、
    # 「今の親」は既存の階層ではなく、ここまでの仕様を反映した表で引く
    pmap = {}
    for pb in arm.pose.bones:
        if getattr(pb, "is_mmd_shadow_bone", False):
            continue
        pmap[pb.mmd_bone.name_j or pb.name] = _parent_j(pb, names)
    cur_parent = lambda nj: pmap.get(nj)

    def add(spec):
        if exists(spec.name_j) or spec.name_j in planned:
            report("skip", "%s は既にあります" % spec.name_j)
            return False
        specs.append(spec)
        planned.add(spec.name_j)
        pmap[spec.name_j] = spec.parent_j
        for ch in spec.reparent:
            pmap[ch] = spec.name_j
        return True

    def need(*njs):
        miss = [n for n in njs if not exists(n)]
        return miss

    # ---- 操作中心（先頭） ----
    if s.ssb_control_center:
        add(_Spec("操作中心", (0, 0, 0), None, tail=(0, 0, unit * 0.5), rot=True, move=True,
                  disp_offset=(0, 0, 0), is_tip=True, frame="Root", id_before="__FIRST__"))
    # ---- 全ての親 ----
    if s.ssb_root:
        miss = need("センター")
        if miss:
            report("miss", "全ての親: センター がありません")
        else:
            c_par = cur_parent("センター")
            kids = ["センター"]
            # センターと同じ階層のルートボーン（足ＩＫなど親無し）もぶら下げる
            for pb in arm.pose.bones:
                if getattr(pb, "is_mmd_shadow_bone", False):
                    continue
                nj = pb.mmd_bone.name_j or pb.name
                if nj == "センター" or nj == "操作中心":
                    continue
                if cur_parent(nj) is None and c_par is None:
                    kids.append(nj)
            add(_Spec("全ての親", (0, 0, 0), c_par, tail=P("センター"), rot=True, move=True,
                      disp_bone="センター", frame="Root", id_before="センター", reparent=kids))
    # ---- グルーブ ----
    if s.ssb_groove:
        miss = need("センター")
        if miss:
            report("miss", "グルーブ: センター がありません")
        else:
            c = names.pb("センター")
            cpos = P("センター")
            kids = []
            for ch in c.children:
                if getattr(ch, "is_mmd_shadow_bone", False):
                    continue
                nj = ch.mmd_bone.name_j or ch.name
                if "ＩＫ" in nj or "IK" in nj:     # 足ＩＫはセンター直下のまま
                    continue
                kids.append(nj)
            gpos = cpos + Vector((0, 0, 0.2 * unit))
            add(_Spec("グルーブ", gpos, "センター", tail=gpos + Vector((0, 0, unit * 0.8)),
                      rot=True, move=True, disp_offset=(0, 0, unit * 0.8),
                      frame_after="センター", id_after="センター", reparent=kids))
    # ---- 腰 ----
    if s.ssb_waist:
        miss = need("下半身", "左足", "右足")
        if miss:
            report("miss", "腰: %s がありません" % "・".join(miss))
        else:
            lb = P("下半身")
            leg = (P("左足") + P("右足")) * 0.5
            wpos = lb + (leg - lb) * 0.6
            wpos.x = 0.0
            parent = "グルーブ" if ("グルーブ" in planned or exists("グルーブ")) else \
                (cur_parent("下半身") or "センター")
            kids = ["下半身"]
            if exists("上半身"):
                kids.append("上半身")
            add(_Spec("腰", wpos, parent, tail=lb, rot=True, move=False,
                      disp_offset=(0, 0, -(wpos - lb).length), frame_before="下半身",
                      id_after=("グルーブ" if parent == "グルーブ" else "センター"), reparent=kids))
            for jp in ("左", "右"):
                leg_j = jp + "足"
                add(_Spec("腰キャンセル" + jp, P(leg_j), "腰", tail=P(leg_j) + Vector((0, 0, -unit * 0.5)),
                          rot=True, visible=False, control=False, add_rot=("腰", -1.0),
                          disp_offset=(0, 0, 0), is_tip=True, reparent=(leg_j,)))
    # ---- 上半身2 ----
    if s.ssb_upper2:
        miss = need("上半身", "首")
        if miss:
            report("miss", "上半身2: %s がありません" % "・".join(miss))
        else:
            up = names.pb("上半身")
            u, n = P("上半身"), P("首")
            pos = u + (n - u) * 0.3
            kids = []
            for ch in up.children:
                if getattr(ch, "is_mmd_shadow_bone", False):
                    continue
                kids.append(ch.mmd_bone.name_j or ch.name)
            add(_Spec("上半身2", pos, "上半身", tail=n, rot=True, disp_bone="首",
                      frame_after="上半身", id_after="上半身", reparent=kids))
    # ---- 肩キャンセル ----
    if s.ssb_shoulder_cancel:
        for jp in ("左", "右"):
            miss = need(jp + "肩", jp + "腕")
            if miss:
                report("miss", "肩キャンセル: %s がありません" % "・".join(miss))
                continue
            sh = names.pb(jp + "肩")
            sp, ap = P(jp + "肩"), P(jp + "腕")
            add(_Spec(jp + "肩P", sp, cur_parent(jp + "肩"), tail=sp + (ap - sp).normalized() * unit * 0.3,
                      rot=True, disp_offset=(0, 0, 0), is_tip=True,
                      frame_before=jp + "肩", id_before=jp + "肩", reparent=(jp + "肩",)))
            add(_Spec(jp + "肩C", ap, jp + "肩", tail=ap + (ap - sp).normalized() * unit * 0.3,
                      rot=True, visible=False, control=False, add_rot=(jp + "肩P", -1.0),
                      disp_offset=(0, 0, 0), is_tip=True, reparent=(jp + "腕",)))
    # ---- 腕捩 ----
    if s.ssb_arm_twist:
        for jp in ("左", "右"):
            miss = need(jp + "腕", jp + "ひじ")
            if miss:
                report("miss", "腕捩: %s がありません" % "・".join(miss))
                continue
            a, e = P(jp + "腕"), P(jp + "ひじ")
            axis = (e - a).normalized()
            if not s.ssb_arm_twist_axis:
                # 補正なし：腕ボーン自身の向き（tail-head）をそのまま軸にする
                apb = names.pb(jp + "腕")
                v = arm.matrix_world.to_3x3() @ (apb.tail - apb.head)
                axis = v.normalized() if v.length > 1e-6 else axis
            tw = jp + "腕捩"
            add(_Spec(tw, a + (e - a) * 0.6, jp + "腕", tail=a + (e - a) * 0.6 + axis * unit * 0.3,
                      rot=True, fixed_axis=axis, disp_offset=(0, 0, 0), is_tip=True,
                      frame_after=jp + "腕", id_after=jp + "腕", reparent=(jp + "ひじ",)))
            for i, t in ((1, 0.25), (2, 0.5), (3, 0.75)):
                add(_Spec("%s%d" % (tw, i), a + (e - a) * t, jp + "腕",
                          tail=a + (e - a) * t + axis * unit * 0.2, rot=True, visible=False,
                          control=False, add_rot=(tw, t), disp_offset=(0, 0, 0), is_tip=True))
    # ---- 手捩 ----
    if s.ssb_wrist_twist:
        for jp in ("左", "右"):
            miss = need(jp + "ひじ", jp + "手首")
            if miss:
                report("miss", "手捩: %s がありません" % "・".join(miss))
                continue
            e, w = P(jp + "ひじ"), P(jp + "手首")
            axis = (w - e).normalized()
            if not s.ssb_arm_twist_axis:
                epb = names.pb(jp + "ひじ")
                v = arm.matrix_world.to_3x3() @ (epb.tail - epb.head)
                axis = v.normalized() if v.length > 1e-6 else axis
            tw = jp + "手捩"
            add(_Spec(tw, e + (w - e) * 0.6, jp + "ひじ", tail=e + (w - e) * 0.6 + axis * unit * 0.3,
                      rot=True, fixed_axis=axis, disp_offset=(0, 0, 0), is_tip=True,
                      frame_after=jp + "ひじ", id_after=jp + "ひじ", reparent=(jp + "手首",)))
            for i, t in ((1, 0.25), (2, 0.5), (3, 0.75)):
                add(_Spec("%s%d" % (tw, i), e + (w - e) * t, jp + "ひじ",
                          tail=e + (w - e) * t + axis * unit * 0.2, rot=True, visible=False,
                          control=False, add_rot=(tw, t), disp_offset=(0, 0, 0), is_tip=True))
    # ---- 手持ちアクセサリ用ダミー ----
    if s.ssb_dummy:
        for jp in ("左", "右"):
            miss = need(jp + "手首")
            if miss:
                report("miss", "ダミー: %s がありません" % "・".join(miss))
                continue
            w = P(jp + "手首")
            mid = names.pb(jp + "中指１") or names.pb(jp + "中指1")
            tip = _pos(mid, arm) if mid is not None else (arm.matrix_world @ names.pb(jp + "手首").tail)
            pos = w + (tip - w) * 0.5
            add(_Spec(jp + "ダミー", pos, jp + "手首", tail=pos + (tip - w).normalized() * unit * 0.4,
                      rot=True, move=True, disp_offset=(0, 0, 0), is_tip=True,
                      frame_after=jp + "手首", id_after=jp + "手首"))
    # ---- 親指０ ----
    if s.ssb_thumb0:
        for jp in ("左", "右"):
            t1 = names.pb(jp + "親指１") or names.pb(jp + "親指1")
            if t1 is None or not exists(jp + "手首"):
                report("miss", "親指０: %s親指１ か %s手首 がありません" % (jp, jp))
                continue
            t1j = t1.mmd_bone.name_j or t1.name
            w, p1 = P(jp + "手首"), _pos(t1, arm)
            pos = w + (p1 - w) * (2.0 / 3.0)
            la = None
            if s.ssb_thumb0_axis:
                la = _thumb_axes(pos, p1)
            add(_Spec(jp + "親指０", pos, jp + "手首", tail=p1, rot=True, disp_bone=t1j,
                      local_axes=la, frame_before=t1j, id_before=t1j, reparent=(t1j,)))
    # ---- 足IK親 ----
    if s.ssb_leg_ik_parent:
        for jp in ("左", "右"):
            ik = names.pb(jp + "足ＩＫ") or names.pb(jp + "足IK")
            if ik is None:
                report("miss", "足IK親: %s足ＩＫ がありません" % jp)
                continue
            ikj = ik.mmd_bone.name_j or ik.name
            ip = _pos(ik, arm)
            pos = Vector((ip.x, ip.y, 0.0))
            ik_par = cur_parent(ikj)
            if ik_par is None and ("全ての親" in planned or exists("全ての親")):
                ik_par = "全ての親"
            add(_Spec(jp + "足IK親", pos, ik_par, tail=ip if (ip - pos).length > 1e-4 else pos + Vector((0, 0, unit * 0.3)),
                      rot=True, move=True, disp_bone=ikj, frame_before=ikj, id_before=ikj,
                      reparent=(ikj,)))
    # ---- 足先EX と D ボーン ----
    if s.ssb_toe_ex:
        for jp in ("左", "右"):
            miss = need(jp + "足", jp + "ひざ", jp + "足首")
            if miss:
                report("miss", "足先EX: %s がありません" % "・".join(miss))
                continue
            leg, knee, ankle = names.pb(jp + "足"), names.pb(jp + "ひざ"), names.pb(jp + "足首")
            lp, kp, ap = P(jp + "足"), P(jp + "ひざ"), P(jp + "足首")
            toe_pb = names.pb(jp + "つま先ＩＫ") or names.pb(jp + "つま先IK") or names.pb(jp + "つま先")
            tp = _pos(toe_pb, arm) if toe_pb is not None else (arm.matrix_world @ ankle.tail)
            ctrl = bool(s.ssb_leg_d_control)
            order = max(leg.mmd_bone.transform_order, knee.mmd_bone.transform_order,
                        ankle.mmd_bone.transform_order) + 1
            add(_Spec(jp + "足D", lp, cur_parent(jp + "足"), tail=kp, rot=True, visible=ctrl,
                      control=ctrl, order=order, add_rot=(jp + "足", 1.0), disp_bone=jp + "ひざD",
                      frame=(jp + "足" if ctrl else None), frame_after=(jp + "足首" if ctrl else None)))
            add(_Spec(jp + "ひざD", kp, jp + "足D", tail=ap, rot=True, visible=ctrl, control=ctrl,
                      order=order, add_rot=(jp + "ひざ", 1.0), disp_bone=jp + "足首D",
                      frame_after=(jp + "足D" if ctrl else None)))
            add(_Spec(jp + "足首D", ap, jp + "ひざD", tail=ap + (tp - ap) * (2.0 / 3.0), rot=True,
                      visible=ctrl, control=ctrl, order=order, add_rot=(jp + "足首", 1.0),
                      disp_bone=jp + "足先EX", frame_after=(jp + "ひざD" if ctrl else None)))
            ex = ap + (tp - ap) * (2.0 / 3.0)
            add(_Spec(jp + "足先EX", ex, jp + "足首D", tail=tp, rot=True, order=order,
                      disp_offset=(tp - ex), frame_after=(jp + "足首D" if ctrl else jp + "足首")))
    return specs


def _thumb_axes(p0, p1):
    """親指のローカル軸（X=指先向き、Z は mmd_tools の自動ロールと同じ作り方）。"""
    y = (p1 - p0)
    if y.length < 1e-6:
        return None
    y.normalize()
    xz = Vector((y.x, y.z))
    if xz.length < 1e-6:
        return None
    xz.normalize()
    theta = math.atan2(xz.y, xz.x)
    p3 = Vector((p1.x - math.sin(theta), p1.y, p1.z + math.cos(theta)))
    z_tmp = (p3 - p0).normalized()
    x = y.cross(z_tmp)
    return (y, x)


# ---------------------------------------------------------------------------
# 実際に作る
# ---------------------------------------------------------------------------
def _set_flags(pb, spec):
    pb.lock_rotation = (not spec.rot,) * 3
    pb.lock_location = (not spec.move,) * 3
    pb.lock_scale = (True, True, True)
    try:
        pb.hide = not spec.visible
    except Exception:
        pass
    try:
        pb.id_data.data.bones[pb.name].hide = not spec.visible
    except Exception:
        pass


def _to_pmx_axis(v):
    """Blender方向 → mmd_bone に入れる PMX 表記 (x, y上, z)。"""
    v = Vector(v)
    if v.length < 1e-9:
        return (1.0, 0.0, 0.0)
    v.normalize()
    return (v.x, v.z, v.y)


def _create_bones(context, root, arm, names, specs):
    """specs のボーンを作り、親子・属性・表示枠・順序を設定する。作った数を返す。"""
    if not specs:
        return 0
    prev_active = context.view_layer.objects.active
    prev_mode = context.object.mode if context.object else "OBJECT"
    if context.object is not None and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    was_hidden = arm.hide_viewport, arm.hide_get()
    arm.hide_viewport = False
    arm.hide_set(False)
    context.view_layer.objects.active = arm
    inv = arm.matrix_world.inverted()

    # 既存ボーンの Blender名（MMD名→Blender名）。新規ぶんは作りながら足す
    bl_of = {}
    for pb in arm.pose.bones:
        if getattr(pb, "is_mmd_shadow_bone", False):
            continue
        bl_of[pb.mmd_bone.name_j or pb.name] = pb.name
        bl_of[pb.name] = pb.name

    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    made = []
    for sp in specs:
        nm = names.bl(sp.name_j)
        if nm in ebs:
            k = 1
            while ("%s.%03d" % (nm, k)) in ebs:
                k += 1
            nm = "%s.%03d" % (nm, k)
        eb = ebs.new(nm)
        head = inv @ sp.head
        tail = inv @ sp.tail if sp.tail is not None else head + Vector((0, 0, 0.5))
        if (tail - head).length < 1e-4:
            tail = head + Vector((0, 0, 0.3))
        eb.head, eb.tail = head, tail
        eb.use_connect = False
        eb.use_deform = True
        eb.inherit_scale = "NONE"
        sp.bl_name = nm
        bl_of[sp.name_j] = nm
        made.append(sp)
    # 親子（新規同士の親も含めて、全部作ってから）
    for sp in made:
        eb = ebs[sp.bl_name]
        if sp.parent_j and sp.parent_j in bl_of and bl_of[sp.parent_j] in ebs:
            p = ebs[bl_of[sp.parent_j]]
            if p != eb:
                eb.parent = p
                eb.roll = p.roll
        for child_j in sp.reparent:
            cn = bl_of.get(child_j)
            if cn is None or cn not in ebs:
                continue
            ch = ebs[cn]
            if ch == eb:
                continue
            ch.use_connect = False      # 接続のままだと新しい親の tail に頭が吸い付く
            ch.parent = eb
    bpy.ops.object.mode_set(mode="OBJECT")

    # ポーズボーンの属性
    FnBone = _fn_bone()
    for sp in made:
        pb = arm.pose.bones.get(sp.bl_name)
        if pb is None:
            continue
        mb = pb.mmd_bone
        mb.name_j = sp.name_j
        mb.name_e = _name_e(sp.name_j)
        mb.is_controllable = sp.control
        mb.transform_order = sp.order
        mb.transform_after_dynamics = False
        _set_flags(pb, sp)
        if sp.fixed_axis is not None:
            mb.enabled_fixed_axis = True
            mb.fixed_axis = _to_pmx_axis(sp.fixed_axis)
        if sp.local_axes is not None:
            mb.enabled_local_axes = True
            mb.local_axis_x = _to_pmx_axis(sp.local_axes[0])
            mb.local_axis_z = _to_pmx_axis(sp.local_axes[1])
        mb.is_tip = bool(sp.is_tip)
        if sp.disp_bone and sp.disp_bone in bl_of:
            mb.display_connection_type = "BONE"
            mb.display_connection_bone = bl_of[sp.disp_bone]
        else:
            mb.display_connection_type = "OFFSET"
        if FnBone is not None:
            try:
                FnBone.get_or_assign_bone_id(pb)
            except Exception:
                pass
    # 付与（親が新規の場合もあるので属性を全部入れてから）
    for sp in made:
        if not sp.add_rot:
            continue
        pb = arm.pose.bones.get(sp.bl_name)
        tgt = bl_of.get(sp.add_rot[0])
        if pb is None or tgt is None:
            continue
        mb = pb.mmd_bone
        mb.has_additional_rotation = True
        mb.additional_transform_bone = tgt
        mb.additional_transform_influence = float(sp.add_rot[1])
        mb.is_additional_transform_dirty = True

    _apply_frames(root, arm, made, bl_of)
    _apply_bone_order(root, arm, made, bl_of)

    if FnBone is not None:
        try:
            FnBone.apply_additional_transformation(arm)
        except Exception:
            pass
    try:
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    arm.hide_viewport, _h = was_hidden
    if _h:
        arm.hide_set(True)
    context.view_layer.objects.active = prev_active
    if prev_active is not None and prev_mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode=prev_mode)
        except Exception:
            pass
    return len(made)


# ---------------------------------------------------------------------------
# 表示枠
# ---------------------------------------------------------------------------
def _name_variants(name):
    """腕.L / 腕_L / 左腕 のような同じボーンの書き方の揺れ。"""
    out = {name}
    for a, b in ((".L", "_L"), (".R", "_R"), ("_L", ".L"), ("_R", ".R")):
        if name.endswith(a):
            out.add(name[:-len(a)] + b)
    for side, jp in _SIDE_JP.items():
        if name.startswith(jp):
            out.add("%s_%s" % (name[1:], side))
            out.add("%s.%s" % (name[1:], side))
        for suf in ("_" + side, "." + side):
            if name.endswith(suf):
                out.add(jp + name[:-len(suf)])
    return out


def _repair_frame_names(frames, arm):
    """表示枠の項目名が今のボーン名と違う（腕.L と 腕_L など、改名後に枠が古いまま）
    ものを、同じボーンの別表記が実在すればその名前に直す。直した数を返す。"""
    bones = arm.pose.bones
    n = 0
    for f in frames:
        for d in f.data:
            if d.type != "BONE" or d.name in bones:
                continue
            for v in _name_variants(d.name):
                if v in bones:
                    d.name = v
                    n += 1
                    break
    return n


def _find_frame_of(frames, bone_bl):
    cands = _name_variants(bone_bl)
    for fi, f in enumerate(frames):
        for di, d in enumerate(f.data):
            if d.type == "BONE" and d.name in cands:
                return fi, di
    return None, None


def _frame_insert(frame, bone_bl, at=None):
    for d in frame.data:
        if d.type == "BONE" and d.name == bone_bl:
            return
    d = frame.data.add()
    d.type = "BONE"
    d.name = bone_bl
    if at is not None and 0 <= at < len(frame.data) - 1:
        frame.data.move(len(frame.data) - 1, at)


def _get_or_make_frame(frames, name):
    for f in frames:
        if f.name == name:
            return f
    f = frames.add()
    f.name = name
    f.name_e = {"センター": "center", "Root": "Root"}.get(name, "")
    # 特殊枠（Root・表情）の直後へ
    n_special = sum(1 for x in frames if x.is_special)
    frames.move(len(frames) - 1, min(n_special, len(frames) - 1))
    for f2 in frames:
        if f2.name == name:
            return f2
    return f


def _apply_frames(root, arm, made, bl_of):
    s = bpy.context.scene.mmd_pbe
    if not s.ssb_auto_frame:
        return
    mr = root.mmd_root
    frames = mr.display_item_frames
    if len(frames) == 0:
        return
    _repair_frame_names(frames, arm)
    root_frame = next((f for f in frames if f.is_special and f.name not in ("表情", "Facial")), frames[0])
    for sp in made:
        bl = sp.bl_name
        if sp.frame == "Root":
            # センターがRoot枠にいれば「センター」枠へ移す（PMXE準標準と同じ並び）
            if sp.name_j == "全ての親":
                c_bl = bl_of.get("センター")
                fi, di = _find_frame_of(frames, c_bl) if c_bl else (None, None)
                if fi is not None and frames[fi] == root_frame:
                    root_frame.data.remove(di)
                    cf = _get_or_make_frame(frames, "センター")
                    _frame_insert(cf, c_bl, at=0)
            _frame_insert(root_frame, bl, at=0)
            continue
        if not sp.visible and not sp.control and sp.frame is None and sp.frame_before is None \
                and sp.frame_after is None:
            continue            # 非表示の補助ボーンは枠に入れない
        ref = sp.frame_before or sp.frame_after
        ref_bl = bl_of.get(ref) if ref else None
        fi, di = _find_frame_of(frames, ref_bl) if ref_bl else (None, None)
        if fi is None and sp.frame:
            f = _get_or_make_frame(frames, sp.frame)
            _frame_insert(f, bl)
            continue
        if fi is None:
            continue
        f = frames[fi]
        _frame_insert(f, bl, at=(di if sp.frame_before else di + 1))
    # 表示枠へ入れたボーンは、同じ名前のボーングループ（ボーンコレクション）にも入れる
    for sp in made:
        fi, _di = _find_frame_of(frames, sp.bl_name)
        if fi is not None:
            _frame_bones_to_group(arm, frames[fi].name, [sp.bl_name])
    # Root枠は 操作中心 → 全ての親 の順
    cc = next((sp.bl_name for sp in made if sp.name_j == "操作中心"), None)
    if cc is not None:
        for i, d in enumerate(root_frame.data):
            if d.type == "BONE" and d.name == cc and i != 0:
                root_frame.data.move(i, 0)
                break


# ---------------------------------------------------------------------------
# ボーン順（bone_id）
# ---------------------------------------------------------------------------
def _apply_bone_order(root, arm, made, bl_of):
    """bone_id を並べ直す。新規ボーンは id_before / id_after の位置、指定が無ければ末尾。

    bone_id は付与親・表示先・ボーンモーフの参照にも使われているので、
    先に名前で控えてから振り直し、名前で書き戻す。"""
    pbs = [pb for pb in arm.pose.bones if not getattr(pb, "is_mmd_shadow_bone", False)]
    new_names = {sp.bl_name for sp in made}
    old = sorted([pb for pb in pbs if pb.name not in new_names],
                 key=lambda b: (b.mmd_bone.bone_id if b.mmd_bone.bone_id >= 0 else 10 ** 9, b.name))
    order = [pb.name for pb in old]
    tail = []
    for sp in made:
        ref = None
        if sp.id_before == "__FIRST__":
            order.insert(0, sp.bl_name)
            continue
        if sp.id_before:
            ref = bl_of.get(sp.id_before)
            if ref in order:
                order.insert(order.index(ref), sp.bl_name)
                continue
        if sp.id_after:
            ref = bl_of.get(sp.id_after)
            if ref in order:
                order.insert(order.index(ref) + 1, sp.bl_name)
                continue
        tail.append(sp.bl_name)
    order.extend(tail)
    # 参照を名前で控える
    refs = {}
    for pb in pbs:
        mb = pb.mmd_bone
        refs[pb.name] = (mb.additional_transform_bone, mb.display_connection_bone)
    morph_refs = []
    try:
        for m in root.mmd_root.bone_morphs:
            for d in m.data:
                morph_refs.append((d, d.bone))
    except Exception:
        pass
    for i, nm in enumerate(order):
        arm.pose.bones[nm].mmd_bone.bone_id = i
    for nm, (at, dc) in refs.items():
        mb = arm.pose.bones[nm].mmd_bone
        try:
            if mb.additional_transform_bone != at:
                mb.additional_transform_bone = at
        except Exception:
            pass
        try:
            if mb.display_connection_bone != dc:
                mb.display_connection_bone = dc
        except Exception:
            pass
    for d, bn in morph_refs:
        try:
            if d.bone != bn:
                d.bone = bn
        except Exception:
            pass


# ---------------------------------------------------------------------------
# ウェイト置換
# ---------------------------------------------------------------------------
def _vg_weights(obj, vg_name):
    """頂点グループの {頂点番号: ウェイト}（グループが無ければ空）。"""
    vg = obj.vertex_groups.get(vg_name)
    if vg is None:
        return {}
    gi = vg.index
    out = {}
    for v in obj.data.vertices:
        for g in v.groups:
            if g.group == gi and g.weight > 0.0:
                out[v.index] = g.weight
                break
    return out


def _vg_get(obj, name):
    vg = obj.vertex_groups.get(name)
    if vg is None:
        vg = obj.vertex_groups.new(name=name)
    return vg


def _move_weights(obj, src_name, dst_name, split=None):
    """src の重みを dst へ移す。split(頂点座標ワールド, 重み) が (dst用, src残り) を返せば分割。
    split が None なら全部移す。移した頂点数を返す。"""
    w = _vg_weights(obj, src_name)
    if not w:
        return 0
    src = obj.vertex_groups[src_name]
    dst = _vg_get(obj, dst_name)
    mw = obj.matrix_world
    me = obj.data
    n = 0
    for vi, wt in w.items():
        if split is None:
            dst.add([vi], wt, "ADD")
            src.remove([vi])
            n += 1
            continue
        d_w, s_w = split(mw @ me.vertices[vi].co, wt)
        if d_w <= 1e-6:
            continue
        dst.add([vi], d_w, "ADD")
        if s_w <= 1e-6:
            src.remove([vi])
        else:
            src.add([vi], s_w, "REPLACE")
        n += 1
    return n


def _distribute_weights(obj, src_name, nodes, p0, p1):
    """src の重みを、p0→p1 上の位置 t に応じて nodes [(名前, t)] へ線形に配る（捩り用）。"""
    w = _vg_weights(obj, src_name)
    if not w:
        return 0
    axis = p1 - p0
    L2 = max(1e-9, axis.length_squared)
    groups = {nm: _vg_get(obj, nm) for nm, _t in nodes}
    src = obj.vertex_groups[src_name]
    mw = obj.matrix_world
    me = obj.data
    ts = [t for _nm, t in nodes]
    n = 0
    for vi, wt in w.items():
        p = mw @ me.vertices[vi].co
        t = (p - p0).dot(axis) / L2
        t = max(ts[0], min(ts[-1], t))
        k = 0
        while k < len(ts) - 2 and t > ts[k + 1]:
            k += 1
        f = (t - ts[k]) / max(1e-9, ts[k + 1] - ts[k])
        parts = [(nodes[k][0], wt * (1.0 - f)), (nodes[k + 1][0], wt * f)]
        src.remove([vi])
        for nm, pw in parts:
            if pw > 1e-6:
                groups[nm].add([vi], pw, "ADD")
        n += 1
    return n


def _replace_weights(context, root, arm, names, s, report):
    """捩り・足D・上半身2・親指０ のウェイト置換。置換した頂点数の合計を返す。"""
    meshes = _model_meshes(root)
    if not meshes:
        return 0
    total = 0
    P = lambda nj: _pos(names.pb(nj), arm)
    E = lambda nj: names.pb(nj) is not None
    BL = lambda nj: names.pb(nj).name
    prev_mode = context.object.mode if context.object else "OBJECT"
    if prev_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    for jp in ("左", "右"):
        # 足D系
        if E(jp + "足D") and E(jp + "足"):
            for src, dst in ((jp + "足", jp + "足D"), (jp + "ひざ", jp + "ひざD"),
                             (jp + "足首", jp + "足首D")):
                if not (E(src) and E(dst)):
                    continue
                for o in meshes:
                    total += _move_weights(o, BL(src), BL(dst))
            # つま先側を 足先EX へ（足首→つま先 の 2/3 より先。±10% はなだらかに）
            if E(jp + "足先EX") and E(jp + "足首D"):
                a = P(jp + "足首")
                toe = names.pb(jp + "つま先ＩＫ") or names.pb(jp + "つま先IK") or names.pb(jp + "つま先")
                tp = _pos(toe, arm) if toe is not None else (arm.matrix_world @ names.pb(jp + "足首").tail)
                axis = tp - a
                L2 = max(1e-9, axis.length_squared)

                def split_toe(p, w, a=a, axis=axis, L2=L2):
                    t = (p - a).dot(axis) / L2
                    f = max(0.0, min(1.0, (t - (2.0 / 3.0 - 0.1)) / 0.2))
                    return w * f, w * (1.0 - f)
                for o in meshes:
                    total += _move_weights(o, BL(jp + "足首D"), BL(jp + "足先EX"), split_toe)
        # 腕捩
        if E(jp + "腕捩") and E(jp + "腕") and E(jp + "ひじ"):
            nodes = [(BL(jp + "腕"), 0.0)]
            for i, t in ((1, 0.25), (2, 0.5), (3, 0.75)):
                if E("%s腕捩%d" % (jp, i)):
                    nodes.append((BL("%s腕捩%d" % (jp, i)), t))
            nodes.append((BL(jp + "腕捩"), 1.0))
            for o in meshes:
                total += _distribute_weights(o, BL(jp + "腕"), nodes, P(jp + "腕"), P(jp + "ひじ"))
        # 手捩
        if E(jp + "手捩") and E(jp + "ひじ") and E(jp + "手首"):
            nodes = [(BL(jp + "ひじ"), 0.0)]
            for i, t in ((1, 0.25), (2, 0.5), (3, 0.75)):
                if E("%s手捩%d" % (jp, i)):
                    nodes.append((BL("%s手捩%d" % (jp, i)), t))
            nodes.append((BL(jp + "手捩"), 1.0))
            for o in meshes:
                total += _distribute_weights(o, BL(jp + "ひじ"), nodes, P(jp + "ひじ"), P(jp + "手首"))
        # 親指０（手首のウェイトのうち親指の付け根側）
        t1 = names.pb(jp + "親指１") or names.pb(jp + "親指1")
        mid = names.pb(jp + "中指１") or names.pb(jp + "中指1")
        if E(jp + "親指０") and E(jp + "手首") and t1 is not None:
            w0 = P(jp + "手首")
            p1 = _pos(t1, arm)
            pm = _pos(mid, arm) if mid is not None else (arm.matrix_world @ names.pb(jp + "手首").tail)
            ta = p1 - w0
            ma = pm - w0

            def split_thumb(p, w, w0=w0, ta=ta, ma=ma):
                t = (p - w0).dot(ta) / max(1e-9, ta.length_squared)
                d_t = ((p - w0) - ta * t).length
                tm = (p - w0).dot(ma) / max(1e-9, ma.length_squared)
                d_m = ((p - w0) - ma * max(0.0, tm)).length
                if d_t >= d_m or t < 0.35 or t > 1.3:
                    return 0.0, w
                f = max(0.0, min(1.0, (t - 0.35) / 0.3))
                return w * f, w * (1.0 - f)
            for o in meshes:
                total += _move_weights(o, BL(jp + "手首"), BL(jp + "親指０"), split_thumb)
    # 上半身2（高さで分ける。上半身2 の高さ±h でなだらかに、h = 首までの 1/4）
    if E("上半身2") and E("上半身") and E("首"):
        z2 = P("上半身2").z
        h = max(1e-4, (P("首").z - P("上半身").z) * 0.25)

        def split_upper(p, w, z2=z2, h=h):
            f = max(0.0, min(1.0, (p.z - (z2 - h)) / (2.0 * h)))
            return w * f, w * (1.0 - f)
        for o in meshes:
            total += _move_weights(o, BL("上半身"), BL("上半身2"), split_upper)
    for o in meshes:
        try:
            o.data.update()
        except Exception:
            pass
    return total


# ---------------------------------------------------------------------------
# 捩りボーンの軸を直す
# ---------------------------------------------------------------------------
# 腕捩・手捩（捻の字、捩れ、腕捩1 などの番号付きも）。Blender名の 手捩_R / 手捩.L も受ける
_TWIST_J = re.compile(r"^(左|右)(腕|手)(捩|捻)れ?(\d*)$")
_TWIST_BL = re.compile(r"^(腕|手)(捩|捻)れ?(\d*)[._]([LRlr])$")
# 腕捩 は 腕→ひじ、手捩 は ひじ→手首 の向きが正しい軸（PMXE の準標準ボーンと同じ）
_TWIST_SPAN = {"腕": ("腕", "ひじ"), "手": ("ひじ", "手首")}


def _twist_kind(pb):
    """捩りボーンなら (左/右, 腕/手)、違えば None。"""
    nj = pb.mmd_bone.name_j or ""
    m = _TWIST_J.match(nj)
    if m:
        return m.group(1), m.group(2)
    m = _TWIST_BL.match(pb.name)
    if m:
        return _SIDE_JP[m.group(4).upper()], m.group(1)
    return None


def _line_angle(a, b):
    """2 本の向きがなす角（度）。向きの正負は問わない（軸として比べる）。"""
    if a.length < 1e-9 or b.length < 1e-9:
        return 180.0
    c = abs(a.normalized().dot(b.normalized()))
    return math.degrees(math.acos(min(1.0, c)))


def _twist_axis_survey(arm):
    """軸制限のある捩りボーンを調べる。

    戻り値は 1 本ずつの dict: name（Blender名）, name_j, axis（正しい向き。アーマチュア座標）,
    error（いまの軸とのずれ・度）, skip（直せない理由 or None）"""
    names = _Names(arm)
    out = []
    for pb in arm.pose.bones:
        if getattr(pb, "is_mmd_shadow_bone", False):
            continue
        kind = _twist_kind(pb)
        if kind is None:
            continue
        side, part = kind
        item = {"name": pb.name, "name_j": pb.mmd_bone.name_j or pb.name, "axis": None,
                "error": 0.0, "skip": None}
        out.append(item)
        if not pb.mmd_bone.enabled_fixed_axis:
            item["skip"] = "軸制限なし"
            continue
        a_j, b_j = (side + n for n in _TWIST_SPAN[part])
        a, b = names.pb(a_j), names.pb(b_j)
        if a is None or b is None:
            item["skip"] = "%s がありません" % "・".join(n for n, p in ((a_j, a), (b_j, b)) if p is None)
            continue
        axis = b.bone.head_local - a.bone.head_local
        if axis.length < 1e-6:
            item["skip"] = "%s と %s が同じ位置" % (a_j, b_j)
            continue
        cur = Vector(pb.mmd_bone.fixed_axis).xzy        # PMX 表記 → アーマチュア座標
        item["axis"] = axis.normalized()
        item["error"] = _line_angle(cur, axis)
    return out


def _fixed_axis_applied(pb):
    """mmd_tools の「軸制限を適用」で、ボーンの向きとロックが軸に合わせてあるか。"""
    return all(pb.lock_location) and list(pb.lock_rotation).count(True) == 2


def _realign_to_axis(eb, direction):
    """編集ボーンの Y を軸へ向け直す（mmd_tools の apply_bone_fixed_axis と同じ決め方）。
    回してよい軸の番号（0=X, 1=Y, 2=Z）を返す。"""
    axes = [eb.x_axis.copy(), eb.y_axis.copy(), eb.z_axis.copy()]
    idx, val = max(((i, direction.dot(v)) for i, v in enumerate(axes)), key=lambda x: abs(x[1]))
    i1, i2 = (idx + 1) % 3, (idx + 2) % 3
    axes[idx] = -direction if val < 0 else direction
    axes[i2] = axes[idx].cross(axes[i1])
    axes[i1] = axes[i2].cross(axes[idx])
    tail = eb.head + axes[1].normalized() * eb.length
    if (tail - eb.tail).length > 1e-6:
        for c in eb.children:
            if c.use_connect:               # 接続のままだと子の頭が新しい tail へ動く
                c.use_connect = False
        eb.tail = tail
    eb.align_roll(axes[2])
    return idx


def _fix_twist_axes(context, arm, tolerance):
    """ずれが tolerance（度）より大きい捩りボーンの軸を直す。調べた結果（直したかの印つき）を返す。"""
    survey = _twist_axis_survey(arm)
    todo = [it for it in survey if it["skip"] is None and it["error"] > tolerance]
    for it in survey:
        it["fixed"] = False
    if not todo:
        return survey
    realign = []
    for it in todo:
        pb = arm.pose.bones[it["name"]]
        if _fixed_axis_applied(pb):
            realign.append(it)
        pb.mmd_bone.fixed_axis = _to_pmx_axis(it["axis"])
        it["fixed"] = True
    if realign:
        prev_active = context.view_layer.objects.active
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        was_hidden = arm.hide_viewport, arm.hide_get()
        arm.hide_viewport = False
        arm.hide_set(False)
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        free = {}
        for it in realign:
            eb = arm.data.edit_bones.get(it["name"])
            if eb is not None:
                free[it["name"]] = _realign_to_axis(eb, it["axis"])
        bpy.ops.object.mode_set(mode="OBJECT")
        for name, idx in free.items():
            pb = arm.pose.bones[name]
            pb.lock_location = (True, True, True)
            pb.lock_ik_x, pb.lock_ik_y, pb.lock_ik_z = pb.lock_rotation = tuple(i != idx for i in range(3))
        arm.hide_viewport = was_hidden[0]
        arm.hide_set(was_hidden[1])
        context.view_layer.objects.active = prev_active
    return survey


# ---------------------------------------------------------------------------
# オペレータ
# ---------------------------------------------------------------------------
_SSB_FLAGS = ("ssb_root", "ssb_arm_twist", "ssb_wrist_twist", "ssb_upper2", "ssb_groove",
              "ssb_waist", "ssb_leg_ik_parent", "ssb_control_center", "ssb_toe_ex",
              "ssb_dummy", "ssb_shoulder_cancel", "ssb_thumb0")


class MMDPBE_OT_std_bones_add(Operator):
    bl_idname = "mmd_pbe.std_bones_add"
    bl_label = "標準ボーンを追加"
    bl_description = ("MMD の標準ボーン（全ての親・センター・上半身・腕・指・足・足ＩＫ など 91 本、表示枠つき）だけの"
                      "モデルをシーンに追加する。ここから準標準ボーンを足したり、メッシュを付けたりできる")
    bl_options = {"REGISTER", "UNDO"}

    scale: bpy.props.FloatProperty(
        name="拡大率", default=0.08, min=0.0001, soft_min=0.01, soft_max=1.0, precision=4,
        description="読み込むときの拡大率。mmd_tools でモデルを読み込むときと同じ値にする（既定 0.08）")

    def execute(self, context):
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "standard_bones.pmx")
        if not os.path.isfile(path):
            self.report({"ERROR"}, "標準ボーンのファイルが見つかりません（アドオンを入れ直してください）")
            return {"CANCELLED"}
        if not hasattr(bpy.ops.mmd_tools, "import_model"):
            self.report({"ERROR"}, "mmd_tools が見つかりません（有効にしてください）")
            return {"CANCELLED"}
        try:
            if context.object is not None and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        before = set(bpy.data.objects)
        try:
            bpy.ops.mmd_tools.import_model(filepath=path, scale=self.scale, types={"ARMATURE", "DISPLAY"})
        except Exception as e:
            self.report({"ERROR"}, "標準ボーンを読み込めませんでした: %s" % e)
            return {"CANCELLED"}
        new = [o for o in bpy.data.objects if o not in before]
        root = next((o for o in new if getattr(o, "mmd_type", "") == "ROOT"), None)
        arm = next((o for o in new if o.type == "ARMATURE"), None)
        if root is None or arm is None:
            self.report({"ERROR"}, "標準ボーンを読み込めませんでした")
            return {"CANCELLED"}
        # ファイル名から付く名前を、分かる名前にする
        try:
            root.name = "標準ボーン"
            root.mmd_root.name = "標準ボーン"
            arm.name = "標準ボーン_arm"
            arm.data.name = "標準ボーン_arm"
        except Exception:
            pass
        # 続けて準標準ボーンを作れるよう、追加したアーマチュアを選んでおく
        try:
            for o in context.selected_objects:
                o.select_set(False)
            arm.select_set(True)
            context.view_layer.objects.active = arm
        except Exception:
            pass
        try:
            _rebuild_pmxe_bones(context)
            _tag_redraw_view3d()
        except Exception:
            pass
        self.report({"INFO"}, "標準ボーン %d 本を追加しました（%s）"
                    % (sum(1 for b in arm.data.bones if not b.name.startswith(("_dummy_", "_shadow_"))), root.name))
        return {"FINISHED"}


class MMDPBE_OT_ssb_select_all(Operator):
    bl_idname = "mmd_pbe.ssb_select_all"
    bl_label = "全選択"
    bl_description = "準標準ボーンのチェックを全部オン（全部オンなら全部オフ）にする"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        val = not all(getattr(s, k) for k in _SSB_FLAGS)
        for k in _SSB_FLAGS:
            setattr(s, k, val)
        return {"FINISHED"}


class MMDPBE_OT_ssb_create(Operator):
    bl_idname = "mmd_pbe.ssb_create"
    bl_label = "準標準ボーンを作成"
    bl_description = ("チェックした準標準ボーンを作る（既にあるものは飛ばす）。"
                      "位置・親子・付与・軸制限・表示先・表示枠・ボーン順をまとめて設定し、"
                      "「ウェイトを置換」がオンなら捩り・足D・上半身2・親指０のウェイトも移す")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            self.report({"ERROR"}, "MMDモデル（アーマチュア）が見つかりません")
            return {"CANCELLED"}
        msgs = {"miss": [], "skip": []}

        def report(kind, text):
            msgs.setdefault(kind, []).append(text)

        names = _Names(arm)
        specs = _build_specs(s, arm, names, report)
        n = _create_bones(context, root, arm, names, specs)
        names.refresh()
        nw = 0
        if s.ssb_replace_weights and n:
            nw = _replace_weights(context, root, arm, names, s, report)
        try:
            _rebuild_pmxe_bones(context)
        except Exception:
            pass
        try:
            arm.data.update_tag()
            _tag_redraw_view3d()
        except Exception:
            pass
        msg = "準標準ボーン %d 本を作成" % n
        if nw:
            msg += " / ウェイト置換 %d 頂点" % nw
        if msgs["skip"]:
            msg += " / 既存 %d 件" % len(msgs["skip"])
        if msgs["miss"]:
            msg += " / 不足: " + "、".join(msgs["miss"][:4])
        self.report({"INFO"} if n or nw else {"WARNING"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_ssb_replace_weights(Operator):
    bl_idname = "mmd_pbe.ssb_replace_weights"
    bl_label = "ウェイト置換だけ実行"
    bl_description = ("既にある準標準ボーンへウェイトを移す。"
                      "足→足D・ひざ→ひざD・足首→足首D（つま先側は足先EX）、"
                      "腕→腕捩1〜3・腕捩、ひじ→手捩1〜3・手捩、上半身→上半身2、手首→親指０")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            self.report({"ERROR"}, "MMDモデル（アーマチュア）が見つかりません")
            return {"CANCELLED"}
        names = _Names(arm)
        nw = _replace_weights(context, root, arm, names, s, lambda k, t: None)
        self.report({"INFO"}, "ウェイト置換 %d 頂点" % nw)
        return {"FINISHED"}


class MMDPBE_OT_twist_axis_fix(Operator):
    bl_idname = "mmd_pbe.twist_axis_fix"
    bl_label = "捩りボーンの軸を直す"
    bl_description = ("腕捩・手捩（番号付きも）の軸制限の向きを、腕→ひじ・ひじ→手首の向きに直す。"
                      "ずれが「許す角度」より大きいものだけ。位置・親子・ウェイトは変えない。"
                      "Blender 側に軸制限を適用したモデルは、ボーンの向きとロックも合わせる")
    bl_options = {"REGISTER", "UNDO"}

    tolerance: bpy.props.FloatProperty(
        name="許す角度", description="いまの軸と正しい向きのずれがこれ以下なら直さない（度）",
        default=5.0, min=0.0, max=45.0, precision=2)

    def execute(self, context):
        root = _pmxe_root(context)
        arm = _model_armature(root) if root is not None else None
        if arm is None:
            self.report({"ERROR"}, "MMDモデル（アーマチュア）が見つかりません")
            return {"CANCELLED"}
        survey = _fix_twist_axes(context, arm, self.tolerance)
        if not survey:
            self.report({"WARNING"}, "捩りボーン（腕捩・手捩）が見つかりません")
            return {"CANCELLED"}
        fixed = [it for it in survey if it["fixed"]]
        # 腕捩1〜3 などの付与だけのボーンは軸制限が無いのが普通なので、知らせるのは直せなかったものだけ
        skipped = [it for it in survey if it["skip"] and it["skip"] != "軸制限なし"]
        checked = [it for it in survey if not it["skip"]]
        for it in survey:     # 1 本ずつの結果はコンソールへ
            state = ("直した" if it["fixed"] else ("飛ばした: " + it["skip"]) if it["skip"] else "そのまま")
            print("[捩り軸] %-10s ずれ %6.2f°  %s" % (it["name_j"], it["error"], state))
        if fixed:
            msg = "軸を直した: " + "、".join("%s（%.1f°）" % (it["name_j"], it["error"]) for it in fixed)
        else:
            msg = "直すものはありません（軸制限のある %d 本とも %.1f° 以内）" % (len(checked), self.tolerance)
        if skipped:
            msg += " / 飛ばした %d 本: " % len(skipped) + "、".join(
                "%s（%s）" % (it["name_j"], it["skip"]) for it in skipped[:4])
        try:
            _rebuild_pmxe_bones(context)
        except Exception:
            pass
        _tag_redraw_view3d()
        self.report({"INFO"}, msg)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_std_bones_add,
    MMDPBE_OT_ssb_select_all,
    MMDPBE_OT_ssb_create,
    MMDPBE_OT_ssb_replace_weights,
    MMDPBE_OT_twist_axis_fix,
)
