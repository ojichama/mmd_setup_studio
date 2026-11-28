# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_jrange module
#
# ジョイントの動く範囲（回転制限・移動制限）を3Dビューに描き、ハンドルをドラッグして調整する。
#
#   ・選択中のジョイントごとに、回転制限を軸ごとの扇形で描く（赤=X、緑=Y、青=Z。PMXE の軸）
#     扇形は「子の剛体が、その軸まわりにどこまで振れるか」を表す。中心線が今の（元の）向き
#   ・アクティブなジョイントには、扇形の両端にハンドルを出す。ドラッグするとその端の角度が変わる
#   ・「角度」と「移動」のモードで切り替える（4.278.0、ユーザー指示 2026-11-28「移動と角度でモード変更」）。
#     描く形・ハンドル・文字・パネルの欄は、いまのモードの分だけ出す
#   ・移動制限は、軸に沿った線分で描く。線の両端に十字のハンドルを出し、軸の向きにドラッグすると下限・上限が変わる
#     （4.277.0、ユーザー指示 2026-11-28「移動も調整できるようにしたい」）。
#     下限と上限が同じ（0〜0 など）でもつかめるよう、2 つのハンドルは少しだけ外側にずらして置く
#
# 軸の名前と角度は PMXE と同じ:
#   Blender のジョイントのローカル軸は、PMXE とは Y と Z が入れ替わっている（X→X、Y→Z、Z→Y）。
#   角度は、下限と上限が入れ替わって符号が反転する（PMXE の下限 ＝ −Blender の上限）。
#   移動は、軸が入れ替わるだけで符号はそのまま（mmd_tools の読み書きが .xzy だけのため）。
#   画面の軸名・色・角度の文字・パネルの数値欄は、どれも PMXE の表記で出す。
#   プログラムの中（_jr_limits など）は Blender の軸のまま扱い、出入口だけで直す。
#
# 向きの決まり:
#   ジョイントの制限値と、実際に子の剛体が回る向きの関係は autophys._AP_HOLD_SIGN と同じ
#   （ビューアで確かめた値。子が軸まわりに右ねじの向きへ θ 回ると、制限値は _AP_HOLD_SIGN×θ）。
#   逆ジョイントは剛体A・Bが入れ替わっているので、さらに符号が反転する。

import math
import time

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import GizmoGroup, Operator, Panel
from mathutils import Matrix, Vector

from .utils import _mmd_type, _model_armature, _tag_redraw_view3d
from .autophys import (_AP_HOLD_SIGN, _ap_joint_child, _ap_is_reverse, _ap_is_balancer,
                       _ap_reverse_partner, _iter_descendants)
from .utils import _find_root

_JR_AXES = "xyz"            # Blender のジョイントのローカル軸
# Blender のローカル軸 → PMXE の軸名（Y と Z が入れ替わる）
_JR_PMX_NAME = {"x": "X", "y": "Z", "z": "Y"}
# PMXE の軸（小文字）→ Blender のローカル軸
_JR_BL_AXIS = {"x": "x", "y": "z", "z": "y"}
# 色は PMXE の軸で 赤=X、緑=Y、青=Z（キーは Blender のローカル軸）
_JR_COLOR = {"x": (1.0, 0.28, 0.28), "y": (0.35, 0.55, 1.0), "z": (0.45, 0.9, 0.25)}
_JR_MAX_DRAW = 64            # 一度に描くジョイントの上限
_JR_FREE = math.radians(359.0)


# ---------------------------------------------------------------------
# 範囲を表示している間の見え方と選択
#   ・全部のジョイントを最前面に出す（表示中のモデルの、隠れているジョイントも出す）
#   ・ジョイント以外は選択できなくする
#   元の状態はオブジェクトの目印に控えておき、オフにしたときに戻す。目印はファイルにも残るので、
#   保存して開き直したり読み込み直したりしても、元へ戻せる。元から選択不可だったものには目印を付けない。
# ---------------------------------------------------------------------
_JR_KEY_SEL = "mmd_pbe_jr_sel"           # hide_select を変えた印（値は元の値）
_JR_KEY_FRONT = "mmd_pbe_jr_front"       # show_in_front を変えた印
_JR_KEY_HIDE = "mmd_pbe_jr_hide"         # 目のアイコンの非表示を外した印
_JR_KEY_HV = "mmd_pbe_jr_hv"             # hide_viewport を外した印
_JR_KEYS = (_JR_KEY_SEL, _JR_KEY_FRONT, _JR_KEY_HIDE, _JR_KEY_HV)


def _jr_model_visible(o, cache):
    """ジョイント o のモデルが表示されているか（隠しているモデルのジョイントまでは出さない）。"""
    root = _find_root(o)
    if root is None:
        return True
    if root not in cache:
        arm = _model_armature(root)
        try:
            cache[root] = arm is None or arm.visible_get()
        except Exception:
            cache[root] = True
    return cache[root]


def _jr_mode_apply(scene):
    """シーンの全オブジェクトへ、範囲表示中の状態を当てる。何度呼んでも同じ。変えた数を返す。"""
    n = 0
    cache = {}
    for o in scene.objects:
        try:
            if _mmd_type(o) == "JOINT":
                if not o.show_in_front:
                    o[_JR_KEY_FRONT] = 0
                    o.show_in_front = True
                    n += 1
                if o.hide_select:
                    o[_JR_KEY_SEL] = 1
                    o.hide_select = False
                    n += 1
                if _jr_model_visible(o, cache):
                    if o.hide_viewport:
                        o[_JR_KEY_HV] = 1
                        o.hide_viewport = False
                        n += 1
                    if o.hide_get():
                        o[_JR_KEY_HIDE] = 1
                        o.hide_set(False)
                        n += 1
            elif o.get("mmd_pbe_cage") or "mmd_pbe_cage_handle" in o:
                # ボーン作成用のケージとそのハンドルは、選択できるままにする（前に選択不可にしていたら戻す）
                if _JR_KEY_SEL in o:
                    o.hide_select = bool(o[_JR_KEY_SEL])
                    del o[_JR_KEY_SEL]
                    n += 1
            elif not o.hide_select:
                o[_JR_KEY_SEL] = 0
                o.select_set(False)
                o.hide_select = True
                n += 1
        except Exception:
            pass
    return n


def _jr_mode_restore():
    """_jr_mode_apply で変えたものを元へ戻す。戻した数を返す。"""
    n = 0
    for o in bpy.data.objects:
        try:
            if _JR_KEY_SEL in o:
                o.hide_select = bool(o[_JR_KEY_SEL])
                del o[_JR_KEY_SEL]
                n += 1
            if _JR_KEY_FRONT in o:
                o.show_in_front = bool(o[_JR_KEY_FRONT])
                del o[_JR_KEY_FRONT]
                n += 1
            if _JR_KEY_HV in o:
                o.hide_viewport = True
                del o[_JR_KEY_HV]
                n += 1
            if _JR_KEY_HIDE in o:
                del o[_JR_KEY_HIDE]
                o.select_set(False)
                o.hide_set(True)
                n += 1
        except Exception:
            pass
    return n


def _jr_show_changed(s, context):
    """「動く範囲を表示」を切り替えたとき。"""
    try:
        scene = s.id_data
        if s.jr_show:
            _jr_mode_apply(scene)
        else:
            _jr_mode_restore()
    except Exception:
        pass
    _tag_redraw_view3d()


_jr_mode_seen = {"count": -1}


def _jr_mode_timer():
    """範囲を表示している間に増えたオブジェクト（作り直した剛体など）にも、同じ状態を当てる。"""
    try:
        n = len(bpy.data.objects)
        if n != _jr_mode_seen["count"]:
            _jr_mode_seen["count"] = n
            scene = bpy.context.scene
            s = getattr(scene, "mmd_pbe", None)
            if s is not None and s.jr_show:
                _jr_mode_apply(scene)
    except Exception:
        pass
    return 1.0


# ---------------------------------------------------------------------
# 対象
# ---------------------------------------------------------------------
def _jr_is_joint(o):
    return (o is not None and _mmd_type(o) == "JOINT"
            and getattr(o, "rigid_body_constraint", None) is not None
            and not _ap_is_balancer(o))


def _jr_active(context):
    """ハンドルを出すジョイント（アクティブなオブジェクトがジョイントで、選択されているとき）。"""
    try:
        o = context.view_layer.objects.active
    except Exception:
        o = None
    if _jr_is_joint(o) and o.select_get():
        return o
    return None


def _jr_targets(context):
    """描く対象のジョイント（選択中。アクティブを先頭に）。"""
    try:
        sel = [o for o in context.selected_objects if _jr_is_joint(o)]
    except Exception:
        sel = []
    act = _jr_active(context)
    if act is not None and act in sel:
        sel.remove(act)
        sel.insert(0, act)
    return sel


# ---------------------------------------------------------------------
# 形（計算だけ。描画とは分けてあり、単体で確かめられる）
# ---------------------------------------------------------------------
def _jr_sign(j):
    """制限値 → 子の剛体が右ねじの向きに回る角度 への符号。"""
    return -_AP_HOLD_SIGN if _ap_is_reverse(j) else _AP_HOLD_SIGN


def _jr_frame(j, scale=1.0):
    """ジョイントの (原点, 軸ごとの単位ベクトル {x,y,z}, 子の向き d, 半径)。"""
    mw = j.matrix_world
    o = mw.translation.copy()
    R = mw.to_3x3().normalized()
    axes = {ax: Vector(R.col[i]).normalized() for i, ax in enumerate(_JR_AXES)}
    child = _ap_joint_child(j)
    d = None
    if child is not None:
        d = child.matrix_world.translation - o
        if d.length < 1e-4:
            d = None
    if d is None:
        # 子の剛体が無い／ジョイントと同じ位置: ローカル Z（カプセルの長軸の向き）を使う
        try:
            size = max(0.05, float(j.empty_display_size) * 4.0)
        except Exception:
            size = 0.5
        d = axes["z"] * size
    radius = max(0.02, d.length) * max(0.05, float(scale))
    return o, axes, d, radius


def _jr_ref(axes, d, ax):
    """軸 ax まわりの扇形の、角度0の向き（単位ベクトル）と半径の倍率。
    ふつうは子の向きを、その軸に垂直な面へ落としたもの。軸が子の向きとほぼ平行（ねじり軸）なら、
    子の向きは回しても動かないので、別の軸を目印にして小さめに描く。"""
    a = axes[ax]
    p = d - a * d.dot(a)
    if p.length >= 0.35 * d.length:
        return p.normalized(), 1.0
    other = axes[_JR_AXES[(_JR_AXES.index(ax) + 1) % 3]]
    p = other - a * other.dot(a)
    return p.normalized(), 0.45


def _jr_limits(j, ax, kind="ang"):
    """(下限, 上限)。kind は "ang"（回転、ラジアン）か "lin"（移動）。Blender の軸のまま。"""
    rbc = j.rigid_body_constraint
    return (float(getattr(rbc, "limit_%s_%s_lower" % (kind, ax))),
            float(getattr(rbc, "limit_%s_%s_upper" % (kind, ax))))


def _jr_point(o, axes, ref, radius, ax, sign, value):
    """制限値 value のときの、扇形の縁の点。"""
    rot = Matrix.Rotation(sign * value, 3, axes[ax])
    return o + (rot @ ref) * radius


def _jr_handle_pos(j, ax, side, scale=1.0):
    """ハンドルの位置（ワールド）。side は "lower" か "upper"。"""
    o, axes, d, radius = _jr_frame(j, scale)
    ref, k = _jr_ref(axes, d, ax)
    lo, hi = _jr_limits(j, ax)
    return _jr_point(o, axes, ref, radius * k, ax, _jr_sign(j), lo if side == "lower" else hi)


def _jr_value_from_pos(j, ax, pos, scale=1.0):
    """ワールド位置 pos を、軸 ax の制限値（ラジアン、-π〜π）に直す。決められなければ None。"""
    o, axes, d, _radius = _jr_frame(j, scale)
    ref, _k = _jr_ref(axes, d, ax)
    a = axes[ax]
    v = Vector(pos) - o
    v -= a * v.dot(a)
    if v.length < 1e-6:
        return None
    ang = math.atan2(ref.cross(v).dot(a), ref.dot(v))       # 右ねじの向きの角度
    return ang * _jr_sign(j)


def _jr_lin_pad(j, scale=1.0):
    """移動のハンドルを、下限は −側・上限は ＋側へずらす量。0〜0 でも 2 つが重ならず、つかめるように。"""
    _o, _axes, _d, radius = _jr_frame(j, scale)
    return radius * 0.2           # 0.08 では 0〜0 のとき 2 つが画面で重なった


def _jr_lin_handle_pos(j, ax, side, scale=1.0):
    """移動のハンドルの位置（ワールド）。軸に沿って、制限値の所から少し外側。side は "lower" か "upper"。"""
    o, axes, _d, _radius = _jr_frame(j, scale)
    lo, hi = _jr_limits(j, ax, "lin")
    pad = _jr_lin_pad(j, scale)
    v = (lo - pad) if side == "lower" else (hi + pad)
    return o + axes[ax] * v


def _jr_lin_value_from_pos(j, ax, side, pos, scale=1.0):
    """ワールド位置 pos を、軸 ax の移動制限の値に直す（ハンドルのずらしを差し引く）。"""
    o, axes, _d, _radius = _jr_frame(j, scale)
    t = (Vector(pos) - o).dot(axes[ax])
    pad = _jr_lin_pad(j, scale)
    return (t + pad) if side == "lower" else (t - pad)


def _jr_lin_mode(s):
    return getattr(s, "jr_kind", "ANG") == "LIN"


def _jr_handle_shown(j, ax, kind, s):
    """ハンドルを出すか。いまのモード（角度／移動）のハンドルだけ、制限なし（下限＞上限）の軸には出さない。"""
    if j is None:
        return False
    if (kind == "lin") != _jr_lin_mode(s):
        return False
    lo, hi = _jr_limits(j, ax, kind)
    return not (lo > hi + 1e-6)


def _jr_geometry(j, scale=1.0):
    """描くための形を返す。
    {"origin", "radius", "fans": [(軸, [縁の点], 下限, 上限, 状態)], "lin": [(軸, 点A, 点B)]}
    状態は "RANGE"（範囲あり）/ "LOCK"（下限＝上限）/ "FREE"（下限＞上限＝制限なし）。"""
    o, axes, d, radius = _jr_frame(j, scale)
    sign = _jr_sign(j)
    rbc = j.rigid_body_constraint
    fans, lin = [], []
    for ax in _JR_AXES:
        ref, k = _jr_ref(axes, d, ax)
        lo, hi = _jr_limits(j, ax)
        r = radius * k
        if lo > hi + 1e-6:
            state, a0, a1 = "FREE", -math.pi, math.pi
        elif abs(hi - lo) < 1e-6:
            state, a0, a1 = "LOCK", lo, hi
        else:
            state, a0, a1 = "RANGE", lo, hi
        n = max(1, int(math.ceil(abs(a1 - a0) / math.radians(6.0))))
        pts = [_jr_point(o, axes, ref, r, ax, sign, a0 + (a1 - a0) * i / n) for i in range(n + 1)]
        zero = o + ref * r
        fans.append((ax, pts, lo, hi, state, zero))
        llo = float(getattr(rbc, "limit_lin_%s_lower" % ax))
        lhi = float(getattr(rbc, "limit_lin_%s_upper" % ax))
        if abs(lhi - llo) > 1e-6 and llo <= lhi:
            lin.append((ax, o + axes[ax] * llo, o + axes[ax] * lhi))
    return {"origin": o, "radius": radius, "fans": fans, "lin": lin, "axes": axes}


# ---------------------------------------------------------------------
# 値を書き込む
# ---------------------------------------------------------------------
def _jr_snap(value, step_deg):
    if step_deg <= 0.0:
        return value
    st = math.radians(step_deg)
    return round(value / st) * st


def _jr_snap_lin(value, step):
    if step <= 0.0:
        return value
    return round(value / step) * step


def _jr_write(j, ax, lo, hi, kind="ang"):
    rbc = j.rigid_body_constraint
    setattr(rbc, "limit_%s_%s_lower" % (kind, ax), lo)
    setattr(rbc, "limit_%s_%s_upper" % (kind, ax), hi)


def _jr_pmx_limits(j, pax):
    """PMXE の表記での (下限, 上限)。pax は PMXE の軸（"x" "y" "z"）。"""
    lo, hi = _jr_limits(j, _JR_BL_AXIS[pax])
    return -hi, -lo


def _jr_panel_joint(context):
    """数値欄（PMXE の表記）が読み書きするジョイント。アクティブなオブジェクトがジョイントならそれ。
    選択されているかどうかは問わない（PMXE風エディタのジョイント欄と同じ決め方）。"""
    try:
        o = context.view_layer.objects.active
    except Exception:
        o = None
    if (o is not None and _mmd_type(o) == "JOINT"
            and getattr(o, "rigid_body_constraint", None) is not None):
        return o
    return None


def _jr_pmx_get(context, pax, side):
    """アクティブなジョイントの、PMXE の軸 pax の下限（side="lower"）か上限（"upper"）。無ければ 0。"""
    j = _jr_panel_joint(context)
    if j is None:
        return 0.0
    lo, hi = _jr_pmx_limits(j, pax)
    return lo if side == "lower" else hi


def _jr_pmx_lin_get(context, pax, side):
    """アクティブなジョイントの、PMXE の軸 pax の移動制限の下限か上限。無ければ 0。
    移動は軸が入れ替わるだけで、符号も下限・上限もそのまま。"""
    j = _jr_panel_joint(context)
    if j is None:
        return 0.0
    lo, hi = _jr_limits(j, _JR_BL_AXIS[pax], "lin")
    return lo if side == "lower" else hi


def _jr_pmx_lin_set(context, pax, side, value):
    """PMXE の表記の移動制限を、アクティブなジョイントへ入れる（数値欄から）。丸めと対称は掛けない。"""
    try:
        apply_all = bool(context.scene.mmd_pbe.live_sync)
    except Exception:
        apply_all = False
    return _jr_set_side(context, _JR_BL_AXIS[pax], side, value, snap=False, sym=False,
                        act=_jr_panel_joint(context), apply_all=apply_all, kind="lin")


def _jr_pmx_set(context, pax, side, value):
    """PMXE の表記の値を、アクティブなジョイントへ入れる（数値欄から）。丸めと対称は掛けない。
    選択中のほかのジョイントへ入れるかどうかは、数値欄の共通の設定「値変更を選択中へ即反映」に従う
    （ハンドルのほうは「選択中すべてに適用」）。"""
    try:
        apply_all = bool(context.scene.mmd_pbe.live_sync)
    except Exception:
        apply_all = False
    return _jr_set_side(context, _JR_BL_AXIS[pax], "upper" if side == "lower" else "lower", -value,
                        snap=False, sym=False, act=_jr_panel_joint(context), apply_all=apply_all)


def _jr_set_side(context, ax, side, value, s=None, snap=True, sym=None, act=None, apply_all=None, kind="ang"):
    """アクティブなジョイントの、軸 ax の片側（lower/upper）を value にする（Blender の軸と値）。
    kind は "ang"（回転）か "lin"（移動）。
    設定に応じて、反対側を対称にそろえ、選択中のほかのジョイントにも同じ範囲を入れる。
    逆ジョイント（剛体A・Bを入れ替えた写し）は、範囲を反転して入れる。変えたジョイントの数を返す。"""
    s = s or context.scene.mmd_pbe
    act = act or _jr_active(context)
    if act is None or value is None:
        return 0
    lo, hi = _jr_limits(act, ax, kind)
    if kind == "lin":
        value = _jr_snap_lin(value, float(getattr(s, "jr_lin_snap", 0.0))) if snap else value
    else:
        value = max(-math.pi, min(math.pi, _jr_snap(value, s.jr_snap) if snap else value))
    if s.jr_sym if sym is None else sym:
        m = abs(value)
        lo, hi = -m, m
    elif side == "lower":
        lo = min(value, hi)
    else:
        hi = max(value, lo)
    targets = [act]
    if s.jr_all if apply_all is None else apply_all:
        targets += [o for o in _jr_targets(context) if o is not act]
    # 元のジョイントと逆ジョイントは、いつも同じ範囲にそろえる（片方だけ変えると、狭いほうが効く）
    root = _find_root(act)
    if root is not None:
        allj = [o for o in _iter_descendants(root) if _jr_is_joint(o)]
        extra = []
        for t in targets:
            if _ap_is_reverse(t):
                rbc = t.rigid_body_constraint
                for o in allj:
                    if o is t or _ap_is_reverse(o):
                        continue
                    rc = o.rigid_body_constraint
                    if (rc.object1 == rbc.object2 and rc.object2 == rbc.object1
                            and (o.location - t.location).length < 1e-3):
                        extra.append(o)
            else:
                p = _ap_reverse_partner(t, allj)
                if p is not None:
                    extra.append(p)
        targets += [o for o in extra if o not in targets]
    act_rev = _ap_is_reverse(act)
    n = 0
    for t in targets:
        if _ap_is_reverse(t) != act_rev:
            _jr_write(t, ax, -hi, -lo, kind)
        else:
            _jr_write(t, ax, lo, hi, kind)
        n += 1
    _jr_touch()
    return n


# ドラッグが終わったあと（しばらく値が変わらなくなったら）、取り消しの区切りを入れ、
# プレビューが起動していれば更新を頼む。
_jr_state = {"last": 0.0, "timer": False}


def _jr_idle_timer():
    if time.time() - _jr_state["last"] < 0.45:
        return 0.2
    _jr_state["timer"] = False
    try:
        bpy.ops.ed.undo_push(message="ジョイントの動く範囲")
    except Exception:
        pass
    try:
        from . import ops_preview
        ops_preview._preview_request_update()
    except Exception:
        pass
    return None


def _jr_touch():
    _jr_state["last"] = time.time()
    _tag_redraw_view3d()
    if not _jr_state["timer"] and not bpy.app.background:
        try:
            bpy.app.timers.register(_jr_idle_timer, first_interval=0.3)
            _jr_state["timer"] = True
        except Exception:
            pass


# ---------------------------------------------------------------------
# 3Dビューへの描画
# ---------------------------------------------------------------------
_jr_handlers = []


def _jr_settings(context):
    try:
        return context.scene.mmd_pbe
    except Exception:
        return None


def _jr_draw_view():
    context = bpy.context
    s = _jr_settings(context)
    if s is None or not s.jr_show:
        return
    joints = _jr_targets(context)[:_JR_MAX_DRAW]
    if not joints:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    act = _jr_active(context)
    lin_mode = _jr_lin_mode(s)
    tris, tcol, lines, lcol = [], [], [], []
    for j in joints:
        try:
            g = _jr_geometry(j, s.jr_scale)
        except Exception:
            continue
        o = g["origin"]
        strong = j is act
        fa = 0.30 if strong else 0.14            # 面の濃さ
        la = 1.0 if strong else 0.55             # 線の濃さ
        if lin_mode:
            for ax in _JR_AXES:
                c = _JR_COLOR[ax]
                lo, hi = _jr_limits(j, ax, "lin")
                if strong and lo <= hi + 1e-6:
                    # ハンドルどうしを結ぶ細い線（0〜0 でも軸の向きが分かるように）
                    lines += [_jr_lin_handle_pos(j, ax, "lower", s.jr_scale), _jr_lin_handle_pos(j, ax, "upper", s.jr_scale)]
                    lcol += [c + (0.35,)] * 2
            for ax, a, b in g["lin"]:
                lines += [a, b]
                lcol += [_JR_COLOR[ax] + (la,)] * 2
            continue
        for ax, pts, _lo, _hi, state, zero in g["fans"]:
            c = _JR_COLOR[ax]
            if state == "LOCK":
                lines += [o, pts[0]]
                lcol += [c + (la * 0.6,)] * 2
                continue
            a = fa * (0.45 if state == "FREE" else 1.0)
            for i in range(len(pts) - 1):
                tris += [o, pts[i], pts[i + 1]]
                tcol += [c + (a,)] * 3
                lines += [pts[i], pts[i + 1]]
                lcol += [c + (la,)] * 2
            if state == "RANGE":
                lines += [o, pts[0], o, pts[-1]]
                lcol += [c + (la,)] * 4
            # 角度0（今の向き）の線
            lines += [o, zero]
            lcol += [(1.0, 1.0, 1.0, 0.55 if strong else 0.3)] * 2
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("NONE")
    gpu.state.face_culling_set("NONE")
    try:
        if tris:
            sh = gpu.shader.from_builtin("SMOOTH_COLOR")
            batch = batch_for_shader(sh, "TRIS", {"pos": tris, "color": tcol})
            sh.bind()
            batch.draw(sh)
        if lines:
            try:
                sh = gpu.shader.from_builtin("POLYLINE_SMOOTH_COLOR")
                batch = batch_for_shader(sh, "LINES", {"pos": lines, "color": lcol})
                sh.bind()
                sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
                sh.uniform_float("lineWidth", 2.0)
                batch.draw(sh)
            except Exception:
                sh = gpu.shader.from_builtin("SMOOTH_COLOR")
                batch = batch_for_shader(sh, "LINES", {"pos": lines, "color": lcol})
                sh.bind()
                batch.draw(sh)
    finally:
        gpu.state.blend_set("NONE")
        gpu.state.depth_test_set("LESS_EQUAL")


def _jr_draw_text():
    context = bpy.context
    s = _jr_settings(context)
    if s is None or not s.jr_show or not s.jr_labels:
        return
    act = _jr_active(context)
    if act is None:
        return
    region = context.region
    rv3d = getattr(context, "region_data", None)
    if region is None or rv3d is None:
        return
    import blf
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    try:
        g = _jr_geometry(act, s.jr_scale)
    except Exception:
        return
    font = 0
    try:
        ui = context.preferences.system.ui_scale
    except Exception:
        ui = 1.0
    blf.size(font, 12.0 * ui)
    lin_mode = _jr_lin_mode(s)
    for ax, pts, lo, hi, state, _zero in ([] if lin_mode else g["fans"]):
        c = _JR_COLOR[ax]
        blf.color(font, c[0], c[1], c[2], 1.0)
        # 軸名と角度は PMXE の表記（下限と上限は、符号を反転して入れ替わる）
        nm = _JR_PMX_NAME[ax]
        if state == "FREE":
            items = [(pts[len(pts) // 4], "%s 制限なし" % nm)]
        elif state == "LOCK":
            items = [(pts[0], "%s 固定 %.0f°" % (nm, math.degrees(-lo) + 0.0))]
        else:
            items = [(pts[0], "%s 上限 %.0f°" % (nm, math.degrees(-lo) + 0.0)),
                     (pts[-1], "%s 下限 %.0f°" % (nm, math.degrees(-hi) + 0.0))]
        for p, text in items:
            co = location_3d_to_region_2d(region, rv3d, p)
            if co is None:
                continue
            blf.position(font, co.x + 10.0 * ui, co.y + 6.0 * ui, 0.0)
            blf.draw(font, text)
    # 移動の範囲（移動のモードのときだけ。軸の名前は PMXE、値はそのまま）
    for ax in (_JR_AXES if lin_mode else ()):
        lo, hi = _jr_limits(act, ax, "lin")
        c = _JR_COLOR[ax]
        blf.color(font, c[0], c[1], c[2], 1.0)
        if lo > hi + 1e-6:
            text = "%s 移動 制限なし" % _JR_PMX_NAME[ax]
        elif abs(hi - lo) < 1e-6:
            text = "%s 移動 固定 %.3g" % (_JR_PMX_NAME[ax], lo + 0.0)
        else:
            text = "%s 移動 %.3g 〜 %.3g" % (_JR_PMX_NAME[ax], lo + 0.0, hi + 0.0)
        co = location_3d_to_region_2d(region, rv3d, _jr_lin_handle_pos(act, ax, "upper", s.jr_scale))
        if co is None:
            continue
        blf.position(font, co.x + 10.0 * ui, co.y - 14.0 * ui, 0.0)
        blf.draw(font, text)


def _jr_register_draw():
    if _jr_handlers or bpy.app.background:
        return
    try:
        h1 = bpy.types.SpaceView3D.draw_handler_add(_jr_draw_view, (), "WINDOW", "POST_VIEW")
        h2 = bpy.types.SpaceView3D.draw_handler_add(_jr_draw_text, (), "WINDOW", "POST_PIXEL")
        _jr_handlers.extend([h1, h2])
    except Exception:
        pass


def _jr_unregister_draw():
    while _jr_handlers:
        h = _jr_handlers.pop()
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, "WINDOW")
        except Exception:
            pass


# 再読み込みで古い描画が残らないよう、アドオンの外に置いた入れ物にも控えておく
def _jr_register():
    import sys
    rt = sys.modules.get("_mmd_pbe_runtime")
    old = getattr(rt, "jr_handlers", None) if rt is not None else None
    if old:
        for h in old:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, "WINDOW")
            except Exception:
                pass
    _jr_register_draw()
    if rt is not None:
        rt.jr_handlers = list(_jr_handlers)
    if not bpy.app.background and not bpy.app.timers.is_registered(_jr_mode_timer):
        bpy.app.timers.register(_jr_mode_timer, first_interval=1.0, persistent=True)


def _jr_unregister():
    import sys
    _jr_unregister_draw()
    try:
        if bpy.app.timers.is_registered(_jr_mode_timer):
            bpy.app.timers.unregister(_jr_mode_timer)
    except Exception:
        pass
    rt = sys.modules.get("_mmd_pbe_runtime")
    if rt is not None:
        rt.jr_handlers = []


# ---------------------------------------------------------------------
# ハンドル（ギズモ）
# ---------------------------------------------------------------------
class MMDPBE_GGT_joint_range(GizmoGroup):
    bl_idname = "MMDPBE_GGT_joint_range"
    bl_label = "ジョイントの動く範囲"
    bl_space_type = "VIEW_3D"
    bl_region_type = "WINDOW"
    bl_options = {"3D", "PERSISTENT", "SHOW_MODAL_ALL"}

    @classmethod
    def poll(cls, context):
        s = _jr_settings(context)
        if s is None or not s.jr_show or not s.jr_handles:
            return False
        return _jr_active(context) is not None

    def setup(self, context):
        self.jr_handles = []
        for ax in _JR_AXES:
            for side in ("lower", "upper"):
                def get_cb(ax=ax, side=side):
                    ctx = bpy.context
                    j = _jr_active(ctx)
                    if j is None:
                        return (0.0, 0.0, 0.0)
                    try:
                        p = _jr_handle_pos(j, ax, side, ctx.scene.mmd_pbe.jr_scale)
                    except Exception:
                        return (0.0, 0.0, 0.0)
                    return (p.x, p.y, p.z)

                def set_cb(value, ax=ax, side=side):
                    ctx = bpy.context
                    j = _jr_active(ctx)
                    if j is None:
                        return
                    try:
                        v = _jr_value_from_pos(j, ax, value, ctx.scene.mmd_pbe.jr_scale)
                        _jr_set_side(ctx, ax, side, v)
                    except Exception:
                        pass

                gz = self.gizmos.new("GIZMO_GT_move_3d")
                gz.target_set_handler("offset", get=get_cb, set=set_cb)
                gz.draw_options = {"FILL", "ALIGN_VIEW"}
                c = _JR_COLOR[ax]
                gz.color = c
                gz.alpha = 0.9
                gz.color_highlight = (1.0, 1.0, 1.0)
                gz.alpha_highlight = 1.0
                gz.scale_basis = 0.12
                gz.use_draw_modal = True
                self.jr_handles.append((gz, ax, side, "ang"))
        # 移動制限: 軸に沿った線の両端に十字。軸の向きにだけ効く（ほかの向きの動きは無視する）
        for ax in _JR_AXES:
            for side in ("lower", "upper"):
                def lget_cb(ax=ax, side=side):
                    ctx = bpy.context
                    j = _jr_active(ctx)
                    if j is None:
                        return (0.0, 0.0, 0.0)
                    try:
                        p = _jr_lin_handle_pos(j, ax, side, ctx.scene.mmd_pbe.jr_scale)
                    except Exception:
                        return (0.0, 0.0, 0.0)
                    return (p.x, p.y, p.z)

                def lset_cb(value, ax=ax, side=side):
                    ctx = bpy.context
                    j = _jr_active(ctx)
                    if j is None:
                        return
                    try:
                        v = _jr_lin_value_from_pos(j, ax, side, value, ctx.scene.mmd_pbe.jr_scale)
                        _jr_set_side(ctx, ax, side, v, kind="lin")
                    except Exception:
                        pass

                gz = self.gizmos.new("GIZMO_GT_move_3d")
                gz.target_set_handler("offset", get=lget_cb, set=lset_cb)
                gz.draw_style = "CROSS_2D"
                gz.draw_options = {"ALIGN_VIEW"}
                c = _JR_COLOR[ax]
                gz.color = c
                gz.alpha = 0.9
                gz.color_highlight = (1.0, 1.0, 1.0)
                gz.alpha_highlight = 1.0
                gz.scale_basis = 0.10
                gz.use_draw_modal = True
                self.jr_handles.append((gz, ax, side, "lin"))

    def draw_prepare(self, context):
        j = _jr_active(context)
        s = _jr_settings(context)
        for gz, ax, _side, kind in getattr(self, "jr_handles", ()):
            gz.matrix_basis = Matrix.Identity(4)        # 位置は get の値（ワールド）で決まる
            gz.hide = not _jr_handle_shown(j, ax, kind, s)


# ---------------------------------------------------------------------
# ボタン
# ---------------------------------------------------------------------
class MMDPBE_OT_jr_edit(Operator):
    bl_idname = "mmd_pbe.jr_edit"
    bl_label = "動く範囲をそろえる"
    bl_description = "選択中のジョイントの回転制限を、まとめて整える"
    bl_options = {"REGISTER", "UNDO"}

    mode: EnumProperty(
        items=[("SYM", "上下対称にする", "軸ごとに、下限と上限のうち大きいほうの角度で ± にそろえる"),
               ("COPY", "アクティブの範囲を写す", "アクティブなジョイントの回転制限を、選択中のほかのジョイントへ写す"),
               ("LOCK", "固定する", "回転制限を 0 にして動かなくする"),
               ("WIDEN", "5°広げる", "下限と上限を 5°ずつ広げる"),
               ("NARROW", "5°狭める", "下限と上限を 5°ずつ狭める（0 より内側へは行かない）")],
        default="SYM", options={"HIDDEN"})
    axis: StringProperty(default="xyz", options={"HIDDEN"})
    kind: EnumProperty(items=[("ANG", "回転", ""), ("LIN", "移動", "")], default="ANG", options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        if properties.kind == "LIN":
            return {"SYM": "軸ごとに、下限と上限のうち大きいほうの距離で ± にそろえる（移動制限）",
                    "COPY": "アクティブなジョイントの移動制限を、選択中のほかのジョイントへ写す",
                    "LOCK": "移動制限を 0 にして動かなくする",
                    "WIDEN": "移動制限の下限と上限を、刻みの分ずつ広げる",
                    "NARROW": "移動制限の下限と上限を、刻みの分ずつ狭める（0 より内側へは行かない）"}.get(properties.mode, cls.bl_description)
        for ident, _label, desc in cls.__annotations__["mode"].keywords["items"]:
            if ident == properties.mode:
                return desc
        return cls.bl_description

    def execute(self, context):
        joints = _jr_targets(context)
        if not joints:
            self.report({"WARNING"}, "ジョイントを選択してください")
            return {"CANCELLED"}
        act = _jr_active(context) or joints[0]
        axes = [a for a in self.axis.lower() if a in _JR_AXES] or list(_JR_AXES)
        kind = "lin" if self.kind == "LIN" else "ang"
        step = float(getattr(context.scene.mmd_pbe, "jr_lin_step", 0.1)) if kind == "lin" else math.radians(5.0)
        big = 1e9 if kind == "lin" else math.pi          # 移動は広げる上限なし
        n = 0
        for j in joints:
            for ax in axes:
                lo, hi = _jr_limits(j, ax, kind)
                if self.mode == "SYM":
                    m = max(abs(lo), abs(hi))
                    new = (-m, m)
                elif self.mode == "COPY":
                    if j is act:
                        continue
                    alo, ahi = _jr_limits(act, ax, kind)
                    new = (-ahi, -alo) if _ap_is_reverse(j) != _ap_is_reverse(act) else (alo, ahi)
                elif self.mode == "LOCK":
                    new = (0.0, 0.0)
                elif self.mode == "WIDEN":
                    new = (max(-big, lo - step), min(big, hi + step))
                else:
                    new = (min(0.0, lo + step), max(0.0, hi - step)) if lo <= hi else (lo, hi)
                if abs(new[0] - lo) > 1e-7 or abs(new[1] - hi) > 1e-7:
                    _jr_write(j, ax, new[0], new[1], kind)
                    n += 1
        _tag_redraw_view3d()
        self.report({"INFO"}, "ジョイント %d 個の%sを変えました（変えた軸の数 %d）"
                    % (len(joints), "移動制限" if kind == "lin" else "回転制限", n))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 「数値」の欄の一括調整（自動物理の「数値」→「ジョイントの数値（種類ごと）」）
#   ・回転制限を一括調整: チェックした 上限／下限 に、数値を足すか掛ける
#   ・xyz 正負を一括入力: 回転制限・移動制限を ±数値 に、バネを 数値 にする
#   対象は、いま表示している種類（縦／横／斜め）の欄の、根元と末端の両方。
#   欄の値は MMD（PMXE）の軸 (x, y, z) で持っているので、そのまま書く。
#   ジョイントへは、いつもどおり「グラデーション適用」「数値だけ反映」「作り直す」で入る。
# ---------------------------------------------------------------------
_JB_FLAGS = ((0, "upper", "jb_xu"), (1, "upper", "jb_yu"), (2, "upper", "jb_zu"),
             (0, "lower", "jb_xl"), (1, "lower", "jb_yl"), (2, "lower", "jb_zl"))


def _jb_value(v, mode, value):
    """回転制限の 1 つの値（ラジアン）に、数値を足す（度）か掛ける。±180°を超えない。"""
    v = v + math.radians(value) if mode == "ADD" else v * value
    return max(-math.pi, min(math.pi, v))


def _jb_prefix(s):
    """いま表示している種類の欄の、プロパティ名の頭と、種類の名前。"""
    kind = getattr(s, "ap_joint_edit", "V")
    return {"S": "ap_s_", "D": "ap_d_"}.get(kind, "ap_"), {"S": "横", "D": "斜め"}.get(kind, "縦")


class MMDPBE_OT_jb_adjust(Operator):
    bl_idname = "mmd_pbe.jb_adjust"
    bl_label = "実行"
    bl_description = ("上の回転制限の欄（いま表示している 縦／横／斜め の、根元と末端）のうち、チェックした 上限／下限 に、"
                      "数値を足す（加算、単位は度）か、数値を掛ける（乗算）。"
                      "ジョイントへは「グラデーション適用」などで入る")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        flags = [(i, side) for i, side, prop in _JB_FLAGS if getattr(s, prop)]
        if not flags:
            self.report({"WARNING"}, "上限・下限のどれにもチェックがありません")
            return {"CANCELLED"}
        pre, kname = _jb_prefix(s)
        mode, value = s.jb_mode, float(s.jb_value)
        n = cross = 0
        for end in ("top", "bottom"):
            lo = list(getattr(s, "%sang_lower_%s" % (pre, end)))
            hi = list(getattr(s, "%sang_upper_%s" % (pre, end)))
            for i, side in flags:
                vec = lo if side == "lower" else hi
                new = _jb_value(vec[i], mode, value)
                if abs(new - vec[i]) > 1e-9:
                    vec[i] = new
                    n += 1
            cross += sum(1 for i in range(3) if lo[i] > hi[i] + 1e-9)
            setattr(s, "%sang_lower_%s" % (pre, end), lo)
            setattr(s, "%sang_upper_%s" % (pre, end), hi)
        msg = "%sの回転制限の欄を%sしました（変えた値 %d 個）" % (kname, "加算" if mode == "ADD" else "乗算", n)
        if cross:
            self.report({"WARNING"}, msg + "。下限が上限を超えた軸が %d あります（その軸は制限なしになります）" % cross)
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_jb_flags_invert(Operator):
    bl_idname = "mmd_pbe.jb_flags_invert"
    bl_label = "対象反転"
    bl_description = "上限・下限の 6 つのチェックを、オンとオフで入れ替える"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        for _i, _side, prop in _JB_FLAGS:
            setattr(s, prop, not getattr(s, prop))
        return {"FINISHED"}


class MMDPBE_OT_jb_fill(Operator):
    bl_idname = "mmd_pbe.jb_fill"
    bl_label = "実行"
    bl_description = ("上の欄（いま表示している 縦／横／斜め の、根元と末端）の x・y・z に、同じ数値をまとめて入れる。"
                      "回転制限は 下限 −数値／上限 ＋数値（度）、移動制限は 下限 −数値／上限 ＋数値、バネは x・y・z とも数値")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        pre, kname = _jb_prefix(s)
        kind, v = s.jb_fill_kind, abs(float(s.jb_fill_value))
        for end in ("top", "bottom"):
            if kind == "ANG":
                a = min(math.pi, math.radians(v))
                setattr(s, "%sang_lower_%s" % (pre, end), (-a, -a, -a))
                setattr(s, "%sang_upper_%s" % (pre, end), (a, a, a))
            elif kind == "LIN":
                setattr(s, "%slin_lower_%s" % (pre, end), (-v, -v, -v))
                setattr(s, "%slin_upper_%s" % (pre, end), (v, v, v))
            elif kind == "SPRING_LIN":
                setattr(s, "%sspring_lin_%s" % (pre, end), (v, v, v))
            else:
                setattr(s, "%sspring_ang_%s" % (pre, end), (v, v, v))
        label = {"ANG": "回転制限を ±%g°", "LIN": "移動制限を ±%g", "SPRING_LIN": "バネ（移動）を %g",
                 "SPRING_ANG": "バネ（回転）を %g"}[kind] % v
        self.report({"INFO"}, "%sの欄の%sにしました（根元と末端）" % (kname, label))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# パネル
# ---------------------------------------------------------------------
class MMDPBE_PT_joint_range(Panel):
    # PMXE風エディタの「ジョイント」タブの中に出す（親パネルより後に登録すること）
    bl_label = "ジョイントの動く範囲"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_parent_id = "MMDPBE_PT_pmxe_bone"
    bl_order = 2
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "JOINT"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.prop(s, "jr_show", icon="HIDE_OFF" if s.jr_show else "HIDE_ON")
        lin_mode = s.jr_kind == "LIN"
        r = layout.row(align=True)
        r.scale_y = 1.2
        r.prop(s, "jr_kind", expand=True)
        col = layout.column(align=True)
        col.active = s.jr_show
        r = col.row(align=True)
        r.prop(s, "jr_handles")
        r.prop(s, "jr_labels", text="距離を表示" if lin_mode else "角度を表示")
        r = col.row(align=True)
        r.prop(s, "jr_sym")
        r.prop(s, "jr_all")
        r = col.row(align=True)
        if lin_mode:
            r.prop(s, "jr_lin_snap")
            r.prop(s, "jr_lin_step")
        else:
            r.prop(s, "jr_snap")
        r.prop(s, "jr_scale")
        if s.jr_show:
            layout.label(text="オンの間は全ジョイントが最前面になり、ジョイントだけ選択できます", icon="RESTRICT_SELECT_ON")
        joints = _jr_targets(context)
        act = _jr_active(context)
        if not joints:
            layout.label(text="ジョイントを選択すると、動く範囲が出ます", icon="INFO")
            return
        box = layout.box()
        if act is None:
            box.label(text="選択 %d 個（アクティブがジョイントではありません）" % len(joints), icon="INFO")
        else:
            child = _ap_joint_child(act)
            box.label(text="%s（選択 %d 個）" % (act.name, len(joints)), icon="CONSTRAINT")
            if child is not None:
                box.label(text="動く剛体: %s%s" % (child.name, "　※逆ジョイント" if _ap_is_reverse(act) else ""))
        if act is not None and not lin_mode:
            grid = box.column(align=True)
            hdr = grid.row(align=True)
            hdr.label(text="回転（PMXE）")
            hdr.label(text="下限")
            hdr.label(text="上限")
            # 軸の名前と角度は PMXE と同じ（Blender のローカル軸とは Y と Z が入れ替わり、符号も反転する）
            for pax, label in (("x", "X（赤）"), ("y", "Y（緑・ねじり）"), ("z", "Z（青）")):
                r = grid.row(align=True)
                r.label(text=label)
                r.prop(s, "jr_p%s_lo" % pax, text="")
                r.prop(s, "jr_p%s_hi" % pax, text="")
        if not lin_mode:
            r = box.row(align=True)
            r.operator("mmd_pbe.jr_edit", text="上下対称").mode = "SYM"
            r.operator("mmd_pbe.jr_edit", text="範囲を写す").mode = "COPY"
            r = box.row(align=True)
            r.operator("mmd_pbe.jr_edit", text="5°広げる").mode = "WIDEN"
            r.operator("mmd_pbe.jr_edit", text="5°狭める").mode = "NARROW"
            r.operator("mmd_pbe.jr_edit", text="固定").mode = "LOCK"
        # 移動制限（PMXE の軸。値と符号はそのまま）
        if act is not None and lin_mode:
            grid = box.column(align=True)
            hdr = grid.row(align=True)
            hdr.label(text="移動（PMXE）")
            hdr.label(text="下限")
            hdr.label(text="上限")
            for pax, label in (("x", "X（赤）"), ("y", "Y（緑）"), ("z", "Z（青）")):
                r = grid.row(align=True)
                r.label(text=label)
                r.prop(s, "jr_pl%s_lo" % pax, text="")
                r.prop(s, "jr_pl%s_hi" % pax, text="")
        if lin_mode:
            r = box.row(align=True)
            op = r.operator("mmd_pbe.jr_edit", text="上下対称"); op.mode = "SYM"; op.kind = "LIN"
            op = r.operator("mmd_pbe.jr_edit", text="範囲を写す"); op.mode = "COPY"; op.kind = "LIN"
            r = box.row(align=True)
            op = r.operator("mmd_pbe.jr_edit", text="%g 広げる" % s.jr_lin_step); op.mode = "WIDEN"; op.kind = "LIN"
            op = r.operator("mmd_pbe.jr_edit", text="%g 狭める" % s.jr_lin_step); op.mode = "NARROW"; op.kind = "LIN"
            op = r.operator("mmd_pbe.jr_edit", text="固定"); op.mode = "LOCK"; op.kind = "LIN"
        if len(joints) > _JR_MAX_DRAW:
            layout.label(text="描くのは先頭の %d 個までです" % _JR_MAX_DRAW, icon="INFO")
        layout.label(text=("線の端の十字をドラッグすると、その距離が変わります" if lin_mode
                           else "扇形の端の丸をドラッグすると、その角度が変わります"), icon="INFO")
        layout.label(text="軸の名前と角度は PMXE と同じです", icon="INFO")
        layout.label(text="数値欄は「値変更を選択中へ即反映」がオンなら選択中すべてに入ります", icon="INFO")


classes = (
    MMDPBE_OT_jr_edit,
    MMDPBE_OT_jb_adjust,
    MMDPBE_OT_jb_flags_invert,
    MMDPBE_OT_jb_fill,
    MMDPBE_GGT_joint_range,
    MMDPBE_PT_joint_range,
)
