# SPDX-License-Identifier: GPL-3.0-or-later
# 体の基礎剛体を、物理の布の下にある服の表面まで太らせる（4.275.0）
#
# ユーザー指示 2026-11-27「機能にして」
#   モデル D の背中で、体の基礎剛体の表面がシャツ（物理の無いメッシュ）より最大 0.3 内側にあった。
#   上着の剛体は厚みの半分が 0.05〜0.07 しかないので、基礎剛体に触れるまで沈むと、上着がシャツの中に入って白く見えた。
#   剛体どうしのすき間を無くしても直らなかった（ユーザー談）のは、沈む先の基礎剛体そのものがシャツの内側にあるため。
#   写しで、背中の下の基礎剛体をシャツまで太らせ、貫通回避で上着を外へ出すと、2318〜2338 フレームのはみ出しがほぼ消えた。
#
# やること
#   1. 物理の布（物理ボーンのウェイト 0.5 以上の頂点）のすぐ内側にある、物理の無いメッシュの頂点を集める（＝布の下の服や肌）
#   2. その頂点を、いちばん近い体の基礎剛体（このアドオンで作った球・カプセル）に受け持たせる
#   3. 基礎剛体の外にはみ出している分だけ、基礎剛体を太らせる。頂点が片側に寄っていれば、太らせた半分だけその側へずらす
#      （反対側の面は元の位置のまま）
#   4. 左右の対は、大きいほうに合わせて同じ大きさ・鏡の位置にする
#   5. 続けて貫通回避（物理を外へ出す）を押し、太らせた基礎剛体に重なった布の剛体を外へ出す。体の基礎剛体は細らせない
# このアドオンで作っていない剛体は変えない
import math
import bpy
from bpy.props import BoolProperty
from bpy.types import Operator
from mathutils import Vector


def _sdist_dir(p, o):
    """点 p から剛体 o（球・カプセル）の表面までの符号つき距離（外が正）と、芯から p へ向かう向き（ワールド）。"""
    M = o.matrix_world
    L = M.inverted() @ p
    r = o.mmd_rigid.size[0]
    if o.mmd_rigid.shape == "CAPSULE":
        h = o.mmd_rigid.size[1] * 0.5
        z = max(-h, min(h, L.z))
        v = Vector((L.x, L.y, L.z - z))
    else:
        v = Vector(L)
    d = v.length
    if d < 1e-9:
        return -r, Vector((0.0, 0.0, 0.0))
    w = (M.to_3x3() @ v).normalized()
    return d - r, w


def _mesh_points(context, meshes, pnames):
    """モデルのメッシュの頂点（ワールド）と、頂点ごとの物理ボーンのウェイトの合計。numpy の (P, w)。"""
    import numpy as np
    dg = context.evaluated_depsgraph_get()
    Ps, ws = [], []
    for mo in meshes:
        me = mo.data
        idx = {g.index for g in mo.vertex_groups if g.name in pnames}
        try:
            em = mo.evaluated_get(dg).data
        except Exception:
            em = me
        if len(em.vertices) != len(me.vertices):
            em = me                     # 頂点の数が違う（ミラーなど）ときは元の形で
        n = len(me.vertices)
        if n == 0:
            continue
        P = np.empty(n * 3)
        em.vertices.foreach_get("co", P)
        P = P.reshape(-1, 3)
        W = np.array(mo.matrix_world)
        Ps.append(P @ W[:3, :3].T + W[:3, 3])
        w = np.zeros(n)
        if idx:
            for v in me.vertices:
                t = 0.0
                for g in v.groups:
                    if g.group in idx:
                        t += g.weight
                w[v.index] = t
        ws.append(w)
    if not Ps:
        return None, None
    return np.concatenate(Ps), np.concatenate(ws)


def _ap_body_fit(context, root, cover=0.12, cap=0.5, gap=0.0005, include_foreign=True):
    """体の基礎剛体を、物理の布の下にある服の表面まで太らせる。変えた剛体の {名前: (元の半径, 新しい半径, 太らせた量)}。
    cover: 布の頂点からこの距離（身長比）より近い、物理の無い頂点だけを見る
    cap:   太らせるのは、元の半径のこの割合まで
    gap:   服の表面から残すすき間（身長比）"""
    import numpy as np
    from mathutils.kdtree import KDTree
    from .autophys import _iter_descendants, _mmd_type, _ap_tag_of, _ap_world_delta_to_loc
    from .utils import _model_armature, _model_meshes
    arm = _model_armature(root)
    if arm is None:
        return {}
    rig = [o for o in _iter_descendants(root) if _mmd_type(o) == "RIGID_BODY"]
    body = [o for o in rig if o.mmd_rigid.type == "0" and _ap_tag_of(o) == "BODY"
            and o.mmd_rigid.shape in ("SPHERE", "CAPSULE")]
    if include_foreign:
        # 印の無いボーン追従の剛体でも、体の基礎剛体と同じボーン（上半身・下半身など）に付いていれば仲間とみなす。
        # モデル D の 000〜003_右上半身は手で置いた剛体で印が無く、ここを太らせないと背中の右側が残った
        bbones = {o.mmd_rigid.bone for o in body}
        body += [o for o in rig if o.mmd_rigid.type == "0" and not _ap_tag_of(o) and o.mmd_rigid.bone in bbones
                 and o.mmd_rigid.shape in ("SPHERE", "CAPSULE")]
    pnames = {o.mmd_rigid.bone for o in rig if o.mmd_rigid.type != "0" and o.mmd_rigid.bone}
    if not body or not pnames:
        return {}
    hz = [(arm.matrix_world @ pb.head).z for pb in arm.pose.bones]
    height = (max(hz) - min(hz)) if hz else 20.0
    context.view_layer.update()
    P, w = _mesh_points(context, _model_meshes(root), pnames)
    if P is None:
        return {}
    cloth = P[w >= 0.5]
    under = P[w < 0.1]
    if len(cloth) == 0 or len(under) == 0:
        return {}
    kd = KDTree(len(cloth))
    for i, p in enumerate(cloth):
        kd.insert(p, i)
    kd.balance()
    lim = cover * height
    near = np.array([p for p in under if kd.find(p)[2] <= lim])
    if len(near) == 0:
        return {}
    # 物理の剛体の中にある点も外さない（背骨のあたりのシャツは上着の剛体の中にあり、外すと背中が太らなかった）。
    # 太らせて当たる布の剛体は、あとで貫通回避が外へ出し、出しきれない分だけ太らせる量を減らす
    near = [Vector(p) for p in near]
    # 受け持ち: いちばん近い基礎剛体。外にはみ出している点だけ
    outs = {}
    for p in near:
        best = None
        for b in body:
            d, v = _sdist_dir(p, b)
            if best is None or d < best[0]:
                best = (d, v, b)
        d, v, b = best
        if d <= 0.0 or d > b.mmd_rigid.size[0] * cap:
            continue            # 中にある点と、遠すぎる点（別の部位の服）は見ない
        outs.setdefault(b.name, []).append((d, v))
    plan = {}
    for n, pts in outs.items():
        # 太らせるのは、いちばんはみ出している側だけ（その向きから 60° 以内の点）。反対側の面は動かさない。
        # 前後の点を混ぜると胸の側まで太り、ネクタイの剛体に当たって戻された（モデル D、手で背中だけ太らせた写しより悪かった）
        d0, v0 = max(pts, key=lambda t: t[0])
        side = [(d, v) for d, v in pts if v.dot(v0) > 0.5]
        ga = max(d for d, _v in side) - gap * height
        if ga <= 1e-4:
            continue
        dv = Vector((0.0, 0.0, 0.0))
        for d, v in side:
            dv += v * d
        # 反対側もはみ出していれば、両側とも届くようにする（モデル D の下半身: 前も後ろもシャツが外にあり、
        # 前だけ太らせると背中が残った）。半径を (ga+gb)/2、中心を (ga-gb)/2 だけ ga の側へ
        opp = [d for d, v in pts if v.dot(v0) < -0.5]
        gb = max(0.0, (max(opp) - gap * height) if opp else 0.0)
        plan[n] = [ga, dv, gb]
    # 左右の対: 鏡の位置にある同じ形の基礎剛体へ、大きいほうをそろえる
    tol = 0.02 * height
    for n in list(plan):
        b = bpy.data.objects[n]
        c = b.matrix_world.translation
        if abs(c.x) < tol:
            continue
        mc = Vector((-c.x, c.y, c.z))
        m = min((x for x in body if x is not b and x.mmd_rigid.shape == b.mmd_rigid.shape),
                key=lambda x: (x.matrix_world.translation - mc).length, default=None)
        if m is None or (m.matrix_world.translation - mc).length > tol \
                or abs(m.mmd_rigid.size[0] - b.mmd_rigid.size[0]) > 0.02 * b.mmd_rigid.size[0]:
            continue
        # 太らせたあとの半径を大きいほうにそろえる（元の半径が少し違う対もある。モデル B・モデル D の尻で 0.002）
        g = plan[n][0] + b.mmd_rigid.size[0]
        gb = plan[n][2]
        if m.name in plan:
            g2, v2, gb2 = plan[m.name]
            g = max(g, g2 + m.mmd_rigid.size[0])
            gb = max(gb, gb2)
            v_self = plan[n][1] + Vector((-v2.x, v2.y, v2.z))
        else:
            v_self = plan[n][1]
        plan[n] = [g - b.mmd_rigid.size[0], v_self, gb]
        plan[m.name] = [g - m.mmd_rigid.size[0], Vector((-v_self.x, v_self.y, v_self.z)), gb]
    out = {}
    for n, (ga, dv, gb) in plan.items():
        g = ga
        b = bpy.data.objects[n]
        r0 = b.mmd_rigid.size[0]
        loc0 = b.location.copy()
        sz = list(b.mmd_rigid.size)
        c = b.matrix_world.translation
        if abs(c.x) < tol:
            dv = Vector((0.0, dv.y, dv.z))          # 真ん中の剛体は左右へずらさない
        if dv.length > 1e-6:
            # ga の側の面を ga、反対側の面を gb だけ外へ: 半径 +(ga+gb)/2、中心を (ga-gb)/2 だけ ga の側へ。
            # 反対側がはみ出していなければ（gb=0）、反対側の面はそのまま
            gb = min(gb, g)
            sz[0] = r0 + (g + gb) * 0.5
            b.mmd_rigid.size = sz
            b.location = b.location + _ap_world_delta_to_loc(b, dv.normalized() * ((g - gb) * 0.5))
        else:
            sz[0] = r0 + g
            b.mmd_rigid.size = sz
        out[n] = (r0, sz[0], g, loc0)
    context.view_layer.update()
    return out


class MMDPBE_OT_ap_body_fit(Operator):
    bl_idname = "mmd_pbe.ap_body_fit"
    bl_label = "基礎剛体を服まで太らせる"
    bl_description = ("物理の布（上着など）の下にある服や肌（物理の無いメッシュ）が、体の基礎剛体より外にはみ出している所だけ、"
                      "基礎剛体をその表面まで太らせる（反対側の面は動かさない）。左右はそろえる。"
                      "布の剛体が基礎剛体まで沈んでも、下の服の中に入らなくなる。"
                      "続けて貫通回避（物理を外へ出す）で、重なった布の剛体を外へ出す")
    bl_options = {"REGISTER", "UNDO"}

    resolve: BoolProperty(name="続けて貫通回避", default=True,
                          description="太らせたあと、重なった布の剛体を外へ出す（体の基礎剛体は細らせない）")
    include_foreign: BoolProperty(name="印の無い体の剛体も", default=True,
                                  description="このアドオンで作っていない剛体でも、体の基礎剛体と同じボーン（上半身など）に付いていれば太らせる")

    def execute(self, context):
        from .utils import _pmxe_model_root
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        changed = _ap_body_fit(context, root, include_foreign=self.include_foreign)
        if not changed:
            self.report({"INFO"}, "太らせる基礎剛体はありませんでした（布の下の服は、基礎剛体の中に収まっています）")
            return {"FINISHED"}
        msg = "体の基礎剛体 %d 個を服まで太らせました（いちばん太らせたもので %.3f）" % (
            len(changed), max(v[2] for v in changed.values()))
        if self.resolve:
            s = context.scene.mmd_pbe
            keep = s.ap_pen_push_out
            s.ap_pen_push_out = True        # 体を細らせて戻さないよう、物理のほうを外へ出す
            try:
                bpy.ops.mmd_pbe.ap_resolve_penetration(scope="TAGGED")   # ネクタイなど、ほかのグループの物理も
            finally:
                s.ap_pen_push_out = keep
            # 外へ出しきれずに重なりが残った組（胸のネクタイなど）は、その基礎剛体の太らせを元に戻して、もう一度
            from .utils import _compute_overlaps
            from .autophys import _iter_descendants
            context.view_layer.update()
            mine = {o.name for o in _iter_descendants(root)}
            red = [bpy.data.objects[n] for n in _compute_overlaps(context)[0] if n in mine]
            # 重なり検出は物理側の名前しか返さないので、太らせた基礎剛体のどれと重なっているかを形で調べる
            from .utils import _world_verts, _gjk_intersect, _collides
            wv = {o.name: _world_verts(o, o.matrix_world) for o in red}
            back = []
            for n in changed:
                b = bpy.data.objects[n]

                def hit():
                    # 当たらない組（非衝突グループ）は数えない。数えると、体と当たらないネクタイのせいで背中の太らせまで戻した
                    vb = _world_verts(b, b.matrix_world)
                    return any(wv[o.name] and _collides(b, o) and _gjk_intersect(vb, wv[o.name]) for o in red)
                if not hit():
                    continue
                # 太らせた量を、重なりが無くなるいちばん大きい割合まで減らす（二分探索 8 回。全部戻すと背中の分まで失う）
                r0, r1, _g, loc0 = changed[n]
                loc1 = b.location.copy()

                def put(f):
                    sz = list(b.mmd_rigid.size); sz[0] = r0 + (r1 - r0) * f; b.mmd_rigid.size = sz
                    b.location = loc0.lerp(loc1, f)
                    context.view_layer.update()
                lo, hi = 0.0, 1.0
                for _i in range(8):
                    mid = (lo + hi) * 0.5
                    put(mid)
                    if hit():
                        hi = mid
                    else:
                        lo = mid
                put(lo)
                back.append((n, lo))
            if back:
                context.view_layer.update()
                s.ap_pen_push_out = True
                try:
                    bpy.ops.mmd_pbe.ap_resolve_penetration(scope="TAGGED")
                finally:
                    s.ap_pen_push_out = keep
                msg += "。外へ出しきれない布と重なった %d 個は、太らせる量を減らしました（%s）" % (
                    len(back), "、".join("%s を %d%%" % (n, round(f * 100)) for n, f in back[:3]))
            msg += "。続けて貫通回避をしました"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


classes = (MMDPBE_OT_ap_body_fit,)
