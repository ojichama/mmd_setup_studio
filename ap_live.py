# SPDX-License-Identifier: GPL-3.0-or-later
# 自動物理: 編集中のグループへ、変えた設定をすぐ反映する（4.260.0）
#
# ユーザー指示 2026-11-27「作成後作り直すというより、調整するというていで考えましょう」
#   「リアルタイムで剛体の形以下の設定が動くかどうか徹底調査し、PC 負荷をできる限り軽くしてください」
#
# 設定の欄を 3 つに分ける。
#   ・大きさ（幅・高さ・奥行・半径）… 欄を変えたその場で、剛体の頂点だけを書き換える（autophys._ap_dims_live）
#   ・数値（質量・減衰・摩擦・反発・回転と移動の制限・バネ、根元の片側制限、垂れ止め）
#       … 「数値だけ反映」と同じ処理を、変更が止まってから 1 回だけ（モデル B のジャケット 112 剛体で 0.3 秒）
#   ・作り（形・上の段や先端の形・メッシュに合わせる・向き・ジョイントの張り方・理論値など）
#       … 剛体を作り直すしかないので、変更が止まってから 1 回だけ作り直す（同じく 1.4 秒）
# 貫通回避の設定・ジョイントの一括調整・数値プリセットの欄は、ボタンで使う値なので見張らない。
#
# 重くしないために
#   ・見張りは 0.3 秒ごとに、設定の値を並べた組を比べるだけ（欄 150 個ほど。1 ミリ秒もかからない）
#   ・スライダーを動かしているあいだは反映しない。最後に変えてから、数値は 0.35 秒、作りは 0.8 秒待つ
#   ・反映したあとは、そのときの値を覚え直す（作り直しで設定が書き換わっても、繰り返さない）
#   ・グループを選んでいないとき、詳細設定でないとき、オフのときは何もしない
import re
import time
import bpy

_VALUE_RE = re.compile(
    r"^ap_((s_|d_)?(ang|lin)_(lower|upper)_(top|bottom)|(s_|d_)?spring_(lin|ang)_(top|bottom)"
    r"|mass_(top|bottom)|(lin|ang)_damp_(top|bottom)|friction(_bottom)?|rest_(top|bottom)"
    r"|grad_(mass|damp|ang|lin|spring)|mass_geo|hold_gravity|hold_slack|root_open(_in|_out)?"
    r"|spring_auto|spring_ratio|density_auto)$")

# 作り直しが要る欄（剛体の形・向きとジョイントの欄のうち、数値と大きさでないもの）
_STRUCT = (
    "ap_shape", "ap_shape_split", "ap_shape_split_by", "ap_shape_split_shape", "ap_fit_mesh", "ap_method",
    "ap_top_shape", "ap_top_shape_rows", "ap_tip_shape", "ap_tip_shape_rows", "ap_uniform_size", "ap_size_smooth",
    "ap_edge_cover", "ap_thick_fill", "ap_thick_fill_margin", "ap_close_loop", "ap_loop_nocol", "ap_rb_type",
    "ap_min_weight", "ap_radius_q", "ap_size_scale", "ap_skip_tip",
    "ap_orient", "ap_roll_center", "ap_roll_auto_fix", "ap_vert_joints", "ap_side_joints", "ap_side_loop",
    "ap_diag_joints", "ap_reverse_joints", "ap_first_static", "ap_first_align", "ap_anchor_to_parent", "ap_joint_at_center",
    "ap_straight", "ap_place_outside", "ap_place_pass", "ap_part_split", "ap_skip_foreign", "ap_no_arm",
    "ap_cols_base", "ap_cols_loosen", "ap_cols_max", "ap_cols_power", "ap_cols_vert",
    "ap_theory_auto", "ap_theory_bend", "ap_theory_keep", "ap_theory_play", "ap_theory_zeta",
    "ap_bal_on", "ap_sup_on", "ap_thick_min_top", "ap_thick_min_bottom", "ap_thick_top", "ap_thick_bottom",
    "ap_width_scale", "ap_width_max", "ap_length_scale",
)

_DELAY = {"VALUES": 0.35, "STRUCT": 0.8}
_STATE = {"unit": None, "vals": None, "struct": None, "seen": None, "t": 0.0, "busy": False}


def _fp(s, names):
    out = []
    for n in names:
        v = getattr(s, n, None)
        if isinstance(v, float):
            v = round(v, 6)
        elif not isinstance(v, (str, bool, int, set)) and v is not None:
            try:
                v = tuple(round(float(x), 6) for x in v)
            except (TypeError, ValueError):
                v = str(v)
        elif isinstance(v, set):
            v = tuple(sorted(v))
        out.append(v)
    return tuple(out)


_VALUE_NAMES = []


def _value_names(s):
    if not _VALUE_NAMES:
        _VALUE_NAMES.extend(sorted(p.identifier for p in s.bl_rna.properties if _VALUE_RE.match(p.identifier)))
    return _VALUE_NAMES


def _snapshot(s, unit):
    _STATE.update(unit=unit, vals=_fp(s, _value_names(s)), struct=_fp(s, [n for n in _STRUCT if hasattr(s, n)]),
                  seen=None, t=0.0)


def _ap_live_tick(force=False):
    """見張りの 1 回分。戻り値は何をしたか（"OFF" / "IDLE" / "WAIT" / "VALUES" / "STRUCT"）。
    force=True なら待たずに反映する（テスト用）。"""
    try:
        sc = bpy.context.scene
        s = sc.mmd_pbe
    except Exception:
        return "OFF"
    unit = getattr(s, "ap_unit_active", "")
    if not getattr(s, "ap_live", True) or not unit or _STATE["busy"]:
        _STATE["unit"] = None
        return "OFF"
    if unit != _STATE["unit"]:
        _snapshot(s, unit)                  # 選んだばかり: いまの値を覚えるだけ
        return "IDLE"
    vals = _fp(s, _value_names(s))
    struct = _fp(s, [n for n in _STRUCT if hasattr(s, n)])
    if struct != _STATE["struct"]:
        kind = "STRUCT"
    elif vals != _STATE["vals"]:
        kind = "VALUES"
    else:
        _STATE["seen"] = None
        return "IDLE"
    now = time.monotonic()
    if not force:
        cur = (vals, struct)
        if cur != _STATE["seen"]:
            _STATE["seen"] = cur            # 変わった: 止まるまで待つ（スライダーを動かしているあいだは反映しない）
            _STATE["t"] = now
            return "WAIT"
        if now - _STATE["t"] < _DELAY[kind]:
            return "WAIT"
    _STATE["busy"] = True
    try:
        if kind == "STRUCT":
            bpy.ops.mmd_pbe.ap_unit_rebuild(unit=unit)
        else:
            bpy.ops.mmd_pbe.ap_unit_apply(unit=unit)
    except Exception as e:
        print("[mmd_pbe] すぐ反映できませんでした:", e)
    finally:
        _STATE["busy"] = False
        # 反映のあとで設定が書き換わっても（理論値など）、それを変更とみなさない
        unit2 = getattr(s, "ap_unit_active", "") or unit
        _snapshot(s, unit2)
    return kind


def _timer():
    try:
        s = bpy.context.scene.mmd_pbe
        if getattr(s, "ui_level", "ADVANCED") != "ADVANCED" or getattr(s, "pmxe_mode", "") != "AUTOPHYS":
            _STATE["unit"] = None
            return 0.5
        r = _ap_live_tick()
        return 0.1 if r == "WAIT" else 0.3
    except Exception:
        return 0.5


def start():
    if not bpy.app.timers.is_registered(_timer):
        bpy.app.timers.register(_timer, first_interval=1.0, persistent=True)


def stop():
    try:
        if bpy.app.timers.is_registered(_timer):
            bpy.app.timers.unregister(_timer)
    except Exception:
        pass
