# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ui module



import bpy
import os
from bpy.types import UIList, Panel
from .utils import *
from .autophys import (_AP_PHYS_GROUPS, _AP_USER_PREFIX, _ap_group_counts, _ap_group_label,
                       _ap_cols_factor, _ap_units, _ap_unit_cfg_parse, _AP_UNIT_GRAD_RE,
                       _ap_is_saki_bone, _ap_guards_of, _ap_guard_is_manual)
from .autophys import _ap_units_order, _ap_adopt_counts
from .ops_ap_presets import (_ap_up_current, _ap_up_groups_pending, _ap_up_request_sync,
                             _ap_preset_enum_items, _ap_up_collect, _ap_bi_has, _ap_current_key)
from .ops_autophys import _ap_selected_bone_names, _ap_unit_auto_name
from .ops_autobone import (_ab_cage_from, _ab_handle_of, _ab_is_points, _ab_points_ok,
                           _ab_cage_counts, _AB_GRID_MSG, _ab_name, _ab_naming, _ab_guard_on, _ab_is_chain,
                           _ab_is_curve, _ab_is_strand_curve, _ab_last_cage, _ab_existing_cage)
from .utils import _model_armature


class MMDPBE_UL_list(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        obj = item.obj
        if obj is None:
            layout.label(text=item.name + "  (削除済み)", icon="ERROR")
            return
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            sel = obj.select_get() if obj is not None else item.select
            row = layout.row(align=True)
            if _mmd_type(obj) == "RIGID_BODY":
                iid = _group_icon_id(obj.mmd_rigid.collision_group_number)
                if iid:
                    row.label(text="", icon_value=iid)
            op = row.operator("mmd_pbe.list_click", text=item.name,
                              emboss=sel, depress=sel)
            op.index = index
            sub = row.row(align=True)
            sub.alignment = "RIGHT"
            if _mmd_type(obj) == "RIGID_BODY":
                mr = obj.mmd_rigid
                type_short = {"0": "B", "1": "P", "2": "P+B"}.get(mr.type, "?")
                sub.label(text="G%d/%s" % (mr.collision_group_number + 1, type_short))
        else:
            layout.label(text=item.name)

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        helper = bpy.types.UI_UL_list
        flt_flags = []
        if self.filter_name:
            flt_flags = helper.filter_items_by_name(
                self.filter_name, self.bitflag_filter_item, items, "name"
            )
        return flt_flags, []


class MMDPBE_UL_con(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.label(text="%d." % (index + 1))
        if item.obj is None:
            row.label(text="(削除済み)", icon="ERROR")
        else:
            row.label(text=item.obj.name, icon="MESH_ICOSPHERE")


class MMDPBE_UL_inv(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        if item.obj is None:
            row.label(text="(削除済み)", icon="ERROR")
            return
        sp = row.split(factor=0.55, align=True)
        sp.label(text=item.obj.mmd_joint.name_j, icon="CONSTRAINT")
        sp.label(text=item.reason)


class MMDPBE_UL_pmxe_bones(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            sel = item.select
            arm = context.active_object
            if arm is not None and arm.type == "ARMATURE":
                if arm.mode == "EDIT":
                    eb = arm.data.edit_bones.get(item.name)
                    if eb is not None:
                        sel = eb.select
                elif arm.mode == "POSE":
                    pb = arm.pose.bones.get(item.name)
                    if pb is not None:
                        sel = pb.select
            op = layout.operator("mmd_pbe.pmxe_bone_click",
                                 text="%d : %s" % (index, item.name),
                                 emboss=sel, depress=sel)
            op.index = index
        else:
            layout.label(text=item.name)


class MMDPBE_UL_pmxe_morphs(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            sel = item.select
            abbr = _MORPH_TYPE_ABBR.get(item.mtype, "?")
            cat = ""
            root = _pmxe_root(context)
            if root is not None:
                coll = _morph_coll_by_type(root, item.mtype)
                if coll is not None:
                    m = coll.get(item.name)
                    if m is not None and hasattr(m, "category"):
                        cat = m.category
            row = layout.row(align=True)
            iid = _cat_icon_id(cat) if cat else 0
            if iid:
                row.label(text="", icon_value=iid)   # パネル（カテゴリ）色
            tcol = row.row(align=True)
            tcol.alignment = "LEFT"
            tcol.label(text=abbr)                     # 種別 V/UV/M/B/G
            op = row.operator("mmd_pbe.pmxe_morph_click",
                              text="%d : %s" % (index, item.name),
                              emboss=sel, depress=sel)
            op.index = index
        else:
            layout.label(text=item.name)


class MMDPBE_UL_pmxe_mats(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            sel = item.select
            mat = bpy.data.materials.get(item.name)
            disp = item.name
            if mat is not None and hasattr(mat, "mmd_material") and mat.mmd_material.name_j:
                disp = mat.mmd_material.name_j
            op = layout.operator("mmd_pbe.pmxe_mat_click",
                                 text="%d : %s" % (index, disp),
                                 emboss=sel, depress=sel)
            op.index = index
        else:
            layout.label(text=item.name)


class MMDPBE_UL_mm_offsets(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            disp = item.material or "(未設定)"
            mat = bpy.data.materials.get(item.material) if item.material else None
            if mat is not None and hasattr(mat, "mmd_material") and mat.mmd_material.name_j:
                disp = mat.mmd_material.name_j
            tag = "加" if item.offset_type == "ADD" else "乗"
            layout.label(text="%d : [%s] %s" % (index, tag, disp), icon="MATERIAL")
        else:
            layout.label(text=item.material or "")


class MMDPBE_UL_group_offsets(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            ab = _MORPH_TYPE_ABBR.get(item.morph_type, "?")
            nm = item.name or "(未設定)"
            layout.label(text="%d : %s | %s [%.3g]" % (index, ab, nm, item.factor),
                         icon="GROUP")
        else:
            layout.label(text=item.name or "")


class MMDPBE_UL_bm_offsets(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            layout.label(text="%d : %s" % (index, item.bone or "(ボーン未設定)"),
                         icon="BONE_DATA")
        else:
            layout.label(text=item.bone or "")


class MMDPBE_UL_frames(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(text="", icon="PINNED" if item.is_special else "GROUP")
            if item.is_special:
                # 特殊枠（Root/表情）は改名不可
                row.label(text=item.name)
                row.label(text="", icon="LOCKED")
            else:
                # ダブルクリックで名前変更
                row.prop(item, "name", text="", emboss=False)
        else:
            layout.label(text=item.name)


class MMDPBE_UL_frame_items(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            ic = "BONE_DATA" if item.type == "BONE" else "SHAPEKEY_DATA"
            layout.label(text="%d : %s" % (index, item.name), icon=ic)
        else:
            layout.label(text=item.name)


def _ap_ui_enum_name(s, prop):
    """EnumProperty の、いま選ばれている項目の表示名。"""
    try:
        return s.bl_rna.properties[prop].enum_items[getattr(s, prop)].name
    except Exception:
        return str(getattr(s, prop, ""))


def _ap_ui_checks(layout, s, items):
    """チェックだけの項目を、幅に合わせて 2 列以上に並べる。items は (プロパティ名, 使えるか)。"""
    g = layout.grid_flow(row_major=True, columns=0, even_columns=True, even_rows=False, align=True)
    for p, act in items:
        r = g.row(align=True)
        r.active = bool(act)
        r.prop(s, p)


def _ap_ui_section(layout, s, prop, title, summary=""):
    """折りたたみ式の区切り。見出しを押すと開閉する。
    開いていれば中身を描く箱を返し、閉じていれば None（見出しの右にいまの設定の要約を出す）。"""
    box = layout.box()
    row = box.row(align=True)
    opened = bool(getattr(s, prop))
    left = row.row(align=True)
    left.alignment = "LEFT"
    left.prop(s, prop, text=title, icon="TRIA_DOWN" if opened else "TRIA_RIGHT", emboss=False)
    if summary and not opened:
        right = row.row(align=True)
        right.alignment = "RIGHT"
        right.active = False
        right.label(text=summary)
    return box if opened else None


def _ap_ui_body(box, s, adv):
    """体の基礎剛体の設定。"""
    col = box.column(align=True)
    if adv:
        col.prop(s, "ap_body_scale")
        col.prop(s, "ap_min_weight")
        col.prop(s, "ap_radius_q")
        col.prop(s, "ap_body_min_verts")
        rc = col.row(align=True)
        rc.prop(s, "ap_body_cage")
        sub = rc.row(align=True)
        sub.active = s.ap_body_cage
        sub.prop(s, "ap_cage_margin")
        sub.prop(s, "ap_cage_quantile")
        rc2 = col.row(align=True)
        rc2.active = s.ap_body_cage
        rc2.prop(s, "ap_cage_clear")
        rc2.prop(s, "ap_cage_floor")
        rc3 = col.row(align=True)
        rc3.prop(s, "ap_body_avoid_phys")
        sub = rc3.row(align=True)
        sub.active = s.ap_body_avoid_phys
        sub.prop(s, "ap_body_avoid_clear")
        rc4 = col.row(align=True)
        rc4.prop(s, "ap_body_inner_mesh")
        rc4.prop(s, "ap_body_arm_bone_len")
        r0 = col.row(align=True)
        r0.prop(s, "ap_body_enclose")
        sub = r0.row(align=True)
        sub.active = s.ap_body_enclose
        sub.prop(s, "ap_body_enclose_ratio")
        r1 = col.row(align=True)
        r1.prop(s, "ap_body_limb_pair")
        sub = r1.row(align=True)
        sub.active = s.ap_body_limb_pair
        sub.prop(s, "ap_body_limb_split_min")
        col.prop(s, "ap_body_limb_rows")
    else:
        col.prop(s, "ap_body_cage")
        col.prop(s, "ap_body_limb_pair")
    col.prop(s, "ap_body_joint_spheres")
    r1b = col.row(align=True)
    r1b.prop(s, "ap_body_leg_split")
    if adv:
        sub = r1b.row(align=True)
        sub.active = s.ap_body_leg_split
        sub.prop(s, "ap_body_leg_split_gap")
    col.prop(s, "ap_body_head_core")
    if adv:
        col.prop(s, "ap_body_head_cover")
        r2 = col.row(align=True)
        r2.prop(s, "ap_body_head_fwd")
        r2.prop(s, "ap_body_head_down")
        col.prop(s, "ap_body_head_avoid_hair")
        sub = col.row(align=True)
        sub.active = s.ap_body_head_avoid_hair
        sub.prop(s, "ap_body_head_hair_margin")
    row = box.row(align=True)
    row.prop(s, "ap_body_torso_sideways")
    row.prop(s, "ap_body_center_x")
    row = box.row(align=True)
    row.active = not s.ap_body_torso_sideways
    row.prop(s, "ap_body_torso_pair")
    row.prop(s, "ap_body_torso_smooth")
    row = box.row(align=True)
    row.active = not s.ap_body_torso_sideways and s.ap_body_torso_pair
    row.prop(s, "ap_body_torso_quad")
    if adv:
        row = box.row(align=True)
        row.active = not s.ap_body_torso_sideways and s.ap_body_torso_pair
        row.prop(s, "ap_body_torso_shape", text="")
        sub = row.row(align=True)
        sub.active = s.ap_body_torso_shape == "BOX"
        sub.prop(s, "ap_body_torso_rows")
    row = box.row(align=True)
    row.prop(s, "ap_body_include_children")
    row.prop(s, "ap_body_overwrite")


def _ap_thick_range(s):
    """いまの剛体（編集中のグループ、なければ選んでいるプリセットで作った剛体）の板の厚みの (最小, 最大, 数)。
    板（箱）の厚みは、外向きのローカル Y の大きさ × 2。板が無ければ None。"""
    try:
        from .autophys import _ap_scope_objs
        root = _pmxe_model_root(bpy.context)
        if root is None:
            return None
        th = [2.0 * float(o.mmd_rigid.size[1]) for o in _ap_scope_objs(root, s, "RIGID_BODY")
              if o.mmd_rigid.shape == "BOX" and o.mmd_rigid.type != "0"]
    except Exception:
        return None
    if not th:
        return None
    return min(th), max(th), len(th)


def _ap_ui_thickness(col, s):
    """剛体の大きさ（根元 – 先）。値は剛体タブの 横幅・高さ・奥行（半径・高さ）と同じ。"""
    b = col.box()
    b.label(text="大きさ（根元 – 先）", icon="FULLSCREEN_ENTER")
    rows = (("幅", "ap_dim_w"), ("高さ", "ap_dim_h"), ("奥行", "ap_dim_d")) if s.ap_shape == "BOX" else         (("半径", "ap_dim_r"),) if s.ap_shape == "SPHERE" else (("半径", "ap_dim_r"), ("高さ", "ap_dim_c"))
    try:
        from .autophys import _ap_user_edited
        ed = _ap_user_edited(s)
    except Exception:
        ed = set()
    if s.ap_shape == "BOX":
        # 上の段・先端の段を球かカプセルにしているときは、その半径の行も出す
        if (int(s.ap_shape_split) > 0 and s.ap_shape_split_shape != "BOX"
                and s.ap_shape_split_by != "CHAIN"):
            rows = rows + (("上の段の半径", "ap_dim_top_r"),)
        if getattr(s, "ap_tip_shape", "NONE") != "NONE":
            rows = rows + (("先端の半径", "ap_dim_tip_r"),)
    grp = {"ap_dim_w": "DIMW", "ap_dim_h": "DIMH", "ap_dim_d": "DIMD", "ap_dim_r": "DIMR", "ap_dim_c": "DIMC",
           "ap_dim_top_r": "DIMTR", "ap_dim_tip_r": "DIMPR"}
    for label, prop in rows:
        r = b.row(align=True)
        sp = r.split(factor=0.24, align=True)
        sp.label(text=label, icon="GREASEPENCIL" if grp[prop] in ed else "NONE")
        rr = sp.row(align=True)
        rr.prop(s, prop, index=0, text="根元")
        rr.label(text="", icon="REMOVE")
        rr.prop(s, prop, index=1, text="先")


def _ap_ui_shape(box, s, adv):
    """剛体の形。"""
    col = box.column(align=True)
    col.prop(s, "ap_shape", text="形状")
    # 何段目（何列目）までを別の形にするか
    rs = col.row(align=True)
    rs.prop(s, "ap_shape_split", text="何%s目まで" % ("列" if s.ap_shape_split_by == "CHAIN" else "段"))
    rs.prop(s, "ap_shape_split_shape", text="")
    rs.prop(s, "ap_shape_split_by", text="")
    if adv:
        col.prop(s, "ap_rb_type", text="種別")
    _ap_ui_checks(col, s, [("ap_fit_mesh", True), ("ap_skip_tip", True), ("ap_close_loop", True),
                           ("ap_loop_nocol", s.ap_close_loop)] + ([("ap_edge_cover", True)] if adv else []))
    if adv:
        rf = col.row(align=True)
        rf.prop(s, "ap_thick_fill")
        sub = rf.row(align=True)
        sub.active = s.ap_thick_fill
        sub.prop(s, "ap_thick_fill_margin")
        col.prop(s, "ap_method")
        rt = col.row(align=True)
        rt.prop(s, "ap_tip_shape")
        sub = rt.row(align=True)
        sub.active = s.ap_tip_shape != "NONE"
        sub.prop(s, "ap_tip_shape_rows")
        ru = col.row(align=True)
        ru.prop(s, "ap_uniform_size")
        ru.prop(s, "ap_size_smooth")
        _ap_ui_thickness(col, s)
    else:
        col.prop(s, "ap_uniform_size")
    if adv:
        rf = col.row(align=True)
        rf.prop(s, "ap_friction")
        rf.prop(s, "ap_friction_bottom")
        sub = col.column(align=True)
        sub.active = s.ap_fit_mesh
        sub.prop(s, "ap_size_scale")
        sub.prop(s, "ap_radius_q")
        sub.prop(s, "ap_min_weight")


def _ap_ui_joint(box, s, adv):
    """向きとジョイント。"""
    col = box.column(align=True)
    sp = col.split(factor=0.22, align=True)
    sp.label(text="向き")
    sp.row(align=True).prop(s, "ap_orient", expand=True)
    if s.ap_orient == "ROLL":
        # ロールの中心は簡易設定でも選べるようにする（列の重心／体の軸／3Dカーソル）
        sp = col.split(factor=0.22, align=True)
        sp.label(text="ロールの中心")
        sp.row(align=True).prop(s, "ap_roll_center", expand=True)
        r = col.row(align=True)
        r.operator("mmd_pbe.ap_fix_roll", icon="ORIENTATION_GIMBAL")
        if adv:
            r.prop(s, "ap_roll_auto_fix")
    elif s.ap_orient == "OUTWARD":
        rf = col.row(align=True)
        rf.prop(s, "ap_face_mesh")
        if adv:
            sub = rf.row(align=True)
            sub.active = s.ap_face_mesh
            sub.prop(s, "ap_face_smooth")
    col.separator()
    # 縦のつなぎ方（一段目の扱い・逆ジョイント）。物理の一段目を位置合わせに（ユーザー指示 2026-11-27）
    _ap_ui_checks(col, s, [("ap_vert_joints", True)] + ([("ap_joint_at_center", True)] if adv else []) + [
        ("ap_first_static", True), ("ap_first_align", True), ("ap_anchor_to_parent", not s.ap_first_static),
        ("ap_reverse_joints", s.ap_vert_joints)])
    rt2 = col.row(align=True)
    rt2.prop(s, "ap_theory_auto")
    rt2.prop(s, "ap_theory_keep")
    rt2.prop(s, "ap_mass_geo")
    col.separator()
    # 横・斜め（上着・襟・袖ベルトのように別々の部位が混ざっていても、同じ部位どうしだけを繋ぐ）
    _ap_ui_checks(col, s, [("ap_side_joints", True), ("ap_diag_joints", True),
                           ("ap_side_loop", s.ap_side_joints), ("ap_part_split", s.ap_side_joints or s.ap_diag_joints)]
                  + ([("ap_straight", True)] if adv else []))
    col.separator()
    r = col.row(align=True)
    r.prop(s, "ap_place_outside")
    if adv:
        sub = r.row(align=True)
        sub.active = s.ap_place_outside
        sub.prop(s, "ap_place_pass")
    _ap_ui_checks(col, s, [("ap_skip_foreign", True), ("ap_no_arm", True)])


def _ap_ui_style(layout, s):
    """方式（柔軟剤（おすすめ）／曲面自動）を選ぶ行。どちらが点くかは、選んだ方式（style_keep）で決まる。
    まだ選んでいなければ、いまの置き方（ap_method）で決める。
    置き方で決めていたころは、髪・紐（柔軟剤でもプリセットの置き方のまま）で柔軟剤を押しても、
    曲面自動が点いたままだった（ユーザー指摘 2026-11-27）。"""
    keep = getattr(s, "style_keep", "PRESET")
    soft = (keep == "SOFT") if keep in ("SOFT", "SE") else (s.ap_method == "SOFT")
    col = layout.column(align=True)
    # サイドバーが狭いと「柔軟剤（おすすめ）」が切れるので、短い名前にして 1 行に並べる（縦 2 段にすると行が増える）
    try:
        wide = bpy.context.region.width > 420
    except Exception:
        wide = True
    r = col.row(align=True)
    r.scale_y = 1.2
    r.operator("mmd_pbe.ap_style", text="柔軟剤（おすすめ）" if wide else "柔軟剤", depress=soft, icon="MOD_CLOTH").style = "SOFT"
    r.operator("mmd_pbe.ap_style", text="曲面自動", depress=not soft, icon="SURFACE_NSURFACE").style = "SE"
    if not soft:
        name = os.path.basename(s.se_xml) if s.se_xml else ""
        col.operator("mmd_pbe.np_import_se", icon="FILEBROWSER",
                     text=("プラグインの設定: %s（選び直す）" % name) if name else "プラグインの設定（.xml）を読み込む")


def _ap_ui_grad(box, s, adv):
    """質量・減衰・回転制限・バネの数値（根元→末端）。"""
    # 数値プリセット: この欄だけを読み込む・保存する（形や列の設定、選んでいるプリセットは変えない）
    pr = box.row(align=True)
    pr.prop(s, "np_preset", text="数値プリセット")
    pr.operator("mmd_pbe.np_load", text="", icon="IMPORT")
    pr.operator("mmd_pbe.np_save", text="", icon="FILE_TICK")
    dl = pr.row(align=True)
    dl.enabled = s.np_preset.startswith("U:")
    dl.operator("mmd_pbe.np_delete", text="", icon="TRASH")
    pr.operator("mmd_pbe.np_import_se", text="", icon="FILEBROWSER")
    # 手で変えた欄（理論値・ボーンの密度の自動の値で上書きしない）
    try:
        from .autophys import _ap_user_edited
        ed = _ap_user_edited(s)
    except Exception:
        ed = set()
    if ed and (getattr(s, "ap_theory_auto", False) or getattr(s, "ap_density_auto", False)):
        lbl = {"MASS": "質量", "DAMP": "減衰", "VANG": "縦の回転", "SIDE": "横・斜め"}
        col = box.column(align=True)
        col.label(text="手で変えた値（自動で上書きしない）: %s" % "・".join(lbl[g] for g in ("MASS", "DAMP", "VANG", "SIDE") if g in ed), icon="GREASEPENCIL")
    box.prop(s, "ap_grad_scope", text="範囲")
    col = box.column(align=True)
    col.prop(s, "ap_grad_mass")
    sub = col.row(align=True)
    sub.active = s.ap_grad_mass
    sub.prop(s, "ap_mass_top", text="質量 根元")
    sub.prop(s, "ap_mass_bottom", text="末端")
    col.prop(s, "ap_grad_damp")
    sub = col.column(align=True)
    sub.active = s.ap_grad_damp
    r = sub.row(align=True)
    r.prop(s, "ap_lin_damp_top", text="移動減衰 根元")
    r.prop(s, "ap_lin_damp_bottom", text="末端")
    r = sub.row(align=True)
    r.prop(s, "ap_ang_damp_top", text="回転減衰 根元")
    r.prop(s, "ap_ang_damp_bottom", text="末端")
    # ジョイントの数値は 縦 / 横 / 斜め で別々に持つ。表示を切り替えて編集する。
    box.separator()
    box.label(text="ジョイントの数値（種類ごと）")
    box.prop(s, "ap_joint_edit", expand=True)
    pre = {"S": "s_", "D": "d_"}.get(s.ap_joint_edit, "")
    kname = {"V": "縦", "S": "横", "D": "斜め"}[s.ap_joint_edit]
    if s.ap_joint_edit == "S" and not s.ap_side_joints:
        box.label(text="横ジョイントはオフです", icon="INFO")
    if s.ap_joint_edit == "D" and not s.ap_diag_joints:
        box.label(text="斜めジョイントはオフです", icon="INFO")
    for flag, word, lo, hi in (("ap_grad_ang", "回転制限", "ang_lower", "ang_upper"),
                               ("ap_grad_lin", "移動制限", "lin_lower", "lin_upper"),
                               ("ap_grad_spring", "バネ", "spring_lin", "spring_ang")):
        box.prop(s, flag)
        sub = box.column(align=True)
        sub.active = getattr(s, flag)
        sr = sub.split(factor=0.5, align=True)
        c1 = sr.column(align=True)
        c1.label(text="%s %s 根元" % (kname, word))
        c1.prop(s, "ap_%s%s_top" % (pre, lo), text="")
        c1.prop(s, "ap_%s%s_top" % (pre, hi), text="")
        c2 = sr.column(align=True)
        c2.label(text="末端")
        c2.prop(s, "ap_%s%s_bottom" % (pre, lo), text="")
        c2.prop(s, "ap_%s%s_bottom" % (pre, hi), text="")
    _ap_ui_joint_batch(box, s)
    box.operator("mmd_pbe.ap_gradient", icon="SORTSIZE")


def _ap_ui_joint_batch(box, s):
    """上の欄（表示している 縦／横／斜め の 根元・末端）の、回転制限を一括調整／xyz 正負を一括入力。"""
    kname = {"V": "縦", "S": "横", "D": "斜め"}[s.ap_joint_edit]
    b = _ap_ui_section(box, s, "ui_open_jbatch", "回転制限の一括調整（%s）" % kname)
    if b is None:
        return
    b.label(text="上の欄の回転制限を一括調整（%s・根元と末端）" % kname, icon="CONSTRAINT")
    sp = b.split(factor=0.72)
    g = sp.column(align=True)
    r = g.row(align=True)
    r.prop(s, "jb_xu")
    r.prop(s, "jb_yu")
    r.prop(s, "jb_zu")
    r = g.row(align=True)
    r.prop(s, "jb_xl")
    r.prop(s, "jb_yl")
    r.prop(s, "jb_zl")
    sp.column(align=True).prop(s, "jb_mode", expand=True)
    r = b.row(align=True)
    r.operator("mmd_pbe.jb_flags_invert")
    r.prop(s, "jb_value", text="")
    r.operator("mmd_pbe.jb_adjust")
    b = box.box()
    b.label(text="上の欄の xyz 正負を一括入力（%s・根元と末端）" % kname, icon="CONSTRAINT")
    r = b.row(align=True)
    r.prop(s, "jb_fill_kind", text="")
    r.prop(s, "jb_fill_value", text="")
    r.operator("mmd_pbe.jb_fill")


def _ap_ui_group(box, s, adv, counts):
    """グループと非衝突グループ。"""
    mask_auto = (s.ap_mask_mode == "AUTO")
    mcol = box.column(align=True)
    mcol.label(text="非衝突グループでオンにする番号")
    mcol.prop(s, "ap_mask_mode", expand=True)
    if adv:
        grid = box.column(align=True)
        hdr = grid.row(align=True)
        hdr.label(text="プリセット")
        hdr.label(text="番号")
        hdr.label(text="自己")
        hdr.label(text="体")
        hdr.label(text="剛体/J")
        for key, label, _g, _sc, _cb in _AP_PHYS_GROUPS:
            low = key.lower()
            r = grid.row(align=True)
            r.label(text=label)
            r.prop(s, "ap_grp_num_" + low, text="")
            r.prop(s, "ap_grp_self_" + low, text="")
            # 「体と衝突」はどちらの方式でも効く（オフなら体の基礎剛体と当てない）
            r.prop(s, "ap_grp_body_" + low, text="")
            nr, nj = counts.get(key, (0, 0))
            r.label(text="%d/%d" % (nr, nj))
        # 追加プリセット（＋で足したもの）も1行ずつ
        for e in s.ap_user_grps:
            r = grid.row(align=True)
            r.label(text=e.name, translate=False)
            r.prop(e, "num", text="")
            r.prop(e, "self_col", text="")
            r.prop(e, "body_col", text="")
            nr, nj = counts.get(_AP_USER_PREFIX + e.name, (0, 0))
            r.label(text="%d/%d" % (nr, nj))
    else:
        box.label(text="番号の表は詳細設定で出ます", icon="INFO")
    box.operator("mmd_pbe.ap_assign_groups", icon="MOD_PHYSICS")


def _ap_ui_pen(box, s, adv):
    """貫通回避（位置・大きさ調整）。"""
    col = box.column(align=True)
    col.prop(s, "ap_pen_scope", text="対象")
    if adv:
        col.prop(s, "ap_margin")
        col.prop(s, "ap_pen_pass")
        col.prop(s, "ap_pen_min_size")
        col.prop(s, "ap_pen_keep_ratio")
        col.prop(s, "ap_pen_max_move")
    # 物理剛体を外へ出して直す（体の基礎剛体は変えない）。オフのときだけ、体の基礎剛体の側も細らせる
    # ユーザー指示 2026-11-27「今まで物理を外側に出してきませんでしたが、出すようにしてください」
    body_on = s.ap_pen_body_adjust and not s.ap_pen_push_out
    _ap_ui_checks(col, s, [("ap_pen_push_out", True), ("ap_pen_body_adjust", not s.ap_pen_push_out),
                           ("ap_pen_body_move", body_on), ("ap_pen_symmetrize", True),
                           ("ap_pen_move", True), ("ap_pen_shrink", True), ("ap_pen_keep_length", True),
                           ("ap_pen_skip_jointed", True)])
    if adv:
        sub = col.row(align=True)
        sub.active = body_on
        sub.prop(s, "ap_pen_body_ratio")
        sub.prop(s, "ap_pen_body_keep")
    r3 = box.row(align=True)
    r3.prop(s, "ap_pen_vs_mesh")
    if adv:
        sub = r3.row(align=True)
        sub.active = s.ap_pen_vs_mesh
        sub.prop(s, "ap_pen_mesh_allow")
    r4 = box.row(align=True)
    r4.prop(s, "ap_pen_skip_root")
    if adv:
        sub = r4.row(align=True)
        sub.active = s.ap_pen_skip_root
        sub.prop(s, "ap_pen_root_deep")
    r = box.row(align=True)
    r.operator("mmd_pbe.ap_check_penetration", icon="VIEWZOOM")
    r.operator("mmd_pbe.ap_resolve_penetration", icon="MOD_PHYSICS")


def _ap_ui_same(a, b):
    """設定値が同じか（小数は丸めの差を見逃す）。"""
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(a)), abs(float(b)))
        except Exception:
            return False
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_ap_ui_same(x, y) for x, y in zip(a, b))
    return a == b


def _ap_ui_unit_dirty(s, cfg):
    """編集中のグループについて、作ったときの設定といまの設定の違いを数える。
    戻り値 (違う項目の数, そのうち作り直さないと反映できない項目の数)。"""
    vals = (cfg or {}).get("values") or {}
    if not vals:
        return 0, 0
    cur = _ap_up_collect(s, {"MAIN", "PEN"})
    diff = [k for k, v in cur.items() if k in vals and not _ap_ui_same(vals[k], v)]
    n_build = sum(1 for k in diff if not _AP_UNIT_GRAD_RE.match(k))
    n = len(diff)
    if cfg.get("preset") and cfg.get("preset") != s.ap_preset_key:
        n += 1
        n_build += 1
    return n, n_build


def _draw_autophys_simple(layout, context, s, root, arm, counts, units, active):
    """簡易設定。物理をよく知らない人が、上から順に押すだけで作れるようにする。

    出すのは、方式（2 つから選ぶ）・おまかせ・手順ごとのボタンだけ。
    数値、形、ジョイント、グループ番号、ガード、重なり順などは出さない（詳細設定にある）。"""
    nb = counts.get("BODY", (0, 0))[0]
    # --- 作り方 ---
    b = layout.box()
    b.label(text="作り方を選ぶ", icon="MODIFIER")
    _ap_ui_style(b, s)
    # --- ① 体の当たり ---
    b = layout.box()
    r = b.row()
    r.scale_y = 1.3
    r.enabled = root is not None
    r.operator("mmd_pbe.ap_body_rigids", icon="CHECKMARK" if nb else "MESH_CAPSULE",
               text=("① 体の当たり（%d 個）を作り直す" % nb) if nb else "① 体の当たりを作る")
    # --- ② ジャンルごとに作る ---
    b = layout.box()
    b.label(text="② ジャンルごとに作る", icon="PHYSICS")
    try:
        from .ops_ap_frames import _ap_easy_genres
        genres = _ap_easy_genres(root, arm)
    except Exception:
        genres = []
    # 幅が広ければ 2 列、狭ければ 1 列（文字が切れないように）
    region = getattr(context, "region", None)
    ncol = 2 if (region is None or region.width > 420) else 1
    grid = b.grid_flow(row_major=True, columns=ncol, even_columns=True, align=True)
    for key, label, n, built in genres:
        cell = grid.row(align=True)
        cell.scale_y = 1.3
        cell.enabled = root is not None
        if not n:
            cell.active = False         # いまの表示枠には無い（押すと表示枠を整理してから探す）
        txt = ("%s を作り直す" % label) if built else ("%s（%d 本）" % (label, n)) if n else label
        cell.operator("mmd_pbe.ap_easy", text=txt, icon="FILE_REFRESH" if built else "ADD").genre = key
    sub = b.column(align=True)
    sub.active = False
    sub.label(text="表示枠の名前（髪・スカート・裾など）から探します。ほかのジャンルは変えません")
    # --- 選んだボーンだけに作る ---
    b = layout.box()
    b.label(text="選んだボーンだけに作るとき", icon="BONE_DATA")
    names = _ap_selected_bone_names(context, arm, s) if arm is not None else []
    if names and s.ap_skip_saki:
        names = [nm for nm in names if not _ap_is_saki_bone(arm, nm)]
    col = b.column(align=True)
    col.prop(s, "ap_preset", text="何の物理か")
    r = col.row(align=True)
    r.scale_y = 1.3
    r.enabled = bool(names)
    r.operator("mmd_pbe.ap_chain_build", icon="BONE_DATA",
               text=("選んだボーン %d 本に作る" % len(names)) if names else "揺らしたいボーンを選んでください")
    r = b.row(align=True)
    r.operator("mmd_pbe.ap_assign_groups", text="グループ自動設定", icon="GROUP")
    r.operator("mmd_pbe.ap_resolve_penetration", text="貫通を直す", icon="MOD_PHYSICS").scope = "TAGGED"
    # --- 作った物理 ---
    lst = layout.box()
    lst.label(text="作った物理", icon="OUTLINER")
    if not units:
        lst.label(text="まだありません", icon="INFO")
    for name in _ap_units_order(units):
        e = units[name]
        is_act = (name == active)
        plabel = _ap_group_label(e["preset"])
        text = name if plabel == name else "%s（%s）" % (name, plabel)
        r = lst.row(align=True)
        op = r.operator("mmd_pbe.ap_unit_pick", text="%s   剛体 %d" % (text, e["nr"]), depress=is_act,
                        icon="RADIOBUT_ON" if is_act else "RADIOBUT_OFF", translate=False)
        op.unit = "" if is_act else name
        r.operator("mmd_pbe.ap_group_delete", text="", icon="TRASH").unit = name
    if active:
        r = lst.row(align=True)
        r.scale_y = 1.3
        r.operator("mmd_pbe.ap_unit_rebuild", icon="FILE_REFRESH",
                   text="「%s」を、上の作り方で作り直す" % active).unit = active
    elif units:
        sub = lst.row()
        sub.active = False
        sub.label(text="名前を押して選ぶと、作り方を変えて作り直せます")
    # --- 確認 ---
    fin = layout.box()
    r = fin.row(align=True)
    r.scale_y = 1.3
    r.operator("mmd_pbe.preview_export", text="動きを見る（プレビュー）", icon="HIDE_OFF")
    sub = layout.row()
    sub.active = False
    sub.label(text="数値や形の細かい調整は「詳細設定」にあります", icon="INFO")


def _draw_autophys(layout, context):
    """自動物理タブ本体。

    作業の流れ:
      ① 体の基礎剛体を作る
      ② 表示枠か選択ボーンから物理を設置する（グループができる）
      そのあとは「作ったグループ」の一覧からグループを選ぶ。選ぶと、そのグループを作ったときの
      設定が下に出るので、数値を変えて「作り直す」か「数値だけ反映」を押す。
    細かい設定は折りたたみ式。閉じているときは、見出しの右にいまの設定の要約を出す。
    「簡易設定」はチェック項目と主なボタンだけ、「詳細設定」は数値も全部出す。"""
    s = context.scene.mmd_pbe
    root = _pmxe_model_root(context)
    arm = _model_armature(root) if root is not None else None
    adv = (s.ui_level == "ADVANCED")
    counts = _ap_group_counts(root) if root is not None else {}
    units = _ap_units(root) if root is not None else {}
    active = s.ap_unit_active if s.ap_unit_active in units else ""
    # 追加プリセットの行がまだ無ければ、描画のあとで足してもらう
    if _ap_up_groups_pending(s):
        _ap_up_request_sync()
    # 簡易・詳細の切り替えと、どのモデルに作るか（複数モデルのシーンで取り違えないよう、いつも見える所に出す）
    sp = layout.split(factor=0.62, align=True)
    sp.row(align=True).prop(s, "ui_level", expand=True)
    sp.label(text=(root.name if root is not None else "モデルなし"),
             icon="ARMATURE_DATA" if root is not None else "ERROR", translate=False)

    # 簡易設定も、この画面（表示枠から作る・表示枠を分ける がある）を使う。
    # 4.235.0〜4.243.0 の専用画面（_draw_autophys_simple、ジャンルのボタン）は、表示枠から作れず、
    # ジャンル分けができなかったので使わない（ユーザー指示 2026-11-27）。方式のトグルは ② に出す

    # === ① 体の基礎剛体 ================================================
    b1 = layout.box()
    nb = counts.get("BODY", (0, 0))[0]
    r1 = b1.row(align=True)
    r1.operator("mmd_pbe.ap_body_rigids", icon="CHECKMARK" if nb else "MESH_CAPSULE",
                text=("① 作り直す（%d 個）" % nb) if nb else "① 基礎剛体を作る")
    # 物理の布の下の服まで、基礎剛体を太らせる（ユーザー指示 2026-11-27）
    rf = r1.row(align=True)
    rf.enabled = nb > 0
    rf.operator("mmd_pbe.ap_body_fit", text="服まで太らせる", icon="FULLSCREEN_ENTER")
    box = None if not adv else _ap_ui_section(b1, s, "ui_open_body", "体の基礎剛体の設定",
                         "胴 %s" % ("前後左右4本" if (s.ap_body_torso_pair and s.ap_body_torso_quad and not s.ap_body_torso_sideways)
                                    else "左右2本" if (s.ap_body_torso_pair and not s.ap_body_torso_sideways)
                                    else "横向き" if s.ap_body_torso_sideways else "1本"))
    if box is not None:
        _ap_ui_body(box, s, adv)

    # === ② 物理を設置 ==================================================
    b2 = layout.box()
    b2.label(text="② 物理を設置", icon="CHECKMARK" if units else "PHYSICS")
    # プリセット（選ぶと数値も読み込む。↻ で読み込み直し、＋ で新規作成、保存アイコンで上書き、
    # 自作は － で削除、編集した組み込みは ↶ で元の値へ戻す）
    r = b2.row(align=True)
    r.prop(s, "ap_preset", text="")
    r.operator("mmd_pbe.ap_preset", text="", icon="FILE_REFRESH").preset = ""
    r.operator("mmd_pbe.ap_user_preset_save", text="", icon="ADD")
    r.operator("mmd_pbe.ap_user_preset_overwrite", text="", icon="FILE_TICK")
    cur_user = _ap_up_current(s)
    sub = r.row(align=True)
    if cur_user:
        sub.operator("mmd_pbe.ap_user_preset_delete", text="", icon="REMOVE").name = cur_user
    else:
        sub.enabled = _ap_bi_has(_ap_current_key(s))
        sub.operator("mmd_pbe.ap_builtin_preset_reset", text="", icon="LOOP_BACK")
    if adv:
        r.operator("mmd_pbe.ap_user_preset_folder", text="", icon="FILE_FOLDER")
    _ap_ui_style(b2, s)
    # グループ名。空欄なら自動（選んだボーンの表示枠の名前。決まらなければプリセットの名前）
    names = _ap_selected_bone_names(context, arm, s) if arm is not None else []
    # 先ボーンは、設定がオンなら数に入れない（作るときも飛ばす）
    n_saki = 0
    if names and s.ap_skip_saki:
        kept = [nm for nm in names if not _ap_is_saki_bone(arm, nm)]
        n_saki = len(names) - len(kept)
        names = kept
    auto = ""
    if names and not s.ap_unit_name.strip():
        try:
            auto = _ap_unit_auto_name(root, arm, names, s.ap_group)
        except Exception:
            auto = ""
    b2.prop(s, "ap_unit_name", text="グループ名",
            placeholder=("自動: %s" % auto) if auto else "空欄なら自動で付けます")
    # 作る。いま何本選んでいるかをボタンに出す（選んでいないボーンに作らないように）
    r = b2.row(align=True)
    r.scale_y = 1.4
    sub = r.row(align=True)
    sub.enabled = bool(names)
    sub.operator("mmd_pbe.ap_chain_build", icon="BONE_DATA",
                 text=("選択ボーン %d 本に物理を作る" % len(names)) if names else "ボーンを選択してください")
    r.operator("mmd_pbe.ap_run_all", text="", icon="PLAY")
    r = b2.row(align=True)
    r.prop(s, "ap_skip_saki")
    if n_saki:
        r.label(text="選択のうち %d 本を除外" % n_saki, icon="INFO")
    r = b2.row(align=True)
    r.operator("mmd_pbe.ap_frames_build", text="表示枠から作る", icon="GROUP_BONE")
    r.operator("mmd_pbe.ap_frames_split", text="表示枠を分ける", icon="MOD_EXPLODE")

    # === 作ったグループ ================================================
    lst = layout.box()
    lst.label(text="作ったグループ（名前を押すと選んで編集）", icon="OUTLINER")
    # モデルにもとからある剛体（このアドオンで作っていないもの）を、一覧へ取り込む
    n_free, n_adopted = _ap_adopt_counts(root)
    if n_free or n_adopted:
        r = lst.row(align=True)
        sub = r.row(align=True)
        sub.enabled = n_free > 0
        sub.operator("mmd_pbe.ap_adopt", icon="IMPORT",
                     text="既存の剛体を取り込む（未登録 %d 個）" % n_free if n_free else "既存の剛体は取り込み済み")
        if n_adopted:
            r.operator("mmd_pbe.ap_adopt_release", text="取り込みを外す", icon="X")
    unit_names = _ap_units_order(units)         # 重なり順（上の行ほど、上に重なる物理）
    for ui_i, name in enumerate(unit_names):
        e = units[name]
        is_act = (name == active)
        plabel = _ap_group_label(e["preset"])
        text = name if plabel == name else "%s（%s）" % (name, plabel)
        r = lst.row(align=True)
        # 重なり順を変える（▲▼）
        sub = r.row(align=True)
        sub.enabled = ui_i > 0
        op = sub.operator("mmd_pbe.ap_unit_move", text="", icon="TRIA_UP")
        op.unit = name
        op.up = True
        sub = r.row(align=True)
        sub.enabled = ui_i < len(unit_names) - 1
        op = sub.operator("mmd_pbe.ap_unit_move", text="", icon="TRIA_DOWN")
        op.unit = name
        op.up = False
        mm = e.get("mass_mul") or 1.0
        mtxt = "" if abs(mm - 1.0) < 1e-6 else "   質量×%.3g" % mm
        op = r.operator("mmd_pbe.ap_unit_pick", text="%s   剛体 %d / J %d%s" % (text, e["nr"], e["nj"], mtxt),
                        depress=is_act, icon="RADIOBUT_ON" if is_act else "RADIOBUT_OFF", translate=False)
        op.unit = name
        # 質量を倍率で下げる（−）・上げる（＋）
        op = r.operator("mmd_pbe.ap_unit_mass", text="", icon="REMOVE")
        op.unit = name
        op.down = True
        op = r.operator("mmd_pbe.ap_unit_mass", text="", icon="ADD")
        op.unit = name
        op.down = False
        op = r.operator("mmd_pbe.ap_group_select", text="", icon="RESTRICT_SELECT_OFF")
        op.unit = name
        op.kind = "BOTH"
        op = r.operator("mmd_pbe.ap_group_visibility", text="", icon="HIDE_OFF")
        op.unit = name
        op.show = True
        op = r.operator("mmd_pbe.ap_group_visibility", text="", icon="HIDE_ON")
        op.unit = name
        op.show = False
        r.operator("mmd_pbe.ap_unit_rebuild", text="", icon="FILE_REFRESH").unit = name
        r.operator("mmd_pbe.ap_group_delete", text="", icon="TRASH").unit = name
    if not units:
        lst.label(text="まだありません。②で物理を設置すると、ここに並びます", icon="INFO")
    else:
        # 重なり順と質量: 上に重なる物理ほど軽くする
        r = lst.row(align=True)
        r.prop(s, "ap_layer_factor", text="質量の倍率")
        r.operator("mmd_pbe.ap_unit_stack", text="上の行ほど軽くする", icon="SORTSIZE").reset = False
        r.operator("mmd_pbe.ap_unit_stack", text="倍率を戻す", icon="LOOP_BACK").reset = True
    # 体の基礎剛体とガードは、編集の対象ではないので下に分けて出す
    for key in ("BODY", "GUARD"):
        nr, nj = counts.get(key, (0, 0))
        if nr == 0 and nj == 0:
            continue
        r = lst.row(align=True)
        r.label(text="%s   剛体 %d / J %d" % (_ap_group_label(key), nr, nj), icon="BLANK1", translate=False)
        op = r.operator("mmd_pbe.ap_group_select", text="", icon="RESTRICT_SELECT_OFF")
        op.group = key
        op.kind = "BOTH"
        op = r.operator("mmd_pbe.ap_group_visibility", text="", icon="HIDE_OFF")
        op.group = key
        op.show = True
        op = r.operator("mmd_pbe.ap_group_visibility", text="", icon="HIDE_ON")
        op.group = key
        op.show = False
        sub = r.row(align=True)
        sub.enabled = (key == "BODY")
        sub.operator("mmd_pbe.ap_group_rebuild", text="", icon="FILE_REFRESH").group = key
        r.operator("mmd_pbe.ap_group_delete", text="", icon="TRASH").group = key

    # === 選んだグループの編集（選んでいなければ、これから作る物理の設定） =====
    ed = layout.box()
    if active:
        e = units[active]
        cfg = _ap_unit_cfg_parse(e["cfg"])
        r = ed.row(align=True)
        r.label(text="編集中: %s" % active, icon="GREASEPENCIL", translate=False)
        r.operator("mmd_pbe.ap_unit_rename", text="", icon="SORTALPHA").unit = active
        r.operator("mmd_pbe.ap_unit_pick", text="", icon="X").unit = ""
        r = ed.row(align=True)
        r.scale_y = 1.4
        r.prop(s, "ap_live", text="すぐ反映", toggle=True, icon="TIME")
        r.operator("mmd_pbe.ap_unit_rebuild", text="この設定で作り直す", icon="FILE_REFRESH").unit = active
        r.operator("mmd_pbe.ap_unit_apply", text="数値だけ反映", icon="SORTSIZE").unit = active
        r.operator("mmd_pbe.preview_export", text="", icon="HIDE_OFF")
        r = ed.row(align=True)
        r.prop(s, "ap_preset", text="プリセット")
        r.operator("mmd_pbe.ap_preset", text="", icon="FILE_REFRESH").preset = ""
        _ap_ui_style(ed, s)
        if cfg is None:
            ed.label(text="作ったときの記録が無いので、プリセットの値を出しています", icon="INFO")
        else:
            nd, nbuild = _ap_ui_unit_dirty(s, cfg)
            if nd and nbuild:
                ed.label(text="変更 %d 項目。「この設定で作り直す」で反映されます" % nd, icon="ERROR")
            elif nd:
                ed.label(text="変更 %d 項目。「数値だけ反映」でも反映できます" % nd, icon="ERROR")
    else:
        ed.label(text="これから作る物理の設定（一覧で選ぶと、そのグループの設定）", icon="SETTINGS")

    shape_note = _ap_ui_enum_name(s, "ap_shape")
    if s.ap_shape_split > 0:
        shape_note = "%d%s目まで%s・その先%s" % (
            s.ap_shape_split, "列" if s.ap_shape_split_by == "CHAIN" else "段",
            _ap_ui_enum_name(s, "ap_shape_split_shape"), shape_note)
    # 簡易設定は、方式を選んで作るだけ。形・ジョイント・数値・貫通回避の欄は詳細設定に出す
    box = _ap_ui_section(ed, s, "ui_open_shape", "剛体の形", shape_note) if adv else None
    if box is not None:
        _ap_ui_shape(box, s, adv)

    kinds = [w for f, w in ((s.ap_vert_joints, "縦"), (s.ap_side_joints, "横"), (s.ap_diag_joints, "斜め")) if f]
    extra = [w for f, w in ((s.ap_spring_auto, "バネ自動"), (s.ap_hold_gravity, "垂れ止め"),
                            (s.ap_reverse_joints, "逆J")) if f]
    box = None if not adv else _ap_ui_section(ed, s, "ui_open_joint", "向きとジョイント",
                                              "・".join(kinds + extra) or "ジョイントなし")
    if box is not None:
        _ap_ui_joint(box, s, adv)

    box = None if not adv else _ap_ui_section(
        ed, s, "ui_open_grad", "数値（質量・減衰・回転制限・バネ）",
        "質量 %.2g→%.2g・減衰 %.2g" % (s.ap_mass_top, s.ap_mass_bottom, s.ap_ang_damp_top))
    if box is not None:
        _ap_ui_grad(box, s, adv)

    box = None if not adv else _ap_ui_section(ed, s, "ui_open_pen", "貫通回避の設定",
                                              "対象: %s" % _ap_ui_enum_name(s, "ap_pen_scope"))
    if not adv:
        sub = ed.row()
        sub.active = False
        sub.label(text="形・ジョイント・数値の細かい調整は「詳細設定」にあります", icon="INFO")
    if box is not None:
        _ap_ui_pen(box, s, adv)

    # === 確認と仕上げ ==================================================
    fin = layout.box()
    r = fin.row(align=True)
    r.operator("mmd_pbe.preview_export", text="プレビュー", icon="PLAY")
    r.operator("mmd_pbe.ap_assign_groups", text="グループ自動", icon="GROUP")
    # 仕上げのボタンは、選んでいるグループに関係なく、作った物理すべてを直す
    op = r.operator("mmd_pbe.ap_resolve_penetration", text="貫通を直す", icon="MOD_PHYSICS")
    op.scope = "TAGGED"

    box = None if not adv else _ap_ui_section(layout, s, "ui_open_group", "衝突グループと非衝突グループ",
                                              _ap_ui_enum_name(s, "ap_mask_mode"))
    if box is not None:
        _ap_ui_group(box, s, adv, counts)

    box = _ap_ui_section(layout, s, "ui_open_tools", "そのほかの操作", "") if adv else None
    if box is not None:
        box.prop(s, "ui_preset_autoload")
        # 並び順（PMX での番号順）。表示枠の順 → 枠の中はボーンの順
        rs = box.row(align=True)
        rs.prop(s, "ui_sort_by_frame")
        rs.operator("mmd_pbe.ap_sort_physics", text="いま並べる", icon="SORTALPHA")
        box.operator("mmd_pbe.ap_group_tag", icon="PINNED")
        box.operator("mmd_pbe.ap_phys_collections", icon="OUTLINER_COLLECTION")
        box.operator("mmd_pbe.ap_static_mass", icon="MOD_PHYSICS")
        box.operator("mmd_pbe.ap_run_all", icon="PLAY")


class MMDPBE_PT_pmxe_bone(Panel):
    bl_label = "PMXE風エディタ"
    bl_idname = "MMDPBE_PT_pmxe_bone"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.prop(s, "pmxe_mode", expand=True)
        region = getattr(context, "region", None)
        wide = bool(region) and region.width > 560

        if s.pmxe_mode == "VALIDATE":
            layout.label(text="下の「データ検証」「不正ジョイントの検証」を開いてください", icon="INFO")
            return

        if s.pmxe_mode == "AUTOPHYS":
            _draw_autophys(layout, context)
            return

        if s.pmxe_mode == "BONE":
            head = layout.column(align=True)
            # ウェイトの色表示（ケージのウェイトの予定と同じ塗り方。4.267.0）
            rw = head.row(align=True)
            rw.prop(s, "wc_show", toggle=True, icon="MOD_VERTEX_WEIGHT")
            sub = rw.row(align=True)
            sub.active = s.wc_show
            sub.prop(s, "wc_scope", text="")
            sub.prop(s, "wc_wire", toggle=True)
            if len(s.pmxe_bones):
                n_sel = sum(1 for it in s.pmxe_bones if it.select)
                r = head.row(align=True)
                r.label(text="選択 %d / %d" % (n_sel, len(s.pmxe_bones)))
                r.operator("mmd_pbe.pmxe_select_all", text="", icon="CHECKBOX_HLT").mode = "ALL"
                r.operator("mmd_pbe.pmxe_select_all", text="", icon="CHECKBOX_DEHLT").mode = "NONE"
                r.operator("mmd_pbe.pmxe_select_all", text="", icon="ARROW_LEFTRIGHT").mode = "INVERT"
            list_args = ("MMDPBE_UL_pmxe_bones", "", s, "pmxe_bones", s, "pmxe_bone_index")
            draw_fn = _draw_pmxe_bone
        elif s.pmxe_mode == "MORPH":
            head = layout.column(align=True)
            head.prop(s, "auto_bind_on_refresh")
            head.operator("mmd_pbe.morph_apply_template", icon="PRESET")
            head.operator("mmd_pbe.morph_apply_csv", icon="IMPORT")
            head.operator("mmd_pbe.morph_sync_frame", icon="PRESET_NEW")
            if len(s.pmxe_morphs):
                n_sel = sum(1 for it in s.pmxe_morphs if it.select)
                head.label(text="モーフ %d 個（選択 %d）" % (len(s.pmxe_morphs), n_sel))
            list_args = ("MMDPBE_UL_pmxe_morphs", "", s, "pmxe_morphs", s, "pmxe_morph_index")
            draw_fn = _draw_pmxe_morph
        elif s.pmxe_mode == "MATERIAL":
            head = layout.column(align=True)
            if len(s.pmxe_mats):
                n_sel = sum(1 for it in s.pmxe_mats if it.select)
                head.label(text="材質 %d 個（選択 %d）" % (len(s.pmxe_mats), n_sel))
            list_args = ("MMDPBE_UL_pmxe_mats", "", s, "pmxe_mats", s, "pmxe_mat_index")
            draw_fn = _draw_pmxe_material
        else:
            list_args = ("MMDPBE_UL_list", "", s, "items", s, "active_index")
            draw_fn = _draw_pmxe_rigid if s.pmxe_mode == "RIGID" else _draw_pmxe_joint

        show_buttons = True
        if wide:
            split = layout.split(factor=0.34)
            col_list = split.column()
            col_list.template_list(*list_args, rows=24)
            if show_buttons:
                self._buttons(col_list, context)
            col_prop = split.column()
            draw_fn(col_prop, context)
            col_prop.separator()
            if s.pmxe_mode in {"BONE", "RIGID", "JOINT"}:
                col_prop.prop(s, "live_multi_edit")
            col_prop.operator("mmd_pbe.pmxe_apply_selected", icon="PASTEDOWN")
        else:
            layout.template_list(*list_args, rows=10)
            if show_buttons:
                self._buttons(layout, context)
            layout.separator()
            draw_fn(layout, context)
            layout.separator()
            if s.pmxe_mode in {"BONE", "RIGID", "JOINT"}:
                layout.prop(s, "live_multi_edit")
            layout.operator("mmd_pbe.pmxe_apply_selected", icon="PASTEDOWN")

    def _buttons(self, layout, context):
        s = context.scene.mmd_pbe
        if s.pmxe_mode == "MORPH":
            layout.prop(s, "pmxe_add_morph_type", text="追加種別")
        # 一覧の下の操作はアイコンだけ（説明はツールチップ）。一覧の更新もこの行の右端
        r = layout.row(align=True)
        r.operator("mmd_pbe.pmxe_move", text="", icon="TRIA_UP_BAR").direction = "TOP"
        r.operator("mmd_pbe.pmxe_move", text="", icon="TRIA_UP").direction = "UP"
        r.operator("mmd_pbe.pmxe_move", text="", icon="TRIA_DOWN").direction = "DOWN"
        r.operator("mmd_pbe.pmxe_move", text="", icon="TRIA_DOWN_BAR").direction = "BOTTOM"
        r.separator()
        r.operator("mmd_pbe.pmxe_add", text="", icon="ADD")
        r.operator("mmd_pbe.pmxe_remove", text="", icon="REMOVE")
        if s.pmxe_mode == "BONE":
            # ボーンを消すとき、ウェイトを親へ統合して正規化するか（通常の削除にも効く。説明はツールチップ）
            r.prop(s, "bone_del_merge", text="", icon="MOD_VERTEX_WEIGHT")
            r.prop(s, "bone_del_physics", text="", icon="RIGID_BODY")
        r.separator()
        refresh = {"BONE": "mmd_pbe.pmxe_refresh_bones", "MORPH": "mmd_pbe.morph_refresh",
                   "MATERIAL": "mmd_pbe.mat_refresh"}.get(s.pmxe_mode, "mmd_pbe.refresh")
        r.operator(refresh, text="", icon="FILE_REFRESH")


class MMDPBE_PT_overlap(Panel):
    bl_label = "重なり検出（赤表示）"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "RIGID"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.prop(s, "overlap_check", toggle=True, icon="MOD_PHYSICS")
        r = layout.row(align=True)
        r.prop(s, "overlap_checked_only")
        r.prop(s, "overlap_collide_only")
        layout.prop(s, "overlap_interval")
        r = layout.row(align=True)
        r.operator("mmd_pbe.overlap_refresh", text="", icon="FILE_REFRESH")
        r.operator("mmd_pbe.overlap_reset", text="リセット", icon="X")
        layout.label(text="対象は物理／物理＋ボーンのみ", icon="INFO")
        layout.separator()
        if s.list_mode == "RIGID":
            layout.operator("mmd_pbe.show_overlapping", icon="MOD_PHYSICS")
        layout.operator("mmd_pbe.recolor_rigid_mats", icon="COLOR")


class MMDPBE_PT_visibility(Panel):
    bl_label = "表示 / 選択"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        kind = "剛体" if s.list_mode == "RIGID" else "ジョイント"
        # 1) 全表示 / 全非表示
        r = layout.row(align=True)
        r.label(text="%s %d 件" % (kind, len(s.items)))
        op = r.operator("mmd_pbe.visibility", text="", icon="HIDE_OFF"); op.target = "ALL"; op.action = "SHOW"
        op = r.operator("mmd_pbe.visibility", text="", icon="HIDE_ON"); op.target = "ALL"; op.action = "HIDE"
        # 2) 選択・全選択/全解除/反転/表示中
        n_sel = sum(1 for it in s.items if it.select)
        r = layout.row(align=True)
        r.label(text="選択 %d / %d" % (n_sel, len(s.items)))
        r.operator("mmd_pbe.select", text="", icon="CHECKBOX_HLT").action = "SELECT"
        r.operator("mmd_pbe.select", text="", icon="CHECKBOX_DEHLT").action = "DESELECT"
        r.operator("mmd_pbe.select", text="", icon="ARROW_LEFTRIGHT").action = "INVERT"
        r.operator("mmd_pbe.select", text="表示中", icon="HIDE_OFF").action = "VISIBLE"
        # 3) モード別
        if s.list_mode == "RIGID":
            box = layout.box()
            # 押している = そのグループの剛体を表示、外す = 非表示（ボタンは実際の表示状態を映す）
            box.label(text="表示するグループ（複数選択可）")
            r = box.row(align=True)
            for i in range(8):
                r.prop(s, "vis_group", index=i, text=str(i + 1), toggle=True,
                       icon_value=_group_icon_id(i))
            r = box.row(align=True)
            for i in range(8, 16):
                r.prop(s, "vis_group", index=i, text=str(i + 1), toggle=True,
                       icon_value=_group_icon_id(i))
            layout.operator("mmd_pbe.select_related_joints", icon="LINKED")
        else:
            r = layout.row(align=True)
            r.prop(s, "scope", text="")
            r.prop(s, "live_sync", text="", toggle=True, icon="UV_SYNC_SELECT")
            r = layout.row(align=True)
            r.prop(s, "name_filter", text="")
            op = r.operator("mmd_pbe.filter_select", text="", icon="CHECKBOX_HLT"); op.check = True
            op = r.operator("mmd_pbe.filter_select", text="", icon="CHECKBOX_DEHLT"); op.check = False


class MMDPBE_PT_bone(Panel):
    bl_label = "ボーンへ調整（位置・角度）"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "RIGID"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.label(text="位置をボーンへ調整", icon="BONE_DATA")
        r = layout.row(align=True)
        r.prop(s, "bone_anchor", text="")
        # 実行ボタンはアイコンだけ（名前と説明はツールチップ）
        r.operator("mmd_pbe.rigid_to_bone", text="", icon="PLAY")
        layout.label(text="角度をボーンへ調整")
        r = layout.row(align=True)
        r.prop(s, "rot_to_bone_mode", text="")
        r.operator("mmd_pbe.rigid_rot_to_bone", text="", icon="PLAY")


class MMDPBE_PT_bonetools(Panel):
    bl_label = "ボーン作成 / 修正"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "BONE"

    @staticmethod
    def _sec(layout, key, title, icon):
        """折りたためる項目。開閉の状態は Blender が覚える（最初は閉じる）。戻り値は (見出し, 中身 or None)"""
        header, body = layout.panel("mmd_pbe_bonetools_" + key, default_closed=True)
        header.label(text=title, icon=icon)
        return header, body

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe

        # ===== ボーン作成 =====
        layout.label(text="【ボーン作成】", icon="ADD")
        _h, box = self._sec(layout, "ik", "IKボーン作成（選択=複製元）", "CON_KINEMATIC")
        if box:
            box.prop(s, "ik_base_name")
            r = box.row(align=True)
            r.prop(s, "ik_dup_suffix")
            r.prop(s, "ik_ik_suffix")
            r.prop(s, "ik_tip_suffix")
            r = box.row(align=True)
            r.prop(s, "ik_chain")
            r.prop(s, "ik_length")
            r = box.row(align=True)
            r.prop(s, "ik_loop")
            # 単位角はプルダウン（1〜4 rad と度の値）で選ぶ
            r.prop(s, "ik_unit_angle_menu", text="")
            box.prop(s, "ik_use_tail")
            box.prop(s, "ik_add_limit_override")
            box.prop(s, "ik_show_created")
            box.operator("mmd_pbe.create_ik_bones", icon="ADD")
            box.operator("mmd_pbe.selected_to_ik", icon="CON_KINEMATIC")
            # 腕のキャンセルボーン（肩+〜手首+）: 作る → 服を選んでウェイトを移す
            cb = box.box()
            cb.label(text="腕のキャンセルボーン（肩〜手首、ねじりを打ち消す）", icon="BONE_DATA")
            cb.operator("mmd_pbe.arm_cancel_create", icon="ADD")
            cb.operator("mmd_pbe.arm_weights_to_cancel", icon="MOD_VERTEX_WEIGHT")
            cb.label(text="ウェイトを移すのは、選択中のメッシュ（服）だけ", icon="INFO")

        # ---- IK制御スカート: 脚の振りでスカートの1段目を外側へ開く（物理なし）----
        _h, box = self._sec(layout, "ikskirt", "IK制御スカート（脚で開く）", "CON_KINEMATIC")
        if box:
            r = box.row(align=True)
            r.prop(s, "ik_skirt_prefix")
            r.prop(s, "ik_skirt_both_legs", text="前後は両脚", toggle=True)
            r = box.row(align=True)
            r.scale_y = 1.3
            r.operator("mmd_pbe.ik_skirt_build", icon="CON_KINEMATIC")
            r.operator("mmd_pbe.ik_skirt_remove", text="", icon="TRASH")
            box.label(text="スカートの1段目（列ごとの一番上のボーン）を選んで押す", icon="INFO")

        _h, box = self._sec(layout, "tip", "先ボーンを作成", "BONE_DATA")
        if box:
            box.prop(s, "tip_create_hidden")
            op = box.operator("mmd_pbe.create_tip_bones", icon="ADD")
            op.hide_tip = s.tip_create_hidden
            box.label(text="選択ボーンの末端にティップ(表示先=ボーン/空欄)を作成", icon="INFO")

        # ---- 自動ボーン＋ウェイト（試作）: メッシュの編集モードで頂点を選んで使う ----
        _h, box = self._sec(layout, "autobone", "自動ボーン＋ウェイト（試作）", "MOD_ARMATURE")
        if box:
            # プリセット: 読み込み（一覧）・いまの設定を保存・削除
            r = box.row(align=True)
            r.menu("MMDPBE_MT_ab_presets", text=s.ab_preset_last or "プリセット", icon="PRESET")
            r.operator("mmd_pbe.ab_preset_save", text="", icon="ADD")
            r.menu("MMDPBE_MT_ab_presets_delete", text="", icon="TRASH")
            box.row(align=True).prop(s, "ab_mode", expand=True)
            box.prop(s, "ab_name")
            # 番号のつなぎ文字（- _ . など）と、名前の例
            base_nm = (s.ab_name or "").strip() or "物理"
            r = box.row(align=True)
            r.label(text="番号のつなぎ:")
            r.prop(s, "ab_sep", expand=True)
            if s.ab_sep == "CUSTOM":
                r.prop(s, "ab_sep_custom", text="")
            r = box.row(align=True)
            r.prop(s, "ab_sep_base")
            r.label(text="例: " + _ab_name(base_nm, 0, 1, False, _ab_naming(s), (1, _ab_naming(s)[4] + "L") if s.ab_lr else None))
            # 接尾詞の L/R（チェーンは対象外）。真ん中の列（列数が奇数のスカートの正面など）の扱い
            if s.ab_mode != "CHAIN":
                r = box.row(align=True)
                r.prop(s, "ab_lr", toggle=True)
                sub = r.row(align=True)
                sub.active = s.ab_lr
                sub.prop(s, "ab_lr_center", text="真ん中")
            # 作ったボーンの入れ先（空なら「名前」と同じ。無ければ作る）
            r = box.row(align=True)
            r.prop(s, "ab_add_frame", text="表示枠")
            sub = r.row(align=True)
            sub.active = s.ab_add_frame
            sub.prop(s, "ab_frame", text="", placeholder=base_nm)
            r = box.row(align=True)
            r.prop(s, "ab_add_group", text="グループ")
            sub = r.row(align=True)
            sub.active = s.ab_add_group
            sub.prop(s, "ab_group", text="", placeholder=base_nm)
            arm = _pmxe_armature(context)
            chain_mode = s.ab_mode == "CHAIN"
            if arm is not None:
                box.prop_search(s, "ab_parent", arm.data, "bones", text="親（始点側）" if chain_mode else "親ボーン")
                if chain_mode:
                    box.prop_search(s, "ab_parent_b", arm.data, "bones", text="親（終点側）")
                if s.ab_mode == "STRAND":
                    sub = box.row()
                    sub.active = s.ab_parent not in arm.data.bones      # 親ボーンを指定しているときは使わない
                    sub.prop(s, "ab_parent_touch")
                elif s.ab_mode == "CLOTH":
                    sub = box.row()
                    sub.active = s.ab_parent not in arm.data.bones      # 親ボーンを指定しているときは使わない
                    sub.prop(s, "ab_cloth_touch")
                    box.prop(s, "ab_cloth_branch")
            else:
                box.prop(s, "ab_parent")
                if chain_mode:
                    box.prop(s, "ab_parent_b")
            r = box.row(align=True)
            if s.ab_mode in ("SKIRT", "CLOTH"):
                r.prop(s, "ab_cols")
            r.prop(s, "ab_rows", text="全部の本数" if chain_mode else "段数")
            if chain_mode:
                r.prop(s, "ab_chain_meet")
            if s.ab_mode in ("SKIRT", "CLOTH"):
                box.prop(s, "ab_cage_smooth", slider=True)
                box.prop(s, "ab_cage_fit")
                # ケージを左右対称に作る（自動 / 強制）。アクセサリーで片側だけ形が違うときは強制にする
                box.prop(s, "ab_cage_mirror")
            if s.ab_mode == "SKIRT":
                box.prop(s, "ab_skirt_open")
                box.prop(s, "ab_skirt_split")
            if not chain_mode:
                # 先ボーン（作るか、段の続きの名前の普通のボーンにするか）
                r = box.row(align=True)
                r.prop(s, "ab_tip", toggle=True)
                sub = r.row(align=True)
                sub.active = s.ab_tip
                sub.prop(s, "ab_tip_numbered", toggle=True)
            if s.ab_rows == 0:
                # 布は布用の値（既定 2.6%）、ほかの形は共通の値
                box.prop(s, "ab_len_pct_cloth" if s.ab_mode == "CLOTH" else "ab_len_pct")
            if chain_mode:
                r = box.row(align=True)
                r.prop(s, "ab_chain_rigid")
                r.prop(s, "ab_merge_pct", text="つなぐ距離%")
            if s.ab_mode == "STRAND":
                box.prop(s, "ab_root")
                r = box.row(align=True)
                r.prop(s, "ab_merge")
                sub = r.row(align=True)
                sub.active = s.ab_merge
                sub.prop(s, "ab_merge_pct", text="距離%")
            if s.ab_mode in ("SKIRT", "CLOTH"):
                # 物理の開始位置（太ももの剛体の上面より上から）
                box.prop(s, "ab_start_extend")
                # 面のウェイトは、段と列の境目のまわりだけぼかす（内側は 100%）
                box.prop(s, "ab_weight_band")
                if s.ab_mode == "CLOTH":
                    box.prop(s, "ab_weight_mode")
                box.prop(s, "ab_snap_surface")
                box.prop(s, "ab_align_roll")
            box.prop(s, "ab_blend")
            sub = box.row()
            sub.active = s.ab_blend > 0.0
            sub.prop(s, "ab_keep_root")
            ao = context.active_object
            is_cage = ao is not None and ao.type == "MESH" and bool(ao.get("mmd_pbe_cage"))
            # ケージやそのハンドルを選んでいる間は、モデルのメッシュ向けのボタンを出さない
            is_tool = _ab_cage_from(ao) is not None
            if ao is not None and ao.type == "MESH" and not is_tool:
                box.operator("mmd_pbe.auto_bones", icon="ADD")
            elif not is_tool:
                box.label(text="メッシュの編集モードで頂点を選んでください", icon="INFO")
            # ケージ（ワイヤー）: 関節の位置を自分で決めてから作る
            cb = box.box()
            curve_mode = chain_mode or s.ab_mode == "STRAND"       # 房もチェーンと同じベジエカーブのケージ
            cb.label(text="ケージ（ベジエカーブ）で位置を決める" if curve_mode else
                     ("ケージ（板）で位置を決める" if s.ab_mode == "CLOTH" else "ケージ（ワイヤー）で位置を決める"),
                     icon="CURVE_BEZCURVE" if curve_mode else "MESH_GRID")
            r = cb.row()
            # メッシュを選んでいるとき（選んだ頂点から作る）か、ケージ・ハンドルを選んでいるとき（そのケージを作り直す）に押せる
            r.enabled = ao is not None and ao.type == "MESH" or is_tool
            # 同じ名前のケージがあるか、ケージを選んでいるなら「作り直す」（押すと、そのケージを消して作り直す）
            redo = is_tool or _ab_existing_cage(s, _pmxe_armature(context)) is not None
            r.operator("mmd_pbe.cage_create", text="ケージを作り直す" if redo else "ケージを作る",
                       icon="FILE_REFRESH" if redo else "ADD")
            r = cb.row(align=True)
            r.prop(s, "ab_cage", text="ケージ")
            # ケージとケージを作ったモデルだけをローカル表示にする（ローカル表示中は押した状態で表示し、押すと戻る）
            sub = r.row(align=True)
            sub.enabled = bool(s.ab_cage) or _ab_cage_from(ao) is not None or bool(
                context.space_data is not None and getattr(context.space_data, "local_view", None))
            sub.operator("mmd_pbe.cage_local_view", text="", icon="ZOOM_SELECTED",
                         depress=bool(context.space_data is not None and getattr(context.space_data, "local_view", None)))
            if is_cage:
                r = cb.row(align=True)
                r.enabled = ao.mode == "EDIT"
                r.operator("mmd_pbe.cage_root", text="選択を根元に", icon="PINNED").add = True
                r.operator("mmd_pbe.cage_root", text="根元から外す", icon="UNPINNED").add = False
            # ハンドル: ケージ全体を少ない点で変形する（頂点を 1 つずつ直さなくてよい）
            cage_o = _ab_cage_from(ao) or s.ab_cage or _ab_last_cage(context.scene)    # 隠れていても、最後に触ったケージ
            if curve_mode and not _ab_is_curve(cage_o):
                cb.prop(s, "ab_chain_ctrl")         # これから作るカーブの点の数
            is_chain_cage = _ab_is_chain(cage_o)
            if _ab_is_strand_curve(cage_o):
                # 房のケージ: 房ごとのカーブ。点とハンドルを動かして形を決める（ボーンの本数は「段数」）
                nt = int(cage_o.get("ntargets", 1))
                try:
                    n_sp = len(cage_o.data.splines)
                except Exception:
                    n_sp = 0
                cb.label(text="房のカーブ: %d 本（始点が根元）%s" % (n_sp, (" / 対象 %d 個" % nt) if nt > 1 else ""),
                         icon="INFO")
                r = cb.row(align=True)
                r.operator("mmd_pbe.cage_handle", text="カーブを編集", icon="CURVE_BEZCURVE")
                if _ab_guard_on(context.scene):
                    r = cb.row(align=True)
                    r.label(text="操作中: ほかは選択不可", icon="RESTRICT_SELECT_ON")
                    r.operator("mmd_pbe.cage_handle_end", text="カーブの操作を終える", icon="LOOP_BACK")
            elif is_chain_cage:
                # チェーンのケージ: カーブの点とハンドルを動かして形を決める。ボーンの位置は表示がその場で付いてくる
                nt = int(cage_o.get("ntargets", 1))
                cb.label(text="チェーン: 始点側 ＋ 終点側 %d 本で合流%s" % (
                    s.ab_chain_meet, (" / 対象 %d 個" % nt) if nt > 1 else ""), icon="INFO")
                r = cb.row(align=True)
                r.operator("mmd_pbe.cage_handle", text="カーブを編集", icon="CURVE_BEZCURVE")
                r.operator("mmd_pbe.chain_flip", icon="ARROW_LEFTRIGHT")
                if _ab_guard_on(context.scene):
                    # カーブを選んでいる間は、ほかのオブジェクトを選択できなくしている（細い線なので、ずれると下のメッシュが選ばれる）
                    r = cb.row(align=True)
                    r.label(text="操作中: ほかは選択不可", icon="RESTRICT_SELECT_ON")
                    r.operator("mmd_pbe.cage_handle_end", text="カーブの操作を終える", icon="LOOP_BACK")
            elif cage_o is not None:
                # 作ったあとでも、ケージを選んでいる間は上の「列数」「段数」で格子を作り直せる
                cnt = _ab_cage_counts(cage_o)
                if cnt:
                    r = cb.row(align=True)
                    nt = int(cage_o.get("ntargets", 1))
                    r.label(text="いまのケージ: %d 列 × %d 段%s" % (cnt + ((" / 対象 %d 個" % nt) if nt > 1 else "",)),
                            icon="INFO")
                    # 欄の数とケージの数が違うときだけ、合わせるボタンを出す（欄を動かせば、その場でも変わる）
                    lines_only = len(cage_o.data.polygons) == 0
                    if (not lines_only and s.ab_cols != cnt[0]) or (s.ab_rows > 0 and s.ab_rows != cnt[1]):
                        r.operator("mmd_pbe.cage_regrid", icon="FILE_REFRESH",
                                   text="%s 列 × %d 段にする" % ("%d" % (cnt[0] if lines_only else s.ab_cols),
                                                              s.ab_rows if s.ab_rows > 0 else cnt[1]))
                if is_tool and _AB_GRID_MSG[0]:
                    cb.label(text=_AB_GRID_MSG[0], icon="ERROR")
                # ミラー編集: 片側を動かすと反対側も動く（押すとケージを左右対称にそろえてから X ミラーを入れる）
                r = cb.row(align=True)
                r.operator("mmd_pbe.cage_mirror", icon="MOD_MIRROR", depress=bool(cage_o.data.use_mirror_x))
                has_handle = _ab_handle_of(cage_o) is not None
                r = cb.row(align=True)
                r.operator("mmd_pbe.cage_handle", icon="MOD_LATTICE")
                sub = r.row(align=True)
                sub.enabled = has_handle
                sub.operator("mmd_pbe.cage_handle_apply", icon="CHECKMARK")
                if not has_handle:
                    r = cb.row(align=True)
                    if cage_o.get("branching"):
                        pass                            # 枝分かれ: 制御点は列ごとに 1 列で決まり（段の数だけ選べる）
                    elif len(cage_o.data.polygons):
                        r.prop(s, "ab_handle_cols")     # 輪のケージ: ケージの上の制御点
                    else:
                        r.prop(s, "ab_handle_uv")       # 線のケージ: 箱のハンドル
                    r.prop(s, "ab_handle_w")
                hd_o = _ab_handle_of(cage_o)
                if hd_o is not None and _ab_guard_on(context.scene):
                    # ハンドルを選んでいる間は、ほかのオブジェクトを選択できなくしている
                    r = cb.row(align=True)
                    r.label(text="操作中: ほかは選択不可", icon="RESTRICT_SELECT_ON")
                    r.operator("mmd_pbe.cage_handle_end", icon="LOOP_BACK")
                if _ab_is_points(hd_o):
                    if not _ab_points_ok(cage_o, hd_o):
                        cb.label(text="形が変わりました。「ハンドルで変形」で作り直せます", icon="ERROR")
                    # 点だけなので、輪や列をまとめて選ぶボタンを用意する
                    r = cb.row(align=True)
                    r.enabled = ao == hd_o and ao.mode == "EDIT"
                    r.label(text="制御点を選択:")
                    r.operator("mmd_pbe.cage_handle_select", text="輪").mode = "RING"
                    r.operator("mmd_pbe.cage_handle_select", text="列").mode = "COLUMN"
                    r.operator("mmd_pbe.cage_handle_select", text="すべて").mode = "ALL"
            r = cb.row(align=True)
            r.label(text="表示:")
            r.prop(s, "ab_preview", text="ボーン", toggle=True, icon="BONE_DATA")
            r.prop(s, "ab_weight_preview", text="ウェイト", toggle=True, icon="MOD_VERTEX_WEIGHT")
            r.prop(s, "ab_cage_color", text="ケージ", toggle=True, icon="MESH_GRID")
            r = cb.row(align=True)
            r.active = s.ab_cage_color
            r.prop(s, "ab_cage_wire_width")
            r.prop(s, "ab_handle_point_size")
            if not is_chain_cage and not chain_mode:
                cb.prop(s, "ab_cage_mix")
            r = cb.row()
            r.enabled = cage_o is not None
            r.operator("mmd_pbe.cage_build", icon="BONE_DATA")
            # ボーンを作り終えたら、ケージとハンドルを片づける
            r = cb.row(align=True)
            sub = r.row(align=True)
            sub.enabled = cage_o is not None
            sub.operator("mmd_pbe.cage_delete", icon="TRASH").all = False
            r.operator("mmd_pbe.cage_delete", text="すべてのケージを削除", icon="TRASH").all = True

        # ---- 準標準ボーン ----
        head, box = self._sec(layout, "ssb", "準標準ボーン", "OUTLINER_OB_ARMATURE")
        if box:
            # 元になる標準ボーンだけのモデルを追加する（ボーンの無いところから始めるとき）
            box.operator("mmd_pbe.std_bones_add", icon="ARMATURE_DATA")
            r = box.row(align=True)
            r.operator("mmd_pbe.ssb_select_all", text="全選択")
            col = box.column(align=True)
            col.prop(s, "ssb_root")
            col.prop(s, "ssb_arm_twist")
            sub = col.row(align=True)
            sub.separator(factor=2.0)
            sub.active = s.ssb_arm_twist or s.ssb_wrist_twist
            sub.prop(s, "ssb_arm_twist_axis")
            col.prop(s, "ssb_wrist_twist")
            col.prop(s, "ssb_upper2")
            col.prop(s, "ssb_groove")
            col.prop(s, "ssb_waist")
            col.prop(s, "ssb_leg_ik_parent")
            col.prop(s, "ssb_control_center")
            col.prop(s, "ssb_toe_ex")
            sub = col.row(align=True)
            sub.separator(factor=2.0)
            sub.active = s.ssb_toe_ex
            sub.prop(s, "ssb_leg_d_control")
            col.prop(s, "ssb_dummy")
            col.prop(s, "ssb_shoulder_cancel")
            col.prop(s, "ssb_thumb0")
            sub = col.row(align=True)
            sub.separator(factor=2.0)
            sub.active = s.ssb_thumb0
            sub.prop(s, "ssb_thumb0_axis")
            col.separator()
            col.prop(s, "ssb_auto_frame")
            col.prop(s, "ssb_replace_weights")
            box.operator("mmd_pbe.ssb_create", icon="ADD")
            box.operator("mmd_pbe.ssb_replace_weights", icon="MOD_VERTEX_WEIGHT")
            box.label(text="* 付きはウェイト置換の対象。既にあるボーンは飛ばす", icon="INFO")

        # ===== ボーン修正 =====
        layout.separator()
        layout.label(text="【ボーン修正】", icon="MODIFIER")
        _h, box = self._sec(layout, "mmd", "MMDボーン化（細分化・複製で増えたボーン）", "BONE_DATA")
        if box:
            box.operator("mmd_pbe.setup_mmd_bones", icon="CHECKMARK")
            box.label(text="bone_id付与・name_j補完で一覧/mmd_toolsに反映", icon="INFO")

        _h, box = self._sec(layout, "sym", "左右対称化（選択ボーンが基準）", "MOD_MIRROR")
        if box:
            box.prop(s, "sym_direction", text="方向")
            r = box.row(align=True)
            r.prop(s, "bone_sym_pos", toggle=True)
            r.prop(s, "bone_sym_roll", toggle=True)
            r.prop(s, "bone_sym_mmd", toggle=True)
            r.prop(s, "bone_sym_ik", toggle=True)
            r.separator()
            r.operator("mmd_pbe.bone_symmetrize", text="", icon="PLAY")

        _h, box = self._sec(layout, "csv", "CSVからボーン入れ替え", "IMPORT")
        if box:
            box.operator("mmd_pbe.import_bones_csv", icon="BONE_DATA")
            box.label(text="CSVに追加=追加 / 同名=位置等を更新 / CSVに無い実ボーン=削除", icon="INFO")
            box.label(text="shadow/dummyは保持。まずプレビューで件数確認", icon="BLANK1")

        _h, box = self._sec(layout, "order", "MMDボーン順序（テキスト指定）", "SORTSIZE")
        if box:
            box.prop(s, "bone_order_path", text="")
            r = box.row(align=True)
            r.operator("mmd_pbe.bone_order_export", text="書き出し", icon="EXPORT")
            r.operator("mmd_pbe.bone_order_apply", text="適用", icon="IMPORT")

        _h, box = self._sec(layout, "deform", "変形階層の補正（MMDの計算順）", "SORTBYEXT")
        if box:
            box.prop(s, "deform_order_whole")
            box.operator("mmd_pbe.fix_deform_order", icon="CHECKMARK")
            col = box.column(align=True)
            col.scale_y = 0.8
            col.label(text="子≧親・付与先≧付与親・IK≧リンク", icon="INFO")
            col.label(text="回転付与ボーンが親のIKは親+1", icon="BLANK1")
            col.label(text="IKリンクから付与を受けるボーンはIK以上", icon="BLANK1")

        _h, box = self._sec(layout, "connect", "表示先ボーンで接続", "LINKED")
        if box:
            box.operator("mmd_pbe.connect_by_display", icon="CONSTRAINT_BONE")
            box.label(text="表示先=ボーンの接続先(子)を use_connect で接続", icon="INFO")

        _h, box = self._sec(layout, "twistaxis", "捩りボーンの軸を直す", "CON_ROTLIKE")
        if box:
            box.operator("mmd_pbe.twist_axis_fix", icon="CHECKMARK")
            col = box.column(align=True)
            col.scale_y = 0.8
            col.label(text="腕捩=腕→ひじ、手捩=ひじ→手首 の向きへ", icon="INFO")
            col.label(text="ずれが 5° を超える軸制限だけ直す（位置は変えない）", icon="BLANK1")
            col.label(text="MMDで手首をひねると手が上下に振れるモデル向け", icon="BLANK1")


class MMDPBE_PT_display(Panel):
    bl_label = "表示パネル / 表示枠"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "BONE"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            layout.label(text="MMDモデルが見つかりません", icon="INFO")
            return
        mr = root.mmd_root
        layout.label(text="表示枠", icon="GROUP")
        row = layout.row()
        row.template_list("MMDPBE_UL_frames", "", mr, "display_item_frames",
                          mr, "active_display_item_frame", rows=5)
        col = row.column(align=True)
        col.operator("mmd_pbe.frame_add", text="", icon="ADD")
        col.operator("mmd_pbe.frame_remove", text="", icon="REMOVE")
        col.separator()
        col.operator("mmd_pbe.frame_move", text="", icon="TRIA_UP_BAR").direction = "TOP"
        col.operator("mmd_pbe.frame_move", text="", icon="TRIA_UP").direction = "UP"
        col.operator("mmd_pbe.frame_move", text="", icon="TRIA_DOWN").direction = "DOWN"
        col.operator("mmd_pbe.frame_move", text="", icon="TRIA_DOWN_BAR").direction = "BOTTOM"
        fi = mr.active_display_item_frame
        frames = mr.display_item_frames
        if 0 <= fi < len(frames):
            fr = frames[fi]
            layout.label(text="枠『%s』の項目" % fr.name)
            row = layout.row()
            row.template_list("MMDPBE_UL_frame_items", "", fr, "data",
                              fr, "active_item", rows=6)
            col = row.column(align=True)
            col.operator("mmd_pbe.bone_to_frame", text="", icon="BONE_DATA")
            col.operator("mmd_pbe.frame_item_remove", text="", icon="X")
            col.separator()
            col.operator("mmd_pbe.frame_item_move", text="", icon="TRIA_UP_BAR").direction = "TOP"
            col.operator("mmd_pbe.frame_item_move", text="", icon="TRIA_UP").direction = "UP"
            col.operator("mmd_pbe.frame_item_move", text="", icon="TRIA_DOWN").direction = "DOWN"
            col.operator("mmd_pbe.frame_item_move", text="", icon="TRIA_DOWN_BAR").direction = "BOTTOM"
        layout.separator()
        layout.operator("mmd_pbe.bone_to_frame", icon="PLUS")
        box = layout.box()
        box.label(text="標準・準標準ボーンの整理", icon="GROUP")
        box.prop(s, "bone_frame_csv_path", text="CSV")
        box.operator("mmd_pbe.organize_std_bones", icon="SORTSIZE")


class MMDPBE_PT_phys_sym(Panel):
    bl_label = "左右作成 / 対称化"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        kind = "剛体" if s.pmxe_mode == "RIGID" else "ジョイント"
        # 方向は選んだ側で決まり、反対側が無ければ作る。対応は名前→位置の順に自動で探す
        layout.label(text="選んだ%sを反対側へ写す（無ければ作る）" % kind, icon="MOD_MIRROR")
        r = layout.row(align=True)
        r.prop(s, "sym_scope", text="")
        op = r.operator("mmd_pbe.symmetrize", text="左右対称化", icon="MOD_MIRROR")
        op.group_mode = "INCLUDE"
        if s.pmxe_mode == "RIGID":
            gbox = layout.box()
            gbox.label(text="グループを分けて対称化", icon="GROUP")
            gbox.operator("mmd_pbe.symmetrize", text="グループ関連以外を対称化").group_mode = "EXCLUDE"
            gbox.operator("mmd_pbe.symmetrize", text="グループ関連のみを対称化").group_mode = "ONLY"
            gbox.label(text="※「以外」=位置/物理など / 「のみ」=グループ番号・非衝突グループ",
                       icon="INFO")


class MMDPBE_PT_color_tools(Panel):
    bl_label = "カラー変換（エッジ）"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "MATERIAL"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.prop(s, "ct_apply_scope", text="対象")
        box = layout.box()
        box.label(text="エッジカラー修正", icon="OUTLINER_DATA_GREASEPENCIL")
        box.prop(s, "ct_edge_srgb", text="Blender上 (sRGB)")
        box.operator("mmd_pbe.edge_to_linear", icon="FORWARD")
        box.prop(s, "ct_edge_linear", text="MMD用 (Linear)")
        box.operator("mmd_pbe.edge_to_srgb", icon="BACK")
        box.separator(factor=0.5)
        box.operator("mmd_pbe.edge_get_from_mat", icon="EYEDROPPER")
        box.prop(s, "ct_use_linear_apply")
        box.operator("mmd_pbe.edge_apply", icon="CHECKMARK")


class MMDPBE_PT_morph_split(Panel):
    bl_label = "左右分割モーフ作成"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "MORPH"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.label(text="口/目/眉モーフを左右(±X)で分割", icon="MOD_MIRROR")
        layout.label(text="※リストで選択した頂点モーフのみが対象")
        layout.prop(s, "split_affix_pos", expand=True)
        r = layout.row(align=True)
        r.prop(s, "split_suffix_l")
        r.prop(s, "split_suffix_r")
        layout.prop(s, "split_apply_mirror")
        layout.label(text="まばたき→ウィンク２/ｳｨﾝｸ２右、笑い→ウィンク/ウィンク右")
        layout.operator("mmd_pbe.morph_split_lr", icon="MOD_MIRROR")


class MMDPBE_PT_matmorph(Panel):
    bl_label = "材質モーフ作成"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "MORPH"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        sel = [it.name for it in s.pmxe_mats if it.select]
        # 対象の材質をここで選べるよう、材質タブと同じ一覧を出す（クリック=単独 / Ctrl=追加・解除 / Shift=範囲）
        r = layout.row(align=True)
        r.label(text="対象の材質: %d 個選択中" % len(sel), icon="MATERIAL")
        r.operator("mmd_pbe.mat_refresh", text="", icon="FILE_REFRESH")
        if len(s.pmxe_mats):
            layout.template_list("MMDPBE_UL_pmxe_mats", "matmorph", s, "pmxe_mats", s, "pmxe_mat_index", rows=6)
        else:
            layout.label(text="材質一覧が空です（右上の更新ボタンで読み込む）", icon="INFO")
        layout.label(text="プリセット（選択材質に作成）")
        row = layout.row(align=True)
        row.operator("mmd_pbe.matmorph_preset", text="AL").preset = "AL"
        row.operator("mmd_pbe.matmorph_preset", text="透明").preset = "TRANSPARENT"
        row.operator("mmd_pbe.matmorph_preset", text="不透明").preset = "OPAQUE"
        layout.separator()
        box = layout.box()
        box.label(text="手動設定", icon="TOOL_SETTINGS")
        box.prop(s, "mm_morph_name")
        box.prop(s, "mm_offset_type", expand=True)
        col = box.column(align=True)
        col.prop(s, "mm_diffuse")
        col.prop(s, "mm_specular")
        col.prop(s, "mm_shininess")
        col.prop(s, "mm_ambient")
        col.prop(s, "mm_edge_color")
        col.prop(s, "mm_edge_weight")
        box.operator("mmd_pbe.matmorph_create", icon="ADD")


class MMDPBE_PT_mat_order(Panel):
    bl_label = "材質順オブジェクト"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "MATERIAL"

    def draw(self, context):
        layout = self.layout
        layout.label(text="一覧順で '!_mmd_material_order' を作成", icon="SORTSIZE")
        layout.label(text="上半身2に極小作成・mat_moveで頭上展開・100%ウェイト")
        layout.operator("mmd_pbe.create_mat_order_obj", icon="MESH_GRID")


class MMDPBE_PT_order(Panel):
    bl_label = "順序リスト / グラデーション / 接続生成"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.label(text="順序リスト（接続・グラデーション用）", icon="LINENUMBERS_ON")
        r = layout.row(align=True)
        r.operator("mmd_pbe.con_get", text="取得", icon="IMPORT")
        r.operator("mmd_pbe.con_add", text="", icon="ADD")
        r.operator("mmd_pbe.con_clear", text="", icon="TRASH")
        row = layout.row()
        row.template_list("MMDPBE_UL_con", "", s, "con_items", s, "con_active_index", rows=5)
        c = row.column(align=True)
        c.operator("mmd_pbe.con_move", text="", icon="TRIA_UP").direction = "UP"
        c.operator("mmd_pbe.con_move", text="", icon="TRIA_DOWN").direction = "DOWN"
        c.separator()
        c.operator("mmd_pbe.con_remove", text="", icon="X")

        gbox = layout.box()
        gbox.label(text="グラデーション設定（先頭→末尾で補間）", icon="IPO_EASE_IN_OUT")
        # 自動物理の「数値」と同じ値を使う（項目ごとに 先頭・末尾 を並べ、チェックした項目だけ変える）。
        # プリセットも自動物理と共有。選ぶと数値が読み込まれ、自動物理の欄にも反映される
        r = gbox.row(align=True)
        r.prop(s, "ap_preset", text="プリセット")
        r.operator("mmd_pbe.ap_preset", text="", icon="FILE_REFRESH").preset = ""
        if s.list_mode == "RIGID":
            col = gbox.column(align=True)
            col.prop(s, "ap_grad_mass")
            sub = col.row(align=True)
            sub.active = s.ap_grad_mass
            sub.prop(s, "ap_mass_top", text="質量 先頭")
            sub.prop(s, "ap_mass_bottom", text="末尾")
            col.prop(s, "ap_grad_damp")
            sub = col.column(align=True)
            sub.active = s.ap_grad_damp
            for top, bot, lab in (("ap_lin_damp_top", "ap_lin_damp_bottom", "移動減衰"),
                                  ("ap_ang_damp_top", "ap_ang_damp_bottom", "回転減衰"),
                                  ("ap_friction", "ap_friction_bottom", "摩擦"),
                                  ("ap_rest_top", "ap_rest_bottom", "反発")):
                rr = sub.row(align=True)
                rr.prop(s, top, text="%s 先頭" % lab)
                rr.prop(s, bot, text="末尾")
        else:
            gbox.row(align=True).prop(s, "ap_joint_edit", expand=True)
            pre = {"S": "s_", "D": "d_"}.get(s.ap_joint_edit, "")
            kname = {"V": "縦", "S": "横", "D": "斜め"}[s.ap_joint_edit]
            for flag, word, lo, hi in (("ap_grad_ang", "回転制限", "ang_lower", "ang_upper"),
                                       ("ap_grad_lin", "移動制限", "lin_lower", "lin_upper"),
                                       ("ap_grad_spring", "バネ", "spring_lin", "spring_ang")):
                gbox.prop(s, flag)
                sub = gbox.column(align=True)
                sub.active = getattr(s, flag)
                sr = sub.split(factor=0.5, align=True)
                c1 = sr.column(align=True)
                c1.label(text="%s %s 先頭" % (kname, word))
                c1.prop(s, "ap_%s%s_top" % (pre, lo), text="")
                c1.prop(s, "ap_%s%s_top" % (pre, hi), text="")
                c2 = sr.column(align=True)
                c2.label(text="末尾")
                c2.prop(s, "ap_%s%s_bottom" % (pre, lo), text="")
                c2.prop(s, "ap_%s%s_bottom" % (pre, hi), text="")
        gbox.operator("mmd_pbe.gradient", text="順序リストに適用", icon="CHECKMARK")
        gbox.separator()
        # 項目の名前そのものを実行ボタンにする
        gbox.operator("mmd_pbe.gradient_by_name", text="選択を名前順で直接設定（順序リスト不要）", icon="SORTALPHA")
        sel_sorted = _grad_selected_sorted(context)
        if sel_sorted:
            head = _grad_disp_name(sel_sorted[0])
            tail = _grad_disp_name(sel_sorted[-1])
            gbox.label(text="%d件  先頭:%s 〜 末尾:%s" % (len(sel_sorted), head, tail))
        else:
            gbox.label(text="チェック／ビュー選択された対象がありません", icon="INFO")

        if s.list_mode == "RIGID":
            layout.separator()
            cbox = layout.box()
            cbox.label(text="接続ジョイント生成（上のリスト順に連結）", icon="LINKED")
            r = cbox.row(align=True)
            r.prop(s, "con_order", expand=True)
            cbox.prop(s, "con_loop")
            cbox.prop(s, "con_prefix")
            cbox.operator("mmd_pbe.connect_joints", icon="PLUS")


class MMDPBE_PT_align(Panel):
    bl_label = "ジョイントを接続剛体へ整列"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "JOINT"

    def draw(self, context):
        layout = self.layout
        r = layout.row(align=True)
        r.operator("mmd_pbe.joint_align", text="回転→A").mode = "ROT_A"
        r.operator("mmd_pbe.joint_align", text="回転→B").mode = "ROT_B"
        r = layout.row(align=True)
        r.operator("mmd_pbe.joint_align", text="位置→A").mode = "LOC_A"
        r.operator("mmd_pbe.joint_align", text="位置→B").mode = "LOC_B"
        r.operator("mmd_pbe.joint_align", text="位置→中点").mode = "LOC_MID"


class MMDPBE_PT_validate(Panel):
    bl_label = "不正ジョイントの検証"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_parent_id = "MMDPBE_PT_pmxe_bone"
    bl_order = 1
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        # 「確認」タブと「ジョイント」タブの両方に出す
        return context.scene.mmd_pbe.pmxe_mode in {"VALIDATE", "JOINT"}

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.operator("mmd_pbe.list_invalid_joints", icon="ZOOM_SELECTED")
        layout.operator("mmd_pbe.ap_heal_joints", icon="LINKED")
        if len(s.inv_items):
            layout.label(text="不正ジョイント %d 件（選ぶとビューで選択）:" % len(s.inv_items))
            layout.template_list("MMDPBE_UL_inv", "", s, "inv_items", s, "inv_active_index", rows=5)


class MMDPBE_PT_collect(Panel):
    bl_label = "剛体・ジョイントの収集"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        layout.label(text="mmd_tools標準構成へ整理して一覧を更新", icon="FILE_REFRESH")
        layout.operator("mmd_pbe.collect_phys", icon="GROUP")
        col = layout.column(align=True)
        col.scale_y = 0.8
        col.label(text="・rigidbodies/joints エンプティ配下へ再整理", icon="DOT")
        col.label(text="・削除済みゴーストや取り違えの解消", icon="DOT")
        col.label(text="・孤立(0/00)剛体/Jointを掃除し再作成の重複を防止", icon="DOT")


class MMDPBE_PT_io(Panel):
    bl_label = "CSV入出力 / 生成"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.label(text="PMXE CSV 入出力", icon="FILE")
        row = layout.row(align=True)
        row.operator("mmd_pbe.import_csv_physics", text="物理を取り込み", icon="IMPORT")
        row.operator("mmd_pbe.export_csv", text="物理を書き出し", icon="EXPORT")
        layout.label(text="並べ替え（%s）" % ("剛体" if s.list_mode == "RIGID" else "ジョイント"))
        row = layout.row(align=True)
        row.operator("mmd_pbe.export_order_csv", text="順序CSV書出", icon="EXPORT")
        row.operator("mmd_pbe.import_order_csv", text="順序CSVで並替", icon="IMPORT")
        layout.separator()
        layout.label(text="mmd_toolsで生成して連番末尾へ追加", icon="ADD")
        row = layout.row(align=True)
        row.operator("mmd_pbe.add_rigid_mmd", text="剛体(選択ボーン)")
        row.operator("mmd_pbe.add_joint_mmd", text="ジョイント(選択剛体)")


class MMDPBE_PT_rename(Panel):
    bl_label = "名前を一括変更"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        layout.label(text="チェック項目の名前を変更", icon="SORTALPHA")
        layout.prop(s, "rn_mode", text="")
        if s.rn_mode == "REPLACE":
            layout.prop(s, "rn_search")
            layout.prop(s, "rn_replace")
        elif s.rn_mode in {"PREFIX", "SUFFIX"}:
            layout.prop(s, "rn_affix")
        else:
            layout.prop(s, "rn_base")
            r = layout.row(align=True)
            r.prop(s, "rn_start")
            r.prop(s, "rn_digits")
        r = layout.row(align=True)
        r.prop(s, "rn_obj", toggle=True)
        r.prop(s, "rn_name_j", toggle=True)
        r.prop(s, "rn_name_e", toggle=True)
        layout.operator("mmd_pbe.rename", icon="CHECKMARK")


class MMDPBE_PT_name_convert(Panel):
    """MMD 用の名前 ⇔ Blender の名前（左右は 左腕 ⇔ 腕_L）"""
    bl_label = "名前の変換（MMD名 ⇔ Blender名）"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode in ("BONE", "RIGID", "JOINT")

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        r = layout.row(align=True)
        r.prop(s, "nc_field", expand=True)
        r = layout.row(align=True)
        r.prop(s, "nc_sep", expand=True)
        what = {"BONE": "ボーン", "RIGID": "剛体", "JOINT": "ジョイント"}[s.pmxe_mode]
        for direction, text, icon in (("TO_BLENDER", "MMD名 → Blender名", "TRIA_RIGHT"),
                                      ("TO_MMD", "Blender名 → MMD名", "TRIA_LEFT")):
            col = layout.column(align=True)
            col.label(text=text, icon=icon)
            r = col.row(align=True)
            op = r.operator("mmd_pbe.name_convert", text="選択した%s" % what)
            op.direction, op.scope = direction, "SELECTED"
            op = r.operator("mmd_pbe.name_convert", text="モデル全体")
            op.direction, op.scope = direction, "MODEL"


class MMDPBE_PT_height(Panel):
    bl_label = "身長158cmもどき"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "BONE"

    def draw(self, context):
        s = context.scene.mmd_pbe
        col = self.layout.column(align=True)
        col.prop(s, "height_cm")
        col.label(text="Blender高: %.3f m （×0.12595）" % (s.height_cm * 0.12595),
                  icon="INFO")
        row = self.layout.row(align=True)
        row.operator("mmd_pbe.height_measure_create", icon="MOD_LENGTH")
        row.operator("mmd_pbe.height_measure_delete", text="", icon="TRASH")
        c = self.layout.column(align=True)
        c.scale_y = 0.8
        c.label(text="身長換算の高さの細い柱をモデル横(X+2)に作成", icon="DOT")
        # モデルの大きさを、この身長に合わせる（剛体・ジョイント・モーフまで数値へ焼き込む）
        self.layout.separator()
        self.layout.operator("mmd_pbe.height_fit", icon="FULLSCREEN_ENTER")
        c2 = self.layout.column(align=True)
        c2.scale_y = 0.8
        c2.label(text="剛体・ジョイント・モーフ・SDEF にも同じ倍率を掛ける", icon="DOT")
        c2.label(text="質量・バネ・回転制限は変えない。Ctrl+Z で戻せる", icon="DOT")


class MMDPBE_PT_sdef(Panel):
    bl_label = "SDEF設定"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "BONE"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        from .ops_sdef import _sdef_mesh, _sdef_arm, _has_keys
        mesh = _sdef_mesh(context)
        if mesh is None:
            layout.label(text="SDEF対象のメッシュをアクティブにしてください", icon="INFO")
            return
        arm = _sdef_arm(mesh)
        # Python自動実行の警告（SDEFドライバに必須）
        if not context.preferences.filepaths.use_scripts_auto_execute:
            wbox = layout.box()
            wbox.alert = True
            wbox.label(text="Python自動実行がOFFです", icon="ERROR")
            wbox.label(text="ONにしないとポーズで更新されません", icon="BLANK1")
            wbox.operator("mmd_pbe.sdef_enable_autorun", icon="CHECKMARK")
        # 状態
        box = layout.box()
        r = box.row(align=True)
        cnt = s.sdef_count
        r.label(text="SDEF頂点: %s" % (str(cnt) if cnt >= 0 else "未計測"))
        r.operator("mmd_pbe.sdef_count", text="計測", icon="FILE_REFRESH")
        box.operator("mmd_pbe.sdef_select", icon="RESTRICT_SELECT_OFF")
        if arm is None:
            box.label(text="アーマチュアmodが無く生成できません", icon="ERROR")
        elif not _has_keys(mesh):
            box.label(text="SDEFデータ未作成（生成で作成されます）", icon="INFO")
        # プレビュー
        box = layout.box()
        box.label(text="プレビュー（mmd_tools）", icon="HIDE_OFF")
        r = box.row(align=True)
        r.operator("mmd_pbe.sdef_bind", text="このメッシュ ON", icon="PLAY")
        r.operator("mmd_pbe.sdef_unbind", text="OFF", icon="PAUSE")
        r = box.row(align=True)
        r.operator("mmd_pbe.sdef_bind_all", text="全メッシュ ON", icon="PLAY")
        r.operator("mmd_pbe.sdef_unbind_all", text="全 OFF", icon="PAUSE")
        box.label(text="複数SDEFメッシュは『全メッシュ ON』で一括bind", icon="INFO")
        # 生成 / 変換
        box = layout.box()
        box.label(text="生成 / 変換（選択頂点）", icon="MOD_VERTEX_WEIGHT")
        box.prop(s, "sdef_c_mode", text="C配置")
        if s.sdef_c_mode == "MANUAL":
            box.prop(s, "sdef_c_blend", slider=True)
        box.operator("mmd_pbe.sdef_make", icon="ADD")
        box.operator("mmd_pbe.sdef_clear", icon="X")
        box.label(text="C=関節(子ボーン頭)/R0=R1=C・2ボーン頂点のみ", icon="INFO")
        # 微調整
        box = layout.box()
        box.label(text="微調整（選択SDEF頂点）", icon="TOOL_SETTINGS")
        box.operator("mmd_pbe.sdef_recalc_c", icon="PIVOT_MEDIAN")


class MMDPBE_PT_preview(Panel):
    bl_label = "プレビュー"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_options = {"DEFAULT_CLOSED"}

    # ビューアは物理だけでなく頂点選択の受け渡しにも使うので、
    # どの編集モードでも開けるようにしておく（既定は閉じたまま）。
    # ボタンの説明はツールチップに任せ、パネルには操作だけを並べる。

    def draw(self, context):
        layout = self.layout
        prefs = _preview_prefs(context)
        if prefs is None:
            layout.label(text="アドオン設定を読めません", icon="ERROR")
            return
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("mmd_pbe.preview_export", text="プレビュー", icon="PLAY").launch = True
        row.operator("mmd_pbe.preview_quit", text="", icon="X")
        row = layout.row(align=True)
        row.operator("mmd_pbe.preview_export", text="", icon="EXPORT").launch = False
        row.operator("mmd_pbe.import_selection", text="選択を取り込む", icon="VERTEXSEL")
        row.operator("mmd_pbe.preview_open_dir", text="", icon="FILE_FOLDER")
        # ビューアの「シェーダー」カードで調整した見た目を、MMD＋MME 用に出す（モデルの隣に .emd、fx フォルダに .fx）。
        layout.operator("mmd_pbe.export_fx", text="fx と emd を書き出す（MME 用）", icon="SHADING_RENDERED")

        # テクスチャが行方不明だと、書き出しは通るのにビューアで真っ白になる。問題があるときだけ出す
        missing = _missing_images_all(context)
        if missing:
            box = layout.box()
            box.alert = True
            box.label(text="テクスチャが%d件見つかりません" % len(missing), icon="ERROR")
            box.prop(prefs, "tex_search_dir", text="")
            box.operator("mmd_pbe.fix_textures", icon="FILE_REFRESH")


class MMDPBE_PT_preview_settings(Panel):
    bl_label = "設定"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_parent_id = "MMDPBE_PT_preview"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        prefs = _preview_prefs(context)
        if prefs is not None:
            _draw_preview_box(self.layout, prefs)


classes = (
    MMDPBE_UL_list,
    MMDPBE_UL_con,
    MMDPBE_UL_inv,
    MMDPBE_UL_pmxe_bones,
    MMDPBE_UL_pmxe_morphs,
    MMDPBE_UL_pmxe_mats,
    MMDPBE_UL_mm_offsets,
    MMDPBE_UL_group_offsets,
    MMDPBE_UL_bm_offsets,
    MMDPBE_UL_frames,
    MMDPBE_UL_frame_items,
    MMDPBE_PT_pmxe_bone,
    MMDPBE_PT_overlap,
    MMDPBE_PT_visibility,
    MMDPBE_PT_bone,
    MMDPBE_PT_bonetools,
    MMDPBE_PT_height,
    MMDPBE_PT_sdef,
    MMDPBE_PT_display,
    MMDPBE_PT_phys_sym,
    MMDPBE_PT_color_tools,
    MMDPBE_PT_morph_split,
    MMDPBE_PT_matmorph,
    MMDPBE_PT_mat_order,
    MMDPBE_PT_order,
    MMDPBE_PT_align,
    MMDPBE_PT_validate,
    MMDPBE_PT_collect,
    MMDPBE_PT_io,
    MMDPBE_PT_rename,
    MMDPBE_PT_name_convert,
    MMDPBE_PT_preview,
    MMDPBE_PT_preview_settings,
)
