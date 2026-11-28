# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - SDEF module
#
# SDEFの検出／プレビュー(bind)／生成(BDEF2→SDEF)／微調整を提供する。
# mmd_toolsのSDEF格納仕様に準拠:
#   - shape key: mmd_sdef_c / mmd_sdef_r0 / mmd_sdef_r1 に C/R0/R1 を
#     メッシュローカル座標で保持。
#   - 頂点は「mmd_sdef_c[i] != 頂点co」かつ2ボーンの時のみSDEFとして扱われる。
#   - プレビューは mmd_tools の sdef_bind / sdef_unbind（mmd_armature必須）。
#     さらにスクリプトドライバのため Preferences の
#     「Pythonスクリプトの自動実行」が有効でないとポーズで更新されない。
#   - エクスポートは上記shape keyを直接読むため、bind無しでも書き出される。
#
# 生成方針（重要）:
#   回転ピボットC＝関節（子ボーンの頭＝親の先端）に置き、R0=R1=C とする。
#   これにより関節まわりを球面回転させ、潰れず膨らむ正しいSDEFになる。
#   （C=各ボーン頭の加重中点にすると関節断面が潰れる＝凹む）

import bpy
from bpy.types import Operator
from mathutils import Vector
from .utils import _tag_redraw_view3d

_SDEF_KEYS = ("mmd_sdef_c", "mmd_sdef_r0", "mmd_sdef_r1")


# ---- ヘルパ ----

def _sdef_mesh(context):
    o = context.active_object
    return o if (o is not None and o.type == "MESH") else None


def _sdef_arm(mesh):
    if mesh is None:
        return None
    mod = mesh.modifiers.get("mmd_armature")
    if mod and mod.type == "ARMATURE" and mod.object:
        return mod.object
    for m in mesh.modifiers:
        if m.type == "ARMATURE" and m.object:
            return m.object
    return None


def _to_mesh_local(mesh, arm, co_arm):
    return mesh.matrix_world.inverted() @ (arm.matrix_world @ co_arm)


def _bone_head_local(mesh, arm, name):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return None
    return _to_mesh_local(mesh, arm, pb.bone.head_local)


def _bone_ancestor(pb, name):
    p = pb.parent
    while p is not None:
        if p.name == name:
            return True
        p = p.parent
    return False


def _joint_head(mesh, arm, b0, b1):
    """2ボーンの接続点(関節)をメッシュローカルで返す。基本は子ボーンの頭。"""
    pbs = arm.pose.bones
    p0, p1 = pbs.get(b0), pbs.get(b1)
    if p0 is None or p1 is None:
        return None
    if _bone_ancestor(p1, b0):
        return _bone_head_local(mesh, arm, b1)  # b1 は b0 の子孫
    if _bone_ancestor(p0, b1):
        return _bone_head_local(mesh, arm, b0)  # b0 は b1 の子孫
    # 親子関係が無い場合は、接続が近い方の頭を関節とみなす
    h0 = _bone_head_local(mesh, arm, b0)
    h1 = _bone_head_local(mesh, arm, b1)
    t0 = _to_mesh_local(mesh, arm, p0.bone.tail_local)
    t1 = _to_mesh_local(mesh, arm, p1.bone.tail_local)
    if (t0 - h1).length <= (t1 - h0).length:
        return h1
    return h0


def _compute_c(s, mesh, arm, b0, b1, w1):
    R0 = _bone_head_local(mesh, arm, b0)
    R1 = _bone_head_local(mesh, arm, b1)
    if R0 is None or R1 is None:
        return None
    m = s.sdef_c_mode
    if m == "MID":
        return R0.lerp(R1, 0.5)
    if m == "MANUAL":
        return R0.lerp(R1, s.sdef_c_blend)
    # JOINT（既定）
    C = _joint_head(mesh, arm, b0, b1)
    return C if C is not None else R0.lerp(R1, w1)


def _ensure_keys(mesh):
    me = mesh.data
    if me.shape_keys is None:
        mesh.shape_key_add(name="Basis", from_mix=False)
    kb = me.shape_keys.key_blocks
    for nm in _SDEF_KEYS:
        if nm not in kb:
            sk = mesh.shape_key_add(name=nm, from_mix=False)
            sk.value = 0.0
    return (kb["mmd_sdef_c"].data, kb["mmd_sdef_r0"].data, kb["mmd_sdef_r1"].data)


def _has_keys(mesh):
    kb = getattr(mesh.data.shape_keys, "key_blocks", None)
    return bool(kb and all(k in kb for k in _SDEF_KEYS))


def _count_sdef(mesh):
    if not _has_keys(mesh):
        return 0
    c = mesh.data.shape_keys.key_blocks["mmd_sdef_c"].data
    vd = mesh.data.vertices
    return sum(1 for i in range(len(vd)) if vd[i].co != c[i].co)


def _two_bones(mesh, arm, v, vg_names):
    pbs = arm.pose.bones
    bgs = [g for g in v.groups if g.weight > 0 and vg_names.get(g.group) in pbs]
    if len(bgs) != 2:
        return None
    bgs.sort(key=lambda g: g.group)
    w0, w1 = bgs[0].weight, bgs[1].weight
    tot = w0 + w1
    if tot <= 0:
        return None
    w0 /= tot
    w1 = 1.0 - w0
    return (vg_names[bgs[0].group], w0, vg_names[bgs[1].group], w1)


def _enter_object_mode(mesh):
    prev = mesh.mode
    if prev == "EDIT":
        bpy.ops.object.mode_set(mode="OBJECT")
    return prev


def _restore_mode(prev):
    if prev == "EDIT":
        bpy.ops.object.mode_set(mode="EDIT")


def _set_sdef(c_d, r0_d, r1_d, vidx, C, v_co):
    # SDEF判定は c≠頂点co。一致してしまう場合は微小にずらす
    if (C - v_co).length < 1e-6:
        C = C + Vector((1e-4, 0, 0))
    c_d[vidx].co = C
    r0_d[vidx].co = C
    r1_d[vidx].co = C


# ---- オペレーター ----

class MMDPBE_OT_sdef_count(Operator):
    bl_idname = "mmd_pbe.sdef_count"
    bl_label = "SDEF数を計測"
    bl_description = "アクティブメッシュのSDEF頂点数を数えて表示する"
    bl_options = {"REGISTER"}

    def execute(self, context):
        mesh = _sdef_mesh(context)
        if mesh is None:
            self.report({"WARNING"}, "メッシュをアクティブにしてください")
            return {"CANCELLED"}
        n = _count_sdef(mesh)
        context.scene.mmd_pbe.sdef_count = n
        self.report({"INFO"}, "SDEF頂点: %d" % n)
        return {"FINISHED"}


class MMDPBE_OT_sdef_select(Operator):
    bl_idname = "mmd_pbe.sdef_select"
    bl_label = "SDEF頂点を選択"
    bl_description = "SDEFが設定されている頂点（c≠頂点位置）を編集モードで選択する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mesh = _sdef_mesh(context)
        if mesh is None:
            self.report({"WARNING"}, "メッシュをアクティブにしてください")
            return {"CANCELLED"}
        if not _has_keys(mesh):
            self.report({"INFO"}, "このメッシュにSDEFデータはありません")
            return {"CANCELLED"}
        _enter_object_mode(mesh)
        c = mesh.data.shape_keys.key_blocks["mmd_sdef_c"].data
        vd = mesh.data.vertices
        n = 0
        for i in range(len(vd)):
            sel = vd[i].co != c[i].co
            vd[i].select = sel
            if sel:
                n += 1
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            bpy.ops.mesh.select_mode(type="VERT")
        except Exception:
            pass
        context.scene.mmd_pbe.sdef_count = n
        self.report({"INFO"}, "SDEF頂点 %d 個を選択" % n)
        return {"FINISHED"}


class MMDPBE_OT_sdef_make(Operator):
    bl_idname = "mmd_pbe.sdef_make"
    bl_label = "選択頂点をSDEF化"
    bl_description = ("選択中の2ボーン頂点をSDEFに変換する。"
                     "C=関節(子ボーン頭)、R0=R1=Cで球面変形にする")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mesh = _sdef_mesh(context)
        if mesh is None:
            self.report({"WARNING"}, "メッシュをアクティブにしてください")
            return {"CANCELLED"}
        arm = _sdef_arm(mesh)
        if arm is None:
            self.report({"WARNING"}, "アーマチュアモディファイアが見つかりません")
            return {"CANCELLED"}
        _enter_object_mode(mesh)
        c_d, r0_d, r1_d = _ensure_keys(mesh)
        vg_names = {g.index: g.name for g in mesh.vertex_groups}
        made = skipped = 0
        for v in mesh.data.vertices:
            if not v.select:
                continue
            tb = _two_bones(mesh, arm, v, vg_names)
            if tb is None:
                skipped += 1
                continue
            b0, w0, b1, w1 = tb
            C = _compute_c(s, mesh, arm, b0, b1, w1)
            if C is None:
                skipped += 1
                continue
            _set_sdef(c_d, r0_d, r1_d, v.index, C, v.co)
            made += 1
        s.sdef_count = _count_sdef(mesh)
        _tag_redraw_view3d()
        msg = "SDEF化 %d 頂点" % made
        if skipped:
            msg += "（2ボーン以外 %d はスキップ）" % skipped
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_sdef_clear(Operator):
    bl_idname = "mmd_pbe.sdef_clear"
    bl_label = "選択頂点のSDEFを解除"
    bl_description = "選択頂点のSDEFを解除してBDEFに戻す（c=頂点位置に戻す）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mesh = _sdef_mesh(context)
        if mesh is None or not _has_keys(mesh):
            self.report({"WARNING"}, "SDEFデータがありません")
            return {"CANCELLED"}
        _enter_object_mode(mesh)
        c_d = mesh.data.shape_keys.key_blocks["mmd_sdef_c"].data
        n = 0
        for v in mesh.data.vertices:
            if v.select and c_d[v.index].co != v.co:
                c_d[v.index].co = v.co
                n += 1
        s.sdef_count = _count_sdef(mesh)
        _tag_redraw_view3d()
        self.report({"INFO"}, "SDEF解除 %d 頂点" % n)
        return {"FINISHED"}


class MMDPBE_OT_sdef_recalc_c(Operator):
    bl_idname = "mmd_pbe.sdef_recalc_c"
    bl_label = "C再配置"
    bl_description = "選択中のSDEF頂点のC（＝R0/R1）を、現在の配置モードで計算し直す"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mesh = _sdef_mesh(context)
        arm = _sdef_arm(mesh)
        if mesh is None or arm is None or not _has_keys(mesh):
            self.report({"WARNING"}, "SDEFデータ／アーマチュアがありません")
            return {"CANCELLED"}
        _enter_object_mode(mesh)
        kb = mesh.data.shape_keys.key_blocks
        c_d = kb["mmd_sdef_c"].data
        r0_d = kb["mmd_sdef_r0"].data
        r1_d = kb["mmd_sdef_r1"].data
        vg_names = {g.index: g.name for g in mesh.vertex_groups}
        n = 0
        for v in mesh.data.vertices:
            if not v.select or c_d[v.index].co == v.co:
                continue
            tb = _two_bones(mesh, arm, v, vg_names)
            if tb is None:
                continue
            b0, w0, b1, w1 = tb
            C = _compute_c(s, mesh, arm, b0, b1, w1)
            if C is None:
                continue
            _set_sdef(c_d, r0_d, r1_d, v.index, C, v.co)
            n += 1
        _tag_redraw_view3d()
        self.report({"INFO"}, "C再配置 %d 頂点" % n)
        return {"FINISHED"}


class MMDPBE_OT_sdef_enable_autorun(Operator):
    bl_idname = "mmd_pbe.sdef_enable_autorun"
    bl_label = "Python自動実行を有効化"
    bl_description = ("SDEFプレビュー用にPythonスクリプトの自動実行を有効化する。"
                     "有効化後にbindし直すとポーズで更新されるようになる")
    bl_options = {"REGISTER"}

    def execute(self, context):
        context.preferences.filepaths.use_scripts_auto_execute = True
        # 既にbind済みのメッシュがあれば貼り直して駆動を有効化
        try:
            F = _fnsdef()
            mesh = _sdef_mesh(context)
            if mesh is not None and F.has_sdef_data(mesh):
                if getattr(mesh.data.shape_keys, "key_blocks", None) and \
                   F.SHAPEKEY_NAME in mesh.data.shape_keys.key_blocks:
                    F.bind(mesh)
        except Exception:
            pass
        self.report({"INFO"}, "Python自動実行を有効化しました")
        return {"FINISHED"}


def _fnsdef():
    import importlib
    return importlib.import_module(
        "bl_ext.blender_org.mmd_tools.core.sdef").FnSDEF


def _ensure_mmd_armature_mod(mesh):
    """bindが要求する 'mmd_armature' という名前のモディファイアを保証する。
    無ければ、オブジェクト設定済みのARMATUREモディファイアをリネームして流用。
    戻り値: (mod or None, renamed_from or None)"""
    mod = mesh.modifiers.get("mmd_armature")
    if mod is not None and mod.type == "ARMATURE" and mod.object:
        return mod, None
    cand = next((m for m in mesh.modifiers
                 if m.type == "ARMATURE" and m.object), None)
    if cand is None:
        return None, None
    old = cand.name
    cand.name = "mmd_armature"
    return cand, old


class MMDPBE_OT_sdef_bind(Operator):
    bl_idname = "mmd_pbe.sdef_bind"
    bl_label = "SDEFプレビュー ON (bind)"
    bl_description = ("アクティブメッシュにSDEFドライバをバインドして、"
                     "ビューでSDEF変形を確認する。モデル外のメッシュも可")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mesh = _sdef_mesh(context)
        if mesh is None:
            self.report({"WARNING"}, "メッシュをアクティブにしてください")
            return {"CANCELLED"}
        if not context.preferences.filepaths.use_scripts_auto_execute:
            self.report({"WARNING"},
                        "Python自動実行がOFFです。先に有効化しないとポーズで更新されません")
        try:
            F = _fnsdef()
        except Exception as e:
            self.report({"ERROR"}, "mmd_toolsが見つかりません: %s" % e)
            return {"CANCELLED"}
        if not F.has_sdef_data(mesh):
            self.report({"WARNING"},
                        "SDEFデータがありません（先に『選択頂点をSDEF化』してください）")
            return {"CANCELLED"}
        # bindは 'mmd_armature' という名前のモディファイアを必須とする
        mod, renamed_from = _ensure_mmd_armature_mod(mesh)
        if mod is None:
            self.report({"ERROR"},
                        "アーマチュアモディファイア（オブジェクト設定済み）がありません")
            return {"CANCELLED"}
        try:
            ok = F.bind(mesh)
        except Exception as e:
            self.report({"ERROR"}, "bindに失敗: %s" % e)
            return {"CANCELLED"}
        if not ok:
            self.report({"WARNING"}, "bindされませんでした（SDEFデータ無し）")
            return {"CANCELLED"}
        _tag_redraw_view3d()
        msg = "SDEFをbindしました"
        if renamed_from:
            msg += "（モディファイア %s → mmd_armature に改名）" % renamed_from
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_sdef_unbind(Operator):
    bl_idname = "mmd_pbe.sdef_unbind"
    bl_label = "SDEFプレビュー OFF (unbind)"
    bl_description = "アクティブメッシュのSDEFドライバを解除する（SDEFデータ自体は保持）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mesh = _sdef_mesh(context)
        if mesh is None:
            self.report({"WARNING"}, "メッシュをアクティブにしてください")
            return {"CANCELLED"}
        try:
            F = _fnsdef()
            F.unbind(mesh)
        except Exception as e:
            self.report({"WARNING"}, "unbindできませんでした: %s" % e)
            return {"CANCELLED"}

        _tag_redraw_view3d()
        self.report({"INFO"}, "SDEFをunbindしました")
        return {"FINISHED"}


def _iter_sdef_meshes():
    """SDEFデータ（mmd_sdef_c があり c≠co の頂点が1つ以上）を持つ全メッシュ。"""
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if not _has_keys(o):
            continue
        if _count_sdef(o) > 0:
            yield o


class MMDPBE_OT_sdef_bind_all(Operator):
    bl_idname = "mmd_pbe.sdef_bind_all"
    bl_label = "全SDEFメッシュをbind"
    bl_description = ("シーン内のSDEFデータを持つ全メッシュにドライバをバインドする。"
                     "各メッシュのアーマチュアモディファイアは必要に応じて "
                     "mmd_armature に改名する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if not context.preferences.filepaths.use_scripts_auto_execute:
            self.report({"WARNING"},
                        "Python自動実行がOFFです。先に有効化しないとポーズで更新されません")
        try:
            F = _fnsdef()
        except Exception as e:
            self.report({"ERROR"}, "mmd_toolsが見つかりません: %s" % e)
            return {"CANCELLED"}
        # マスク作成は EDIT モードだとスキップされるためオブジェクトモードにする
        if context.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        done = 0
        renamed = 0
        skipped = 0
        for o in _iter_sdef_meshes():
            mod, r = _ensure_mmd_armature_mod(o)
            if mod is None:
                skipped += 1
                continue
            if r:
                renamed += 1
            try:
                if F.bind(o):
                    done += 1
            except Exception:
                skipped += 1
        _tag_redraw_view3d()
        msg = "%d メッシュをbind" % done
        if renamed:
            msg += "（%d 個のモディファイアをmmd_armatureに改名）" % renamed
        if skipped:
            msg += "／%d 個はスキップ" % skipped
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_sdef_unbind_all(Operator):
    bl_idname = "mmd_pbe.sdef_unbind_all"
    bl_label = "全SDEFメッシュをunbind"
    bl_description = "SDEFデータを持つ全メッシュのドライバを解除する（データは保持）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        try:
            F = _fnsdef()
        except Exception as e:
            self.report({"ERROR"}, "mmd_toolsが見つかりません: %s" % e)
            return {"CANCELLED"}
        n = 0
        for o in _iter_sdef_meshes():
            try:
                F.unbind(o)
                n += 1
            except Exception:
                pass
        _tag_redraw_view3d()
        self.report({"INFO"}, "%d メッシュをunbind" % n)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_sdef_count,
    MMDPBE_OT_sdef_select,
    MMDPBE_OT_sdef_make,
    MMDPBE_OT_sdef_clear,
    MMDPBE_OT_sdef_recalc_c,
    MMDPBE_OT_sdef_enable_autorun,
    MMDPBE_OT_sdef_bind,
    MMDPBE_OT_sdef_unbind,
    MMDPBE_OT_sdef_bind_all,
    MMDPBE_OT_sdef_unbind_all,
)
