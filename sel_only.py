# SPDX-License-Identifier: GPL-3.0-or-later
# 剛体だけ・ジョイントだけを表示して選べるようにする（4.269.0）
#
# ユーザー指示 2026-11-27「剛体のみ選択表示、ジョイントのみ選択表示をついかしてください」
#   3D ビューのツールヘッダー（座標系・ドラッグの行）の、ドラッグのすぐ右に「剛体」「ジョイント」のボタンを置く（オブジェクトモード）。
#   押すと、その種類を表示し、その種類だけを選べるようにする（ほかは選べなくし、選択も外す）。もう一度押すと元に戻す。
#   どちらかを押している間にもう一方を押すと、そちらへ切り替わる。
# 元に戻すために、選べなくしたオブジェクトには印（_KEY）を付ける。読み込み直しや保存をはさんでも戻せる
import bpy
from bpy.props import EnumProperty
from bpy.types import Operator

_KEY = "mmd_pbe_selonly_locked"     # この機能で選べなくした印（元は選べた）


def _kind_of(o):
    t = getattr(o, "mmd_type", "")
    return "RIGID" if t == "RIGID_BODY" else ("JOINT" if t == "JOINT" else "")


def _restore(view_layer):
    n = 0
    for o in bpy.data.objects:
        if o.get(_KEY):
            try:
                o.hide_select = False
            except Exception:
                pass
            del o[_KEY]
            n += 1
    return n


def _apply(context, kind):
    vl = context.view_layer
    _restore(vl)
    if kind == "NONE":
        return
    # その種類を表示する。mmd_tools の表示の切り替えがオフのときだけオンにする。
    # 個別に非表示にしたものは、非表示のままにする（ユーザー指摘 2026-11-27「非表示にしていた剛体まで表示されます」）。
    # mmd_tools の切り替えは、すでにオンでも代入すると全部の剛体を表示に戻すので、オンのときは触らない
    roots = {o for o in bpy.data.objects if getattr(o, "mmd_type", "") == "ROOT"}
    attr = "show_rigid_bodies" if kind == "RIGID" else "show_joints"
    for r in roots:
        try:
            if not getattr(r.mmd_root, attr):
                setattr(r.mmd_root, attr, True)
        except Exception:
            pass
    obj_mode = context.mode == "OBJECT"
    for o in vl.objects:
        if _kind_of(o) == kind:
            continue
        if not o.hide_select:
            o.hide_select = True
            o[_KEY] = 1
        if obj_mode:
            try:
                o.select_set(False)
            except Exception:
                pass
    if obj_mode and vl.objects.active is not None and _kind_of(vl.objects.active) != kind:
        vl.objects.active = None


class MMDPBE_OT_sel_only(Operator):
    bl_idname = "mmd_pbe.sel_only"
    bl_label = "この種類だけ選ぶ"
    bl_description = "剛体（またはジョイント）を表示して、それだけを選べるようにする。もう一度押すと元に戻す"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(items=[("RIGID", "剛体", ""), ("JOINT", "ジョイント", ""), ("NONE", "元に戻す", "")],
                       default="RIGID", options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        k = properties.kind
        if k == "RIGID":
            return "剛体を表示して、剛体だけを選べるようにする（ほかは選べなくなる）。もう一度押すと元に戻す"
        if k == "JOINT":
            return "ジョイントを表示して、ジョイントだけを選べるようにする（ほかは選べなくなる）。もう一度押すと元に戻す"
        return "選べなくしたものを元に戻す"

    def execute(self, context):
        s = context.scene.mmd_pbe
        kind = "NONE" if (self.kind == s.sel_only or self.kind == "NONE") else self.kind
        _apply(context, kind)
        s.sel_only = kind
        msg = {"RIGID": "剛体だけを選べるようにしました", "JOINT": "ジョイントだけを選べるようにしました",
               "NONE": "選べるものを元に戻しました"}[kind]
        self.report({"INFO"}, msg)
        return {"FINISHED"}


def _draw_header(self, context):
    try:
        s = context.scene.mmd_pbe
    except Exception:
        return
    if not any(getattr(o, "mmd_type", "") == "ROOT" for o in context.scene.objects):
        return
    row = self.layout.row(align=True)
    row.operator("mmd_pbe.sel_only", text="剛体", depress=s.sel_only == "RIGID").kind = "RIGID"
    row.operator("mmd_pbe.sel_only", text="ジョイント", depress=s.sel_only == "JOINT").kind = "JOINT"


_ORIG = {}


def _wrapped_tool_settings(self, context):
    # 元の「座標系・ドラッグ」を描いてから、そのすぐ右に「剛体」「ジョイント」を置く
    _ORIG["fn"](self, context)
    try:
        if context.mode == "OBJECT":
            self.layout.separator()
            _draw_header(self, context)
    except Exception:
        pass


def register():
    # ツールヘッダーの左側（座標系・ドラッグの行）の終わりに置く。append だと右端（オプションの右）になった
    H = bpy.types.VIEW3D_HT_tool_header
    cur = H.draw_tool_settings
    if getattr(cur, "_mmd_pbe", False):
        return
    _ORIG["fn"] = cur
    _wrapped_tool_settings._mmd_pbe = True
    H.draw_tool_settings = _wrapped_tool_settings


def unregister():
    H = bpy.types.VIEW3D_HT_tool_header
    if getattr(H.draw_tool_settings, "_mmd_pbe", False) and "fn" in _ORIG:
        H.draw_tool_settings = _ORIG["fn"]
    try:
        H.remove(_draw_header)          # 4.269.0 の append の残り
    except Exception:
        pass


classes = (MMDPBE_OT_sel_only,)
