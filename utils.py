# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - utils module



import bpy
import csv
import os
import re
import tempfile
from mathutils import Vector, Euler, Matrix
from bpy.props import CollectionProperty

# 移動減衰・回転減衰の上限。1.0 にすると Bullet が毎ステップ速度を 0 にするため、
# 剛体が重力で垂れず、親と一緒に固まって動く（スカートの裾が屈んだときに水平に持ち上がった原因）。
# 回転減衰も Bullet では 1.0 で頭打ちになり同じことが起きるので、どちらも 0.999999 までにする。
DAMP_MAX = 0.999999


def _clamp_damp(v):
    """減衰の値を 0〜DAMP_MAX に収める。"""
    return min(DAMP_MAX, max(0.0, float(v)))


def _arm_selected_bone_names(arm):
    """アーマチュアで選ばれているボーン名。編集モードは EditBone、それ以外は
    Blender 5 の PoseBone.select（4.x は Bone.select。5 では Bone.select が無い）。"""
    if arm.mode == "EDIT":
        return [b.name for b in arm.data.edit_bones if b.select]
    out = []
    for pb in arm.pose.bones:
        sel = pb.select if hasattr(pb, "select") else getattr(pb.bone, "select", False)
        if sel:
            out.append(pb.name)
    return out


__all__ = [
    'DAMP_MAX',
    '_bone_weights_to_parent',
    '_install_start_frame',
    '_bone_physics_remove',
    '_arm_selected_bone_names',
    '_clamp_damp',
    '_bone_world_geometry',
    '_pmx_to_blender',
    '_derive_pmx_scale',
    '_parse_pmx_bone_csv',
    '_parse_pmx_iklinks',
    '_convert_ik_limit_angles',
    '_build_ik_from_csv',
    '_mmd_type',
    '_find_root',
    '_children_map',
    '_iter_descendants',
    '_gather',
    '_is_scene_alive',
    '_dead_physics_objects',
    '_purge_dead_physics',
    '_purge_dead_physics_all',
    '_mmd_iter_objects',
    '_rebuild_list',
    '_rebuild_pmxe_bones',
    '_pmxe_real_bones',
    '_auto_refresh_lists_if_changed',
    '_apply_num',
    '_PREFIX_RE',
    '_mmd_xzy',
    '_next_index',
    '_flip_side',
    '_name_side',
    '_detect_left_sign',
    '_nearest_pos_target',
    '_checked_objects',
    '_checked_or_selected',
    '_mode_update',
    '_tag_redraw_view3d',
    '_on_item_select',
    '_inv_active_update',
    '_pmxe_active_index_update',
    '_live_timer',
    '_ensure_live_timer',
    '_live_sync_update',
    '_LE_RIGID',
    '_LE_JOINT',
    '_LE_BONE',
    '_le_owner',
    '_pb_visible',
    '_pb_set_visible',
    '_le_collect',
    '_le_apply',
    '_live_multi_edit_tick',
    '_le_resync',
    '_le_selected_others',
    '_le_others_snapshot',
    '_le_after_operator',
    '_install_le_guard',
    '_le_on_undo',
    '_le_undo_handlers',
    '_GROUP_PALETTE',
    '_pmxe_color_rigid_group',
    '_pmxe_color_rigids',
    '_build_group_icons',
    '_group_icon_id',
    '_free_group_icons',
    '_CAT_PALETTE',
    '_build_cat_icons',
    '_cat_icon_id',
    '_free_cat_icons',
    '_get_rigid_group_ui',
    '_set_rigid_group_ui',
    '_me_sel_same_type',
    '_me_loc_get', '_me_loc_set', '_me_rot_get', '_me_rot_set',
    '_me_mass_get', '_me_mass_set',
    '_pmxe_model_root',
    '_model_name_get', '_model_name_set',
    '_model_name_e_get', '_model_name_e_set',
    '_model_comment_get', '_model_comment_set',
    '_active_obj',
    '_import_mmd_tools_api',
    '_f',
    '_sorted_by_index',
    '_world_aabb',
    '_aabb_overlap',
    '_compute_overlaps',
    '_apply_overlap_colors',
    '_overlap_timer',
    '_overlap_clear',
    '_overlap_update',
    '_collides',
    '_world_verts',
    '_gjk_support',
    '_gjk_perp',
    '_gjk_same',
    '_gjk_simplex',
    '_gjk_intersect',
    '_grad_items',
    '_grad_targets',
    '_grad_set_value',
    '_grad_apply',
    '_grad_disp_name',
    '_natural_key',
    '_grad_selected_sorted',
    '_grad_apply_objs',
    '_grad_update',
    '_apply_rigid_fields',
    '_apply_joint_fields',
    '_post_apply_refresh',
    '_pmxe_active_pb',
    '_draw_pmxe_bone',
    '_pmxe_armature',
    '_pmxe_bone_index_update',
    '_pmxe_set_active',
    '_draw_pmxe_rigid',
    '_draw_pmxe_joint',
    '_pmxe_mode_update',
    '_reorder_bone_ids',
    '_reorder_collection_to',
    '_reorder_material_slots',
    '_facial_frame',
    '_sync_morphs_to_display_frame',
    '_morph_order_capture',
    '_morph_order_save',
    '_morph_order_load',
    '_morph_order_resolved',
    '_morph_order_apply',
    '_register_unbound_morphs',
    '_model_morph_slider',
    '_morphs_bound',
    '_ensure_morphs_bound',
    '_morphs_without_slider',
    '_morph_value_get',
    '_morph_value_set',
    '_get_pmxe_morph_value',
    '_set_pmxe_morph_value',
    '_get_pmxe_morph_name',
    '_set_pmxe_morph_name',
    '_srgb_to_linear',
    '_linear_to_srgb',
    '_vec_srgb_to_linear',
    '_vec_linear_to_srgb',
    '_ct_target_materials',
    '_model_armature',
    '_SPLIT_SPECIAL',
    '_split_morph_names',
    '_mesh_for_material',
    '_unique_morph_name',
    '_create_material_morph',
    '_matmorph_selected_materials',
    '_active_material_morph',
    '_MORPH_TYPE_ABBR',
    '_apply_modifiers_preserve_shapekeys',
    '_mat_order_object',
    '_scan_materials',
    '_model_meshes',
    '_model_materials',
    '_active_material',
    '_get_pmxe_mat_name_j',
    '_set_pmxe_mat_name_j',
    '_pmxe_mat_index_update',
    '_draw_pmxe_material',
    '_pmxe_root',
    '_link_obj_to_group_collections',
    '_frame_bones_to_group',
    '_morph_coll_by_type',
    '_active_morph_item',
    '_bm_set_active',
    '_pmxe_morph_index_update',
    '_draw_pmxe_morph',
    '_MORPH_COLLS',
    '_PANEL_TO_CAT',
    '_MORPH_TEMPLATE',
    '_reorder_indices',
    '_renumber_objects',
    '_pmxe_sync_selection',
    '_sync_list_from_view',
    '_BONE_FRAME_TEMPLATE',
    '_parse_bone_frame_csv',
    '_side_suffix',
    '_side_jp',
    '_bone_order_mesh',
    '_preview_prefs',
    '_preview_out_dir',
    '_draw_preview_box',
    '_model_images',
    '_image_abspath',
    '_missing_images',
    '_missing_images_all',
    '_relink_images',
    '_blend_is_autosave',
    '_PREVIEW_BAD_CHARS',]


# --- テクスチャの行方不明を直す ---------------------------------------------

def _model_images(root):
    """モデルの材質が使っている画像を重複なく返す。"""
    if root is None:
        return []
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is None:
        return []
    seen = set()
    images = []
    try:
        meshes = list(model_mod.FnModel.iterate_mesh_objects(root))
    except Exception:
        meshes = []
    for mesh in meshes:
        for slot in mesh.material_slots:
            mat = slot.material
            if mat is None or mat.node_tree is None:
                continue
            for node in mat.node_tree.nodes:
                img = getattr(node, "image", None)
                if img is None or img.name in seen:
                    continue
                seen.add(img.name)
                images.append(img)
    return images


def _image_abspath(img):
    """画像の絶対パス。パスを持たなければ空文字。"""
    raw = getattr(img, "filepath_raw", "") or ""
    if not raw:
        return ""
    try:
        return os.path.normpath(bpy.path.abspath(img.filepath))
    except Exception:
        return ""


def _missing_images(root):
    """ファイルに行き着かない画像の一覧。パックされているものは除く。"""
    out = []
    for img in _model_images(root):
        if img.packed_file is not None:
            continue
        path = _image_abspath(img)
        if path and os.path.isfile(path):
            continue
        out.append(img)
    return out


def _missing_images_all(context=None):
    """シーンにいる全MMDモデル分をまとめて返す。ファイルに6体入っている
    ような使い方でも、一回で全部直せるようにする。"""
    ctx = context or bpy.context
    seen = set()
    out = []
    try:
        roots = [o for o in ctx.scene.objects if _mmd_type(o) == "ROOT"]
    except Exception:
        roots = []
    for root in roots:
        for img in _missing_images(root):
            if img.name in seen:
                continue
            seen.add(img.name)
            out.append(img)
    return out


def _relink_images(images, search_root):
    """search_root の下から同じファイルを探して貼り直す。直せた数を返す。

    まず「保存されている相対パスの末尾」をそのまま search_root にぶら下げて
    試す（階層が同じなら一発で当たる）。駄目ならファイル名で再帰的に探す。
    """
    search_root = os.path.normpath(search_root)
    if not os.path.isdir(search_root):
        return 0, "フォルダがありません: %s" % search_root

    # 末尾あわせ: //..\..\..\A\B\c.png なら A\B\c.png を順に短くして試す
    def by_tail(raw):
        tail = raw[2:] if raw.startswith("//") else raw
        tail = tail.replace("/", os.sep).replace("\\", os.sep)
        parts = [p for p in tail.split(os.sep) if p not in ("", ".", "..")]
        for start in range(len(parts)):
            cand = os.path.join(search_root, *parts[start:])
            if os.path.isfile(cand):
                return cand
        return ""

    # ファイル名索引は一度だけ作る（モデルフォルダは数千ファイルになる）
    index = None

    def by_name(name):
        nonlocal index
        if index is None:
            index = {}
            for dirpath, _dirs, files in os.walk(search_root):
                for f in files:
                    index.setdefault(f.lower(), os.path.join(dirpath, f))
        return index.get(name.lower(), "")

    fixed = 0
    for img in images:
        raw = getattr(img, "filepath_raw", "") or ""
        found = by_tail(raw) if raw else ""
        if not found:
            found = by_name(os.path.basename(raw) if raw else img.name)
        if not found:
            continue
        try:
            img.filepath = found
            img.reload()
            fixed += 1
        except Exception:
            pass
    return fixed, ""


def _blend_is_autosave():
    """開いているのが Temp の自動保存かどうか。相対パスが全部ずれる原因。"""
    path = bpy.data.filepath or ""
    low = path.lower()
    return low.endswith("_autosave.blend") and (os.sep + "temp" + os.sep) in low


def _mmd_type(obj):
    return getattr(obj, "mmd_type", "NONE") if obj is not None else "NONE"


def _find_root(obj):
    """親をたどってMMDモデルのROOTオブジェクトを探す。"""
    o = obj
    visited = 0
    while o is not None and visited < 1000:
        if _mmd_type(o) == "ROOT":
            return o
        o = o.parent
        visited += 1
    return None


def _children_map():
    """親オブジェクト名 → 子オブジェクト一覧 の対応表を一度だけ作る。

    Object.children は呼ぶたびに全オブジェクトを走査するので、
    剛体数百個のモデルで子孫を辿ると二乗オーダーになって重い
    （ライブタイマーから毎回呼ばれるので効く）。"""
    kids = {}
    for o in bpy.data.objects:
        p = o.parent
        if p is not None:
            kids.setdefault(p.name, []).append(o)
    return kids


def _iter_descendants(root, kids=None):
    """rootの子孫を全部返す。kids に _children_map() の結果を渡すと使い回せる。"""
    if root is None:
        return
    if kids is None:
        kids = _children_map()
    stack = list(kids.get(root.name, ()))
    seen = set()
    while stack:
        o = stack.pop()
        if o.name in seen:
            continue
        seen.add(o.name)
        yield o
        stack.extend(kids.get(o.name, ()))


def _mmd_iter_objects(root, mmd_type):
    """root配下の剛体/ジョイントを、mmd_tools と同じ並び（グループempty配下が先）で返す。

    mmd_tools の FnModel.iterate_rigid_body_objects() は mmd_root.is_built を見て
    辿り先を変える（未バインドならグループempty配下だけ）ため、
    バインドしていないモデルではアーマチュア直下などに居る剛体を取りこぼす。
    グループemptyそのものが無いモデルでは一つも返らない。
    一覧から消えないよう、グループempty配下を先に並べたうえで、
    root配下の同種オブジェクトを漏れなく足した和集合を返す。"""
    if root is None:
        return None
    grp_type = {"RIGID_BODY": "RIGID_GRP_OBJ", "JOINT": "JOINT_GRP_OBJ"}.get(mmd_type)
    if grp_type is None:
        return None
    kids = _children_map()
    grp = next((c for c in kids.get(root.name, ()) if _mmd_type(c) == grp_type), None)
    objs = []
    seen = set()
    for src_root in (grp, root):
        if src_root is None:
            continue
        for o in _iter_descendants(src_root, kids):
            if _mmd_type(o) == mmd_type and o.name not in seen:
                seen.add(o.name)
                objs.append(o)
    return objs


def _is_scene_alive(o):
    """オブジェクトが現在のシーン(ビューレイヤー)に実在するか。
    削除後もRigidBodyWorld/RigidBodyConstraints等の物理コレクションに参照だけ
    残る孤立オブジェクト(アウトライナーで0/00表示)を検出から除外するために使う。"""
    if o is None:
        return False
    try:
        # どこかのコレクションに入っているなら生きている扱いにする。
        # 一時的にシーンから外したコレクション（別シーンへ移動中、リンクし直す
        # 途中など）の中身まで「消えた残骸」と見なして消してしまうと、
        # 関係のない操作のついでにユーザーの剛体が丸ごと消える。
        if o.users_collection:
            return True
    except Exception:
        return True
    try:
        return bpy.context.scene.objects.get(o.name) is o
    except Exception:
        return True


def _dead_physics_objects(root):
    """rootにぶら下がったまま、シーンからは消えている剛体/Jointを返す。

    Blenderはオブジェクトを削除してもどこかに参照が残っていれば bpy.data に
    居座り、親子関係も切れない。mmd_toolsの列挙(iterate_rigid_body_objects等)は
    グループemptyの子を辿るだけなので、消したはずの剛体がPMXに書き出され、
    それを指すJointの「剛体A/B参照不正」チェックも素通りしてしまう。
    """
    if root is None:
        return []
    return [o for o in _iter_descendants(root)
            if _mmd_type(o) in {"RIGID_BODY", "JOINT"} and not _is_scene_alive(o)]


def _purge_dead_physics(root, remove=True):
    """消えた剛体/Jointへの参照を外し、残骸そのものも片付ける。

    (参照を外した数, 片付けた数) を返す。remove=False なら参照を外すだけ。
    """
    dead = _dead_physics_objects(root)
    if not dead:
        return (0, 0)
    dead_set = set(dead)
    cleared = 0
    for o in _iter_descendants(root):
        if o in dead_set or _mmd_type(o) != "JOINT":
            continue
        rbc = getattr(o, "rigid_body_constraint", None)
        if rbc is None:
            continue
        for attr in ("object1", "object2"):
            tgt = getattr(rbc, attr, None)
            if tgt is not None and (tgt in dead_set or not _is_scene_alive(tgt)):
                try:
                    setattr(rbc, attr, None)
                    cleared += 1
                except Exception:
                    pass
    removed = 0
    if remove:
        for o in dead:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                removed += 1
            except Exception:
                pass
    return (cleared, removed)


def _purge_dead_physics_all(context=None):
    """シーン内の全MMDモデルについて残骸を片付ける。(参照, 削除) の合計を返す。"""
    ctx = context or bpy.context
    cleared = removed = 0
    try:
        roots = [o for o in ctx.scene.objects if _mmd_type(o) == "ROOT"]
    except Exception:
        return (0, 0)
    for root in roots:
        c, r = _purge_dead_physics(root)
        cleared += c
        removed += r
    return (cleared, removed)


def _gather(context, mmd_type):
    s = context.scene.mmd_pbe
    objs = []
    if s.scope == "ACTIVE_MODEL":
        root = _find_root(context.active_object) if context.active_object else None
        if root is None:
            return []
        # シーン(ビューレイヤー)に実在するオブジェクトのみを対象にし、
        # リンク解除だけで親子が残るゴースト（削除したのに一覧に残るJoint等）を除外。
        alive = set(context.scene.objects)
        # mmd_tools正規列挙（グループempty配下＝エクスポート/PMXE既定）を優先。
        mmd_objs = _mmd_iter_objects(root, mmd_type)
        if mmd_objs is not None:
            seen = set()
            for o in mmd_objs:
                if o in alive and o.name not in seen:
                    seen.add(o.name)
                    objs.append(o)
        else:
            for o in _iter_descendants(root):
                if o in alive and _mmd_type(o) == mmd_type:
                    objs.append(o)
    else:  # SCENE
        for o in context.scene.objects:
            if _mmd_type(o) == mmd_type:
                objs.append(o)
    objs.sort(key=lambda o: o.name)
    return objs


def _rebuild_list(context):
    s = context.scene.mmd_pbe
    prev = {it.name for it in s.items if it.select}
    mmd_type = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
    objs = _gather(context, mmd_type)
    s.items.clear()
    for o in objs:
        it = s.items.add()
        it.name = o.name
        it.obj = o
        it.select = o.name in prev
    s.active_index = min(s.active_index, max(0, len(s.items) - 1))


def _pmxe_real_bones(arm):
    """PMXE一覧に載せる実ボーン（隠し/ダミー/シャドウを除外）をbone_id順で返す。
    未割当(bone_id<0)のボーンには即座にbone_idを割り当て、保存前でも並びが
    確定するようにする（改名で並びが変わる/保存しないと更新されない対策）。"""
    pbs = [b for b in arm.pose.bones
           if not getattr(b, "is_mmd_shadow_bone", False)
           and "_dummy" not in b.name and "_shadow" not in b.name]
    # 未割当bone_idを確定させる（mmd_tools準拠）
    unassigned = [b for b in pbs if b.mmd_bone.bone_id < 0]
    if unassigned:
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnBone = None
        if model_mod is not None:
            try:
                import importlib
                base = model_mod.__name__.rsplit(".core.model", 1)[0]
                FnBone = importlib.import_module(base + ".core.bone").FnBone
            except Exception:
                FnBone = None
        if FnBone is not None and hasattr(FnBone, "get_or_assign_bone_id"):
            for b in unassigned:
                try:
                    FnBone.get_or_assign_bone_id(b)
                except Exception:
                    pass
        else:
            # フォールバック: 既存最大+1から連番付与
            nxt = max([b.mmd_bone.bone_id for b in pbs if b.mmd_bone.bone_id >= 0]
                      + [-1]) + 1
            for b in unassigned:
                if b.mmd_bone.bone_id < 0:
                    try:
                        b.mmd_bone.bone_id = nxt
                        nxt += 1
                    except Exception:
                        pass
        # 細分化等で増えた未登録ボーンはname_jが空。空ならボーン名を入れて
        # mmd_tools/PMX出力で名前が付くようにする（MMDボーンとして認識させる）。
        for b in unassigned:
            try:
                if not b.mmd_bone.name_j:
                    b.mmd_bone.name_j = b.name
            except Exception:
                pass

    def _key(b):
        bid = b.mmd_bone.bone_id
        return (bid if bid >= 0 else 1 << 30, b.name)

    pbs.sort(key=_key)
    return pbs


def _rebuild_pmxe_bones(context):
    """PMXEボーン一覧を再構築する（選択状態は名前で維持）。"""
    s = context.scene.mmd_pbe
    arm = _pmxe_armature(context)
    if arm is None:
        return
    prev = {it.name for it in s.pmxe_bones if it.select}
    pbs = _pmxe_real_bones(arm)
    s.pmxe_bones.clear()
    for b in pbs:
        it = s.pmxe_bones.add()
        it.name = b.name
        it.select = b.name in prev
    if s.pmxe_bone_index >= len(s.pmxe_bones):
        s.pmxe_bone_index = max(0, len(s.pmxe_bones) - 1)


def _prune_dead_items(context, s):
    """一覧（剛体・ジョイント）から、もうシーンに無いオブジェクトの行を消す。消した行があれば True。"""
    try:
        alive = set(context.scene.objects)
    except Exception:
        return False
    dead = [i for i, it in enumerate(s.items) if it.obj is None or it.obj not in alive]
    for i in reversed(dead):
        s.items.remove(i)
    if dead:
        s.active_index = min(s.active_index, max(0, len(s.items) - 1))
    return bool(dead)


def _auto_refresh_lists_if_changed(context, s):
    """ボーン/剛体/Jointの増減（追加・削除）を検知して一覧を自動再構築する。
    ライブタイマーから呼ばれる。件数や名前集合が変わったときだけ再構築する。
    対象モデル/アーマチュアが解決できない（別オブジェクトを選択中など）ときは
    誤って一覧を空にしないよう、何もしない。"""
    mode = s.pmxe_mode
    if mode in {"RIGID", "JOINT"}:
        # 消えた剛体・ジョイント（データごと消えた／シーンから外れた）の行は、モデルが分からなくても必ず落とす。
        # 消したあとはアクティブが無くなるか、モデルの外のものになり、下の作り直しが飛ばされて、
        # 選べない行が一覧に残った（ユーザー指摘 2026-11-27「選択はできないが一覧に残っている」）
        pruned = _prune_dead_items(context, s)
        # ACTIVE_MODELスコープでモデルrootが特定できないときはスキップ
        if s.scope == "ACTIVE_MODEL":
            root = _find_root(context.active_object) if context.active_object else None
            if root is None:
                return pruned
        mmd_type = "RIGID_BODY" if mode == "RIGID" else "JOINT"
        cur = {o.name for o in _gather(context, mmd_type)}
        old = {it.name for it in s.items}
        # 名前の集合が同じでも、作り直し・削除のあとは、項目が消えたオブジェクトを指したまま（「削除済み」）になる。
        # 同じ名前で作り直すと名前の比べだけでは気づけなかった（ユーザー指摘 2026-11-27）
        stale = any(it.obj is None or it.obj.name != it.name for it in s.items)
        if cur != old or stale:
            _rebuild_list(context)
            return True
    elif mode == "BONE":
        ao = context.active_object
        arm = ao if (ao is not None and ao.type == "ARMATURE") else _pmxe_armature(context)
        if arm is None:
            return False
        cur = {b.name for b in arm.pose.bones
               if not getattr(b, "is_mmd_shadow_bone", False)
               and "_dummy" not in b.name and "_shadow" not in b.name}
        old = {it.name for it in s.pmxe_bones}
        if cur != old:
            _rebuild_pmxe_bones(context)
            return True
    return False


def _apply_num(op, current, value):
    if op == "ADD":
        return current + value
    if op == "MUL":
        return current * value
    return value


_PREFIX_RE = re.compile(r"^(\d{3})_")


def _mmd_xzy(v):
    """MMD(x,y,z) ↔ Blender/格納(x,z,y) の軸入れ替え（対合）。"""
    return (v[0], v[2], v[1])


def _next_index(context, root, mmd_type):
    """現在の連番(NNN_)の最大+1。プレフィックスが無ければ件数を返す。"""
    mx = -1
    cnt = 0
    for o in context.scene.objects:
        if _mmd_type(o) == mmd_type and _find_root(o) is root:
            cnt += 1
            m = _PREFIX_RE.match(o.name)
            if m:
                mx = max(mx, int(m.group(1)))
    return max(mx + 1, cnt)


def _flip_side(name):
    """左右の名称を反転。戻り値(flipped, changed)。左↔右 / .L↔.R / _L↔_R に対応。"""
    if "左" in name or "右" in name:
        t = name.replace("左", "\uffff").replace("右", "左").replace("\uffff", "右")
        return t, (t != name)
    m = re.search(r"([._])([LR])(\.\d+)?$", name)
    if m:
        new = "R" if m.group(2) == "L" else "L"
        t = name[:m.start(2)] + new + (m.group(3) or "")
        return t, True
    return name, False


def _name_side(name):
    """名前の左右側を返す。左/.L/_L→'L'、右/.R/_R→'R'、無ければ''。"""
    if "左" in name:
        return "L"
    if "右" in name:
        return "R"
    m = re.search(r"[._]([LR])(\.\d+)?$", name)
    if m:
        return m.group(1)
    return ""


def _detect_left_sign(objs, getname):
    """名前に左/右を含むオブジェクト群から、左側がXの正負どちらかを推定（既定+1）。"""
    total = 0.0
    for o in objs:
        sd = _name_side(getname(o))
        if sd == "L":
            total += o.location.x
        elif sd == "R":
            total -= o.location.x
    return -1.0 if total < 0.0 else 1.0


def _nearest_pos_target(loc, cands, exclude, tol, src_x=None):
    """locに最も近いcandを返す（exclude除外、tol以内、src_x指定時は反対側のみ）。"""
    best = None
    bestd = tol
    for o, ol in cands:
        if o is exclude:
            continue
        if src_x is not None and (ol.x * src_x) >= 0.0:  # 同じ側は相手にしない
            continue
        d = (ol - loc).length
        if d <= bestd:
            bestd = d
            best = o
    return best


def _checked_objects(context, mmd_type):
    s = context.scene.mmd_pbe
    out = []
    for it in s.items:
        if it.select and it.obj is not None and _mmd_type(it.obj) == mmd_type:
            out.append(it.obj)
    return out


def _checked_or_selected(context, mmd_type):
    """チェック項目＋3Dビューで選択中の、指定種別オブジェクト（重複除去）。"""
    out, seen = [], set()
    for o in _checked_objects(context, mmd_type):
        if o not in seen:
            out.append(o); seen.add(o)
    for o in context.selected_objects:
        if _mmd_type(o) == mmd_type and o not in seen:
            out.append(o); seen.add(o)
    return out


def _mode_update(self, context):
    _rebuild_list(context)


_syncing = False
_last_pmxe_active = None
_PARENT_PICK_QUIET = [False]    # 親ボーン欄へ、表示のために書いている間（付け替えはしない）


def _tag_redraw_view3d():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
    except Exception:
        pass


def _on_item_select(self, context):
    """チェック変更 → ビュー選択（ライブ同期ON時のみ）。"""
    global _syncing
    if _syncing:
        return
    try:
        s = context.scene.mmd_pbe
    except Exception:
        return
    if not s.live_sync or self.obj is None:
        return
    _syncing = True
    try:
        self.obj.select_set(self.select)
        if self.select:
            context.view_layer.objects.active = self.obj
    except Exception:
        pass
    finally:
        _syncing = False


def _pmxe_active_index_update(self, context):
    """剛体/ジョイント一覧でアクティブ行が変わったら、その対象を3Dビューで選択。
    十字キー(カーソルキー)や行クリックでの選択移動を3Dへ反映するための連動。
    ライブ同期タイマー実行中(_syncing)は動かさず、ビュー→一覧の多重選択反映を壊さない。"""
    if _syncing:
        return
    try:
        s = context.scene.mmd_pbe
    except Exception:
        return
    if s.pmxe_mode not in {"RIGID", "JOINT"}:
        return
    i = s.active_index
    if not (0 <= i < len(s.items)):
        return
    o = s.items[i].obj
    if o is None or context.mode != "OBJECT":
        return
    try:
        for x in context.selected_objects:
            x.select_set(False)
        o.hide_set(False)
        o.select_set(True)
        context.view_layer.objects.active = o
        _tag_redraw_view3d()
    except Exception:
        pass


def _inv_active_update(self, context):
    """不正ジョイント一覧で項目を選ぶ → そのジョイントを3Dビューで選択。"""
    try:
        s = context.scene.mmd_pbe
    except Exception:
        return
    i = s.inv_active_index
    if not (0 <= i < len(s.inv_items)):
        return
    o = s.inv_items[i].obj
    if o is None or context.mode != "OBJECT":
        return
    try:
        for x in context.selected_objects:
            x.select_set(False)
        o.hide_set(False)
        o.select_set(True)
        context.view_layer.objects.active = o
        _tag_redraw_view3d()
    except Exception:
        pass


_le_key = None


_le_snap = {}


_LE_RIGID = [
    ("mmd_rigid", "type", "s"), ("mmd_rigid", "shape", "s"),
    ("mmd_rigid", "collision_group_number", "s"),
    ("mmd_rigid", "collision_group_mask", "a"),
    ("mmd_rigid", "size", "v"),
    ("rigid_body", "mass", "s"), ("rigid_body", "linear_damping", "s"),
    ("rigid_body", "angular_damping", "s"), ("rigid_body", "restitution", "s"),
    ("rigid_body", "friction", "s"),
]


_LE_JOINT = (
    [("mmd_joint", "spring_linear", "v"), ("mmd_joint", "spring_angular", "v")]
    + [("rigid_body_constraint", "limit_%s_%s_%s" % (lim, ax, b), "s")
       for lim in ("lin", "ang") for ax in "xyz" for b in ("lower", "upper")]
    + [("rigid_body_constraint", "use_limit_%s_%s" % (lim, ax), "s")
       for lim in ("lin", "ang") for ax in "xyz"]
)


_LE_BONE = [("mmd_bone", f, "s") for f in (
    "transform_order", "transform_after_dynamics", "is_controllable", "is_tip",
    "enabled_fixed_axis", "enabled_local_axes", "has_additional_rotation",
    "has_additional_location", "additional_transform_influence", "ik_rotation_constraint")] + [
    ("mmd_bone", f, "v") for f in ("fixed_axis", "local_axis_x", "local_axis_z")] + [
    ("self", "lock_location", "a"), ("self", "lock_rotation", "a"),
    # 表示: Blender 5 はポーズボーンの hide、4.x はボーンの hide（mmd_tools の書き出しが見る方。_pb_visible と同じ）
    (("self" if "hide" in bpy.types.PoseBone.bl_rna.properties else "bone"), "hide", "s"),
    ("mmd_bone", "additional_transform_bone", "s")]


def _pb_visible(pb):
    """PMX の「表示」になるか（mmd_tools の書き出しが見る値）。
    Blender 5 はポーズボーンの hide、4.x はボーンの hide。5 でボーン側だけを見ると、
    ポーズボーンが非表示のまま「表示」に見えてしまい、書き出した PMX は表示オフになる
    （ビューアではそのボーンにモーションが付かない。モデル A で、センターや上半身など 130 本がこの状態だった）。"""
    if hasattr(pb, "hide"):
        return not pb.hide
    return not pb.bone.hide


def _pb_set_visible(pb, visible):
    """PMX の「表示」を切り替える。Blender 5 ではポーズボーン側とボーン側の両方をそろえる。"""
    if hasattr(pb, "hide"):
        pb.hide = not visible
    try:
        pb.bone.hide = not visible
    except Exception:
        pass


def _le_owner(entity, owner):
    if owner == "self":
        return entity
    return getattr(entity, owner, None)


def _le_collect(specs, entity):
    d = {}
    for owner, field, kind in specs:
        o = _le_owner(entity, owner)
        if o is None:
            continue
        try:
            v = getattr(o, field)
        except Exception:
            continue
        if kind in ("v", "a"):
            try:
                v = tuple(v)
            except Exception:
                pass
        d[(owner, field, kind)] = v
    return d


def _le_apply(diffs, entity):
    for (owner, field, kind), val in diffs.items():
        o = _le_owner(entity, owner)
        if o is None:
            continue
        try:
            if kind in ("v", "a"):
                try:
                    setattr(o, field, val)            # ベクトル/配列は丸ごと代入
                except Exception:
                    cur = getattr(o, field)           # 不可なら要素ごと
                    for i in range(len(val)):
                        cur[i] = val[i]
            else:
                setattr(o, field, val)
        except Exception:
            pass


def _live_multi_edit_tick(context, s, mode):
    """アクティブ項目の値変更を検出し、選択中の他項目へ即反映（Alt不要・ボタン不要）。
    対象（選択中の他項目）の収集は差分が出たときだけ行う（無変更時の常時走査を回避）。"""
    global _le_key, _le_snap
    if mode == "BONE":
        arm, pb = _pmxe_active_pb(context)
        if arm is None or pb is None:
            _le_key = None
            _le_snap = {}
            return
        active = pb
        key = ("BONE", arm.name, pb.name)
        specs = _LE_BONE
    else:
        active = _active_obj(context)
        if active is None:
            _le_key = None
            _le_snap = {}
            return
        key = (mode, active.name)
        specs = _LE_RIGID if mode == "RIGID" else _LE_JOINT
    cur = _le_collect(specs, active)
    if key != _le_key:
        _le_key = key
        _le_snap = cur
        return
    diffs = {k: v for k, v in cur.items() if _le_snap.get(k) != v}
    if diffs:
        targets, _specs = _le_selected_others(context, s, mode)
        for t in targets:
            _le_apply(diffs, t)
    _le_snap = cur


def _le_resync(context):
    """ライブ一括編集のスナップショットを現在のアクティブ値で取り直す。
    グラデーションなど『項目ごとに別の値を入れる』操作の直後に呼ぶことで、
    その変更がアクティブ項目の変更として検出され選択中全項目へコピーされる
    （＝全部同じ値になる）のを防ぐ。"""
    global _le_key, _le_snap
    s = context.scene.mmd_pbe
    mode = s.pmxe_mode
    if mode == "BONE":
        arm, pb = _pmxe_active_pb(context)
        if arm is None or pb is None:
            _le_key = None
            _le_snap = {}
            return
        _le_key = ("BONE", arm.name, pb.name)
        _le_snap = _le_collect(_LE_BONE, pb)
    elif mode in {"RIGID", "JOINT"}:
        active = _active_obj(context)
        if active is None:
            _le_key = None
            _le_snap = {}
            return
        _le_key = (mode, active.name)
        specs = _LE_RIGID if mode == "RIGID" else _LE_JOINT
        _le_snap = _le_collect(specs, active)


def _le_selected_others(context, s, mode):
    """ライブ一括編集で、アクティブ以外に写す先（一覧で選択中の項目）と項目の並び（specs）を返す。"""
    if mode == "BONE":
        arm, pb = _pmxe_active_pb(context)
        if arm is None or pb is None:
            return [], None
        return ([tb for tb in (arm.pose.bones.get(it.name) for it in s.pmxe_bones
                               if it.select and it.name != pb.name) if tb is not None], _LE_BONE)
    active = _active_obj(context)
    if active is None:
        return [], None
    return ([it.obj for it in s.items if it.select and it.obj is not None and it.obj is not active],
            _LE_RIGID if mode == "RIGID" else _LE_JOINT)


def _le_others_snapshot(context):
    """ボタンを押す前の、選択中のほかの項目の値。ライブ一括編集がオフなら None。"""
    try:
        s = context.scene.mmd_pbe
        mode = s.pmxe_mode
        if not getattr(s, "live_multi_edit", False) or mode not in {"RIGID", "JOINT", "BONE"}:
            return None
        others, specs = _le_selected_others(context, s, mode)
        if specs is None:
            return None
        return {t.name: _le_collect(specs, t) for t in others}
    except Exception:
        return None


def _le_after_operator(context, before):
    """ボタンが、アクティブ以外の選択中の項目も書き換えたなら、アクティブの変化を写さないよう基準を取り直す。
    乗算・加算の一括適用や理論値のように項目ごとに別の値を入れる操作のあと、アクティブの値が
    ほかの項目へ写され、全部が同じ値になっていた。アクティブだけを変えるボタン（ボーンの性能の切り替え等）は、
    いままでどおり選択中のほかの項目へ写す。"""
    if not before:
        return
    try:
        s = context.scene.mmd_pbe
        others, specs = _le_selected_others(context, s, s.pmxe_mode)
        if specs is None:
            return
        for t in others:
            prev = before.get(t.name)
            if prev is not None and _le_collect(specs, t) != prev:
                _le_resync(context)
                return
    except Exception:
        pass


def _install_le_guard(modules):
    """mmd_pbe のボタンの execute を包み、ほかの項目も書き換えたボタンのあとはライブ一括編集の基準を取り直す。登録の前に呼ぶ。"""
    n = 0
    for m in modules:
        for c in getattr(m, "classes", ()):
            if not getattr(c, "bl_idname", "").startswith("mmd_pbe."):
                continue
            orig = c.__dict__.get("execute")
            if orig is None or getattr(orig, "_pbe_le_guard", False):
                continue

            def make(fn):
                def execute(self, context):
                    before = _le_others_snapshot(context)
                    try:
                        return fn(self, context)
                    finally:
                        _le_after_operator(context, before)
                execute._pbe_le_guard = True
                execute.__wrapped__ = fn
                return execute
            c.execute = make(orig)
            n += 1
    return n


def _le_on_undo(*_args):
    """元に戻す・やり直しのあとは、アクティブの値が戻っても写さない（次の見回りで基準を取り直す）。"""
    global _le_key
    _le_key = None


def _le_undo_handlers(add=True):
    for lst in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        for h in list(lst):
            if getattr(h, "__name__", "") == "_le_on_undo":
                lst.remove(h)
        if add:
            lst.append(_le_on_undo)


_GROUP_PALETTE = [
    (1.000, 0.831, 0.498), (0.831, 1.000, 0.498), (0.498, 1.000, 0.498), (0.498, 1.000, 0.831),
    (0.498, 0.831, 1.000), (0.498, 0.498, 1.000), (0.831, 0.498, 1.000), (1.000, 0.329, 0.000),
    (1.000, 1.000, 0.000), (0.000, 1.000, 0.333), (0.000, 1.000, 1.000), (0.000, 0.333, 1.000),
    (0.329, 0.000, 1.000), (1.000, 0.000, 1.000), (1.000, 0.000, 0.329), (0.498, 0.498, 0.000),
]


def _pmxe_color_rigid_group(n):
    """剛体マテリアル mmd_tools_rigid_N（N は 0 始まりのグループ番号）を PMXE のグループ色にする。

    このマテリアルは mmd_tools がグループ番号の設定時に作る表示用で、同じグループの
    剛体すべてが共有する（＝色はグループ単位）。mmd_tools 自体には手を入れず、
    出来上がったマテリアルの色だけを書き換える。まだ無ければ何もしない。
    すでに PMXE 色なら触らない。色を書き換えたら True。"""
    try:
        n = int(n)
    except Exception:
        return False
    if not 0 <= n < len(_GROUP_PALETTE):
        return False
    m = bpy.data.materials.get("mmd_tools_rigid_%d" % n)
    if m is None:
        return False
    rgb = _vec_srgb_to_linear(_GROUP_PALETTE[n])  # ノード/表示色はリニア空間

    def _put(holder, attr):
        cur = getattr(holder, attr)
        if all(abs(cur[i] - rgb[i]) < 1e-4 for i in range(3)):
            return False
        a = cur[3] if len(cur) > 3 else 1.0
        setattr(holder, attr, (rgb[0], rgb[1], rgb[2], a))
        return True

    changed = False
    if m.use_nodes and m.node_tree is not None:
        out = next((nd for nd in m.node_tree.nodes if nd.type == "OUTPUT_MATERIAL"), None)
        surf = None
        if out is not None and out.inputs["Surface"].links:
            surf = out.inputs["Surface"].links[0].from_node
        if surf is not None:
            for inm in ("Base Color", "Color"):
                if inm in surf.inputs:
                    changed = _put(surf.inputs[inm], "default_value") or changed
                    break
    try:
        changed = _put(m, "diffuse_color") or changed
    except Exception:
        pass
    return changed


def _pmxe_color_rigids(objs):
    """剛体 objs が使っているグループのマテリアルを PMXE のグループ色にする。
    書き換えたグループの数を返す。"""
    groups = set()
    for o in objs:
        try:
            if o is not None and _mmd_type(o) == "RIGID_BODY":
                groups.add(int(o.mmd_rigid.collision_group_number))
        except Exception:
            pass
    return sum(1 for g in sorted(groups) if _pmxe_color_rigid_group(g))


_group_icons = None


def _build_group_icons():
    global _group_icons
    if _group_icons is not None:
        return
    try:
        import bpy.utils.previews
        _group_icons = bpy.utils.previews.new()
        for i, (r, g, b) in enumerate(_GROUP_PALETTE):
            pv = _group_icons.new("g%d" % i)
            pv.icon_size = (16, 16)
            px = []
            for _ in range(16 * 16):
                px.extend((r, g, b, 1.0))
            pv.icon_pixels_float = px
    except Exception:
        _group_icons = None


def _group_icon_id(group):
    if _group_icons is None:
        return 0
    pv = _group_icons.get("g%d" % max(0, min(15, int(group))))
    return pv.icon_id if pv is not None else 0


def _free_group_icons():
    global _group_icons
    if _group_icons is not None:
        try:
            import bpy.utils.previews
            bpy.utils.previews.remove(_group_icons)
        except Exception:
            pass
        _group_icons = None


_CAT_PALETTE = {
    "MOUTH": (1.000, 0.753, 0.796),   # FFC0CB
    "EYE": (0.529, 0.808, 0.922),     # 87CEEB
    "EYEBROW": (0.678, 1.000, 0.184),  # ADFF2F
    "OTHER": (0.722, 0.722, 0.722),   # B8B8B8
    "SYSTEM": (0.450, 0.450, 0.450),  # 隠し（指定なし・暗いグレー）
}


_cat_icons = None


def _build_cat_icons():
    global _cat_icons
    if _cat_icons is not None:
        return
    try:
        import bpy.utils.previews
        _cat_icons = bpy.utils.previews.new()
        for key, (r, g, b) in _CAT_PALETTE.items():
            pv = _cat_icons.new(key)
            pv.icon_size = (16, 16)
            px = []
            for _ in range(16 * 16):
                px.extend((r, g, b, 1.0))
            pv.icon_pixels_float = px
    except Exception:
        _cat_icons = None


def _cat_icon_id(category):
    if _cat_icons is None:
        return 0
    pv = _cat_icons.get(category)
    return pv.icon_id if pv is not None else 0


def _free_cat_icons():
    global _cat_icons
    if _cat_icons is not None:
        try:
            import bpy.utils.previews
            bpy.utils.previews.remove(_cat_icons)
        except Exception:
            pass
        _cat_icons = None


def _get_rigid_group_ui(self):
    o = _active_obj(bpy.context)
    if o is not None and _mmd_type(o) == "RIGID_BODY":
        return o.mmd_rigid.collision_group_number + 1
    return 1


def _set_rigid_group_ui(self, value):
    o = _active_obj(bpy.context)
    if o is not None and _mmd_type(o) == "RIGID_BODY":
        o.mmd_rigid.collision_group_number = max(0, min(15, value - 1))


def _me_sel_same_type(context):
    """アクティブと同種別(JOINT/RIGID_BODY)の選択オブジェクト一覧を返す。"""
    act = _active_obj(context)
    if act is None:
        return None, []
    t = _mmd_type(act)
    if t not in ("JOINT", "RIGID_BODY"):
        return act, [act]
    sel = [o for o in context.selected_objects if _mmd_type(o) == t]
    if act not in sel:
        sel.append(act)
    return act, sel


def _me_loc_get(self):
    o = _active_obj(bpy.context)
    # PMXEパネルはMMD/PMX座標(y-up)で表示する。Blenderはz-upなのでY↔Zを入替。
    return _mmd_xzy(tuple(o.location)) if o is not None else (0.0, 0.0, 0.0)


def _me_loc_set(self, value):
    ctx = bpy.context
    act, sel = _me_sel_same_type(ctx)
    if act is None:
        return
    multi = getattr(ctx.scene.mmd_pbe, "live_multi_edit", True)
    targets = sel if multi else [act]
    # 入力はMMD/PMX座標(y-up)。Blender格納へY↔Zを入替して書き込む。
    bl = _mmd_xzy(value)
    for o in targets:
        o.location = bl


def _me_rot_get(self):
    o = _active_obj(bpy.context)
    return tuple(o.rotation_euler) if o is not None else (0.0, 0.0, 0.0)


def _me_rot_set(self, value):
    ctx = bpy.context
    act, sel = _me_sel_same_type(ctx)
    if act is None:
        return
    multi = getattr(ctx.scene.mmd_pbe, "live_multi_edit", True)
    targets = sel if multi else [act]
    for o in targets:
        o.rotation_euler = value


def _me_mass_get(self):
    """アクティブ剛体の質量（PMX に書き出される値そのもの）。

    Blender 標準の質量欄は単位つきで、シーンの「単位の倍率」の3乗が掛かって表示される。
    倍率 0.01 のシーンでは質量 1.0 が 0.000001 kg と出て、欄へ 1 と打つと 100万が入る。
    ここは単位なしの数値として読み書きするので、設定した数値がそのまま見える。"""
    o = _active_obj(bpy.context)
    rb = getattr(o, "rigid_body", None) if o is not None else None
    return float(rb.mass) if rb is not None else 0.0


def _me_mass_set(self, value):
    ctx = bpy.context
    act, sel = _me_sel_same_type(ctx)
    if act is None or _mmd_type(act) != "RIGID_BODY":
        return
    multi = getattr(ctx.scene.mmd_pbe, "live_multi_edit", True)
    for o in (sel if multi else [act]):
        rb = getattr(o, "rigid_body", None)
        if rb is not None:
            rb.mass = max(0.0, value)


def _sync_ik_overrides(arm):
    """ネイティブのIK軸制限(use_ik_limit/ik_min/ik_max)を、同じボーンの
    mmd_ik_limit_override(LIMIT_ROTATION)へ反映する（native→overrideの一方向）。
    mmd_toolsのエクスポートはoverrideを優先しうるため、パネル無しで裏同期し、
    ネイティブ編集が確実にエクスポートへ反映されるようにする。差分がある時だけ書く。"""
    try:
        pbones = arm.pose.bones
    except Exception:
        return
    for pb in pbones:
        if getattr(pb, "is_mmd_shadow_bone", False):
            continue
        ov = None
        for c in pb.constraints:
            if (c.type == "LIMIT_ROTATION"
                    and c.name == "mmd_ik_limit_override" and not c.mute):
                ov = c
                break
        if ov is None:
            continue
        for ax in ("x", "y", "z"):
            nu = getattr(pb, "use_ik_limit_" + ax)
            if getattr(ov, "use_limit_" + ax) != nu:
                setattr(ov, "use_limit_" + ax, nu)
            nmin = getattr(pb, "ik_min_" + ax)
            if abs(getattr(ov, "min_" + ax) - nmin) > 1e-7:
                setattr(ov, "min_" + ax, nmin)
            nmax = getattr(pb, "ik_max_" + ax)
            if abs(getattr(ov, "max_" + ax) - nmax) > 1e-7:
                setattr(ov, "max_" + ax, nmax)


# bpy.data.objects の前回件数。変化したときだけ残骸を探すための見張り。
_obj_count_seen = -1


def _live_timer():
    """ビュー選択 → 一覧（選択フラグ＋アクティブ行）へ反映するポーリング。
    描画外で実行されるため書き込みが許可される。常時稼働。"""
    global _syncing, _last_pmxe_active
    try:
        s = bpy.context.scene.mmd_pbe
    except Exception:
        return 0.3
    if _syncing:
        return 0.2
    _syncing = True
    changed = False
    try:
        # 削除した剛体/Jointの残骸を片付ける。毎回全走査すると重いので
        # bpy.data.objects の件数が変わったときだけ見る。
        global _obj_count_seen
        try:
            n = len(bpy.data.objects)
            if n != _obj_count_seen:
                _obj_count_seen = n
                if _purge_dead_physics_all(bpy.context) != (0, 0):
                    _obj_count_seen = len(bpy.data.objects)
                    changed = True
        except Exception:
            pass
        mode = s.pmxe_mode
        # 追加/削除の自動反映：ボーン/剛体/Jointの増減を検知して一覧を再構築
        try:
            if _auto_refresh_lists_if_changed(bpy.context, s):
                changed = True
        except Exception:
            pass
        # IK軸制限のネイティブ→override同期（モード問わず・パネル無し）
        try:
            _ao = bpy.context.active_object
            if _ao is not None and _ao.type == "ARMATURE":
                _sync_ik_overrides(_ao)
        except Exception:
            pass
        if mode in {"RIGID", "JOINT"}:
            any_sel = False
            for it in s.items:
                o = it.obj
                if o is None:
                    # 参照先が消えた項目は選択解除（古い選択を残さない）
                    if it.select:
                        it.select = False
                        changed = True
                    continue
                try:
                    # ビューで実際に選択できる状態（ビューレイヤー内かつ非表示でない）
                    # のみ「選択」とみなす。読めない/非表示は非選択に統一して
                    # リストをビューの可視選択へ確実に一致させる。
                    sel = bool(o.select_get()) and not o.hide_get()
                except Exception:
                    sel = False
                if sel:
                    any_sel = True
                if it.select != sel:
                    it.select = sel
                    changed = True
            try:
                ao = bpy.context.view_layer.objects.active
            except Exception:
                ao = None
            if not any_sel:
                if s.active_index != -1:
                    s.active_index = -1
                    changed = True
            elif ao is not None:
                for i, it in enumerate(s.items):
                    if it.obj is ao:
                        if s.active_index != i:
                            s.active_index = i
                            changed = True
                        break
        elif mode == "BONE":
            # アクティブオブジェクトに依存せず、対象アーマチュアを解決して同期する。
            # （メッシュや剛体を選択中でも一覧とビューのボーン選択がズレないように）
            arm = _pmxe_armature(bpy.context)
            if arm is not None:
                if arm.mode == "EDIT":
                    ebs = arm.data.edit_bones
                    selnames = {b.name for b in ebs if b.select}
                    act = ebs.active
                    actname = act.name if act is not None else None
                    def _parent_of(nm):
                        b = ebs.get(nm)
                        return b.parent.name if (b is not None and b.parent) else ""
                else:
                    # POSE/OBJECTどちらでも pose_bone.select は読める（data.bonesにselectは無い）
                    pbs = arm.pose.bones
                    selnames = {pb.name for pb in pbs if pb.select}
                    act = arm.data.bones.active
                    actname = act.name if act is not None else None
                    def _parent_of(nm):
                        pb = pbs.get(nm)
                        return pb.parent.name if (pb is not None and pb.parent) else ""
                # アクティブボーンが変わったら親ボーン欄に現在の親を表示
                if actname != _last_pmxe_active:
                    _last_pmxe_active = actname
                    if actname is not None:
                        _par = _parent_of(actname)
                        if s.pmxe_parent_pick != _par:
                            # 表示のための書き込み（欄を変えると親を付け替えるので、その間は止める）
                            _PARENT_PICK_QUIET[0] = True
                            try:
                                s.pmxe_parent_pick = _par
                            finally:
                                _PARENT_PICK_QUIET[0] = False
                            changed = True
                # ビュー→一覧：選択フラグを常時同期（残留・取りこぼしを防ぐ）
                for it in s.pmxe_bones:
                    v = it.name in selnames
                    if it.select != v:
                        it.select = v
                        changed = True
                if not selnames:
                    if s.pmxe_bone_index != -1:
                        s.pmxe_bone_index = -1
                        changed = True
                elif actname is not None:
                    idx = s.pmxe_bones.find(actname)
                    if idx >= 0 and s.pmxe_bone_index != idx:
                        s.pmxe_bone_index = idx
                        changed = True
        if getattr(s, "live_multi_edit", False) and mode in {"RIGID", "JOINT", "BONE"}:
            _live_multi_edit_tick(bpy.context, s, mode)
    except Exception:
        pass
    finally:
        _syncing = False
    if changed:
        try:
            _tag_redraw_view3d()
        except Exception:
            pass
    return 0.2


def _ensure_live_timer():
    """ライブ同期タイマーが未登録なら登録し直す（自己修復）。
    何らかの理由でタイマーが解除されても、ファイルを開いた時や
    一覧の更新時にここで復活させる。"""
    try:
        if not bpy.app.timers.is_registered(_live_timer):
            bpy.app.timers.register(_live_timer, first_interval=0.1)
    except Exception:
        pass


@bpy.app.handlers.persistent
def _on_load_post_ensure_timer(*args):
    """ファイルを開いた直後にライブ同期タイマーを確実に稼働させる。"""
    _ensure_live_timer()


def _live_sync_update(self, context):
    if self.live_sync:
        if not bpy.app.timers.is_registered(_live_timer):
            bpy.app.timers.register(_live_timer, first_interval=0.1)
        # 有効化直後にビュー→リストを1回同期
        global _syncing
        if not _syncing:
            _syncing = True
            try:
                for it in self.items:
                    if it.obj is not None:
                        try:
                            it.select = it.obj.select_get()
                        except Exception:
                            pass
            finally:
                _syncing = False
        _tag_redraw_view3d()


_overlap_colored = set()


def _world_aabb(o, mw=None):
    """オブジェクトのワールド空間AABB (min,max) を bound_box から求める。"""
    if mw is None:
        mw = o.matrix_world
    cs = [mw @ Vector(c) for c in o.bound_box]
    xs = [c.x for c in cs]; ys = [c.y for c in cs]; zs = [c.z for c in cs]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _aabb_overlap(a, b):
    (aminx, aminy, aminz), (amaxx, amaxy, amaxz) = a
    (bminx, bminy, bminz), (bmaxx, bmaxy, bmaxz) = b
    return (aminx <= bmaxx and amaxx >= bminx and
            aminy <= bmaxy and amaxy >= bminy and
            aminz <= bmaxz and amaxz >= bminz)


def _world_verts(o, mw=None):
    """剛体メッシュの頂点をワールド座標で返す（実ポリゴン形状での判定用）。"""
    me = o.data
    if me is None or len(me.vertices) == 0:
        return []
    if mw is None:
        mw = o.matrix_world
    return [mw @ v.co for v in me.vertices]


def _collides(a, b):
    """MMDの非衝突グループを考慮し、物理的に衝突し得る組かどうか。"""
    am = a.mmd_rigid.collision_group_mask
    bm = b.mmd_rigid.collision_group_mask
    ag = a.mmd_rigid.collision_group_number
    bg = b.mmd_rigid.collision_group_number
    return (not am[bg]) and (not bm[ag])


def _gjk_support(verts, d):
    best = verts[0]
    bd = best.dot(d)
    for v in verts:
        dd = v.dot(d)
        if dd > bd:
            bd = dd
            best = v
    return best


def _gjk_perp(v):
    p = v.cross(Vector((1.0, 0.0, 0.0)))
    if p.length_squared < 1e-18:
        p = v.cross(Vector((0.0, 1.0, 0.0)))
    return p


def _gjk_same(d, ao):
    return d.dot(ao) > 0.0


def _gjk_simplex(points):
    if len(points) == 2:
        a, b = points[1], points[0]
        ab = b - a
        ao = -a
        if _gjk_same(ab, ao):
            nd = ab.cross(ao).cross(ab)
            return [b, a], (nd if nd.length_squared > 1e-18 else _gjk_perp(ab))
        return [a], ao
    if len(points) == 3:
        a, b, c = points[2], points[1], points[0]
        ab = b - a
        ac = c - a
        ao = -a
        abc = ab.cross(ac)
        if _gjk_same(abc.cross(ac), ao):
            if _gjk_same(ac, ao):
                return [c, a], ac.cross(ao).cross(ac)
            return _gjk_simplex([b, a])
        if _gjk_same(ab.cross(abc), ao):
            return _gjk_simplex([b, a])
        if _gjk_same(abc, ao):
            return [c, b, a], abc
        return [b, c, a], -abc
    a, b, c, dd = points[3], points[2], points[1], points[0]
    ao = -a
    ab = b - a
    ac = c - a
    ad = dd - a
    abc = ab.cross(ac)
    acd = ac.cross(ad)
    adb = ad.cross(ab)
    if _gjk_same(abc, ao):
        return _gjk_simplex([c, b, a])
    if _gjk_same(acd, ao):
        return _gjk_simplex([dd, c, a])
    if _gjk_same(adb, ao):
        return _gjk_simplex([b, dd, a])
    return True


def _gjk_intersect(va, vb):
    """凸メッシュ頂点集合A,Bの交差判定（GJK）。実ポリゴンの当たりで判定する。"""
    if not va or not vb:
        return False

    def sup(direction):
        return _gjk_support(va, direction) - _gjk_support(vb, -direction)

    a = sup(Vector((1.0, 0.0, 0.0)))
    simplex = [a]
    d = -a
    for _ in range(48):
        if d.dot(d) < 1e-18:
            return True
        a = sup(d)
        if a.dot(d) < 0.0:
            return False
        simplex.append(a)
        r = _gjk_simplex(simplex)
        if r is True:
            return True
        simplex, d = r
    return True


def _compute_overlaps(context):
    """表示中の剛体同士の重なりを、実メッシュ(ポリゴン)の凸交差で検出する。"""
    s = context.scene.mmd_pbe
    # 表示中の剛体すべてを対象に取る（ボーン追従の基礎剛体も衝突相手として含める）。
    # 重力バランサーのおもり（どれとも当たらない計算用の剛体）は、体の中に置かれるので数えない
    rigids = [o for o in context.scene.objects
              if _mmd_type(o) == "RIGID_BODY" and not o.hide_get()
              and not o.get("mmd_pbe_balancer")]
    if s.overlap_checked_only:
        checked = {it.obj for it in s.items if it.select and it.obj}
        rigids = [o for o in rigids if o in checked]
    # 物理シミュレートや親子付け反映後の現在位置で判定するため評価済みdepsgraphを使う
    deps = context.evaluated_depsgraph_get()
    data = []
    for o in rigids:
        mw = o.evaluated_get(deps).matrix_world
        data.append((o, o.mmd_rigid.type, _world_aabb(o, mw), _world_verts(o, mw)))

    def model_of(o):
        while o is not None and _mmd_type(o) != "ROOT":
            o = o.parent
        return o

    models = {o: model_of(o) for o in rigids}
    over = set()
    blue = set()
    n = len(data)
    collide_only = s.overlap_collide_only
    for i in range(n):
        oi, ti, ai, vi = data[i]
        if not vi:
            continue
        for j in range(i + 1, n):
            oj, tj, aj, vj = data[j]
            if not vj:
                continue
            # 両方ボーン追従(type 0)同士は物理衝突しないのでスルー
            if ti == "0" and tj == "0":
                continue
            # 別のモデルの剛体とは物理で当たらない（同じ場所に読み込んだ参考モデルを赤にしない）
            if models[oi] is not models[oj]:
                continue
            if not _aabb_overlap(ai, aj):       # 広域: AABBで高速除外
                continue
            if collide_only and not _collides(oi, oj):
                continue
            if _gjk_intersect(vi, vj):          # 詳細: 実ポリゴンの凸交差(GJK)
                # 赤表示は「物理」(1)と「物理＋ボーン位置合わせ」(2)のみ。
                if ti in ("1", "2"):
                    over.add(oi.name)
                if tj in ("1", "2"):
                    over.add(oj.name)
                # 赤い物理剛体と干渉している基礎剛体(0)は青に。
                # (0-0ペアは除外済みなので、0が絡む交差の相手は必ず1/2)
                if ti == "0":
                    blue.add(oi.name)
                if tj == "0":
                    blue.add(oj.name)
    return over, blue, rigids


def _apply_overlap_colors(context):
    global _overlap_colored
    over, blue, rigids = _compute_overlaps(context)
    for o in rigids:
        if o.name in over:
            o.color = (1.0, 0.0, 0.0, 1.0)        # 赤: 干渉している物理剛体
        elif o.name in blue:
            o.color = (0.15, 0.4, 1.0, 1.0)       # 青: 物理剛体と干渉している基礎剛体
        else:
            o.color = (1.0, 1.0, 1.0, 1.0)
    # 直前に色付けして今回対象外になったものを白へ戻す
    colored = over | blue
    for nm in _overlap_colored - colored:
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.color = (1.0, 1.0, 1.0, 1.0)
    _overlap_colored = set(colored)
    return len(over)


def _overlap_timer():
    try:
        s = bpy.context.scene.mmd_pbe
    except Exception:
        return None
    if not s.overlap_check:
        return None
    try:
        _apply_overlap_colors(bpy.context)
        _tag_redraw_view3d()
    except Exception:
        pass
    return s.overlap_interval


def _overlap_clear():
    global _overlap_colored
    for nm in _overlap_colored:
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.color = (1.0, 1.0, 1.0, 1.0)
    _overlap_colored = set()


def _overlap_update(self, context):
    if self.overlap_check:
        if not bpy.app.timers.is_registered(_overlap_timer):
            bpy.app.timers.register(_overlap_timer, first_interval=0.05)
        # ビューのカラー表示を「オブジェクト」に切替（見やすさのため）
        try:
            for area in context.screen.areas:
                if area.type == "VIEW_3D":
                    for sp in area.spaces:
                        if sp.type == "VIEW_3D":
                            sp.shading.color_type = "OBJECT"
        except Exception:
            pass
    else:
        _overlap_clear()
        _tag_redraw_view3d()


def _grad_items(self, context):
    if context.scene.mmd_pbe.list_mode == "RIGID":
        return [
            ("mass", "質量", ""),
            ("friction", "摩擦", ""),
            ("restitution", "反発", ""),
            ("linear_damping", "移動減衰", ""),
            ("angular_damping", "回転減衰", ""),
        ]
    return [
        ("spring_lin_x", "バネ移動X", ""), ("spring_lin_y", "バネ移動Y", ""),
        ("spring_lin_z", "バネ移動Z", ""),
        ("spring_ang_x", "バネ回転X", ""), ("spring_ang_y", "バネ回転Y", ""),
        ("spring_ang_z", "バネ回転Z", ""),
    ]


def _grad_targets(context):
    """グラデーション対象を順序リスト優先で返す（無ければチェック順）。"""
    s = context.scene.mmd_pbe
    mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
    objs = [ci.obj for ci in s.con_items if ci.obj is not None and _mmd_type(ci.obj) == mt]
    if not objs:
        objs = [it.obj for it in s.items
                if it.select and it.obj is not None and _mmd_type(it.obj) == mt]
    return objs


def _grad_set_value(o, param, value):
    if _mmd_type(o) == "RIGID_BODY":
        rb = o.rigid_body
        if rb is None:
            return False
        if param == "mass":
            rb.mass = max(0.0, value)
        elif param == "friction":
            rb.friction = value
        elif param == "restitution":
            rb.restitution = value
        elif param == "linear_damping":
            rb.linear_damping = _clamp_damp(value)
        elif param == "angular_damping":
            rb.angular_damping = _clamp_damp(value)
        return True
    # JOINT: バネ。格納は (x,z,y) なので MMD軸→格納でインデックス変換
    mj = o.mmd_joint
    axis = {"x": 0, "y": 2, "z": 1}  # MMD軸 -> 格納インデックス
    if param.startswith("spring_lin_"):
        v = list(mj.spring_linear)
        v[axis[param[-1]]] = max(0.0, value)
        mj.spring_linear = v
    elif param.startswith("spring_ang_"):
        v = list(mj.spring_angular)
        v[axis[param[-1]]] = max(0.0, value)
        mj.spring_angular = v
    return True


def _grad_shared_joint(o, t, s):
    """ジョイントへ、自動物理と同じ値（根元→末端）を入れる。種類は「ジョイントの数値（種類ごと）」で選んだもの。
    回転制限・移動制限・バネは、それぞれのチェック（ap_grad_ang / lin / spring）がオンのときだけ変える。"""
    from . import autophys as _A
    rbc = o.rigid_body_constraint
    mj = o.mmd_joint
    rev = rbc is not None and _A._ap_is_reverse(o)
    if rev:
        _A._ap_mirror_joint_limits(rbc)      # 逆ジョイントは元の向きで入れてから戻す
    alo, ahi, llo, lhi, spl, spa = _A._ap_joint_grad_values(s, s.ap_joint_edit, t)
    if s.ap_grad_ang and rbc is not None:
        au = (-alo[0], -alo[2], -alo[1])
        al = (-ahi[0], -ahi[2], -ahi[1])
        rbc.limit_ang_x_lower, rbc.limit_ang_y_lower, rbc.limit_ang_z_lower = al
        rbc.limit_ang_x_upper, rbc.limit_ang_y_upper, rbc.limit_ang_z_upper = au
    if s.ap_grad_lin and rbc is not None:
        lo, hi = _mmd_xzy(llo), _mmd_xzy(lhi)
        rbc.limit_lin_x_lower, rbc.limit_lin_y_lower, rbc.limit_lin_z_lower = lo
        rbc.limit_lin_x_upper, rbc.limit_lin_y_upper, rbc.limit_lin_z_upper = hi
    if s.ap_grad_spring:
        mj.spring_linear = _mmd_xzy([max(0.0, v) for v in spl])
        mj.spring_angular = _mmd_xzy([max(0.0, v) for v in spa])
    if rev:
        _A._ap_mirror_joint_limits(rbc)
    return True


def _grad_shared_apply(context, objs):
    """順序リストのグラデーション。自動物理の「数値」と同じ値を使い、先頭=根元〜末尾=末端で補間する。
    プリセットは自動物理と共有（選ぶと数値が読み込まれる）。"""
    from . import autophys as _A
    s = context.scene.mmd_pbe
    n = len(objs)
    for i, o in enumerate(objs):
        t = 0.0 if n == 1 else i / (n - 1)
        if _mmd_type(o) == "RIGID_BODY":
            _A._ap_grad_rigid(o, t, s)
        elif _mmd_type(o) == "JOINT":
            _grad_shared_joint(o, t, s)
    _le_resync(context)
    return n


def _grad_apply(context):
    return _grad_shared_apply(context, _grad_targets(context))


def _grad_update(self, context):
    if self.grad_live:
        try:
            _grad_apply(context)
        except Exception:
            pass


def _grad_disp_name(o):
    """剛体/ジョイントのMMD名（無ければオブジェクト名）を返す。"""
    mt = _mmd_type(o)
    try:
        if mt == "RIGID_BODY":
            return o.mmd_rigid.name_j or o.name
        if mt == "JOINT":
            return o.mmd_joint.name_j or o.name
    except Exception:
        pass
    return o.name


def _natural_key(name):
    """数値混じりの名前を自然順で並べるためのキー（例: 髪_2 < 髪_10）。"""
    import re
    parts = re.split(r"(\d+)", name or "")
    key = []
    for p in parts:
        if p.isdigit():
            key.append((1, int(p), ""))
        elif p:
            key.append((0, 0, p))
    return key


def _grad_selected_sorted(context):
    """チェック／ビュー選択された対象を名前順（自然順）で返す。"""
    s = context.scene.mmd_pbe
    mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
    sel = set(context.selected_objects)
    objs = []
    seen = set()
    for it in s.items:
        o = it.obj
        if o is None or o in seen or _mmd_type(o) != mt:
            continue
        if it.select or o in sel:
            objs.append(o)
            seen.add(o)
    objs.sort(key=lambda o: _natural_key(_grad_disp_name(o)))
    return objs


def _grad_apply_objs(context, objs):
    return _grad_shared_apply(context, objs)


def _apply_rigid_fields(obj, s, fields, can_size):
    """指定フィールドのみ剛体へ適用。サイズをモード制約でスキップしたら True を返す。"""
    mr = obj.mmd_rigid
    size_skipped = False
    if "TYPE" in fields:
        mr.type = s.rb_type
    if "GROUP" in fields:
        mr.collision_group_number = s.rb_group
    if "MASK" in fields:
        m = list(mr.collision_group_mask)
        for i in range(16):
            if s.mask_mode == "REPLACE":
                m[i] = bool(s.rb_mask[i])
            elif s.mask_mode == "ADD":
                if s.rb_mask[i]:
                    m[i] = True
            else:
                if s.rb_mask[i]:
                    m[i] = False
        mr.collision_group_mask = m
    if "SHAPE" in fields:
        try:
            mr.shape = s.rb_shape
        except Exception:
            pass
    if "SIZE" in fields:
        if can_size:
            try:
                obj.data.clear_geometry()
                sz = [max(0.0, s.rb_size[k]) for k in range(3)]
                if mr.shape == "BOX":
                    mr.size = (sz[0], sz[2], sz[1])
                else:
                    mr.size = sz
            except Exception:
                pass
        else:
            size_skipped = True
    rb = obj.rigid_body
    if rb is not None:
        if "MASS" in fields:
            rb.mass = max(0.0, _apply_num(s.num_op, rb.mass, s.rb_mass))
        if "FRICTION" in fields:
            rb.friction = _apply_num(s.num_op, rb.friction, s.rb_friction)
        if "RESTITUTION" in fields:
            rb.restitution = _apply_num(s.num_op, rb.restitution, s.rb_restitution)
        if "LIN_DAMP" in fields:
            rb.linear_damping = _clamp_damp(_apply_num(s.num_op, rb.linear_damping, s.rb_lin_damp))
        if "ANG_DAMP" in fields:
            rb.angular_damping = _clamp_damp(_apply_num(s.num_op, rb.angular_damping, s.rb_ang_damp))
    return size_skipped


def _apply_joint_fields(obj, s, fields):
    """指定フィールドのみジョイントへ適用（MMD軸変換込み）。rbcが無ければ False を返す。"""
    mj = obj.mmd_joint
    if "SPRING_LIN" in fields:
        cur = _mmd_xzy(mj.spring_linear)
        nv = [max(0.0, _apply_num(s.num_op, cur[i], s.jt_spring_lin[i])) for i in range(3)]
        mj.spring_linear = _mmd_xzy(nv)
    if "SPRING_ANG" in fields:
        cur = _mmd_xzy(mj.spring_angular)
        nv = [max(0.0, _apply_num(s.num_op, cur[i], s.jt_spring_ang[i])) for i in range(3)]
        mj.spring_angular = _mmd_xzy(nv)
    rbc = obj.rigid_body_constraint
    if rbc is None:
        return False
    if "LIMIT_LIN" in fields:
        ll = _mmd_xzy(s.jt_lin_lower)
        lu = _mmd_xzy(s.jt_lin_upper)
        rbc.limit_lin_x_lower, rbc.limit_lin_y_lower, rbc.limit_lin_z_lower = ll
        rbc.limit_lin_x_upper, rbc.limit_lin_y_upper, rbc.limit_lin_z_upper = lu
    if "LIMIT_ANG" in fields:
        fl = s.jt_ang_lower
        fu = s.jt_ang_upper
        au = (-fl[0], -fl[2], -fl[1])
        al = (-fu[0], -fu[2], -fu[1])
        rbc.limit_ang_x_lower, rbc.limit_ang_y_lower, rbc.limit_ang_z_lower = al
        rbc.limit_ang_x_upper, rbc.limit_ang_y_upper, rbc.limit_ang_z_upper = au
    return True


def _post_apply_refresh(context):
    """適用後に表示・依存関係を更新（更新されない問題対策）。"""
    try:
        context.view_layer.update()
    except Exception:
        pass
    _tag_redraw_view3d()


def _side_suffix(name):
    """ボーン名末尾の左右接尾( .L / _R など )を返す。無ければ ''。"""
    m = re.search(r"([._][LR])$", name)
    return m.group(1) if m else ""


# ---------------------------------------------------------------------
# MMD 用の名前 ⇔ Blender の名前（左右の書き方だけを入れ替える）
#   MMD（日本語名）: 先頭に 左／右（左腕）
#   Blender・英語名: 末尾に _L／_R（腕_L）。剛体の左右名の付け方（_sym_force_side）と同じ形
# ---------------------------------------------------------------------
_NC_DUP_RE = re.compile(r"\.\d{3,}$")                 # Blender が付けた重複の印（.001）
_NC_SUFFIX_RE = re.compile(r"^(.+?)[._]([LRlr])$")    # 末尾の左右（.L _L .l _l）


def mmd_name_to_blender(name, sep="_", english=False):
    """MMD 用の名前を Blender の名前へ。先頭の 左／右 を末尾の _L／_R（sep="." なら .L／.R）に。
    左右の無い名前はそのまま。「左」だけの名前（残りが空）もそのまま。
    english=True（英語名の欄から）は、末尾の左右の区切りだけを sep にそろえる"""
    name = name or ""
    if english:
        m = _NC_SUFFIX_RE.match(name)
        return (m.group(1) + sep + m.group(2).upper()) if m else name
    if len(name) > 1 and name[0] in "左右":
        return name[1:] + sep + ("L" if name[0] == "左" else "R")
    return name


def blender_name_to_mmd(name, english=False):
    """Blender の名前を MMD 用の名前へ。末尾の重複の印（.001）は外す。
    日本語名は末尾の _L／_R（.L も可）を先頭の 左／右 に。english=True なら末尾 _L／_R の形にそろえる"""
    name = _NC_DUP_RE.sub("", name or "")
    m = _NC_SUFFIX_RE.match(name)
    if not m:
        return name
    base, sd = m.group(1), m.group(2).upper()
    if english:
        return base + "_" + sd
    return ("左" if sd == "L" else "右") + base


def _side_jp(name):
    """左右の日本語接頭（左/右）を返す。判定できなければ ''。"""
    sd = _name_side(name)
    return "左" if sd == "L" else ("右" if sd == "R" else "")


def _pmxe_armature(context):
    """対象アーマチュアを返す（アクティブ→MMDモデル→任意の順）。"""
    ao = context.active_object
    if ao is not None and ao.type == "ARMATURE":
        return ao
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is not None:
        FnModel = model_mod.FnModel
        root = _find_root(ao) if ao else None
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
        if root is not None:
            a = FnModel.find_armature_object(root)
            if a is not None:
                return a
    return next((o for o in context.scene.objects if o.type == "ARMATURE"), None)


def _pmxe_active_pb(context):
    """対象アーマチュアと「現在の対象ボーン」を返す（編集/ポーズ両対応）。"""
    arm = _pmxe_armature(context)
    if arm is None:
        return None, None
    name = None
    if arm.mode == "EDIT":
        eb = arm.data.edit_bones.active
        if eb is not None:
            name = eb.name
    else:
        if context.active_object is arm and getattr(context, "active_bone", None) is not None:
            name = context.active_bone.name
        elif arm.data.bones.active is not None:
            name = arm.data.bones.active.name
    if name is None:
        return arm, None
    return arm, arm.pose.bones.get(name)


def _pmxe_set_active(arm, name):
    """編集/ポーズ両対応でアクティブボーンを設定。"""
    try:
        if arm.mode == "EDIT":
            eb = arm.data.edit_bones.get(name)
            if eb is not None:
                arm.data.edit_bones.active = eb
        else:
            b = arm.data.bones.get(name)
            if b is not None:
                arm.data.bones.active = b
    except Exception:
        pass


def _pmxe_bone_index_update(self, context):
    """PMXEボーンリストでアクティブ行が変わったら、そのボーンをアクティブ化。"""
    s = context.scene.mmd_pbe
    i = s.pmxe_bone_index
    if not (0 <= i < len(s.pmxe_bones)):
        return
    name = s.pmxe_bones[i].name
    arm = _pmxe_armature(context)
    if arm is None:
        return
    # 有無は _pmxe_set_active がモードに合わせて見る。編集モードで複製したばかりのボーンは
    # data.bones にまだ無いので、data.bones で確かめるとアクティブが前のボーンに残り、
    # 一覧の同期がそのボーンを選び直して 2 本選ばれていた
    _pmxe_set_active(arm, name)
    _tag_redraw_view3d()


def _pmxe_sync_selection(context):
    """リストの選択フラグ → アーマチュアのボーン選択へ反映（編集/ポーズ両対応）。"""
    s = context.scene.mmd_pbe
    arm = _pmxe_armature(context)
    if arm is None:
        return
    sel = {it.name for it in s.pmxe_bones if it.select}
    try:
        if arm.mode == "EDIT":
            for eb in arm.data.edit_bones:
                v = eb.name in sel
                eb.select = v
                eb.select_head = v
                eb.select_tail = v
        else:
            for pb in arm.pose.bones:
                pb.select = pb.name in sel
    except Exception:
        pass
    _tag_redraw_view3d()


def _sync_list_from_view(context):
    """ビュー側の選択 → アドオン一覧の選択フラグへ取り込む（相対選択の要）。
    剛体/ジョイント: オブジェクト選択、ボーン: ポーズ/編集ボーン選択を反映。
    べき等なbool代入のみなので描画中に呼んでも安全。"""
    s = context.scene.mmd_pbe
    mode = s.pmxe_mode
    if mode in {"RIGID", "JOINT"}:
        for it in s.items:
            ob = it.obj
            if ob is not None:
                v = ob.select_get()
                if it.select != v:
                    it.select = v
    elif mode == "BONE":
        arm = _pmxe_armature(context)
        if arm is None:
            return
        if arm.mode == "EDIT":
            ebs = arm.data.edit_bones
            for it in s.pmxe_bones:
                eb = ebs.get(it.name)
                v = bool(eb and eb.select)
                if it.select != v:
                    it.select = v
        elif arm.mode == "POSE":
            pbs = arm.pose.bones
            for it in s.pmxe_bones:
                pb = pbs.get(it.name)
                v = bool(pb and pb.select)
                if it.select != v:
                    it.select = v


_MORPH_COLLS = [
    ("group_morphs", "グループ", "0"),
    ("vertex_morphs", "頂点", "1"),
    ("bone_morphs", "ボーン", "2"),
    ("uv_morphs", "UV", "3"),
    ("material_morphs", "材質", "8"),
]


_PANEL_TO_CAT = {0: "SYSTEM", 1: "EYEBROW", 2: "EYE", 3: "MOUTH", 4: "OTHER"}


_MORPH_TEMPLATE = {
    'xあ': 0, 'xあ２': 0, 'xあ３': 0, 'xあ４': 0, 'xい': 0, 'xい２': 0, 'xい３': 0, 'xい４': 0, 'xい５': 0, 'xう': 0, 'xえ': 0,
    'xお': 0, 'ω□E': 0, '□E': 0, '▲E': 0, 'あE': 0, 'あ２E': 0, 'いE': 0, 'いやだE': 0, 'うE': 0, 'う２E': 0, 'えE': 0,
    'え２E': 0, 'おE': 0, 'なんでE': 0, 'ぺろっE': 0, 'ワE': 0, '歯舌': 0, 'HL移': 1, 'にこり': 1, 'にこり右': 1, 'にこり左': 1,
    'ハ': 1, '上': 1, '上 右': 1, '上 左': 1, '上右': 1, '上左': 1, '下': 1, '下 右': 1, '下 左': 1, '下右': 1, '下左': 1,
    '前': 1, '前右': 1, '前左': 1, '右上': 1, '右下': 1, '困り': 1, '困り右': 1, '困り左': 1, '困る': 1, '困る2': 1, '困る2右': 1,
    '困る2左': 1, '困る右': 1, '困る左': 1, '困る２': 1, '寄せ': 1, '左上': 1, '左下': 1, '平行': 1, '広い': 1, '怒り': 1, '怒り右': 1,
    '怒り左': 1, '怒り２': 1, '悲しい': 1, '悲しい右': 1, '悲しい左': 1, '眉頭': 1, '眉頭 右': 1, '眉頭 左': 1, '眉頭右': 1, '眉頭左': 1,
    '真面目': 1, '真面目右': 1, '真面目左': 1, '真面目２': 1, '短': 1, '粗': 1, '長': 1, '青ざめ': 1, 'きらきら目': 2, 'ぐるぐる目': 2,
    'じと目': 2, 'じと目右': 2, 'じと目左': 2, 'たれ目': 2, 'なごみ': 2, 'なごみ_2': 2, 'なぬ！': 2, 'ねこ目': 2, 'はぁと': 2, 'はぅ': 2,
    'はぅ右': 2, 'はぅ左': 2, 'はちゅ目': 2, 'はちゅ目横潰れ': 2, 'はちゅ目縦潰れ': 2, 'はちゅ目２': 2, 'びっくり': 2, 'びっくり_2': 2,
    'びっくり右': 2, 'びっくり左': 2, 'まばたき': 2, 'まば右': 2, 'まば左': 2, 'ウィンク': 2, 'ウィンク2': 2, 'ウィンク右': 2, 'ウィンク２': 2,
    'ウィンク２右': 2, 'ウルウル目': 2, 'カメラ目': 2, 'カメラ目線': 2, 'キリッ': 2, 'グル目': 2, 'ジト目': 2, 'ハイライトAL': 2, 'ハイライト拡大': 2,
    'ハイライト消': 2, 'ハート目': 2, '下まつ毛上げ': 2, '下まつ毛下げ': 2, '下瞼上げ': 2, '下瞼上げ右': 2, '下瞼上げ左': 2, '光下': 2, '光無し': 2,
    '恐ろしい子！': 2, '悲しい目': 2, '星目': 2, '星目2': 2, '映り込み消': 2, '横潰し': 2, '白目': 2, '目尻_上げ': 2, '目尻_下げ': 2,
    '目尻上げ': 2, '目尻上げ右': 2, '目尻上げ左': 2, '目尻下げ': 2, '目尻下げ右': 2, '目尻下げ左': 2, '目頭_上げ': 2, '目頭_下げ': 2, '瞳2': 2,
    '瞳AL': 2, '瞳_上': 2, '瞳_下': 2, '瞳_右': 2, '瞳_左': 2, '瞳大': 2, '瞳孔大': 2, '瞳孔小': 2, '瞳孔消': 2, '瞳小': 2,
    '瞳細': 2, '瞳縦潰れ': 2, '笑い': 2, '笑い2': 2, '笑い目': 2, '笑い２': 2, '絶望': 2, '縦潰し': 2, '花目': 2, '見開き': 2, '驚き': 2,
    '驚き右': 2, '驚き左': 2, 'ｳｨﾝｸ２右': 2, 'ｷﾘｯ': 2, 'ｷﾘｯ右': 2, 'ｷﾘｯ左': 2, 'ｷﾘｯ２': 2, 'ｺｯﾁﾐﾝﾅ': 2, 'm': 3, 'ω': 3,
    'ω□': 3, '∧': 3, '□': 3, '▲': 3, '▲_2': 3, '△': 3, 'あ': 3, 'あ2': 3, 'ああ': 3, 'あーれー': 3, 'あ２': 3, 'あ３': 3,
    'あ４': 3, 'い': 3, 'い2': 3, 'いい': 3, 'いやだ': 3, 'い２': 3, 'い３': 3, 'い４': 3, 'う': 3, 'う２': 3, 'え': 3, 'え２': 3,
    'お': 3, 'お2': 3, 'がたがた': 3, 'くいしばる': 3, 'てへぺろ': 3, 'てへぺろ_上': 3, 'てへぺろ２': 3, 'なんで': 3, 'にこり口': 3,
    'にたり': 3, 'にっこり': 3, 'にひひ': 3, 'にひひ_2': 3, 'にやり': 3, 'にやり2': 3, 'にやり右': 3, 'にやり左': 3, 'にやり２': 3,
    'ぷくー': 3, 'ぷくー右': 3, 'ぷくー左': 3, 'へへへ': 3, 'ぺろっ': 3, 'ぺろっ２': 3, 'ほ': 3, 'む': 3, 'むふふ': 3, 'ん': 3, 'ん右': 3,
    'ん左': 3, 'ハンサム': 3, 'ムッ': 3, 'ムッ_2': 3, 'ライン短': 3, 'ワ': 3, '一文字': 3, '口わらい': 3, '口わらい2': 3, '口下': 3,
    '口小': 3, '口小右': 3, '口小左': 3, '口横広げ': 3, '口横広げ 右': 3, '口横広げ 左': 3, '口横広げ\u3000右': 3, '口横広げ\u3000左': 3,
    '口横広げ右': 3, '口横広げ左': 3, '口横狭い': 3, '口横縮小': 3, '口横縮小\u3000右': 3, '口横縮小\u3000左': 3, '口角上げ': 3,
    '口角上げ\u3000右': 3, '口角上げ\u3000左': 3, '口角上げ右': 3, '口角上げ左': 3, '口角下げ': 3, '口角下げ 右': 3, '口角下げ 左': 3,
    '口角下げ\u3000右': 3, '口角下げ\u3000左': 3, '口角下げ右': 3, '口角下げ左': 3, '叫び': 3, '叫ぶ': 3, '右口角上げ': 3, '右口角下げ': 3,
    '大笑い': 3, '左口角上げ': 3, '左口角下げ': 3, '微笑み': 3, '横伸ばし': 3, '歯消し': 3, '歯無し上': 3, '歯無し下': 3, '笑い口': 3, '結ぶ': 3,
    '舌ぺろ': 3, '舌先細': 3, '舌細': 3, 'AL_ON': 4, 'AL未使用': 4, 'B消': 4, 'Excited!': 4, 'Eye2': 4, 'Eye3': 4,
    'HL': 4, 'HLchange': 4, 'HL消': 4, 'HL消１': 4, 'HL消２': 4, 'HL２': 4, 'Hairshadow消': 4, 'K': 4, 'LightBS': 4,
    'LightBlink': 4, 'LightDuty': 4, 'LightMin': 4, 'LightOff': 4, 'LightUp': 4, 'LightUpE': 4, 'NS C': 4,
    'WNS': 4, 'WNS C': 4, 'glasses black': 4, 'glasses on': 4, 'spa消': 4, 'spa消える': 4, 'toon深まる': 4,
    'toon白くなる': 4, 'toon調整': 4, 'toon調整-': 4, 'お団子': 4, 'がーん': 4, 'どんより': 4, 'みっぱい': 4, 'ティアラ消': 4, 'メガネ': 4,
    '下睫毛消': 4, '光方向change': 4, '全灰モード': 4, '全白モード': 4, '全黒モード': 4, '右手グー': 4, '右手グー２': 4, '右指を広げて': 4,
    '夕モード': 4, '夜モード': 4, '左手グー': 4, '左手グー２': 4, '左指を広げて': 4, '怒り+右': 4, '怒り+左': 4, '歯無し': 4, '汗': 4,
    '汗 右': 4, '汗 左': 4, '消えて': 4, '涙': 4, '涙2': 4, '涙2伸び': 4, '涙3': 4, '照れ': 4, '照れ消': 4, '照れ２': 4, '犬歯': 4,
    '眼鏡': 4, '眼鏡ef1': 4, '瞳1off': 4, '瞳2off': 4, '縞パン': 4, '赤み': 4, '赤み2': 4, '赤面': 4, '赤面２': 4, '赤面３': 4,
    '輪郭': 4, '輪郭線が消えて': 4, '青ざめる': 4, '頬染め': 4, '髪影消': 4, '髮影消': 4, '！右': 4, '！左': 4,
}


_BONE_FRAME_TEMPLATE = [
    ('センター', ['センター', 'グルーブ', '腰']),
    ('ＩＫ', ['左足IK親', '左足ＩＫ', '右足IK親', '右足ＩＫ', '左つま先ＩＫ', '右つま先ＩＫ']),
    ('体(上)', ['上半身', '上半身2', '首', '頭', '左目', '右目', '両目', '舌１', '舌２', '舌３']),
    ('髪', []),
    ('腕', ['左肩P', '左肩', '左腕', '左腕捩', '左ひじ', '左手捩', '左手首', '左ダミー', '右肩P', '右肩', '右腕', '右腕捩', '右ひじ', '右手捩', '右手首', '右ダミー']),
    ('指', ['左親指０', '左親指１', '左親指２', '左人指１', '左人指２', '左人指３', '左中指１', '左中指２', '左中指３', '左薬指１', '左薬指２', '左薬指３', '左小指１', '左小指２', '左小指３', '右親指０', '右親指１', '右親指２', '右人指１', '右人指２', '右人指３', '右中指１', '右中指２', '右中指３', '右薬指１', '右薬指２', '右薬指３', '右小指１', '右小指２', '右小指３']),
    ('体(下)', ['下半身']),
    ('足', ['左足', '左ひざ', '左足首', '左足D', '左ひざD', '左足首D', '左足先EX', '右足', '右ひざ', '右足首', '右足D', '右ひざD', '右足首D', '右足先EX']),
    ('その他', []),
]


def _parse_bone_frame_csv(path):
    """PMXE出力CSV(PmxNode/PmxNodeItem)を解析して [(枠名,[ボーン名...]),...] を返す。
    Root/表情は除外。失敗時は None。"""
    import csv
    import os
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
    except Exception:
        return None
    order = []
    items = {}
    for r in rows:
        if not r:
            continue
        tag = r[0].strip()
        if tag == "PmxNode" and len(r) >= 2:
            nm = r[1]
            if nm not in ("Root", "表情") and nm not in items:
                order.append(nm)
                items[nm] = []
        elif tag == "PmxNodeItem" and len(r) >= 4:
            frame, tgt, name = r[1], r[2].strip(), r[3]
            if tgt == "0" and frame in items:
                items[frame].append(name)
    if not order:
        return None
    return [(nm, items[nm]) for nm in order]


def _frame_bones_to_group(arm, frame_name, bone_names, leave=()):
    """表示枠へ登録したボーンを、同じ名前のボーングループ（ボーンコレクション）にも入れる。

    グループが無ければ作る。leave に枠名を渡すと、その名前のグループからは外す
    （ボーンを別の枠へ移したとき用。枠と同じ名前のグループだけが対象で、ほかのグループは触らない）。
    グループに色が決めてあれば（ボーングループ管理アドオンの bgm_color）、入れたボーンにも同じ色を付ける。
    新しく入れた数を返す。"""
    if arm is None or getattr(arm, "type", "") != "ARMATURE" or not frame_name:
        return 0
    data = arm.data
    if not hasattr(data, "collections_all"):
        return 0                       # ボーンコレクションの無い版
    # 編集モード中は編集ボーンで割り当てる
    src = data.edit_bones if arm.mode == "EDIT" else data.bones
    bc = data.collections_all.get(frame_name)
    if bc is None:
        try:
            bc = data.collections.new(frame_name)
        except Exception:
            return 0
    if not getattr(bc, "is_editable", True):
        return 0
    palette = bc.get("bgm_color")
    custom = bc.get("bgm_custom_color")
    n = 0
    for nm in bone_names:
        b = src.get(nm)
        if b is None:
            continue
        try:
            if bc.assign(b):
                n += 1
        except Exception:
            continue
        if palette:
            try:
                if str(palette) == "CUSTOM" and custom is not None:
                    rgb = tuple(custom)[:3]
                    b.color.palette = "CUSTOM"
                    b.color.custom.normal = rgb
                    b.color.custom.select = tuple(min(1.0, c + (1.0 - c) * 0.35) for c in rgb)
                    b.color.custom.active = tuple(min(1.0, c + (1.0 - c) * 0.6) for c in rgb)
                elif str(palette) != "CUSTOM":
                    b.color.palette = str(palette)
            except Exception:
                pass
    for old in leave:
        if not old or old == frame_name:
            continue
        oc = data.collections_all.get(old)
        if oc is None or not getattr(oc, "is_editable", True):
            continue
        for nm in bone_names:
            b = src.get(nm)
            if b is not None:
                try:
                    oc.unassign(b)
                except Exception:
                    pass
    return n


def _link_obj_to_group_collections(o, grp):
    """オブジェクト o を、グループempty grp と同じコレクション集合へリンクし直す
    （grpに無いコレクションからは外す）。剛体/ジョイントの格納先を統一する。"""
    if grp is None or o is None:
        return
    target = list(grp.users_collection)
    if not target:
        return
    for c in target:
        if o.name not in c.objects:
            try:
                c.objects.link(o)
            except Exception:
                pass
    # 剛体ワールドの入れ物（RigidBodyWorld / RigidBodyConstraints）からは外さない。
    # 外すと、その剛体・ジョイントは Blender 内の物理演算に参加しなくなる。
    keep = set()
    for sc in bpy.data.scenes:
        rbw = sc.rigidbody_world
        if rbw is not None:
            if rbw.collection is not None:
                keep.add(rbw.collection)
            if rbw.constraints is not None:
                keep.add(rbw.constraints)
    for c in list(o.users_collection):
        if c not in target and c not in keep:
            try:
                c.objects.unlink(o)
            except Exception:
                pass


def _pmxe_root(context):
    """PMXEの対象MMDルートを返す。"""
    obj = context.active_object
    root = _find_root(obj) if obj else None
    if root is not None:
        return root
    for o in context.scene.objects:
        if _mmd_type(o) == "ROOT":
            return o


def _pmxe_model_root(context):
    """中身（メッシュ/剛体/Joint）のあるMMDルートを優先して返す。
    空のROOTが複数ある場合の取り違えを防ぐ。"""
    obj = context.active_object
    root = _find_root(obj) if obj else None
    def _has_content(r):
        if r is None:
            return False
        if _model_meshes(r):
            return True
        return any(_mmd_type(d) in ("RIGID_BODY", "JOINT")
                   for d in _iter_descendants(r))
    if _has_content(root):
        return root
    best = None
    best_n = -1
    for o in context.scene.objects:
        if _mmd_type(o) != "ROOT":
            continue
        n = len(_model_meshes(o)) + sum(
            1 for d in _iter_descendants(o)
            if _mmd_type(d) in ("RIGID_BODY", "JOINT"))
        if n > best_n:
            best_n = n
            best = o
    if best is not None and best_n > 0:
        return best
    return root


def _model_name_get(self):
    r = _pmxe_model_root(bpy.context)
    return r.mmd_root.name if r is not None else ""


def _model_name_set(self, value):
    r = _pmxe_model_root(bpy.context)
    if r is not None:
        r.mmd_root.name = value


def _model_name_e_get(self):
    r = _pmxe_model_root(bpy.context)
    return r.mmd_root.name_e if r is not None else ""


def _model_name_e_set(self, value):
    r = _pmxe_model_root(bpy.context)
    if r is not None:
        r.mmd_root.name_e = value


def _model_comment_get(self):
    r = _pmxe_model_root(bpy.context)
    if r is None:
        return ""
    t = r.mmd_root.comment_text
    if t and t in bpy.data.texts:
        return bpy.data.texts[t].as_string()
    return ""


def _model_comment_set(self, value):
    r = _pmxe_model_root(bpy.context)
    if r is None:
        return
    mr = r.mmd_root
    t = mr.comment_text
    if not t or t not in bpy.data.texts:
        txt = bpy.data.texts.new(name=(r.name or "model") + "_comment")
        mr.comment_text = txt.name
        t = txt.name
    bpy.data.texts[t].from_string(value or "")
    return None


def _morph_coll_by_type(root, mtype):
    return getattr(root.mmd_root, mtype, None)


def _active_morph_item(context):
    """アクティブなモーフ（コレクション名, モーフ）を返す。"""
    s = context.scene.mmd_pbe
    i = s.pmxe_morph_index
    if not (0 <= i < len(s.pmxe_morphs)):
        return None, None
    it = s.pmxe_morphs[i]
    root = _pmxe_root(context)
    if root is None:
        return None, None
    coll = _morph_coll_by_type(root, it.mtype)
    if coll is None:
        return None, None
    m = coll.get(it.name)
    return it.mtype, m


def _bm_set_active(context):
    """アクティブなボーンモーフを mmd_root 側のアクティブに設定し
    (root, armature, index) を返す。ボーンモーフでなければ arm=None。"""
    root = _pmxe_root(context)
    if root is None:
        return None, None, -1
    mtype, m = _active_morph_item(context)
    if mtype != "bone_morphs" or m is None:
        return root, None, -1
    idx = root.mmd_root.bone_morphs.find(m.name)
    if idx < 0:
        return root, None, -1
    root.mmd_root.active_morph_type = "bone_morphs"
    root.mmd_root.active_morph = idx
    arm = _pmxe_armature(context)
    return root, arm, idx


def _pmxe_morph_index_update(self, context):
    """モーフリストのアクティブ行 → mmd_root の active_morph を同期。"""
    s = context.scene.mmd_pbe
    i = s.pmxe_morph_index
    if not (0 <= i < len(s.pmxe_morphs)):
        return
    it = s.pmxe_morphs[i]
    root = _pmxe_root(context)
    if root is None:
        return
    mr = root.mmd_root
    coll = _morph_coll_by_type(root, it.mtype)
    if coll is None:
        return
    idx = coll.find(it.name)
    if idx < 0:
        return
    try:
        mr.active_morph_type = it.mtype
        mr.active_morph = idx
    except Exception:
        pass


def _facial_frame(root):
    """モーフ用の表示枠（表情フレーム）を返す。なければNone。"""
    if root is None:
        return None
    frames = root.mmd_root.display_item_frames
    for f in frames:
        if f.name in ("表情", "Facial"):
            return f
    # 特殊フレームでRoot以外を表情とみなす
    specials = [f for f in frames if getattr(f, "is_special", False)]
    for f in specials:
        if f.name not in ("Root", "ルート", "root"):
            return f
    return specials[1] if len(specials) > 1 else None


_MORPH_ORDER_KEY = "mmd_pbe_morph_order"


def _morph_order_capture(root):
    """現在の mmd_root 側のモーフ並びを (mtype, name) の列として返す。
    表情表示枠に載っているものは枠の順を優先し、枠に無いもの（SYSTEM等）は
    各コレクションの順で後ろに足す。"""
    if root is None:
        return []
    mr = root.mmd_root
    ordered = []
    seen = set()
    frame = _facial_frame(root)
    if frame is not None:
        for d in frame.data:
            if getattr(d, "type", "") != "MORPH":
                continue
            mt = d.morph_type
            coll = getattr(mr, mt, None)
            if coll is None or coll.find(d.name) < 0:
                continue
            k = (mt, d.name)
            if k not in seen:
                seen.add(k)
                ordered.append(k)
    for mtype, _l, _p in _MORPH_COLLS:
        coll = getattr(mr, mtype, None)
        if not coll:
            continue
        for m in coll:
            k = (mtype, m.name)
            if k not in seen:
                seen.add(k)
                ordered.append(k)
    return ordered


def _morph_order_save(root, ordered=None):
    """モーフの並び順を root のカスタムプロパティへ保存する。

    mmd_tools の再バインドや「表情枠の一括読み込み」はコレクション順／表示枠を
    作り直してしまい、アドオンで並べ替えた順序が失われる。コレクションには
    種別をまたいだ並びを保存できず、表示枠は不可視(SYSTEM)モーフを持てないので、
    どちらにも残らない「種別混在の完全な並び」をここに控えておく。
    .blend に保存されるので、ファイルを開き直しても残る。"""
    if root is None:
        return 0
    if ordered is None:
        ordered = _morph_order_capture(root)
    try:
        root[_MORPH_ORDER_KEY] = "\n".join("%s|%s" % (mt, nm) for mt, nm in ordered)
    except Exception:
        return 0
    return len(ordered)


def _morph_order_load(root):
    """保存してあるモーフの並び順を (mtype, name) の列で返す。無ければ空。"""
    if root is None:
        return []
    raw = root.get(_MORPH_ORDER_KEY)
    if not raw:
        return []
    out = []
    for line in str(raw).split("\n"):
        if "|" not in line:
            continue
        mt, nm = line.split("|", 1)
        if mt and nm:
            out.append((mt, nm))
    return out


def _morph_order_resolved(root):
    """実際に一覧へ並べるべき (mtype, name) の列を返す。

    保存済みの順を土台にし、そこに無い（＝あとから増えた）モーフは
    表情枠→コレクションの順で後ろへ足す。削除済みのものは落とす。"""
    if root is None:
        return []
    mr = root.mmd_root
    ordered = []
    seen = set()
    for mt, nm in _morph_order_load(root):
        coll = getattr(mr, mt, None)
        if coll is None or coll.find(nm) < 0:
            continue
        k = (mt, nm)
        if k not in seen:
            seen.add(k)
            ordered.append(k)
    for k in _morph_order_capture(root):
        if k not in seen:
            seen.add(k)
            ordered.append(k)
    return ordered


def _morph_order_apply(root, ordered=None):
    """保存済みの並び順を mmd_root 側（各コレクション順＋表情表示枠）へ戻す。
    (並べ替えた数, 表示枠へ入れた数) を返す。"""
    if root is None:
        return (0, 0)
    if ordered is None:
        ordered = _morph_order_resolved(root)
    if not ordered:
        return (0, 0)
    mr = root.mmd_root
    moved = 0
    for mtype, _l, _p in _MORPH_COLLS:
        coll = getattr(mr, mtype, None)
        if not coll or len(coll) == 0:
            continue
        desired = [nm for mt, nm in ordered if mt == mtype]
        moved += _reorder_collection_to(coll, desired)
    framed = _sync_morphs_to_display_frame(root, [(nm, mt) for mt, nm in ordered])
    return (moved, framed)


def _register_unbound_morphs(root):
    """mmd_tools でバインドしていないモデルでも、メッシュのシェイプキーと
    UVモーフ用頂点グループを mmd_root のモーフコレクションへ登録する。

    mmd_tools は FnMorph.load_morphs() をバインド時にしか呼ばないので、
    未バインドのモデルでは頂点モーフ／UVモーフが mmd_root に載らず、
    アドオンの一覧にも出てこない。登録だけ行い、バインドはしない。
    追加された件数を返す。"""
    if root is None:
        return 0
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is None:
        return 0
    mr = root.mmd_root
    before = sum(len(getattr(mr, mt, ())) for mt, _l, _p in _MORPH_COLLS)
    try:
        import importlib
        base = model_mod.__name__.rsplit(".core.model", 1)[0]
        FnMorph = importlib.import_module(base + ".core.morph").FnMorph
        FnMorph.load_morphs(model_mod.Model(root))
    except Exception:
        return 0
    after = sum(len(getattr(mr, mt, ())) for mt, _l, _p in _MORPH_COLLS)
    return max(0, after - before)


def _sync_morphs_to_display_frame(root, ordered):
    """表情表示枠の中身を ordered（(name, mtype) の列）で作り直す。
    mmd_toolsはこの表示枠順をモーフのエクスポート順として優先する。
    カテゴリが SYSTEM（不可視/パネル0）のモーフは表示枠に登録しない。"""
    frame = _facial_frame(root)
    if frame is None:
        return 0
    mr = root.mmd_root
    data = frame.data
    try:
        data.clear()
    except Exception:
        while len(data):
            data.remove(0)
    cnt = 0
    for name, mtype in ordered:
        coll = getattr(mr, mtype, None)
        if coll is not None:
            idx = coll.find(name)
            if idx >= 0 and getattr(coll[idx], "category", "OTHER") == "SYSTEM":
                continue  # 不可視モーフは表示枠へ入れない
        try:
            it = data.add()
            it.type = "MORPH"
            it.morph_type = mtype
            it.name = name
            cnt += 1
        except Exception:
            pass
    return cnt


def _model_morph_slider(root):
    """mmd_tools のモーフスライダー(_MorphSlider)を返す。失敗時 None。"""
    try:
        from bl_ext.blender_org.mmd_tools.core.model import Model
        return Model(root).morph_slider
    except Exception:
        return None


def _morphs_bound(root):
    """mmd_tools 側でモーフがバインド済み（スライダーが各シェイプキーを駆動中）か。"""
    ms = _model_morph_slider(root)
    if ms is None:
        return False
    try:
        ph = ms.placeholder()
        if ph is None or not ph.data.shape_keys:
            return False
        return not ph.data.shape_keys.key_blocks[0].mute
    except Exception:
        return False


def _morphs_without_slider(root):
    """バインド済みなのに、モーフスライダーが無い（＝ドライバが付いておらず動かない）モーフの名前。
    バインドしたあとに足したモーフがこうなる（mmd_tools はバインドするときにしかスライダーを作らない）。
    バインドしていなければ空。"""
    if root is None or not _morphs_bound(root):
        return []
    ms = _model_morph_slider(root)
    if ms is None:
        return []
    mr = root.mmd_root
    out = []
    for mtype, _l, _p in _MORPH_COLLS:
        for m in getattr(mr, mtype, ()):
            try:
                if ms.get(m.name) is None:
                    out.append(m.name)
            except Exception:
                pass
    return out


def _ensure_morphs_bound(root, rebind=False):
    """未バインドならバインドする。rebind=True かつ既にバインド済みなら
    一度アンバインドしてから再バインドし、新規モーフにもドライバを張り直す。

    バインドは FnMorph.load_morphs() を呼ぶため新しいモーフがコレクション末尾へ
    足される。並び順が崩れないよう、終わったら控えてある順序を戻す。"""
    ms = _model_morph_slider(root)
    if ms is None:
        return False
    try:
        bound = _morphs_bound(root)
        if bound and rebind:
            ms.unbind()
            ms.bind()
        elif not bound:
            ms.bind()
    except Exception:
        return False
    try:
        if _morph_order_load(root):
            _morph_order_apply(root)
    except Exception:
        pass
    return True


def _morph_value_get(root, name):
    """モーフ値を取得。バインド時はモーフスライダー、未バインド時はシェイプキー値。"""
    ms = _model_morph_slider(root)
    if ms is not None:
        try:
            kb = ms.get(name)
            if kb is not None:
                return kb.value
        except Exception:
            pass
    for o in _model_meshes(root):
        sk = o.data.shape_keys
        if sk and name in sk.key_blocks:
            return sk.key_blocks[name].value
    return 0.0


def _morph_value_set(root, name, v):
    """モーフ値を設定。バインド時はモーフスライダー経由で全メッシュを駆動、
    未バインド時は各メッシュのシェイプキー値を直接設定する（mmd_tools同様）。"""
    ms = _model_morph_slider(root)
    if ms is not None:
        try:
            kb = ms.get(name)
            if kb is not None:
                kb.value = v
                return
        except Exception:
            pass
    for o in _model_meshes(root):
        sk = o.data.shape_keys
        if sk and name in sk.key_blocks:
            try:
                sk.key_blocks[name].value = v
            except Exception:
                pass


def _get_pmxe_morph_value(self):
    ctx = bpy.context
    root = _pmxe_root(ctx)
    if root is None:
        return 0.0
    _mtype, m = _active_morph_item(ctx)
    if m is None:
        return 0.0
    return _morph_value_get(root, m.name)


def _set_pmxe_morph_value(self, value):
    ctx = bpy.context
    root = _pmxe_root(ctx)
    if root is None:
        return
    _mtype, m = _active_morph_item(ctx)
    if m is None:
        return
    _morph_value_set(root, m.name, value)


def _get_pmxe_morph_name(self):
    ctx = bpy.context
    s = ctx.scene.mmd_pbe
    i = s.pmxe_morph_index
    if not (0 <= i < len(s.pmxe_morphs)):
        return ""
    it = s.pmxe_morphs[i]
    root = _pmxe_root(ctx)
    if root is not None:
        coll = _morph_coll_by_type(root, it.mtype)
        if coll is not None:
            m = coll.get(it.name)
            if m is not None:
                return m.name
    return it.name


def _set_pmxe_morph_name(self, value):
    ctx = bpy.context
    s = ctx.scene.mmd_pbe
    i = s.pmxe_morph_index
    if not (0 <= i < len(s.pmxe_morphs)):
        return
    it = s.pmxe_morphs[i]
    value = (value or "").strip()
    if not value or value == it.name:
        return
    root = _pmxe_root(ctx)
    if root is None:
        return
    coll = _morph_coll_by_type(root, it.mtype)
    if coll is None:
        return
    m = coll.get(it.name)
    if m is None:
        return
    m.name = value          # mmd_tools がシェイプキー名・参照を追従
    it.name = m.name


def _active_material_morph(context):
    mtype, m = _active_morph_item(context)
    if mtype == "material_morphs" and m is not None:
        return m
    return None


def _draw_pmxe_morph(layout, context):
    """PMXEのモーフパネル風レイアウトでアクティブモーフを描画する。"""
    mtype, m = _active_morph_item(context)
    if m is None:
        layout.label(text="リストでモーフを選択してください", icon="INFO")
        return
    type_label = dict((c[0], c[1]) for c in _MORPH_COLLS).get(mtype, mtype)
    row = layout.row(align=True)
    row.label(text="モーフ名:")
    row.prop(context.scene.mmd_pbe, "pmxe_morph_name", text="")
    if hasattr(m, "name_e"):
        row.prop(m, "name_e", text="英")
    layout.label(text="モーフ種類: %s モーフ" % type_label)
    layout.prop(m, "category", text="パネル")
    root = _pmxe_root(context)
    brow = layout.row(align=True)
    brow.operator("mmd_pbe.morph_bind", icon="LINKED")
    brow.operator("mmd_pbe.morph_unbind", icon="UNLINKED")
    bound = _morphs_bound(root) if root is not None else False
    if bound:
        vrow = layout.row(align=True)
        vrow.prop(context.scene.mmd_pbe, "pmxe_morph_value", slider=True)
        vrow.operator("mmd_pbe.morph_value_reset", text="", icon="LOOP_BACK")
    elif mtype == "vertex_morphs" and root is not None:
        box = layout.box()
        hr = box.row(align=True)
        hr.label(text="値（メッシュごと） ※未バインド", icon="SHAPEKEY_DATA")
        hr.operator("mmd_pbe.morph_value_reset_all", text="全て0", icon="LOOP_BACK")
        any_mesh = False
        for o in _model_meshes(root):
            sk = o.data.shape_keys
            if sk and m.name in sk.key_blocks:
                kb = sk.key_blocks[m.name]
                rr = box.split(factor=0.5, align=True)
                rr.label(text=o.name)
                rr.prop(kb, "value", text="", slider=True)
                any_mesh = True
        if not any_mesh:
            box.label(text="対象シェイプキーがありません", icon="INFO")
    else:
        layout.label(text="バインドすると値で動かせます（頂点以外）", icon="INFO")
    if mtype == "material_morphs":
        layout.separator()
        layout.label(text="材質モーフ オフセット（材質ごと）", icon="MATERIAL")
        layout.template_list("MMDPBE_UL_mm_offsets", "", m, "data", m, "active_data", rows=6)
        r = layout.row(align=True)
        r.operator("mmd_pbe.mm_offset_add", text="", icon="ADD")
        r.operator("mmd_pbe.mm_offset_remove", text="", icon="REMOVE")
        if 0 <= m.active_data < len(m.data):
            off = m.data[m.active_data]
            box = layout.box()
            box.prop_search(off, "material", bpy.data, "materials", text="材質")
            box.prop(off, "offset_type", text="演算", expand=True)
            col = box.column(align=True)
            col.prop(off, "diffuse_color", text="拡散色(RGBA)")
            col.prop(off, "specular_color", text="反射色")
            col.prop(off, "shininess", text="反射強度")
            col.prop(off, "ambient_color", text="環境色")
            col.prop(off, "edge_color", text="エッジ色(RGBA)")
            col.prop(off, "edge_weight", text="エッジサイズ")
            col.prop(off, "texture_factor", text="Tex係数(RGBA)")
            col.prop(off, "sphere_texture_factor", text="スフィア係数(RGBA)")
            col.prop(off, "toon_texture_factor", text="Toon係数(RGBA)")
    elif mtype == "group_morphs":
        layout.separator()
        layout.label(text="グループモーフ 構成（他モーフを参照）", icon="GROUP")
        layout.template_list("MMDPBE_UL_group_offsets", "", m, "data", m, "active_data", rows=6)
        r = layout.row(align=True)
        r.operator("mmd_pbe.gm_offset_add", text="", icon="ADD")
        r.operator("mmd_pbe.gm_offset_remove", text="", icon="REMOVE")
        if 0 <= m.active_data < len(m.data):
            off = m.data[m.active_data]
            box = layout.box()
            box.prop(off, "morph_type", text="種別")
            root = _pmxe_root(context)
            if root is not None and off.morph_type:
                box.prop_search(off, "name", root.mmd_root, off.morph_type, text="モーフ")
            box.prop(off, "factor", text="フリップ／グループ(影響度)")
    elif mtype == "uv_morphs":
        layout.separator()
        layout.label(text="UVモーフ（mmd_tools標準）", icon="GROUP_UVS")
        box = layout.box()
        box.prop(m, "uv_index", text="UV番号")
        box.prop(m, "data_type", text="データ形式")
        if hasattr(m, "vertex_group_scale"):
            box.prop(m, "vertex_group_scale", text="頂点グループ倍率")
        col = box.column(align=True)
        col.label(text="UVオフセット編集（mmd_tools）:")
        r = col.row(align=True)
        r.operator("mmd_tools.view_uv_morph", text="", icon="HIDE_OFF")
        r.operator("mmd_tools.clear_uv_morph_view", text="", icon="HIDE_ON")
        r = col.row(align=True)
        r.operator("mmd_tools.edit_uv_morph", text="編集開始", icon="GREASEPENCIL")
        r.operator("mmd_tools.apply_uv_morph", text="適用", icon="CHECKMARK")
    elif mtype == "bone_morphs":
        layout.separator()
        box = layout.box()
        box.label(text="ポーズで編集（推奨）", icon="POSE_HLT")
        box.operator("mmd_pbe.bm_pose_edit", text="編集開始（ポーズ表示）",
                     icon="GREASEPENCIL")
        r = box.row(align=True)
        r.operator("mmd_pbe.bm_pose_apply", text="このポーズで登録", icon="CHECKMARK")
        r.operator("mmd_pbe.bm_pose_clear", text="ポーズをクリア", icon="X")
        box.label(text="ポーズモードでボーンを動かし「登録」を押すと反映", icon="INFO")
        layout.separator()
        layout.label(text="オフセット（数値で微調整）", icon="BONE_DATA")
        layout.template_list("MMDPBE_UL_bm_offsets", "", m, "data", m, "active_data", rows=4)
        r = layout.row(align=True)
        r.operator("mmd_pbe.bm_offset_add", text="", icon="ADD")
        r.operator("mmd_pbe.bm_offset_remove", text="", icon="REMOVE")
        if 0 <= m.active_data < len(m.data):
            off = m.data[m.active_data]
            box = layout.box()
            arm = _pmxe_armature(context)
            if arm is not None:
                box.prop_search(off, "bone", arm.pose, "bones", text="ボーン")
            else:
                box.prop(off, "bone", text="ボーン")
            box.prop(off, "location", text="移動")
            box.prop(off, "rotation", text="回転")


def _bone_weights_to_parent(arm, names, target=None):
    """消すボーン names のウェイトを、親ボーンへ移してから正規化する。ボーンを消す前に、オブジェクトモードで呼ぶ。
    もう消えたあとのボーンを扱うときは、target に {消えたボーン名: 移す先のボーン名（無ければ None）} を渡す。

    ・移す先は、そのボーンの親。親も一緒に消すなら、残るいちばん近い祖先
    ・対象は、このアーマチュアで変形しているメッシュ（アーマチュアモディファイアーか、子になっているもの）
    ・移したあと、消したボーンの頂点グループは消す
    ・正規化は、ウェイトを移した頂点だけ（残るボーンのウェイトの合計を 1 にする。ほかの頂点には触らない）
    ・親の無いボーン（移す先が無い）は、頂点グループをそのまま残す
    戻り値: dict(verts=移した頂点の数, groups=消した頂点グループの数, meshes=変えたメッシュの数,
                 normalized=合計を直した頂点の数, orphan=[移す先が無かったボーン], skipped=[編集中で書けなかったメッシュ])"""
    res = dict(verts=0, groups=0, meshes=0, normalized=0, orphan=[], skipped=[])
    if arm is None or arm.type != "ARMATURE":
        return res
    bones = arm.data.bones
    if target is not None:
        # もう消えたボーン: 移す先は呼ぶ側が決めてある
        target = {n: (t if (t and t in bones) else None) for n, t in target.items() if n in set(names)}
        gone = set(target)
    else:
        gone = {n for n in names if n in bones}
        # 移す先（残るいちばん近い祖先）
        target = {}
        for n in gone:
            p = bones[n].parent
            while p is not None and p.name in gone:
                p = p.parent
            target[n] = p.name if p is not None else None
    if not gone:
        return res
    keep_bones = {b.name for b in bones if b.name not in gone}
    orphan = set()
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.data is None:
            continue
        if not (ob.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers)):
            continue
        vgs = ob.vertex_groups
        src = {vg.index: vg.name for vg in vgs if vg.name in gone}
        if not src:
            continue
        if ob.mode != "OBJECT":
            res["skipped"].append(ob.name)      # 編集モード中は頂点グループを書けない
            continue
        # 頂点ごとに、移すウェイトを集める
        add = {}                # 移す先の名前 -> {頂点番号: ウェイト}
        touched = set()
        for v in ob.data.vertices:
            for g in v.groups:
                nm = src.get(g.group)
                if nm is None or g.weight <= 0.0:
                    continue
                t = target[nm]
                if t is None:
                    orphan.add(nm)
                    continue
                d = add.setdefault(t, {})
                d[v.index] = d.get(v.index, 0.0) + g.weight
                touched.add(v.index)
        for t, d in add.items():
            vg = vgs.get(t) or vgs.new(name=t)
            for vi, w in d.items():
                vg.add([vi], w, "ADD")
        # 消したボーンの頂点グループを消す（移す先の無いものは残す）
        n_rm = 0
        for nm in sorted(set(src.values())):
            if target[nm] is None:
                if nm not in orphan:
                    orphan.add(nm)
                continue
            vg = vgs.get(nm)
            if vg is not None:
                vgs.remove(vg)
                n_rm += 1
        # 移した頂点を正規化（残るボーンの頂点グループだけで、合計を 1 にする）
        deform = {vg.index: vg for vg in vgs if vg.name in keep_bones}
        n_norm = 0
        for vi in touched:
            v = ob.data.vertices[vi]
            ws = [(g.group, g.weight) for g in v.groups if g.group in deform]
            total = sum(w for _g, w in ws)
            if total <= 1e-8 or abs(total - 1.0) <= 1e-6:
                continue
            for gi, w in ws:
                deform[gi].add([vi], w / total, "REPLACE")
            n_norm += 1
        if touched or n_rm:
            ob.data.update()
            res["meshes"] += 1
        res["verts"] += len(touched)
        res["groups"] += n_rm
        res["normalized"] += n_norm
    res["orphan"] = sorted(orphan)
    return res


def _rigid_bone_name(o):
    """剛体が付いているボーンの名前。ボーン追従の拘束（mmd_tools_rigid_parent）の対象を先に見る。
    mmd_rigid.bone は、ボーンが消えたあとに読むと、日本語名などから別のボーンを探して返すことがある
    （スカート_105 を消したあと、スカート_3_17 が返った）。拘束の対象は消したボーンの名前のまま残る。"""
    try:
        c = o.constraints.get("mmd_tools_rigid_parent")
        if c is not None and c.subtarget:
            return c.subtarget
    except Exception:
        pass
    try:
        return o.mmd_rigid.bone or ""
    except Exception:
        return ""


def _bone_physics_remove(arm, names):
    """ボーン names に付いた剛体と、その剛体につながるジョイントを消す。戻り値: dict(rigids, joints, rigid_names, cleared, dead)。

    ・剛体: そのモデルの剛体のうち、付いているボーンが names のもの。重力バランサーのおもり（持ち主の剛体に
      ジョイントでぶら下がり、ボーンを持たない剛体）も一緒に消す
    ・ジョイント: 剛体A・剛体Bのどちらかが、消す剛体のもの（そのモデルの中で探す）
    ・消し方: 先にジョイント、あとで剛体を bpy.data.objects.remove で消す。
      アウトライナーや X キーの削除は、ほかから参照されている剛体を bpy.data に残すので、
      ジョイントの接続欄に名前だけが残る（PMX にも書き出されてしまう）。完全に消してから、
      シーンから外れたまま残っていた剛体・ジョイントと、それを指す接続欄も片づける（_purge_dead_physics）
    ・ボーンを消す前でも、消したあとでも呼べる（剛体はボーンの名前で探す）"""
    res = dict(rigids=0, joints=0, rigid_names=[], cleared=0, dead=0)
    if arm is None:
        return res
    gone = set(n for n in names if n)
    if not gone:
        return res
    root = _find_root(arm)
    if root is None:
        return res
    objs = list(_iter_descendants(root))
    rigids = [o for o in objs if _mmd_type(o) == "RIGID_BODY" and _rigid_bone_name(o) in gone]
    if rigids:
        rs = set(rigids)
        # 重力バランサーのおもり（このアドオンの印つき。持ち主が消えるなら一緒に消す）
        for o in objs:
            if _mmd_type(o) != "JOINT":
                continue
            try:
                if not o.get("mmd_pbe_balancer"):
                    continue
            except Exception:
                continue
            c = o.rigid_body_constraint
            if c is not None and c.object1 in rs and c.object2 is not None and c.object2 not in rs:
                rigids.append(c.object2)
                rs.add(c.object2)
        joints = []
        for o in objs:
            if _mmd_type(o) != "JOINT":
                continue
            c = getattr(o, "rigid_body_constraint", None)
            if c is not None and (c.object1 in rs or c.object2 in rs):
                joints.append(o)
        res["rigid_names"] = [(o.mmd_rigid.name_j or o.name) for o in rigids]
        for o in joints:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                res["joints"] += 1
            except Exception:
                pass
        for o in rigids:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
                res["rigids"] += 1
            except Exception:
                pass
    # シーンから外れて残っていた剛体・ジョイントと、それを指す接続欄（名前だけ残っているもの）を片づける
    try:
        res["cleared"], res["dead"] = _purge_dead_physics(root)
    except Exception:
        pass
    return res


# 剛体を作る・置き直す操作（idname の mmd_pbe. のあと）。物理の開始フレームで行う
_START_FRAME_OPS = {
    "ap_body_rigids", "ap_chain_build", "ap_guards", "ap_resolve_penetration", "ap_run_all",
    "ap_frames_build", "ap_group_rebuild", "ap_unit_rebuild", "ap_heal_joints", "ap_reverse_joints",
    "ap_guards_plate", "ap_easy", "ap_group_delete", "ap_guards_delete",
}
_START_FRAME_BUSY = [False]


def _install_start_frame(modules):
    """剛体を作る・置き直すオペレータの execute を包み、物理の開始フレームで動かす。終わったら元のフレームへ戻す。
    開始フレーム以外では、剛体とボーン（物理で動くもの）の位置が物理の計算結果のままなので、
    その位置を基準に剛体を置くと、ずれた所に置かれ、再生すると落ちていく。登録の前に呼ぶ。包んだ数を返す。"""
    n = 0
    for m in modules:
        for c in getattr(m, "classes", ()):
            idn = getattr(c, "bl_idname", "")
            if not idn.startswith("mmd_pbe.") or idn.split(".", 1)[1] not in _START_FRAME_OPS:
                continue
            orig = c.__dict__.get("execute")
            if orig is None or getattr(orig, "_pbe_start_frame", False):
                continue

            def make(fn):
                def execute(self, context):
                    if _START_FRAME_BUSY[0]:
                        return fn(self, context)            # 中から呼ばれた操作（まとめて実行など）は、外側が戻す
                    sc = context.scene
                    rbw = getattr(sc, "rigidbody_world", None)
                    prev = sc.frame_current
                    start = None
                    try:
                        if rbw is not None and rbw.point_cache is not None:
                            start = int(rbw.point_cache.frame_start)
                    except Exception:
                        start = None
                    moved = start is not None and prev != start
                    # 剛体のメッシュを覚えておき、終わったあとで使われなくなったもの（消した剛体の分）を消す。
                    # 残すと作り直すたびに 1 グループ分ずつ増え、作り直しがだんだん遅くなった（モデル B のジャケット: 1 回 112 個、
                    # 10 回で 1.3 秒 → 2.3 秒。ユーザー指示 2026-11-27「PC 負荷をできる限り軽く」）
                    try:
                        rigid_meshes = {o.data for o in sc.objects if getattr(o, "mmd_type", "") == "RIGID_BODY"
                                        and o.type == "MESH" and o.data is not None}
                    except Exception:
                        rigid_meshes = set()
                    _START_FRAME_BUSY[0] = True
                    try:
                        if moved:
                            sc.frame_set(start)
                        r = fn(self, context)
                    finally:
                        _START_FRAME_BUSY[0] = False
                        dead = []
                        for me in rigid_meshes:
                            try:
                                if me.users == 0:
                                    dead.append(me)
                            except ReferenceError:
                                pass
                        if dead:
                            try:
                                bpy.data.batch_remove(dead)      # 1 個ずつ消すより速い
                            except Exception:
                                pass
                        if moved:
                            try:
                                sc.frame_set(prev)
                            except Exception:
                                pass
                    return r
                execute._pbe_start_frame = True
                execute.__doc__ = fn.__doc__
                return execute

            c.execute = make(orig)
            n += 1
    return n


def _model_meshes(root):
    if root is None:
        return []
    # parent->children を1パスで構築する（Object.children はアクセスのたびに
    # 全オブジェクトを走査しO(N^2)で激重になるため、再帰アクセスを避ける）。
    cmap = {}
    for o in bpy.data.objects:
        p = o.parent
        if p is not None:
            cmap.setdefault(p, []).append(o)
    out = []
    seen = set()
    stack = [root]
    while stack:
        o = stack.pop()
        if o in seen:
            continue
        seen.add(o)
        nm = o.name
        if o.type == "MESH" and _mmd_type(o) not in ("RIGID_BODY", "JOINT") \
                and not nm.startswith("!_") and not nm.startswith("."):
            out.append(o)
        stack.extend(cmap.get(o, ()))
    return out


def _mat_order_object():
    """材質順オブジェクト '!_mmd_material_order' を返す。なければNone。"""
    return bpy.data.objects.get("!_mmd_material_order")


def _scan_materials(root):
    """メッシュを走査して材質(mmd_material付き)を名前重複なしで返す。"""
    seen = set()
    out = []
    for o in _model_meshes(root):
        if o.name == "!_mmd_material_order":
            continue                        # 材質順用のメッシュ自身は数えない（実際に使っている材質だけ）
        for sl in o.material_slots:
            m = sl.material
            if m is None or m.name in seen:
                continue
            if not hasattr(m, "mmd_material"):
                continue
            if m.name.startswith("mmd_tools_rigid") or m.name.startswith("mmd_tools_joint"):
                continue
            seen.add(m.name)
            out.append(m)
    return out


def _model_materials(root):
    """材質一覧。'!_mmd_material_order' があればそのスロット順を参照（重複なし）。
    ほかのメッシュに後から足した材質（材質順用のメッシュにまだ無いもの）は、後ろに足す。
    どのメッシュでも使われなくなった材質は外す。材質順用のメッシュが無ければメッシュの走査の順。"""
    scanned = _scan_materials(root)
    order_obj = _mat_order_object()
    if order_obj is not None and order_obj.type == "MESH":
        used = {m.name for m in scanned}
        seen = set()
        out = []
        for sl in order_obj.material_slots:
            m = sl.material
            if m is None or m.name in seen or not hasattr(m, "mmd_material"):
                continue
            if used and m.name not in used:
                continue
            seen.add(m.name)
            out.append(m)
        if out:
            return out + [m for m in scanned if m.name not in seen]
    return scanned


def _model_armature(root):
    if root is None:
        return None
    stack = [root]
    while stack:
        o = stack.pop()
        if o.type == "ARMATURE":
            return o
        stack.extend(o.children)
    return None


_SPLIT_SPECIAL = {
    "まばたき": ("ウィンク２", "ｳｨﾝｸ２右"),
    "笑い": ("ウィンク", "ウィンク右"),
}


def _split_morph_names(name, suffix_l, suffix_r, pos="SUFFIX"):
    if name in _SPLIT_SPECIAL:
        return _SPLIT_SPECIAL[name]
    if pos == "PREFIX":
        return (suffix_l + name, suffix_r + name)
    return (name + suffix_l, name + suffix_r)


def _mesh_for_material(root, matname):
    for me in _model_meshes(root):
        for sl in me.material_slots:
            if sl.material and sl.material.name == matname:
                return me
    return None


def _unique_morph_name(mr, base):
    """全モーフコレクションを通して一意なモーフ名を返す。"""
    existing = set()
    for cn, _l, _p in _MORPH_COLLS:
        for m in getattr(mr, cn):
            existing.add(m.name)
    if base not in existing:
        return base
    i = 2
    while ("%s%d" % (base, i)) in existing:
        i += 1
    return "%s%d" % (base, i)


def _create_material_morph(root, name, offset_type, diffuse, specular,
                           shininess, ambient, edge_color, edge_weight, mat_names, factors=None):
    """選択材質に対する材質モーフを作成して返す。
    factors = (テクスチャ, スフィア, トゥーン) の係数。省くと、加算なら 0、乗算なら 1（何も変えない値）。
    mmd_tools の既定は (0,0,0,1) で、加算のモーフではアルファに +1 が入ってしまう（他モデルの AL・透過では 0）。"""
    if factors is None:
        f = (0.0, 0.0, 0.0, 0.0) if offset_type == "ADD" else (1.0, 1.0, 1.0, 1.0)
        factors = (f, f, f)
    mr = root.mmd_root
    mm = mr.material_morphs.add()
    mm.name = _unique_morph_name(mr, name)
    mm.category = "OTHER"
    for mn in mat_names:
        d = mm.data.add()
        me = _mesh_for_material(root, mn)
        if me is not None:
            try:
                d.related_mesh = me.name
            except Exception:
                pass
        try:
            d.material = mn
        except Exception:
            pass
        d.offset_type = offset_type
        d.diffuse_color = diffuse
        d.specular_color = specular
        d.shininess = shininess
        d.ambient_color = ambient
        d.edge_color = edge_color
        d.edge_weight = edge_weight
        d.texture_factor, d.sphere_texture_factor, d.toon_texture_factor = factors
    return mm


def _apply_modifiers_preserve_shapekeys(context, obj, mods_to_apply):
    """Mirror等のモディファイアをシェイプキー保持で適用（高速版）。
    各シェイプキーを value=1 で評価し、評価メッシュの頂点座標のみを numpy で読み取って
    再構築する。従来は評価メッシュ全体を data.copy() していたため重かったが、座標配列だけを
    扱うことで高速化・省メモリ化した。対象モディファイアは形状がシェイプ値に依存せず
    頂点数/順序が一定であること（Mirror等）が前提。"""
    import numpy as np
    if obj.type != "MESH" or not mods_to_apply:
        return False
    mods_to_apply = [m for m in mods_to_apply if m is not None]
    sk = obj.data.shape_keys
    vis = {m.name: m.show_viewport for m in obj.modifiers}
    depsgraph = context.evaluated_depsgraph_get
    for m in obj.modifiers:
        if m not in mods_to_apply:
            m.show_viewport = False
    if sk is None:
        eb = obj.evaluated_get(depsgraph())
        new_me = bpy.data.meshes.new_from_object(eb)
        old = obj.data
        dn = old.name
        obj.data = new_me
        new_me.name = dn
        if old.users == 0:
            bpy.data.meshes.remove(old)
        for m in list(mods_to_apply):
            obj.modifiers.remove(m)
        for m in obj.modifiers:
            if m.name in vis:
                m.show_viewport = vis[m.name]
        return True
    kbs = sk.key_blocks
    saved_vals = [kb.value for kb in kbs]
    saved_min = [kb.slider_min for kb in kbs]
    saved_max = [kb.slider_max for kb in kbs]
    saved_active = obj.active_shape_key_index
    names = [kb.name for kb in kbs]
    custom_props = {k: obj.data[k] for k in obj.data.keys()}
    for kb in kbs:
        kb.value = 0.0
    # 各シェイプキーを value=1 で評価し、評価頂点座標のみ収集（メッシュ複製しない）
    coords = []
    ne = None
    for i in range(len(kbs)):
        if i > 0:
            kbs[i].value = 1.0
        ev = obj.evaluated_get(depsgraph())
        vts = ev.data.vertices
        if ne is None:
            ne = len(vts)
        c = np.empty(len(vts) * 3, dtype=np.float32)
        vts.foreach_get("co", c)
        coords.append(c)
        if i > 0:
            kbs[i].value = 0.0
    # i==0（基準）の評価結果から新トポロジのメッシュを作る
    eb = obj.evaluated_get(depsgraph())
    base_me = bpy.data.meshes.new_from_object(eb)
    old = obj.data
    dn = old.name
    obj.data = base_me
    base_me.name = dn
    if old.users == 0:
        bpy.data.meshes.remove(old)
    # シェイプキー再構築
    obj.shape_key_add(name=names[0], from_mix=False)  # 基準
    for i in range(1, len(names)):
        k = obj.shape_key_add(name=names[i], from_mix=False)
        c = coords[i]
        if len(c) == ne * 3:
            k.data.foreach_set("co", c)
    for kk, vv in custom_props.items():
        obj.data[kk] = vv
    nk = obj.data.shape_keys.key_blocks
    for i in range(len(saved_vals)):
        if i < len(nk):
            nk[i].value = saved_vals[i]
            nk[i].slider_min = saved_min[i]
            nk[i].slider_max = saved_max[i]
    if 0 <= saved_active < len(nk):
        obj.active_shape_key_index = saved_active
    for m in list(mods_to_apply):
        obj.modifiers.remove(m)
    for m in obj.modifiers:
        if m.name in vis:
            m.show_viewport = vis[m.name]
    return True


def _active_material(context):
    s = context.scene.mmd_pbe
    i = s.pmxe_mat_index
    if not (0 <= i < len(s.pmxe_mats)):
        return None
    return bpy.data.materials.get(s.pmxe_mats[i].name)


def _get_pmxe_mat_name_j(self):
    mat = _active_material(bpy.context)
    if mat is None or not hasattr(mat, "mmd_material"):
        return ""
    return mat.mmd_material.name_j


def _set_pmxe_mat_name_j(self, value):
    """材質のMMD名(name_j)を入力どおりに設定する。
    mmd_tools標準の setter は他材質と名前が重複すると unique_name で
    『元名.001』へ自動改名してしまう（モデル外オブジェクトがアクティブだと
    全 bpy.data.materials を対象に判定するため、戻し名がよく衝突する）。
    ここでは ID プロパティへ直接書き込み、一意化を回避して入力名をそのまま反映する。"""
    mat = _active_material(bpy.context)
    if mat is None or not hasattr(mat, "mmd_material"):
        return
    try:
        mat.mmd_material["name_j"] = value
    except Exception:
        mat.mmd_material.name_j = value


def _pmxe_mat_index_update(self, context):
    """材質リストのアクティブ行 → その材質を使うメッシュを選択しアクティブ材質に。"""
    s = context.scene.mmd_pbe
    i = s.pmxe_mat_index
    if not (0 <= i < len(s.pmxe_mats)):
        return
    mat = bpy.data.materials.get(s.pmxe_mats[i].name)
    if mat is None or context.mode != "OBJECT":
        return
    root = _pmxe_root(context)
    for o in _model_meshes(root):
        for k, sl in enumerate(o.material_slots):
            if sl.material is mat:
                try:
                    o.active_material_index = k
                except Exception:
                    pass
                break


def _srgb_to_linear(c):
    return pow(max(c, 0.0), 2.2)


def _linear_to_srgb(c):
    return pow(max(c, 0.0), 1.0 / 2.2)


def _vec_srgb_to_linear(rgb):
    return tuple(_srgb_to_linear(c) for c in rgb)


def _vec_linear_to_srgb(rgb):
    return tuple(_linear_to_srgb(c) for c in rgb)


def _draw_pmxe_material(layout, context):
    """PMXEの材質パネル風レイアウトでアクティブ材質を描画する。"""
    mat = _active_material(context)
    if mat is None or not hasattr(mat, "mmd_material"):
        layout.label(text="リストで材質を選択してください", icon="INFO")
        return
    mm = mat.mmd_material
    s = context.scene.mmd_pbe
    row = layout.row(align=True)
    row.label(text="材質名:")
    row.prop(s, "pmxe_mat_name_j", text="")
    row.prop(mm, "name_e", text="英")
    faces = 0
    if 0 <= s.pmxe_mat_index < len(s.pmxe_mats):
        faces = s.pmxe_mats[s.pmxe_mat_index].faces
    layout.label(text="面数: %d" % faces)

    cbox = layout.box()
    cbox.label(text="材質色")
    r = cbox.row(align=True)
    r.prop(mm, "diffuse_color", text="拡散色")
    r.prop(mm, "alpha", text="非透過度")
    cbox.prop(mm, "specular_color", text="反射色")
    cbox.prop(mm, "shininess", text="反射強度")
    cbox.prop(mm, "ambient_color", text="環境色")

    dbox = layout.box()
    dbox.label(text="描画")
    r = dbox.row(align=True)
    r.prop(mm, "is_double_sided", text="両面描画")
    r.prop(mm, "enabled_drop_shadow", text="地面影")
    r = dbox.row(align=True)
    r.prop(mm, "enabled_self_shadow_map", text="セルフ影マップ")
    r.prop(mm, "enabled_self_shadow", text="セルフ影")

    ebox = layout.box()
    ebox.label(text="エッジ(輪郭)")
    r = ebox.row(align=True)
    r.prop(mm, "enabled_toon_edge", text="有効")
    r.prop(mm, "edge_weight", text="サイズ")
    ebox.prop(mm, "edge_color", text="色")

    tbox = layout.box()
    tbox.label(text="テクスチャ / メモ")
    tbox.prop(mm, "texture_rel_path", text="Tex")
    tbox.prop(mm, "sphere_texture_rel_path", text="スフィア")
    tbox.prop(mm, "sphere_texture_type", text="スフィアモード")
    tbox.prop(mm, "is_shared_toon_texture", text="共有Toon")
    if mm.is_shared_toon_texture:
        tbox.prop(mm, "shared_toon_texture", text="Toon番号")
    else:
        tbox.prop(mm, "toon_texture_rel_path", text="Toon")
    tbox.prop(mm, "comment", text="メモ")


def _draw_pmxe_bone(layout, context):
    """PMXEのボーンパネル風レイアウトでアクティブボーンを描画する（共通）。"""
    arm, pb = _pmxe_active_pb(context)
    if pb is None:
        layout.label(text="アクティブなボーンがありません", icon="ERROR")
        return
    mb = pb.mmd_bone
    b = pb.bone

    row = layout.row(align=True)
    row.label(text="ボーン名:")
    row.prop(mb, "name_j", text="")
    if hasattr(mb, "name_e"):
        row.prop(mb, "name_e", text="英")
    s = context.scene.mmd_pbe
    prow = layout.row(align=True)
    prow.label(text="親ボーン:")
    # 欄で選ぶと、その場でアクティブ＋選択中のボーンすべての親になる（設定ボタンは不要）
    prow.prop_search(s, "pmxe_parent_pick", arm.data, "bones", text="")
    row2 = layout.row(align=True)
    row2.label(text="変形階層:")
    row2.prop(mb, "transform_order", text="")
    if hasattr(mb, "transform_after_dynamics"):
        row2.prop(mb, "transform_after_dynamics", text="物理後", toggle=True)

    split = layout.split(factor=0.55)
    left = split.column()
    h = b.head_local
    # PMX座標(y-up)で表示（Blenderのz-upからY↔Z入替）
    left.label(text="位置: %.4f  %.4f  %.4f" % (h.x, h.z, h.y))
    left.label(text="親ボーン: " + (pb.parent.name if pb.parent else "-"))
    boxd = left.box()
    hdr = boxd.row(align=True)
    hdr.label(text="表示先(>)")
    hdr.operator("mmd_pbe.set_display_children", text="", icon="TRIA_RIGHT")
    hdr.operator("mmd_pbe.set_tip_bones", text="先端")
    if hasattr(mb, "display_connection_type"):
        boxd.prop(mb, "display_connection_type", text="")
    # 表示先タイプが「ボーン」の時だけボーン欄を表示。ボーン一覧から選択＋スポイト。
    if hasattr(mb, "display_connection_bone") and \
       getattr(mb, "display_connection_type", "") == "BONE":
        drow = boxd.row(align=True)
        drow.prop_search(mb, "display_connection_bone", arm.data, "bones", text="ボーン")
        dop = drow.operator("mmd_pbe.pick_bone", text="", icon="EYEDROPPER")
        dop.field = "display"

    right = split.column()
    right.label(text="性能:")
    rotatable = not all(pb.lock_rotation)
    movable = not all(pb.lock_location)
    visible = _pb_visible(pb)
    has_ik = any(c.type == "IK" for c in pb.constraints)
    rr = right.row(align=True)
    op = rr.operator("mmd_pbe.bone_flag_toggle", text="回転", depress=rotatable)
    op.flag = "ROT"
    op = rr.operator("mmd_pbe.bone_flag_toggle", text="移動", depress=movable)
    op.flag = "MOV"
    iksub = rr.row(align=True)
    iksub.enabled = False  # IKは表示のみ（IK制約で設定）
    op = iksub.operator("mmd_pbe.bone_flag_toggle", text="IK", depress=has_ik)
    op.flag = "IK"
    op = rr.operator("mmd_pbe.bone_flag_toggle", text="表示", depress=visible)
    op.flag = "VIS"
    if hasattr(mb, "is_controllable"):
        op = rr.operator("mmd_pbe.bone_flag_toggle", text="操作", depress=mb.is_controllable)
        op.flag = "CTRL"
    if hasattr(mb, "is_tip"):
        right.prop(mb, "is_tip", text="先端(表示なし)", toggle=True)

    boxg = layout.box()
    boxg.label(text="付与")
    gr = boxg.row(align=True)
    if hasattr(mb, "has_additional_rotation"):
        gr.prop(mb, "has_additional_rotation", text="回転+", toggle=True)
    if hasattr(mb, "has_additional_location"):
        gr.prop(mb, "has_additional_location", text="移動+", toggle=True)
    if hasattr(mb, "additional_transform_influence"):
        boxg.prop(mb, "additional_transform_influence", text="付与率")
    if hasattr(mb, "additional_transform_bone"):
        boxg.prop_search(mb, "additional_transform_bone", arm.data, "bones", text="付与親")

    boxa = layout.box()
    ar = boxa.row(align=True)
    if hasattr(mb, "enabled_fixed_axis"):
        ar.prop(mb, "enabled_fixed_axis", text="軸制限", toggle=True)
    if hasattr(mb, "fixed_axis"):
        ar.prop(mb, "fixed_axis", text="")

    boxl = layout.box()
    if hasattr(mb, "enabled_local_axes"):
        boxl.prop(mb, "enabled_local_axes", text="ローカル軸", toggle=True)
    lr = boxl.row(align=True)
    if hasattr(mb, "local_axis_x"):
        lr.prop(mb, "local_axis_x", text="X")
    if hasattr(mb, "local_axis_z"):
        lr.prop(mb, "local_axis_z", text="Z")

    boxik = layout.box()
    hr = boxik.row(align=True)
    hr.label(text="IK")
    rr = hr.operator("mmd_pbe.ik_limit_reset", text="軸制限→0")
    rr.bone = pb.name
    # アクティブボーンのIK軸制限（ネイティブ: use_ik_limit + ik_min/ik_max）
    # ※mmd_toolsのIKエクスポートはこの値を参照する
    col = boxik.column(align=True)
    for ax in "xyz":
        r = col.row(align=True)
        r.prop(pb, "use_ik_limit_" + ax, text=ax.upper() + "軸制限")
        sub = col.row(align=True)
        sub.enabled = getattr(pb, "use_ik_limit_" + ax)
        sub.prop(pb, "ik_min_" + ax, text="最小")
        sub.prop(pb, "ik_max_" + ax, text="最大")
    # IK制約の参考情報（このボーンがIKボーン/ターゲットのとき）
    ikc = next((c for c in pb.constraints if c.type == "IK"), None)
    if ikc is None:
        for other in arm.pose.bones:
            c2 = next((c for c in other.constraints
                       if c.type == "IK" and c.subtarget == pb.name), None)
            if c2 is not None:
                ikc = c2
                break
    if ikc is not None:
        inf = boxik.row(align=True)
        inf.prop(ikc, "iterations", text="Loop")
        inf.prop(ikc, "chain_count", text="Link")
        boxik.label(text="Target: " + (ikc.subtarget or "-"))


def _draw_pmxe_rigid(layout, context):
    """PMXEの剛体パネル風レイアウトでアクティブ剛体を描画する。"""
    obj = _active_obj(context)
    if obj is None or _mmd_type(obj) != "RIGID_BODY":
        layout.label(text="リストで剛体を選択してください", icon="INFO")
        return
    mr = obj.mmd_rigid
    row = layout.row(align=True)
    row.label(text="剛体名:")
    row.prop(mr, "name_j", text="")
    if hasattr(mr, "name_e"):
        row.prop(mr, "name_e", text="英")
    layout.prop(mr, "bone", text="関連ボーン")
    layout.label(text="剛体タイプ:")
    layout.prop(mr, "type", expand=True)

    split = layout.split(factor=0.45)
    c1 = split.column()
    c1.label(text="形状:")
    c1.prop(mr, "shape", expand=True)
    c1.prop(context.scene.mmd_pbe, "rigid_group_ui", text="グループ")
    boxn = c1.box()
    boxn.label(text="非衝突グループ")
    grid = boxn.grid_flow(row_major=True, columns=8, align=True)
    for k in range(16):
        grid.prop(mr, "collision_group_mask", index=k, text=str(k + 1), toggle=True)
    c2 = split.column()
    c2.label(text="サイズ／姿勢:")
    csz = c2.column(align=True)
    shape = getattr(mr, "shape", "BOX")
    if shape == "SPHERE":
        # 球: size[0]=半径のみ
        csz.prop(mr, "size", index=0, text="半径")
    elif shape == "CAPSULE":
        # カプセル: size[0]=半径, size[1]=高さ（奥行は未使用）
        csz.prop(mr, "size", index=0, text="半径")
        csz.prop(mr, "size", index=1, text="高さ")
    else:
        # 箱: size[0]=X(横幅), size[2]=Z(高さ), size[1]=Y(奥行)
        # ※高さ/奥行の並びは維持しつつ Y と Z を入れ替え
        csz.prop(mr, "size", index=0, text="横幅")
        csz.prop(mr, "size", index=2, text="高さ")
        csz.prop(mr, "size", index=1, text="奥行")
    # 位置・回転は複数選択した剛体すべてへ反映（ミラープロパティ経由）
    c2.prop(context.scene.mmd_pbe, "me_loc", text="位置")
    c2.prop(context.scene.mmd_pbe, "me_rot", text="回転")

    rb = obj.rigid_body
    boxp = layout.box()
    boxp.label(text="物理演算パラメータ")
    if rb is not None:
        # 質量は単位なしの生の値で出す（標準の欄はシーンの単位倍率で桁が変わる）
        boxp.prop(context.scene.mmd_pbe, "me_mass", text="質量")
        r = boxp.row(align=True)
        r.prop(rb, "linear_damping", text="移動減衰")
        r.prop(rb, "restitution", text="反発力")
        r = boxp.row(align=True)
        r.prop(rb, "angular_damping", text="回転減衰")
        r.prop(rb, "friction", text="摩擦力")
    else:
        boxp.label(text="（rigid_body 情報なし）")


def _draw_pmxe_joint(layout, context):
    """PMXEのJointパネル風レイアウトでアクティブJointを描画する。"""
    obj = _active_obj(context)
    if obj is None or _mmd_type(obj) != "JOINT":
        layout.label(text="リストでJointを選択してください", icon="INFO")
        return
    mj = obj.mmd_joint
    rbc = obj.rigid_body_constraint
    row = layout.row(align=True)
    row.label(text="Joint名:")
    row.prop(mj, "name_j", text="")
    if hasattr(mj, "name_e"):
        row.prop(mj, "name_e", text="英")
    if rbc is not None:
        ra = layout.row(align=True)
        ra.label(text="接続剛体A:")
        opa = ra.operator("mmd_pbe.joint_set_rigid",
                          text=(rbc.object1.name if rbc.object1 else "（未設定）"),
                          icon="MESH_ICOSPHERE")
        opa.slot = "A"
        ra.operator("mmd_pbe.joint_copy_rigid", text="", icon="COPYDOWN").slot = "A"
        rbb = layout.row(align=True)
        rbb.label(text="接続剛体B:")
        opb = rbb.operator("mmd_pbe.joint_set_rigid",
                           text=(rbc.object2.name if rbc.object2 else "（未設定）"),
                           icon="MESH_ICOSPHERE")
        opb.slot = "B"
        rbb.operator("mmd_pbe.joint_copy_rigid", text="", icon="COPYDOWN").slot = "B"
    # 位置・回転は複数選択したJointすべてへ反映（ミラープロパティ経由）
    layout.prop(context.scene.mmd_pbe, "me_loc", text="位置")
    layout.prop(context.scene.mmd_pbe, "me_rot", text="回転")

    sc = context.scene.mmd_pbe
    # 表示はMMD/PMX基準でY↔Zを入替（ラベルはX/Y/Zのまま束ねる内部軸を差し替え）。
    # 内部の格納値(Blender z-up)は変更しない。
    _disp = (("X", "x"), ("Y", "z"), ("Z", "y"))
    if rbc is not None:
        boxl = layout.box()
        h = boxl.row(align=True)
        h.label(text="制限　移動 (下限／上限)")
        h.prop(sc, "jb_lin_lim", text="")
        op = h.operator("mmd_pbe.joint_batch_apply", text="", icon="PLAY")
        op.field = "LIN_LIMIT"
        for label, ax in _disp:
            r = boxl.row(align=True)
            r.prop(rbc, "limit_lin_%s_lower" % ax, text=label)
            r.prop(rbc, "limit_lin_%s_upper" % ax, text="")
        h2 = boxl.row(align=True)
        h2.label(text="制限　回転 (下限／上限)")
        h2.prop(sc, "jb_ang_lim", text="")
        op2 = h2.operator("mmd_pbe.joint_batch_apply", text="", icon="PLAY")
        op2.field = "ANG_LIMIT"
        # 回転は、軸の入れ替えに加えて、下限と上限が入れ替わって符号が反転する
        # （PMXE の下限 ＝ −Blender の上限。mmd_tools の PMX 書き出しと同じ式）。
        # Blender の値をそのまま並べると、上下非対称の制限で PMXE と食い違うので、
        # PMXE の値で読み書きする欄（jr_p*。ops_jrange が持ち主のジョイントを直接読み書きする）を使う。
        pj = None
        try:
            from . import ops_jrange as _jr
            pj = _jr._jr_panel_joint(context)
        except Exception:
            pj = None
        if pj is obj:
            for label, pax in (("X", "x"), ("Y", "y"), ("Z", "z")):
                r = boxl.row(align=True)
                r.prop(sc, "jr_p%s_lo" % pax, text=label)
                r.prop(sc, "jr_p%s_hi" % pax, text="")
        else:
            # 一覧で選んでいるジョイントが、ビューのアクティブと違うとき（ふつうは起きない）。
            # PMXE の値の欄はアクティブなジョイントを読み書きするので、ここでは Blender の値をそのまま出す。
            for label, ax in _disp:
                r = boxl.row(align=True)
                r.prop(rbc, "limit_ang_%s_lower" % ax, text=label)
                r.prop(rbc, "limit_ang_%s_upper" % ax, text="")
            boxl.label(text="Blender の値です（PMXE とは下限・上限が逆符号）", icon="INFO")
    boxs = layout.box()
    boxs.label(text="ばね")
    if hasattr(mj, "spring_linear"):
        h3 = boxs.row(align=True)
        h3.label(text="移動")
        h3.prop(sc, "jb_lin_spr", text="")
        op3 = h3.operator("mmd_pbe.joint_batch_apply", text="", icon="PLAY")
        op3.field = "LIN_SPRING"
        for label, idx in (("X", 0), ("Y", 2), ("Z", 1)):
            boxs.prop(mj, "spring_linear", index=idx, text=label)
    if hasattr(mj, "spring_angular"):
        h4 = boxs.row(align=True)
        h4.label(text="回転")
        h4.prop(sc, "jb_ang_spr", text="")
        op4 = h4.operator("mmd_pbe.joint_batch_apply", text="", icon="PLAY")
        op4.field = "ANG_SPRING"
        for label, idx in (("X", 0), ("Y", 2), ("Z", 1)):
            boxs.prop(mj, "spring_angular", index=idx, text=label)


def _pmxe_mode_update(self, context):
    """PMXEモード切替。剛体/Jointなら一覧の対象(list_mode)を合わせて再構築。"""
    s = context.scene.mmd_pbe
    if s.pmxe_mode in ("RIGID", "JOINT"):
        if s.list_mode != s.pmxe_mode:
            s.list_mode = s.pmxe_mode
    # 「ジョイントの動く範囲」はジョイントタブにしか出ないので、ほかのタブへ移ったら表示を切る
    # （付けたままだと、ジョイント以外を選べない状態が、切るボタンの見えないまま残る）
    if s.pmxe_mode != "JOINT" and getattr(s, "jr_show", False):
        try:
            s.jr_show = False
        except Exception:
            pass


def _reorder_indices(n, sel, direction):
    """選択集合 sel を direction に従って動かした新しい並び（元indexの列）を返す。"""
    sel = set(sel)
    order = list(range(n))
    if direction == "TOP":
        return [i for i in order if i in sel] + [i for i in order if i not in sel]
    if direction == "BOTTOM":
        return [i for i in order if i not in sel] + [i for i in order if i in sel]
    res = order[:]
    if direction == "UP":
        for pos in range(1, n):
            if res[pos] in sel and res[pos - 1] not in sel:
                res[pos - 1], res[pos] = res[pos], res[pos - 1]
    elif direction == "DOWN":
        for pos in range(n - 2, -1, -1):
            if res[pos] in sel and res[pos + 1] not in sel:
                res[pos], res[pos + 1] = res[pos + 1], res[pos]
    return res


def _renumber_objects(objs_in_order):
    """オブジェクト名の先頭連番(NNN_)を新しい並びに振り直す（衝突回避の2パス）。"""
    n = len(objs_in_order)
    width = max(3, len(str(max(0, n - 1))))
    bases = [re.sub(r"^\d+_", "", o.name) for o in objs_in_order]
    for i, o in enumerate(objs_in_order):
        o.name = "__mmdpbe_tmp_%d__" % i
    for i, o in enumerate(objs_in_order):
        o.name = "%0*d_%s" % (width, i, bases[i])


def _reorder_bone_ids(context, arm, ordered_names):
    """ordered_names の順に mmd_bone.bone_id を 0..N-1 へ振り直し、参照(付与親/表示先/モーフ)も再マップする。
    これが現行mmd_toolsのボーン順序の実体（エクスポート時 fix_bone_order は親<子違反のみ並べ替え、
    違反が無ければこの bone_id 順を維持する）。"""
    pbs = [b for b in arm.pose.bones if not getattr(b, "is_mmd_shadow_bone", False)]
    by_name = {b.name: b for b in pbs}
    order = [n for n in ordered_names if n in by_name]
    seen = set(order)
    order += [b.name for b in pbs if b.name not in seen]
    trans = {}
    new_ids = {}
    for i, nm in enumerate(order):
        old = by_name[nm].mmd_bone.bone_id
        new_ids[nm] = i
        if old >= 0 and old != i:
            trans[old] = i
    for nm in order:
        b = by_name[nm]
        if b.mmd_bone.bone_id != new_ids[nm]:
            b.mmd_bone.bone_id = new_ids[nm]
    if not trans:
        return 0
    root = _find_root(arm)
    try:
        morphs = root.mmd_root.bone_morphs
    except Exception:
        morphs = []
    for bm in morphs:
        for d in bm.data:
            if getattr(d, "bone_id", -1) in trans:
                d.bone_id = trans[d.bone_id]
    for b in pbs:
        mb = b.mmd_bone
        if getattr(mb, "additional_transform_bone_id", -1) in trans:
            mb.additional_transform_bone_id = trans[mb.additional_transform_bone_id]
        if getattr(mb, "display_connection_bone_id", -1) in trans:
            mb.display_connection_bone_id = trans[mb.display_connection_bone_id]
    return len(trans)


def _reorder_collection_to(coll, desired):
    """CollectionProperty(coll) の並びを desired(名前列)の順へ並べ替える。"""
    moved = 0
    for target_pos, name in enumerate(desired):
        cur = coll.find(name)
        if cur < 0 or cur == target_pos:
            continue
        try:
            coll.move(cur, target_pos)
            moved += 1
        except Exception:
            pass
    return moved


def _reorder_material_slots(context, mesh, desired):
    """メッシュの材質スロットを desired(名前列)の順へ並べ替える（PMX材質順＝スロット順）。"""
    slot_names = [sl.material.name if sl.material else None for sl in mesh.material_slots]
    present = [n for n in desired if n in slot_names]
    if not present:
        return 0
    prev_active = context.view_layer.objects.active
    prev_mode = context.object.mode if context.object else "OBJECT"
    if context.object is not None and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    context.view_layer.objects.active = mesh
    moved = 0
    try:
        with context.temp_override(object=mesh, active_object=mesh):
            for target_pos, name in enumerate(present):
                cur = next((i for i, sl in enumerate(mesh.material_slots)
                            if sl.material and sl.material.name == name), -1)
                if cur < 0 or cur <= target_pos:
                    continue
                mesh.active_material_index = cur
                for _ in range(cur - target_pos):
                    bpy.ops.object.material_slot_move(direction="UP")
                moved += 1
    except Exception:
        pass
    context.view_layer.objects.active = prev_active
    if prev_active is not None and prev_mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode=prev_mode)
        except Exception:
            pass
    return moved


_MORPH_TYPE_ABBR = {
    "vertex_morphs": "V", "material_morphs": "M", "bone_morphs": "B",
    "uv_morphs": "UV", "group_morphs": "G",
}


def _ct_target_materials(context):
    """カラー変換の適用対象材質（一覧の選択中 or 全材質）を返す。"""
    s = context.scene.mmd_pbe
    out = []
    for it in s.pmxe_mats:
        if s.ct_apply_scope == "SELECTED" and not it.select:
            continue
        mat = bpy.data.materials.get(it.name)
        if mat is not None and hasattr(mat, "mmd_material"):
            out.append(mat)
    return out


def _matmorph_selected_materials(context):
    s = context.scene.mmd_pbe
    return [it.name for it in s.pmxe_mats if it.select]


def _bone_order_mesh(context):
    """ボーン順序用メッシュ（mmd_armatureモディファイア付き）を返す。"""
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is None:
        return None
    FnModel = model_mod.FnModel
    ao = context.active_object
    root = _find_root(ao) if ao else None
    if root is None:
        root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
    if root is None:
        return None
    if hasattr(FnModel, "find_bone_order_mesh_object"):
        return FnModel.find_bone_order_mesh_object(root)
    arm = FnModel.find_armature_object(root)
    if arm:
        for o in arm.children:
            if o.type == "MESH" and "mmd_armature" in o.modifiers:
                return o
    return None


def _active_obj(context):
    s = context.scene.mmd_pbe
    if 0 <= s.active_index < len(s.items):
        return s.items[s.active_index].obj
    return None


def _import_mmd_tools_api():
    """インストール済み mmd_tools の core.model / core.rigid_body を返す。"""
    import importlib, sys
    bases = ["bl_ext.blender_org.mmd_tools", "bl_ext.user_default.mmd_tools", "mmd_tools"]
    # 既にロード済みの mmd_tools パッケージも候補に加える
    for n in list(sys.modules):
        if n == "mmd_tools" or n.endswith(".mmd_tools"):
            if n not in bases:
                bases.append(n)
    for base in bases:
        try:
            model = importlib.import_module(base + ".core.model")
            rb = importlib.import_module(base + ".core.rigid_body")
            try:
                misc = importlib.import_module(base + ".operators.misc")
                move_obj = getattr(misc, "MoveObject", None)
            except Exception:
                move_obj = None
            return model, rb, move_obj
        except Exception:
            continue
    return None, None, None


def _f(v):
    try:
        return float(v)
    except Exception:
        return 0.0


def _sorted_by_index(objs):
    def key(o):
        m = _PREFIX_RE.match(o.name)
        return (0, int(m.group(1))) if m else (1, o.name)
    return sorted(objs, key=key)


def _pmx_to_blender(pos, scale=1.0):
    """PMX座標(x,y,z) → Blenderローカル座標。mmd_tools標準は Vector(v).xzy、
    すなわち (x, z, y) × scale（Zの符号反転はしない）。"""
    x, y, z = pos
    return (x * scale, z * scale, y * scale)


def _derive_pmx_scale(arm, bone_by_name):
    """既存ボーンの head_local と CSV位置を突き合わせて取り込みスケールを推定する。
    bone_by_name: {ボーン名: {'pos': (x,y,z), ...}}。推定不能なら 1.0。"""
    ratios = []
    for b in arm.data.bones:
        info = bone_by_name.get(b.name)
        if not info:
            continue
        p = info.get("pos")
        if not p:
            continue
        bl = _pmx_to_blender(p, 1.0)
        pl = (bl[0] ** 2 + bl[1] ** 2 + bl[2] ** 2) ** 0.5
        if pl < 0.5:
            continue
        hl = b.head_local.length
        if hl < 1e-6:
            continue
        ratios.append(hl / pl)
    if not ratios:
        return 1.0
    ratios.sort()
    return ratios[len(ratios) // 2]


def _parse_pmx_bone_csv(filepath):
    """PMXエクスポートCSVから PmxBone 行を解析して辞書のリストを返す。
    文字コードは utf-8-sig / cp932 / utf-8 を順に試す。"""
    import csv as _csv
    data = None
    for enc in ("utf-8-sig", "cp932", "utf-8"):
        try:
            with open(filepath, "r", encoding=enc, newline="") as f:
                data = list(_csv.reader(f))
            break
        except Exception:
            data = None
    if data is None:
        return None
    bones = []
    for r in data:
        if not r or r[0] != "PmxBone" or len(r) < 16:
            continue

        def g(i, d=""):
            return r[i] if i < len(r) else d

        def gf(i):
            try:
                return float(g(i, "0") or "0")
            except Exception:
                return 0.0

        def gi(i):
            try:
                return int(float(g(i, "0") or "0"))
            except Exception:
                return 0

        bones.append({
            "name": g(1), "name_e": g(2),
            "order": gi(3), "after_phys": gi(4),
            "pos": (gf(5), gf(6), gf(7)),
            "rot": gi(8), "mov": gi(9), "ik": gi(10), "vis": gi(11), "ctrl": gi(12),
            "parent": g(13),
            "tail_type": gi(14), "tail_bone": g(15),
            "tail_off": (gf(16), gf(17), gf(18)),
            # 付与（回転付与=20 / 移動付与=21 / 付与率=22 / 付与親=23）
            "inherit_rot": gi(20), "inherit_mov": gi(21),
            "inherit_ratio": gf(22), "inherit_parent": g(23),
            # 固定軸（有効=24 / 軸ベクトル=25-27）
            "fixed_axis_on": gi(24), "fixed_axis": (gf(25), gf(26), gf(27)),
            # ローカル軸（有効=28 / X=29-31 / Z=32-34）
            "local_axes_on": gi(28),
            "local_x": (gf(29), gf(30), gf(31)),
            "local_z": (gf(32), gf(33), gf(34)),
            # IK（IKTarget名=37 / IKLoop=38 / IK単位角[deg]=39）
            "ik_target": g(37), "ik_loop": gi(38), "ik_angle": gf(39),
        })
    return bones


def _parse_pmx_iklinks(filepath):
    """PMXエクスポートCSVの PmxIKLink 行を解析し、
    {親IKボーン名(PMX名): [(Linkボーン名, 角度制限bool, (minx,miny,minz)rad, (maxx,maxy,maxz)rad), ...]} を返す。"""
    import csv as _csv
    import math as _math
    data = None
    for enc in ("utf-8-sig", "cp932", "utf-8"):
        try:
            with open(filepath, "r", encoding=enc, newline="") as f:
                data = list(_csv.reader(f))
            break
        except Exception:
            data = None
    if data is None:
        return {}
    links = {}
    for r in data:
        if not r or r[0] != "PmxIKLink" or len(r) < 4:
            continue

        def g(i, d=""):
            return r[i] if i < len(r) else d

        def gf(i):
            try:
                return float(g(i, "0") or "0")
            except Exception:
                return 0.0
        parent = g(1)
        link = g(2)
        has_lim = (g(3, "0") == "1")
        # XL,XH,YL,YH,ZL,ZH = 4..9 [deg]
        mn = (_math.radians(gf(4)), _math.radians(gf(6)), _math.radians(gf(8)))
        mx = (_math.radians(gf(5)), _math.radians(gf(7)), _math.radians(gf(9)))
        links.setdefault(parent, []).append((link, has_lim, mn, mx))
    return links


def _convert_ik_limit_angles(min_angle, max_angle, bone_matrix, invert=False):
    """mmd_tools と同じ IK 角度制限のローカル→グローバル軸整列変換。"""
    from mathutils import Matrix as _M, Vector as _V
    mat = bone_matrix.to_3x3() * -1
    mat[1], mat[2] = mat[2].copy(), mat[1].copy()
    mat.transpose()
    if invert:
        mat.invert()
    m = _M([[0, 0, 0], [0, 0, 0], [0, 0, 0]])
    i_set, j_set = [0, 1, 2], [0, 1, 2]
    for _ in range(3):
        ii, jj = i_set[0], j_set[0]
        for i in i_set:
            for j in j_set:
                if abs(mat[i][j]) > abs(mat[ii][jj]):
                    ii, jj = i, j
        i_set.remove(ii)
        j_set.remove(jj)
        m[ii][jj] = -1 if mat[ii][jj] < 0 else 1
    new_min = m @ _V(min_angle)
    new_max = m @ _V(max_angle)
    for i in range(3):
        if new_min[i] > new_max[i]:
            new_min[i], new_max[i] = new_max[i], new_min[i]
    return new_min, new_max


def _build_ik_from_csv(arm, arm_obj, bones_data, iklinks, resolve, report=None):
    """CSVのIK情報からmmd_tools流のIK制約を構築する。
    - arm: アーマチュアオブジェクト
    - bones_data: _parse_pmx_bone_csv の戻り（ik=1 の行を対象）
    - iklinks: _parse_pmx_iklinks の戻り（{親IK PMX名: [(link, has_lim, mn, mx)]}）
    - resolve: PMX名 → Blenderボーン名 の解決関数
    戻り値: 構築したIKボーン数。"""
    import math as _math
    pbs = arm.pose.bones
    # PMX のループ回数は、Blender の制約では IK ループ係数を掛けた繰り返し回数になる（書き出しで割り戻される）
    try:
        _root = _find_root(arm_obj)
        loop_factor = max(1, int(getattr(_root.mmd_root, "ik_loop_factor", 1) or 1)) if _root else 1
    except Exception:
        loop_factor = 1

    def _pb(pmxname):
        bn = resolve(pmxname) if pmxname else None
        return pbs.get(bn) if bn else None

    built = 0
    for b in bones_data:
        if not b.get("ik"):
            continue
        ik_bone = _pb(b["name"])
        ik_target = _pb(b.get("ik_target", ""))
        raw = iklinks.get(b["name"], [])
        if ik_bone is None or ik_target is None or not raw:
            continue
        # リンク(PMX名→pose bone)。解決できないものは除外。
        links = []
        for (lname, has_lim, mn, mx) in raw:
            lb = _pb(lname)
            if lb is not None:
                links.append([lb, has_lim, mn, mx])
        if not links:
            continue
        # ik_constraint_bone = ik_target.parent（mmd_tools流の検証つき）
        ik_constraint_bone = ik_target.parent
        link0 = links[0][0]
        if link0 == ik_target:
            real = links[1][0] if len(links) > 1 else None
            links = links[1:]
        else:
            real = link0
        is_valid = (ik_constraint_bone is not None and ik_constraint_bone == real)
        if not is_valid and real is not None:
            ik_constraint_bone = real
        if ik_constraint_bone is None or not links:
            continue
        # 既存のIK関連制約を除去（再取り込み安全化）。CSV で IK の構成が変わっていても、
        # 同じ IK ボーンを指す古い IK 制約が別のボーンに残らないよう、全ボーンから外す
        for c in list(ik_target.constraints):
            if c.name.startswith("mmd_ik_target"):
                ik_target.constraints.remove(c)
        for p in pbs:
            for c in list(p.constraints):
                if c.type == "IK" and (p == ik_constraint_bone or c.subtarget == ik_bone.name):
                    p.constraints.remove(c)
        # DAMPED_TRACK 追従（mmd_tools流・ミュート）
        dt = ik_target.constraints.new(type="DAMPED_TRACK")
        dt.name = "mmd_ik_target_override"
        dt.mute = True
        dt.influence = 0
        dt.target = arm_obj
        dt.subtarget = ik_constraint_bone.name
        # IK制約本体
        ikc = ik_constraint_bone.constraints.new("IK")
        ikc.target = arm_obj
        ikc.subtarget = ik_bone.name
        try:
            ikc.iterations = max(1, int(b.get("ik_loop", 1) or 1)) * loop_factor
        except Exception:
            ikc.iterations = 20 * loop_factor
        ikc.chain_count = len(links)
        # 単位角（CSV は度）。mmd_tools と同じく IK 制約を持つボーンに入れる
        try:
            ik_constraint_bone.mmd_bone.ik_rotation_constraint = _math.radians(float(b.get("ik_angle", 57.29578)))
        except Exception:
            pass
        # 角度制限（リンクボーンにネイティブ設定）。
        # 前からある mmd_ik_limit_override は書き出しでネイティブより優先されるので外す。
        # CSV で制限なしのリンクは、前の制限も外す
        for (lb, has_lim, mn, mx) in links:
            for c in list(lb.constraints):
                if c.type == "LIMIT_ROTATION" and c.name == "mmd_ik_limit_override":
                    lb.constraints.remove(c)
            try:
                if has_lim:
                    mn2, mx2 = _convert_ik_limit_angles(mn, mx, lb.bone.matrix_local)
                    for i, ax in enumerate("xyz"):
                        setattr(lb, "use_ik_limit_" + ax, True)
                        setattr(lb, "ik_min_" + ax, mn2[i])
                        setattr(lb, "ik_max_" + ax, mx2[i])
                    # Blender のネイティブ制限は 下限≦0≦上限 に丸められる（例: -170〜-0.5 は -170〜0 になる）。
                    # mmd_tools の取り込みと同じく、丸められた軸だけを mmd_ik_limit_override で持つ
                    lc = lb.constraints.new(type="LIMIT_ROTATION")
                    lc.name = "mmd_ik_limit_override"
                    lc.owner_space = "LOCAL"
                    lc.max_x, lc.max_y, lc.max_z = mx2
                    lc.min_x, lc.min_y, lc.min_z = mn2
                    lc.use_limit_x = lb.ik_max_x != lc.max_x or lb.ik_min_x != lc.min_x
                    lc.use_limit_y = lb.ik_max_y != lc.max_y or lb.ik_min_y != lc.min_y
                    lc.use_limit_z = lb.ik_max_z != lc.max_z or lb.ik_min_z != lc.min_z
                else:
                    for ax in "xyz":
                        setattr(lb, "use_ik_limit_" + ax, False)
            except Exception:
                pass
        built += 1
    return built


def _bone_world_geometry(arm, name):
    """ボーンの (head_world, tail_world, matrix_world) を返す。
    アーマチュアが編集モード中は edit_bones（最新の長さ）から、それ以外は
    pose.bones から取得する。編集モード中は pose/data が未更新で古い長さを
    返すため、ここで吸収して『位置をボーンへ』が旧中心になる不具合を防ぐ。
    見つからなければ None。"""
    mw = arm.matrix_world
    if arm.mode == "EDIT":
        eb = arm.data.edit_bones.get(name)
        if eb is None:
            return None
        return (mw @ eb.head, mw @ eb.tail, mw @ eb.matrix)
    pb = arm.pose.bones.get(name)
    if pb is None:
        return None
    return (mw @ pb.head, mw @ pb.tail, mw @ pb.matrix)


# --- プレビュー（外部ビューア）用の共通ヘルパ ---

_PREVIEW_BAD_CHARS = '\\/:*?"<>|'


def _preview_prefs(context=None):
    """このアドオンの設定(AddonPreferences)を返す。取得できなければ None。"""
    ctx = context or bpy.context
    addons = ctx.preferences.addons
    pkg = __package__ or ""
    for key in (pkg, pkg.rpartition(".")[2]):
        if not key:
            continue
        entry = addons.get(key)
        if entry is not None and getattr(entry, "preferences", None) is not None:
            return entry.preferences
    return None


def _preview_out_dir(prefs):
    """プレビューPMXの出力フォルダ。未設定ならテンポラリ下に作る。"""
    d = bpy.path.abspath(prefs.out_dir) if (prefs is not None and prefs.out_dir) else ""
    if not d:
        d = os.path.join(tempfile.gettempdir(), "mmd_pbe_preview")
    return os.path.normpath(d)


def _draw_preview_box(layout, prefs):
    """アドオン設定画面とサイドバーで共通のプレビュー設定UI。
    説明はプロパティのツールチップに任せ、項目だけを並べる。"""
    col = layout.column(align=True)
    col.prop(prefs, "viewer_exe", text="ビューア")
    col.prop(prefs, "out_dir", text="書き出し先")
    if not prefs.live_reload:
        col.prop(prefs, "launch_file", text="起動ファイル")
    row = layout.row(align=True)
    row.prop(prefs, "scale")
    row.prop(prefs, "copy_textures", text="")

    col = layout.column(align=True)
    col.prop(prefs, "live_reload")
    if prefs.live_reload:
        col.prop(prefs, "auto_update", text="自動で更新")
    else:
        col.prop(prefs, "restart_viewer")
    row = col.row(align=True)
    row.prop(prefs, "fast_export")
    if prefs.fast_export:
        # リファレンスが無ければ初回は通常書き出しになる。作り直しはボタン1つ
        row.operator("mmd_pbe.preview_rebuild_ref", text="", icon="FILE_REFRESH")
    col.prop(prefs, "auto_import_selection", text="選択を自動で取り込む")
    col.prop(prefs, "visible_meshes_only", text="表示中のメッシュだけ")
    col.prop(prefs, "rest_pose", text="REST姿勢で書き出す")
    col.prop(prefs, "save_log", text="ログを残す")
    col.prop(prefs, "dev_auto_reload", text="アドオンを自動で読み直す")
    if prefs.live_reload:
        layout.prop(prefs, "interval_ms", text="監視間隔(ms)")
