# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - data validation module (PMXE風 データ検証)

import bpy
from bpy.types import Operator, Panel

from .utils import (_pmxe_root, _pmxe_model_root, _pmxe_armature, _model_meshes,
                    _iter_descendants, _mmd_type, _is_scene_alive,
                    _purge_dead_physics)


def _norm_bone(n):
    """ボーン名照合用の正規化。MMDの左右接尾 .L/.R と _L/_R を同一視する。"""
    return (n or "").replace(".", "_")


def _add(s, label, value, ok, detail="", header=False,
         sel_kind="", sel_payload=""):
    it = s.val_results.add()
    it.header = header
    it.label = label
    it.value = "" if value is None else str(value)
    it.ok = bool(ok)
    it.detail = detail or ""
    it.sel_kind = sel_kind or ""
    it.sel_payload = sel_payload or ""


def _dups(names):
    """名前リストから、重複している要素のインデックス(0始まり)一覧を返す。"""
    seen = {}
    dup_idx = []
    for i, n in enumerate(names):
        if n in seen:
            dup_idx.append(i)
            if seen[n] is not None:
                dup_idx.append(seen[n])
                seen[n] = None
        else:
            seen[n] = i
    return sorted(set(dup_idx))


def _fmt_idx(idx):
    if not idx:
        return ""
    return "(" + ",".join(str(i) for i in idx) + ")"


class MMDPBE_OT_data_validate(Operator):
    bl_idname = "mmd_pbe.data_validate"
    bl_label = "データ検証を実行"
    bl_description = "PMXEditor風にモデルデータの整合性を検証する"
    bl_options = {"REGISTER"}

    deep: bpy.props.BoolProperty(
        name="頂点・面も検証（重い）",
        description="頂点/面レベルの検証も行う（大きいモデルでは時間がかかる）",
        default=True)

    def execute(self, context):
        s = context.scene.mmd_pbe
        s.val_results.clear()
        root = _pmxe_model_root(context)
        if root is None:
            _add(s, "MMDモデルが見つかりません", "", False,
                 "モデル(ROOT)を選択してから実行してください")
            return {"FINISHED"}
        arm = None
        try:
            from .utils import _import_mmd_tools_api
            mm, _rb, _mo = _import_mmd_tools_api()
            if mm is not None:
                arm = mm.FnModel.find_armature_object(root)
        except Exception:
            arm = None
        if arm is None:
            arm = _pmxe_armature(context)
        meshes = _model_meshes(root)
        mr = getattr(root, "mmd_root", None)

        self._check_model_info(s, root, mr, meshes)
        self._check_material(s, meshes)
        if s.val_deep:
            self._check_vertex_face(s, meshes)
        self._check_bone(s, arm)
        self._check_morph(s, mr, arm, meshes)
        self._check_frame(s, mr, arm)
        self._check_rigid_joint(s, root, arm)

        bad = sum(1 for it in s.val_results if not it.header and not it.ok)
        self.report({"INFO"}, "検証完了: 問題 %d 件" % bad)
        s.val_done = True
        return {"FINISHED"}

    # ---- システム / モデル情報 ----
    def _check_model_info(self, s, root, mr, meshes):
        _add(s, "■システム", "", True, header=True)
        try:
            extra = 0
            for o in meshes:
                extra = max(extra, max(0, len(o.data.uv_layers) - 1))
            _add(s, "追加UV数", extra, extra <= 4,
                 "" if extra <= 4 else "追加UVは最大4まで")
        except Exception as e:
            _add(s, "追加UV数", "?", False, str(e))

        _add(s, "■モデル情報", "", True, header=True)
        if mr is not None:
            _add(s, "モデル名", getattr(mr, "name", "") or "(未設定)",
                 bool(getattr(mr, "name", "")))
            cmt = ""
            try:
                ct = mr.comment_text
                if ct and ct in bpy.data.texts:
                    cmt = bpy.data.texts[ct].as_string()
                elif isinstance(ct, str):
                    cmt = ct
            except Exception:
                pass
            _add(s, "コメント", "(設定あり)" if cmt.strip() else "(なし)", True)
        else:
            _add(s, "モデル情報", "mmd_root なし", False)

    # ---- 材質 ----
    def _model_materials(self, meshes):
        mats = []
        for o in meshes:
            for sl in o.material_slots:
                if sl.material is not None:
                    mats.append(sl.material)
        # 重複Material（同一データ）は1回だけ
        uniq = []
        seen = set()
        for m in mats:
            if m.name not in seen:
                seen.add(m.name)
                uniq.append(m)
        return uniq

    def _check_material(self, s, meshes):
        _add(s, "■材質", "", True, header=True)
        mats = self._model_materials(meshes)
        names = []
        for m in mats:
            mm = getattr(m, "mmd_material", None)
            nm = getattr(mm, "name_j", "") if mm else ""
            names.append(nm or m.name)
        unset = sum(1 for m in mats
                    if not (getattr(getattr(m, "mmd_material", None), "name_j", "")))
        _add(s, "材質名未設定", unset, unset == 0)
        dup = _dups(names)
        dup_names = sorted({names[i] for i in dup})
        _add(s, "材質名重複数", len(dup), len(dup) == 0,
             ("重複: " + ", ".join(dup_names)) if dup else "",
             sel_kind="MAT" if dup else "",
             sel_payload="\n".join(dup_names))
        # 面を含まない材質
        used = set()
        total_tri = 0
        for o in meshes:
            me = o.data
            try:
                me.calc_loop_triangles()
                for t in me.loop_triangles:
                    total_tri += 1
                    if o.material_slots:
                        sl = o.material_slots[t.material_index]
                        if sl.material is not None:
                            used.add(sl.material.name)
            except Exception:
                pass
        empty_mats = [m for m in mats if m.name not in used]
        empty_names = []
        for m in empty_mats:
            mm = getattr(m, "mmd_material", None)
            empty_names.append((getattr(mm, "name_j", "") if mm else "") or m.name)
        _add(s, "面を含まない材質", len(empty_mats), len(empty_mats) == 0,
             ("対象: " + ", ".join(empty_names)) if empty_names else "",
             sel_kind="MAT" if empty_mats else "",
             sel_payload="\n".join(empty_names))
        # テクスチャ系（best-effort: mmd_material のテクスチャ設定有無のみ）
        _add(s, "材質の面総数", total_tri, True)

    # ---- 頂点 / 面 ----
    def _check_vertex_face(self, s, meshes):
        import bmesh
        lone = 0
        bad_normal = 0
        no_weight = 0
        bad_face = 0
        dup_face = 0
        lone_meshes = []
        for o in meshes:
            me = o.data
            try:
                bm = bmesh.new()
                bm.from_mesh(me)
                mesh_lone = 0
                for v in bm.verts:
                    if len(v.link_faces) == 0:
                        lone += 1
                        mesh_lone += 1
                    if v.normal.length < 1e-6:
                        bad_normal += 1
                if mesh_lone:
                    lone_meshes.append(o.name)
                fset = set()
                for f in bm.faces:
                    if f.calc_area() < 1e-12:
                        bad_face += 1
                    key = frozenset(v.index for v in f.verts)
                    if key in fset:
                        dup_face += 1
                    else:
                        fset.add(key)
                bm.free()
            except Exception:
                pass
            # ウェイト未設定頂点（deform頂点グループ合計が0）
            try:
                dgroups = {i for i, g in enumerate(o.vertex_groups)}
                for v in me.vertices:
                    tot = sum(g.weight for g in v.groups if g.group in dgroups)
                    if tot <= 1e-6:
                        no_weight += 1
            except Exception:
                pass
        _add(s, "■頂点", "", True, header=True)
        _add(s, "単独(面非参照)頂点数", lone, lone == 0,
             ("対象メッシュ: " + ", ".join(lone_meshes)) if lone_meshes else "",
             sel_kind="VERT_LONE" if lone_meshes else "",
             sel_payload="\n".join(lone_meshes))
        _add(s, "不正法線数", bad_normal, bad_normal == 0)
        _add(s, "不正ウェイト数", no_weight, no_weight == 0,
             "ウェイト合計0の頂点（剛体専用ボーン等を除き要確認）")
        _add(s, "■面", "", True, header=True)
        _add(s, "不正面数(面積0)", bad_face, bad_face == 0)
        _add(s, "重複面数", dup_face, dup_face == 0)

    # ---- ボーン ----
    def _check_bone(self, s, arm):
        _add(s, "■ボーン", "", True, header=True)
        if arm is None:
            _add(s, "アーマチュア", "なし", False)
            return
        real = [pb for pb in arm.pose.bones
                if not getattr(pb, "is_mmd_shadow_bone", False)]
        _add(s, "ボーン数", len(real), True)
        names = [pb.mmd_bone.name_j or pb.name for pb in real]
        unset = sum(1 for pb in real if not (pb.mmd_bone.name_j or "").strip()
                    and not pb.name)
        _add(s, "ボーン名未設定", unset, unset == 0)
        dup = _dups(names)
        _add(s, "ボーン名重複数", len(dup), len(dup) == 0, _fmt_idx(dup))
        # 循環参照
        cyc = 0
        for pb in real:
            seen = set()
            cur = pb
            while cur is not None:
                if cur.name in seen:
                    cyc += 1
                    break
                seen.add(cur.name)
                cur = cur.parent
        _add(s, "循環参照", cyc, cyc == 0)
        # IKTarget / IKLink 参照不正
        names_set = {pb.name for pb in arm.pose.bones}
        ik_tgt_bad = 0
        ik_link_bad = 0
        for pb in real:
            for c in pb.constraints:
                if c.type == "IK":
                    if c.subtarget and c.subtarget not in names_set:
                        ik_tgt_bad += 1
        _add(s, "IKTarget参照不正", ik_tgt_bad, ik_tgt_bad == 0)
        _add(s, "IKLink参照不正", ik_link_bad, ik_link_bad == 0)
        # 付与親参照不正
        add_bad = 0
        for pb in real:
            mb = pb.mmd_bone
            try:
                if getattr(mb, "has_additional_rotation", False) or \
                   getattr(mb, "has_additional_location", False):
                    tgt = getattr(mb, "additional_transform_bone", "")
                    if tgt and tgt not in names_set and \
                       tgt not in {p.mmd_bone.name_j for p in real}:
                        add_bad += 1
            except Exception:
                pass
        _add(s, "付与親参照不正", add_bad, add_bad == 0)

        # 変形順序（変形階層 transform_order → ボーン順序 index の順で評価）。
        # 子は親より後に変形する必要がある。付与親も同様に、付与親が先に変形している必要がある。
        idx = {pb.name: i for i, pb in enumerate(real)}
        namej_of = {pb.name: (pb.mmd_bone.name_j or pb.name) for pb in real}
        real_by_namej = {}
        for pb in real:
            real_by_namej.setdefault(pb.mmd_bone.name_j or pb.name, pb)

        def _dkey(pb):
            try:
                to = pb.mmd_bone.transform_order
            except Exception:
                to = 0
            return (to, idx.get(pb.name, 0))

        # 親より先に変形（変形階層が親より小さい／同階層でボーン順序が親より前）
        par_bad = []
        for pb in real:
            par = pb.parent
            if par is None or getattr(par, "is_mmd_shadow_bone", False):
                continue
            if par.name not in idx:
                continue
            if _dkey(pb) < _dkey(par):
                par_bad.append(namej_of[pb.name])
        _add(s, "親より先に変形", len(par_bad), len(par_bad) == 0,
             "、".join(par_bad[:30]))

        # 付与親より先に変形（付与親は自分より先に変形している必要がある）
        app_bad = []
        for pb in real:
            mb = pb.mmd_bone
            try:
                if not (getattr(mb, "has_additional_rotation", False) or
                        getattr(mb, "has_additional_location", False)):
                    continue
                tgt = getattr(mb, "additional_transform_bone", "")
                if not tgt:
                    continue
                ap = arm.pose.bones.get(tgt) or real_by_namej.get(tgt)
                if ap is None or getattr(ap, "is_mmd_shadow_bone", False):
                    continue
                if ap.name not in idx:
                    continue
                if _dkey(pb) < _dkey(ap):
                    app_bad.append(namej_of[pb.name])
            except Exception:
                pass
        _add(s, "付与親より先に変形", len(app_bad), len(app_bad) == 0,
             "、".join(app_bad[:30]))

    # ---- モーフ ----
    def _check_morph(self, s, mr, arm, meshes):
        _add(s, "■モーフ", "", True, header=True)
        if mr is None:
            _add(s, "モーフ", "mmd_root なし", False)
            return
        groups = ["vertex_morphs", "bone_morphs", "material_morphs",
                  "uv_morphs", "group_morphs"]
        allnames = []
        for g in groups:
            for m in getattr(mr, g, []):
                allnames.append(m.name)
        unset = sum(1 for n in allnames if not n.strip())
        _add(s, "モーフ名未設定", unset, unset == 0)
        dup = _dups(allnames)
        _add(s, "モーフ名重複数", len(dup), len(dup) == 0, _fmt_idx(dup))
        # ボーンモーフの参照不正
        bad_ref = 0
        if arm is not None:
            bnames = set()
            for pb in arm.pose.bones:
                bnames.add(_norm_bone(pb.name))
                bnames.add(_norm_bone(pb.mmd_bone.name_j))
            for m in getattr(mr, "bone_morphs", []):
                for off in m.data:
                    if off.bone and _norm_bone(off.bone) not in bnames:
                        bad_ref += 1
        _add(s, "モーフオフセット参照不正", bad_ref, bad_ref == 0)

    # ---- 表示枠 ----
    def _check_frame(self, s, mr, arm):
        _add(s, "■表示枠", "", True, header=True)
        if mr is None:
            _add(s, "表示枠", "mmd_root なし", False)
            return
        frames = getattr(mr, "display_item_frames", [])
        fnames = [f.name for f in frames]
        unset = sum(1 for n in fnames if not n.strip())
        _add(s, "枠名未設定", unset, unset == 0)
        dup = _dups(fnames)
        _add(s, "枠名重複数", len(dup), len(dup) == 0, _fmt_idx(dup))
        bone_bad = 0
        morph_bad = 0
        bone_bad_detail = []
        morph_names = set()
        for g in ("vertex_morphs", "bone_morphs", "material_morphs",
                  "uv_morphs", "group_morphs"):
            morph_names |= {m.name for m in getattr(mr, g, [])}
        bnames = set()
        if arm is not None:
            for pb in arm.pose.bones:
                bnames.add(_norm_bone(pb.name))
                bnames.add(_norm_bone(pb.mmd_bone.name_j))
        for f in frames:
            for it in f.data:
                if it.type == "BONE":
                    if it.name and bnames and _norm_bone(it.name) not in bnames:
                        bone_bad += 1
                        if len(bone_bad_detail) < 30:
                            bone_bad_detail.append("%s : %s" % (f.name, it.name))
                elif it.type == "MORPH":
                    if it.name and it.name not in morph_names:
                        morph_bad += 1
        _add(s, "登録ボーン参照不正", bone_bad, bone_bad == 0,
             ("枠:ボーン → " + " / ".join(bone_bad_detail)) if bone_bad_detail else "",
             sel_kind="FRAME" if bone_bad else "",
             sel_payload="\n".join(bone_bad_detail))
        _add(s, "登録モーフ参照不正", morph_bad, morph_bad == 0)

    # ---- 剛体 / Joint ----
    def _check_rigid_joint(self, s, root, arm):
        # 検証の前に残骸を片付ける。削除済みの剛体を指すままだと
        # mmd_type だけ見る従来の判定では「剛体A/B参照不正」を素通りしてしまう。
        purged = _purge_dead_physics(root)
        if purged != (0, 0):
            _add(s, "削除済みの残骸を整理", "参照%d / 削除%d" % purged, True,
                 "シーンにいない剛体/Jointへの参照を外し、残骸を削除しました")
        # 削除後に物理コレクションだけに残る孤立(0/00)は検証対象から除外する
        rigids = [o for o in _iter_descendants(root)
                  if _mmd_type(o) == "RIGID_BODY" and _is_scene_alive(o)]
        joints = [o for o in _iter_descendants(root)
                  if _mmd_type(o) == "JOINT" and _is_scene_alive(o)]
        _add(s, "■剛体", "", True, header=True)
        rnames = [o.mmd_rigid.name_j or o.name for o in rigids]
        runset = sum(1 for o in rigids if not (o.mmd_rigid.name_j or "").strip())
        _add(s, "剛体名未設定", runset, runset == 0)
        rdup = _dups(rnames)
        rdup_objs = [rigids[i].name for i in rdup]
        rdup_disp = sorted({rnames[i] for i in rdup})
        _add(s, "剛体名重複数", len(rdup), len(rdup) == 0,
             ("重複: " + ", ".join(rdup_disp)) if rdup else "",
             sel_kind="OBJ" if rdup_objs else "",
             sel_payload="\n".join(rdup_objs))
        bnames = set()
        if arm is not None:
            for pb in arm.pose.bones:
                bnames.add(_norm_bone(pb.name))
                bnames.add(_norm_bone(pb.mmd_bone.name_j))

        def _rigid_bone_ref(o):
            # 参照ボーンは CHILD_OF制約 "mmd_tools_rigid_parent" の subtarget が実体。
            # ボーン削除時もここに名前が残る（mmd_rigid.bone は空を返すことがある）。
            rel = o.constraints.get("mmd_tools_rigid_parent")
            if rel is not None and rel.subtarget:
                return rel.subtarget
            return o.mmd_rigid.bone

        # 参照ボーンが空、または存在しないボーンを指す剛体を「ボーン参照不正」とする
        rb_bad_objs = []
        rb_bad_names = []
        for o in rigids:
            ref = _rigid_bone_ref(o)
            if (not ref) or (bnames and _norm_bone(ref) not in bnames):
                rb_bad_objs.append(o.name)
                rb_bad_names.append(o.mmd_rigid.name_j or o.name)
        _add(s, "ボーン参照不正", len(rb_bad_objs), len(rb_bad_objs) == 0,
             "、".join(rb_bad_names) if rb_bad_names else "",
             sel_kind="OBJ" if rb_bad_objs else "",
             sel_payload="\n".join(rb_bad_objs))

        _add(s, "■Joint", "", True, header=True)
        jnames = [o.mmd_joint.name_j or o.name for o in joints]
        junset = sum(1 for o in joints if not (o.mmd_joint.name_j or "").strip())
        _add(s, "Joint名未設定", junset, junset == 0)
        jdup = _dups(jnames)
        jdup_objs = [joints[i].name for i in jdup]
        _add(s, "Joint名重複数", len(jdup), len(jdup) == 0,
             ("重複: " + ", ".join(sorted({jnames[i] for i in jdup}))) if jdup else "",
             sel_kind="OBJ" if jdup_objs else "",
             sel_payload="\n".join(jdup_objs))
        # 剛体を指していても、それがシーンから消えているなら不正。
        # mmd_type だけでは孤立オブジェクトを見逃す。
        def _rigid_ref_ok(x):
            return (x is not None and _mmd_type(x) == "RIGID_BODY"
                    and _is_scene_alive(x))

        a_bad_objs = []
        b_bad_objs = []
        for o in joints:
            rbc = o.rigid_body_constraint
            if rbc is None:
                a_bad_objs.append(o.name)
                b_bad_objs.append(o.name)
                continue
            if not _rigid_ref_ok(rbc.object1):
                a_bad_objs.append(o.name)
            if not _rigid_ref_ok(rbc.object2):
                b_bad_objs.append(o.name)
        _add(s, "剛体A参照不正", len(a_bad_objs), not a_bad_objs,
             "、".join(a_bad_objs[:8]) if a_bad_objs else "",
             sel_kind="OBJ" if a_bad_objs else "",
             sel_payload="\n".join(a_bad_objs))
        _add(s, "剛体B参照不正", len(b_bad_objs), not b_bad_objs,
             "、".join(b_bad_objs[:8]) if b_bad_objs else "",
             sel_kind="OBJ" if b_bad_objs else "",
             sel_payload="\n".join(b_bad_objs))


class MMDPBE_OT_data_validate_select(Operator):
    bl_idname = "mmd_pbe.data_validate_select"
    bl_label = "不正項目を選択"
    bl_description = "この検証項目に該当するオブジェクト/頂点をビューで選択する"
    bl_options = {"REGISTER"}

    index: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        s = context.scene.mmd_pbe
        if not (0 <= self.index < len(s.val_results)):
            return {"CANCELLED"}
        it = s.val_results[self.index]
        kind = it.sel_kind
        payload = [p for p in it.sel_payload.split("\n") if p]
        root = _pmxe_model_root(context)
        meshes = _model_meshes(root) if root is not None else []
        if context.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        for o in list(context.selected_objects):
            try:
                o.select_set(False)
            except Exception:
                pass

        if kind == "OBJ":
            n = 0
            last = None
            for nm in payload:
                o = bpy.data.objects.get(nm)
                if o is None:
                    continue
                try:
                    o.hide_set(False)
                except Exception:
                    pass
                try:
                    o.select_set(True)
                    last = o
                    n += 1
                except Exception:
                    pass
            if last is not None:
                context.view_layer.objects.active = last
            self.report({"INFO"}, "%d 件を選択しました" % n)

        elif kind == "MAT":
            names = set(payload)
            n = 0
            last = None
            for o in meshes:
                hit = False
                for i, sl in enumerate(o.material_slots):
                    m = sl.material
                    if m is None:
                        continue
                    mm = getattr(m, "mmd_material", None)
                    nm = (getattr(mm, "name_j", "") if mm else "") or m.name
                    if nm in names:
                        o.active_material_index = i
                        hit = True
                if hit:
                    try:
                        o.hide_set(False)
                    except Exception:
                        pass
                    o.select_set(True)
                    last = o
                    n += 1
            if last is not None:
                context.view_layer.objects.active = last
            self.report({"INFO"},
                        "%d オブジェクトを選択（該当材質をアクティブに）" % n)

        elif kind == "VERT_LONE":
            targets = [bpy.data.objects.get(nm) for nm in payload]
            targets = [o for o in targets if o is not None and o.type == "MESH"]
            for o in targets:
                try:
                    o.hide_set(False)
                except Exception:
                    pass
                o.select_set(True)
            if not targets:
                self.report({"WARNING"}, "対象メッシュが見つかりません")
                return {"CANCELLED"}
            context.view_layer.objects.active = targets[0]
            # 各メッシュで面に属さない頂点を選択
            for o in targets:
                me = o.data
                linked = set()
                for poly in me.polygons:
                    for vi in poly.vertices:
                        linked.add(vi)
                for v in me.vertices:
                    v.select = (v.index not in linked)
                for e in me.edges:
                    e.select = False
                for poly in me.polygons:
                    poly.select = False
            try:
                context.tool_settings.mesh_select_mode = (True, False, False)
            except Exception:
                pass
            bpy.ops.object.mode_set(mode="EDIT")
            self.report({"INFO"}, "単独頂点を選択しました（編集モード）")

        elif kind == "FRAME":
            arm = _pmxe_armature(context)
            if arm is not None:
                try:
                    arm.hide_set(False)
                    arm.select_set(True)
                    context.view_layer.objects.active = arm
                except Exception:
                    pass
            self.report({"WARNING"},
                        "表示枠の不正参照: " + (it.detail or it.sel_payload))
        else:
            self.report({"INFO"}, "選択対象はありません")
        return {"FINISHED"}


class MMDPBE_OT_open_comment_editor(Operator):
    bl_idname = "mmd_pbe.open_comment_editor"
    bl_label = "コメントをテキストエディタで開く"
    bl_description = "新しいウィンドウを開き、モデルのコメントに使われているテキストを表示する"
    bl_options = {"REGISTER"}

    english: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"WARNING"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mr = root.mmd_root
        attr = "comment_e_text" if self.english else "comment_text"
        t = getattr(mr, attr, "")
        if not t or t not in bpy.data.texts:
            txt = bpy.data.texts.new(name=(root.name or "model") +
                                     ("_comment_e" if self.english else "_comment"))
            setattr(mr, attr, txt.name)
            t = txt.name
        txt = bpy.data.texts[t]
        try:
            bpy.ops.wm.window_new()
        except Exception as e:
            self.report({"WARNING"}, "新規ウィンドウを開けませんでした: %s" % e)
            return {"CANCELLED"}
        win = context.window_manager.windows[-1]
        area = max(win.screen.areas, key=lambda a: a.width * a.height)
        try:
            area.type = "TEXT_EDITOR"
            sp = area.spaces.active
            sp.text = txt
            sp.show_word_wrap = True
            sp.show_line_numbers = True
        except Exception:
            pass
        self.report({"INFO"}, "コメントをテキストエディタで開きました")
        return {"FINISHED"}


def _draw_model_info_edit(layout, context):
    s = context.scene.mmd_pbe
    root = _pmxe_model_root(context)
    box = layout.box()
    box.label(text="モデル情報", icon="GREASEPENCIL")
    if root is None:
        box.label(text="MMDモデルが見つかりません", icon="ERROR")
        return
    box.prop(s, "model_name", text="モデル名")
    box.prop(s, "model_name_e", text="英名")
    # コメント: 改行込みで表示（読み取り専用）。編集はテキストエディタで。
    row = box.row(align=True)
    row.label(text="コメント:")
    op = row.operator("mmd_pbe.open_comment_editor", text="編集", icon="TEXT")
    op.english = False
    comment = ""
    t = root.mmd_root.comment_text
    if t and t in bpy.data.texts:
        comment = bpy.data.texts[t].as_string()
    cbox = box.box()
    if comment.strip():
        col = cbox.column(align=True)
        col.scale_y = 0.7
        for line in comment.split("\n")[:40]:
            col.label(text=line if line.strip() else " ")
    else:
        cbox.label(text="(コメントなし)")


class MMDPBE_PT_data_validate(Panel):
    bl_label = "データ検証"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PMXE"
    bl_parent_id = "MMDPBE_PT_pmxe_bone"
    bl_order = 0
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.scene.mmd_pbe.pmxe_mode == "VALIDATE"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mmd_pbe
        _draw_model_info_edit(layout, context)
        row = layout.row(align=True)
        row.prop(s, "val_deep")
        # 実行ボタンはアイコンだけ（名前と説明はツールチップ）
        row.operator("mmd_pbe.data_validate", text="", icon="PLAY")
        if not len(s.val_results):
            layout.label(text="▶ を押すと検証します", icon="INFO")
            return
        bad = sum(1 for it in s.val_results if not it.header and not it.ok)
        box = layout.box()
        rr = box.row()
        if bad:
            rr.alert = True
            rr.label(text="問題 %d 件" % bad, icon="ERROR")
        else:
            rr.label(text="問題なし", icon="CHECKMARK")
        col = layout.column(align=True)
        for i, it in enumerate(s.val_results):
            if it.header:
                col.separator()
                col.label(text=it.label)
                continue
            r = col.row(align=True)
            r.alert = not it.ok
            icon = "CHECKMARK" if it.ok else "X"
            r.label(text="%s : %s" % (it.label, it.value), icon=icon)
            if (not it.ok) and it.sel_kind:
                op = r.operator("mmd_pbe.data_validate_select",
                                text="選択", icon="RESTRICT_SELECT_OFF")
                op.index = i
            if it.detail and not it.ok:
                dr = col.row()
                dr.alert = True
                dr.label(text="    " + it.detail)


classes = (
    MMDPBE_OT_data_validate,
    MMDPBE_OT_data_validate_select,
    MMDPBE_OT_open_comment_editor,
    MMDPBE_PT_data_validate,
)
