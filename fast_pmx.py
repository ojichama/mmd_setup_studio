# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - fast_pmx module

"""物理・ボーン・IK 確認用の高速PMX書き出し。

mmd_tools の通常書き出しが数十秒かかるのは、シェイプキー1つごとに
シーン全体の依存グラフを評価し直してモーフを焼くため（このモデルでは623回、
約27秒）。頂点・UV・材質・モーフは物理やボーンの調整では変わらないので、
一度だけ通常書き出しを行って土台（リファレンス）を作り、
以降はボーン/IK/表示枠/剛体/ジョイントだけを作り直して差し替える。

作り直しには mmd_tools 自身の __exportBones / __exportDisplayItems /
__exportRigidBodies / __exportJoints をそのまま呼ぶ。座標変換や
フラグの規約を再実装しないので、通常書き出しとの仕様差が原理的に生じない。

リファレンスの頂点はボーン番号でウェイトを持っているため、ボーンの
構成（本数と順序）が変わると流用できない。その場合は作り直しを拒否して
通常書き出しを促す。
"""


import bpy
import importlib
import os
import sys
import time


_BASES = ("bl_ext.blender_org.mmd_tools", "bl_ext.user_default.mmd_tools", "mmd_tools")

# リファレンス（通常書き出しの結果）のキャッシュ。
_cache = {
    "path": None,
    "mtime": None,
    "model": None,
    "bone_names": None,
}


def _mmd_module(suffix):
    """mmd_tools のサブモジュールを取得する。見つからなければ None。"""
    bases = list(_BASES)
    for name in list(sys.modules):
        if (name == "mmd_tools" or name.endswith(".mmd_tools")) and name not in bases:
            bases.append(name)
    for base in bases:
        try:
            return importlib.import_module(base + "." + suffix)
        except Exception:
            continue
    return None


def _modules():
    pmx = _mmd_module("core.pmx")
    exporter = _mmd_module("core.pmx.exporter")
    model = _mmd_module("core.model")
    if pmx is None or exporter is None or model is None:
        return None
    return pmx, exporter, model


def cache_state():
    """UI表示用。リファレンスの状態を返す。"""
    return {
        "path": _cache["path"],
        "bones": len(_cache["bone_names"]) if _cache["bone_names"] else 0,
        "vertices": len(_cache["model"].vertices) if _cache["model"] else 0,
        "loaded": _cache["model"] is not None,
    }


def invalidate_cache():
    _cache.update(path=None, mtime=None, model=None, bone_names=None)


def load_reference(path):
    """リファレンスPMXを読み込んでキャッシュする。(ok, message) を返す。"""
    pack = _modules()
    if pack is None:
        return False, "mmd_tools が見つかりません"
    pmx = pack[0]
    path = os.path.normpath(bpy.path.abspath(path))
    if not os.path.isfile(path):
        return False, "リファレンスPMXがありません: %s" % path
    mtime = os.path.getmtime(path)
    if _cache["path"] == path and _cache["mtime"] == mtime and _cache["model"] is not None:
        return True, "キャッシュ済み"
    t0 = time.time()
    try:
        ref = pmx.load(path)
    except Exception as e:
        return False, "リファレンスPMXを読めません: %s: %s" % (type(e).__name__, e)
    _cache.update(path=path, mtime=mtime, model=ref,
                  bone_names=[b.name for b in ref.bones])
    return True, "リファレンス読込 %.1f秒（頂点%d / ボーン%d）" % (
        time.time() - t0, len(ref.vertices), len(ref.bones))


def _build_exporter(pack, root, scale, ik_angle_limits):
    """ボーン/剛体/ジョイント生成に必要な最小状態だけ整えた PmxExporter を返す。"""
    pmx, exporter_mod, model_mod = pack
    FnModel = model_mod.FnModel
    # クラス名が __PmxExporter（モジュール私有）なので getattr で取る
    cls = getattr(exporter_mod, "__PmxExporter", None) or getattr(exporter_mod, "PmxExporter")
    exp = cls()
    m = pmx.Model()
    m.name = root.mmd_root.name or root.name
    m.name_e = root.mmd_root.name_e
    # 非公開属性なので名前マングリング済みの名前で設定する
    exp._PmxExporter__model = m
    exp._PmxExporter__armature = FnModel.find_armature_object(root)
    exp._PmxExporter__scale = scale
    exp._PmxExporter__bone_name_table = []
    exp._PmxExporter__ik_angle_limits = ik_angle_limits
    return exp, m


def _make_weight(pmx, groups, previous):
    """mmd_tools の __exportMeshes と同じ規則でウェイトを作る。

    SDEF の c/r0/r1 は頂点位置から決まる値でウェイトとは独立なので、
    元が SDEF で影響ボーンが2本のままなら、その情報を引き継ぐ。
    """
    weight = pmx.BoneWeight()
    t = len(groups)
    if t == 0:
        weight.type = pmx.BoneWeight.BDEF1
        weight.bones = [0]
        return weight
    if t == 1:
        weight.type = pmx.BoneWeight.BDEF1
        weight.bones = [groups[0][0]]
        return weight
    if t == 2:
        (b1, w1), (b2, w2) = groups
        weight.type = pmx.BoneWeight.BDEF2
        weight.bones = [b1, b2]
        total = w1 + w2
        weight.weights = [w1 / total if total else 0.5]
        prev = getattr(previous, "weights", None)
        if (previous is not None and previous.type == pmx.BoneWeight.SDEF
                and isinstance(prev, pmx.BoneWeightSDEF)):
            sdef = pmx.BoneWeightSDEF()
            sdef.weight = weight.weights[0]
            sdef.c, sdef.r0, sdef.r1 = prev.c, prev.r0, prev.r1
            if weight.bones[0] > weight.bones[1]:
                weight.bones.reverse()
                sdef.weight = 1.0 - sdef.weight
            weight.type = pmx.BoneWeight.SDEF
            weight.weights = sdef
        return weight
    weight.type = pmx.BoneWeight.BDEF4
    weight.bones = [0, 0, 0, 0]
    weight.weights = [0.0, 0.0, 0.0, 0.0]
    ordered = sorted(groups, key=lambda x: -x[1]) if t > 4 else groups
    total = 0.0
    for i in range(min(t, 4)):
        gn, w = ordered[i]
        weight.bones[i] = gn
        weight.weights[i] = w
        total += w
    if total:
        for i in range(4):
            weight.weights[i] /= total
    return weight


def rebuild_weights(pmx, ref_model, meshes, scale, name_map):
    """リファレンスの頂点のウェイトだけ Blender から作り直す。

    頂点の位置・UV・法線・面・材質はリファレンスのものをそのまま使うので、
    「ウェイトだけ塗り替えた」場合にリファレンスを作り直さずに済む。
    対応づけは座標でとる（位置が変わっていない前提）。位置が動いている
    頂点は照合できないので、その数を返して呼び出し側で判断させる。

    戻り値 (changed, missed)
    """
    from mathutils import kdtree

    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []  # [(co, [(bone, weight), ...]), ...]
    for obj in meshes:
        vg_to_bone = {i: name_map[g.name]
                      for i, g in enumerate(obj.vertex_groups) if g.name in name_map}
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            # exporter.py:1123 と同じ変換（行1と行2を入れ替えて Y-up へ）
            matrix = obj.matrix_world * scale
            matrix[1], matrix[2] = matrix[2].copy(), matrix[1].copy()
            for v in mesh.vertices:
                co = matrix @ v.co
                groups = [(vg_to_bone[g.group], g.weight) for g in v.groups
                          if g.weight > 0 and g.group in vg_to_bone]
                points.append(((co.x, co.y, co.z), groups))
        finally:
            evaluated.to_mesh_clear()

    if not points:
        return 0, len(ref_model.vertices)

    tree = kdtree.KDTree(len(points))
    for i, (co, _groups) in enumerate(points):
        tree.insert(co, i)
    tree.balance()

    # 許容差。float32 の丸めだけなら 1e-6 で足りるが、リファレンスを書き出した
    # ときとは依存グラフの評価状態（ポーズ・コンストレイント）がわずかに違う
    # ため、実測で最大 0.004 ほどずれる。頂点間隔より十分小さい 0.02 を取る。
    tolerance = 0.02 * (scale if scale > 1.0 else 1.0)
    changed = 0
    missed = 0
    for pv in ref_model.vertices:
        _co, index, distance = tree.find(tuple(pv.co))
        if index is None or distance > tolerance:
            missed += 1
            continue
        pv.weight = _make_weight(pmx, points[index][1], pv.weight)
        changed += 1
    return changed, missed


def ref_path_for(live_path):
    """ライブPMXに対応するリファレンスPMXのパス。"""
    base, ext = os.path.splitext(live_path)
    return base + ".ref" + ext


def fast_export(root, out_path, ref_path, scale=1.0,
                ik_angle_limits="EXPORT_ALL", fix_bone_order=True):
    """ボーン/IK/表示枠/剛体/ジョイントだけを作り直して書き出す。

    戻り値 (ok, message, stats)
    """
    stats = {}
    pack = _modules()
    if pack is None:
        return False, "mmd_tools が見つかりません", stats
    pmx, _exporter_mod, model_mod = pack
    FnModel = model_mod.FnModel

    ok, msg = load_reference(ref_path)
    if not ok:
        return False, msg, stats
    ref = _cache["model"]

    t_all = time.time()
    if fix_bone_order:
        try:
            FnModel.clean_invalid_bone_id_references(root)
            bpy.ops.mmd_tools.fix_bone_order()
        except Exception:
            pass

    meshes = sorted(FnModel.iterate_mesh_objects(root), key=lambda x: x.name)
    rigids = sorted(FnModel.iterate_rigid_body_objects(root), key=lambda x: x.name)
    joints = sorted(FnModel.iterate_joint_objects(root), key=lambda x: x.name)

    exp, m = _build_exporter(pack, root, scale, ik_angle_limits)
    if exp._PmxExporter__armature is None:
        return False, "アーマチュアが見つかりません", stats

    t0 = time.time()
    name_map = exp._PmxExporter__exportBones(root, meshes)
    stats["bones_ms"] = round((time.time() - t0) * 1000)

    # --- リファレンスのウェイトはボーン番号で持つので構成一致が前提 ---
    new_names = [b.name for b in m.bones]
    if new_names != _cache["bone_names"]:
        old, new = len(_cache["bone_names"]), len(new_names)
        if old != new:
            why = "ボーン本数が変わりました（リファレンス%d → 現在%d）" % (old, new)
        else:
            diff = next((i for i, (a, b) in enumerate(zip(_cache["bone_names"], new_names))
                         if a != b), 0)
            why = "ボーン順序が変わりました（%d番目: %s → %s）" % (
                diff, _cache["bone_names"][diff], new_names[diff])
        return False, why + "。リファレンスを作り直してください（通常書き出し）", stats

    # --- 変わらない部分をリファレンスから借りる ---
    # 表示枠のモーフ項目は __get_pmx_morph_map が self.__model.morphs を引くので、
    # __exportDisplayItems より前に morphs を入れておく必要がある。
    m.comment = ref.comment
    m.comment_e = ref.comment_e
    m.vertices = ref.vertices
    m.faces = ref.faces
    m.textures = ref.textures
    m.materials = ref.materials
    m.morphs = ref.morphs

    # ウェイトだけは Blender 側の現状から作り直す。頂点そのものは借りたまま
    # なので、ウェイトを塗り替えただけならリファレンスの作り直しは要らない。
    t0 = time.time()
    try:
        changed, missed = rebuild_weights(pmx, ref, meshes, scale, name_map)
    except Exception as e:
        changed, missed = 0, -1
        stats["weights_error"] = "%s: %s" % (type(e).__name__, e)
    stats["weights_ms"] = round((time.time() - t0) * 1000)
    stats["weights_changed"] = changed
    stats["weights_missed"] = missed
    if missed > 0 and changed == 0:
        return (False,
                "頂点の位置がリファレンスと一致しません（%d頂点）。"
                "メッシュを編集した場合はリファレンスを作り直してください（通常書き出し）"
                % missed, stats)

    t0 = time.time()
    exp._PmxExporter__exportDisplayItems(root, name_map)
    rigid_map = exp._PmxExporter__exportRigidBodies(rigids, name_map)
    exp._PmxExporter__exportJoints(joints, rigid_map)
    stats["physics_ms"] = round((time.time() - t0) * 1000)

    # Texture.load は読み込み時にパスを絶対化し、Texture.save は出力先からの
    # 相対に直す。別ドライブだと relpath が失敗して絶対パスのまま書かれるので、
    # 出力はリファレンスと同じフォルダに置く前提とする。
    stats["same_dir"] = (os.path.dirname(os.path.abspath(out_path))
                         == os.path.dirname(os.path.abspath(_cache["path"])))

    add_uv = getattr(ref.header, "additional_uvs", 0) if ref.header else 0
    t0 = time.time()
    pmx.save(out_path, m, add_uv_count=add_uv)
    stats["save_ms"] = round((time.time() - t0) * 1000)
    stats["total_ms"] = round((time.time() - t_all) * 1000)
    stats["bones"] = len(m.bones)
    stats["rigids"] = len(m.rigids)
    stats["joints"] = len(m.joints)
    stats["vertices"] = len(m.vertices)

    note = ""
    if stats.get("weights_missed", 0) > 0:
        note = " / 位置不一致%d頂点" % stats["weights_missed"]
    if stats.get("weights_error"):
        note = " / ウェイト再構成に失敗: %s" % stats["weights_error"]
    return True, "高速書き出し %.1f秒（剛体%d / ジョイント%d / ボーン%d / ウェイト%d%s）" % (
        stats["total_ms"] / 1000.0, stats["rigids"], stats["joints"], stats["bones"],
        stats.get("weights_changed", 0), note), stats


# このモジュールは登録クラスを持たない（__init__ の _MODULES 規約に合わせる）
classes = ()
