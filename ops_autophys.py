# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_autophys module
#
# 物理の一括自動設定（PMXEタブ「自動物理」）のオペレータ群。
#   1. 体の基礎剛体を自動配置（ボーンとメッシュの実形状に合わせる）
#   2. 選んだボーンから剛体＋縦/横ジョイントを生成
#   3. スカート／髪などのプリセット
#   4. 根元→末端のグラデーション一括設定
#   5. グループ分けと非衝突グループ（干渉設定）の自動決定
#   6. 剛体同士が貫通しないよう位置と大きさを自動調整
#   7. 用途ごとのグループ管理（選択・表示・削除）

import bpy
import math
import os
from mathutils import Vector, Matrix
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator

from .utils import (
    _mmd_type, _iter_descendants, _pmxe_model_root, _pmxe_armature,
    _model_meshes, _import_mmd_tools_api, _next_index,
    _post_apply_refresh, _purge_dead_physics,
    _world_verts, _gjk_intersect,
)
from . import ops_ap_presets as _ap_presets_mod
from . import ap_theory as _ap_theory
from . import autophys as _autophys
from .ops_ap_presets import (_AP_UP_PREFIX, _ap_up_load, _ap_up_sync_groups,
                             _ap_up_base_of_key, _ap_up_collect, _ap_up_apply, _ap_bi_values)
from .autophys import _ap_foreign_release
from .autophys import _ap_clip_bone_span, _ap_tip_has_cloth
from .autophys import _ap_order_chains_spatial
_AP_NO_FAR = [False]        # 検証用: 離れた組を外す処理を止める
from .autophys import _ap_unit_stamp
from .autophys import _AP_ADOPT_KEY
from .autophys import _ap_guard_huge_bands, _AP_GUARD_HUGE_KEY
from .autophys import (
    _AP_PHYS_GROUPS, _AP_LEVEL_KEY, _AP_SIDE_KEY, _AP_JKIND_KEY,
    _AP_CHAIN_KEY, _AP_COLS_KEY, _ap_cols_factor,
    _ap_joint_grad_values,
    _ap_group_label, _ap_tag, _ap_tag_of, _ap_tagged, _ap_group_counts,
    _ap_phys_collection, _ap_link_phys_collection,
    _ap_collect_weighted, _ap_frame_from_dir, _ap_percentile, _ap_inner_mesh_verts,
    _ap_fit_capsule, _ap_fit_box, _ap_fit_sphere,
    _ap_torso_bands, _ap_fit_face_sphere, _ap_hair_swing_bones, _ap_enclose_radius, _ap_limb_pair,
    _ap_limb_bands, _ap_is_leg_bone, _ap_num_name,
    _ap_torso_style, _ap_sideways_bands,
    _ap_nearest_seg, _ap_keep_cylinder, _ap_group_plan, _ap_entry_key,
    _ap_guard_rows, _ap_enclose_capsule_bands,
    _ap_cage_sphere, _ap_cage_capsule, _ap_guard_fit_inside, _ap_template_reset,
    _ap_write_rigid_mesh,
    _ap_phys_bone_segments, _ap_drop_near_segments, _ap_shrink_to_clear,
    _ap_plane_normal, _ap_smooth_dirs,
    _AP_GUARD_KEY, _ap_guard_owner, _AP_SINGLE_STRAND, _ap_apply_hardness,
    _AP_GUARD_UNIT_KEY, _AP_GUARD_MANUAL_KEY, _ap_guard_unit, _ap_guard_is_manual,
    _ap_guards_of, _ap_guard_mask, _ap_guard_patch_bands,
    _ap_create_rigid, _ap_create_joint,
    _ap_chains_from_bones, _ap_ring_sort, _ap_chain_widths, _ap_chain_radials,
    _ap_rigid_by_bone, _ap_parent_rigid, _ap_heal_joints, _ap_anchor_for_bone, _AP_HEAL_HOLD,
    _ap_is_balancer, _ap_balancers_of, _ap_balancers_build, _ap_balancers_prune, _AP_STATIC_MASS,
    _ap_supports_of, _ap_supports_build, _ap_sup_root_masks,
    _ap_grad_rigid, _ap_grad_joint, _ap_chain_levels, _ap_lerp,
    _ap_group_settings, _ap_build_masks, _ap_apply_group,
    _ap_self_mask, _ap_mask_self_only,
    _ap_resolve_penetration, _ap_pen_pairs, _ap_jointed_pairs, _ap_push_out_of_body,
    _ap_size_ref, _ap_size_remember, _ap_count_in_round_rigids,
    _ap_symmetrize_body_sizes, _ap_body_mesh_points, _ap_shrink_out_of_points, _ap_move_out_of_points, _ap_count_inside, _ap_bone_leash,
    _ap_phys_mesh_points, _ap_body_avoid_phys, _ap_phys_bone_segments, _ap_body_avoid_rigids,
    _ap_fill_gap_thickness, _ap_shift_outward, _ap_guard_skin_spheres, _ap_guard_cover_bands,
    _ap_guard_wall_bands, _ap_unit_own_group, _AP_COVER_CAP_POLICY,
    _ap_body_skin_points, _ap_cap_thickness_to_skin,
    _ap_rigid_surface_points, _ap_trim_inner,
    _ap_uniform_level_sizes, _ap_uniform_skip,
    _ap_weight_aliases, _ap_verts_near_segment,
    _ap_resolve_body_bones, _ap_bone_end, _ap_bone_tail, _ap_descendant_bone_names,
    _ap_seg_dist,
    _ap_joint_sphere_bone, _ap_tip_bone, _ap_suffix_name, _ap_joint_sphere_radius,
    _ap_drop_limb_side, _ap_limb_seg_name, _ap_shoulder_capsule, _AP_TORSO_GROW,
    _ap_head_core_sphere, _ap_cage_along_bands, _ap_torso_core_verts,
    _ap_torso_chain_parts, _ap_torso_extents,
    _ap_roll_center_xy, _ap_fix_bone_rolls, _ap_chain_roll_dirs,
    _AP_REV_KEY, _ap_is_reverse, _ap_make_reverse_joint, _ap_reverse_partner,
    _AP_UNIT_KEY, _ap_unit_of, _ap_units, _ap_unit_objs, _ap_unit_cfg_parse, _ap_unit_store,
    _ap_scope_objs, _ap_is_saki_bone, _ap_part_groups, _ap_part_base,
    _ap_meeting_chains, _ap_loop_ts, _AP_T_KEY, _AP_CLOSE_KEY,
)


def _ap_context(context, self_op):
    """(root, arm, meshes) を返す。揃っていなければ (None, None, None)。"""
    root = _pmxe_model_root(context)
    if root is None:
        self_op.report({"ERROR"}, "MMDモデルが見つかりません")
        return None, None, None
    arm = None
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is not None:
        arm = model_mod.FnModel.find_armature_object(root)
    if arm is None:
        arm = _pmxe_armature(context)
    if arm is None:
        self_op.report({"ERROR"}, "アーマチュアが見つかりません")
        return None, None, None
    return root, arm, _model_meshes(root)


def _ap_leave_edit(context):
    """剛体生成は OBJECT モードでないと動かないので抜けておく。"""
    prev = None
    if context.object is not None and context.object.mode != "OBJECT":
        prev = (context.object, context.object.mode)
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            prev = None
    return prev


def _ap_restore_mode(context, prev):
    if not prev:
        return
    obj, mode = prev
    try:
        context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode=mode)
    except Exception:
        pass


def _ap_renumber(context, root, objs, mmd_type):
    """生成した剛体/ジョイントを連番(NNN_)の末尾へ並べる（既存の流儀に合わせる）。"""
    _model_mod, _rb, MoveObject = _import_mmd_tools_api()
    if MoveObject is None or not objs:
        return
    base = _next_index(context, root, mmd_type) - len(objs)
    base = max(base, 0)
    for k, o in enumerate(objs):
        try:
            MoveObject.set_index(o, base + k)
        except Exception:
            pass


def _ap_sort_after(context, root):
    """物理を作ったあと、剛体とジョイントをジャンルのコレクションへ入れ直し（Physics の中）、
    表示枠の順に並べ直す（並べ直しは設定がオンのとき）。"""
    try:
        _autophys._ap_phys_collect_all(root)
    except Exception as e:
        print("[mmd_pbe] 物理をコレクションに分けられませんでした:", e)
    if not getattr(context.scene.mmd_pbe, "ui_sort_by_frame", True):
        return
    try:
        from . import ops_ap_frames as _fr
        model_mod, _rb, _mo = _import_mmd_tools_api()
        arm = model_mod.FnModel.find_armature_object(root) if model_mod is not None else None
        if arm is not None:
            _fr._ap_sort_physics(root, arm)
    except Exception as e:
        print("[mmd_pbe] 剛体・ジョイントを並べ替えられませんでした:", e)


# =====================================================================
# ③-1 体の基礎剛体を自動配置
# =====================================================================
class MMDPBE_OT_ap_body_rigids(Operator):
    bl_idname = "mmd_pbe.ap_body_rigids"
    bl_label = "体の基礎剛体を作る"
    bl_description = ("頭・首・上半身・下半身・腕・脚などの標準ボーンに、"
                      "ボーンの向きとメッシュの実形状から大きさを測った"
                      "ボーン追従剛体をまとめて作る")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, arm, meshes = _ap_context(context, self)
        if root is None:
            return {"CANCELLED"}
        prev = _ap_leave_edit(context)
        _ap_template_reset()
        specs = _ap_resolve_body_bones(arm)
        if not specs:
            self.report({"ERROR"}, "標準ボーン（頭・上半身・腕など）が見つかりません")
            _ap_restore_mode(context, prev)
            return {"CANCELLED"}

        _ap_up_sync_groups(s)
        settings = _ap_group_settings(s)
        masks = _ap_build_masks(settings, list(settings),
                                self_only=_ap_mask_self_only(s))
        gnum, _sc, _cb = settings["BODY"]
        bmask = masks["BODY"]
        coll = _ap_phys_collection(root, "BODY")

        by_bone = _ap_rigid_by_bone(root)
        spec_names = {nm for nm, _sh, _sc2, _ls, _ax in specs}
        # 必要なボーン名のウェイトを1回のメッシュ走査でまとめて集める。
        # 足D_L / 肩+_L / 腕捩1_L のように仲間のボーンへ塗られている分も拾う。
        alias = {}
        wanted = set()
        for nm, _sh, _sc2, _ls, _ax in specs:
            a = _ap_weight_aliases(arm, nm)
            # 手首・足首は指・つま先のボーンに塗られたぶんまで含める。
            # 参考モデルの手首剛体は手のひらだけでなく指先まで覆っている。
            if s.ap_body_include_children or _ap_tip_bone(nm):
                pb = arm.pose.bones.get(nm)
                if pb is not None:
                    a |= _ap_descendant_bone_names(pb, limit=spec_names - {nm})
            alias[nm] = a
            wanted |= a
        wown = {}       # 頂点ごとのメッシュ番号（wmap と同じ並び）
        wmap = _ap_collect_weighted(context, meshes, wanted, s.ap_min_weight, owners=wown) if meshes else {}
        inner_dropped = 0
        # 部位ボーンの区間一覧。ウェイトの無いボーンでメッシュを直接拾うとき、
        # 「どの部位にいちばん近い頂点か」で振り分けるのに使う。
        seglist = []
        for _nm, _sh, _sc2, _ls, _ax in specs:
            _pb = arm.pose.bones.get(_nm)
            if _pb is not None:
                seglist.append((_nm, arm.matrix_world @ _pb.head,
                                _ap_bone_tail(arm, _pb)))
        # 物理が付く（付きそうな）ボーンの区間。ケージはこれを飲み込まないようにする。
        phys_segs, clear = [], 0.0
        if s.ap_body_cage:
            body_alias = set()
            for _a in alias.values():
                body_alias |= set(_a)
            have_phys = {o.mmd_rigid.bone for o in _iter_descendants(root)
                         if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"}
            phys_segs = _ap_phys_bone_segments(arm, body_alias, meshes, have_phys)
            hz = [(arm.matrix_world @ pb.head).z for pb in arm.pose.bones]
            height = max(hz) - min(hz) if hz else 20.0
            clear = height * s.ap_cage_clear
        # 胴（縦向きケージ）は、先に全部の段を測ってから境目をつなぎ直す。
        # 段ごとに別々に作ると、丸い端が境目で出会ってくびれになるため。
        torso_chain = {}
        # 「胴は前後にも分ける」：左右2本をさらに前後に分けた4本
        use_quad = bool(s.ap_body_torso_pair and s.ap_body_torso_quad)
        if (s.ap_body_cage and not s.ap_body_torso_sideways
                and (s.ap_body_torso_smooth or use_quad)):
            fits = {}
            quad = {}
            limb_segs0 = [sg for sg in seglist if _ap_limb_seg_name(sg[0])]
            for nm, _sh, _sc2, _ls, axis_mode in specs:
                if axis_mode != "WORLD_X":
                    continue
                pb = arm.pose.bones.get(nm)
                if pb is None:
                    continue
                tv = []
                for bn in alias.get(nm, (nm,)):
                    tv.extend(wmap.get(bn, ()))
                if len(tv) < s.ap_body_min_verts:
                    continue
                h0 = arm.matrix_world @ pb.head
                e0 = _ap_bone_tail(arm, pb)
                tv = _ap_torso_core_verts(tv, h0, e0, phys_segs, seglist, clear, height)
                tv = _ap_drop_limb_side(tv, h0, e0, limb_segs0)
                cb = _ap_cage_along_bands(
                    tv, h0, e0, s.ap_cage_margin, s.ap_cage_quantile,
                    pair=bool(s.ap_body_torso_pair), length="bone")
                if cb:
                    fits[nm] = (h0, e0) + tuple(cb[0])
                    if use_quad:
                        ex = _ap_torso_extents(tv, h0, e0, s.ap_cage_margin,
                                               s.ap_cage_quantile)
                        if ex:
                            quad[nm] = (ex[1], ex[2])
            if len(fits) >= 2 or quad:
                # 「胴の境目をなめらかに」がオフなら、境目は探さず段ごとに作る
                torso_chain = _ap_torso_chain_parts(
                    fits, center_x=s.ap_body_center_x,
                    join_tol=(0.35 if s.ap_body_torso_smooth else -1.0), quad=quad)
        made = []
        skipped = []
        removed = 0
        relinked = 0
        relink_all = []         # (ジョイント, object1/object2, 消した剛体のボーン名)
        swallowed = 0
        verts_by_bone = {}      # 関節球の半径を親の部位と合わせて測るため
        for nm, shape, tscale, lscale, axis_mode in specs:
            pb = arm.pose.bones.get(nm)
            if pb is None:
                continue
            # 同じボーンに付いた既存の体剛体だけを作り直す。ガード剛体は
            # ボーン単位で体のボーンに付いているので、ここで消してしまうと
            # 体を作り直すたびに布の受けが消え、布が体剛体に直接当たるようになる。
            # 仲間のボーン（足D_L・腕捩 など、同じ部位のウェイトを持つボーン）に付いたボーン追従剛体も、同じ部位の剛体として作り直す。
            # 残すと、作り直した足の剛体と元の足D の剛体が二重になり、元のほうが物理のメッシュに触れたままになる
            _al = alias.get(nm, ()) if s.ap_body_overwrite else ()
            exist = [o for o in _iter_descendants(root)
                     if _mmd_type(o) == "RIGID_BODY"
                     and (o.mmd_rigid.bone == nm or (o.mmd_rigid.bone in _al and o.mmd_rigid.type == "0"))
                     and o not in set(made) and _ap_tag_of(o) != "GUARD"]
            relink = []
            if exist:
                if not s.ap_body_overwrite:
                    skipped.append(nm)
                    continue
                # 消す剛体を参照しているジョイントを控えておき、作り直したあとで
                # 新しい剛体へつなぎ直す（スカーフなど既に作った物理のぶら下げ先が
                # 消えて参照不正になるのを防ぐ）
                gone = {e.name for e in exist}
                for j in _iter_descendants(root):
                    if _mmd_type(j) != "JOINT":
                        continue
                    rbc = getattr(j, "rigid_body_constraint", None)
                    if rbc is None:
                        continue
                    for attr in ("object1", "object2"):
                        tgt = getattr(rbc, attr, None)
                        if tgt is not None and tgt.name in gone:
                            relink.append((j, attr))
                            relink_all.append((j, attr, nm))
                for e in exist:        # 左右ペアで2つあることがあるので全部消す
                    try:
                        bpy.data.objects.remove(e, do_unlink=True)
                        removed += 1
                    except Exception:
                        pass

            head = arm.matrix_world @ pb.head
            # 体の剛体はボーン自身の向き・長さで作る（上半身2の子は腕まで伸びている）
            end = _ap_bone_tail(arm, pb)
            verts = []
            vown = []
            for bn in alias.get(nm, (nm,)):
                verts.extend(wmap.get(bn, ()))
                vown.extend(wown.get(bn, ()))
            # 手足は、いちばん内側のメッシュ（肌）を基準に、外へ広がる袖・飾りのメッシュを外して測る
            if (getattr(s, "ap_body_inner_mesh", False) and shape == "CAPSULE"
                    and axis_mode != "WORLD_X"):
                verts, _nd = _ap_inner_mesh_verts(verts, vown, head, end)
                inner_dropped += _nd
            if len(verts) < s.ap_body_min_verts and meshes:
                # ウェイトがどこにも無いボーン（肩など）は、ボーン区間の周りの
                # メッシュを直接拾って実形状に合わせる。1回目で太さの見当を付け、
                # 2回目でその太さに見合う範囲を取り直す。
                blen = max(1e-4, (end - head).length)
                near = _ap_verts_near_segment(context, meshes, head, end, blen)
                if near:
                    ax = (end - head).normalized()
                    rs = [((v - head) - ax * ((v - head).dot(ax))).length for v in near]
                    cap = max(blen * 0.15, _ap_percentile(rs, 0.9) * 1.3)
                    near = _ap_verts_near_segment(context, meshes, head, end, cap)
                # 他の部位のボーンのほうが近い頂点は捨てる。これを入れないと、
                # ひざのように半径が広がったとき反対の脚まで拾ってしまい、
                # 左右の真ん中に巨大な剛体ができる。
                if near and len(seglist) > 1:
                    near = [v for v in near if _ap_nearest_seg(v, seglist) == nm]
                if near:
                    verts = near
            if s.ap_body_cage and verts and axis_mode == "WORLD_X":
                # 胴は「体の芯」で測る。物理ボーンの縄張りで落とすと胸の前面が
                # 丸ごと消えるモデルがあるため、胴だけ別の選び方にしている。
                verts = _ap_torso_core_verts(verts, head, end, phys_segs, seglist,
                                             clear, height)
            elif s.ap_body_cage and verts and phys_segs:
                # 髪の生え際・スカートの付け根・袖口の頂点を体の剛体に含めると、
                # そこまで膨らんで物理ボーンを飲み込む。先に除いておく。
                kept = _ap_drop_near_segments(verts, phys_segs, clear, seglist)
                if len(kept) >= max(8, len(verts) // 5):
                    verts = kept
            verts_by_bone[nm] = verts
            scale = s.ap_body_scale * tscale
            bands = []
            lbands = []
            sbands = []
            keep_h = False      # 胴の長さをボーン長のまま保つ（腕・ひじ）
            limb = None
            tparts = None       # 境目をつなぎ直した胴 [(名前の頭の字, 中心, 半径, 長さ, 基底)]
            part_basis = {}     # 剛体名 -> その剛体だけの向き（傾けた胴カプセル用）

            if shape == "SPHERE":
                basis = _ap_frame_from_dir(end - head)
                # あとで髪物理が付くボーンを避けつつ、顔をいちばん覆う球を探す
                avoid = None
                if s.ap_body_head_avoid_hair:
                    avoid = []
                    for hb in _ap_hair_swing_bones(arm, nm):
                        h0 = arm.matrix_world @ hb.head
                        h1 = arm.matrix_world @ hb.tail
                        avoid.append((h0, h1,
                                      (h1 - h0).length * s.ap_body_head_hair_margin))
                    avoid = avoid or None
                fit = _ap_fit_face_sphere(verts, s.ap_body_head_cover,
                                          s.ap_body_scale, avoid_segments=avoid,
                                          fwd=s.ap_body_head_fwd,
                                          down=s.ap_body_head_down)
                if fit is None:
                    center, r = _ap_fit_sphere(verts, (head + end) * 0.5,
                                               (end - head).length * 0.5,
                                               s.ap_radius_q, scale)
                else:
                    center, r = fit
                if s.ap_body_cage and verts:
                    # ケージ：髪の縄張りを除いた頂点を包む最小に近い球。
                    # 中心は残った頂点の「範囲の中央」。重心だと顔の下側に寄り、
                    # 頭頂の頂点まで届かせようとして半径が倍近くに膨らむ。
                    lo_v = Vector((min(v.x for v in verts), min(v.y for v in verts),
                                   min(v.z for v in verts)))
                    hi_v = Vector((max(v.x for v in verts), max(v.y for v in verts),
                                   max(v.z for v in verts)))
                    center = (lo_v + hi_v) * 0.5
                    center.x = 0.0 if abs(center.x) < 0.2 else center.x
                    r = _ap_cage_sphere(verts, center, s.ap_cage_margin,
                                        q=s.ap_cage_quantile)
                    if s.ap_body_head_core:
                        # 内側の殻（顔・頭皮）だけを包む。フードや静止した髪で
                        # 頭球が倍に膨らむのを防ぐ（モデル C r1.69 → 顔の大きさ）
                        core = _ap_head_core_sphere(
                            verts, head + (end - head) * 0.45,
                            q=s.ap_cage_quantile, margin=s.ap_cage_margin)
                        if core is not None:
                            center, r = core
                            center.x = 0.0 if abs(center.x) < 0.2 else center.x
                size = (r, 0.0, 0.0)
            elif shape == "BOX":
                basis = _ap_frame_from_dir(end - head)
                fb_half = Vector((0.08, 0.05, max(0.02, (end - head).length * 0.5)))
                center, half = _ap_fit_box(verts, basis, (head + end) * 0.5, fb_half, scale)
                size = (half.x, half.y, half.z)
            elif axis_mode == "WORLD_X" and s.ap_body_cage and not s.ap_body_torso_sideways:
                # 「胴は横向きカプセル」オフ：ボーンに沿った縦向きのケージ。
                # 「胴は左右2つで覆う」オンなら必ず左右2本（左上半身2／右上半身2）。
                basis = _ap_frame_from_dir(end - head)
                if verts:
                    limb_segs = [sg for sg in seglist if _ap_limb_seg_name(sg[0])]
                    verts = _ap_drop_limb_side(verts, head, end, limb_segs)
                cb = _ap_cage_along_bands(
                    verts, head, end, s.ap_cage_margin, s.ap_cage_quantile,
                    pair=bool(s.ap_body_torso_pair), length="bone")
                # 「胴は左右中央へ」なら中心を X=0 に（左右のずらしは ±d で対称になる）
                bands = [(Vector((0.0 if s.ap_body_center_x else c.x, c.y, c.z)),
                          Vector((r, h, 0.0)), d) for c, r, h, d in cb]
                tparts = torso_chain.get(nm)
                center, size = None, None
            elif axis_mode == "WORLD_X" and _ap_torso_style(
                    nm, s.ap_body_torso_rows)[0] == "SIDEWAYS":
                # 左右に寝かせたカプセル。太さが体の厚み・高さ、長さが体の幅。
                # 下半身は2段積む（下の1本がスカートの受けになる）。
                basis = _ap_frame_from_dir(Vector((1.0, 0.0, 0.0)))
                _st, rows, span = _ap_torso_style(nm, s.ap_body_torso_rows)
                if s.ap_body_cage and verts:
                    # 脇の下・肩の付け根の頂点は腕側に任せる（胴が肩幅まで広がるのを防ぐ）
                    limb_segs = [sg for sg in seglist if _ap_limb_seg_name(sg[0])]
                    verts = _ap_drop_limb_side(verts, head, end, limb_segs)
                # 横向きカプセルは断面をそのまま測る。部位ごとの太さ倍率は
                # ボーンに沿わせる作り方のために決めた値なので掛けない。
                sbands = _ap_sideways_bands(
                    verts, head, end, rows,
                    1.0 if s.ap_body_cage else s.ap_radius_q,
                    s.ap_body_scale,
                    span=1.0 if s.ap_body_cage else span,
                    enclose=s.ap_body_cage, margin=s.ap_cage_margin,
                    q=s.ap_cage_quantile, grow_down=(nm in _AP_TORSO_GROW))
                center, size = None, None
            elif axis_mode == "WORLD_X" and s.ap_body_torso_pair:
                # 胴は縦に段を切り、段ごとに左右対称のカプセル2本で覆う。
                # 太さを測る分位は高め（0.9 だと体の外側1割がはみ出す）。
                # 高さはボーン区間に限るので、上半身2が首まで伸びない。
                tq = max(s.ap_radius_q, 0.99)
                basis = _ap_frame_from_dir(Vector((0.0, 0.0, 1.0)))
                shape = s.ap_body_torso_shape
                bands = _ap_torso_bands(verts, head, end, s.ap_body_torso_rows,
                                        tq, s.ap_body_scale, shape=shape)
                center, size = None, None
            else:
                center, basis, r, h = _ap_fit_capsule(verts, head, end, s.ap_radius_q,
                                                      scale, length_scale=lscale)
                if s.ap_body_cage and verts and not _ap_is_leg_bone(nm):
                    cg = None
                    if "肩" in nm:
                        # 肩は腕の太さ×1.1、長さはボーン長×1.43（手置きの比）
                        # 腕ボーンは 肩→肩C→腕 のように間にボーンが挟まることが
                        # あるので、子孫から探す
                        arm_nm, apb = None, None
                        for cand in spec_names:
                            if "腕" not in cand or "捩" in cand:
                                continue
                            cpb = arm.pose.bones.get(cand)
                            if cpb is not None and pb in cpb.parent_recursive:
                                arm_nm, apb = cand, cpb
                                break
                        if apb is not None:
                            av = []
                            aown = []
                            for bn in alias.get(arm_nm, (arm_nm,)):
                                av.extend(wmap.get(bn, ()))
                                aown.extend(wown.get(bn, ()))
                            if getattr(s, "ap_body_inner_mesh", False):
                                av, _nd = _ap_inner_mesh_verts(
                                    av, aown, arm.matrix_world @ apb.head, _ap_bone_tail(arm, apb))
                            if av and phys_segs:
                                kept = _ap_drop_near_segments(av, phys_segs, clear, seglist)
                                if len(kept) >= max(8, len(av) // 5):
                                    av = kept
                            cg = _ap_shoulder_capsule(
                                av, arm.matrix_world @ apb.head, _ap_bone_tail(arm, apb),
                                head, end, q=s.ap_cage_quantile,
                                margin=s.ap_cage_margin, lscale=lscale)
                    if cg is None:
                        # ケージ：実測でポリゴンを包み、margin ぶんだけ外へ出す
                        cg = _ap_cage_capsule(verts, head, end, s.ap_cage_margin,
                                              q=s.ap_cage_quantile,
                                              center_mode="midrange")
                    if cg is not None:
                        center, basis, r, h = cg
                    if (getattr(s, "ap_body_arm_bone_len", False) and "肩" not in nm
                            and ("腕" in nm or "ひじ" in nm) and (end - head).length > 1e-5):
                        # 腕・ひじ: 胴の長さはボーン長、軸方向の位置はボーンの中点（手付けのモデルと同じ）。
                        # メッシュの広がりから長さを出すと、袖や肩まわりの頂点で何倍にも伸びる
                        _z = (end - head).normalized()
                        center = center + _z * (((head + end) * 0.5 - center).dot(_z))
                        h = (end - head).length
                        keep_h = True
                rows = int(s.ap_body_limb_rows) if _ap_is_leg_bone(nm) else 1
                if s.ap_body_cage and verts and _ap_is_leg_bone(nm):
                    # 脚もケージで包む（段数は ap_body_limb_rows）。
                    # すねまで太もものウェイトが残っているモデルで、太ももの剛体がすねまで伸びないよう、
                    # ボーンの区間に入る頂点だけで測る（4.175.0）
                    verts = _ap_clip_bone_span(verts, head, end)
                    verts_by_bone[nm] = verts
                    cb = _ap_enclose_capsule_bands(
                        verts, head, end, max(1, rows),
                        1.0 + s.ap_cage_margin, split_min=0.0,
                        q=s.ap_cage_quantile, center_mode="midrange")
                    if cb:
                        # 「脚を前後に分ける」: 段ごとに前後 2 本（軸 1 = 基底の Y 列 = 前後）。太さは 1 本のときのまま、
                        # 半径 × ずらし量だけ前と後ろへずらす（ケージの経路では、この設定が読まれていなかった。4.151.0）
                        if s.ap_body_leg_split and s.ap_body_leg_split_gap > 0.0:
                            lbands = [(c, r, h, 1, r * s.ap_body_leg_split_gap) for c, r, h in cb]
                        else:
                            lbands = [(c, r, h, 0, 0.0) for c, r, h in cb]
                elif rows > 1 and verts:
                    # 脚は段に切り、段ごとに断面から太さを測る。
                    # 太ももの付け根から膝までの細りに沿い、手で直す単位も細かくなる。
                    lbands = _ap_limb_bands(
                        verts, head, end, basis, rows,
                        1.0 if s.ap_body_cage else s.ap_body_enclose_ratio,
                        split_min=(s.ap_body_limb_split_min
                                   if s.ap_body_limb_pair else 99.0),
                        force_axis=(1 if s.ap_body_leg_split else None),
                        force_gap=s.ap_body_leg_split_gap)
                if lbands:
                    center, size = None, None
                elif s.ap_body_cage and verts:
                    pass            # すでにケージ寸法。分位での調整はしない
                elif s.ap_body_enclose and verts:
                    # メッシュを包む太さにする。長さはボーンのまま変えない。
                    er = _ap_enclose_radius(verts, center, basis.col[2], h * 0.5,
                                            s.ap_body_enclose_ratio)
                    if er:
                        h = max(0.0, h + (r - er) * 2.0)   # 全長を保つ
                        r = er
                    # 断面（胴の範囲内）から太さを決め直す。
                    # 軸からの距離だけで測ると、太ももの付け根のように
                    # 区間の外で広がる部分に引っぱられて太くなりすぎる。
                    # 楕円なら2本に分けて細い側へのはみ出しも無くす。
                    lp = _ap_limb_pair(verts, center, basis, h * 0.5,
                                       s.ap_body_enclose_ratio,
                                       split_min=(s.ap_body_limb_split_min
                                                  if s.ap_body_limb_pair else 99.0))
                    if lp:
                        ai, lr, ld = lp
                        h = max(0.0, h + (r - lr) * 2.0)
                        r = lr
                        if ld > 1e-5:
                            limb = (Vector(basis.col[ai]).normalized(), ld)
                    r, h = _ap_keep_cylinder(r, h)
                size = (r, h, 0.0)
            # 胴は縦向きで作ったときも左右中央へ寄せる
            # （左右非対称なウェイトで胴の剛体が片寄るのを防ぐ）
            if center is not None and axis_mode == "WORLD_X" and s.ap_body_center_x:
                center = Vector((0.0, center.y, center.z))

            # (剛体名, 中心, サイズ) の並びを作る。胴は段×左右で複数になる。
            if tparts:
                # 境目をつなぎ直した胴。左右で傾きが鏡写しになるので向きは剛体ごと。
                # 名前は 左上半身2／右上半身2、4本なら 左前上半身2／左後上半身2 …
                parts = []
                for pre, pc, pr, ph, pbasis in tparts:
                    rname = pre + nm
                    parts.append((rname, pc, (pr, ph, 0.0)))
                    part_basis[rname] = pbasis
            elif sbands:
                # 横向きカプセルを縦に積む。2本以上なら a, b, ... を付ける。
                sfx = "abcdefgh"
                parts = []
                for bi, (bc, br, bh) in enumerate(sbands):
                    tag = sfx[bi] if len(sbands) > 1 else ""
                    parts.append((nm + tag, bc, (br, bh, 0.0)))
            elif lbands:
                # 脚：段 × （前後）で名前を付ける。番号は _L/_R の手前に入れる。
                parts = []
                for bi, (bc, br, bh, bai, bd) in enumerate(lbands):
                    bsize = (br, bh, 0.0)
                    base = _ap_num_name(nm, bi)
                    if bd > 1e-5:
                        d = Vector(basis.col[bai]).normalized()
                        pre = (("左", "右") if bai == 0 else ("前", "後"))
                        parts.append((pre[0] + base, bc + d * bd, bsize))
                        parts.append((pre[1] + base, bc - d * bd, bsize))
                    else:
                        parts.append((base, bc, bsize))
            elif bands:
                sfx = "abcdefgh"
                parts = []
                for bi, (bc, bhalf, bd) in enumerate(bands):
                    tag = sfx[bi] if len(bands) > 1 else ""
                    bsize = (bhalf.x, bhalf.y, bhalf.z)   # 箱=半径 / カプセル=(r,h,0)
                    if bd > 1e-5:
                        parts.append(("左" + nm + tag, bc + Vector((bd, 0, 0)), bsize))
                        parts.append(("右" + nm + tag, bc - Vector((bd, 0, 0)), bsize))
                    else:
                        parts.append((nm + tag, bc, bsize))
            elif limb and limb[1] > 1e-5:
                # 手足を2本に分けたとき、ずらす向きで名前を変える
                d, off = limb
                ax = max(range(3), key=lambda k: abs(d[k]))
                pre = (("左", "右") if ax == 0 else
                       ("後", "前") if ax == 1 else ("上", "下"))
                parts = [(pre[0] + nm, center + d * off, size),
                         (pre[1] + nm, center - d * off, size)]
            else:
                parts = [(nm, center, size)]

            if s.ap_body_cage and phys_segs:
                fixed = []
                for rname, rcenter, rsize in parts:
                    r0 = rsize[0]
                    h0 = rsize[1] if shape == "CAPSULE" else 0.0
                    # ここでの逃がしは小さく。頂点の除外で大半は外に出ているので、
                    # 残った根元を「表面のすぐ外」まで出せれば十分。
                    # 大きく取ると、胸の飾りの根元1本のために胴全体が縮む。
                    # 頭の球は幾何では髪を避けきれない（髪の縄張りを除くと顔の
                    # 中心線と頭頂の帯しか残らず、それを包む球は半径が要る。
                    # 縮めると顔が露出する）。参考のモデルも頭球は髪と
                    # 衝突しないグループにして解決している。ここでは下限まで
                    # だけ縮め、残りは「布はガードだけに当てる」のグループ設定に任せる。
                    new_r, left = _ap_shrink_to_clear(
                        rcenter, part_basis.get(rname, basis), shape, r0, h0,
                        phys_segs, clear * 0.25, s.ap_cage_floor)
                    swallowed += left
                    if left and axis_mode == "WORLD_X":
                        # 胴：下限まで縮めても物理ボーンが中に残るなら縮めない。
                        # 胸の表面に沿うボーン（ファスナー・スカーフ）は縮めても
                        # 外へ出ず、胴が痩せて胸から背中まで覆えなくなるだけなので。
                        new_r = r0
                    if shape == "SPHERE":
                        rsize = (new_r, 0.0, 0.0)
                    elif shape == "CAPSULE":
                        # 全長は変えず、削った半径ぶん胴を伸ばす
                        rsize = (new_r, h0 if keep_h else h0 + (r0 - new_r) * 2.0, 0.0)
                    fixed.append((rname, rcenter, rsize))
                if tparts and len(fixed) >= 2 and shape == "CAPSULE":
                    # 胴の左右は細いほうへそろえる。片側だけ縮むと左右で太さが違い、
                    # せっかくつないだ境目に段が出る（モデル C ：右 1.49／左 1.27）。
                    # 4本のときは 前どうし・後どうし でそろえる。
                    grp = {}
                    for n_, _c, sz in fixed:
                        k_ = n_[1:] if n_[:1] in ("左", "右") else n_
                        grp[k_] = min(grp.get(k_, sz[0]), sz[0])
                    fixed = [(n_, c_, (grp[n_[1:] if n_[:1] in ("左", "右") else n_],
                                       sz[1] + (sz[0] - grp[n_[1:] if n_[:1] in ("左", "右") else n_]) * 2.0,
                                       0.0))
                             for n_, c_, sz in fixed]
                parts = fixed
            fresh = []
            for rname, rcenter, rsize in parts:
                o = _ap_create_rigid(
                    context, root, rname, shape, rcenter,
                    part_basis.get(rname, basis), rsize,
                    rb_type="0", bone=nm, group=gnum, mask=bmask,
                    mass=_AP_STATIC_MASS, friction=0.5, restitution=0.0,
                    lin_damp=0.5, ang_damp=0.5,
                )
                if o is None:
                    self.report({"ERROR"}, "mmd_tools の剛体生成APIが使えません")
                    _ap_restore_mode(context, prev)
                    return {"CANCELLED"}
                _ap_tag(o, "BODY", level=0, chain=0)
                _ap_link_phys_collection(o, coll)
                made.append(o)
                fresh.append(o)
                by_bone.setdefault(nm, []).append(o)

            # ひじ・ひざ：関節のボーン位置に球を足す（カプセルはボーン全体を覆う）。
            # 曲げたときにカプセル2本の間へ布が入る隙間を球で埋める。
            if s.ap_body_joint_spheres and verts and _ap_joint_sphere_bone(nm):
                pv = []
                pp = pb.parent
                while pp is not None and pp.name not in verts_by_bone:
                    pp = pp.parent
                if pp is not None:
                    pv = verts_by_bone.get(pp.name, [])
                r_hint = max((p[2][0] for p in parts), default=0.0)
                jr = _ap_joint_sphere_radius(verts, pv, head, end - head, r_hint,
                                             s.ap_cage_margin, q=s.ap_cage_quantile)
                if jr:
                    o = _ap_create_rigid(
                        context, root, _ap_suffix_name(nm, "関節"), "SPHERE",
                        head, basis, (jr, 0.0, 0.0),
                        rb_type="0", bone=nm, group=gnum, mask=bmask,
                        mass=_AP_STATIC_MASS, friction=0.5, restitution=0.0,
                        lin_damp=0.5, ang_damp=0.5,
                    )
                    if o is not None:
                        _ap_tag(o, "BODY", level=0, chain=0)
                        _ap_link_phys_collection(o, coll)
                        made.append(o)
                        fresh.append(o)
                        by_bone.setdefault(nm, []).append(o)

            context.view_layer.update()     # 高速生成ぶんの matrix_world を確定
            # 消した剛体を参照していたジョイントを、作り直した剛体のうち
            # いちばん近いものへつなぎ直す
            for j, attr in relink:
                rbc = getattr(j, "rigid_body_constraint", None)
                if rbc is None or not fresh:
                    continue
                jp = j.matrix_world.translation
                try:
                    setattr(rbc, attr, min(
                        fresh, key=lambda o: (o.matrix_world.translation - jp).length))
                    relinked += 1
                except Exception:
                    pass

        # 作り直せなかった部位（頂点が足りない等）を指していたジョイントは空のまま残る。
        # 同じボーン → 親筋 の順で、残っている剛体へ繋ぐ。
        open_refs = []
        for j, attr, nm in relink_all:
            try:
                rbc = j.rigid_body_constraint
                if rbc is not None and getattr(rbc, attr) is None:
                    open_refs.append((j, rbc, attr, nm))
            except ReferenceError:
                pass
        if open_refs:
            anchors = _ap_rigid_by_bone(root, guards=False)
            for j, rbc, attr, nm in open_refs:
                other = rbc.object2 if attr == "object1" else rbc.object1
                tgt = _ap_anchor_for_bone(arm, nm, anchors, at=j.matrix_world.translation,
                                          skip=other, include_self=True)
                if tgt is not None:
                    try:
                        setattr(rbc, attr, tgt)
                        relinked += 1
                    except Exception:
                        pass
        # 体が無いあいだ空になっていた根元のジョイント（体を消してから作り直した等）もここで繋ぐ
        relinked += _ap_heal_joints(root, arm)["relinked"]

        # 物理が設定されている（設定される）メッシュに触れないよう、細くして位置を寄せる
        avoid = None
        if getattr(s, "ap_body_avoid_phys", False) and made and meshes:
            context.view_layer.update()
            b_alias = set()
            for _a in alias.values():
                b_alias |= set(_a)
            have_phys2 = {o.mmd_rigid.bone for o in _iter_descendants(root)
                          if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"}
            pnames = {n for n, _h, _t in _ap_phys_bone_segments(arm, b_alias, meshes, have_phys2)}
            hz2 = [(arm.matrix_world @ pb.head).z for pb in arm.pose.bones]
            hgt2 = (max(hz2) - min(hz2)) if hz2 else 20.0
            Pp = _ap_phys_mesh_points(arm, meshes, pnames)
            avoid = _ap_body_avoid_phys(made, Pp, hgt2 * s.ap_body_avoid_clear)
            context.view_layer.update()
        _ap_renumber(context, root, made, "RIGID_BODY")
        _ap_sort_after(context, root)
        _post_apply_refresh(context)
        _ap_restore_mode(context, prev)
        msg = "体の基礎剛体 %d 個を作成" % len(made)
        if inner_dropped:
            msg += "（袖など、体より外に広がるメッシュは太さの計測から外しました）"
        if avoid and avoid["changed"]:
            msg += ("（物理のあるメッシュに触れないよう %d 個を細くして寄せました。いちばん細くしたもので元の %d%%）"
                    % (avoid["changed"], round(100 * avoid["min_ratio"])))
        if avoid and avoid["short"]:
            msg += "（%d 個は、下限まで細くしても離しきれませんでした）" % avoid["short"]
        if removed:
            msg += "（既存 %d 個を作り直し）" % removed
        if relinked:
            msg += " / ジョイント %d 本をつなぎ直し" % relinked
        if skipped:
            msg += " / 既に剛体があるので飛ばした: %d 件" % len(skipped)
        if swallowed:
            msg += (" / 体のメッシュの内側から生えていて避けきれない物理ボーン: %d 点"
                    % swallowed)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# =====================================================================
# ③-5 グループ分けと非衝突グループ（干渉設定）の自動決定
# =====================================================================
class MMDPBE_OT_ap_assign_groups(Operator):
    bl_idname = "mmd_pbe.ap_assign_groups"
    bl_label = "グループ/干渉を自動設定"
    bl_description = ("プリセットごとに衝突グループ番号を割り振り、"
                      "非衝突グループ（干渉設定）を自動で組み立てる")
    bl_options = {"REGISTER", "UNDO"}

    only_group: StringProperty(default="", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        _ap_up_sync_groups(s)
        plan = _ap_group_plan(s, root)
        if not plan:
            self.report({"WARNING"}, "このアドオンで作った剛体がありません（先に剛体を作ってください）")
            return {"CANCELLED"}
        n = 0
        n_adopted = 0
        for o in _iter_descendants(root):
            if _mmd_type(o) != "RIGID_BODY":
                continue
            if o.get(_AP_ADOPT_KEY):
                n_adopted += 1          # 取り込んだ剛体は、モデルの元の衝突グループと非衝突のままにする
                continue
            ek = _ap_entry_key(o)
            ent = plan.get(ek)
            if ent is None:
                continue
            if self.only_group and not (ek == self.only_group
                                        or ek == "GUARD:" + self.only_group):
                continue
            if _ap_apply_group(o, ent[0], ent[1]):
                n += 1
        _ap_sup_root_masks(root)        # 房の根元は、自動設定のあとも体と当てない
        # 腕と当てない: 布のグループ番号が変わっていても、腕の剛体の側を合わせ直す
        try:
            _mm, _rb2, _mo2 = _import_mmd_tools_api()
            _autophys._ap_arm_nocol_sync(root, _mm.FnModel.find_armature_object(root) if _mm is not None else None)
        except Exception:
            pass
        used = sorted(plan)
        _post_apply_refresh(context)
        self.report({"INFO"}, "%d 個の剛体にグループ/干渉を設定しました（プリセット %d 種: %s）%s"
                    % (n, len(used), " ".join("%s=%d" % (k, plan[k][0]) for k in used),
                       "。取り込んだ剛体 %d 個は元の設定のままです" % n_adopted if n_adopted else ""))
        return {"FINISHED"}


# =====================================================================
# ③-4 グラデーション一括設定（根元→末端）
# =====================================================================
class MMDPBE_OT_ap_gradient(Operator):
    bl_idname = "mmd_pbe.ap_gradient"
    bl_label = "グラデーション適用"
    bl_description = ("連鎖の根元から末端へ向かって、質量・減衰・回転制限・移動制限を"
                      "少しずつ変えながら一括設定する"
                      "（スカートなら各列の上から下へ、髪なら房ごとに根元から毛先へ）")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        if s.ap_grad_scope == "SELECTED":
            rigids = [o for o in context.selected_objects if _mmd_type(o) == "RIGID_BODY"]
            joints = [o for o in context.selected_objects if _mmd_type(o) == "JOINT"]
        else:
            rigids = _ap_scope_objs(root, s, "RIGID_BODY")
            joints = _ap_scope_objs(root, s, "JOINT")
        # 重力バランサーのおもりと、それを固定するジョイントは対象外（あとで作り直す）
        rigids = [o for o in rigids if not _ap_is_balancer(o)]
        joints = [o for o in joints if not _ap_is_balancer(o)]
        if not rigids and not joints:
            self.report({"WARNING"}, "対象がありません")
            return {"CANCELLED"}
        nr = 0
        for o, t in _ap_chain_levels(rigids):
            if _ap_grad_rigid(o, t, s):
                nr += 1
        nj = 0
        cols_cache = {}
        for o, t in _ap_chain_levels(joints):
            if _ap_grad_joint(o, t, s, cols=_ap_cols_of(root, o, cols_cache)):
                nj += 1
        # 段情報の無いもの（手で作った剛体など）は名前順で均等割り
        rest_r = [o for o in rigids if o.get(_AP_LEVEL_KEY) is None]
        if rest_r:
            n = len(rest_r)
            for i, o in enumerate(sorted(rest_r, key=lambda x: x.name)):
                if _ap_grad_rigid(o, 0.0 if n == 1 else i / (n - 1), s):
                    nr += 1
        rest_j = [o for o in joints if o.get(_AP_LEVEL_KEY) is None]
        if rest_j:
            n = len(rest_j)
            for i, o in enumerate(sorted(rest_j, key=lambda x: x.name)):
                if _ap_grad_joint(o, 0.0 if n == 1 else i / (n - 1), s,
                                  cols=_ap_cols_of(root, o, cols_cache)):
                    nj += 1
        # 重力バランサーのおもりは、剛体の質量と減衰から決まるので作り直す。
        # 選択中だけに適用したときは、いまある分を同じ設定で作り直すだけ（オン・オフは変えない）。
        nb = 0
        by_sel = s.ap_grad_scope == "SELECTED"
        # 長い房の幹と枝は、グラデーションの値を上書きして入れ直す（おもりは質量で決まるので先に）
        for unit in sorted({_ap_unit_of(o) for o in rigids} - {""}):
            has = bool(_ap_supports_of(root, unit))
            if not has and (by_sel or not s.ap_sup_on):
                continue
            st = _ap_supports_build(context, root, unit, s, force=(True if by_sel else None),
                                    use_cfg=by_sel)
            if st["made"] or st["removed"]:
                _ap_sort_after(context, root)
        for unit in sorted({_ap_unit_of(o) for o in rigids} - {""}):
            has = bool(_ap_balancers_of(root, unit)[0])
            if not has and (by_sel or not s.ap_bal_on):
                continue
            st = _ap_balancers_build(context, root, unit, s, force=(True if by_sel else None),
                                     use_cfg=by_sel)
            nb += st["made"]
            if st["made"] or st["removed"]:
                _ap_sort_after(context, root)
        _post_apply_refresh(context)
        self.report({"INFO"}, "剛体 %d 個 / ジョイント %d 個へグラデーションを適用しました%s"
                    % (nr, nj, "（重力バランサーのおもり %d 個を作り直し）" % nb if nb else ""))
        return {"FINISHED"}


def _ap_cols_of(root, o, cache):
    """ジョイント o の物理の列数（列数でゆるめる設定用）。

    作成時に記録した値があればそれ。記録の無い古い物理は、同じプリセットの剛体の
    列の数から数える。1本物理（髪・紐・尻尾・胸）と、横・斜めジョイントの無い作りは
    0（対象外）。"""
    try:
        c = o.get(_AP_COLS_KEY)
    except Exception:
        c = None
    if c is not None:
        return int(c)
    tag = _ap_tag_of(o)
    if tag not in cache:
        n = 0
        if tag and root is not None and _ap_up_base_of_key(tag) not in _AP_SINGLE_STRAND:
            js = _ap_tagged(root, tag, "JOINT")
            if any(j.get(_AP_JKIND_KEY) in ("S", "D") or j.get(_AP_SIDE_KEY) for j in js):
                n = len({r.get(_AP_CHAIN_KEY) for r in _ap_tagged(root, tag, "RIGID_BODY")})
        cache[tag] = n
    return cache[tag]


# =====================================================================
# ③-2/③-3 選んだボーンから剛体＋縦/横ジョイントを生成
# =====================================================================
# 「表示枠の名前で物理を作る」から、選択の代わりに使うボーン名を渡すための入れ物。
# 中身が None でなければ、画面の選択より優先する（呼んだ側が必ず None に戻す）。
_AP_BONE_OVERRIDE = [None]
# グループ名を外から指定するための入れ物（表示枠から作る＝枠名、作り直し＝元のグループ名）。
_AP_UNIT_OVERRIDE = [None]
_AP_UNIT_KEEP = [None]          # 作り直しのときに引き継ぐ (重なり順, 質量の倍率)。古い剛体を消す前に、呼ぶ側が入れる
# True の間は「末端のボーンを除く」を効かせない。作ったときの記録が無い古い物理を作り直すとき、
# 渡されるのは剛体のあるボーンだけ（末端はもう除かれている）なので、もう1段削らないようにする。
_AP_SKIP_TIP_OFF = [False]
# 部位ごとに分けて作っている最中の目印（分けたあとの1部位ぶんの作成では、もう一度分けない）。
_AP_PART_BUSY = [False]


def _ap_delete_on_bones(root, bones):
    """そのボーンに付いた、このアドオンで作った物理（剛体と、それに繋がるジョイント）を消す。
    体の基礎剛体とガードは残す。消した数を返す。"""
    bs = set(bones)
    rigids = [o for o in _iter_descendants(root)
              if _mmd_type(o) == "RIGID_BODY" and _ap_tag_of(o) not in ("", "BODY", "GUARD")
              and o.mmd_rigid.bone in bs]
    if not rigids:
        return 0
    rs = set(rigids)
    # 重力バランサーのおもりは関連ボーンを持たないので、持ち主が消えるものを一緒に消す
    for o in _iter_descendants(root):
        if _mmd_type(o) == "JOINT" and _ap_is_balancer(o):
            c = o.rigid_body_constraint
            if c is not None and c.object1 in rs and c.object2 is not None and c.object2 not in rs:
                rigids.append(c.object2)
    rs = set(rigids)
    joints = []
    for o in _iter_descendants(root):
        if _mmd_type(o) != "JOINT" or not _ap_tag_of(o):
            continue
        c = o.rigid_body_constraint
        if c is not None and (c.object1 in rs or c.object2 in rs):
            joints.append(o)
    n = 0
    for o in joints + rigids:          # 先にジョイント、あとで剛体
        try:
            bpy.data.objects.remove(o, do_unlink=True)
            n += 1
        except Exception:
            pass
    _purge_dead_physics(root)
    return n


def _ap_unit_auto_name(root, arm, names, key):
    """グループ名を自動で決める。選んだボーンが全部ひとつの表示枠（物理用の枠）に入っていれば
    その枠の名前、そうでなければプリセットの名前。"""
    try:
        from . import ops_ap_frames as _fr
        fname = _fr._ap_fr_frame_of_bones(root, arm, names)
        if fname:
            return fname
    except Exception:
        pass
    return _ap_group_label(key)


def _ap_selected_bone_names(context, arm, s):
    """物理を付ける／ロールを直すボーン名。
    編集モードなら編集ボーンの選択、それ以外はポーズボーンの選択 → 一覧の選択 → アクティブ。"""
    if _AP_BONE_OVERRIDE[0] is not None:
        return [nm for nm in _AP_BONE_OVERRIDE[0] if arm.pose.bones.get(nm) is not None]
    # いまのモードで画面に見えている選択だけを使う。
    # 以前は編集モードで選択が空だと、裏に残っているポーズ側の選択（前に選んだボーン）へ
    # 切り替わり、選んでいないボーンに物理が付いていた。アクティブボーンへの切り替えもやめた。
    if arm.mode == "EDIT":
        return [eb.name for eb in arm.data.edit_bones
                if eb.select and not eb.hide and _ap_bone_shown(eb)]
    names = [pb.name for pb in arm.pose.bones
             if pb.select and not getattr(pb, "is_mmd_shadow_bone", False)
             and not getattr(pb, "hide", False) and not pb.bone.hide
             and _ap_bone_shown(pb.bone)]
    if not names and arm.mode != "POSE":
        # オブジェクトモードでは、PMXE のボーン一覧でチェックしたものも使える
        names = [it.name for it in s.pmxe_bones
                 if it.select and arm.pose.bones.get(it.name)]
    return names


def _ap_bone_shown(bone):
    """ボーンが表示されているグループ（ボーンコレクション）に入っているか。
    隠してあるグループのボーンは、選択フラグが残っていても選択とみなさない。"""
    try:
        cols = bone.collections
    except Exception:
        return True
    if not len(cols):
        return True
    return any(getattr(c, "is_visible_effectively", True) for c in cols)


def _ap_run_fix_roll(context, arm, names, s):
    """選択ボーンのロールを中心へ向ける。(直した本数, 中心xy) を返す。
    編集モードに入って戻る。アーマチュアが隠れていても一時的に出す。"""
    cx, cy = _ap_roll_center_xy(arm, names, s.ap_roll_center, context.scene.cursor.location)
    prev_obj = context.view_layer.objects.active
    prev_mode = prev_obj.mode if prev_obj is not None else "OBJECT"
    if prev_obj is not None and prev_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    was_hidden = arm.hide_viewport, arm.hide_get()
    arm.hide_viewport = False
    arm.hide_set(False)
    context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        n = _ap_fix_bone_rolls(arm, names, cx, cy)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        arm.hide_viewport, _h = was_hidden
        if _h:
            arm.hide_set(True)
        if prev_obj is not None and prev_obj is not arm:
            context.view_layer.objects.active = prev_obj
        if prev_obj is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
    return n, (cx, cy)


class MMDPBE_OT_ap_fix_roll(Operator):
    bl_idname = "mmd_pbe.ap_fix_roll"
    bl_label = "ロールを中心へ向ける"
    bl_description = ("選択ボーン（スカートなどの物理ボーン）のロールを、ローカルZ軸が"
                      "水平に体（スカート）の中心軸を向くように揃える。"
                      "板の厚み方向＝Z・幅＝X になり、「ボーンロール」で剛体を置く土台になる。"
                      "Blenderの「ロールの再計算→カーソル」をスカートの中心でかけたのと同じ")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, arm, _meshes = _ap_context(context, self)
        if root is None:
            return {"CANCELLED"}
        names = _ap_selected_bone_names(context, arm, s)
        if not names:
            self.report({"ERROR"}, "ロールを揃えたいボーンを選択してください"
                        "（編集モードでは編集モードの選択、ポーズモードではポーズの選択を使います）")
            return {"CANCELLED"}
        n, (cx, cy) = _ap_run_fix_roll(context, arm, names, s)
        self.report({"INFO"}, "ボーン %d 本のロールを中心 (%.2f, %.2f) へ向けました" % (n, cx, cy))
        return {"FINISHED"}


def _ap_loop_nocollide(root, bodies, skip):
    """bodies（チェーンの剛体）が、置いた時点で重なっているほかの剛体のグループと当たらないようにする。
    鎖はスカートの上に乗っていることが多く、当てたままだと最初から押し出されて外へはじかれ、暴れる。
    戻り値: (設定を変えた剛体の数, 当たらなくしたグループ番号（1〜16）のリスト)"""
    others = [x for x in _iter_descendants(root)
              if _mmd_type(x) == "RIGID_BODY" and x not in skip and x.data is not None]
    cache = {}
    groups = set()
    for b in bodies:
        vb = _world_verts(b)
        if not vb:
            continue
        cb = sum(vb, Vector()) / len(vb)
        rb = max((p - cb).length for p in vb)
        for x in others:
            g = int(x.mmd_rigid.collision_group_number)
            if g in groups:
                continue
            if x.name not in cache:
                vo = _world_verts(x)
                if vo:
                    co = sum(vo, Vector()) / len(vo)
                    cache[x.name] = (vo, co, max((p - co).length for p in vo))
                else:
                    cache[x.name] = None
            c = cache[x.name]
            if c is None or (c[1] - cb).length > c[2] + rb:
                continue
            if _gjk_intersect(vb, c[0]):
                groups.add(g)
    n = 0
    for b in bodies:
        m = list(b.mmd_rigid.collision_group_mask)
        changed = False
        for g in groups:
            if 0 <= g < 16 and not m[g]:
                m[g] = True
                changed = True
        if changed:
            b.mmd_rigid.collision_group_mask = m
            n += 1
    return n, sorted(g + 1 for g in groups)


def _ap_theory_apply(s, arm, names):
    """選んだボーン names の段数と長さから、理論値（ap_theory.values）を設定 s へ入れる。
    入れるのは、質量（等比）・減衰（全段同じ）・逆ジョイント・横と斜めのジョイントの固定。
    戻り値は ap_theory.values の結果に cols（列数）を足したもの。ボーンが無ければ None。"""
    if s.ap_skip_saki:
        names = [nm for nm in names if not _ap_is_saki_bone(arm, nm)]
    chains = _ap_chains_from_bones(arm, names) if names else []
    if not chains:
        return None
    rows = max(len(c) for c in chains)
    sca = arm.matrix_world.to_scale()
    sca = (abs(sca.x) + abs(sca.y) + abs(sca.z)) / 3.0
    lens = [((_autophys._ap_bone_end(arm, pb) - arm.matrix_world @ pb.head).length if _autophys._ap_is_dummy_tip(pb)
             else pb.bone.length * sca) for c in chains for pb in c if pb.bone.length > 1e-6]     # 仮の先の長さ 1 は使わない
    if not lens:
        return None
    bl = sum(lens) / len(lens)
    keep = bool(getattr(s, "ap_theory_keep", False))
    # 手で変えた欄（質量・減衰・横と斜め）は、理論値で上書きしない
    edited = _autophys._ap_user_edited(s)
    if edited:
        saved = {n: tuple(getattr(s, n)) if hasattr(getattr(s, n), "__len__") else getattr(s, n)
                 for g in edited for n in _autophys._AP_AUTO_GROUPS[g]}
    v = _ap_theory.values(rows, bl, zeta=float(s.ap_theory_zeta), mass_top=float(s.ap_mass_top) if s.ap_mass_top > 1e-6 else 1.0,
                          side_bend_deg=0.0 if keep else float(getattr(s, "ap_theory_bend", 0.0)))
    s.ap_grad_mass = True
    s.ap_mass_geo = True
    s.ap_mass_top = v["mass_top"]
    s.ap_mass_bottom = v["mass_bottom"]
    s.ap_grad_damp = True
    s.ap_lin_damp_top = s.ap_lin_damp_bottom = v["lin_damp"]
    s.ap_ang_damp_top = s.ap_ang_damp_bottom = v["ang_damp"]
    # 逆ジョイントは決めない（プリセットで逆ジョイントを作らない。ユーザー指示 2026-11-27）
    # 横・斜めのジョイントは、移動を止める（遊びがあると、戻す力が無いかぎり震える）。
    # 回転は X（布が体に沿って丸まる向き）だけ「横のしなり」ぶん開ける。全部止めると板のまま動いて硬く見える
    z3 = (0.0, 0.0, 0.0)
    bx = float(v["side_ang_x"])
    s.ap_grad_lin = True
    s.ap_grad_ang = True
    for pre in ("s_", "d_"):
        for suf in ("top", "bottom"):
            for kind in ("lin", "ang"):
                up = (bx, 0.0, 0.0) if kind == "ang" else z3
                setattr(s, "ap_%s%s_upper_%s" % (pre, kind, suf), up)
                setattr(s, "ap_%s%s_lower_%s" % (pre, kind, suf), (-up[0], 0.0, 0.0))
    # 横の遊び: 元のモデルのような柔らかさ。横・斜めの移動を、根元 0 → 先端 ±play になだらかに開け、戻すバネ 50 を付ける。
    # 回転は 3 軸とも、根元 0 → 先端 ±しなり。震えは増える（モデル A の静止: 遊び 0 で 197 画素、1.2 で 1978。元のモデルは 9968）。
    # バネ無しだと 5568、バネ 20 で 2362、50 で 1978、200 だと暴れる（3955）
    play = 0.0 if keep else max(0.0, float(getattr(s, "ap_theory_play", 0.0)))
    v["side_play"] = play
    for pre in ("s_", "d_"):
        for suf in ("top", "bottom"):
            setattr(s, "ap_%sspring_lin_%s" % (pre, suf), (50.0, 50.0, 50.0) if play > 1e-6 else z3)
        if play > 1e-6:
            setattr(s, "ap_%slin_upper_bottom" % pre, (play, play, play))
            setattr(s, "ap_%slin_lower_bottom" % pre, (-play, -play, -play))
            setattr(s, "ap_%sang_upper_top" % pre, z3)
            setattr(s, "ap_%sang_lower_top" % pre, z3)
            setattr(s, "ap_%sang_upper_bottom" % pre, (bx, bx, bx))
            setattr(s, "ap_%sang_lower_bottom" % pre, (-bx, -bx, -bx))
    if getattr(s, "ap_theory_keep", False):
        # 形を保つ: 縦の回転も止める（移動は元から 0）。根元の「外へだけ開く」も使わない
        for suf in ("top", "bottom"):
            setattr(s, "ap_ang_upper_%s" % suf, z3)
            setattr(s, "ap_ang_lower_%s" % suf, z3)
        s.ap_root_open = False
    if edited:
        for n, val in saved.items():
            setattr(s, n, val)
    # 理論値を入れた欄は「自動の値」として覚え直す（手で変えた欄は、手の値のまま覚えない）
    _autophys._ap_auto_stamp(s, [g for g in ("MASS", "DAMP", "SIDE", "VANG") if g not in edited])
    v["cols"] = len(chains)
    v["keep"] = bool(getattr(s, "ap_theory_keep", False))
    v["edited"] = sorted(edited)
    return v


def _ap_theory_text(v):
    """理論値を入れた結果の、報告用の 1 行。"""
    return ("%d 段 × %d 列・ボーン長 %.2f（全長 %.1f）: 減衰 %.6g（揺り返し %.2f）、質量 %.3g → %.3g（1 段ごとに %.2f 倍）、"
            "逆ジョイント%s、横・斜めは%s（しなり ±%.0f°）%s。ロックした関節 1 個の曲がり %.1f°、回転バネの上限 %.3g" % (
                v["rows"], v["cols"], v["bone_len"], v["length"], v["lin_damp"], v["zeta"], v["mass_top"], v["mass_bottom"],
                v["mass_ratio"], "あり" if v["reverse"] else "なし",
                ("先端で ±%.2g の遊びとバネ 50" % v["side_play"]) if v.get("side_play", 0) > 1e-6 else "移動を固定",
                math.degrees(v["side_ang_x"]), "、縦も固定（形を保つ）" if v.get("keep") else "",
                v["soft_lock_deg"], v["spring_rot_max"]))


class MMDPBE_OT_ap_theory(Operator):
    bl_idname = "mmd_pbe.ap_theory"
    bl_label = "段数から理論値を入れる"
    bl_description = ("選んだボーンの段数（ボーンの数）と長さから、質量・減衰・ジョイントの値を計算して、下の設定へ入れる。"
                      "段が多いほど、先へ向けて軽くし、逆ジョイントを足す（10 回の計算では、6 段を超える鎖を支えきれず震えるため）。"
                      "減衰は「揺り返し」と布の全長から決める（長い布ほど小さい値）。"
                      "横・斜めのジョイントは移動を止め（遊びがあると震える）、回転は「横のしなり」ぶんだけ開ける。"
                      "入れたあとで、数値は自由に変えられる")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root, arm, meshes = _ap_context(context, self)
        if root is None:
            return {"CANCELLED"}
        names = _ap_selected_bone_names(context, arm, s)
        v = _ap_theory_apply(s, arm, names)
        if v is None:
            self.report({"ERROR"}, "物理を付けたいボーンを選択してください（段数と長さを数えます）")
            return {"CANCELLED"}
        self.report({"INFO"}, "理論値を入れました。" + _ap_theory_text(v))
        return {"FINISHED"}


# 消した機能（4.265.0）。パネルに無いので、前にオンにした値が見えないまま効かないよう、作るときに必ず切る
_AP_RETIRED = (
    ("ap_top_shape", "NONE"),       # 上の段の形（「何段目まで」と同じ）
    ("ap_cols_loosen", False),      # 列数でジョイントをゆるめる
    ("ap_root_open", False),        # 根元は外へだけ開く
    ("ap_spring_auto", False),      # バネを重さと長さから決める
    ("ap_hold_gravity", False),     # 重力で垂れる向きを止める
    ("ap_sup_on", False),           # 形を保つ（重力で回る向きを止める）
    ("ap_bal_on", False),           # 重力バランサー
)


def _ap_retired_off(s):
    """消した機能の設定を切る。変えた数を返す。"""
    n = 0
    for k, v in _AP_RETIRED:
        try:
            if hasattr(s, k) and getattr(s, k) != v:
                setattr(s, k, v)
                n += 1
        except Exception:
            pass
    return n


def _ap_preset_no_rev_diag(s):
    """プリセットでは、逆ジョイントと斜めジョイントを作らない（ユーザー指示 2026-11-27）。
    手でオンにすれば作れる。"""
    s.ap_reverse_joints = False
    s.ap_diag_joints = False


class MMDPBE_OT_ap_chain_build(Operator):
    bl_idname = "mmd_pbe.ap_chain_build"
    bl_label = "選択ボーンに物理を作る"
    bl_description = ("選択中のボーンを親子の連鎖ごとに分け、各ボーンに剛体を作って"
                      "縦ジョイントでつなぐ。横ジョイントを入れればスカートのように"
                      "輪になった布も作れる。作った物理はグループとして一覧に並び、"
                      "あとから選んで作り直したり数値を変えたりできる")
    bl_options = {"REGISTER", "UNDO"}

    overwrite: BoolProperty(
        name="既存を作り直す", default=True, options={"HIDDEN", "SKIP_SAVE"},
        description="そのボーンにこのアドオンで作った物理がすでにあれば、消してから作る"
                    "（体の基礎剛体とガードは残す）")

    def _selected_bone_names(self, context, arm, s):
        return _ap_selected_bone_names(context, arm, s)

    def _build_parts(self, context, s, root, arm, parts, names_all):
        """部位ごとに分けて作る。1部位ずつ、このオペレータ自身を呼び直す（グループ名は共通）。"""
        prev = _ap_leave_edit(context)
        if self.overwrite:
            if _ap_delete_on_bones(root, names_all) and context.view_layer.objects.active is None:
                try:
                    context.view_layer.objects.active = arm
                except Exception:
                    pass
        _ap_up_sync_groups(s)
        key = s.ap_group
        outer_unit = _AP_UNIT_OVERRIDE[0]
        outer_bones = _AP_BONE_OVERRIDE[0]
        unit = (outer_unit or s.ap_unit_name.strip()
                or _ap_unit_auto_name(root, arm, names_all, key))
        done, failed, offset = [], [], 0
        _AP_PART_BUSY[0] = True
        _AP_UNIT_OVERRIDE[0] = unit
        _AP_HEAL_HOLD[0] += 1
        try:
            for pnames in parts:
                label = _ap_part_base(pnames[0])
                before = set(_ap_unit_objs(root, unit))
                _AP_BONE_OVERRIDE[0] = list(pnames)
                try:
                    context.view_layer.objects.active = arm
                    r = bpy.ops.mmd_pbe.ap_chain_build(overwrite=False)
                except RuntimeError as e:
                    failed.append("%s（%s）" % (label, str(e).strip().splitlines()[-1]))
                    continue
                if "FINISHED" not in r:
                    failed.append(label)
                    continue
                # 列の番号がグループの中で重ならないよう、部位ごとにずらす
                new = [o for o in _ap_unit_objs(root, unit) if o not in before]
                cmax = -1
                for o in new:
                    c = o.get(_AP_CHAIN_KEY)
                    if c is None:
                        continue
                    cmax = max(cmax, int(c))
                    if offset:
                        o[_AP_CHAIN_KEY] = int(c) + offset
                offset += cmax + 1
                cols = len({o.get(_AP_CHAIN_KEY) for o in new if _mmd_type(o) == "RIGID_BODY"})
                done.append("%s %d列" % (label, cols))
        finally:
            _AP_PART_BUSY[0] = False
            _AP_UNIT_OVERRIDE[0] = outer_unit
            _AP_BONE_OVERRIDE[0] = outer_bones
            _AP_HEAL_HOLD[0] = max(0, _AP_HEAL_HOLD[0] - 1)
        _ap_heal_joints(root, arm)
        sup = _ap_supports_build(context, root, unit, s) if done else None
        if sup and (sup["made"] or sup["removed"]):
            _ap_sort_after(context, root)
            _post_apply_refresh(context)
        bal = _ap_balancers_build(context, root, unit, s) if done else None
        if bal and (bal["made"] or bal["removed"]):
            _ap_sort_after(context, root)
            _post_apply_refresh(context)
        if done and _autophys._ap_breast_build(context, root, unit, s)["made"]:
            _ap_sort_after(context, root)
            _post_apply_refresh(context)
        if not outer_unit:
            s.ap_unit_name = ""
        _ap_restore_mode(context, prev)
        if not done:
            self.report({"ERROR"}, "物理を作れませんでした: " + "、".join(failed))
            return {"CANCELLED"}
        plabel = _ap_group_label(key)
        msg = ("%s: 部位ごとに %d 組へ分けて作りました（%s）。別の部位どうしは横ジョイントで繋ぎません"
               % (unit if unit == plabel else "%s（%s）" % (unit, plabel), len(done), " / ".join(done)))
        if sup and sup["strands"]:
            msg += "（長い房 %d 本を支えました）" % sup["strands"]
        if bal and bal["made"]:
            msg += "（重力バランサーのおもり %d 個、いちばん重いもので質量 %.1f）" % (bal["made"], bal["max_mass"])
        if failed:
            msg += " ／ 作れなかった部位: " + "、".join(failed)
        self.report({"WARNING"} if failed else {"INFO"}, msg)
        return {"FINISHED"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        _ap_retired_off(s)
        root, arm, meshes = _ap_context(context, self)
        if root is None:
            return {"CANCELLED"}
        names = self._selected_bone_names(context, arm, s)
        if not names:
            self.report({"ERROR"}, "物理を付けたいボーンを選択してください"
                        "（編集モードでは編集モードの選択、ポーズモードではポーズの選択を使います）")
            return {"CANCELLED"}
        # 先ボーン（名前が「先」で終わる末端の目印ボーン）は対象外にする。
        # names_all は外す前の一覧。既存の物理の削除と、グループの記録にはこちらを使う
        # （前に先ボーンへ作った剛体も消えるように。設定をオフに戻して作り直せば先ボーンにも作れるように）。
        names_all = list(names)
        saki = set()
        if s.ap_skip_saki:
            saki = {nm for nm in names if _ap_is_saki_bone(arm, nm)}
            names = [nm for nm in names if nm not in saki]
            if not names:
                self.report({"ERROR"}, "選んだボーンは先ボーンだけです（「先ボーンは対象外」がオンです）")
                return {"CANCELLED"}
        # 「作るたびに理論値を入れる」: この選択の段数と長さから、質量・減衰・ジョイントの値を入れてから作る
        # （部位ごとに分けて作るときは、部位ごとにここを通るので、部位ごとの値になる）
        if getattr(s, "ap_theory_auto", False):
            _ap_theory_apply(s, arm, names)
        # 布（横・斜めジョイントを張る作り）は、部位ごとに分けて作る。
        # 上着・襟・袖ベルトが同じ選択に入っていても、別の部位どうしは繋がない。
        if (s.ap_part_split and (s.ap_side_joints or s.ap_diag_joints) and not _AP_PART_BUSY[0]):
            pchains = _ap_chains_from_bones(arm, names)
            groups = _ap_part_groups(arm, pchains) if pchains else []
            if len(groups) > 1:
                parts = []
                for g in groups:
                    pn = [pb.name for ci in g for pb in pchains[ci]]
                    have = set(pn)
                    # その部位の先ボーンも一緒に渡す（末端を除く設定が二重に効かないようにするため）
                    pn += [nm for nm in names_all if nm in saki and arm.pose.bones[nm].parent is not None
                           and arm.pose.bones[nm].parent.name in have]
                    parts.append(pn)
                return self._build_parts(context, s, root, arm, parts, names_all)
        fixed = 0
        if s.ap_orient == "ROLL" and s.ap_roll_auto_fix:
            # 先にロールを中心へ向けてから、そのロールで剛体を置く
            fixed, _c = _ap_run_fix_roll(context, arm, names, s)
        prev = _ap_leave_edit(context)
        _ap_template_reset()

        chains = _ap_chains_from_bones(arm, names)
        if not chains:
            self.report({"ERROR"}, "ボーンの連鎖を取り出せませんでした")
            _ap_restore_mode(context, prev)
            return {"CANCELLED"}
        # 横・斜めジョイントは隣の列どうしをつなぐので、列を体のまわりの位置の順に並べる（名前の順だと、
        # L/R の名前で左右が交互に並び、離れた列どうしがつながる）。途切れた所がある並びは輪を閉じない
        side_loop = bool(s.ap_side_loop)
        if (s.ap_side_joints or s.ap_diag_joints) and len(chains) >= 2:
            chains, chains_open = _ap_order_chains_spatial(arm, chains)
            if chains_open:
                side_loop = False
        # チェーン（両端固定）: 先端どうしが同じ位置で出会う列の組。合流点をジョイントでつなぐ。
        # 列は並べ替えられることがあるので、先頭のボーン名で覚えておく
        meet_names = []
        if s.ap_close_loop:
            meet_names = [(chains[i][0].name, chains[j][0].name) for i, j in _ap_meeting_chains(arm, chains)]
        meet_first = {nm for pair in meet_names for nm in pair}
        if s.ap_skip_tip and not _AP_SKIP_TIP_OFF[0]:
            # 各列の先端ボーンは剛体なしにする（手付けモデルの作り方）。
            # 先端まで剛体を付けると、裾の先が1段ぶん余計に伸びて体に被る。
            # 先ボーンを外した列は、もう末端が除かれているので、さらに1段は削らない。
            # 合流する列（チェーン）は、先端の剛体どうしをつなぐので削らない。
            # 末端ボーンが布（裾のウェイト）を持っている列も削らない。省くと裾が剛体で覆われない（4.176.0）
            _tipw = (_ap_collect_weighted(context, meshes, {ch[-1].name for ch in chains}, s.ap_min_weight)
                     if meshes else {})
            _soft0 = getattr(s, "ap_method", "CURVED") == "SOFT"

            def _tip_done(ch):
                if (bool(saki) and any(c.name in saki for c in ch[-1].children)) or ch[0].name in meet_first:
                    return True
                _pb = ch[-1]
                return _ap_tip_has_cloth(_tipw.get(_pb.name, ()), arm.matrix_world @ _pb.head,
                                         _ap_bone_end(arm, _pb), root_ok=_soft0)
            chains = [(ch if _tip_done(ch) else ch[:-1]) for ch in chains
                      if len(ch) >= 2 or _tip_done(ch)]
            if not chains:
                self.report({"ERROR"}, "末端を除くと剛体を作るボーンが残りません")
                _ap_restore_mode(context, prev)
                return {"CANCELLED"}
        # 列の並びは、上で体のまわりの位置の順に並べたものを使う（前の _ap_ring_sort は列の平均を中心に
        # 角度で並べていたので、背中側の浅い弧や途切れたスカートで並びが崩れていた）
        # 列ごとの「外向き」。板の厚み方向を外へ向け、幅を円周に沿わせる。
        # 列ごと・段ごとの外向き（面の向き）
        # 向きの決め方。ROLL: ボーンのローカルZ（ロール）を厚み方向に。
        # OUTWARD: 体の中心から見た外向き。AXIS: 長さ方向だけ合わせる。
        orient = s.ap_orient
        if orient == "ROLL":
            radials = _ap_chain_roll_dirs(chains, arm)
        elif orient == "OUTWARD":
            radials = _ap_chain_radials(chains, arm)
        else:
            radials = [[None] * len(c) for c in chains]

        def _rad(ci, li):
            col = radials[ci] if ci < len(radials) else None
            if not col:
                return None
            return col[min(li, len(col) - 1)]

        # 同じボーンにこのアドオンで作った物理が残っていたら、消してから作る（重ねて作らない）
        if self.overwrite:
            if _ap_delete_on_bones(root, names_all) and context.view_layer.objects.active is None:
                # 消したものがアクティブだったら、このモデルのアーマチュアへ戻す
                try:
                    context.view_layer.objects.active = arm
                except Exception:
                    pass
        # 作る物理の目印は、選んでいるプリセットのキー（組み込み＝SKIRT など、追加＝USER:名前）
        _ap_up_sync_groups(s)
        key = s.ap_group
        # グループ名。外から指定（表示枠・作り直し）→ 入力欄 → 自動 の順
        unit = (_AP_UNIT_OVERRIDE[0] or s.ap_unit_name.strip()
                or _ap_unit_auto_name(root, arm, names, key))
        _ue = _ap_units(root).get(unit, {})
        old_cfg = _ap_unit_cfg_parse(_ue.get("cfg", ""))
        # 重なり順と質量の倍率は、同じ名前のグループから引き継ぐ
        unit_keep = (_AP_UNIT_KEEP[0] if _AP_UNIT_KEEP[0] is not None
                     else (_ue.get("order"), _ue.get("mass_mul") or 1.0))
        settings = _ap_group_settings(s)
        if key not in settings:
            settings[key] = (8, False, True)
        all_keys = list(settings)
        masks = _ap_build_masks(settings, all_keys, self_only=_ap_mask_self_only(s))
        gnum = settings[key][0]
        gmask = masks[key]
        coll = _ap_phys_collection(root, key)
        # 根元のぶら下げ先の候補。ガード剛体は入れない（消すとジョイントの剛体Aが空になる）
        by_bone = _ap_rigid_by_bone(root, guards=False)
        # 列数でジョイントをゆるめる設定用の列数。
        # 1本物理（髪・紐・尻尾・胸）と、横ジョイントを張らない作りは対象外（0）。
        ncols = 0
        if (s.ap_side_joints and len(chains) >= 2
                and _ap_up_base_of_key(key) not in _AP_SINGLE_STRAND):
            ncols = len(chains)

        chain_bones = {pb.name for ch in chains for pb in ch}
        wmap = (_ap_collect_weighted(context, meshes, chain_bones, s.ap_min_weight)
                if (meshes and s.ap_fit_mesh) else {})
        # ボーンの区間を先に全部取っておく（隣の列との間隔＝板の横幅に使う）
        # 区間の終点は「同じ列の次の段の根元」。_ap_bone_end はいちばん遠い子を
        # 選ぶので、途中で飾りの枝が生えている列だと別の枝へ飛び、
        # 段の長さが伸び縮みして板がガタガタに並ぶ。
        spans = []
        for ch in chains:
            scol = []
            for li, pb in enumerate(ch):
                head = arm.matrix_world @ pb.head
                end = None
                if li + 1 < len(ch):
                    nxt = arm.matrix_world @ ch[li + 1].head
                    if (nxt - head).length > 1e-5:
                        end = nxt
                if end is None:
                    end = _ap_bone_end(arm, pb)
                scol.append((head, end))
            spans.append(scol)
        widths = _ap_chain_widths(spans, loop=side_loop)
        _hz = [(arm.matrix_world @ pb.head).z for pb in arm.pose.bones]
        height = (max(_hz) - min(_hz)) if _hz else 20.0

        # 板の面の向き。メッシュのいちばん薄い向き＝法線を使い、列に沿ってならす。
        # 体の中心から見た外向きだけで決めると、ひらひらした布で段ごとに
        # 角度が振れて板がガタガタに並ぶ。
        faces = None
        if orient == "OUTWARD" and s.ap_fit_mesh and s.ap_face_mesh:
            faces = []
            lim = math.radians(70.0)
            for ci, chain in enumerate(chains):
                col = []
                last_n = None
                for li, pb in enumerate(chain):
                    # 前後の段の頂点もまとめて使う。1段ぶんだと数頂点しか
                    # 無いことがあり、それだと法線の向きが毎段でたらめに振れる。
                    pool = []
                    for j in (li - 1, li, li + 1):
                        if 0 <= j < len(chain):
                            pool.extend(wmap.get(chain[j].name, ()))
                    out = _rad(ci, li)
                    # 直前の段の向きを手がかりにして、表裏が反転しないようにする
                    n = _ap_plane_normal(pool,
                                         last_n if last_n is not None else out,
                                         min_n=8)
                    if n is not None:
                        ax = spans[ci][li][1] - spans[ci][li][0]
                        if ax.length > 1e-6 and abs(n.dot(ax.normalized())) > 0.5:
                            n = None    # 長軸とほぼ平行な法線は板の向きにならない
                    if n is not None and out is not None and n.angle(out) > lim:
                        n = None        # 体から見た外向きと大きく食い違う＝測り損ね
                    if n is None:
                        n = out
                    last_n = n
                    col.append(n)
                faces.append(_ap_smooth_dirs(col, s.ap_face_smooth))

        def _face(ci, li):
            if faces is None:
                return _rad(ci, li)
            col = faces[ci]
            return col[min(li, len(col) - 1)] if col else _rad(ci, li)

        # --- 1段目: 形状を計算するだけ（まだ作らない） ---
        # 「何段目（何列目）まで」の設定があれば、そこまでは別の形にする
        split_n = int(s.ap_shape_split)
        split_shape = s.ap_shape_split_shape
        split_by_chain = s.ap_shape_split_by == "CHAIN"
        soft = getattr(s, "ap_method", "CURVED") == "SOFT"
        plan = []           # plan[chain][level] = [center, basis, size(list), 頂点数, 形, ボーンの長さ, 先端の形にするか]
        for ci, chain in enumerate(chains):
            col = []
            for li, pb in enumerate(chain):
                shape = split_shape if (ci if split_by_chain else li) < split_n else s.ap_shape
                head, end = spans[ci][li]
                verts = list(wmap.get(pb.name, ()))
                ln = max(1e-4, (end - head).length)
                rad = _face(ci, li)
                # 隣の列までの距離の半分×倍率。手付けモデルは 1.1〜1.7 倍で、
                # 隣の板とわざと重ねて、すき間から体が出ないようにしてある。
                wh = (widths[ci][li] * 0.5 * s.ap_width_scale) if widths else 0.0
                # 実モデルでは剛体中心はボーン区間の中点、全長はボーン長の約1.6倍。
                # 隣の段とわざと重ねて布の隙間を無くす作り方に合わせる。
                mid = (head + end) * 0.5
                axv = end - head
                if soft:
                    # 柔軟剤式: 剛体の位置＝ボーンの位置（根元の関節）。向きと長さは、上下のボーンの平均。
                    # 布の先には、先ボーン（連番）を作っておくと、そこにも剛体が置かれる
                    mid = head.copy()
                    if li > 0:
                        d_in = head - spans[ci][li - 1][0]
                        if d_in.length > 1e-6 and axv.length > 1e-6:
                            ln = max(1e-4, (d_in.length + axv.length) * 0.5)
                            if li == 1 and s.ap_first_static and len(chain) >= 2 and False:
                                # 物理の最初の段は、ボーン追従の最上段まで届く長さにする。最上段は小さな球だけなので、
                                # 半分の長さだと、その間（上半分）に剛体が無く、太ももがそこから布を突き抜ける
                                ln = max(ln, 2.0 * d_in.length)
                            axv = d_in.normalized() + axv.normalized()
                lsc = s.ap_length_scale
                if shape == "SPHERE":
                    center, r = _ap_fit_sphere(verts, mid, ln * 0.5,
                                               s.ap_radius_q, s.ap_size_scale)
                    basis = _ap_frame_from_dir(axv, rad)
                    center = mid
                    size = [max(r, ln * 0.5 * lsc), 0.0, 0.0]
                elif shape == "BOX":
                    basis = _ap_frame_from_dir(axv, rad)
                    fb = Vector((max(wh, ln * 0.35), ln * 0.12, ln * 0.5))
                    _c, half = _ap_fit_box(verts, basis, mid, fb, s.ap_size_scale)
                    center = mid
                    # 横幅: メッシュ実測を基本に、隣の列まで届くよう広げる。
                    # ただし上限を付ける。列が少なく離れている布（前掛けなど）は
                    # 「隣の列までの距離」が体の反対側まで届き、放っておくと
                    # ボーン長の何倍もの板になる。
                    # 上限は「実測の ap_width_max 倍」と「ボーン長の0.75倍
                    # （＝縦横おなじくらいの板）」の大きいほう。後者が効くのは、
                    # ウェイト閾値が高くて実測の頂点が数個しか無いときで、
                    # そのまま実測に従うと紙のように細い板になってしまう。
                    lim = max(half.x * s.ap_width_max, ln * 0.75)
                    if verts:
                        hw = min(max(half.x, wh), lim) if wh > 0.0 else                             max(half.x, ln * 0.3)
                    else:
                        # メッシュの手がかりが無い段。隣までの距離をそのまま使うと
                        # 体の反対側まで届くので、ボーン長から見た妥当な幅で抑える。
                        hw = min(max(wh, ln * 0.3), ln * 0.75)
                    size = [hw,
                            max(half.y, ln * 0.06),
                            (ln * 0.5 if soft else max(half.z, ln * 0.5)) * lsc]
                else:
                    center, basis, r, h = _ap_fit_capsule(
                        verts, head, end, s.ap_radius_q, s.ap_size_scale,
                        length_scale=lsc, up=rad)
                    size = [max(r, ln * 0.06), h, 0.0]
                if s.ap_straight:
                    # 回転0の剛体にして、ボーンの根元から真下へ吊るす。
                    # 斜めに生えた髪ボーンでも剛体は垂直に立つので、
                    # MMD側の回転値が 0,0,0 になり手で調整しやすい。
                    basis = Matrix.Identity(3)
                    half = (size[2] if shape == "BOX"
                            else (size[0] if shape == "SPHERE"
                                  else size[1] * 0.5 + size[0]))
                    center = Vector((head.x, head.y, head.z - half))
                tip_conv = (s.ap_tip_shape != "NONE" and shape == "BOX" and len(chain) >= 2
                            and li >= len(chain) - int(s.ap_tip_shape_rows))
                # 上の段（物理の最初の何段か）を、小さめの球か横向きのカプセルにする
                _first = 1 if (s.ap_first_static and len(chain) >= 2) else 0
                top_conv = (getattr(s, "ap_top_shape", "NONE") != "NONE" and shape == "BOX" and not tip_conv
                            and _first <= li < _first + int(s.ap_top_shape_rows))
                # 「何段目まで」を球・カプセルにした段は、大きさの欄の「上の段の半径」で決める（4.265.0）
                split_round = (not split_by_chain and li < split_n and s.ap_shape == "BOX"
                               and shape in ("SPHERE", "CAPSULE"))
                col.append([center, basis, size, len(verts), shape, ln, tip_conv, top_conv or split_round])
            plan.append(col)

        # --- 2段目: ウェイトの乗っていない段の太さを、同じ列の仲間から借りる ---
        # 髪やスカートの付け根（_01 など）はウェイトを持たない短いボーンのことが多く、
        # そのままでは紙のように薄い剛体になって当たり判定が効かない。
        # 大きさの持ち方は形ごとに違うので、同じ形の剛体からだけ借りる。
        for col in plan:
            for sh in {it[4] for it in col}:
                same = [i for i, it in enumerate(col) if it[4] == sh]
                donors = [i for i in same if col[i][3] >= 4]
                if not donors or len(donors) == len(same):
                    continue
                for i in same:
                    it = col[i]
                    if it[3] >= 4:
                        continue
                    d = col[min(donors, key=lambda j: abs(j - i))][2]
                    # 借りた値をそのまま使う。max にすると、ウェイトが無くて
                    # 当てずっぽうに広がった値のほうが残ってしまう。
                    if sh == "BOX":
                        it[2][0] = d[0]
                        it[2][1] = d[1]
                    else:
                        it[2][0] = d[0]

        # --- 2.5段目: 段ごとに大きさを揃える（列ごとにばらつくのを防ぐ） ---
        if s.ap_uniform_size:
            import statistics as _st
            for li in range(max(len(c) for c in plan)):
                allrow = [col[li] for col in plan if li < len(col)]
                for sh in {it[4] for it in allrow}:      # 形が違うものどうしは揃えない
                    row = [it for it in allrow if it[4] == sh]
                    if len(row) < 2:
                        continue
                    skip = _ap_uniform_skip(sh)   # 長さと幅は揃えない
                    for k in range(3):
                        if k in skip:
                            continue
                        med = _st.median([it[2][k] for it in row])
                        for it in row:
                            it[2][k] = med
            boxes = [it for col in plan for it in col if it[4] == "BOX"]
            if boxes:
                # 厚みは段ごとにばらつかせず、布ぜんぶで1本の勾配にする。
                # 実測の厚み（いちばん厚い段）を基準に、根元→末端で倍率を変える。
                # 上の段は腰や太ももの基礎剛体と重なる場所なので薄く、
                # 体から離れる下の段ほど厚くして布の当たりを残す。
                thick = max(it[2][1] for it in boxes)
                for col in plan:
                    n = len(col)
                    for li, it in enumerate(col):
                        if it[4] != "BOX":
                            continue
                        t = 0.0 if n < 2 else li / (n - 1)
                        it[2][1] = thick * _ap_lerp(s.ap_thick_top,
                                                    s.ap_thick_bottom, t)

        # --- 2.7段目: 列に沿って幅・厚みをならす ---
        # ボーンの長さが段ごとにばらつく布だと幅が段差状に変わり、
        # 板の並びがガタガタになる。前後の段と平均して揃える。
        if s.ap_size_smooth > 0:
            for col in plan:
                for _ in range(int(s.ap_size_smooth)):
                    cur = [list(it[2]) for it in col]
                    for i in range(len(col)):
                        sh = col[i][4]
                        for k in ((0, 1) if sh == "BOX" else (0,)):
                            acc, wsum = cur[i][k], 1.0
                            for j in (i - 1, i + 1):
                                # 形が変わる所の向こうとは、ならさない
                                if 0 <= j < len(cur) and col[j][4] == sh:
                                    acc += cur[j][k] * 0.5
                                    wsum += 0.5
                            col[i][2][k] = acc / wsum

        # --- 2.75段目: 開いた布の端の列は、板の幅を布の端まで届かせる ---
        # 幅は実測×倍率（0.75 など）なので、端の列では布の端が板の外に出る（モデル A の前垂れで 0.13）。
        # 中の列は隣の板が覆うが、端の列の外には何も無く、太ももの横がそこから布を突き抜ける（ユーザーの画像 2026-11-15）
        if (not side_loop) and len(plan) >= 2 and getattr(s, "ap_edge_cover", True):
            for ci in (0, len(plan) - 1):
                for li, it in enumerate(plan[ci]):
                    if it[4] != "BOX":
                        continue
                    vs = wmap.get(chains[ci][li].name, ()) if wmap else ()
                    if len(vs) < 4:
                        continue
                    xa = Vector(it[1].col[0]).normalized()
                    need = _ap_percentile([abs((v - it[0]).dot(xa)) for v in vs], 0.98)
                    if need > it[2][0]:
                        it[2][0] = need

        # --- 2.77段目: 列の間隔が開いても、板と板の間にすき間を作らない ---
        # 板の幅は、メッシュから測った幅（と板の幅の倍率）で決まるので、裾へ向かって列の間隔が広がると、
        # 板の間が開いた（モデル B のジャケット、ユーザー指摘 2026-11-27「ボーン列の幅が開くと間が開く」）。
        # 同じ段の、隣の列の剛体までの距離の遠いほうの半分を、板の幅（半分）の下限にする。
        # 前の合わせ目のような、ほかより大きく離れた間（同じ段の間隔の真ん中の 2.5 倍より遠い）は、つながないので数えない。
        # 幅を数値で決めたとき（手で変えた）は、そのまま
        if len(plan) >= 2 and "DIMW" not in _autophys._ap_user_edited(s):
            import statistics as _st2
            for li in range(max(len(c) for c in plan)):
                cents = {ci: plan[ci][li][0] for ci in range(len(plan)) if li < len(plan[ci])}
                dists = {}
                for ci in cents:
                    for dd in (-1, 1):
                        cj = ci + dd
                        if side_loop:
                            cj %= len(plan)
                        if cj == ci or cj not in cents:
                            continue
                        dists.setdefault(ci, []).append((cents[cj] - cents[ci]).length)
                alld = [v for vs in dists.values() for v in vs]
                if not alld:
                    continue
                med = _st2.median(alld)
                for ci, vs in dists.items():
                    vs = [v for v in vs if v <= 2.5 * med]
                    it = plan[ci][li]
                    if vs and it[4] == "BOX":
                        it[2][0] = max(it[2][0], max(vs) * 0.5 * 1.02)

        # --- 2.8段目: 布の板の厚みの下限（ボーンの長さに対する割合、根元→末端） ---
        # 布はメッシュが薄く、実測の厚みでは紙のような板になって足が間を抜けるため
        if s.ap_thick_min_top > 0.0 or s.ap_thick_min_bottom > 0.0:
            for col in plan:
                n = len(col)
                for li, it in enumerate(col):
                    if it[4] != "BOX":
                        continue
                    t = 0.0 if n < 2 else li / (n - 1)
                    want = it[5] * _ap_lerp(s.ap_thick_min_top, s.ap_thick_min_bottom, t)
                    # 剛体の中心はボーンの位置から動かさない。厚みの半分は、基礎剛体が物理のメッシュから離れている距離まで
                    # （それより厚いと、布のすぐ内側にある基礎剛体と必ず重なる）
                    if want > it[2][1]:
                        it[2][1] = want

        # --- 2.85段目: 大きさを数値で決めた欄は、その値にする（根元 → 先へまっすぐ）。
        # 自動のままの欄には、実際の大きさを書き戻して画面に出す（ユーザー指示 2026-11-27「倍率ではなく数値で」） ---
        _dims_ed = _autophys._ap_dims_apply(s, plan)

        # --- 2.9段目: 先端の段を球かカプセルにする（箱の板の大きさから） ---
        # 箱の先端は、地面や足との当たりで角が引っかかり、変な動きをする（物理の講座）
        for col in plan:
            for it in col:
                if not it[6]:
                    continue
                hw, ht, hl = it[2]
                r = max(ht, min(hw, hl))
                if s.ap_tip_shape == "SPHERE":
                    it[2] = [r, 0.0, 0.0]
                    it[4] = "SPHERE"
                else:
                    it[2] = [r, max(0.0, 2.0 * hl - 2.0 * r), 0.0]
                    it[4] = "CAPSULE"

        # --- 2.95段目: 上の段を球か横向きのカプセルにする ---
        # 物理の講座: 腰や下半身の剛体と干渉する上部は、小さめで、当たりが安定する球かカプセル。
        # 箱は角や面に引っかかり、根元を JOINT の制限の外へ押し出す（震えの原因）。下部は面積の広い板のまま。
        # 太さは板の厚みまで（基礎剛体が物理のメッシュから離れている距離を超えない）。
        # 横向きのカプセルは、板の幅をそのまま覆う（列が少ない布でも、列の間が空かない）。縦の長さはボーン長まで
        for col in plan:
            for it in col:
                if len(it) < 8 or not it[7] or it[4] != "BOX":
                    continue                # 「何段目まで」で球・カプセルにした段は、もう形が決まっている
                hw, ht, hl = it[2]
                # 太さは板の厚みと同じ（基礎剛体に重なる分は、作ったあとで外へずらす）
                rcap = ht
                if s.ap_top_shape == "SPHERE":
                    it[2] = [min(rcap, max(ht, min(hw, hl))), 0.0, 0.0]
                    it[4] = "SPHERE"
                else:
                    r = min(rcap, max(ht, hl))
                    bx = Vector(it[1].col[0]).normalized()
                    by = Vector(it[1].col[1]).normalized()
                    it[1] = Matrix((by.cross(bx), by, bx)).transposed()
                    it[2] = [r, max(0.0, 2.0 * hw - 2.0 * r), 0.0]
                    it[4] = "CAPSULE"

        # --- 2.97段目: 上の段・先端の段の半径を数値で決めたときは、その値にする（ユーザー指示 2026-11-27） ---
        _autophys._ap_dims_apply_round(s, plan)

        # --- 3段目: 剛体を作る ---
        fill_ln = {}        # 剛体名 -> ボーン長（すき間を埋めるときの厚みの上限に使う）
        new_rigids = []
        new_joints = []
        grid = []           # grid[chain][level] = 剛体
        for ci, chain in enumerate(chains):
            col = []
            # 一段目を基礎剛体にするのは、下に続く段がある連鎖だけ
            # （1段しかない連鎖を全部ボーン追従にすると物理が無くなる）
            static_first = s.ap_first_static and len(chain) >= 2
            for li, pb in enumerate(chain):
                center, basis, size, _nv, shp = plan[ci][li][:5]
                rbt = "0" if (static_first and li == 0) else s.ap_rb_type
                # 物理の一段目（一段目が基礎剛体なら二段目）を「物理＋ボーン位置合わせ」にする
                # ユーザー指示 2026-11-27「物理の一段目を物理ボーン位置合わせに。一番上が基礎剛体なら、その次の段」
                if getattr(s, "ap_first_align", False) and rbt != "0" and li == (1 if static_first else 0):
                    rbt = "2"
                if static_first and li == 0:
                    # 一段目の基礎剛体は、参考のモデル 2 体と同じく
                    # ボーン始点に置いた小さな球（r≒身長の0.9%≒0.2）。
                    # 板やカプセルのまま基礎にすると、それ自体が体の受けと
                    # 重なって動かない壁になる。錨なので形はいらない。
                    shp = "SPHERE"
                    center = arm.matrix_world @ pb.head
                    basis = Matrix.Identity(3)
                    size = [max(0.02, height * 0.009), 0.0, 0.0]
                o = _ap_create_rigid(
                    context, root, pb.name, shp, center, basis, size,
                    rb_type=rbt, bone=pb.name, group=gnum, mask=gmask,
                    mass=s.ap_mass_top, friction=s.ap_friction, restitution=s.ap_rest_top,
                    lin_damp=s.ap_lin_damp_top, ang_damp=s.ap_ang_damp_top,
                )
                if o is None:
                    self.report({"ERROR"}, "mmd_tools の剛体生成APIが使えません")
                    _ap_restore_mode(context, prev)
                    return {"CANCELLED"}
                _ap_tag(o, key, level=li, chain=ci)
                _ap_link_phys_collection(o, coll)
                new_rigids.append(o)
                col.append(o)
                fill_ln[o.name] = plan[ci][li][5]
            grid.append(col)
        # 高速生成はシーンを再評価しないので、ここで1回だけ評価して
        # matrix_world と bound_box を確定させる（ジョイント位置・押し出しで使う）
        context.view_layer.update()

        # --- 縦ジョイント（親→子） ---
        # いま作った剛体をボーン名で引けるようにする（枝分かれした列の付け根用）
        new_by_bone = {}
        for o in new_rigids:
            new_by_bone.setdefault(o.mmd_rigid.bone, o)
        anchored = set()             # 付け根がどこかに繋がった列の番号
        if s.ap_vert_joints:
            for ci, chain in enumerate(chains):
                col = grid[ci]
                static_first = s.ap_first_static and len(chain) >= 2
                if static_first:
                    anchored.add(ci)
                for li, pb in enumerate(chain):
                    if li == 0:
                        # 一段目が基礎剛体なら、それ自体が錨なので親へ繋がない
                        # （ボーン追従どうしのジョイントは意味がない）
                        if static_first or not s.ap_anchor_to_parent:
                            continue
                        # 枝分かれした房は、親の房（いま作った剛体）へ繋ぐ。
                        # 以前は既存の剛体だけを探していたので、枝がぜんぶ頭に繋がっていた。
                        pa = None
                        cur = pb.parent
                        while cur is not None:
                            if cur.name in new_by_bone:
                                pa = new_by_bone[cur.name]
                                break
                            if by_bone.get(cur.name):
                                break
                            cur = cur.parent
                        if pa is None:
                            pa = _ap_parent_rigid(root, pb, exclude=set(new_rigids),
                                                  by_bone=by_bone,
                                                  at=arm.matrix_world @ pb.head)
                        if pa is None:
                            continue
                        a, b = pa, col[0]
                    else:
                        a, b = col[li - 1], col[li]
                    center = arm.matrix_world @ pb.head
                    if li >= 1 and s.ap_joint_at_center:
                        # 参考モデルの縦ジョイントは子ボーンの始点ではなく
                        # 親剛体の中心（親ボーンの中点）にある。一段目が基礎剛体なら
                        # その球の位置（＝根元ボーンの始点）。
                        center = Vector(a.matrix_world.translation)
                    jdir = _ap_bone_end(arm, pb) - (arm.matrix_world @ pb.head)
                    if soft and li >= 1:
                        # 柔軟剤式: JOINT は剛体 A と B の間（中点）。向きは A から B
                        pa_, pb_ = Vector(a.matrix_world.translation), Vector(b.matrix_world.translation)
                        center = (pa_ + pb_) * 0.5
                        if (pb_ - pa_).length > 1e-6:
                            jdir = pb_ - pa_
                    basis = (Matrix.Identity(3) if s.ap_straight
                             else _ap_frame_from_dir(jdir, _face(ci, li)))
                    al, au, ll, lh, spl, spa = _ap_joint_grad_values(s, "V", 0.0, ncols)
                    j = _ap_create_joint(
                        context, root, "↓%s" % pb.name, a, b, center, basis,
                        lin_lo=ll, lin_hi=lh, ang_lo=al, ang_hi=au,
                        spring_lin=spl, spring_ang=spa,
                    )
                    if j is not None:
                        _ap_tag(j, key, level=li, chain=ci)
                        j[_AP_JKIND_KEY] = "V"
                        _ap_link_phys_collection(j, coll)
                        new_joints.append(j)
                        if li == 0:
                            anchored.add(ci)

        # 付け根を繋ぐ相手が見つからなかった列（親の無いボーン、体の基礎剛体がまだ無い、など）は、
        # そのままだと物理で落ちていくだけなので、一段目をボーン追従にして錨にする。
        loose = 0
        if s.ap_vert_joints:
            for ci, col in enumerate(grid):
                if not col or ci in anchored:
                    continue
                if col[0].mmd_rigid.type != "0":
                    col[0].mmd_rigid.type = "0"
                    loose += 1

        # --- ほかの物理のためのボーン追従剛体（髪用の大きな腰の剛体など）に埋まっていたら、その剛体とは当てない ---
        # 押し出しより先に行う（当てない相手からは、押し出さない）
        foreign = []
        if s.ap_skip_foreign:
            _mine = set(new_rigids)
            # このアドオンで作った体の基礎剛体・布ガードは対象外（あとの「避けさせる」で、そちらの側を下げる）。
            # 布ガードを相手にすると、非衝突はグループ単位なので、その布はガード全部と当たらなくなり、
            # お尻や太もものガードが効かずに肌が布を突き抜けた（モデル A の後ろ裾 26 個）
            _own = getattr(s, "ap_body_avoid_phys", False)
            foreign = _ap_foreign_release(context, new_rigids,
                                          [x for x in _iter_descendants(root)
                                           if _mmd_type(x) == "RIGID_BODY" and x not in _mine
                                           and not (_own and _ap_tag_of(x) in ("BODY", "GUARD"))])

        # --- 合流ジョイント（チェーン）: 先端が出会う 2 列の、最後の剛体どうしを合流点でつなぐ ---
        n_close = 0
        nocol_groups = set()
        loop_pushed = 0
        if meet_names and s.ap_vert_joints:
            idx = {ch[0].name: ci for ci, ch in enumerate(chains)}
            for na, nb in meet_names:
                ci, cj = idx.get(na), idx.get(nb)
                if ci is None or cj is None or not grid[ci] or not grid[cj]:
                    continue
                # グラデーション（質量・減衰・制限）は、両方の付け根から輪の奥へ向かってかける
                ta, tb = _ap_loop_ts(len(grid[ci]), len(grid[cj]))
                for col, ts in ((grid[ci], ta), (grid[cj], tb)):
                    for ob, tv in zip(col, ts):
                        ob[_AP_T_KEY] = float(tv)
                for j in new_joints:
                    if j.get(_AP_JKIND_KEY) != "V":
                        continue
                    jc, jl = j.get(_AP_CHAIN_KEY), j.get(_AP_LEVEL_KEY)
                    if jc == ci and jl is not None and int(jl) < len(ta):
                        j[_AP_T_KEY] = float(ta[int(jl)])
                    elif jc == cj and jl is not None and int(jl) < len(tb):
                        j[_AP_T_KEY] = float(tb[int(jl)])
                a, b = grid[ci][-1], grid[cj][-1]
                pba = chains[ci][-1]
                center = arm.matrix_world @ pba.tail
                basis = (Matrix.Identity(3) if s.ap_straight
                         else _ap_frame_from_dir(center - (arm.matrix_world @ pba.head),
                                                 _face(ci, len(chains[ci]) - 1)))
                al, au, ll, lh, spl, spa = _ap_joint_grad_values(s, "V", 0.0, ncols)
                j = _ap_create_joint(
                    context, root, "合%s" % pba.name, a, b, center, basis,
                    lin_lo=ll, lin_hi=lh, ang_lo=al, ang_hi=au,
                    spring_lin=spl, spring_ang=spa,
                )
                if j is not None:
                    _ap_tag(j, key, level=len(chains[ci]) - 1, chain=ci)
                    j[_AP_JKIND_KEY] = "V"
                    j[_AP_CLOSE_KEY] = 1
                    j[_AP_T_KEY] = float(max(ta[-1], tb[-1]))
                    _ap_link_phys_collection(j, coll)
                    new_joints.append(j)
                    n_close += 1
                if s.ap_loop_nocol:
                    _n, gs = _ap_loop_nocollide(root, grid[ci] + grid[cj], set(new_rigids))
                    nocol_groups.update(gs)
                else:
                    # 当てる設定のときは、重なっている剛体の外へ押し出しておく（めり込んだままだと、はじかれて暴れる）
                    _skip = set(new_rigids)
                    _others = [x for x in _iter_descendants(root) if _mmd_type(x) == "RIGID_BODY" and x not in _skip]
                    loop_pushed += _ap_push_out_of_body(context, grid[ci] + grid[cj], _others, margin=s.ap_margin,
                                                        max_pass=8, skip_root=False, max_move=1.0)

        # 隣の列との「段のずれ」。枝分かれした布では、途中から始まる列の 1 段目が、隣の列の 4 段目の高さにある、ということがある。
        # 同じ番号の段どうしをつなぐと高さが合わず、遠すぎるとして全部外れ、その列が横につながらない（モデル A の後ろ裾で布が裂けた）。
        # 隣の列の段を何段ずらすと、剛体どうしがいちばん近くなるかを求め、その段とつなぐ
        row_off = {}
        if (s.ap_side_joints or s.ap_diag_joints) and len(grid) >= 2:
            context.view_layer.update()
            _n = len(grid)
            for _ci in range(_n if side_loop else _n - 1):
                _a, _b = grid[_ci], grid[(_ci + 1) % _n]
                _best = (None, 0)
                if _a and _b and len(_a) != len(_b):
                    for _k in range(-(len(_a) - 1), len(_b)):
                        _ds = [(_a[i].matrix_world.translation - _b[i + _k].matrix_world.translation).length
                               for i in range(len(_a)) if 0 <= i + _k < len(_b)]
                        if len(_ds) >= max(1, min(len(_a), len(_b)) // 2):
                            _m = sum(_ds) / len(_ds)
                            if _best[0] is None or _m < _best[0] - 1e-6:
                                _best = (_m, _k)
                row_off[_ci] = _best[1]

        def _rows(ci, cj, extra=0):
            # 列 ci の段 li と、隣の列 cj の段 lj の組（extra=1 は斜め: ひとつ下の段）
            k = row_off.get(ci, 0) + extra
            return [(li, li + k) for li in range(len(grid[ci])) if 0 <= li + k < len(grid[cj])]

        # 枝分かれした布の枝と枝の間のように、同じ段のほかの組よりずっと離れた組（中ほどの 2 倍より遠い）はつながない
        far_pairs = set()

        def _kd_of(pts):
            from mathutils import kdtree
            kd = kdtree.KDTree(len(pts))
            for i, p in enumerate(pts):
                kd.insert(p, i)
            kd.balance()
            return kd
        # 閉じた輪（スカート）では外さない: モデル F のスカートで、ひだのウェイトの切れ目を「続いていない」と見て
        # 横 19 本・斜め 27 本を外してしまった。開いた布（枝分かれなど）だけを対象にする
        if (s.ap_side_joints or s.ap_diag_joints) and len(grid) >= 3 and not side_loop and not _AP_NO_FAR[0]:
            context.view_layer.update()     # 作ったばかりの剛体の位置（matrix_world）を確定させてから測る
            wmap_any = (_ap_collect_weighted(context, meshes, chain_bones, 0.01)
                        if (meshes and s.ap_fit_mesh) else {})
            # メッシュの辺でつながっているボーンの組（辺の両端の頂点に、それぞれのボーンのウェイトが少しでも付いている）。
            # 境目をぼかさないウェイトでは、隣の列の頂点どうしが 1 辺ぶん離れるので、距離ではなく辺で見る
            edge_pairs = set()
            for _mo in (meshes or ()):
                _gi = {vg.index: vg.name for vg in _mo.vertex_groups if vg.name in chain_bones}
                if not _gi:
                    continue
                _vb = [None] * len(_mo.data.vertices)
                for _v in _mo.data.vertices:
                    _bs = {_gi[g.group] for g in _v.groups if g.group in _gi and g.weight > 0.01}
                    if _bs:
                        _vb[_v.index] = _bs
                for _e in _mo.data.edges:
                    _a, _b = _vb[_e.vertices[0]], _vb[_e.vertices[1]]
                    if _a and _b:
                        for _x in _a:
                            for _y in _b:
                                if _x != _y:
                                    edge_pairs.add((_x, _y))
            nchain = len(grid)
            lastp = nchain if side_loop else nchain - 1
            for li in range(max(len(c) for c in grid)):
                ds = []
                for ci in range(lastp):
                    cj = (ci + 1) % nchain
                    lj = li + row_off.get(ci, 0)
                    if li < len(grid[ci]) and 0 <= lj < len(grid[cj]):
                        ds.append((ci, (grid[ci][li].matrix_world.translation
                                        - grid[cj][lj].matrix_world.translation).length))
                if len(ds) >= 2:
                    med = sorted(d for _c, d in ds)[len(ds) // 2]
                    for ci, d in ds:
                        # メッシュの辺でつながっている組は、離れていても続いた布（幅の広い列の間など）なので外さない
                        if d > 2.0 * med and (grid[ci][li].mmd_rigid.bone,
                                              grid[(ci + 1) % nchain][li + row_off.get(ci, 0)].mmd_rigid.bone) not in edge_pairs:
                            far_pairs.add((ci, li))
                # 布が続いていない組（枝と枝の間のすき間）: 2 つのボーンのウェイトの乗った頂点どうしが近づかない。
                # 続いた布なら、境目の頂点は両方のボーンに乗るので、いちばん近い距離はほぼ 0 になる
                for ci, d in ds:
                    if (ci, li) in far_pairs:
                        continue
                    # 続いているかは、少しでもウェイトの付いた頂点で見る。0.25 以上の頂点だけだと、
                    # 段・列の境目だけをぼかすウェイト（ab_weight_band）では、隣の列と同じ頂点を持たず、
                    # 1 辺ぶん（0.15〜0.24）離れて「続いていない」とされた（モデル A の前垂れを 5 列にしたとき、60 組中 40 組）
                    _na = grid[ci][li].mmd_rigid.bone
                    _nb = grid[(ci + 1) % nchain][li + row_off.get(ci, 0)].mmd_rigid.bone
                    if (_na, _nb) in edge_pairs:
                        continue        # 辺でつながっている＝続いた布
                    va = wmap_any.get(_na) if wmap_any else None
                    vb = wmap_any.get(_nb) if wmap_any else None
                    if not va or not vb:
                        continue
                    kd = _kd_of(vb)
                    gap = min(kd.find(p)[2] for p in va)
                    if gap >= 0.25 * d:
                        far_pairs.add((ci, li))

        # --- 横ジョイント（隣の列の同じ段） ---
        if s.ap_side_joints and len(grid) >= 2:
            nchain = len(grid)
            last = nchain if side_loop else nchain - 1
            for ci in range(last):
                cj = (ci + 1) % nchain
                col_a, col_b = grid[ci], grid[cj]
                for li, lj in _rows(ci, cj):
                    a, b = col_a[li], col_b[lj]
                    if a.mmd_rigid.type == "0" and b.mmd_rigid.type == "0":
                        continue        # ボーン追従どうしは繋いでも動かない
                    if (ci, li) in far_pairs:
                        continue        # 離れすぎた組（枝と枝の間など）
                    pa = a.matrix_world.translation
                    pbv = b.matrix_world.translation
                    center = (pa + pbv) * 0.5
                    # 横ジョイントも列の外向きを基準にして軸を揃える
                    rr = _face(ci, li)
                    rj = _face(cj, lj)
                    if rr is not None and rj is not None:
                        rsum = rr + rj
                        rr = rsum.normalized() if rsum.length > 1e-5 else rr
                    basis = (Matrix.Identity(3) if s.ap_straight
                             else _ap_frame_from_dir(pbv - pa, rr))
                    # 横は専用の制限（縦より広く、ねじり軸も開ける）
                    al, au, ll, lh, spl, spa = _ap_joint_grad_values(
                        s, "S", li / max(1, min(len(col_a), len(col_b)) - 1), ncols)
                    j = _ap_create_joint(
                        context, root, "→%s" % a.mmd_rigid.name_j, a, b, center, basis,
                        lin_lo=ll, lin_hi=lh, ang_lo=al, ang_hi=au,
                        spring_lin=spl, spring_ang=spa,
                    )
                    if j is not None:
                        _ap_tag(j, key, level=li, chain=ci)
                        j[_AP_SIDE_KEY] = 1       # 旧データ互換
                        j[_AP_JKIND_KEY] = "S"
                        _ap_link_phys_collection(j, coll)
                        new_joints.append(j)

        # --- 横ジョイントの補い: 間の列が途中で終わっている所は、ひとつ飛ばした列とつなぐ ---
        # 枝分かれした布では、幹の列が上の数段しか無く、その下では左右の枝の内側の列どうしが布でつながっている。
        # 列の並びでは幹が間に入るので、隣どうしをつなぐだけだと、枝と枝の間が開いたままになる（モデル A の後ろ裾）
        if s.ap_side_joints and len(grid) >= 3 and not _AP_NO_FAR[0]:
            try:
                _ep = edge_pairs
            except NameError:
                _ep = set()
            nchain = len(grid)
            for ci in range(nchain - 2):
                ck = ci + 2
                mid_bones = {x.mmd_rigid.bone for x in grid[ci + 1]}
                for li, a in enumerate(grid[ci]):
                    if a.mmd_rigid.type == "0":
                        continue
                    cands = [b for b in grid[ck] if (a.mmd_rigid.bone, b.mmd_rigid.bone) in _ep]
                    if not cands:
                        continue
                    # 間の列とこの段が布でつながっているなら、そちらに任せる
                    if any((a.mmd_rigid.bone, m) in _ep for m in mid_bones):
                        continue
                    pa = a.matrix_world.translation
                    b = min(cands, key=lambda o: (o.matrix_world.translation - pa).length)
                    pbv = b.matrix_world.translation
                    rr = _face(ci, li)
                    basis = (Matrix.Identity(3) if s.ap_straight else _ap_frame_from_dir(pbv - pa, rr))
                    al, au, ll, lh, spl, spa = _ap_joint_grad_values(
                        s, "S", li / max(1, len(grid[ci]) - 1), ncols)
                    j = _ap_create_joint(
                        context, root, "→%s" % a.mmd_rigid.name_j, a, b, (pa + pbv) * 0.5, basis,
                        lin_lo=ll, lin_hi=lh, ang_lo=al, ang_hi=au, spring_lin=spl, spring_ang=spa)
                    if j is not None:
                        _ap_tag(j, key, level=li, chain=ci)
                        j[_AP_SIDE_KEY] = 1
                        j[_AP_JKIND_KEY] = "S"
                        _ap_link_phys_collection(j, coll)
                        new_joints.append(j)

        # --- 斜めジョイント（隣の列の ひとつ下の段） ---
        # 布が平行四辺形に崩れるのを止める筋交い。
        # 参考にした手付けのモデル 2 体はどちらも、横ジョイントと同じ制限値で
        # (列+1, 段+1) へ1本だけ張っている（X字には交差させない）。
        if s.ap_diag_joints and len(grid) >= 2:
            nchain = len(grid)
            last = nchain if side_loop else nchain - 1
            for ci in range(last):
                cj = (ci + 1) % nchain
                col_a, col_b = grid[ci], grid[cj]
                for li, lj in _rows(ci, cj, 1):
                    a, b = col_a[li], col_b[lj]
                    if a.mmd_rigid.type == "0" and b.mmd_rigid.type == "0":
                        continue
                    if (ci, li) in far_pairs or (ci, li + 1) in far_pairs:
                        continue
                    pa = a.matrix_world.translation
                    pbv = b.matrix_world.translation
                    center = (pa + pbv) * 0.5
                    rr = _face(ci, li)
                    rj = _face(cj, lj)
                    if rr is not None and rj is not None:
                        rsum = rr + rj
                        rr = rsum.normalized() if rsum.length > 1e-5 else rr
                    basis = (Matrix.Identity(3) if s.ap_straight
                             else _ap_frame_from_dir(pbv - pa, rr))
                    al, au, ll, lh, spl, spa = _ap_joint_grad_values(
                        s, "D", (li + 0.5) / max(1, min(len(col_a), len(col_b)) - 1), ncols)
                    j = _ap_create_joint(
                        context, root, "↗%s" % a.mmd_rigid.name_j, a, b, center, basis,
                        lin_lo=ll, lin_hi=lh, ang_lo=al, ang_hi=au,
                        spring_lin=spl, spring_ang=spa,
                    )
                    if j is not None:
                        _ap_tag(j, key, level=li, chain=ci)
                        j[_AP_SIDE_KEY] = 1       # 旧データ互換
                        j[_AP_JKIND_KEY] = "D"
                        _ap_link_phys_collection(j, coll)
                        new_joints.append(j)

        # 生成直後にグラデーションまで当てる（段情報を使うので連鎖単位でかかる）
        for o, t in _ap_chain_levels(new_rigids):
            _ap_grad_rigid(o, t, s)
        # 列数を記録しておく（あとで「グラデーション適用」をやり直しても同じ倍率になる）
        for j in new_joints:
            j[_AP_COLS_KEY] = ncols
        for o, t in _ap_chain_levels(new_joints):
            _ap_grad_joint(o, t, s, cols=ncols)
        # 逆ジョイント（縦ジョイントの写しを、剛体AとBを入れ替えて重ねる）。
        # 制限値とバネが決まったあとで写すので、同じ範囲・同じ強さになる。
        n_rev = 0
        if s.ap_reverse_joints:
            for j in [x for x in new_joints if x.get(_AP_JKIND_KEY) == "V"]:
                rj = _ap_make_reverse_joint(context, j)
                if rj is not None:
                    new_joints.append(rj)
                    n_rev += 1

        # 体と当たる設定の用途だけ、体の基礎剛体から外へ押し出す。
        # 裾・スカート・アクセサリーが最初から体に埋まっていると当たり判定が壊れる。
        # 当たらない設定の用途はボーンの位置のままにする。
        pushed = 0
        avoid_b = None
        fill_b = None
        root_shrunk = 0
        guard_dropped = 0
        shift_b = None
        trim_b = None
        skin_cap = None
        if getattr(s, "ap_body_avoid_phys", False):
            # 物理剛体はボーンの位置から動かさない。代わりに、このアドオンで作った体の基礎剛体を、
            # いま作った物理剛体の面から離す（当たる側の面だけ下がるように、細くして反対側へ寄せる）。
            # 作った時点で重なりを無くしておく（「貫通を直す」を押さなくても、物理が震えないように）
            context.view_layer.update()
            _base = [o for o in _iter_descendants(root)
                     if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type == "0"
                     and o not in set(new_rigids) and _ap_tag_of(o) in ("BODY", "GUARD")]
            # （ほかの布のために作った布ガードも、同じ番号の布とは当たるので、ここで一緒に避けさせる。
            #   前垂れのガードが、あとから作った後ろ裾の剛体に 279 組重なった）
            # 先に、布の剛体の厚みで基礎剛体とのすき間を埋める（剛体より先にメッシュが当たらないように）。
            # 上限は、厚みの下限の設定（末端の値）と同じ、ボーン長に対する割合
            # 基礎剛体は肌に合わせたまま動かさず、布の剛体を、厚みを保ったまま外向きへ寄せる（厚みの半分まで）
            # いちばん先に、布の剛体の厚みを、肌に入り込まない所までにする（中心は動かさない）。
            # 肌に入った板を避けて基礎剛体と布ガードが肌の内側へ下がり、肌がどの剛体にも覆われなくなるのを防ぐ
            _skin_P = None
            # 厚み（奥行）を数値で決めたときは、厚みを変える後処理（肌まで薄く・内側を削る・すき間を厚みで埋める）をしない
            _keep_d = "DIMD" in _dims_ed
            if getattr(s, "ap_thick_skin_cap", False) and key in ("SKIRT", "SLEEVE") and not _keep_d:
                _dynb = {o.mmd_rigid.bone for o in _iter_descendants(root)
                         if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"}
                _skin_P = _ap_body_skin_points(arm, _model_meshes(root), _dynb,
                                               {o.mmd_rigid.bone for o in new_rigids})
                _hz = [(arm.matrix_world @ _pb.head).z for _pb in arm.pose.bones]
                _skin_floor = ((max(_hz) - min(_hz)) if _hz else 20.0) * float(getattr(s, "ap_thick_skin_floor", 0.0025))
                skin_cap = _ap_cap_thickness_to_skin(new_rigids, _skin_P, max(s.ap_margin, s.ap_thick_fill_margin), _skin_floor)
                context.view_layer.update()
            if key in ("SKIRT", "SLEEVE") and getattr(s, "ap_shift_outward", False):
                shift_b = _ap_shift_outward(new_rigids, _base, max(s.ap_margin, s.ap_thick_fill_margin))
                context.view_layer.update()
            # いちばん先に、布の剛体の内側の面を、基礎剛体の外まで下げる（外側の面は動かさない。布の位置より内側の厚みは残す）。
            # 基礎剛体を布に合わせて下げると、肌が基礎剛体の外に出て、剛体が当たる前に肌が布を突き抜ける
            if getattr(s, "ap_build_trim", False) and key in ("SKIRT", "SLEEVE") and not _keep_d:
                trim_b = _ap_trim_inner([o for o in new_rigids if o.mmd_rigid.type != "0"], _base,
                                        max(s.ap_margin, s.ap_thick_fill_margin), keep=s.ap_guard_cover_keep,
                                        inner_min=height * 0.001)
                context.view_layer.update()
            # 先に重なりを無くし（基礎剛体の当たる側だけ下げる）、そのあとで残ったすき間を布の厚みで埋める。
            # 逆の順だと、埋めたあとで基礎剛体が下がって、すき間がまた開く
            avoid_b = _ap_body_avoid_rigids(_base + [o for o in new_rigids if o.mmd_rigid.type != "0"],
                                            s.ap_margin, keep=s.ap_pen_body_keep, guards=True)
            context.view_layer.update()
            # 下限まで細くしても、いま作った剛体に重なったままの布ガード（ほかの部位のために作った物）は消す。
            # 布の剛体を小さくしたり、当たらない設定にしたりはしない（ガードは補助。あとで「布ガード」を作り直せば、いまの布に合わせて作られる）
            for _g in [o for o in _base if _ap_tag_of(o) == "GUARD"]:
                _gv = _world_verts(_g, _g.matrix_world)
                _gg = int(_g.mmd_rigid.collision_group_number)
                if any(_o.mmd_rigid.type != "0"
                       and not (_o.mmd_rigid.collision_group_mask[_gg]
                                or _g.mmd_rigid.collision_group_mask[int(_o.mmd_rigid.collision_group_number)])
                       and _gjk_intersect(_world_verts(_o, _o.matrix_world), _gv) for _o in new_rigids):
                    _base.remove(_g)
                    try:
                        bpy.data.objects.remove(_g, do_unlink=True)
                        guard_dropped += 1
                    except Exception:
                        pass
            if getattr(s, "ap_thick_fill", False) and key in ("SKIRT", "SLEEVE") and not _keep_d:
                _capr = max(s.ap_thick_min_top, s.ap_thick_min_bottom, 0.3)
                fill_b = _ap_fill_gap_thickness(new_rigids, _base, max(s.ap_margin, s.ap_thick_fill_margin),
                                                {n: ln * _capr for n, ln in fill_ln.items()})
                context.view_layer.update()
                # 埋めたぶんが肌に入ったら、そこまで戻す（基礎剛体は肌の内側にあるので、埋めると肌を越える）
                if _skin_P is not None:
                    _sc2 = _ap_cap_thickness_to_skin(new_rigids, _skin_P, max(s.ap_margin, s.ap_thick_fill_margin), _skin_floor)
                    if skin_cap is not None:
                        skin_cap["max_cut"] = max(skin_cap["max_cut"], _sc2["max_cut"])
                        skin_cap["floored"] = _sc2["floored"]
                    context.view_layer.update()
                # 厚くしたあとで、もう一度だけ重なりを見る（球・カプセルは表面の点が粗く、埋めすぎることがある）
                _av2 = _ap_body_avoid_rigids(_base + [o for o in new_rigids if o.mmd_rigid.type != "0"],
                                             s.ap_margin, keep=s.ap_pen_body_keep, guards=True)
                # それでも体の基礎剛体に重なる、根元の段の剛体は、その剛体のほうを小さくする
                # （柔軟剤式では根元の剛体がボーンの位置＝布の付け根にあり、腰の基礎剛体のすぐ近くになる。
                #   物理の講座: 根元の物理剛体を大きくする理由は無い。ボーン追従剛体と干渉すると動かなくなる）
                root_shrunk = 0
                # 根元を先に、そのあと残りの段も見る（基礎剛体を下限まで細くしても離せなかった所。少数）
                _roots = [g[0] for g in grid if g]
                for _o in _roots + [o for o in new_rigids if o not in _roots]:
                    if _o.mmd_rigid.type == "0":
                        continue
                    for _it in range(12):
                        _ov = _world_verts(_o, _o.matrix_world)
                        if not any(_gjk_intersect(_ov, _world_verts(_b, _b.matrix_world)) for _b in _base
                                   if not (_o.mmd_rigid.collision_group_mask[int(_b.mmd_rigid.collision_group_number)]
                                           or _b.mmd_rigid.collision_group_mask[int(_o.mmd_rigid.collision_group_number)])):
                            break
                        _sz = [v * 0.85 for v in _o.mmd_rigid.size]
                        _o.mmd_rigid.size = _sz
                        context.view_layer.update()
                        if _it == 0:
                            root_shrunk += 1
                if avoid_b and _av2:
                    avoid_b["changed"] += _av2["changed"]
                    avoid_b["short"] = _av2["short"]
                    avoid_b["min_ratio"] = min(avoid_b["min_ratio"], _av2["min_ratio"])
                context.view_layer.update()
        elif s.ap_place_outside:
            body = [o for o in _iter_descendants(root)
                    if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type == "0"
                    and o not in set(new_rigids)]
            pushed = _ap_push_out_of_body(context, new_rigids, body,
                                          margin=s.ap_margin,
                                          max_pass=s.ap_place_pass,
                                          skip_root=s.ap_pen_skip_root,
                                          deep_ratio=s.ap_pen_root_deep,
                                          max_move=s.ap_pen_max_move)

        # グループ名と、作ったときの設定を記録する（一覧から選んで作り直せるように）。
        # 選んでいたボーンも残す（末端を除く設定だと、剛体の無いボーンが分からなくなるため）。
        for o in new_rigids + new_joints:
            try:
                o[_AP_UNIT_KEY] = unit
            except Exception:
                pass
        bones_all = list(dict.fromkeys(list((old_cfg or {}).get("bones", [])) + list(names_all)))
        _autophys._ap_dims_fill(s, grid)          # 実際の大きさを、大きさの欄に書き戻す
        _ap_unit_store(root, unit, {"preset": key, "values": _ap_up_collect(s, {"MAIN", "PEN"}),
                                    "bones": bones_all, "edited": sorted(_autophys._ap_user_edited(s))})
        _ap_unit_stamp(root, unit, order=unit_keep[0], mass_mul=unit_keep[1])
        s.ap_unit_active = unit            # 作ったグループを、そのまま編集中にする
        if not _AP_UNIT_OVERRIDE[0]:
            s.ap_unit_name = ""            # 入力欄は使い切り（次に作る物理まで同じ名前にならないように）

        # 作り直しで消した剛体へぶら下がっていた、ほかのグループのジョイントをつなぎ直す
        _ap_heal_joints(root, arm)
        # 重力バランサー: このグループの連鎖ぜんぶについて、おもりを作り直す。
        # 部位ごとに分けて作っている途中は、全部の部位ができてからまとめて作る。
        bal = None
        sup = None
        if not _AP_PART_BUSY[0]:
            sup = _ap_supports_build(context, root, unit, s)
            new_joints = new_joints + sup["joints"]
            bal = _ap_balancers_build(context, root, unit, s)
            new_rigids = new_rigids + bal["rigids"]
            new_joints = new_joints + bal["joints"]
            bst = _autophys._ap_breast_build(context, root, unit, s)
            new_rigids = new_rigids + bst["rigids"]
            new_joints = [j for j in new_joints if _ap_alive(j)] + bst["joints"]
        # 腕の剛体と当てない: 作った剛体に目印を付け、腕の剛体の非衝突グループへ、この布のグループを足す
        _no_arm = bool(getattr(s, "ap_no_arm", False))
        for _o in new_rigids:
            if _no_arm and not _autophys._ap_is_balancer(_o):
                _o[_autophys._AP_NOARM_KEY] = 1
            elif _autophys._AP_NOARM_KEY in _o:
                del _o[_autophys._AP_NOARM_KEY]
        n_arm, _arm_groups = _autophys._ap_arm_nocol_sync(root, arm)
        _ap_renumber(context, root, new_rigids, "RIGID_BODY")
        _ap_renumber(context, root, new_joints, "JOINT")
        _ap_sort_after(context, root)          # 表示枠の順 → ボーンの順 に並べ直す
        _post_apply_refresh(context)
        _ap_restore_mode(context, prev)
        plabel = _ap_group_label(key)
        msg = ("%s: 列 %d 本 / 剛体 %d 個 / ジョイント %d 個を作成しました"
               % (unit if unit == plabel else "%s（%s）" % (unit, plabel),
                  len(chains), len(new_rigids), len(new_joints)))
        if saki:
            msg += "（先ボーン %d 本は対象外）" % len(saki)
        if pushed:
            msg += "（体の外へ %d 個ずらしました）" % pushed
        if guard_dropped:
            msg += "（いま作った剛体に重なる、ほかの部位の布ガード %d 個を消しました。布ガードを作り直してください）" % guard_dropped
        if root_shrunk:
            msg += "（剛体 %d 個を、体の基礎剛体・布ガードに重ならない大きさまで小さくしました）" % root_shrunk
        if trim_b and trim_b["changed"]:
            msg += ("（布の剛体 %d 個の内側の面を、基礎剛体の外まで下げました。中心の動きはいちばん大きいもので %.2f）"
                    % (trim_b["changed"], trim_b["max_move"]))
        if shift_b and shift_b["moved"]:
            msg += ("（布の剛体 %d 個を、基礎剛体に重ならないよう外向きへ寄せました。いちばん寄せたもので %.2f、厚みの半分まで）"
                    % (shift_b["moved"], shift_b["max_move"]))
        if fill_b and fill_b["changed"]:
            msg += ("（布の剛体 %d 個を厚くして、基礎剛体とのすき間を埋めました。いちばん増やしたもので %.2f）"
                    % (fill_b["changed"], fill_b["max_add"]))
        if avoid_b and avoid_b["changed"]:
            msg += ("（体の基礎剛体 %d 個を、作った物理剛体に触れないよう細くして寄せました。いちばん細くしたもので %d%%）"
                    % (avoid_b["changed"], round(100 * avoid_b["min_ratio"])))
        if skin_cap and skin_cap["changed"]:
            msg += "（肌に入り込む剛体 %d 個を、肌の手前まで薄くしました。最大 %.2f）" % (skin_cap["changed"], skin_cap["max_cut"])
        if avoid_b and avoid_b["short"]:
            msg += "（%d 個は、下限まで細くしても離しきれませんでした。「貫通を直す」で確かめてください）" % avoid_b["short"]
        if foreign:
            _fn = list(dict.fromkeys((st.mmd_rigid.name_j or st.name) for _x, st in foreign))
            msg += "（剛体 %d 個が、ほかの物理用の剛体「%s」%sに埋まっていたので、押し出さずに、当たらない設定にしました）" % (
                len({x.name for x, _st in foreign}), "・".join(_fn[:4]),
                " ほか %d 個" % (len(_fn) - 4) if len(_fn) > 4 else "")
        if fixed:
            msg += "（ロール %d 本を揃えました）" % fixed
        if loose:
            msg += "（付け根を繋ぐ相手が無い列 %d 本は、一段目をボーン追従にしました）" % loose
        if n_rev:
            msg += "（うち逆ジョイント %d 個）" % n_rev
        if n_close:
            msg += "（チェーンの合流 %d か所をジョイントでつなぎました）" % n_close
        if nocol_groups:
            msg += "（鎖と重なっている剛体のグループ %s とは、当たらない設定にしました）" % "・".join(
                str(g) for g in sorted(nocol_groups))
        if loop_pushed:
            msg += "（鎖の剛体 %d 個を、重なっている剛体の外へずらしました）" % loop_pushed
        if sup and sup["strands"]:
            msg += "（長い房 %d 本を支えました）" % sup["strands"]
        if bal and bal["made"]:
            msg += ("（うち重力バランサーのおもり %d 個、いちばん重いもので質量 %.1f%s）"
                    % (bal["made"], bal["max_mass"],
                       "。釣り合いのため剛体 %d 個を重くしました" % bal["raised"] if bal["raised"] else ""))
        cf = _ap_cols_factor(s, ncols, "S")
        if cf > 1.0:
            msg += "（%d列なので横・斜めジョイントを ×%.2f にゆるめました）" % (ncols, cf)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# =====================================================================
# ③-3 プリセット（スカート／髪など用途ごとの既定値）
# =====================================================================
# セットアップ済みモデル6体（剛体2156個・ジョイント3403本）の実測に合わせた既定値。
#   ang_* は MMD軸 (x, y, z) の片側角度（度）。y はボーン軸＝ねじりなので
#   縦ジョイントでは 0（ロック）にするのが実モデルの作り方。
#   横ジョイントは縦の約3倍で、ねじり軸も開ける（スカートの最頻値が3軸とも±30）。
#   減衰は 0.95〜0.999999。実モデルで 0.5 前後のものは基礎剛体だけだった。
#   1.0 は使わない（Bullet が速度を毎回 0 にして剛体が垂れなくなる）。上限は utils.DAMP_MAX。
#   グラデーションでは根元を大きく、末端へ向けて小さくする。
# 用途ごとの既定値。質量・減衰・摩擦は参考にした手付けのモデル 2 体の実測。
#   布（SK/CT/服すそ/ケープ）… 質量 2.0→0.1、減衰 0.99→0.95、摩擦 0、反発 0
#   髪・紐 … 質量 1.0→0.1、減衰 0.98〜0.99 一定、摩擦 0
# 回転制限とバネは、基本の値（autophys._AP_HARDNESS）が後から上書きする。
# 袖・裾の根元（最上段）の前後の回転制限（度）。ビューアで決めた値
ROOT_X_SLEEVE = 20.0

_AP_PRESETS = {
    # スカート（輪）: 横・斜めの移動は基本の値 (0, ±0.1, 0) のまま。輪が骨組みのように固まるので揺れは小さい
    #   （モデル F 18 列 × 6 段で、中ほどの段の振れ 3〜4°）が、止まっているときに震えない。
    #   4.134.0 で「横・斜めの移動を 3 軸 ±0.3 ＋ 垂れる向きを止める」(hold=True, slack=0.0, side_lin=(0.3, 0.3, 0.3)) を
    #   試したが、Blender の剛体計算では良くても、ビューア（MMD の物理）では止まっているときにスカートが震え続けた
    #   （スカートのあたりで動く画素が 1 コマ 88 → 2174）。移動を開けるだけ・移動バネを足すのも同じく震える。4.134.1 で戻した。
    #   柔らかさの変更は、必ずビューアの静止の震えで確かめること。
    "SKIRT": dict(
        group="SKIRT", shape="BOX", vert=True, side=True, loop=True, diag=True, no_arm=True,
        mass=(2.0, 0.1), ldamp=(0.99, 0.95), adamp=(0.99, 0.95),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.75, length_scale=1.6, width_scale=1.6, skip_tip=True),
    # 袖・裾（1 枚の布にも使う）: 手付けのモデル A（旗袍の前後の裾）に合わせた値。
    #   縦の回転は根元 0° から裾 ±20° へ広げる（ねじりは ±10°）。横・斜めも根元 0 から裾へ広げ、
    #   移動も根元 0 から裾へ広げて、裾ほど布が横へ伸び縮みできるようにする。バネは使わない。
    #   横・斜めの値は「列数でゆるめる」（列が少ないと最大 3 倍）が掛かる前の値。3〜7 列の布で ±20°・±1.2 になる。
    #   移動減衰は上ほど小さく（0.5→0.99）、回転減衰は 0.999。質量は 1.0→0.2
    "SLEEVE": dict(
        group="SLEEVE", shape="BOX", vert=True, side=True, loop=True, diag=True, no_arm=True,
        mass=(1.0, 0.2), ldamp=(0.5, 0.99), adamp=(0.999, 0.999),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        # 4.251.0: 板の幅の倍率 1.3 → 0.65、厚みの下限を半分に（ユーザー指示 2026-11-27「裾の初期倍率が高いので、これの半分以下に」。
        # モデル B のジャケットで、板が隣と大きく重なり、厚い板が体の剛体と重なっていた）
        size_scale=0.75, length_scale=1.3, width_scale=0.65, skip_tip=False,
        # 4.162.0: 柔軟剤式（物理の講座。剛体位置＝ボーン位置、JOINT は剛体の間）。
        # 最上段をボーン追従にすると、8 段ほどの布では最初の 1 段ぶんが体に固定され、上げた太ももがそこを突き抜けた
        # （モデル A の前垂れ、ビューア）。最上段も物理にして、体の基礎剛体へ JOINT でつなぐ。先端は板のまま（先ボーンの位置に置く）
        method="SOFT", first_static=False, tip_shape="NONE",
        # 4.164.0: 根元は外へだけ開く（講座: 上段は外へ大きく、内へは回さない）。一段目の横向きカプセルは
        # 自分の軸まわりに回っても何にも当たらないので、± の制限だと布が腹へ食い込み、肌（下着）が透けた
        root_open=(60.0, 0.0),
        # 4.161.0: 一段目は横向きのカプセル（球・板だと、立っているだけで前垂れの端の上から肌が出た。モデル A、ビューア）。
        # 末端の段にも剛体を付ける（無いと裾の最後の段が足を素通りする）
        top_shape="CAPSULE", top_rows=1,
        # 4.138.0: 貫通対策（物理の講座）。板の厚みの下限（ボーンの長さの 15%→55%）、先端の段をカプセル、
        # 根元の前後の回転（X）をゆるめる（最上段の JOINT の X 回転をゆるくすると、めり込みが起きにくい）
        thick_min=(0.07, 0.27),
        cols_loosen=False,
        # 4.172.0: 作るたびに、段数とボーンの長さから理論値を入れる（質量を等比、減衰を全長から、6 段以上は逆ジョイント、
        # 横・斜めは移動も回転も止める）。下の cloth_joints の横・斜めの値と、上の mass / ldamp / adamp は、作るときに上書きされる。
        # モデル A（前垂れ 5×8、後ろ裾 7×10）、ビューア、巻き戻りのない静止: 動いた画素 1212 → 211、交差した面 348 → 255。踊りの交差は同じ（448 → 450）
        theory=True,
        # 板の向きはボーンのロール（既定）。4.150.0 から、自動ボーンがロールを布の面にそろえて作る
        # （4.149.0 ではここを外向きにしていたが、プリセットを読み直さないと効かなかった）
        cloth_joints=dict(ang_top=(ROOT_X_SLEEVE, 0.0, 0.0), ang_bottom=(20.0, 10.0, 20.0),
                          side_ang_top=(0.0, 0.0, 0.0), side_ang_bottom=(7.0, 7.0, 7.0),
                          side_lin_top=(0.0, 0.0, 0.0), side_lin_bottom=(0.4, 0.4, 0.4))),
    "HAIR": dict(
        group="HAIR", shape="CAPSULE", vert=True, side=False, loop=False, diag=False,
        mass=(1.0, 0.1), ldamp=(0.99, 0.99), adamp=(0.99, 0.99),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.75, length_scale=1.5),
    # 形状キープ: バネで全方向に揺れて元の形へ戻す（SpringBone に近い動き）。
    #   ・バネは剛体の重さと長さから自動で決める（発散する限界の 5%）
    #   ・重力で垂れる向きは、根元で 0°・先端で 10° までしか回れないようにする
    #     （長いしっぽの根元はバネだけでは支えきれないため）
    #   ・減衰 0.93 … モデル G の髪・耳・しっぽをビューアで動かして、2〜3回行き来して
    #     1.4〜1.7 秒で収まった値。0.7 以下や、バネ 25% 以上では止まったあとも振れ続けた
    # 回転制限・バネ・減衰は基本の値の代わりにここの値を入れる（keep=True）。
    "KEEP": dict(
        group="KEEP", shape="CAPSULE", vert=True, side=False, loop=False, diag=False,
        mass=(1.0, 0.3), ldamp=(0.93, 0.93), adamp=(0.93, 0.93),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.75, length_scale=1.2,
        keep=True, ang=(30.0, 5.0, 30.0), spring=(20.0, 10.0, 20.0),
        spring_ratio=0.05, slack=10.0),
    # 紐・リボン: 4.238.0 から、手付けのモデル B の頭のリボンに合わせた値（ユーザー指示 2026-11-27
    #   「リボンはモデル B の頭のリボンが参考になります。垂れずに上に動くようになっています」）。
    #   モデル B のリボン: 質量 0.3・減衰 0.95、ジョイントは 1 軸だけ 0°〜40°（60°）の片側。ねじり・移動・バネは 0。
    #   作ったときの形がいちばん下で、重力では垂れない。頭が動くと、上へだけ跳ねて戻る。
    #   ここでは前後・左右とも ±40° を開け、「垂れる向きを止める」（遊び 0）で重力の側だけを 0 にする。
    #   真下に垂れている紐（腰紐など）は、重力で回す力が無いので ±40° のまま揺れる。
    #   前の値（モデル A の腰の紐: 質量 1.0→0.05、減衰 0.9→0.97、回転 ±5°→±15°）では、モデル B の頭のリボンが垂れた
    #   質量は根元 0.3 から先 0.03 へ減らす。全部 0.3 にそろえると、15 段の腰紐が立っているだけで流れていった
    #   （物理だけの測定で、作ったときの位置からのずれ 平均 9.3。根元を重く・先を軽くすれば 0.94、もとのモデルは 0.91）
    "RIBBON": dict(
        group="RIBBON", shape="CAPSULE", vert=True, side=False, loop=False, diag=False,
        mass=(0.3, 0.03), ldamp=(0.95, 0.95), adamp=(0.95, 0.95),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.75, length_scale=1.2,
        hold=True, slack=0.0,
        cloth_joints=dict(ang_top=(40.0, 0.0, 40.0), ang_bottom=(40.0, 0.0, 40.0))),
    # チェーン: 根元（両端）は回転を小さく・減衰を大きく、末端（輪の真ん中）は回転を大きく・減衰を小さくする。
    #   両端がつながった鎖では、自動で「両端 = 根元、真ん中 = 末端」になる（_ap_loop_ts）。
    #   質量は一様（真ん中を軽くすると、スカートの剛体に蹴られて跳ね上がる）。
    "CHAIN": dict(
        group="CHAIN", shape="CAPSULE", vert=True, side=False, loop=False, diag=False,
        mass=(1.0, 1.0), ldamp=(0.99, 0.9), adamp=(0.99, 0.9),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.75, length_scale=1.0,
        ang_top=(15.0, 5.0, 10.0), ang_bottom=(60.0, 20.0, 45.0),
        spring_top=(10.0, 10.0, 10.0), spring_bottom=(0.0, 0.0, 0.0), close_loop=True),
    "TAIL": dict(
        group="TAIL", shape="CAPSULE", vert=True, side=False, loop=False, diag=False,
        mass=(1.0, 0.1), ldamp=(0.98, 0.95), adamp=(0.98, 0.95),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.9, length_scale=2.0),
    "BREAST": dict(
        group="BREAST", shape="SPHERE", vert=True, side=False, loop=False, diag=False,
        mass=(1.5, 0.2), ldamp=(0.999, 0.999), adamp=(0.999, 0.999),
        friction=0.0, friction_bottom=0.0, rest=(0.0, 0.0),
        size_scale=0.75, length_scale=1.05,
        # 4.237.0: モデル E の作り（補助の剛体を挟み、ジョイントは全部ロック）。数値は autophys._ap_breast_build
        breast_soft=True),
}


def _ap_load_builtin_preset(s, key):
    """組み込みプリセット key の既定値を設定 s へ入れる。知らないキーなら False。
    「読み込む」ボタンと、プルダウンで選んだときの自動読み込みの両方から使う。"""
    p = _AP_PRESETS.get(key)
    if p is None:
        return False
    rad = lambda v: tuple(math.radians(x) for x in v)
    s.ap_shape = p["shape"]
    s.ap_vert_joints = p["vert"]
    s.ap_side_joints = p["side"]
    s.ap_side_loop = p["loop"]
    s.ap_diag_joints = p.get("diag", False)
    s.ap_size_scale = p["size_scale"]
    s.ap_length_scale = p["length_scale"]
    s.ap_width_scale = p.get("width_scale", 1.0)
    s.ap_skip_tip = p.get("skip_tip", False)
    # 布の板の厚みの下限と先端の形（指定の無いプリセットでは切る）
    s.ap_thick_min_top, s.ap_thick_min_bottom = p.get("thick_min", (0.0, 0.0))
    s.ap_tip_shape = p.get("tip_shape", "NONE")
    s.ap_tip_shape_rows = 1
    # 列数で横・斜めジョイントをゆるめるか（指定の無いプリセットはオン）。
    # 開いた布（前垂れなど）は 3〜5 列でも 3 倍にゆるみ、隣の列と 1.2 まで離れて布が縦に何倍も伸びた（モデル A の前垂れ）
    s.ap_cols_loosen = bool(p.get("cols_loosen", True))
    # 物理の置き方（曲面式 / 柔軟剤式）と、最上段をボーン追従にするか
    s.ap_method = p.get("method", "CURVED")
    s.ap_first_static = bool(p.get("first_static", False))
    # 板の向きの決め方（指定の無いプリセットはボーンロール）。外向きのときはメッシュの法線で補正する
    s.ap_orient = p.get("orient", "ROLL")
    if s.ap_orient == "OUTWARD":
        s.ap_face_mesh = True
    # 上の段の形と、最上段の縦ジョイントの片側制限、逆ジョイント（指定の無いプリセットでは切る）
    s.ap_top_shape = p.get("top_shape", "NONE")
    s.ap_top_shape_rows = int(p.get("top_rows", 2))
    ro = p.get("root_open")
    s.ap_root_open = bool(ro)
    if ro:
        s.ap_root_open_out, s.ap_root_open_in = math.radians(ro[0]), math.radians(ro[1])
    if "reverse" in p:
        s.ap_reverse_joints = bool(p["reverse"])
    s.ap_friction = p["friction"]
    s.ap_friction_bottom = p.get("friction_bottom", p["friction"])
    s.ap_rest_top, s.ap_rest_bottom = p.get("rest", (0.0, 0.0))
    s.ap_grad_mass = True
    s.ap_mass_top, s.ap_mass_bottom = p["mass"]
    # 理論値を作るたびに入れるか（指定の無いプリセットでは切る。質量の等比も、理論値が入れたときだけ）
    s.ap_theory_auto = bool(p.get("theory", False))
    s.ap_theory_keep = False
    s.ap_mass_geo = False
    s.ap_grad_damp = True
    s.ap_lin_damp_top, s.ap_lin_damp_bottom = p["ldamp"]
    s.ap_ang_damp_top, s.ap_ang_damp_bottom = p["adamp"]
    s.ap_grad_ang = True
    # 回転制限・移動制限・バネは基本の値を入れる（この後で適用）
    # 剛体タイプはふつう「物理演算」。プリセットが指定していればそれ（"2"＝物理＋ボーン位置合わせ）
    s.ap_rb_type = p.get("rb_type", "1")
    # 1本ずつぶら下がる物理は横ジョイントを使わない
    if p["group"] in _AP_SINGLE_STRAND:
        s.ap_side_joints = False
    # 基本の値は用途プリセットのあとに重ねる（角度・減衰・バネを上書き）
    _ap_apply_hardness(s, "NORMAL")
    # 形の切り替えは、プリセットごとの設定（自分で編集して保存したときだけ入る）
    s.ap_shape_split = 0
    # 形状キープなどは基本の値の代わりに専用の値を入れ、重力側を止める設定をオンにする。
    # ほかのプリセットを読み込んだら、この設定はオフへ戻す。
    s.ap_hold_gravity = bool(p.get("hold", p.get("keep")))
    s.ap_spring_auto = bool(p.get("spring_auto", p.get("keep")))
    if "slack" in p:
        # 垂れる側の遊び（前に読み込んだプリセットの値が残らないよう、指定があれば必ず入れる）
        s.ap_hold_slack = math.radians(p["slack"])
    if "side_lin" in p:
        # 横・斜めの移動制限を、基本の値の代わりにここの値（± で開く）にする
        for pre in ("s_", "d_"):
            for suf in ("top", "bottom"):
                setattr(s, "ap_%slin_upper_%s" % (pre, suf), tuple(p["side_lin"]))
                setattr(s, "ap_%slin_lower_%s" % (pre, suf), tuple(-x for x in p["side_lin"]))
    # 長い房の支えも、使うプリセット以外ではオフへ戻す。使うときは数値を既定へ戻す
    s.ap_sup_on = bool(p.get("support"))
    # 腕の剛体と当てない（スカート・袖裾は既定でオン。下ろした腕が布を押さないように）
    s.ap_no_arm = bool(p.get("no_arm", False))
    if s.ap_sup_on:
        for nm in ("ap_sup_chain", "ap_sup_angle", "ap_sup_stop", "ap_sup_free", "ap_sup_mid", "ap_sup_long",
                   "ap_sup_drop", "ap_sup_range", "ap_sup_side", "ap_sup_spring"):
            s.property_unset(nm)
    # 重力バランサー（おもり剛体）を使う組み込みプリセットは無いので、オフへ戻す
    s.ap_bal_on = False
    # 胸は、補助を挟んでロックする作り（指定の無いプリセットでは切る）
    s.ap_breast_soft = bool(p.get("breast_soft", False))
    s.ap_density_auto = False           # 方式「柔軟剤」を重ねたときだけオン
    cj = p.get("cloth_joints")
    if cj:
        # 布: 基本の値（一律の制限とバネ）の代わりに、根元 0 から裾へ広げる制限。バネなし
        s.ap_grad_ang = True
        s.ap_grad_lin = True
        sets = [("", cj["ang_top"], cj["ang_bottom"])]
        if "side_ang_top" in cj:
            sets += [("s_", cj["side_ang_top"], cj["side_ang_bottom"]),
                     ("d_", cj["side_ang_top"], cj["side_ang_bottom"])]
        for pre, top, bot in sets:
            for suf, v in (("top", top), ("bottom", bot)):
                setattr(s, "ap_%sang_upper_%s" % (pre, suf), rad(v))
                setattr(s, "ap_%sang_lower_%s" % (pre, suf), tuple(-x for x in rad(v)))
        if "side_lin_top" in cj:
            for pre in ("s_", "d_"):
                for suf, v in (("top", cj["side_lin_top"]), ("bottom", cj["side_lin_bottom"])):
                    setattr(s, "ap_%slin_upper_%s" % (pre, suf), tuple(v))
                    setattr(s, "ap_%slin_lower_%s" % (pre, suf), tuple(-x for x in v))
        for suf in ("top", "bottom"):
            setattr(s, "ap_lin_upper_%s" % suf, (0.0, 0.0, 0.0))
            setattr(s, "ap_lin_lower_%s" % suf, (0.0, 0.0, 0.0))
        s.ap_grad_spring = False
        for pre in ("", "s_", "d_"):
            for suf in ("top", "bottom"):
                setattr(s, "ap_%sspring_ang_%s" % (pre, suf), (0.0, 0.0, 0.0))
        s.ap_grad_damp = True
        s.ap_lin_damp_top, s.ap_lin_damp_bottom = p["ldamp"]
        s.ap_ang_damp_top, s.ap_ang_damp_bottom = p["adamp"]
    if p.get("keep"):
        ang = rad(p["ang"])
        for suf in ("top", "bottom"):
            setattr(s, "ap_ang_upper_%s" % suf, ang)
            setattr(s, "ap_ang_lower_%s" % suf, tuple(-v for v in ang))
            setattr(s, "ap_lin_upper_%s" % suf, (0.0, 0.0, 0.0))
            setattr(s, "ap_lin_lower_%s" % suf, (0.0, 0.0, 0.0))
            setattr(s, "ap_spring_ang_%s" % suf,
                    tuple(p["spring_bottom"] if suf == "bottom" and "spring_bottom" in p else p["spring"]))
        s.ap_grad_spring = True
        s.ap_spring_ratio = p.get("spring_ratio", 0.05)
        s.ap_hold_slack = math.radians(p.get("slack", 0.0))
        s.ap_lin_damp_top, s.ap_lin_damp_bottom = p["ldamp"]
        s.ap_ang_damp_top, s.ap_ang_damp_bottom = p["adamp"]
        s.ap_anchor_to_parent = True
        s.ap_first_static = False
    if p.get("ang_top"):
        # 根元と末端で回転制限・減衰・バネを変えるプリセット（チェーン）: 基本の値の代わりにここの値を入れる
        for suf, k2 in (("top", "ang_top"), ("bottom", "ang_bottom")):
            ang = rad(p[k2])
            setattr(s, "ap_ang_upper_%s" % suf, ang)
            setattr(s, "ap_ang_lower_%s" % suf, tuple(-v for v in ang))
        s.ap_grad_ang = True
        s.ap_grad_damp = True
        s.ap_lin_damp_top, s.ap_lin_damp_bottom = p["ldamp"]
        s.ap_ang_damp_top, s.ap_ang_damp_bottom = p["adamp"]
        s.ap_spring_ang_top = tuple(p.get("spring_top", (0.0, 0.0, 0.0)))
        s.ap_spring_ang_bottom = tuple(p.get("spring_bottom", (0.0, 0.0, 0.0)))
        s.ap_grad_spring = True
        s.ap_anchor_to_parent = True
        s.ap_first_static = False
    if p.get("close_loop"):
        s.ap_close_loop = True
    # 組み込みを編集して保存してあれば、その値を重ねる
    vals = _ap_bi_values(key)
    if vals:
        _ap_up_apply(s, vals)
    _ap_preset_no_rev_diag(s)
    _ap_retired_off(s)
    return True


# プルダウンでプリセットを選んだときにも同じ読み込みを使えるよう、ops_ap_presets へ渡しておく
_ap_presets_mod._AP_PRESET_LOADER[0] = _ap_load_builtin_preset


# ---------------------------------------------------------------------
# 簡易設定の「方式」
#   プリセット（スカート・髪 … ＝何の物理か）とは別に、作り方を 2 つから選ぶ。
#   ・柔軟剤（おすすめ）: 柔軟剤式（物理の講座）。組み込みの「袖・裾」と同じ作りを、いまのプリセットに重ねる。
#       剛体の位置＝ボーンの位置、最上段も物理、数値は作るたびに段数と長さから入れる（理論値）。
#       根元は外へだけ開く・一段目は横向きカプセル・厚みの下限も入れる。
#       布（横ジョイントあり）だけに重ねる。髪や紐のように 1 本ずつ垂れる物は、プリセットの作りのまま。
#   ・曲面自動: 曲面式。曲面自動設定プラグインと同じ作り（縦・横のジョイントだけ、数値はそのまま使う）。
#       プラグインの設定（.xml）を読み込んであれば、その数値を入れ直す。
#   どちらも、グループ番号・剛体の形・選んでいるプリセットは変えない。
# ---------------------------------------------------------------------
_AP_STYLE_LABEL = {"SOFT": "柔軟剤", "SE": "曲面自動"}


def _ap_style_apply(s, style):
    """いまの設定に、方式 style（"SOFT" / "SE"）を重ねる。知らない方式なら False。"""
    rad = lambda v: tuple(math.radians(x) for x in v)
    if style == "SOFT":
        src = _AP_PRESETS["SLEEVE"]
        # 布かどうかは、横ジョイントの設定か、プリセット（スカート・袖裾は横ジョイントあり）で決める。
        # 横ジョイントの設定だけで決めていたころは、スカートで横ジョイントが切れていると、柔軟剤を押しても
        # 髪と同じ扱いになり、曲面式のままだった（ユーザー指摘 2026-11-27「トグルのオンオフが効いていない」）
        base = _ap_up_base_of_key(s.ap_preset_key)
        cloth = bool(s.ap_side_joints) or bool(_AP_PRESETS.get(base, {}).get("side"))
        if cloth:
            s.ap_side_joints = True
        if not cloth:
            # 1 本ずつ垂れる物（髪・紐など）は、プリセットの作り（置き方・減衰）のまま、
            # 曲げの範囲と質量だけを、房ごとのボーンの密度から決める（autophys._ap_strand_info）。
            # 柔軟剤式と理論値をそのまま入れると、減衰が 0.99 以上・回転 ±30° になって、手付けより動かなくなった（モデル B の髪）
            s.ap_density_auto = True
            return True
        # 布（スカート・裾）も、縦ジョイントの曲げと質量は、列ごとのボーンの密度で決める（減衰と横・斜めは理論値）。
        # 手付けの布と式: モデル F のスカート 5 段・0.49 は 11°（式 14°）、モデル E の上着 7 段・0.52 は 8°（式 8.1°）、
        # モデル B のジャケット 6 段・0.27 は 0°（式 2.5°）。横ジョイントはモデルごとにばらばらで、決まった関係が無かった
        s.ap_density_auto = True
        s.ap_method = "SOFT"
        s.ap_first_static = False
        s.ap_theory_auto = True
        s.ap_cols_loosen = False
        if cloth:
            s.ap_tip_shape = src.get("tip_shape", "NONE")
            s.ap_top_shape = src.get("top_shape", "NONE")
            s.ap_top_shape_rows = int(src.get("top_rows", 1))
            s.ap_thick_min_top, s.ap_thick_min_bottom = src.get("thick_min", (0.0, 0.0))
            s.ap_skip_tip = bool(src.get("skip_tip", False))
            ro = src.get("root_open")
            s.ap_root_open = bool(ro)
            if ro:
                s.ap_root_open_out, s.ap_root_open_in = math.radians(ro[0]), math.radians(ro[1])
            # 縦の回転は「袖・裾」と同じ（根元 → 裾へ広げる）。横・斜めと質量・減衰は、作るときに理論値が入れる
            cj = src["cloth_joints"]
            s.ap_grad_ang = True
            for suf, v in (("top", cj["ang_top"]), ("bottom", cj["ang_bottom"])):
                setattr(s, "ap_ang_upper_%s" % suf, rad(v))
                setattr(s, "ap_ang_lower_%s" % suf, tuple(-x for x in rad(v)))
                setattr(s, "ap_lin_upper_%s" % suf, (0.0, 0.0, 0.0))
                setattr(s, "ap_lin_lower_%s" % suf, (0.0, 0.0, 0.0))
            s.ap_grad_spring = False
        return True
    if style == "SE":
        s.ap_density_auto = False
        s.ap_method = "CURVED"
        s.ap_first_static = False
        # 読み込んだ数値がそのまま使われるように、作るときに数値を書き換える設定を切る
        for k in ("ap_theory_auto", "ap_root_open", "ap_hold_gravity", "ap_spring_auto", "ap_cols_loosen"):
            setattr(s, k, False)
        s.ap_top_shape = "NONE"
        s.ap_tip_shape = "NONE"
        # プラグインは縦と横のジョイントだけを作る
        s.ap_diag_joints = False
        s.ap_reverse_joints = False
        path = bpy.path.abspath(s.se_xml) if s.se_xml else ""
        if path and os.path.isfile(path):
            try:
                from .ops_ap_presets import _se_load_file
                _se_load_file(s, path)
            except OSError:
                pass
        return True
    return False


def _ap_alive(o):
    """消されていないオブジェクトか。"""
    try:
        return o is not None and o.name in bpy.data.objects
    except ReferenceError:
        return False


class MMDPBE_OT_ap_style(Operator):
    bl_idname = "mmd_pbe.ap_style"
    bl_label = "方式を選ぶ"
    bl_description = ("物理の方式を選ぶ。柔軟剤（おすすめ）: 柔軟剤式で、数値は段数と長さから自動で入れる。"
                      "曲面自動: 曲面式で、曲面自動設定プラグインと同じ作り（設定の .xml を読み込める）。"
                      "プリセット（スカート・髪など）を変えても、選んだ方式を保つ。"
                      "作ってあるグループを選んでいるときは、「この設定で作り直す」で反映される")
    bl_options = {"REGISTER", "UNDO"}

    style: EnumProperty(items=[("SOFT", "柔軟剤", ""), ("SE", "曲面自動", "")], default="SOFT", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        if not _ap_style_apply(s, self.style):
            return {"CANCELLED"}
        s.style_keep = self.style
        _autophys._ap_auto_stamp(s)
        msg = "方式を「%s」にしました" % _AP_STYLE_LABEL[self.style]
        if self.style == "SE":
            path = bpy.path.abspath(s.se_xml) if s.se_xml else ""
            if path and os.path.isfile(path):
                msg += "（数値: %s）" % os.path.basename(path)
            else:
                msg += "。数値はいまのままです（プラグインの設定 .xml を読み込めます）"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_ap_preset(Operator):
    bl_idname = "mmd_pbe.ap_preset"
    bl_label = "プリセット読み込み"
    bl_description = ("スカート／髪など用途ごとの既定値（形状・横ジョイントの有無・"
                      "質量と減衰のグラデーション・回転制限）をまとめて設定する。"
                      "＋で追加した自作プリセットを選んでいるときは、保存した設定を読み込む")
    bl_options = {"REGISTER", "UNDO"}

    preset: StringProperty(default="", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        key = self.preset or s.ap_preset
        if key.startswith(_AP_UP_PREFIX):
            # ＋で追加した自作プリセット（保存しておいた設定値をそのまま戻す）
            return _ap_up_load(self, context, key[len(_AP_UP_PREFIX):])
        if key not in _AP_PRESETS:
            self.report({"ERROR"}, "不明なプリセット: %s" % key)
            return {"CANCELLED"}
        p = _AP_PRESETS[key]
        s.ap_preset_key = key
        _ap_load_builtin_preset(s, key)
        # 簡易設定で方式を選んであれば、プリセットを変えても保つ
        if getattr(s, "style_keep", "PRESET") in _AP_STYLE_LABEL:
            _ap_style_apply(s, s.style_keep)
        _autophys._ap_auto_stamp(s)
        self.report({"INFO"}, "プリセット「%s」%sを読み込みました"
                    % (_ap_group_label(p["group"]), "（編集済み）" if _ap_bi_values(key) else ""))
        return {"FINISHED"}


# =====================================================================
# ③-7 用途ごとのグループ管理
# =====================================================================
class MMDPBE_OT_ap_group_select(Operator):
    bl_idname = "mmd_pbe.ap_group_select"
    bl_label = "プリセットで選択"
    bl_description = "そのプリセットで作った剛体/ジョイントをビューで選択する"
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})
    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})     # グループ名（あればこちらが優先）
    kind: EnumProperty(
        items=[("BOTH", "両方", ""), ("RIGID", "剛体", ""), ("JOINT", "ジョイント", "")],
        default="BOTH", options={"HIDDEN"})

    def execute(self, context):
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        key = self.group or context.scene.mmd_pbe.ap_group
        want = {"RIGID": ("RIGID_BODY",), "JOINT": ("JOINT",)}.get(
            self.kind, ("RIGID_BODY", "JOINT"))
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        try:
            bpy.ops.object.select_all(action="DESELECT")
        except Exception:
            pass
        n = 0
        first = None
        for o in (_ap_unit_objs(root, self.unit) if self.unit else _ap_tagged(root, key)):
            if _mmd_type(o) not in want:
                continue
            try:
                o.hide_set(False)
                o.select_set(True)
            except Exception:
                continue
            first = first or o
            n += 1
        if first is not None:
            context.view_layer.objects.active = first
        self.report({"INFO"}, "%s: %d 個を選択しました" % (self.unit or _ap_group_label(key), n))
        return {"FINISHED"}


class MMDPBE_OT_ap_group_visibility(Operator):
    bl_idname = "mmd_pbe.ap_group_visibility"
    bl_label = "プリセットの表示切替"
    bl_description = "そのプリセットで作った剛体/ジョイントの表示を切り替える"
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})
    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})     # グループ名（あればこちらが優先）
    show: BoolProperty(default=True, options={"HIDDEN"})

    def execute(self, context):
        root = _pmxe_model_root(context)
        if root is None:
            return {"CANCELLED"}
        key = self.group or context.scene.mmd_pbe.ap_group
        n = 0
        for o in (_ap_unit_objs(root, self.unit) if self.unit else _ap_tagged(root, key)):
            if _mmd_type(o) not in ("RIGID_BODY", "JOINT"):
                continue
            try:
                o.hide_set(not self.show)
                n += 1
            except Exception:
                pass
        self.report({"INFO"}, "%s: %d 個を%sにしました"
                    % (self.unit or _ap_group_label(key), n, "表示" if self.show else "非表示"))
        return {"FINISHED"}


class MMDPBE_OT_ap_group_delete(Operator):
    bl_idname = "mmd_pbe.ap_group_delete"
    bl_label = "まとめて削除"
    bl_description = "そのグループ（またはプリセット）の剛体/ジョイントをまとめて削除する"
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})
    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})     # グループ名（あればこちらが優先）

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        root = _pmxe_model_root(context)
        if root is None:
            return {"CANCELLED"}
        key = self.group or context.scene.mmd_pbe.ap_group
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        targets = [o for o in (_ap_unit_objs(root, self.unit) if self.unit else _ap_tagged(root, key))
                   if _mmd_type(o) in ("RIGID_BODY", "JOINT")]
        # 先にジョイントを消してから剛体を消す（参照が残らないように）
        targets.sort(key=lambda o: 0 if _mmd_type(o) == "JOINT" else 1)
        n = 0
        for o in targets:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                n += 1
            except Exception:
                pass
        _purge_dead_physics(root)
        # 消したものがアクティブだったら、このモデルのアーマチュアをアクティブに戻す。
        # アクティブが空のままだと、次の作成がシーンの別のモデルに向かってしまう。
        if context.view_layer.objects.active is None:
            model_mod, _rb, _mo = _import_mmd_tools_api()
            arm = model_mod.FnModel.find_armature_object(root) if model_mod is not None else None
            if arm is not None:
                try:
                    context.view_layer.objects.active = arm
                except Exception:
                    pass
        s = context.scene.mmd_pbe
        if s.ap_unit_active and not _ap_unit_objs(root, s.ap_unit_active):
            s.ap_unit_active = ""          # 編集中のグループが無くなったら選択を外す
        # 消した剛体へぶら下がっていた、ほかのグループのジョイントを親筋の剛体へつなぎ直す
        heal = _ap_heal_joints(root)
        _post_apply_refresh(context)
        msg = "%s: %d 個を削除しました" % (self.unit or _ap_group_label(key), n)
        if heal["relinked"]:
            msg += " / ジョイント %d 本をつなぎ直し" % heal["relinked"]
        if heal["left"]:
            msg += (" / つなぎ先が無くなったジョイント: %d 本（体の基礎剛体を作ると、つなぎ直します）"
                    % heal["left"])
        self.report({"WARNING"} if heal["left"] else {"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_ap_group_tag(Operator):
    bl_idname = "mmd_pbe.ap_group_tag"
    bl_label = "選択をこのプリセットに登録"
    bl_description = ("ビューで選択中の剛体/ジョイントを、2章で選んでいるプリセットの物理として登録する。"
                      "手で作った既存の物理も、プリセットごとの一括設定の対象にできる")
    bl_options = {"REGISTER", "UNDO"}

    by_chain: BoolProperty(
        name="名前から段数を推定", default=True,
        description="名前末尾の数字（_01, _02 …）を段数、数字より前を列として記録する")

    def execute(self, context):
        s = context.scene.mmd_pbe
        key = s.ap_group
        objs = [o for o in context.selected_objects
                if _mmd_type(o) in ("RIGID_BODY", "JOINT")]
        if not objs:
            self.report({"WARNING"}, "剛体/ジョイントを選択してください")
            return {"CANCELLED"}
        groups = {}
        if self.by_chain:
            import re
            for o in objs:
                nm = o.mmd_rigid.name_j if _mmd_type(o) == "RIGID_BODY" else o.mmd_joint.name_j
                nm = nm or o.name
                m = re.search(r"(\d+)\s*$", nm)
                stem = nm[:m.start(1)] if m else nm
                lv = int(m.group(1)) if m else 0
                groups.setdefault(stem, []).append((lv, o))
        n = 0
        if groups:
            for ci, stem in enumerate(sorted(groups)):
                items = sorted(groups[stem], key=lambda x: x[0])
                for li, (_lv, o) in enumerate(items):
                    _ap_tag(o, key, level=li, chain=ci)
                    n += 1
        else:
            for i, o in enumerate(objs):
                _ap_tag(o, key, level=i, chain=0)
                n += 1
        coll = _ap_phys_collection(context and _pmxe_model_root(context), key)
        for o in objs:
            _ap_link_phys_collection(o, coll)
            # 編集中のグループがあればそのグループへ。無ければプリセットの名前のグループになる
            try:
                if s.ap_unit_active:
                    o[_AP_UNIT_KEY] = s.ap_unit_active
                elif _AP_UNIT_KEY in o:
                    del o[_AP_UNIT_KEY]
            except Exception:
                pass
        self.report({"INFO"}, "%d 個をプリセット「%s」に登録しました（列 %d 本）"
                    % (n, _ap_group_label(key), max(1, len(groups))))
        return {"FINISHED"}


# =====================================================================
# 逆ジョイント（いまあるジョイントに、あとから足す／外す）
# =====================================================================
def _ap_reverse_targets(context, s, root):
    """対象のジョイント。ビューで選択中のジョイントがあればそれ、無ければ
    2章で選んでいるプリセットで作ったジョイント。戻り値 (ジョイントのリスト, 選択を使ったか)。"""
    sel = [o for o in context.selected_objects if _mmd_type(o) == "JOINT"]
    if sel:
        return sel, True
    return _ap_scope_objs(root, s, "JOINT"), False


class MMDPBE_OT_ap_reverse_joints(Operator):
    bl_idname = "mmd_pbe.ap_reverse_joints"
    bl_label = "逆ジョイントを作る"
    bl_description = ("ジョイント1本ごとに、剛体AとBを入れ替えたジョイントを同じ位置にもう1本作る。"
                      "長い房や布が伸びにくくなる。対象はビューで選択中のジョイント、"
                      "選択が無ければ2章で選んでいるプリセットのジョイント。"
                      "すでに逆ジョイントのあるものは飛ばす")
    bl_options = {"REGISTER", "UNDO"}

    vert_only: BoolProperty(
        name="縦ジョイントだけ", default=True,
        description="このアドオンで作った横・斜めジョイントには作らない"
                    "（手で作ったジョイントは種類が分からないので、選択したものすべてに作る）")

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        prev = _ap_leave_edit(context)
        _ap_template_reset()
        targets, by_sel = _ap_reverse_targets(context, s, root)
        allj = [o for o in _iter_descendants(root) if _mmd_type(o) == "JOINT"]
        made, skipped = [], 0
        for j in targets:
            if _ap_is_reverse(j):
                continue
            if self.vert_only and j.get(_AP_JKIND_KEY) in ("S", "D"):
                continue
            if _ap_reverse_partner(j, allj) is not None:
                skipped += 1
                continue
            rj = _ap_make_reverse_joint(context, j)
            if rj is not None:
                made.append(rj)
        if made:
            _ap_renumber(context, root, made, "JOINT")
            _ap_sort_after(context, root)
            _post_apply_refresh(context)
        _ap_restore_mode(context, prev)
        if not made:
            self.report({"WARNING"}, "逆ジョイントを作る対象がありません"
                        + ("（%d 本にはすでにあります）" % skipped if skipped else
                           "（ジョイントを選択するか、2章でプリセットを選んでください）"))
            return {"CANCELLED"}
        self.report({"INFO"}, "逆ジョイント %d 個を作成しました（%s%s）" % (
            len(made), "選択中のジョイント" if by_sel else _ap_group_label(s.ap_group),
            "、すでにある %d 本は飛ばしました" % skipped if skipped else ""))
        return {"FINISHED"}


class MMDPBE_OT_ap_reverse_joints_remove(Operator):
    bl_idname = "mmd_pbe.ap_reverse_joints_remove"
    bl_label = "逆ジョイントを消す"
    bl_description = ("このアドオンで作った逆ジョイントを消す。対象はビューで選択中のジョイント、"
                      "選択が無ければ2章で選んでいるプリセットのジョイント。元のジョイントは残す")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        prev = _ap_leave_edit(context)
        targets, by_sel = _ap_reverse_targets(context, s, root)
        n = 0
        for j in [o for o in targets if _ap_is_reverse(o)]:
            try:
                bpy.data.objects.remove(j, do_unlink=True)
                n += 1
            except Exception:
                pass
        if n:
            _purge_dead_physics(root)
            _post_apply_refresh(context)
        _ap_restore_mode(context, prev)
        if not n:
            self.report({"WARNING"}, "消す逆ジョイントがありません")
            return {"CANCELLED"}
        self.report({"INFO"}, "逆ジョイント %d 個を消しました（%s）" % (
            n, "選択中のジョイント" if by_sel else _ap_group_label(s.ap_group)))
        return {"FINISHED"}


# =====================================================================
# ③-6 貫通回避（位置・大きさの自動調整）
# =====================================================================
def _ap_pen_targets(context, s, root, scope=""):
    """貫通チェック/調整の対象を返す。戻り値 (調べる剛体のリスト, 直す対象の集合, 触らない剛体の集合)。

    調べる剛体には、衝突相手になる体の基礎剛体なども入れる。
    直す対象の集合が None なら、調べる剛体どうしの貫通を全部直す。
    集合があるときは、少なくとも片方がその集合に入っている組だけを直す。
    scope を渡すと、パネルの「対象」の代わりにそれを使う。
    「選択中」「モデル全部」以外では、このアドオンで作っていない剛体は相手として調べるだけで、
    大きさも位置も変えない。"""
    scope = scope or s.ap_pen_scope
    # 重力バランサーのおもりは、どれとも当たらない計算用の剛体なので対象にしない
    if scope == "SELECTED":
        return [o for o in context.selected_objects
                if _mmd_type(o) == "RIGID_BODY" and not _ap_is_balancer(o)], None, set()
    allr = [o for o in _iter_descendants(root)
            if _mmd_type(o) == "RIGID_BODY" and not _ap_is_balancer(o)]
    if scope == "ALL":
        return allr, None, set()
    foreign = {o for o in allr if not _ap_tag_of(o)}
    # このアドオンで作った物理（体の基礎剛体とガードは「相手側」なので除く）
    made = {o for o in allr if _ap_unit_of(o)}
    if scope == "TAGGED":
        return (allr, made, foreign) if made else ([], None, set())
    # GROUP: 一覧で選んでいるグループ。選んでいなければ、作った物理すべて
    name = s.ap_unit_active
    mine = {o for o in made if _ap_unit_of(o) == name} if name else set()
    if not mine:
        mine = made
    return (allr, mine, foreign) if mine else ([], None, set())


from .utils import _compute_overlaps  # 重なり検出（赤）と突き合わせる


class MMDPBE_OT_ap_check_penetration(Operator):
    bl_idname = "mmd_pbe.ap_check_penetration"
    bl_label = "貫通チェック"
    bl_description = ("剛体同士がポリゴン単位で食い込んでいる組を数える"
                      "（非衝突グループで当たらない組は除く）")
    bl_options = {"REGISTER"}

    scope: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        objs, focus, _frozen = _ap_pen_targets(context, s, root, self.scope)
        if len(objs) < 2:
            self.report({"WARNING"}, "対象の剛体がありません")
            return {"CANCELLED"}
        context.view_layer.update()
        jointed = _ap_jointed_pairs(root) if s.ap_pen_skip_jointed else None
        pairs = _ap_pen_pairs(context, objs, collide_only=True,
                              skip_root_vs_static=s.ap_pen_skip_root,
                              jointed=jointed, deep_ratio=s.ap_pen_root_deep, focus=focus)
        if not pairs:
            self.report({"INFO"}, "貫通なし（%d 個を確認）" % len(objs))
            return {"FINISHED"}
        sample = "、".join("%s↔%s" % (a.name, b.name) for a, b, _va, _vb in pairs[:3])
        self.report({"WARNING"}, "貫通 %d 組（%d 個中）: %s%s"
                    % (len(pairs), len(objs), sample, " …" if len(pairs) > 3 else ""))
        return {"FINISHED"}


class MMDPBE_OT_ap_resolve_penetration(Operator):
    bl_idname = "mmd_pbe.ap_resolve_penetration"
    bl_label = "貫通を自動調整"
    bl_description = ("剛体同士がぶつからないよう位置と大きさを少しずつ直す。"
                      "重なり検出（赤表示）で赤く出る組が対象。"
                      "隙間ぶんの余裕を残すので、接していてもポリゴンは貫通しない。"
                      "「体の基礎剛体も調整する」がオンなら、物理剛体を細らせ、"
                      "体の基礎剛体は当たっている側を引っ込める")
    bl_options = {"REGISTER", "UNDO"}

    scope: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        # 胸の当たり用の球を、あとから作った布（ジャケットなど）と重ならない大きさへ
        try:
            _autophys._ap_breast_guard_fit(context, root)
        except Exception:
            pass
        objs, focus, frozen = _ap_pen_targets(context, s, root, self.scope)
        if len(objs) < 2:
            self.report({"WARNING"}, "「%s」には、このアドオンで作った物理がありません。"
                                     "直したいモデルのオブジェクトを選んでから押してください" % root.name)
            return {"CANCELLED"}
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        # 先に布や髪を「体のメッシュ」の外へ出しておく。
        # 剛体どうしの調整を先にやると、体の剛体が細らされてしまい、
        # そのぶん布が服の中へ入り込んだままになる。
        mesh_fixed = 0
        mesh_moved = 0
        mesh_tags = set()
        # 「物理のあるメッシュに触れない」基礎剛体を使うときは、ここで布の厚みを詰めない。
        # 基礎剛体のほうが布から離れているので、布の板が肌のメッシュを含んでいても剛体どうしは当たらない。
        # 詰めると板が紙のように薄くなり（モデル A の前垂れで 18 個、最小 0.049）、足が板の間を抜ける
        if s.ap_pen_vs_mesh and not getattr(s, "ap_body_avoid_phys", False):
            arm = None
            model_mod, _rb, _mo = _import_mmd_tools_api()
            if model_mod is not None:
                arm = model_mod.FnModel.find_armature_object(root)
            P = (_ap_body_mesh_points(context, _model_meshes(root), arm,
                                      s.ap_min_weight) if arm is not None else None)
            if P is not None and len(P):
                kr = max(0.0, min(1.0, s.ap_pen_keep_ratio))
                # 下限は「最初の大きさ」から決める。今の大きさから決めると、押すたびに半分ずつ細くなる
                refs = [(o, _ap_size_ref(o)) for o in _iter_descendants(root)
                        if _mmd_type(o) == "RIGID_BODY"]
                for o in objs:
                    if o.mmd_rigid.type == "0" or o in frozen:
                        continue        # 体の剛体そのものと、このアドオンで作っていない剛体は対象外
                    if focus is not None and o not in focus:
                        continue        # 直す対象のグループだけ
                    # 対象は布（板の剛体と、スカート・袖裾の用途）だけ。
                    # 髪の根元は顔や頭のメッシュを、胸の剛体は胸のメッシュを必ず含むので、
                    # これらまで詰めると、どこにも当たっていない剛体が軒並み半分に細くなる。
                    if o.mmd_rigid.shape != "BOX" and _ap_tag_of(o) not in ("SKIRT", "SLEEVE"):
                        continue
                    floor = [v * kr for v in _ap_size_ref(o)]
                    if getattr(s, "ap_pen_keep_depth", False):
                        # 厚みを保つ: 外へ動かして出す（ボーン長 × 1 まで）。出しきれない分だけ厚みを詰める
                        mv = _ap_move_out_of_points(o, P, s.ap_pen_mesh_allow,
                                                    _ap_bone_leash(o, max(0.5, s.ap_pen_max_move)))
                        if mv > 1e-6:
                            mesh_moved += 1
                            context.view_layer.update()
                        if _ap_count_inside(o, P) <= s.ap_pen_mesh_allow:
                            continue
                    if _ap_shrink_out_of_points(o, P, s.ap_pen_mesh_allow,
                                                s.ap_pen_min_size, floor) > 1e-6:
                        mesh_fixed += 1
                        mesh_tags.add(_ap_tag_of(o))
                # 揃えるのは、今回細らせた用途だけ（何も変えていない用途まで揃え直さない）
                if s.ap_uniform_size:
                    for key in mesh_tags:
                        if not key or key == "BODY":
                            continue
                        _ap_uniform_level_sizes([o for o in _ap_tagged(root, key, "RIGID_BODY")
                                                 if not _ap_is_balancer(o)])
                for o, ref in refs:
                    _ap_size_remember(o, ref)
                context.view_layer.update()

        # 先に、体の基礎剛体を物理剛体の面から離す（物理剛体はボーンの位置のまま、大きさも変えない）。
        # 平らな板が丸い足に角で当たるような重なりは、これで無くなる
        avoid = None
        # 「物理を外へ出す」がオンなら、体の基礎剛体は細らせない（物理剛体のほうを外へ動かす）
        push_out = bool(getattr(s, "ap_pen_push_out", False))
        body_adj = s.ap_pen_body_adjust and not push_out
        if getattr(s, "ap_body_avoid_phys", False) and body_adj:
            context.view_layer.update()
            avoid = _ap_body_avoid_rigids(objs, s.ap_margin, frozen=frozen, keep=s.ap_pen_body_keep)
            context.view_layer.update()
        stats = {}
        fixed, remain = _ap_resolve_penetration(
            context, objs,
            margin=s.ap_margin, max_pass=s.ap_pen_pass,
            allow_move=s.ap_pen_move, allow_shrink=s.ap_pen_shrink,
            min_size=s.ap_pen_min_size, collide_only=True,
            skip_root_vs_static=s.ap_pen_skip_root,
            keep_ratio=s.ap_pen_keep_ratio,
            jointed=_ap_jointed_pairs(root) if s.ap_pen_skip_jointed else None,
            deep_ratio=s.ap_pen_root_deep,
            max_move=s.ap_pen_max_move,
            body_share=(s.ap_pen_body_ratio if body_adj else 0.0),
            keep_length=s.ap_pen_keep_length,
            body_keep_ratio=s.ap_pen_body_keep,
            focus=focus, stats=stats,
            body_move=s.ap_pen_body_move, frozen=frozen,
            keep_depth=getattr(s, "ap_pen_keep_depth", False),
            push_out=push_out,
        )
        # 体の剛体を細らせたあと、布がズボンなど体のメッシュへ
        # 食い込んだままになることがあるので、実メッシュでも詰める
        # 左右を揃えるのは、今回細らせた体の剛体だけ（元から左右で違う作りの所は触らない）
        sym = 0
        if s.ap_pen_symmetrize and stats.get("body"):
            sym = _ap_symmetrize_body_sizes(root, only={n for n, _r in stats["body"]},
                                            before=stats.get("size0"))
        # 位置や大きさが変わった剛体に合わせて、重力バランサーのおもりを作り直す
        if fixed or mesh_fixed:
            rebuilt = False
            for unit in sorted({_ap_unit_of(o) for o in objs} - {""}):
                if _ap_supports_of(root, unit):
                    _ap_supports_build(context, root, unit, s, force=True, use_cfg=True)
                    rebuilt = True
                if _ap_balancers_of(root, unit)[0]:
                    _ap_balancers_build(context, root, unit, s, force=True, use_cfg=True)
                    rebuilt = True
            if rebuilt:
                _ap_sort_after(context, root)
        # 布を動かした・細らせたあとの位置で、胸の当たり用の球を合わせ直す（布が球の中へ寄ることがある）
        try:
            _autophys._ap_breast_guard_fit(context, root)
        except Exception:
            pass
        _post_apply_refresh(context)
        tail = ("（左右 %d 組の大きさを揃えました）" % sym) if sym else ""
        if avoid and avoid["changed"]:
            tail += ("（体の基礎剛体 %d 個を、物理剛体に触れないよう細くして寄せました。いちばん細くしたもので %d%%）"
                     % (avoid["changed"], round(100 * avoid["min_ratio"])))
        if mesh_moved:
            tail += "（体のメッシュへの食い込みで %d 個を外へ動かしました）" % mesh_moved
        if mesh_fixed:
            tail += "（体のメッシュへの食い込みで %d 個を細らせました）" % mesh_fixed
        body = stats.get("body") or []
        if body:
            tail += ("（体の基礎剛体 %d 個も細らせました。いちばん細くしたもので元の %d%%）"
                     % (len(body), round(100 * min(r for _n, r in body))))
        pushed = stats.get("pushed") or []
        if pushed:
            tail += ("（物理剛体 %d 個を外へ出しました。いちばん動かしたもので %.3f）"
                     % (len(pushed), max(d for _n, d in pushed)))
        moved = stats.get("body_moved") or []
        if moved:
            tail += "（体の基礎剛体 %d 個は、当たる側を引っ込めるため位置もずらしました）" % len(moved)
        # 重なり検出（赤）とも突き合わせる。ここまでの判定で見逃す組（つながった組など）が残っていれば伝える
        context.view_layer.update()
        mine = {o.name for o in _iter_descendants(root)}
        red = sorted(n for n in _compute_overlaps(context)[0] if n in mine)
        if remain:
            if push_out:
                hint = "ボーン長の半分まで外へ出しても足りませんでした。「残す割合」を下げるか、「物理を外へ出す」をオフにしてください"
            elif s.ap_pen_body_adjust:
                hint = "「体を残す割合」「残す割合」を下げるか、「動かせる距離」を上げてください"
            else:
                hint = "「体の基礎剛体も調整する」をオンにしてください"
            left = stats.get("left") or []
            names = "、".join("%s↔%s" % p for p in left[:3]) + (" …" if len(left) > 3 else "")
            self.report({"WARNING"}, "%s: %d 回調整しましたが %d 組が残りました: %s（%s）%s"
                        % (root.name, fixed, remain, names, hint, tail))
        elif red:
            self.report({"WARNING"}, "%s: %d 回調整しました。赤が %d 個残っています: %s%s（「つながった組は見逃す」や、"
                                     "対象の範囲から外れた組です）%s"
                        % (root.name, fixed, len(red), "、".join(red[:3]), " …" if len(red) > 3 else "", tail))
        else:
            self.report({"INFO"}, "%s: %d 回の調整で貫通を解消しました（%d 個）%s"
                        % (root.name, fixed, len(objs), tail))
        return {"FINISHED"}


class MMDPBE_OT_ap_phys_collections(Operator):
    bl_idname = "mmd_pbe.ap_phys_collections"
    bl_label = "物理をコレクションに分ける"
    bl_description = ("作った・取り込んだ剛体とジョイントを、ジャンル（髪・スカート・体の基礎剛体など）ごとのコレクションに分け、"
                      "Physics コレクションにまとめる。前の版で作ったファイルの整理にも使う。"
                      "mmd_tools の入れ物など、ほかのコレクションからは外さない")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        n = _autophys._ap_phys_collect_all(root)
        pr = _autophys._ap_phys_root_collection(root, create=False)
        if pr is None:
            self.report({"INFO"}, "分ける物理がありません（作った物理・取り込んだ物理がありません）")
            return {"FINISHED"}
        self.report({"INFO"}, "「%s」の中に %d ジャンルに分けました（入れ直した数 %d）" % (pr.name, len(pr.children), n))
        return {"FINISHED"}


class MMDPBE_OT_ap_run_all(Operator):
    bl_idname = "mmd_pbe.ap_run_all"
    bl_label = "まとめて実行"
    bl_description = ("選択ボーンへの物理作成 → グループ/干渉の自動設定 → "
                      "グラデーション → 貫通の自動調整 を続けて実行する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for op, kw in (("ap_chain_build", {}), ("ap_assign_groups", {}),
                       ("ap_gradient", {}), ("ap_resolve_penetration", {})):
            try:
                r = getattr(bpy.ops.mmd_pbe, op)(**kw)
            except Exception as e:
                self.report({"ERROR"}, "%s で失敗: %s" % (op, e))
                return {"CANCELLED"}
            if "CANCELLED" in r and op == "ap_chain_build":
                return {"CANCELLED"}
        self.report({"INFO"}, "まとめて実行が終わりました")
        return {"FINISHED"}


def _ap_guard_initial(s, own_nums=None):
    """ガードを作った直後の (グループ番号, 非衝突マスク)。

    「自分のグループのみオン」なら、ガード用の番号。マスクは、受け持つ布の番号（own_nums）だけ
    オフ＝その布とだけ当たる。「ガードは受け持つグループとだけ当てる」がオフなら、
    ガード用の番号だけオン＝ほかのグループ全部と当たる。
    「用途ごとに自動」なら従来どおり、番号1・全部オン（どれとも当てない）で置いておき、
    「グループ/干渉を自動設定」で布ごとの番号と相手を決める。"""
    if _ap_mask_self_only(s):
        num = _ap_group_settings(s).get("GUARD", (9, False, False))[0]
        if own_nums and getattr(s, "ap_guard_own_only", True):
            return num, _ap_guard_mask(own_nums)
        return num, _ap_self_mask(num)
    return 1, [True] * 16


def _ap_guard_target(s, root, unit="", group=""):
    """布ガードを作る相手を決める。戻り値 (グループ名, プリセットのキー, 布剛体のリスト)。

    一覧で選んでいるグループがあれば、そのグループの剛体だけが相手。
    選んでいなければ、選んでいるプリセットで作った剛体すべて（グループ名は空）。"""
    name = unit or ("" if group else getattr(s, "ap_unit_active", ""))
    if name:
        cloth = [o for o in _ap_unit_objs(root, name, "RIGID_BODY") if not _ap_is_balancer(o)]
        if cloth:
            return name, _ap_tag_of(cloth[0]), cloth
    key = group or s.ap_group
    return "", key, [o for o in _ap_tagged(root, key, "RIGID_BODY") if not _ap_is_balancer(o)]


def _ap_guard_selection(context):
    """選択から、布ガードで覆う範囲の材料を集める。モードを変える前に呼ぶこと。

    戻り値 (種類, メッシュオブジェクトのリスト)。
      "EDIT"   … メッシュの編集モード。選択中の頂点（辺・面を選んでいれば、その頂点）が範囲
      "OBJECT" … オブジェクトモード。選択中のメッシュオブジェクトの全頂点が範囲
      ""       … 範囲にできる選択が無い"""
    if context.mode == "EDIT_MESH":
        objs = [o for o in context.objects_in_mode if o.type == "MESH"]
        return ("EDIT" if objs else ""), objs
    objs = [o for o in context.selected_objects
            if o.type == "MESH" and _mmd_type(o) not in ("RIGID_BODY", "JOINT")]
    return ("OBJECT" if objs else ""), objs


def _ap_guard_selection_points(context, arm, kind, objs):
    """選択範囲の点 [(ワールド座標, いちばんウェイトの大きいボーン名。無ければ空)] を返す。
    編集モードを抜けたあとに呼ぶ（抜けると頂点の選択がメッシュへ書き戻される）。"""
    bone_names = set(arm.pose.bones.keys())
    try:
        deps = context.evaluated_depsgraph_get()
    except Exception:
        deps = None
    out = []
    for mo in objs:
        me0 = mo.data
        me, mw = me0, mo.matrix_world
        if deps is not None:
            try:
                evo = mo.evaluated_get(deps)
                me, mw = evo.data, evo.matrix_world
            except Exception:
                me, mw = me0, mo.matrix_world
        if kind == "EDIT":
            idx = [v.index for v in me0.vertices if v.select and not v.hide]
            if len(me.vertices) != len(me0.vertices):
                me, mw = me0, mo.matrix_world      # モディファイアで頂点数が変わるなら、元の形で測る
        else:
            idx = range(len(me.vertices))
        gi = {vg.index: vg.name for vg in mo.vertex_groups if vg.name in bone_names}
        # ミラーモディファイアのメッシュは、編集モードで選べるのが元の側だけ。選んだ頂点の反対側も範囲に入れる
        # （モデル H: 体メッシュがミラーで、右足の肌を選べず、右足にガードが作られなかった。4.177.0）。
        # 元メッシュで測るとき（モディファイアで頂点数が変わるとき）だけ。評価済みで測るときは、もう反対側が入っている
        mir = None
        if me is me0:
            for md in mo.modifiers:
                if md.type == "MIRROR" and md.show_viewport and md.mirror_object is None and md.use_axis[0]:
                    mir = md
                    break
        for i in idx:
            v = me.vertices[i]
            best, bw = "", 0.0
            for x in v.groups:
                nm = gi.get(x.group)
                if nm and x.weight > bw:
                    best, bw = nm, x.weight
            out.append((mw @ v.co, best))
            if mir is not None and abs(v.co.x) > max(1e-6, float(mir.merge_threshold)):
                fb = bpy.utils.flip_name(best) if best else ""
                out.append((mw @ Vector((-v.co.x, v.co.y, v.co.z)), fb if fb in bone_names else best))
    return out


def _ap_guard_manual_buckets(arm, pts, alias, seglist, min_pts=4):
    """選択範囲の点を、体の部位ボーンごとに振り分ける。{部位ボーン名: [座標]}。

    ・ウェイトのいちばん大きいボーンから親をたどり、最初に出てきた体の部位へ入れる
      （ガードはそのボーンに付いて動くので、近さよりウェイトのほうが正しい）
    ・ウェイトの無い点（範囲を示すためだけに置いたメッシュなど）は、いちばん近い部位へ
    ・点が少なすぎてカプセルにできない部位は、いちばん近い別の部位へまとめる"""
    rev = {}
    for nm, names in alias.items():
        for b in names:
            rev.setdefault(b, nm)
    for nm in alias:
        rev[nm] = nm
    cache = {}

    def part_of(bn):
        if bn in cache:
            return cache[bn]
        cur, hit, n = arm.pose.bones.get(bn), None, 0
        while cur is not None and n < 32:
            if cur.name in rev:
                hit = rev[cur.name]
                break
            cur = cur.parent
            n += 1
        cache[bn] = hit
        return hit

    buckets = {}
    for co, bn in pts:
        nm = part_of(bn) if bn else None
        if nm is None:
            nm = _ap_nearest_seg(co, seglist) if seglist else None
        if nm:
            buckets.setdefault(nm, []).append(co)
    big = {nm for nm, vs in buckets.items() if len(vs) >= min_pts}
    if not big and buckets:
        big = {max(buckets, key=lambda k: len(buckets[k]))}
    segs = [(nm, a, b) for nm, a, b in seglist if nm in big]
    for nm in [k for k in buckets if k not in big]:
        for co in buckets.pop(nm):
            to = _ap_nearest_seg(co, segs) if segs else None
            if to:
                buckets[to].append(co)
    return buckets


class MMDPBE_OT_ap_guards(Operator):
    bl_idname = "mmd_pbe.ap_guards"
    bl_label = "布受け（ガード）剛体を作る"
    bl_description = ("一覧で選んでいるグループの布がかぶっている範囲に、そのグループ専用の受け剛体を作る"
                      "（グループを選んでいなければ、選んでいるプリセットで作った布すべて）。"
                      "作り直すと、そのグループ用に自動で作ったガードだけを入れ替える。"
                      "選択範囲から足したガードは残す")
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})
    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})
    from_selection: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})
    huge: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})
    skin: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})
    cover: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})
    wall: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        if properties.wall:
            return ("布のある向きごとに、その布にだけ当たる大きなガードを置く（VRMSkirtTool の「貫通しないクソデカコライダー」と同じ考え方）。"
                    "ガードは、布の側の面が肌の表面に接するように、反対側へはみ出して置く。"
                    "面がほぼ平らになるので、布が左右へ逃げてすき間から抜けることが減る。"
                    "ほかの部位の布を押さないよう、この部位の布に専用の衝突グループ番号を持たせる。"
                    "そのグループ用に自動で作ったガードと入れ替える")
        if properties.cover:
            return ("布の当たる所を、ボーンに沿った短い区間ごとのガードで覆う。"
                    "ガードは肌をぜんぶ包む太さで作り、布の剛体に当たる側だけを下げて、重ならないぎりぎりで止める。"
                    "肌が布に届くより先にガードと布の剛体が当たるので、メッシュも剛体も最初から重ならない。"
                    "布は体の基礎剛体にもそのまま当たる。そのグループ用に自動で作ったガードと入れ替える")
        if properties.skin:
            return ("布の近くの肌を、小さな球のガードで覆う。球は肌に届く大きさで、布の剛体の手前で止まる。"
                    "体の基礎剛体だけでは、布を避けて細くした所で肌がはみ出し、剛体が当たる前に肌が布を突き抜ける。"
                    "「布は体に当てずガードだけに当てる」がオンなら、布は体の基礎剛体と当たらなくなる。"
                    "そのグループ用に自動で作ったガードと入れ替える（選択範囲から足したガードは残す）")
        if properties.huge:
            return ("布のすぐ内側まで広げた、大きなガードを作る（VRChat の「クソデカコライダー」と同じ考え方）。"
                    "体の太さではなく布までの空きで大きさを決めるので、スカートが大きくなめらかな壁に乗り、"
                    "足の剛体のすき間へ入り込みにくい。布とは「布との隙間」だけ空ける。"
                    "左右の部位（足など）のガードが体の中心を越える量は、「大きなガードが中心を越える割合」で決める。"
                    "そのグループ用に自動で作ったガードと入れ替える（選択範囲から足したガードは残す）")
        if properties.from_selection:
            return ("選んでいる範囲を覆う布ガードを足す。"
                    "メッシュの編集モードなら選択中の頂点・辺・面、"
                    "オブジェクトモードなら選択中のメッシュオブジェクト全体が範囲になる。"
                    "自動で作ったガードで覆えていない所を埋めるのに使う。"
                    "すでにあるガードは消さずに足す")
        return cls.bl_description

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        _ap_up_sync_groups(s)
        manual = bool(self.from_selection)
        skin = bool(self.skin) and not manual
        wall = bool(self.wall) and not manual and not skin
        cover = (bool(self.cover) or wall) and not manual and not skin
        huge = bool(self.huge) and not manual and not skin and not cover
        unit, key, cloth = _ap_guard_target(s, root, self.unit, self.group)
        if key in ("BODY", "GUARD"):
            self.report({"ERROR"}, "布のグループかプリセットを選んでください")
            return {"CANCELLED"}
        label = unit or _ap_group_label(key)
        model_mod, _rb, _mo = _import_mmd_tools_api()
        arm = model_mod.FnModel.find_armature_object(root) if model_mod is not None else None
        if arm is None:
            arm = _pmxe_armature(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        if not cloth:
            self.report({"ERROR"}, "「%s」の剛体がありません（先に布を作ってください）" % label)
            return {"CANCELLED"}
        meshes = _model_meshes(root)
        if not meshes and not manual:
            self.report({"ERROR"}, "メッシュが見つかりません")
            return {"CANCELLED"}
        sel_kind, sel_objs = _ap_guard_selection(context) if manual else ("", [])
        if manual and not sel_kind:
            self.report({"ERROR"}, "範囲にするメッシュを選んでください"
                                   "（編集モードで頂点・辺・面、またはオブジェクトモードでメッシュ）")
            return {"CANCELLED"}
        prev = _ap_leave_edit(context)
        _ap_template_reset()

        # 体の部位ボーンごとに、そのボーンのウェイト頂点を包むガードを作る。
        # 高さで輪切りにすると両脚をまたぐ1本になってしまい、脚が動いても
        # ついてこない。ボーン単位なら、その部位に追従する。
        specs = _ap_resolve_body_bones(arm)
        alias = {}
        wanted = set()
        for nm, _sh, _sc, _ls, _ax in specs:
            if arm.pose.bones.get(nm) is None:
                continue
            a2 = _ap_weight_aliases(arm, nm)
            alias[nm] = a2
            wanted |= a2

        # 部位ボーンの区間一覧（いちばん近い部位へ頂点を振り分けるのに使う）
        seglist = []
        for nm in alias:
            pb2 = arm.pose.bones.get(nm)
            if pb2 is not None:
                seglist.append((nm, arm.matrix_world @ pb2.head,
                                _ap_bone_tail(arm, pb2)))
        segmap = {nm: (a, b) for nm, a, b in seglist}

        # 布剛体の中心と厚み（ガードを布の内側へ収めるのに使う）
        cinfo = []
        for o in cloth:
            mr = o.mmd_rigid
            thick = mr.size[1] if mr.shape == "BOX" else mr.size[0]
            cinfo.append((o.matrix_world.translation, thick))
        hz = [(arm.matrix_world @ pb2.head).z for pb2 in arm.pose.bones]
        height = (max(hz) - min(hz)) if hz else 20.0
        gap = height * s.ap_guard_gap

        buckets = {}
        n_sel = 0
        if skin or cover:
            min_pts = 1
        elif manual:
            # 選んだ範囲の点を、部位ボーンごとに振り分ける
            pts = _ap_guard_selection_points(context, arm, sel_kind, sel_objs)
            n_sel = len(pts)
            if n_sel < 4:
                self.report({"ERROR"}, "選択が少なすぎます（頂点4つ以上、面なら1枚以上を選んでください）"
                            if sel_kind == "EDIT" else "選んだメッシュに頂点がありません")
                _ap_restore_mode(context, prev)
                return {"CANCELLED"}
            buckets = _ap_guard_manual_buckets(arm, pts, alias, seglist)
            min_pts = 4
        else:
            buckets = self._auto_buckets(context, s, root, arm, meshes, cloth, alias, wanted,
                                         seglist, segmap, cinfo)
            min_pts = 8
        targets = [(nm, vs) for nm, vs in buckets.items() if len(vs) >= min_pts and nm in segmap]
        targets.sort(key=lambda t: t[0])
        skin_spheres = []
        cover_bands = []
        cover_shared = []
        wall_group = None
        if cover:
            dyn_bones = {o.mmd_rigid.bone for o in _iter_descendants(root)
                         if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"}
            # 1 ボーンのガードは、決めた数まで（ユーザー指示 2026-11-16: 5 個まで）。
            # ガードは同じ番号の布ぜんぶと当たるので、同じ番号のほかの部位（前垂れと後ろ裾など）の布も合わせて置き場所を決め、
            # その部位のために自動で作ってあったガードは、同じボーンの分だけ入れ替える（部位ごとに 5 個ずつ持つと、1 ボーンに 10 個になる）。
            # 番号の違う布のガードと、選択範囲から足したガードは残し、そのぶん枠を減らす
            cap = int(getattr(s, "ap_guard_cover_max", 0))
            plan_cloth = cloth
            cap_arg = 0
            if wall:
                # 片側の壁: この部位の布にだけ当てるので、布に専用の番号を持たせる。枠は、ほかのガードの残り
                wall_group = _ap_unit_own_group(root, cloth)
                context.view_layer.update()
                if cap > 0:
                    _mine_g = set(_ap_guards_of(root, unit, key))
                    kept = {}
                    for o in _iter_descendants(root):
                        if _mmd_type(o) == "RIGID_BODY" and _ap_tag_of(o) == "GUARD" \
                                and not (o in _mine_g and not _ap_guard_is_manual(o)):
                            kept[o.mmd_rigid.bone] = kept.get(o.mmd_rigid.bone, 0) + 1
                    cap_arg = {nm: max(0, cap - kept.get(nm, 0)) for nm in alias}
            elif cap > 0:
                _nums0 = {int(o.mmd_rigid.collision_group_number) for o in cloth}
                plan_cloth = [o for o in _iter_descendants(root)
                              if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"
                              and int(o.mmd_rigid.collision_group_number) in _nums0] or cloth
                _mine_g = set(_ap_guards_of(root, unit, key))
                _nums1 = sorted(n + 1 for n in _nums0)
                _mask0 = list(_ap_guard_initial(s, _nums1)[1])
                kept = {}
                for o in _iter_descendants(root):
                    if _mmd_type(o) != "RIGID_BODY" or _ap_tag_of(o) != "GUARD":
                        continue
                    if o in _mine_g and not _ap_guard_is_manual(o):
                        continue        # このあと作り直す
                    if (not _ap_guard_is_manual(o)) and list(o.mmd_rigid.collision_group_mask) == _mask0:
                        cover_shared.append(o)      # 同じ布に当たる、ほかの部位のガード（同じボーンに作るなら入れ替える）
                        continue
                    kept[o.mmd_rigid.bone] = kept.get(o.mmd_rigid.bone, 0) + 1
                cap_arg = {nm: max(0, cap - kept.get(nm, 0)) for nm in alias}
            if wall:
                cover_bands = _ap_guard_wall_bands(
                    arm, meshes, alias, dyn_bones, cloth, reach=height * s.ap_guard_skin_reach,
                    radius_scale=float(s.ap_guard_wall_scale), r_cap=height * 0.25, max_per_bone=cap_arg,
                    span_deg=float(s.ap_guard_wall_span))
            else:
                # 「体と同じ並べ方」: ボーンに沿って輪切りに並べる（周りの向きでは分けない）。
                # 太さの倍率は、肌より少し大きめにして、布が肌に届く前にガードへ当たるようにする
                _rows = bool(getattr(s, "ap_guard_cover_rows", False))
                _AP_COVER_CAP_POLICY[0] = "N" if _rows else "K"
                cover_bands = _ap_guard_cover_bands(
                    arm, meshes, alias, dyn_bones, plan_cloth, reach=height * s.ap_guard_skin_reach,
                    band_len=height * s.ap_guard_cover_len, scale=float(getattr(s, "ap_guard_cover_scale", 1.0)),
                    sectors=1 if _rows else int(s.ap_guard_cover_sectors),
                    max_per_bone=cap_arg, far=height * float(getattr(s, "ap_guard_cover_far", 0.0)),
                    # 体の基礎剛体から離れた小物（物理の無い飾り・リボン・三つ編み）は包まない
                    body_rigids=[o for o in _iter_descendants(root)
                                 if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type == "0"
                                 and _ap_tag_of(o) in ("BODY", "")],
                    body_tol=height * float(getattr(s, "ap_guard_cover_body_tol", 0.0)))
            _cb = {x[0] for x in cover_bands}
            cover_shared = [o for o in cover_shared if o.mmd_rigid.bone in _cb]
            targets = []
        if skin:
            # 物理ボーン（動く剛体の付いたボーン）のウェイトが付いた頂点は使わない
            dyn_bones = {o.mmd_rigid.bone for o in _iter_descendants(root)
                         if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"}
            skin_spheres = _ap_guard_skin_spheres(
                arm, meshes, alias, dyn_bones, cloth, reach=height * s.ap_guard_skin_reach,
                spacing=height * s.ap_guard_skin_spacing, margin=max(s.ap_margin, gap),
                r_max=height * 0.03)
            targets = []
        if not targets and not skin_spheres and not cover_bands:
            self.report({"ERROR"}, "選んだ範囲を体の部位へ振り分けられませんでした" if manual
                        else "布の範囲に体のウェイト頂点が見つかりません")
            _ap_restore_mode(context, prev)
            return {"CANCELLED"}

        # 作り直し（そのグループ用に自動で作ったガードだけ消す。選択範囲から足したものは残す）
        removed = 0
        if not manual:
            for o in _ap_guards_of(root, unit, key):
                if _ap_guard_is_manual(o):
                    continue
                try:
                    bpy.data.objects.remove(o, do_unlink=True)
                    removed += 1
                except Exception:
                    pass
        shared_removed = 0
        for o in cover_shared:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                shared_removed += 1
            except Exception:
                pass
        # 以前の版では、根元のジョイントがガードへぶら下がっていることがある。
        # 消したぶんは空になるので、体の基礎剛体などへつなぎ直す（残っているガード宛ても繋ぎ替える）。
        _ap_heal_joints(root, arm)

        coll = _ap_phys_collection(root, "GUARD")
        sphere = (s.ap_guard_shape == "SPHERE") and not manual
        # 受け持つ布のグループ番号（「自分のグループのみ」のとき、その番号とだけ当てる）
        own_nums = sorted({int(o.mmd_rigid.collision_group_number) + 1 for o in cloth})
        g_num, g_mask = _ap_guard_initial(s, own_nums)
        made = []
        inside_stuck = 0
        cloth_pts = None
        arm_inv = arm.matrix_world.inverted()
        if huge:
            # 布剛体の頂点と中心（大きなガードは、ここまでの空きで大きさを決める）
            import numpy as np
            _cp = []
            for co in cloth:
                _cp.append(tuple(co.matrix_world.translation))
                _cp.extend(tuple(v) for v in _world_verts(co, co.matrix_world))
            cloth_pts = np.array(_cp, dtype=np.float64)
        for nm, vs in targets:
            pb = arm.pose.bones[nm]
            head = arm.matrix_world @ pb.head
            end = _ap_bone_tail(arm, pb)
            if huge:
                n2 = (end - head)
                if n2.length < 1e-6:
                    continue
                n2 = n2.normalized()
                ts = [(v - head).dot(n2) for v in vs]
                blen = (end - head).length
                t_lo = max(min(ts), -0.15 * blen)
                t_hi = min(max(ts), 1.15 * blen)
                if t_hi - t_lo < 1e-4:
                    continue
                # 左右の部位（足など）は、体の中心面を越えない
                side_fn = None
                hx = (arm_inv @ head).x
                is_side = (("左" in nm) or ("右" in nm)
                           or nm.endswith(("_L", "_R", ".L", ".R", "_l", "_r", ".l", ".r")))
                if is_side and abs(hx) > 1e-4:
                    sg = 1.0 if hx > 0.0 else -1.0
                    side_fn = (lambda p, _sg=sg: _sg * (arm_inv @ Vector(p)).x)
                bands = _ap_guard_huge_bands(head, end, t_lo, t_hi, cloth_pts, gap, int(s.ap_guard_rows),
                                             side_fn=side_fn, r_cap=height * 0.25,
                                             cross=float(s.ap_guard_huge_cross))
            elif manual:
                # 選んだ範囲は、面に沿う数本に分けて覆う（1本だと太くなり、布を避けるために全体が細くなる）
                # 分け方は布の内側へ収めたときの覆い方で決めるが、形は選んだ点を包んだまま（沈めない）。
                # 布の側の面だけを、作ったあとで下げる（4.177.0）
                bands, st, _cov = _ap_guard_patch_bands(
                    vs, head, end, cinfo, gap, s.ap_guard_floor, s.ap_guard_scale, fit_final=False)
            elif sphere:
                # 球：ウェイト頂点を包む最小の球
                c = sum(vs, Vector((0.0, 0.0, 0.0))) / len(vs)
                r = max(1e-3, max((v - c).length for v in vs) * s.ap_guard_scale)
                bands = [(c, r, 0.0)]
            else:
                rows = int(s.ap_guard_rows)
                if rows <= 0:
                    # 面に沿わせるため、段の長さが「その部位の太さ」程度に
                    # なる段数を選ぶ。太さは外れ値に引っぱられないよう
                    # 0.8 分位で見る（最大だと段数が1になってしまう）。
                    n2 = (end - head).normalized()
                    ds = sorted(((v - head) - n2 * ((v - head).dot(n2))).length
                                for v in vs)
                    ts = [(v - head).dot(n2) for v in vs]
                    spanv = max(1e-3, max(ts) - min(ts))
                    rough = max(1e-3, _ap_percentile(ds, 0.8))
                    rows = max(1, min(8, int(spanv / rough + 0.5)))
                bands = _ap_enclose_capsule_bands(
                    vs, head, end, rows, s.ap_guard_scale,
                    split_min=s.ap_guard_split)
            if not bands:
                continue
            if not manual and not huge:
                # 布剛体の内側面より内側へ収める（半径の上限／足りなければ軸へ沈める）
                bands, st = _ap_guard_fit_inside(
                    bands, (Vector((0.0, 0.0, 1.0)) if sphere else (end - head)),
                    head, cinfo, gap, s.ap_guard_floor, sphere=sphere)
                inside_stuck += st
            basis = (Matrix.Identity(3) if sphere
                     else _ap_frame_from_dir(end - head))
            for i, (c, r, h) in enumerate(bands):
                size = (r, 0.0, 0.0) if sphere else (r, h, 0.0)
                o = _ap_create_rigid(
                    context, root,
                    "%sガード%s_%s%s" % (label, "追加" if manual else "大" if huge else "", nm,
                                          str(i + 1) if len(bands) > 1 else ""),
                    "SPHERE" if sphere else "CAPSULE",
                    c, basis, size, rb_type="0", bone=nm,
                    group=g_num, mask=g_mask,
                    mass=_AP_STATIC_MASS, friction=0.5, restitution=0.0,
                    lin_damp=0.5, ang_damp=0.5)
                if o is None:
                    continue
                _ap_tag(o, "GUARD", level=i, chain=0)
                o[_AP_GUARD_KEY] = key
                if unit:
                    o[_AP_GUARD_UNIT_KEY] = unit
                if manual:
                    o[_AP_GUARD_MANUAL_KEY] = 1
                if huge:
                    o[_AP_GUARD_HUGE_KEY] = 1
                _ap_link_phys_collection(o, coll)
                made.append(o)

        if manual and made:
            # 選択範囲から足したガード: 布の剛体に当たる側だけを下げる（細くして反対側へ寄せる。布から遠い側の面はそのまま）。
            # 「布の当たる所を覆う」と同じやり方。一律に細くすると、布から遠い側の肌まで出る
            context.view_layer.update()
            import numpy as _npm
            _numsm = {int(o.mmd_rigid.collision_group_number) for o in cloth}
            _clm = [o for o in _iter_descendants(root)
                    if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"
                    and int(o.mmd_rigid.collision_group_number) in _numsm] or cloth
            if getattr(s, "ap_guard_cover_trim", False):
                # 「布の剛体の内側を削る」がオンなら、先に布の剛体の内側の面を、ガードの外まで下げる（外側の面は動かさない）
                _ap_trim_inner(_clm, made, max(s.ap_margin, height * s.ap_guard_cover_gap), keep=s.ap_guard_cover_keep,
                               inner_min=height * 0.001)
                context.view_layer.update()
            _cpm = _npm.concatenate([_ap_rigid_surface_points(co, 8) for co in _clm])
            _ap_body_avoid_phys(made, _cpm, max(s.ap_margin, height * s.ap_guard_cover_gap), keep=s.ap_guard_floor)
            context.view_layer.update()

        if cover_bands:
            cnt = {}
            for nm, c, bas, r, h in cover_bands:
                cnt[nm] = cnt.get(nm, 0) + 1
                o = _ap_create_rigid(
                    context, root, "%sガード_%s%d" % (label, nm, cnt[nm]), "CAPSULE",
                    c, bas, (r, h, 0.0), rb_type="0", bone=nm,
                    group=g_num, mask=g_mask,
                    mass=_AP_STATIC_MASS, friction=s.ap_guard_cover_friction, restitution=0.0,
                    lin_damp=0.5, ang_damp=0.5)
                if o is None:
                    continue
                _ap_tag(o, "GUARD", level=cnt[nm] - 1, chain=0)
                o[_AP_GUARD_KEY] = key
                if unit:
                    o[_AP_GUARD_UNIT_KEY] = unit
                _ap_link_phys_collection(o, coll)
                made.append(o)
            # 布の剛体に当たる側だけを下げる（細くして反対側へ寄せる。布から遠い側の面はそのまま）。
            # 布の剛体は動かさない
            context.view_layer.update()
            import numpy as _np
            # ガードが当たる相手は、この部位の布だけでなく、同じ番号のほかの布（前垂れと後ろ裾など）も含む
            _nums = set(own_nums)
            cloth = [o for o in _iter_descendants(root)
                     if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"
                     and (int(o.mmd_rigid.collision_group_number) + 1) in _nums] or cloth
            # 先に、布の剛体の内側の面を、肌ぴったりのガードの外まで下げる（外側の面は動かさない）。
            # ガードを布に合わせて下げると、肌がガードの外に出て、剛体が当たる前に肌が布を突き抜ける
            cover_trim = None
            if getattr(s, "ap_guard_cover_trim", True):
                cover_trim = _ap_trim_inner(cloth, made, max(s.ap_margin, height * s.ap_guard_cover_gap), keep=s.ap_guard_cover_keep,
                                            inner_min=height * 0.001)
                context.view_layer.update()
            _cp = _np.concatenate([_ap_rigid_surface_points(co, 8) for co in cloth])
            cover_avoid = _ap_body_avoid_phys(made, _cp, max(s.ap_margin, height * s.ap_guard_cover_gap), keep=s.ap_guard_floor)
            context.view_layer.update()
        if skin_spheres:
            for i, (nm, c, r) in enumerate(skin_spheres):
                o = _ap_create_rigid(
                    context, root, "%s肌ガード_%s%d" % (label, nm, i + 1), "SPHERE",
                    c, Matrix.Identity(3), (r, 0.0, 0.0), rb_type="0", bone=nm,
                    group=g_num, mask=g_mask,
                    mass=_AP_STATIC_MASS, friction=0.5, restitution=0.0,
                    lin_damp=0.5, ang_damp=0.5)
                if o is None:
                    continue
                _ap_tag(o, "GUARD", level=i, chain=0)
                o[_AP_GUARD_KEY] = key
                if unit:
                    o[_AP_GUARD_UNIT_KEY] = unit
                _ap_link_phys_collection(o, coll)
                made.append(o)
            if getattr(s, "ap_guard_only", False):
                # 布は体の基礎剛体に当てず、このガードだけに当てる（基礎剛体は布を避けて細くしてあり、肌を覆えていないため）
                bnums = {int(o.mmd_rigid.collision_group_number) for o in _iter_descendants(root)
                         if _mmd_type(o) == "RIGID_BODY" and _ap_tag_of(o) == "BODY"}
                for co in cloth:
                    for gn in bnums:
                        co.mmd_rigid.collision_group_mask[gn] = True

        # 布剛体と重なっている受けは、重ならなくなるまで縮める。
        # 受けと布が静止状態で重なっていると、再生した瞬間に押し出しが起きて震える。
        # 半径を削り、それで足りなければ胴も短くする。下限は ap_guard_floor。
        stuck = 0
        stuck_objs = []
        try:
            context.view_layer.update()     # 作った受けの matrix_world を確定
        except Exception:
            pass
        # まず、当たっている側だけを引っ込める（細らせた分だけ位置をずらす）。
        # 太さを一律に削るより、布と反対側の面を残せる。動かすのは作ったガードだけで、布剛体は触らない。
        orig = {o.name: [float(v) for v in o.mmd_rigid.size] for o in made}
        try:
            _ap_resolve_penetration(
                context, list(made) + list(cloth), margin=s.ap_margin, max_pass=12,
                allow_move=False, allow_shrink=True, min_size=s.ap_pen_min_size,
                collide_only=False, skip_root_vs_static=False, keep_ratio=1.0,
                jointed=None, body_share=1.0, keep_length=True,
                body_keep_ratio=s.ap_guard_floor, focus=set(made), body_move=True,
                frozen=set(cloth))
            context.view_layer.update()
        except Exception:
            pass
        cloth_v = [(c, _world_verts(c, c.matrix_world)) for c in cloth]
        for o in made:
            mr = o.mmd_rigid
            shp = mr.shape
            r0, h0 = orig[o.name][0], mr.size[1]     # 下限は、作ったときの大きさから数える
            r, h = mr.size[0], h0
            resolved = False
            for _it in range(24):
                ov = _world_verts(o, o.matrix_world)
                hit = [c for c, cv in cloth_v if _gjk_intersect(ov, cv)]
                if not hit:
                    resolved = True
                    break
                if r > r0 * s.ap_guard_floor:
                    r = max(r0 * s.ap_guard_floor, r * 0.93)
                elif shp == "CAPSULE" and h > 0.0:
                    h = max(0.0, h - r0 * 0.15)
                else:
                    break
                # セッター（毎回シーン再評価）を通さず頂点だけ書き換える
                if not _ap_write_rigid_mesh(o, shp, (r, h, 0.0)):
                    mr.size = (r, h, mr.size[2])
            if not resolved:
                stuck += 1
                stuck_objs.append(o)
        # 下限まで縮めても布剛体と重なるガードは、作らない。
        # 静止状態で布と重なったガードは、再生した瞬間から布を押し出し続けて震える（重なり検出でも赤く出る）。
        # 肩に掛かった上着の板が腕を横切っている所などで起きる。そこは体の基礎剛体に任せる。
        for o in stuck_objs:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
            except Exception:
                pass
        made = [o for o in made if o not in set(stuck_objs)]
        # 体から浮いたガードは作らない（「布の当たる所を覆う」）。布を避けて細くなったあと、中心が、その部位の体の基礎剛体の面から
        # 自分の半径より外にあるものは、体に届いていない（体のすぐ後ろのリボンの結び目を包んだ、細いガードなど）。
        # ユーザー指摘 2026-11-19「意味不明な位置に剛体を置かない。イメージは参考のモデル」
        floating = 0
        if cover and not wall and float(getattr(s, "ap_guard_cover_body_tol", 0.0)) > 0.0:
            import numpy as _np2
            from .autophys import _ap_rigid_sdf_fn as _sdf_fn
            _rev = {}
            for _nm, _al in alias.items():
                for _a in _al:
                    _rev.setdefault(_a, _nm)
            _bb = {}
            for o in _iter_descendants(root):
                if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type == "0" and _ap_tag_of(o) in ("BODY", ""):
                    _bb.setdefault(_rev.get(o.mmd_rigid.bone, o.mmd_rigid.bone), []).append(o)
            try:
                context.view_layer.update()
            except Exception:
                pass
            _fl = []
            for o in made:
                _bo = _bb.get(_rev.get(o.mmd_rigid.bone, o.mmd_rigid.bone))
                if not _bo:
                    continue
                _c = _np2.array([list(o.matrix_world.translation)], dtype="f8")
                if float(_sdf_fn(_bo)(_c)[0]) > float(o.mmd_rigid.size[0]):
                    _fl.append(o)
            for o in _fl:
                try:
                    bpy.data.objects.remove(o, do_unlink=True)
                    floating += 1
                except Exception:
                    pass
            made = [o for o in made if o not in set(_fl)]
        try:
            context.view_layer.update()     # bound_box を確定（mmd_rigid.size の読み取り用）
        except Exception:
            pass
        for o in made:
            _ap_size_remember(o, orig[o.name])
        if made:
            _ap_sort_after(context, root)          # 表示枠の順 → ボーンの順 に並べ直す
        _ap_restore_mode(context, prev)
        if not made:
            if stuck:
                _post_apply_refresh(context)
                self.report({"ERROR"}, "どのガードも布剛体と重なってしまい、置けませんでした（%d 個）。"
                                       "範囲を布から離すか、「布を避けて縮める下限」を下げてください" % stuck)
            else:
                self.report({"ERROR"}, "ガードを作れませんでした（範囲が小さすぎるか、mmd_tools の剛体生成APIが使えません）")
            return {"CANCELLED"}
        _post_apply_refresh(context)
        extra_msg = ""
        if inside_stuck:
            extra_msg += " / 布の内側へ沈めきれず: %d 個" % inside_stuck
        if stuck:
            extra_msg += " / 布剛体と重なるので作らなかった: %d 個" % stuck
        if manual:
            # 選んだ頂点のうち、できあがったガードの中に入っている割合（布を避けて細くしたあとの形で数える）
            pts_all = [v for _nm, vs in targets for v in vs]
            try:
                context.view_layer.update()
            except Exception:
                pass
            n_in = _ap_count_in_round_rigids(pts_all, made)
            pct = round(100.0 * n_in / max(1, len(pts_all)))
            note = ("" if pct >= 95 else
                    "。覆えていない所は、布剛体と重ならないよう細くした部分か、点が少なくて形にできなかった部分です")
            self.report({"INFO"}, "「%s」用に、選んだ範囲（頂点 %d 個）へガード剛体 %d 個（部位 %d か所）を足しました。"
                                  "覆えたのは選んだ頂点の %d%%%s%s"
                        % (label, n_sel, len(made), len(targets), pct, note, extra_msg))
        else:
            self.report({"INFO"}, "「%s」用の%sガード剛体 %d 個（部位 %d か所）を作成しました%s%s"
                        % (label, "大きな" if huge else "", len(made), len({o.mmd_rigid.bone for o in made}), extra_msg,
                           ("（既存 %d 個を作り直し）" % removed if removed else "")
                           + ("（同じボーンにあった、ほかの部位のガード %d 個も入れ替え。1 ボーン %d 個まで）"
                              % (shared_removed, int(s.ap_guard_cover_max)) if shared_removed else "")
                           + ("（この部位の布を、専用の衝突グループ %d に移しました）" % (wall_group + 1)
                              if wall_group is not None and wall_group >= 0 else "")
                           + ("（空いている衝突グループが無く、ほかの部位の布と番号を分けられませんでした）"
                              if wall_group == -1 else "")))
        return {"FINISHED"}

    def _auto_buckets(self, context, s, root, arm, meshes, cloth, alias, wanted,
                      seglist, segmap, cinfo):
        """布がかぶっている範囲の体の頂点を、部位ボーンごとに集める（自動で作るとき）。"""
        # 布がかぶっている範囲（剛体の中心の箱を少し広げたもの）
        pts = [o.matrix_world.translation for o in cloth]
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts),
                     min(p.z for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts),
                     max(p.z for p in pts)))
        pad = max(0.05, (hi - lo).length * 0.08)
        lo -= Vector((pad, pad, pad))
        hi += Vector((pad, pad, pad))

        def in_box(v):
            return (lo.x <= v.x <= hi.x and lo.y <= v.y <= hi.y
                    and lo.z <= v.z <= hi.z)

        wmap = _ap_collect_weighted(context, meshes, wanted, s.ap_min_weight)
        buckets = {}
        if s.ap_guard_cover_all:
            # 範囲内の「布でないメッシュ」を全部、いちばん近い部位へ割り当てる。
            # ウェイトの付いた部位ボーンだけを見ると、帯・袖・腰アクセのように
            # 別のボーンにぶら下がった衣装が受けから抜け落ちる。
            phys_bones = set()
            for o in _ap_tagged(root):
                if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0":
                    phys_bones.add(o.mmd_rigid.bone)
            bone_names = set(arm.pose.bones.keys())
            deps = context.evaluated_depsgraph_get()
            for mo in meshes:
                gi = {vg.index: vg.name for vg in mo.vertex_groups
                      if vg.name in bone_names}
                if not gi:
                    continue
                try:
                    evo = mo.evaluated_get(deps)
                    me, mw = evo.data, evo.matrix_world
                except Exception:
                    me, mw = mo.data, mo.matrix_world
                for v in me.vertices:
                    co = mw @ v.co
                    if not in_box(co):
                        continue
                    cand = [(x.weight, gi[x.group]) for x in v.groups
                            if x.group in gi]
                    if not cand:
                        continue
                    if max(cand)[1] in phys_bones:
                        continue        # 物理が付いている布そのものは包まない
                    nb = _ap_nearest_seg(co, seglist) if seglist else None
                    if nb:
                        buckets.setdefault(nb, []).append(co)
            # その部位から遠すぎる頂点は外す。袖のように脚の横へ垂れている
            # 別の布まで巻き込むと、半径5〜6の役に立たない受けになる。
            own = {}
            for nm in alias:
                vs = [v for b2 in alias[nm] for v in wmap.get(b2, ())]
                pb2 = arm.pose.bones.get(nm)
                if not vs or pb2 is None:
                    continue
                h2 = arm.matrix_world @ pb2.head
                e2 = _ap_bone_tail(arm, pb2)
                ax = (e2 - h2)
                if ax.length < 1e-6:
                    continue
                n2 = ax.normalized()
                ds = sorted(((v - h2) - n2 * ((v - h2).dot(n2))).length for v in vs)
                own[nm] = _ap_percentile(ds, 0.95)
            for nm, vs in list(buckets.items()):
                r0 = own.get(nm)
                pb2 = arm.pose.bones.get(nm)
                if not r0 or pb2 is None:
                    continue
                h2 = arm.matrix_world @ pb2.head
                e2 = _ap_bone_tail(arm, pb2)
                n2 = (e2 - h2)
                if n2.length < 1e-6:
                    continue
                n2 = n2.normalized()
                lim = r0 * s.ap_guard_reach
                buckets[nm] = [v for v in vs
                               if ((v - h2) - n2 * ((v - h2).dot(n2))).length <= lim]
        else:
            for nm in alias:
                vs = [v for b2 in alias[nm] for v in wmap.get(b2, ())]
                near = [v for v in vs if in_box(v)]
                if near:
                    buckets[nm] = near
        # 布剛体の「層」より外側にある頂点は受けに入れない。
        # 帯や飾りが布の上に乗っていると、それを包んだ受けが布剛体を飲み込み、
        # 布剛体が静止状態で受けの中から始まって震える（プレビューのブルブル）。
        for nm, vs in list(buckets.items()):
            if nm not in segmap:
                continue
            a, b = segmap[nm]
            keep = []
            for v in vs:
                dv = _ap_seg_dist(v, a, b)
                # いちばん近い布剛体を探し、その内側面までの軸距離を上限にする
                best = None
                for cc, th in cinfo:
                    dd = (cc - v).length
                    if best is None or dd < best[0]:
                        best = (dd, cc, th)
                if best is not None:
                    dd, cc, th = best
                    if dd <= th * 1.2:
                        continue                    # 布の厚みの中
                    inner = _ap_seg_dist(cc, a, b) - th
                    if dv >= inner - 1e-4:
                        continue                    # 布の層と同じかそれより外
                keep.append(v)
            buckets[nm] = keep
        return buckets


class MMDPBE_OT_ap_static_mass(Operator):
    bl_idname = "mmd_pbe.ap_static_mass"
    bl_label = "基礎剛体とガードの質量を10にそろえる"
    bl_description = ("このアドオンで作った体の基礎剛体と布ガードの質量を、いま作るときと同じ 10 にそろえる。"
                      "作り直さずに、以前の版で作った剛体へ反映できる")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        total = changed = 0
        for o in _iter_descendants(root):
            if _mmd_type(o) != "RIGID_BODY" or _ap_tag_of(o) not in ("BODY", "GUARD"):
                continue
            rb = o.rigid_body
            if rb is None:
                continue
            total += 1
            if abs(rb.mass - _AP_STATIC_MASS) > 1e-6:
                rb.mass = _AP_STATIC_MASS
                changed += 1
        _post_apply_refresh(context)
        self.report({"INFO"}, "基礎剛体とガード %d 個のうち %d 個の質量を %g にしました"
                    % (total, changed, _AP_STATIC_MASS))
        return {"FINISHED"}


class MMDPBE_OT_ap_guards_delete(Operator):
    bl_idname = "mmd_pbe.ap_guards_delete"
    bl_label = "布ガードを消す"
    bl_description = ("一覧で選んでいるグループ用の布ガードをすべて消す（選択範囲から足したものも含む）。"
                      "グループを選んでいなければ、選んでいるプリセットの布ガードを消す")
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})
    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            return {"CANCELLED"}
        unit, key, _cloth = _ap_guard_target(s, root, self.unit, self.group)
        prev = _ap_leave_edit(context)
        n = 0
        for o in _ap_guards_of(root, unit, key):
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                n += 1
            except Exception:
                pass
        _purge_dead_physics(root)
        heal = _ap_heal_joints(root)
        _ap_restore_mode(context, prev)
        _post_apply_refresh(context)
        self.report({"INFO"}, "「%s」用の布ガード %d 個を消しました%s"
                    % (unit or _ap_group_label(key), n,
                       " / ジョイント %d 本をつなぎ直し" % heal["relinked"] if heal["relinked"] else ""))
        return {"FINISHED"}


class MMDPBE_OT_ap_heal_joints(Operator):
    bl_idname = "mmd_pbe.ap_heal_joints"
    bl_label = "不正ジョイントを直す"
    bl_description = ("このアドオンで作ったジョイントのうち、つなぎ先の剛体が消えて空になったものを直す。"
                      "縦ジョイントの親側は、親ボーンをさかのぼって最初に見つかった剛体へつなぎ直す。"
                      "子側の剛体が無いものと、片側が無い横・斜めジョイントは、相手を決められないので消す。"
                      "読み込んだモデルに元からあるジョイントには触らない")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        prev = _ap_leave_edit(context)
        tot = {"relinked": 0, "removed": 0, "left": 0}
        for root in [o for o in context.scene.objects if _mmd_type(o) == "ROOT"]:
            st = _ap_heal_joints(root, remove_orphans=True, force=True)
            for k in tot:
                tot[k] += st[k]
            pruned = _ap_balancers_prune(root)      # 持ち主を失った重力バランサーのおもり
            tot["removed"] += pruned
            if st["removed"] or pruned:
                _purge_dead_physics(root)
        _ap_restore_mode(context, prev)
        _post_apply_refresh(context)
        # 一覧を出していたら、検証をやり直して表示を合わせる
        if len(s.inv_items):
            try:
                bpy.ops.mmd_pbe.list_invalid_joints()
            except Exception:
                pass
        if not (tot["relinked"] or tot["removed"] or tot["left"]):
            self.report({"INFO"}, "直すジョイントはありませんでした（このアドオンで作ったものが対象です）")
            return {"FINISHED"}
        msg = "ジョイント %d 本をつなぎ直しました" % tot["relinked"]
        if tot["removed"]:
            msg += " / 相手の無い残骸 %d 本を消しました" % tot["removed"]
        if tot["left"]:
            msg += " / 親筋に剛体が無く直せなかった: %d 本（体の基礎剛体を作ってください）" % tot["left"]
        self.report({"WARNING"} if tot["left"] else {"INFO"}, msg)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 布ガード「布の裏に敷く」（4.253.0）
#   ユーザー指摘 2026-11-27「布と布が近いのに、布ガードを作っても背中が貫通したりと、判定がかなり甘い」。
#   モデル D のジャケットで、どの作り方（自動・大きく・肌の球・覆う・壁・選択範囲）でも、背中の真ん中の肌の 30〜40% が
#   どの剛体にも覆われていなかった。丸いカプセルを並べる作りでは、背骨のくぼみや胴の横が空く。
#   そこは布の剛体との間が 0.2 ほど空いていて、布は肌まで沈んでから止まる（メッシュは肌に突き抜けられる）。
#   そこで、布の剛体 1 個ごとに、同じ向きの薄い板を、その真下（布の内側の面と肌の間）へ敷く。
#     ・板の外の面は、布の剛体の内側の面から「すき間」だけ内側。内の面は、その下のいちばん深い肌より少し内側
#       （下の肌がぜんぶ板の中に入る）
#     ・幅と長さは布の剛体と同じ（隣の板と重なるので、継ぎ目が空かない）
#     ・ボーンは、いちばん近い体の基礎剛体のボーン（体と一緒に動く）
#     ・置いた位置で布の剛体と重なる板は、外の面を下げて離す。離せなければ作らない
# ---------------------------------------------------------------------
_AP_GUARD_PLATE_KEY = "mmd_pbe_guard_plate"
# 板の幅と長さ（布の剛体に対する割合）。布の剛体は隣と重ねてあるので、同じ大きさの板は、隣の段の傾いた剛体の下へはみ出し、
# 重ならないように板ぜんたいを下げることになって、肌が板の上に出た（モデル D の前の横、背中）。少し小さくして、端は隣の板に任せる
_AP_PLATE_FOOT = 0.85


def _ap_plate_surf_dist(p, o):
    """点 p から剛体 o の表面までの距離（中なら負）。箱は size[0..2] がローカルの X・Y・Z の半分の長さ。"""
    m = o.matrix_world
    q = m.inverted() @ p
    sz = o.mmd_rigid.size
    sh = o.mmd_rigid.shape
    if sh == "SPHERE":
        return q.length - sz[0]
    if sh == "CAPSULE":
        h = sz[1] / 2.0
        z = max(-h, min(h, q.z))
        return (q - Vector((0.0, 0.0, z))).length - sz[0]
    d = Vector((abs(q.x) - sz[0], abs(q.y) - sz[1], abs(q.z) - sz[2]))
    return Vector((max(d.x, 0.0), max(d.y, 0.0), max(d.z, 0.0))).length + min(max(d.x, d.y, d.z), 0.0)


def _ap_plate_skin_points(context, root, arm, cloth_bones):
    """布の下になりうる体の頂点（物理ボーンのウェイトが付いていない頂点）。
    戻り値は (ワールド座標のリスト, いちばん重いウェイトのボーン名のリスト)。"""
    phys = {o.mmd_rigid.bone for o in _iter_descendants(root)
            if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"} | set(cloth_bones)
    pts, bones = [], []
    deps = context.evaluated_depsgraph_get()
    have = set(arm.data.bones.keys())
    for mo in _model_meshes(root):
        vgn = {vg.index: vg.name for vg in mo.vertex_groups}
        ev = mo.evaluated_get(deps)
        me = ev.to_mesh()
        M = mo.matrix_world
        for v in me.vertices:
            if any(vgn.get(g.group) in phys and g.weight > 0.01 for g in v.groups):
                continue
            ws = [(g.weight, vgn.get(g.group)) for g in v.groups if vgn.get(g.group) in have]
            pts.append(M @ v.co)
            bones.append(max(ws)[1] if ws else "")
        ev.to_mesh_clear()
    return pts, bones


def _ap_guard_per_bone(context, root, arm, pts, bones, cloth, height, gap, make):
    """守る点を、いちばんウェイトの乗っているボーンごとに分け、ボーンの向きに 2〜3 つに輪切りにして、
    輪切り 1 つにカプセル 1 個を当てる。make(名前, 中心, 向きの行列, 大きさ, ボーン) が剛体を作って返す。

    ・胴（左右の無いボーン）は横向きのカプセル（水平の断面が、前後が平らで横が丸い形になり、胴に合う）。
      見本（モデル B・モデル F）の体の剛体も横向きの胴だった
    ・腕・脚など（左右のあるボーン）は、ボーンの向きのカプセル
    ・布の剛体と重なるなら、半径を小さくする（布の剛体は動かさない）。小さくした分は長さを伸ばして端を保つ
    戻り値は作った剛体のリスト。"""
    from .ops_ap_frames import _ap_side_rank
    by_bone = {}
    for p, b in zip(pts, bones):
        if b:
            by_bone.setdefault(b, []).append(p)
    cv = [_world_verts(cc, cc.matrix_world) for cc in cloth]

    def hits(o):
        ov = _world_verts(o, o.matrix_world)
        return any(_gjk_intersect(ov, v) for v in cv)

    made = []
    for bn, ps in sorted(by_bone.items()):
        pb = arm.pose.bones.get(bn)
        if pb is None or len(ps) < 6:
            continue
        mw = arm.matrix_world
        dvec = (mw @ pb.tail) - (mw @ pb.head)
        if dvec.length < 1e-6:
            continue
        dvec.normalize()
        lateral = _ap_side_rank(bn) == 0
        axis = Vector((1.0, 0.0, 0.0)) if lateral else dvec.copy()
        # 輪切り: ボーンの向きの長さで 2 つか 3 つ（身長の 8% より長ければ 3 つ）
        ss = [p.dot(dvec) for p in ps]
        lo, hi = min(ss), max(ss)
        k = 3 if (hi - lo) > height * 0.08 else 2
        # 点の数で等分する（長さで等分すると、点のほとんど無い輪切りができて、1 個しか作られなかった）
        order = [p for t, p in sorted(zip(ss, ps), key=lambda x: x[0])]
        n = len(order)
        for i in range(k):
            sl = order[n * i // k: n * (i + 1) // k]
            if len(sl) < 3:
                continue
            az = axis.normalized()
            ref = Vector((0.0, 0.0, 1.0)) if abs(az.z) < 0.9 else Vector((0.0, 1.0, 0.0))
            ax = ref.cross(az).normalized()
            ay = az.cross(ax).normalized()
            loc = [Vector((p.dot(ax), p.dot(ay), p.dot(az))) for p in sl]
            cl = Vector([(min(v[j] for v in loc) + max(v[j] for v in loc)) * 0.5 for j in range(3)])
            center = ax * cl.x + ay * cl.y + az * cl.z
            dp = [((v.x - cl.x) ** 2 + (v.y - cl.y) ** 2) ** 0.5 for v in loc]
            tt = [abs(v.z - cl.z) for v in loc]
            r = max(dp)
            hh = max(0.0, max(t - max(0.0, r * r - d * d) ** 0.5 for t, d in zip(tt, dp)))
            basis = Matrix((ax, ay, az)).transposed()
            # 形はカプセルか球だけ（ユーザー指示 2026-11-27「ガードの形はカプセルか球に」）。
            # まっすぐな部分が半径の 1/10 より短いなら球にする（1/4 にすると、球にした分だけ縮み、むき出しが 8 → 14 に増えた）
            shape = "SPHERE" if hh < r * 0.1 else "CAPSULE"
            if shape == "SPHERE":
                r = max(r, (r * r + hh * hh) ** 0.5)
                hh = 0.0
            o = make("%s_%d" % (bn, i + 1), center, basis, (r, 2.0 * hh, 0.0), bn, shape)
            if o is None:
                continue
            context.view_layer.update()

            def _set(rr, hh2):
                if shape == "SPHERE":
                    o.mmd_rigid.size = (max(rr, hh2), 0.0, 0.0)
                else:
                    o.mmd_rigid.size = (rr, 2.0 * hh2, 0.0)
                context.view_layer.update()

            if hits(o):
                # 半径を小さくする（端は保つ）。それでも重なるなら、長さも一緒に縮める
                ok = False
                for keep_end in (True, False):
                    def place(f):
                        rr = max(r * f, height * 0.002)
                        _set(rr, hh + (r - rr) if keep_end else hh * f)
                    place(0.15)
                    if hits(o):
                        continue
                    lo_f, hi_f = 0.15, 1.0
                    for _it in range(10):
                        mid = (lo_f + hi_f) * 0.5
                        place(mid)
                        if hits(o):
                            hi_f = mid
                        else:
                            lo_f = mid
                    place(lo_f)
                    ok = True
                    break
                if not ok:
                    # 縮めても離れない（襟の下など、布の剛体が守る点に食い込んでいる所）なら、
                    # 半分の太さで、ボーンの線（体の中）へ寄せる。体の中へ入っても、ガードは布とだけ当たるので害はない
                    h0w, t0w = mw @ pb.head, mw @ pb.tail
                    seg = t0w - h0w
                    u = max(0.0, min(1.0, (center - h0w).dot(seg) / max(seg.length_squared, 1e-12)))
                    goal = h0w + seg * u
                    c0 = o.location.copy()
                    _set(r * 0.5, hh * 0.5)

                    def move(f):
                        o.location = c0.lerp(goal, f)
                        context.view_layer.update()
                    move(1.0)
                    if not hits(o):
                        lo_m, hi_m = 0.0, 1.0
                        for _it in range(10):
                            mid = (lo_m + hi_m) * 0.5
                            move(mid)
                            if hits(o):
                                lo_m = mid
                            else:
                                hi_m = mid
                        move(hi_m)
                        ok = True
                if not ok:
                    try:
                        bpy.data.objects.remove(o, do_unlink=True)
                    except Exception:
                        pass
                    continue
            # 布とのすき間を空ける（半径を gap だけ小さく。半分より小さくはしない）
            rr = float(o.mmd_rigid.size[0])
            _set(max(rr - gap, rr * 0.5), float(o.mmd_rigid.size[1]) * 0.5)
            made.append(o)
    return made


class MMDPBE_OT_ap_guards_plate(Operator):
    bl_idname = "mmd_pbe.ap_guards_plate"
    bl_label = "選択範囲に足す"
    bl_description = ("選んだメッシュ（守りたいメッシュ）を、布の剛体の裏に敷く板のガードで覆う。"
                      "編集モードなら選んだ頂点、オブジェクトモードなら選んだメッシュ全体が守る範囲。"
                      "板は布のすぐ内側（布とのすき間だけ空ける）から、守るメッシュのいちばん深い所まで。"
                      "布の剛体は動かさない。布の剛体の中に入っている所は覆えないので、その数を知らせる。"
                      "前に足したガードは残す")
    bl_options = {"REGISTER", "UNDO"}

    unit: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})
    group: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})
    # ユーザー指示 2026-11-27「守るメッシュを選んでその面を基準にガードを作るのは選択に足すにしてください」。
    # 見本（モデル B のシャツ・ズボン、モデル F の体）の手作りのガードは、守るメッシュを 95〜100% 覆っていた（中か、身長の 1% 以内）
    from_selection: BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        _ap_template_reset()
        _ap_up_sync_groups(s)
        unit, key, cloth = _ap_guard_target(s, root, self.unit, self.group)
        if key in ("BODY", "GUARD"):
            self.report({"ERROR"}, "布のグループかプリセットを選んでください")
            return {"CANCELLED"}
        label = unit or _ap_group_label(key)
        arm = _autophys._model_armature(root)
        cloth = [o for o in cloth if o.mmd_rigid.type != "0"]
        if arm is None or not cloth:
            self.report({"ERROR"}, "「%s」の布の剛体がありません（先に布を作ってください）" % label)
            return {"CANCELLED"}
        sel_kind, sel_objs = ("", [])
        if self.from_selection:
            # モードを変える前に、選択を集める（編集モードを抜けると選択中のオブジェクトが変わることがある）
            sel_kind, sel_objs = _ap_guard_selection(context)
            if not sel_kind:
                self.report({"ERROR"}, "守りたいメッシュを選んでください（編集モードなら頂点・辺・面、オブジェクトモードならメッシュ）")
                return {"CANCELLED"}
        prev = _ap_leave_edit(context)
        try:
            context.scene.frame_set(context.scene.frame_start)
        except Exception:
            pass
        # そのグループ用に自動で作ったガードを入れ替える（選択範囲から足したものは残す）。
        # 選択範囲に足すときは、前のガードを消さない
        removed = 0
        for o in ([] if self.from_selection else _ap_guards_of(root, unit, key)):
            if _ap_guard_is_manual(o):
                continue
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                removed += 1
            except Exception:
                pass
        _ap_heal_joints(root, arm)
        context.view_layer.update()
        hz = [(arm.matrix_world @ pb.head).z for pb in arm.pose.bones]
        height = (max(hz) - min(hz)) if hz else 20.0
        gap = max(float(s.ap_margin), height * float(getattr(s, "ap_guard_cover_gap", 0.0)))
        reach = height * 0.05                     # 布の内側からこの深さまでの肌を見る
        t_min = height * 0.0015                   # 板の厚み（全体）の下限
        if self.from_selection:
            # 守る点 = 選んだメッシュの点。布そのもの（物理のボーンにいちばん乗っている点）は除く
            phys = {o.mmd_rigid.bone for o in _iter_descendants(root)
                    if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type != "0"}
            sel = [(p, b) for p, b in _ap_guard_selection_points(context, arm, sel_kind, sel_objs) if b not in phys]
            skin = [p for p, b in sel]
            skin_bone = [b for p, b in sel]
            if not skin:
                _ap_restore_mode(context, prev)
                self.report({"ERROR"}, "選んだ範囲に、守れる点がありません（布そのものの頂点だけが選ばれています）")
                return {"CANCELLED"}
        else:
            skin, skin_bone = _ap_plate_skin_points(context, root, arm, {o.mmd_rigid.bone for o in cloth})
        under_idx = set()           # どれかの布の剛体の下にある守る点（覆えたかを最後に数える）
        body = [o for o in _iter_descendants(root)
                if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type == "0" and o.mmd_rigid.bone
                and _ap_tag_of(o) in ("BODY", "")]
        own_nums = sorted({int(o.mmd_rigid.collision_group_number) + 1 for o in cloth})
        g_num, g_mask = _ap_guard_initial(s, own_nums)
        coll = _ap_phys_collection(root, "GUARD")
        made = []
        # 列ごとの箱（球・カプセルの板の向きと幅は、同じ列のいちばん近い段の箱に合わせる）
        col_boxes = {}
        for o in cloth:
            if o.mmd_rigid.shape == "BOX":
                col_boxes.setdefault(o.get(_AP_CHAIN_KEY), []).append(o)
        # 隣の布の剛体（ジョイントでつながっているもの。縦・横・斜め）。板は、隣の剛体までの半分より大きくして、
        # 隣の板と必ず重ねる（ユーザー指示 2026-11-27「隙間ができないように」）。前の合わせ目のように、
        # つながっていない所は広げない
        axis_x, axis_y = _autophys._ap_body_axis_xy(arm)
        cset = set(cloth)
        plate_of = {}           # 板の名前 → その上の布の剛体
        nbr = {}
        for j in _iter_descendants(root):
            if _mmd_type(j) != "JOINT" or j.rigid_body_constraint is None:
                continue
            a, b = j.rigid_body_constraint.object1, j.rigid_body_constraint.object2
            if a in cset and b in cset and a is not b:
                nbr.setdefault(a, set()).add(b)
                nbr.setdefault(b, set()).add(a)
        for co in cloth:
            sh = co.mmd_rigid.shape
            M = co.matrix_world
            c = M.translation.copy()
            R = M.to_3x3().normalized()
            near = min(body, key=lambda b: _ap_plate_surf_dist(c, b)) if body else None
            # 外向き: 体の縦軸から、布の剛体へ向かう水平の向き（ボーンロールをそろえるときと同じ軸）。
            # 体の基礎剛体の中心から測ると、肩や腕の剛体が布より外にあるときに逆を向いた。
            # 近くの肌の平均から測ると、肩では腕の肌が入って逆を向き、板が布の外にできて巨大になった
            # （モデル D の一段目。ユーザー指摘 2026-11-27「作り直したら布ガードの判定がおかしい」）
            outv = Vector((c.x - axis_x, c.y - (axis_y if axis_y is not None else c.y), 0.0))
            if axis_y is None or outv.length < 1e-6:
                loc = [p for p in skin if (p - c).length < reach + max(co.mmd_rigid.size)]
                outv = (c - sum(loc, Vector()) / len(loc)) if loc else Vector((c.x, c.y, 0.0))
            if outv.length < 1e-6:
                continue
            outv.normalize()
            lv = int(co.get(_AP_LEVEL_KEY) or 0)
            mates = col_boxes.get(co.get(_AP_CHAIN_KEY)) or []
            mate = min(mates, key=lambda b: abs(int(b.get(_AP_LEVEL_KEY) or 0) - lv)) if (sh != "BOX" and mates) else None
            if sh == "BOX":
                ax, ay, az = Vector(R.col[0]), Vector(R.col[1]), Vector(R.col[2])
                hw, ht, hl = (float(v) for v in co.mmd_rigid.size)
            elif mate is not None:
                # 球・カプセル（一段目など）: 同じ列のいちばん近い段の箱と同じ向き・同じ幅の板にする。
                # 球だけを手がかりに向きを決めると、段ごとにばらばらの向きの、いびつな板になった（ユーザー指摘 2026-11-27）
                Rm = mate.matrix_world.to_3x3().normalized()
                ax, ay, az = Vector(Rm.col[0]), Vector(Rm.col[1]), Vector(Rm.col[2])
                r = float(co.mmd_rigid.size[0])
                hw = float(mate.mmd_rigid.size[0])
                if sh == "CAPSULE":
                    hw = max(hw, float(co.mmd_rigid.size[1]) * 0.5 + r)
                ht, hl = r, r
            else:
                # 球・カプセル（一段目の横向きカプセルなど）: 外向きを厚みの向きにした板。
                # カプセルは長い向きを板の幅に、球は横（水平）を幅にする
                r = float(co.mmd_rigid.size[0])
                if sh == "CAPSULE":
                    ax = Vector(R.col[2])
                    hw = float(co.mmd_rigid.size[1]) * 0.5 + r
                else:
                    ax = Vector((0.0, 0.0, 1.0)).cross(outv)
                    if ax.length < 1e-6:
                        ax = Vector((1.0, 0.0, 0.0))
                    hw = r
                ax.normalize()
                ay = outv - ax * outv.dot(ax)
                if ay.length < 1e-6:
                    continue
                ay.normalize()
                az = ax.cross(ay)
                ht, hl = r, r
            if ay.dot(outv) < 0.0:
                ay = -ay
                az = -az
            ts = []
            under = {}
            idx_here = []
            for pi, (p, pbn) in enumerate(zip(skin, skin_bone)):
                d = p - c
                t = d.dot(ay)
                # 布の剛体の厚みの中に肌があるとき（剛体が肌に食い込んでいる所。モデル D の背中の真ん中）も数える。
                # 板は内側の面のすぐ下に薄く敷く（剛体がそれより深く沈まない）
                if t > ht or t < -(ht + reach):
                    continue
                if abs(d.dot(ax)) > hw * 1.1 or abs(d.dot(az)) > hl * 1.1:
                    continue
                ts.append(t)
                idx_here.append(pi)
                if pbn:
                    under[pbn] = under.get(pbn, 0) + 1
            under_idx.update(idx_here)
            if self.from_selection:
                continue                    # 選択範囲に足すときは、板ではなくボーンごとのカプセル（下で作る）
            if len(ts) < 3:
                continue
            t_out = -ht - gap
            # 内の面は、いちばん深い肌より体の太さの 1% 深くする（板は布とだけ当たるので、体の中へ伸ばしても害はない）。
            # 隣の板と外の面の深さが違っても、内側で重なって、すき間ができない
            t_in = min(ts) - gap - height * 0.01
            if t_out - t_in < t_min:
                t_in = t_out - t_min
            center = c + ay * ((t_out + t_in) * 0.5)
            half_t = (t_out - t_in) * 0.5
            basis = Matrix((ax, ay, az)).transposed()
            # ボーンは、板の下の肌がいちばん多く乗っているボーン（肌と一緒に動く。いちばん近い基礎剛体のボーンだと、
            # 背中を曲げたときに肌が板の下から出た）。決まらなければ、いちばん近い体の基礎剛体のボーン
            bone = max(under, key=under.get) if under else (near.mmd_rigid.bone if near is not None else (co.mmd_rigid.bone or ""))
            pw = hw * (_AP_PLATE_FOOT if sh == "BOX" else 1.0)
            pl = hl * _AP_PLATE_FOOT
            for n in nbr.get(co, ()):
                d = n.matrix_world.translation - c
                pw = max(pw, abs(d.dot(ax)) * 0.5 * 1.1)
                pl = max(pl, abs(d.dot(az)) * 0.5 * 1.1)
            o = _ap_create_rigid(context, root, "%sガード敷_%s" % (label, co.mmd_rigid.name_j or co.name), "BOX",
                                 center, basis, (pw, half_t, pl), rb_type="0", bone=bone,
                                 group=g_num, mask=g_mask, mass=_AP_STATIC_MASS, friction=0.0, restitution=0.0,
                                 lin_damp=0.5, ang_damp=0.5)
            if o is None:
                continue
            _ap_tag(o, "GUARD", level=int(co.get(_AP_LEVEL_KEY) or 0), chain=co.get(_AP_CHAIN_KEY))
            o[_AP_GUARD_KEY] = key
            o[_AP_GUARD_PLATE_KEY] = 1
            if self.from_selection:
                o[_AP_GUARD_MANUAL_KEY] = 1          # 作り直しても消さない
            plate_of[o.name] = co
            if unit:
                o[_AP_GUARD_UNIT_KEY] = unit
            _ap_link_phys_collection(o, coll)
            made.append(o)
        # 置いた位置で布の剛体と重なる板は、外の面を少しずつ下げる（内の面＝肌の側は動かさない）。
        # 薄くしきれなくなったら、厚みはそのまま内へずらす。幅と長さは詰めない（詰めると隣の板との間が空く）。
        # 届く深さまでずらしても離せなければ作らない
        context.view_layer.update()
        cv = [(cc, _world_verts(cc, cc.matrix_world)) for cc in cloth]
        dropped = 0
        def _hits(o):
            ov = _world_verts(o, o.matrix_world)
            return any(_gjk_intersect(ov, v) for cc, v in cv)

        for o in list(made):
            ok = not _hits(o)
            if not ok:
                # 外の面を下げる量（drop）を二分探索で、重ならない最小の量にする（下げすぎると肌が板の上に出る）。
                # 厚みを t_min/4 まで薄くしても重なるなら、厚みはそのまま内へずらす量（shift）も二分探索する
                sz0 = [float(v) for v in o.mmd_rigid.size]
                loc0 = o.location.copy()
                ay = Vector(o.matrix_world.to_3x3().normalized().col[1])
                max_drop = max(0.0, 2.0 * sz0[1] - t_min * 0.5)

                slab = max(t_min, height * 0.004)

                def _place(drop, shift):
                    if shift <= 0.0:
                        o.mmd_rigid.size = (sz0[0], sz0[1] - drop * 0.5, sz0[2])
                        o.location = loc0 - ay * (drop * 0.5)
                    else:
                        # 内へずらすときは、紙のように薄くせず、一定の厚み（slab）の板にする。
                        # 薄い板は、角度の違う隣の板の縁に届かず、すき間ができた（モデル D の一段目の背中）
                        top = sz0[1] - drop - shift                 # 外の面の位置（元の中心から）
                        o.mmd_rigid.size = (sz0[0], slab, sz0[2])
                        o.location = loc0 + ay * (top - slab)
                    context.view_layer.update()

                _place(max_drop, 0.0)
                if not _hits(o):
                    lo, hi = 0.0, max_drop
                    for _it in range(10):
                        mid = (lo + hi) * 0.5
                        _place(mid, 0.0)
                        if _hits(o):
                            lo = mid
                        else:
                            hi = mid
                    _place(hi, 0.0)
                    if sz0[1] - hi * 0.5 < slab:
                        # 外から削って薄くなりすぎた板は、外の面はそのままで、内へ slab の厚みを持たせる
                        _place(hi, 1e-6)
                        if _hits(o):
                            _place(hi, 0.0)
                    ok = True
                else:
                    _place(max_drop, reach)
                    if not _hits(o):
                        lo, hi = 0.0, reach
                        for _it in range(10):
                            mid = (lo + hi) * 0.5
                            _place(max_drop, mid)
                            if _hits(o):
                                lo = mid
                            else:
                                hi = mid
                        _place(max_drop, hi)
                        ok = True
            if not ok:
                made.remove(o)
                try:
                    bpy.data.objects.remove(o, do_unlink=True)
                except Exception:
                    pass
                dropped += 1
        # 仕上げ: 隣どうし（ジョイントでつながった布の下）なのに接していない板は、両方を少しずつ広げて接するまで寄せる。
        # 広げて布の剛体に重なる板は、広げない。体が曲がる所（肩で輪が曲がる一段目など）は、隣と角度が違って縁が届かなかった
        by_cloth = {}
        for o in made:
            co = plate_of.get(o.name)
            if co is not None:
                by_cloth.setdefault(co, []).append(o)

        def _touch(a, b):
            va = _world_verts(a, a.matrix_world)
            vb = _world_verts(b, b.matrix_world)
            return _gjk_intersect(va, vb)

        # 広げる上限: 幅と長さは元の 1.5 倍、厚みは元＋身長の 1%（届かない所で、回すたびに大きくなり続けないように）
        size0 = {o.name: [float(v) for v in o.mmd_rigid.size] for o in made}
        for _round in range(8):
            open_pairs = []
            seen = set()
            for co, ps in by_cloth.items():
                for n in nbr.get(co, ()):
                    k = tuple(sorted((co.name, n.name)))
                    if k in seen or n not in by_cloth:
                        continue
                    seen.add(k)
                    if not any(_touch(a, b) for a in ps for b in by_cloth[n]):
                        open_pairs.append((ps, by_cloth[n]))
            if not open_pairs:
                break
            grown = set()
            for ps, qs in open_pairs:
                for o in ps + qs:
                    if o.name in grown:
                        continue                # 1 回りに 1 度だけ
                    grown.add(o.name)
                    s0 = size0[o.name]
                    sz = [float(v) for v in o.mmd_rigid.size]
                    loc = o.location.copy()
                    ay = Vector(o.matrix_world.to_3x3().normalized().col[1])
                    # 幅と長さを広げ、内へも厚くする（外の面はそのまま）。輪の外側で角度の違う板どうしは、
                    # 内側ほど近づくので、内へ厚くすると縁が届く
                    grow = min(max(sz[1] * 0.3, height * 0.003), max(0.0, s0[1] + height * 0.005 - sz[1]) * 2.0)
                    o.mmd_rigid.size = (min(sz[0] * 1.08, s0[0] * 1.5), sz[1] + grow * 0.5, min(sz[2] * 1.08, s0[2] * 1.5))
                    o.location = loc - ay * (grow * 0.5)
                    context.view_layer.update()
                    if _hits(o):
                        o.mmd_rigid.size = (sz[0], sz[1] + grow * 0.5, sz[2])
                        context.view_layer.update()
                        if _hits(o):
                            o.mmd_rigid.size = sz
                            o.location = loc
                            context.view_layer.update()
        if self.from_selection:
            # ボーンごとに 2〜3 個のカプセル（ユーザー指示 2026-11-27「ガードは各ボーン２～３個に」）
            def _make(tag, center, basis, size, bone, shape="CAPSULE"):
                o = _ap_create_rigid(context, root, "%sガード_%s" % (label, tag), shape,
                                     center, basis, size, rb_type="0", bone=bone,
                                     group=g_num, mask=g_mask, mass=_AP_STATIC_MASS, friction=0.0, restitution=0.0,
                                     lin_damp=0.5, ang_damp=0.5)
                if o is None:
                    return None
                _ap_tag(o, "GUARD")
                o[_AP_GUARD_KEY] = key
                o[_AP_GUARD_MANUAL_KEY] = 1          # 作り直しても消さない
                if unit:
                    o[_AP_GUARD_UNIT_KEY] = unit
                _ap_link_phys_collection(o, coll)
                return o
            ui = sorted(under_idx)
            made = _ap_guard_per_bone(context, root, arm, [skin[i] for i in ui], [skin_bone[i] for i in ui],
                                      cloth, height, gap, _make)
        # 守る点のうち、布の下にあるものが覆えたかを数える。身長の 1% 以内なら覆えたとみなす
        # （見本の手作りのガードも、守るメッシュの 5〜17% は中ではなく、すぐ外にあった）。
        # 覆えない点は、布の剛体の中にある点（布の剛体を動かさないと覆えない）と、それ以外に分ける
        n_under = n_cov = n_in_cloth = 0
        if made:
            context.view_layer.update()
            tol = height * 0.01
            guards_all = [o for o in _iter_descendants(root)
                          if _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.type == "0" and _ap_tag_of(o) == "GUARD"]
            for pi in under_idx:
                p = skin[pi]
                n_under += 1
                if any(_ap_plate_surf_dist(p, g) <= tol for g in guards_all):
                    n_cov += 1
                elif any(_ap_plate_surf_dist(p, cc) <= 0.0 for cc in cloth):
                    n_in_cloth += 1
        if made:
            _ap_sort_after(context, root)
        _ap_restore_mode(context, prev)
        _post_apply_refresh(context)
        if not made:
            self.report({"ERROR"}, "敷ける所がありませんでした（布の下に守るメッシュが見つからないか、布と重なってしまいます）")
            return {"CANCELLED"}
        msg = ("「%s」の守るメッシュに、ボーンごとのガード %d 個を足しました%s%s" if self.from_selection
               else "「%s」の布の裏に、板のガード %d 枚を敷きました%s%s") % (
            label, len(made), ("（布と重なるので %d 枚は作らず）" % dropped) if dropped else "",
            ("（前の自動のガード %d 個と入れ替え）" % removed) if removed else "")
        if n_under:
            n_out = n_under - n_cov - n_in_cloth
            msg += "。布の下の守る点 %d のうち、覆えた %d（%.0f%%）" % (n_under, n_cov, 100.0 * n_cov / n_under)
            if n_in_cloth:
                msg += "、布の剛体の中で覆えない %d" % n_in_cloth
            if n_out:
                msg += "、ほかに覆えない %d" % n_out
        self.report({"INFO"}, msg)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_ap_body_rigids,
    MMDPBE_OT_ap_assign_groups,
    MMDPBE_OT_ap_guards,
    MMDPBE_OT_ap_guards_plate,
    MMDPBE_OT_ap_guards_delete,
    MMDPBE_OT_ap_static_mass,
    MMDPBE_OT_ap_heal_joints,
    MMDPBE_OT_ap_gradient,
    MMDPBE_OT_ap_chain_build,
    MMDPBE_OT_ap_style,
    MMDPBE_OT_ap_preset,
    MMDPBE_OT_ap_theory,
    MMDPBE_OT_ap_group_select,
    MMDPBE_OT_ap_group_visibility,
    MMDPBE_OT_ap_group_delete,
    MMDPBE_OT_ap_group_tag,
    MMDPBE_OT_ap_check_penetration,
    MMDPBE_OT_ap_resolve_penetration,
    MMDPBE_OT_ap_run_all,
    MMDPBE_OT_ap_phys_collections,
    MMDPBE_OT_ap_fix_roll,
    MMDPBE_OT_ap_reverse_joints,
    MMDPBE_OT_ap_reverse_joints_remove,
)
