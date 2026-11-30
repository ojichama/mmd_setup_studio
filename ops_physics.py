# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_physics module



import bpy
import math
from mathutils import Vector, Euler, Matrix
from bpy.props import BoolProperty, IntProperty, EnumProperty, StringProperty, FloatProperty
from bpy.types import Operator
from .utils import *


class MMDPBE_OT_apply_rigid(Operator):
    bl_idname = "mmd_pbe.apply_rigid"
    bl_label = "剛体に一括適用"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        targets = _checked_objects(context, "RIGID_BODY")
        if not targets:
            self.report({"WARNING"}, "チェックされた剛体がありません")
            return {"CANCELLED"}

        fields = set()
        if s.use_type: fields.add("TYPE")
        if s.use_group: fields.add("GROUP")
        if s.use_mask: fields.add("MASK")
        if s.use_shape: fields.add("SHAPE")
        if s.use_size: fields.add("SIZE")
        if s.use_mass: fields.add("MASS")
        if s.use_friction: fields.add("FRICTION")
        if s.use_restitution: fields.add("RESTITUTION")
        if s.use_lin_damp: fields.add("LIN_DAMP")
        if s.use_ang_damp: fields.add("ANG_DAMP")
        if not fields:
            self.report({"WARNING"}, "適用する項目（左のチェック）が選ばれていません")
            return {"CANCELLED"}

        can_size = context.mode == "OBJECT"
        applied = 0
        size_skipped_mode = False
        for obj in targets:
            if _apply_rigid_fields(obj, s, fields, can_size):
                size_skipped_mode = True
            applied += 1
        _post_apply_refresh(context)

        msg = "%d 件に適用" % applied
        if size_skipped_mode:
            msg += " ※サイズはオブジェクトモードでのみ変更可"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_apply_rigid_field(Operator):
    bl_idname = "mmd_pbe.apply_rigid_field"
    bl_label = "この項目だけ適用"
    bl_description = "この項目だけをチェックした剛体に適用する（左の有効チェックに関わらず確定）"
    bl_options = {"REGISTER", "UNDO"}
    field: EnumProperty(
        items=[(f, f, "") for f in ("TYPE", "GROUP", "MASK", "SHAPE", "SIZE",
                                     "MASS", "FRICTION", "RESTITUTION", "LIN_DAMP", "ANG_DAMP")],
        options={"HIDDEN"},
    )

    def execute(self, context):
        s = context.scene.mmd_pbe
        targets = _checked_objects(context, "RIGID_BODY")
        if not targets:
            self.report({"WARNING"}, "チェックされた剛体がありません")
            return {"CANCELLED"}
        can_size = context.mode == "OBJECT"
        skipped = False
        for obj in targets:
            if _apply_rigid_fields(obj, s, {self.field}, can_size):
                skipped = True
        _post_apply_refresh(context)
        msg = "%s を %d 件に適用" % (self.field, len(targets))
        if skipped:
            msg += " ※サイズはオブジェクトモードでのみ変更可"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# enumの文字列はPython側で参照を保持しないとGCされ表示が文字化けする（Blender既知の罠）。
# またJoint(孤立含む)からは一部の剛体しか辿れないため、シーン全体から剛体を集める。
_JOINT_RIGID_ENUM = [("", "(剛体なし)", "")]


def _joint_rigid_enum_items(self, context):
    global _JOINT_RIGID_ENUM
    rigids = []
    obj = _active_obj(context)
    root = _find_root(obj) if obj is not None else None
    if root is not None:
        rigids = [o for o in _iter_descendants(root) if _mmd_type(o) == "RIGID_BODY"]
    # rootから辿れた剛体に加え、シーン全体の剛体も併合（取りこぼし防止）。
    # ただし削除後に物理コレクションだけに残る孤立(0/00)は除外する。
    rigids += [o for o in bpy.data.objects
               if _mmd_type(o) == "RIGID_BODY" and _is_scene_alive(o)]
    rigids = [o for o in rigids if _is_scene_alive(o)]
    seen = set()
    uniq = []
    for o in rigids:
        if o.name not in seen:
            seen.add(o.name)
            uniq.append(o)
    # 識別子はASCII(連番)、表示名は剛体名（日本語）。連番→剛体名は名前で逆引きできるよう
    # 表示名そのものを識別子に使えないため、グローバルに保持して文字化け/GCを防ぐ。
    items = [(str(i), o.name, "") for i, o in enumerate(_sorted_by_index(uniq))]
    if not items:
        items = [("", "(剛体なし)", "")]
    _JOINT_RIGID_ENUM = items
    return _JOINT_RIGID_ENUM


def _joint_rigid_name_from_id(ident):
    for _id, _name, _desc in _JOINT_RIGID_ENUM:
        if _id == ident:
            return _name
    return None


class MMDPBE_OT_joint_set_rigid(Operator):
    bl_idname = "mmd_pbe.joint_set_rigid"
    bl_label = "接続剛体を選択"
    bl_description = "ジョイントの接続剛体A/Bを設定する（剛体のみから検索選択）"
    bl_property = "rigid"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    slot: EnumProperty(items=[("A", "A", ""), ("B", "B", "")],
                       default="A", options={"HIDDEN"})
    rigid: EnumProperty(name="剛体", items=_joint_rigid_enum_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        obj = _active_obj(context)
        if obj is None or _mmd_type(obj) != "JOINT":
            return {"CANCELLED"}
        rbc = obj.rigid_body_constraint
        if rbc is None:
            return {"CANCELLED"}
        name = _joint_rigid_name_from_id(self.rigid) if self.rigid else None
        tgt = bpy.data.objects.get(name) if name else None
        if tgt is None or _mmd_type(tgt) != "RIGID_BODY":
            self.report({"WARNING"}, "剛体を選択してください")
            return {"CANCELLED"}
        if self.slot == "A":
            rbc.object1 = tgt
        else:
            rbc.object2 = tgt
        _tag_redraw_view3d()
        return {"FINISHED"}


class MMDPBE_OT_joint_copy_rigid(Operator):
    bl_idname = "mmd_pbe.joint_copy_rigid"
    bl_label = "接続剛体を選択中へコピー"
    bl_description = "アクティブのジョイントの接続剛体（A か B）を、一覧で選択中のほかのジョイントにも設定する"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    slot: EnumProperty(items=[("A", "A", ""), ("B", "B", "")],
                       default="A", options={"HIDDEN"})

    def execute(self, context):
        obj = _active_obj(context)
        if obj is None or _mmd_type(obj) != "JOINT" or obj.rigid_body_constraint is None:
            self.report({"WARNING"}, "一覧でジョイントを選んでください")
            return {"CANCELLED"}
        src = obj.rigid_body_constraint
        tgt = src.object1 if self.slot == "A" else src.object2
        if tgt is None:
            self.report({"WARNING"}, "接続剛体%sが未設定です" % self.slot)
            return {"CANCELLED"}
        n = same = 0
        for o in _checked_objects(context, "JOINT"):
            if o is obj:
                continue
            rbc = o.rigid_body_constraint
            if rbc is None:
                continue
            other = rbc.object2 if self.slot == "A" else rbc.object1
            if other is tgt:
                same += 1                  # A と B が同じ剛体になるジョイントは作らない
                continue
            if self.slot == "A":
                rbc.object1 = tgt
            else:
                rbc.object2 = tgt
            n += 1
        if n == 0 and same == 0:
            self.report({"WARNING"}, "一覧でほかのジョイントも選んでください")
            return {"CANCELLED"}
        msg = "接続剛体%s「%s」を %d 件に設定" % (self.slot, tgt.name, n)
        if same:
            msg += "（A と B が同じ剛体になる %d 件は変えていません）" % same
        self.report({"INFO"}, msg)
        _tag_redraw_view3d()
        return {"FINISHED"}


class MMDPBE_OT_bone_flag_toggle(Operator):
    bl_idname = "mmd_pbe.bone_flag_toggle"
    bl_label = "ボーン性能を切替"
    bl_description = "アクティブボーンの性能フラグ（回転/移動/表示/操作）を切り替える"
    bl_options = {"REGISTER", "UNDO"}

    flag: EnumProperty(items=[("ROT", "回転", ""), ("MOV", "移動", ""),
                              ("VIS", "表示", ""), ("CTRL", "操作", ""),
                              ("IK", "IK", "")], options={"HIDDEN"})

    def execute(self, context):
        arm, pb = _pmxe_active_pb(context)
        if pb is None:
            return {"CANCELLED"}
        if self.flag == "ROT":
            rotatable = not all(pb.lock_rotation)
            pb.lock_rotation = [rotatable] * 3      # 回転可→ロック / 不可→解除
        elif self.flag == "MOV":
            movable = not all(pb.lock_location)
            pb.lock_location = [movable] * 3
        elif self.flag == "VIS":
            _pb_set_visible(pb, not _pb_visible(pb))
        elif self.flag == "CTRL":
            if hasattr(pb.mmd_bone, "is_controllable"):
                pb.mmd_bone.is_controllable = not pb.mmd_bone.is_controllable
        elif self.flag == "IK":
            has_ik = any(c.type == "IK" for c in pb.constraints)
            self.report({"INFO"}, "IK: " + ("有り（IK制約で設定）" if has_ik
                                            else "無し。『選択ボーンをキャンセルIK化』等で設定してください"))
        _tag_redraw_view3d()
        return {"FINISHED"}


class MMDPBE_OT_ik_limit_reset(Operator):
    bl_idname = "mmd_pbe.ik_limit_reset"
    bl_label = "IK角度制限を0に"
    bl_description = "このボーンのIK軸制限(ネイティブ ik_min/ik_max)を全軸0にする"
    bl_options = {"REGISTER", "UNDO"}

    bone: StringProperty(default="", options={"HIDDEN"})

    def execute(self, context):
        arm, _pb = _pmxe_active_pb(context)
        if arm is None:
            return {"CANCELLED"}
        lk = arm.pose.bones.get(self.bone)
        if lk is None:
            return {"CANCELLED"}
        for ax in ("x", "y", "z"):
            setattr(lk, "ik_min_" + ax, 0.0)
            setattr(lk, "ik_max_" + ax, 0.0)
        _tag_redraw_view3d()
        return {"FINISHED"}


class MMDPBE_OT_rigid_to_bone(Operator):
    bl_idname = "mmd_pbe.rigid_to_bone"
    bl_label = "剛体位置をボーンへ"
    bl_description = "チェック／ビュー選択した剛体の位置を、関連ボーンの位置へ移動する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        targets = _checked_or_selected(context, "RIGID_BODY")
        if not targets:
            self.report({"WARNING"}, "対象の剛体がありません（チェックまたはビュー選択）")
            return {"CANCELLED"}
        anchor = s.bone_anchor
        moved, nobone = 0, 0
        arm_cache = {}
        for o in targets:
            bone = o.mmd_rigid.bone
            if not bone:
                nobone += 1
                continue
            root = _find_root(o)
            if root not in arm_cache:
                arm_cache[root] = FnModel.find_armature_object(root) if (FnModel and root) else None
            arm = arm_cache[root]
            geo = _bone_world_geometry(arm, bone) if arm else None
            if geo is None:
                nobone += 1
                continue
            head, tail, _bmat = geo
            if anchor == "HEAD":
                pos = head
            elif anchor == "TAIL":
                pos = tail
            else:
                pos = (head + tail) * 0.5
            o.location = pos
            moved += 1
        msg = "%d 件の位置をボーンへ調整" % moved
        if nobone:
            msg += "（ボーン未設定/不明 %d 件スキップ）" % nobone
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_rigid_rot_to_bone(Operator):
    bl_idname = "mmd_pbe.rigid_rot_to_bone"
    bl_label = "剛体角度をボーンへ"
    bl_description = "チェック／ビュー選択した剛体の回転を、関連ボーンの角度に合わせる"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        targets = _checked_or_selected(context, "RIGID_BODY")
        if not targets:
            self.report({"WARNING"}, "対象の剛体がありません（チェックまたはビュー選択）")
            return {"CANCELLED"}
        mode = s.rot_to_bone_mode
        # ローカルZ(0,0,1)をボーンY(向き)へ写す補正回転
        z_to_y = Matrix.Rotation(math.radians(-90.0), 4, "X").to_quaternion()
        rotated, nobone = 0, 0
        arm_cache = {}
        for o in targets:
            bone = o.mmd_rigid.bone
            if not bone:
                nobone += 1
                continue
            root = _find_root(o)
            if root not in arm_cache:
                arm_cache[root] = FnModel.find_armature_object(root) if (FnModel and root) else None
            arm = arm_cache[root]
            geo = _bone_world_geometry(arm, bone) if arm else None
            if geo is None:
                nobone += 1
                continue
            bmw = geo[2]
            rotq = bmw.to_quaternion()
            if mode == "AIM_Z":
                rotq = rotq @ z_to_y
            loc = o.matrix_world.translation.copy()
            o.matrix_world = Matrix.Translation(loc) @ rotq.to_matrix().to_4x4()
            rotated += 1
        _post_apply_refresh(context)
        msg = "%d 件の角度をボーンへ調整" % rotated
        if nobone:
            msg += "（ボーン未設定/不明 %d 件スキップ）" % nobone
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_apply_joint(Operator):
    bl_idname = "mmd_pbe.apply_joint"
    bl_label = "ジョイントに一括適用"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        targets = _checked_objects(context, "JOINT")
        if not targets:
            self.report({"WARNING"}, "チェックされたジョイントがありません")
            return {"CANCELLED"}
        fields = set()
        if s.use_spring_lin: fields.add("SPRING_LIN")
        if s.use_spring_ang: fields.add("SPRING_ANG")
        if s.use_limit_lin: fields.add("LIMIT_LIN")
        if s.use_limit_ang: fields.add("LIMIT_ANG")
        if not fields:
            self.report({"WARNING"}, "適用する項目（左のチェック）が選ばれていません")
            return {"CANCELLED"}
        applied, no_rbc = 0, 0
        for obj in targets:
            if not _apply_joint_fields(obj, s, fields) and ("LIMIT_LIN" in fields or "LIMIT_ANG" in fields):
                no_rbc += 1
            applied += 1
        _post_apply_refresh(context)
        msg = "%d 件に適用" % applied
        if no_rbc:
            msg += " (うち %d 件は物理未構築のため制限値はスキップ)" % no_rbc
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_apply_joint_field(Operator):
    bl_idname = "mmd_pbe.apply_joint_field"
    bl_label = "この項目だけ適用"
    bl_description = "この項目だけをチェックしたジョイントに適用する"
    bl_options = {"REGISTER", "UNDO"}
    field: EnumProperty(
        items=[(f, f, "") for f in ("SPRING_LIN", "SPRING_ANG", "LIMIT_LIN", "LIMIT_ANG")],
        options={"HIDDEN"},
    )

    def execute(self, context):
        s = context.scene.mmd_pbe
        targets = _checked_objects(context, "JOINT")
        if not targets:
            self.report({"WARNING"}, "チェックされたジョイントがありません")
            return {"CANCELLED"}
        no_rbc = 0
        for obj in targets:
            if not _apply_joint_fields(obj, s, {self.field}) and self.field in ("LIMIT_LIN", "LIMIT_ANG"):
                no_rbc += 1
        _post_apply_refresh(context)
        msg = "%s を %d 件に適用" % (self.field, len(targets))
        if no_rbc:
            msg += " (うち %d 件は物理未構築でスキップ)" % no_rbc
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_gradient(Operator):
    bl_idname = "mmd_pbe.gradient"
    bl_label = "グラデーション適用"
    bl_description = ("順序リスト（無ければチェック）の並び順に、自動物理と同じ数値（根元→末端）を"
                      "先頭→末尾で補間して設定する。チェックの入った項目だけ変える")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = _grad_apply(context)
        if n == 0:
            self.report({"WARNING"}, "対象がありません（順序リストへ取得するかチェックしてください）")
            return {"CANCELLED"}
        self.report({"INFO"}, "%d 件にグラデーションを適用" % n)
        return {"FINISHED"}


class MMDPBE_OT_gradient_by_name(Operator):
    bl_idname = "mmd_pbe.gradient_by_name"
    bl_label = "名前順で設定"
    bl_description = ("チェック／ビュー選択中の剛体・ジョイントを名前順（自然順）に並べ、"
                     "自動物理と同じ数値（根元→末端）を先頭→末尾で設定する（順序リストは使いません）")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        objs = _grad_selected_sorted(context)
        if not objs:
            self.report({"WARNING"}, "チェックまたはビュー選択された対象がありません")
            return {"CANCELLED"}
        n = _grad_apply_objs(context, objs)
        first = _grad_disp_name(objs[0])
        last = _grad_disp_name(objs[-1])
        self.report({"INFO"}, "%d 件を名前順で設定（先頭:%s 〜 末尾:%s）" % (n, first, last))
        return {"FINISHED"}


class MMDPBE_OT_show_overlapping(Operator):
    bl_idname = "mmd_pbe.show_overlapping"
    bl_label = "衝突中のみ表示"
    bl_description = ("非衝突グループ設定上ぶつかる組で実際に交差している剛体だけを表示し、"
                     "それ以外を非表示にする")
    bl_options = {"REGISTER"}

    def execute(self, context):
        rigids = [o for o in context.scene.objects if _mmd_type(o) == "RIGID_BODY"]
        if not rigids:
            self.report({"WARNING"}, "剛体が見つかりません")
            return {"CANCELLED"}
        # 隠れた剛体も判定に含めるため一旦すべて表示
        for o in rigids:
            o.hide_set(False)
        over, blue, _ = _compute_overlaps(context)
        colored = over | blue
        shown = 0
        for o in rigids:
            if o.name in colored:
                o.hide_set(False)
                shown += 1
            else:
                o.hide_set(True)
        _tag_redraw_view3d()
        self.report({"INFO"}, "衝突中の剛体 %d 件のみ表示しました" % shown)
        return {"FINISHED"}


class MMDPBE_OT_recolor_rigid_mats(Operator):
    bl_idname = "mmd_pbe.recolor_rigid_mats"
    bl_label = "剛体色をPMXE配色に"
    bl_description = ("mmd_toolsの剛体マテリアル(mmd_tools_rigid_N)のサーフェス色を、"
                     "PMXEのグループ配色に合わせて変更する")
    bl_options = {"REGISTER"}

    def execute(self, context):
        cnt = 0
        for n in range(len(_GROUP_PALETTE)):
            if bpy.data.materials.get("mmd_tools_rigid_%d" % n) is None:
                continue
            _pmxe_color_rigid_group(n)
            cnt += 1
        _tag_redraw_view3d()
        self.report({"INFO"}, "剛体マテリアル %d 件をPMXE配色に変更しました" % cnt)
        return {"FINISHED"}


class MMDPBE_OT_connect_joints(Operator):
    bl_idname = "mmd_pbe.connect_joints"
    bl_label = "接続ジョイントを作成"
    bl_description = "接続リストの順番（無ければチェックした剛体）で連結するジョイントを生成する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, rb_mod, MoveObject = _import_mmd_tools_api()
        if model_mod is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        FnModel = model_mod.FnModel
        FnRigidBody = rb_mod.FnRigidBody

        # 接続リストがあればその順、無ければチェックした剛体（リスト順）
        if len(s.con_items) > 0:
            rigids = [it.obj for it in s.con_items
                      if it.obj is not None and _mmd_type(it.obj) == "RIGID_BODY"]
        else:
            rigids = [it.obj for it in s.items
                      if it.select and it.obj is not None and _mmd_type(it.obj) == "RIGID_BODY"]
        if s.con_order == "REVERSE":
            rigids = list(reversed(rigids))
        if len(rigids) < 2:
            self.report({"WARNING"}, "接続リストに剛体を2つ以上入れてください")
            return {"CANCELLED"}

        root = _find_root(rigids[0])
        if root is None:
            self.report({"ERROR"}, "MMDモデルのROOTが見つかりません")
            return {"CANCELLED"}

        pairs = [(rigids[i], rigids[i + 1]) for i in range(len(rigids) - 1)]
        if s.con_loop and len(rigids) >= 2:
            pairs.append((rigids[-1], rigids[0]))

        ctx = context
        joint_group = FnModel.ensure_joint_group_object(ctx, root)
        disp = FnModel.get_empty_display_size(root)
        base_index = _next_index(context, root, "JOINT")

        created = 0
        for k, (a, b) in enumerate(pairs):
            name = "%s%s->%s" % (s.con_prefix, a.mmd_rigid.name_j, b.mmd_rigid.name_j)
            mid = (a.location + b.location) * 0.5
            jobj = FnRigidBody.new_joint_object(ctx, joint_group, disp)
            FnRigidBody.setup_joint_object(
                obj=jobj, name=name, name_e="", location=mid, rotation=b.rotation_euler.copy(),
                rigid_a=a, rigid_b=b,
                maximum_location=Vector((0, 0, 0)), minimum_location=Vector((0, 0, 0)),
                maximum_rotation=Euler((0, 0, 0)), minimum_rotation=Euler((0, 0, 0)),
                spring_angular=Vector((0, 0, 0)), spring_linear=Vector((0, 0, 0)),
            )
            jobj.hide_set(True)
            if MoveObject is not None:
                MoveObject.set_index(jobj, base_index + k)
            created += 1

        self.report({"INFO"}, "接続ジョイントを %d 本作成しました（リスト更新で表示）" % created)
        return {"FINISHED"}


class MMDPBE_OT_joint_align(Operator):
    bl_idname = "mmd_pbe.joint_align"
    bl_label = "ジョイント整列"
    bl_description = "選択ジョイントを接続剛体A/Bの角度・位置・中点へ合わせる"
    bl_options = {"REGISTER", "UNDO"}
    mode: EnumProperty(
        items=[
            ("ROT_A", "回転→A", "接続剛体Aの角度へ回転"),
            ("ROT_B", "回転→B", "接続剛体Bの角度へ回転"),
            ("LOC_A", "位置→A", "接続剛体Aの位置へ移動"),
            ("LOC_B", "位置→B", "接続剛体Bの位置へ移動"),
            ("LOC_MID", "位置→中点", "接続剛体A・Bの中点へ移動"),
        ],
        options={"HIDDEN"},
    )

    def execute(self, context):
        targets = _checked_objects(context, "JOINT")
        if not targets:
            self.report({"WARNING"}, "チェックされたジョイントがありません")
            return {"CANCELLED"}
        n, skipped = 0, 0
        for j in targets:
            rbc = j.rigid_body_constraint
            a = rbc.object1 if rbc else None
            b = rbc.object2 if rbc else None
            need_b = self.mode in {"ROT_B", "LOC_B", "LOC_MID"}
            need_a = self.mode in {"ROT_A", "LOC_A", "LOC_MID"}
            if (need_a and a is None) or (need_b and b is None):
                skipped += 1
                continue
            if self.mode == "ROT_A":
                j.rotation_euler = a.rotation_euler.copy()
            elif self.mode == "ROT_B":
                j.rotation_euler = b.rotation_euler.copy()
            elif self.mode == "LOC_A":
                j.location = a.location.copy()
            elif self.mode == "LOC_B":
                j.location = b.location.copy()
            elif self.mode == "LOC_MID":
                j.location = (a.location + b.location) * 0.5
            n += 1
        msg = "%d 件を整列" % n
        if skipped:
            msg += " (接続剛体が無い %d 件はスキップ)" % skipped
        self.report({"INFO"}, msg)
        return {"FINISHED"}


        self.report({"INFO"}, msg)
        return {"FINISHED"}


def _sym_mloc(o):
    return Vector((-o.location.x, o.location.y, o.location.z))


def _sym_mrot(o):
    e = o.rotation_euler
    return Euler((e.x, -e.y, -e.z))


def _sym_name(o):
    return o.mmd_rigid.name_j if _mmd_type(o) == "RIGID_BODY" else o.mmd_joint.name_j


def _sym_plan(context, mt, targets, tol):
    """選んだ項目を基準にして、(基準, 反対側 or None) の組を作る。

    ・側は名前（左/右/.L/.R）で決め、名前に左右が無ければ X の位置で決める
    ・反対側は、まず左右を入れ替えた名前で探し、見つからなければ X を反転した位置の近くで探す
    ・ある組の両側を選んでいたら、アクティブな項目の側を基準にする
      （アクティブが選択に無ければ、多く選んでいる側。同数なら左）
    戻り値: (root, pairs, skipped)。skipped は {"center": 件数, "dup": 件数}"""
    root = _find_root(targets[0])
    all_same = [o for o in context.scene.objects if _mmd_type(o) == mt and _find_root(o) is root]
    left_sign = _detect_left_sign(all_same, _sym_name)
    by_name = {_sym_name(o): o for o in all_same}
    cands = [(o, o.location.copy()) for o in all_same]

    def side(o):
        sd = _name_side(_sym_name(o))
        if sd:
            return sd
        x = o.location.x * left_sign
        return "L" if x > 1e-4 else ("R" if x < -1e-4 else "")

    import re as _re

    def base(nm):
        # 左右を外した名前（左/右 と、末尾の .L/_L/.R/_R）
        return _re.sub(r"[._][LR](\.\d+)?$", "", nm.replace("左", "").replace("右", ""))

    def partner(o):
        nm = _sym_name(o)
        fname, ch = _flip_side(nm)
        if ch:
            p = by_name.get(fname)
            if p is not None and p is not o:
                return p
        if not _name_side(nm):
            # 名前に左右が無いときは、位置で見つけた相手も、左右を外した名前が同じものだけ。
            # 別の剛体（モデル B の上着の J_5_1 など）がたまたま反対の位置にあると、上書きして名前まで変えた
            same = [(c, l) for c, l in cands if base(_sym_name(c)) == nm]
            return _nearest_pos_target(_sym_mloc(o), same, o, tol, o.location.x)
        return _nearest_pos_target(_sym_mloc(o), cands, o, tol, o.location.x)

    skipped = {"center": 0, "dup": 0}
    tset = set(targets)
    sides = {o: side(o) for o in targets}
    act = context.view_layer.objects.active
    pref = sides.get(act, "") if act in tset else ""
    if not pref:
        nl = sum(1 for v in sides.values() if v == "L")
        nr = sum(1 for v in sides.values() if v == "R")
        pref = "R" if nr > nl else "L"
    pairs, used = [], set()
    for o in targets:
        if not sides[o]:
            skipped["center"] += 1          # 真ん中にあって左右が決まらない
            continue
        p = partner(o)
        if p is not None and p in tset and sides.get(p) != sides[o] and sides[o] != pref:
            skipped["dup"] += 1             # 両側を選んでいる組は、優先する側だけを基準にする
            continue
        if o in used:
            continue
        used.add(o)
        if p is not None:
            used.add(p)
        pairs.append((o, p))
    return root, pairs, skipped


def _sym_bone_maps(arm):
    bone2mmd, mmd2bone, bnames = {}, {}, set()
    if arm:
        for pb in arm.pose.bones:
            bnames.add(pb.name)
            nj = getattr(getattr(pb, "mmd_bone", None), "name_j", "") or ""
            bone2mmd[pb.name] = nj if nj else pb.name
            mmd2bone.setdefault(nj if nj else pb.name, pb.name)
            mmd2bone.setdefault(pb.name, pb.name)

    def flip_bone(bname):
        if not bname:
            return bname
        fl, ch = _flip_side(bone2mmd.get(bname, bname))
        if ch and fl in mmd2bone:
            return mmd2bone[fl]
        fb, cb = _flip_side(bname)
        if cb and fb in bnames:
            return fb
        return bname  # 反対側ボーンが無ければ元のボーン
    return flip_bone


def _sym_apply_rigid(src, tgt, flip_bone, do_xform, do_set, do_group, do_nongroup, can_size):
    """既にある反対側の剛体へ、基準の剛体を左右反転して写す。サイズを写せなかったら False。"""
    if do_xform:
        tgt.location = _sym_mloc(src)
        tgt.rotation_euler = _sym_mrot(src)
    if not do_set:
        return True
    mr, tmr = src.mmd_rigid, tgt.mmd_rigid
    if do_group:
        tmr.collision_group_number = mr.collision_group_number
        tmr.collision_group_mask = list(mr.collision_group_mask)
    if not do_nongroup:
        return True
    tmr.type = mr.type
    tmr.bone = flip_bone(mr.bone)
    ok = True
    if can_size:
        try:
            tmr.shape = mr.shape
            tgt.data.clear_geometry()
            tmr.size = Vector(mr.size)
        except Exception:
            pass
    else:
        ok = False
    srb, trb = src.rigid_body, tgt.rigid_body
    if srb and trb:
        trb.mass = srb.mass
        trb.friction = srb.friction
        trb.restitution = srb.restitution
        trb.linear_damping = _clamp_damp(srb.linear_damping)
        trb.angular_damping = _clamp_damp(srb.angular_damping)
    return ok


def _sym_apply_joint(src, tgt, do_xform, do_set):
    if do_xform:
        tgt.location = _sym_mloc(src)
        tgt.rotation_euler = _sym_mrot(src)
    if do_set:
        mj, tmj = src.mmd_joint, tgt.mmd_joint
        tmj.spring_linear = Vector(mj.spring_linear)
        tmj.spring_angular = Vector(mj.spring_angular)
        src_rbc, tgt_rbc = src.rigid_body_constraint, tgt.rigid_body_constraint
        if src_rbc and tgt_rbc:
            for a in "xyz":
                for lim in ("lower", "upper"):
                    for kind in ("lin", "ang"):
                        attr = "limit_%s_%s_%s" % (kind, a, lim)
                        setattr(tgt_rbc, attr, getattr(src_rbc, attr))


def _sym_copy_tags(src, new):
    """元の剛体・ジョイントに付いているこのアドオンの印（mmd_pbe_*）を、反対側に作ったものへ写す。
    写さないと、反対側は「このアドオンで作っていない剛体」とみなされ、太らせる・貫通回避などの対象から外れた
    （モデル D の 000〜003_右上半身、2026-11-27）。位置の覚え（mmd_pbe_loc0）は鏡にならないので写さない"""
    for k in list(src.keys()):
        # 「剛体・ジョイントだけ選ぶ」の印（選べなくした印）も写さない。新しい側は選べるので、印だけ残ると食い違う
        if not k.startswith("mmd_pbe_") or k in ("mmd_pbe_loc0", "mmd_pbe_selonly_locked"):
            continue
        try:
            v = src[k]
            new[k] = v.to_dict() if hasattr(v, "to_dict") else (v.to_list() if hasattr(v, "to_list") else v)
        except Exception:
            pass


def _sym_create(context, mt, root, srcs, tol):
    """反対側が無い基準から、反対側を新しく作る。戻り値: (作った数, 左右名称なし, 相手の剛体なしの一覧)"""
    model_mod, rb_mod, MoveObject = _import_mmd_tools_api()
    FnModel = model_mod.FnModel
    FnRigidBody = rb_mod.FnRigidBody
    arm = FnModel.find_armature_object(root)
    created, noside, missing = 0, 0, []
    if mt == "RIGID_BODY":
        flip_bone = _sym_bone_maps(arm)
        existing = {o.mmd_rigid.name_j for o in context.scene.objects
                    if _mmd_type(o) == "RIGID_BODY" and _find_root(o) is root}
        group = FnModel.ensure_rigid_group_object(context, root)
        base = _next_index(context, root, "RIGID_BODY")
        shape_i = {"SPHERE": 0, "BOX": 1, "CAPSULE": 2}
        for src in srcs:
            mr = src.mmd_rigid
            fname, ch = _flip_side(mr.name_j)
            if not ch or fname in existing:
                noside += 1                 # 名前に左右が無いと、作る剛体の名前を決められない
                continue
            fe, _c = _flip_side(mr.name_e)
            rb = src.rigid_body
            new = FnRigidBody.new_rigid_body_object(context, group)
            FnRigidBody.setup_rigid_body_object(
                obj=new, shape_type=shape_i[mr.shape], location=_sym_mloc(src), rotation=_sym_mrot(src),
                size=Vector(mr.size), dynamics_type=int(mr.type),
                collision_group_number=mr.collision_group_number,
                collision_group_mask=list(mr.collision_group_mask),
                name=fname, name_e=fe, bone=flip_bone(mr.bone),
                mass=(rb.mass if rb else 1.0), friction=(rb.friction if rb else 0.5),
                angular_damping=_clamp_damp(rb.angular_damping if rb else 0.1),
                linear_damping=_clamp_damp(rb.linear_damping if rb else 0.04),
                bounce=(rb.restitution if rb else 0.0),
            )
            _sym_copy_tags(src, new)
            new.hide_set(True)
            # 追加した剛体は PMXE のグループ色で表示する
            _pmxe_color_rigid_group(mr.collision_group_number)
            if MoveObject:
                MoveObject.set_index(new, base + created)
            existing.add(fname)
            created += 1
        return created, noside, missing
    rigids = [o for o in context.scene.objects if _mmd_type(o) == "RIGID_BODY" and _find_root(o) is root]
    rig_by = {o.mmd_rigid.name_j: o for o in rigids}
    rig_cands = [(o, o.location.copy()) for o in rigids]

    def other_rigid(r):
        # 剛体の反対側: 名前を入れ替えて探し、無ければ X を反転した位置の近く。真ん中の剛体はそのもの
        if r is None:
            return None
        fname, ch = _flip_side(r.mmd_rigid.name_j)
        if ch and fname in rig_by:
            return rig_by[fname]
        if abs(r.location.x) <= 1e-4:
            return r
        return _nearest_pos_target(_sym_mloc(r), rig_cands, r, tol, r.location.x)

    existing = {o.mmd_joint.name_j for o in context.scene.objects
                if _mmd_type(o) == "JOINT" and _find_root(o) is root}
    jgroup = FnModel.ensure_joint_group_object(context, root)
    disp = FnModel.get_empty_display_size(root)
    base = _next_index(context, root, "JOINT")
    for src in srcs:
        mj = src.mmd_joint
        fname, ch = _flip_side(mj.name_j)
        if not ch or fname in existing:
            noside += 1
            continue
        rbc = src.rigid_body_constraint
        ra = other_rigid(rbc.object1 if rbc else None)
        rbb = other_rigid(rbc.object2 if rbc else None)
        if ra is None or rbb is None:
            missing.append(fname)
            continue
        fe, _c = _flip_side(mj.name_e)
        # 制限・バネはコピー（対称が大半のため鏡像として正しい）
        max_loc = Vector((rbc.limit_lin_x_upper, rbc.limit_lin_y_upper, rbc.limit_lin_z_upper))
        min_loc = Vector((rbc.limit_lin_x_lower, rbc.limit_lin_y_lower, rbc.limit_lin_z_lower))
        max_rot = Euler((rbc.limit_ang_x_upper, rbc.limit_ang_y_upper, rbc.limit_ang_z_upper))
        min_rot = Euler((rbc.limit_ang_x_lower, rbc.limit_ang_y_lower, rbc.limit_ang_z_lower))
        new = FnRigidBody.new_joint_object(context, jgroup, disp)
        FnRigidBody.setup_joint_object(
            obj=new, name=fname, name_e=fe, location=_sym_mloc(src), rotation=_sym_mrot(src),
            rigid_a=ra, rigid_b=rbb,
            maximum_location=max_loc, minimum_location=min_loc,
            maximum_rotation=max_rot, minimum_rotation=min_rot,
            spring_angular=Vector(mj.spring_angular), spring_linear=Vector(mj.spring_linear),
        )
        _sym_copy_tags(src, new)
        new.hide_set(True)
        if MoveObject:
            MoveObject.set_index(new, base + created)
        existing.add(fname)
        created += 1
    return created, noside, missing


def _sym_force_side(context, root, pairs):
    """名前に 左・右・L・R の無い剛体へ、位置で決まる側の「左」「右」を付ける（反対側を作れるように）。
    ユーザー指示 2026-11-27「名前に左やLや右、Rがない場合、強制的に左や右といった名前を付けて対象がなければつくるように」。
    日本語名は先頭に 左／右、英語名は末尾に _L／_R。オブジェクト名の番号（NNN_）は残す。真ん中（X がほぼ 0）は付けない。
    戻り値: 名前を付けた数"""
    import re as _re
    all_same = [o for o in context.scene.objects if _mmd_type(o) == "RIGID_BODY" and _find_root(o) is root]
    left_sign = _detect_left_sign(all_same, _sym_name)
    n = 0
    for pair in pairs:
        for o in pair:
            if o is None or _name_side(o.mmd_rigid.name_j):
                continue
            x = o.location.x * left_sign
            sd = "L" if x > 1e-4 else ("R" if x < -1e-4 else "")
            if not sd:
                continue
            mr = o.mmd_rigid
            new = ("左" if sd == "L" else "右") + mr.name_j
            mr.name_j = new
            if mr.name_e and not _name_side(mr.name_e):
                mr.name_e = mr.name_e + ("_L" if sd == "L" else "_R")
            m = _re.match(r"^(\d{3}_)", o.name)
            o.name = (m.group(1) if m else "") + new
            n += 1
    return n


class MMDPBE_OT_symmetrize(Operator):
    bl_idname = "mmd_pbe.symmetrize"
    bl_label = "左右対称化"
    bl_description = ("選んだ剛体／ジョイントを基準に、反対側へ左右反転して写す。"
                      "反対側が無ければ新しく作る。基準の側は選んだもので決まる"
                      "（両側を選んだ組はアクティブな側が基準）")
    bl_options = {"REGISTER", "UNDO"}

    group_mode: EnumProperty(
        name="グループの扱い",
        items=[("INCLUDE", "含む", "グループ関連も含めて対称化。反対側が無ければ作る"),
               ("EXCLUDE", "グループ関連以外", "グループ番号・非衝突グループは変更せず、それ以外を対称化"),
               ("ONLY", "グループ関連のみ", "グループ番号・非衝突グループのみを対称化（位置・物理などは変更しない）")],
        default="INCLUDE")

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, rb_mod, _mo = _import_mmd_tools_api()
        if model_mod is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        targets = _checked_or_selected(context, mt)
        if not targets:
            self.report({"WARNING"}, "チェックまたはビュー選択された項目がありません")
            return {"CANCELLED"}
        root, pairs, skipped = _sym_plan(context, mt, targets, s.sym_pos_tol)
        if root is None:
            self.report({"ERROR"}, "MMDモデルのROOTが見つかりません")
            return {"CANCELLED"}
        # 剛体の名前に左右が無ければ、位置で決まる側の 左／右 を付ける（反対側も。無ければ下で作る）
        named = _sym_force_side(context, root, pairs) if (mt == "RIGID_BODY" and self.group_mode == "INCLUDE") else 0

        scope = s.sym_scope
        do_xform = scope in ("ALL", "TRANSFORM")
        do_set = scope in ("ALL", "SETTINGS")
        gm = self.group_mode
        do_group = (gm in ("INCLUDE", "ONLY")) and mt == "RIGID_BODY"
        do_nongroup = gm in ("INCLUDE", "EXCLUDE")
        if gm == "ONLY":
            # グループ関連のみ：位置・回転や他設定は触らず、グループのみ反映
            do_xform = False
            do_set = (mt == "RIGID_BODY")

        done, size_skipped = 0, False
        flip_bone = _sym_bone_maps(model_mod.FnModel.find_armature_object(root)) if mt == "RIGID_BODY" else None
        can_size = context.mode == "OBJECT"
        for src, tgt in pairs:
            if tgt is None:
                continue
            if mt == "RIGID_BODY":
                if not _sym_apply_rigid(src, tgt, flip_bone, do_xform, do_set, do_group, do_nongroup, can_size):
                    size_skipped = True
            else:
                _sym_apply_joint(src, tgt, do_xform, do_set)
            done += 1
        # 反対側が無いものは作る（グループだけを写すボタンのときは作らない）
        lonely = [src for src, tgt in pairs if tgt is None]
        created, noside, missing = 0, 0, []
        if lonely and gm == "INCLUDE":
            created, noside, missing = _sym_create(context, mt, root, lonely, s.sym_pos_tol)
        elif lonely:
            noside = len(lonely)

        kind = "剛体" if mt == "RIGID_BODY" else "ジョイント"
        msg = "%s: 反映 %d 件・新規 %d 件" % (kind, done, created)
        if named:
            msg += "・名前に左右を付けた %d 件" % named
        extra = []
        if skipped["dup"]:
            extra.append("両側を選んだ組の反対側 %d" % skipped["dup"])
        if skipped["center"]:
            extra.append("真ん中で左右なし %d" % skipped["center"])
        if noside:
            extra.append("反対側が見つからず作れない %d" % noside)
        if missing:
            extra.append("反対側の剛体なし %d" % len(missing))
        if extra:
            msg += "（スキップ: " + " / ".join(extra) + "）"
        if size_skipped:
            msg += " ※サイズはオブジェクトモードでのみ変更可"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_mirror(Operator):
    bl_idname = "mmd_pbe.mirror"
    bl_label = "左右ミラー生成"
    bl_description = "選んだ剛体/ジョイントの反対側が無ければ作る（既にある反対側は変えない）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, rb_mod, _mo = _import_mmd_tools_api()
        if model_mod is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        targets = _checked_or_selected(context, mt)
        if not targets:
            self.report({"WARNING"}, "チェックまたはビュー選択された項目がありません")
            return {"CANCELLED"}
        root, pairs, _sk = _sym_plan(context, mt, targets, s.sym_pos_tol)
        lonely = [src for src, tgt in pairs if tgt is None]
        created, noside, missing = _sym_create(context, mt, root, lonely, s.sym_pos_tol) if lonely else (0, 0, [])
        msg = "%d 件をミラー生成（既存 %d）" % (created, len(pairs) - len(lonely))
        if noside or missing:
            msg += "（スキップ: 左右名称なし %d / 反対側剛体なし %d）" % (noside, len(missing))
        self.report({"INFO"}, msg)
        return {"FINISHED"}


def _flip_bone_name(name):
    """ボーン名の左右を反転（左右名が無ければそのまま）。"""
    if not name:
        return name
    fl, _ = _flip_side(name)
    return fl


def _mirror_mmd_bone(src_pb, tgt_pb):
    """mmd_bone 設定を左右対称にコピー（軸はX反転、参照ボーン名は左右反転）。"""
    sm, tm = src_pb.mmd_bone, tgt_pb.mmd_bone
    tm.transform_order = sm.transform_order
    tm.is_controllable = sm.is_controllable
    tm.transform_after_dynamics = sm.transform_after_dynamics
    tm.is_tip = sm.is_tip
    tm.ik_rotation_constraint = sm.ik_rotation_constraint
    tm.has_additional_rotation = sm.has_additional_rotation
    tm.has_additional_location = sm.has_additional_location
    tm.additional_transform_influence = sm.additional_transform_influence
    if sm.name_e:
        tm.name_e = _flip_bone_name(sm.name_e)
    # 固定軸（X反転）
    tm.enabled_fixed_axis = sm.enabled_fixed_axis
    fa = sm.fixed_axis
    tm.fixed_axis = (-fa[0], fa[1], fa[2])
    # ローカル軸（X反転）
    tm.enabled_local_axes = sm.enabled_local_axes
    lx, lz = sm.local_axis_x, sm.local_axis_z
    tm.local_axis_x = (-lx[0], lx[1], lx[2])
    tm.local_axis_z = (-lz[0], lz[1], lz[2])
    # 付与親（参照名を左右反転）
    tm.additional_transform_bone = _flip_bone_name(sm.additional_transform_bone)
    # 表示先
    tm.display_connection_type = sm.display_connection_type
    tm.display_connection_bone = _flip_bone_name(sm.display_connection_bone)


def _mirror_ik(src_pb, tgt_pb):
    """IK角度制限/ロック/剛性を直接コピーし、IK制約をターゲット左右反転で対称化。"""
    for ax in ("x", "y", "z"):
        setattr(tgt_pb, "use_ik_limit_" + ax, getattr(src_pb, "use_ik_limit_" + ax))
        setattr(tgt_pb, "ik_min_" + ax, getattr(src_pb, "ik_min_" + ax))
        setattr(tgt_pb, "ik_max_" + ax, getattr(src_pb, "ik_max_" + ax))
        setattr(tgt_pb, "lock_ik_" + ax, getattr(src_pb, "lock_ik_" + ax))
        setattr(tgt_pb, "ik_stiffness_" + ax, getattr(src_pb, "ik_stiffness_" + ax))
    src_iks = [c for c in src_pb.constraints if c.type == "IK"]
    tgt_iks = [c for c in tgt_pb.constraints if c.type == "IK"]
    for i, sc in enumerate(src_iks):
        tc = tgt_iks[i] if i < len(tgt_iks) else tgt_pb.constraints.new("IK")
        tc.name = sc.name
        tc.target = sc.target
        tc.subtarget = _flip_bone_name(sc.subtarget)
        tc.pole_target = sc.pole_target
        tc.pole_subtarget = _flip_bone_name(sc.pole_subtarget)
        tc.pole_angle = sc.pole_angle
        tc.iterations = sc.iterations
        tc.chain_count = sc.chain_count
        tc.use_tail = sc.use_tail
        tc.use_location = sc.use_location
        tc.use_rotation = sc.use_rotation
        tc.use_stretch = sc.use_stretch
        tc.weight = sc.weight
        tc.orient_weight = sc.orient_weight
        tc.influence = sc.influence
        tc.mute = sc.mute
        tc.enabled = sc.enabled
        for a in ("lock_location_x", "lock_location_y", "lock_location_z",
                  "lock_rotation_x", "lock_rotation_y", "lock_rotation_z"):
            setattr(tc, a, getattr(sc, a))


class MMDPBE_OT_bone_symmetrize(Operator):
    bl_idname = "mmd_pbe.bone_symmetrize"
    bl_label = "ボーン左右対称化"
    bl_description = "選択したボーンを基準に、反対側の同名ボーン(.L↔.R / 左↔右)の位置・親・MMD設定・IKを左右対称へ揃える。親/付与親/表示先などの参照ボーンも左右反転する"
    bl_options = {"REGISTER", "UNDO"}

    def _find_arm(self, context):
        ao = context.active_object
        if ao is not None and ao.type == "ARMATURE":
            return ao
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        root = _find_root(ao) if ao else None
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
        if root is not None and FnModel:
            return FnModel.find_armature_object(root)
        return None

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = self._find_arm(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません（アーマチュアを選択してください）")
            return {"CANCELLED"}

        # 選択ボーン名を取得（現在のモードに依らず）
        sel = _arm_selected_bone_names(arm)
        if not sel:
            self.report({"WARNING"}, "基準となるボーンを選択してください（編集/ポーズモードで片側を選択）")
            return {"CANCELLED"}

        do_pos = s.bone_sym_pos
        do_roll = s.bone_sym_roll
        do_mmd = s.bone_sym_mmd
        do_ik = s.bone_sym_ik
        if not (do_pos or do_roll or do_mmd or do_ik):
            self.report({"WARNING"}, "対称化する項目（位置/ロール/MMD設定/IK）を選んでください")
            return {"CANCELLED"}

        # 有効な (src, tgt) ペアを先に確定
        bnames = {b.name for b in arm.data.bones}
        pairs = []
        skipped_noside = skipped_missing = 0
        for name in sel:
            fname, ch = _flip_side(name)
            if not ch:
                skipped_noside += 1
                continue
            if fname not in bnames:
                skipped_missing += 1
                continue
            pairs.append((name, fname))

        prev_active = context.view_layer.objects.active
        prev_obj = context.object
        prev_mode = prev_obj.mode if prev_obj else "OBJECT"
        if prev_obj is not None and prev_obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        # フェーズ1: 位置/ロール/親（編集ボーン）
        # ※親の対称化はMMD設定(do_mmd)に含める（付与親/表示先と同じく参照の左右反転）
        if (do_pos or do_roll or do_mmd) and pairs:
            context.view_layer.objects.active = arm
            bpy.ops.object.mode_set(mode="EDIT")
            ebs = arm.data.edit_bones

            def _is_ancestor(eb, of_eb):
                p = eb
                while p is not None:
                    if p == of_eb:
                        return True
                    p = p.parent
                return False

            for sname, tname in pairs:
                src = ebs.get(sname)
                tgt = ebs.get(tname)
                if src is None or tgt is None:
                    continue
                if do_pos:
                    sh, st = src.head, src.tail
                    tgt.head = (-sh.x, sh.y, sh.z)
                    tgt.tail = (-st.x, st.y, st.z)
                if do_roll:
                    tgt.roll = -src.roll
                if do_mmd:
                    # 親ボーンも左右反転（中央ボーンは同名のまま）
                    sp = src.parent
                    if sp is None:
                        tgt.parent = None
                    else:
                        pe = ebs.get(_flip_bone_name(sp.name))
                        # 自己参照/循環を避けつつ設定
                        if pe is not None and pe != tgt and not _is_ancestor(pe, tgt):
                            tgt.parent = pe
                    try:
                        tgt.use_connect = src.use_connect
                    except Exception:
                        pass
            bpy.ops.object.mode_set(mode="OBJECT")

        # フェーズ2: MMD設定 / IK（ポーズボーン）
        if (do_mmd or do_ik) and pairs:
            pbs = arm.pose.bones
            for sname, tname in pairs:
                src = pbs.get(sname)
                tgt = pbs.get(tname)
                if src is None or tgt is None:
                    continue
                if do_mmd:
                    _mirror_mmd_bone(src, tgt)
                if do_ik:
                    _mirror_ik(src, tgt)

        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        _tag_redraw_view3d()

        parts = []
        if do_pos: parts.append("位置")
        if do_roll: parts.append("ロール")
        if do_mmd: parts.append("MMD設定")
        if do_ik: parts.append("IK")
        msg = "ボーン %d 件を左右対称化（%s）" % (len(pairs), "・".join(parts))
        extra = []
        if skipped_noside:
            extra.append("左右名称なし %d" % skipped_noside)
        if skipped_missing:
            extra.append("反対側ボーンなし %d" % skipped_missing)
        if extra:
            msg += "（スキップ: " + " / ".join(extra) + "）"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


def _ik_hide(pb):
    """ポーズボーンを非表示にする（Blender 5 はポーズボーン側、4 はボーン側）。"""
    try:
        pb.hide = True
    except Exception:
        pb.bone.hide = True


def _ik_setup(arm, s, owner, handle, tip, chain, use_tail, show=False):
    """作ったIKを、mmd_tools が PMX から読み込んだIKと同じ形にする。

    ・IK 制約: 繰り返し = ループ回数 × モデルのIKループ係数、単位角は IK 制約を持つボーンの mmd_bone へ
    ・角度制限: 制限が入っているリンクにだけ mmd_ik_limit_override を付ける
    ・IK先の mmd_ik_target_override は書き出し用の目印なので、ミュート・影響 0（有効だと Blender で IK先が回る）
    ・IK と IK先は、非表示・移動不可・先端扱い（親に付いて動くだけの補助ボーン）
    ・show なら、IK と IK先を表示し、IK は動かせるようにする（足IK のように、IK をつかんで動かす使い方）"""
    root = _find_root(arm)
    factor = max(1, int(getattr(getattr(root, "mmd_root", None), "ik_loop_factor", 1) or 1))
    for c in [c for c in owner.constraints if c.type == "IK"]:
        owner.constraints.remove(c)
    ik = owner.constraints.new("IK")
    ik.name = "IK"
    ik.target = arm
    ik.subtarget = handle.name
    ik.chain_count = chain
    ik.use_tail = use_tail
    ik.use_rotation = False
    ik.iterations = max(1, s.ik_loop) * factor
    owner.mmd_bone.ik_rotation_constraint = s.ik_unit_angle
    link = owner
    for _ in range(max(1, chain)):
        if link is None:
            break
        for c in [c for c in link.constraints
                  if c.type == "LIMIT_ROTATION" and c.name == "mmd_ik_limit_override"]:
            link.constraints.remove(c)
        uses = [getattr(link, "use_ik_limit_" + ax, False) for ax in "xyz"]
        if s.ik_add_limit_override and any(uses):
            lc = link.constraints.new("LIMIT_ROTATION")
            lc.name = "mmd_ik_limit_override"
            lc.owner_space = "LOCAL"
            for ax, use in zip("xyz", uses):
                setattr(lc, "use_limit_" + ax, use)
                setattr(lc, "min_" + ax, getattr(link, "ik_min_" + ax, 0.0))
                setattr(lc, "max_" + ax, getattr(link, "ik_max_" + ax, 0.0))
        link = link.parent
    if tip is not None:
        for c in [c for c in tip.constraints if c.name == "mmd_ik_target_override"]:
            tip.constraints.remove(c)
        dt = tip.constraints.new("DAMPED_TRACK")
        dt.name = "mmd_ik_target_override"
        dt.target = arm
        dt.subtarget = owner.name
        dt.track_axis = "TRACK_Y"
        dt.mute = True
        dt.influence = 0.0
    for pb in (handle, tip):
        if pb is None:
            continue
        pb.lock_location = (False, False, False) if (show and pb is handle) else (True, True, True)
        if not show:
            _ik_hide(pb)
        pb.mmd_bone.is_tip = True
        pb.mmd_bone.display_connection_type = "OFFSET"


def _ik_copy_from(src, dup):
    """複製ボーンへ、元のボーンの MMD 設定（変形階層・表示先・軸・ロック）を写す。"""
    sm, dm = src.mmd_bone, dup.mmd_bone
    dm.transform_order = sm.transform_order
    dm.transform_after_dynamics = sm.transform_after_dynamics
    dm.is_controllable = sm.is_controllable
    dm.display_connection_type = sm.display_connection_type
    dm.display_connection_bone_id = sm.display_connection_bone_id
    dm.enabled_fixed_axis = sm.enabled_fixed_axis
    dm.fixed_axis = sm.fixed_axis
    dm.enabled_local_axes = sm.enabled_local_axes
    dm.local_axis_x = sm.local_axis_x
    dm.local_axis_z = sm.local_axis_z
    dup.lock_location = src.lock_location
    dup.lock_rotation = src.lock_rotation


def _ik_finish_ids_layers(arm, new_names):
    """作ったボーンに PMX の番号（今の最大の後ろ）を振り、変形階層を MMD の計算順に合わせる。"""
    pbs = arm.pose.bones
    nxt = max([pb.mmd_bone.bone_id for pb in pbs] + [-1]) + 1
    for nm in new_names:
        pb = pbs.get(nm)
        if pb is not None and pb.mmd_bone.bone_id < 0:
            pb.mmd_bone.bone_id = nxt
            nxt += 1
    plan = _deform_order_plan(arm)
    _deform_order_fix(pbs, plan, {nm for nm in new_names if nm in pbs})


class MMDPBE_OT_create_ik_bones(Operator):
    bl_idname = "mmd_pbe.create_ik_bones"
    bl_label = "IKボーンを作成"
    bl_description = "選択ボーンを複製してベース名(腕+等)に変更し、その複製にIKを設定。IK/IK先ハンドルを同一位置に生成する"
    bl_options = {"REGISTER", "UNDO"}

    def _find_arm(self, context):
        ao = context.active_object
        if ao is not None and ao.type == "ARMATURE":
            return ao
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        root = _find_root(ao) if ao else None
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
        if root is not None and FnModel:
            return FnModel.find_armature_object(root)
        return None

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = self._find_arm(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません（アーマチュアを選択してください）")
            return {"CANCELLED"}
        sel = _arm_selected_bone_names(arm)
        if not sel:
            self.report({"WARNING"}, "IK化したいボーン（複製元）を選択してください")
            return {"CANCELLED"}

        base = s.ik_base_name.strip()
        dupsuf = s.ik_dup_suffix.strip()
        iksuf = s.ik_ik_suffix.strip()
        tipsuf = s.ik_tip_suffix.strip()
        if not base:
            self.report({"WARNING"}, "ベース名を入力してください")
            return {"CANCELLED"}
        length = s.ik_length
        chain = s.ik_chain
        use_tail = s.ik_use_tail

        prev_active = context.view_layer.objects.active
        prev_obj = context.object
        prev_mode = prev_obj.mode if prev_obj else "OBJECT"
        if prev_obj is not None and prev_obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm

        created = []   # (dup_name, handle_name, tip_name, jp)
        sources = []   # 複製元のボーン名（created と同じ並び）
        bpy.ops.object.mode_set(mode="EDIT")
        ebs = arm.data.edit_bones
        up = Vector((0.0, 0.0, length))
        for ename in sel:
            e = ebs.get(ename)
            if e is None:
                continue
            suf = _side_suffix(ename)
            jp = _side_jp(ename)
            goal = (e.tail.copy() if use_tail else e.head.copy())
            # 複製ボーン（腕+ 相当）= 選択ボーンのコピー。これにIKを付ける
            dup = ebs.new(base + dupsuf + suf)
            dup.head = e.head.copy()
            dup.tail = e.tail.copy()
            dup.roll = e.roll
            dup.parent = e.parent
            dup.use_connect = False
            dup_name = dup.name
            # IKハンドル（腕IK 相当）。親=複製元の選択ボーン
            handle = ebs.new(base + iksuf + suf)
            handle.head = goal
            handle.tail = goal + up
            handle.parent = e
            handle.use_connect = False
            handle_name = handle.name
            # IK先（腕IK先 相当）= ハンドルと同一位置。親=複製ボーン
            tip = ebs.new(base + tipsuf + suf)
            tip.head = goal
            tip.tail = goal + up
            tip.parent = dup
            tip.use_connect = False
            created.append((dup_name, handle_name, tip.name, jp))
            sources.append(ename)

        bpy.ops.object.mode_set(mode="POSE")
        pbs = arm.pose.bones
        new_names = []
        for (dup_name, handle_name, tip_name, jp), src_name in zip(created, sources):
            dup = pbs.get(dup_name)
            handle = pbs.get(handle_name)
            tip = pbs.get(tip_name)
            if dup is None or handle is None:
                continue
            src = pbs.get(src_name)
            if src is not None:
                _ik_copy_from(src, dup)
            # 複製ボーンは IK で動かすだけなので、手本（実モデルの 肩+）と同じく非表示
            # （「作ったボーンを表示」なら表示する）
            if not s.ik_show_created:
                _ik_hide(dup)
            _ik_setup(arm, s, dup, handle, tip, chain, use_tail, show=s.ik_show_created)
            # MMD名(name_j)
            dup.mmd_bone.name_j = jp + base + dupsuf
            handle.mmd_bone.name_j = jp + base + iksuf
            if tip is not None:
                tip.mmd_bone.name_j = jp + base + tipsuf
            new_names += [dup_name, handle_name, tip_name]
        _ik_finish_ids_layers(arm, new_names)

        bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        _tag_redraw_view3d()
        self.report({"INFO"}, "%d 箇所にIK（複製+IK+IK先）を作成しました" % len(created))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 腕のキャンセルボーン（捩りキャンセル）
#   手本: 「基礎ぼーん捩りキャンセルあり」。肩〜手首の 4 か所に、次の 3 本を置く。
#     X+    … X と同じ位置のボーン。親は 1 つ前の +（肩+ だけは 肩 の親）。IK で次の関節を向くだけなので、ねじれない
#     XIK   … X の子。次の関節の位置（手首は先端）。IK ボーン
#     XIK先 … X+ の子。同じ位置。IK の目標（ターゲット）
#   服のウェイトを X+ に乗せると、腕をねじっても服はねじれず、曲げだけに付いてくる。
#   名前の接尾（+ / IK / IK先）と IK の回数・単位角は、上の「IKボーン作成」の欄の設定を使う。
# ---------------------------------------------------------------------
_ARMC_PARTS = ("肩", "腕", "ひじ", "手首")
_ARMC_NEXT = {"肩": "腕", "腕": "ひじ", "ひじ": "手首"}


def _armc_split(name):
    """ボーン名 → (左右を除いた名前, 名前を作り直す関数)。左右が分からなければ (None, None)。
    「腕_L」「腕.L」は接尾、「左腕」は接頭として扱う。"""
    suf = _side_suffix(name)
    if suf:
        return name[:-len(suf)], (lambda base, suf=suf: base + suf)
    if name[:1] in ("左", "右"):
        return name[1:], (lambda base, pre=name[:1]: pre + base)
    return None, None


def _armc_sides(arm):
    """左右ごとの {部位: ボーン名} と名前を作る関数。[(左右の日本語, {部位: 名前}, 名前を作る関数)]"""
    found = {}
    for b in arm.data.bones:
        if getattr(arm.pose.bones.get(b.name), "is_mmd_shadow_bone", False):
            continue
        base, mk = _armc_split(b.name)
        if base in _ARMC_PARTS:
            jp = _side_jp(b.name)
            found.setdefault(jp, ({}, mk))[0][base] = b.name
    return [(jp, d, mk) for jp, (d, mk) in sorted(found.items())]


def _armc_weight_map(arm, dupsuf):
    """{元のボーン名: 移す先のキャンセルボーン名}。先のボーンが無い部位は入れない。
    腕捩・腕捩1〜 は 腕+、手捩・手捩1〜 は ひじ+ へ（それぞれの区間のねじりボーン）。"""
    import re
    bones = arm.data.bones
    out = {}
    for b in bones:
        base, mk = _armc_split(b.name)
        if base is None:
            continue
        if base in _ARMC_PARTS:
            part = base
        elif re.fullmatch(r"腕捩\d*", base):
            part = "腕"
        elif re.fullmatch(r"手捩\d*", base):
            part = "ひじ"
        else:
            continue
        dst = mk(part + dupsuf)
        if dst in bones and dst != b.name:
            out[b.name] = dst
    return out


class MMDPBE_OT_arm_cancel_create(Operator):
    bl_idname = "mmd_pbe.arm_cancel_create"
    bl_label = "腕のキャンセルボーンを作成"
    bl_description = ("肩・腕・ひじ・手首（左右）に、ねじりを打ち消すキャンセルボーンを作る。"
                      "部位ごとに「+」（元と同じ位置。親は 1 つ前の +）、「IK」（元のボーンの子。次の関節の位置）、"
                      "「IK先」（+ の子）の 3 本。+ は IK で次の関節を向くだけなので、腕をねじっても回らない。"
                      "接尾と IK の回数・単位角は、上の欄の設定を使う。もうあるボーンは作らない")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = MMDPBE_OT_create_ik_bones._find_arm(self, context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません（アーマチュアを選択してください）")
            return {"CANCELLED"}
        dupsuf = s.ik_dup_suffix.strip() or "+"
        iksuf = s.ik_ik_suffix.strip() or "IK"
        tipsuf = s.ik_tip_suffix.strip() or "IK先"
        sides = _armc_sides(arm)
        if not any(d for _jp, d, _mk in sides):
            self.report({"WARNING"}, "肩・腕・ひじ・手首のボーンが見つかりません")
            return {"CANCELLED"}
        prev_active = context.view_layer.objects.active
        prev_obj = context.object
        prev_mode = prev_obj.mode if prev_obj else "OBJECT"
        if prev_obj is not None and prev_obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        ebs = arm.data.edit_bones
        up = Vector((0.0, 0.0, s.ik_length))
        created = []        # (+ の名前, IK の名前, IK先 の名前, 元の名前, 左右, 部位)
        n_have = 0
        for jp, d, mk in sides:
            prev_plus = None
            for part in _ARMC_PARTS:
                src = d.get(part)
                e = ebs.get(src) if src else None
                if e is None:
                    prev_plus = None
                    continue
                dup_name, ik_name, tip_name = mk(part + dupsuf), mk(part + iksuf), mk(part + tipsuf)
                nxt = ebs.get(d.get(_ARMC_NEXT.get(part), ""))
                goal = nxt.head.copy() if nxt is not None else e.tail.copy()
                if ebs.get(dup_name) is not None:
                    prev_plus = dup_name
                    n_have += 1
                    continue
                dup = ebs.new(dup_name)
                dup.head = e.head.copy()
                dup.tail = goal.copy() if (goal - e.head).length > 1e-5 else e.tail.copy()
                dup.roll = e.roll
                dup.parent = ebs.get(prev_plus) if prev_plus else e.parent
                dup.use_connect = False
                names = [dup.name]
                for nm, par in ((ik_name, e), (tip_name, dup)):
                    if ebs.get(nm) is not None:
                        names.append(nm)
                        continue
                    h = ebs.new(nm)
                    h.head = goal
                    h.tail = goal + up
                    h.parent = par
                    h.use_connect = False
                    h.use_deform = False
                    names.append(h.name)
                created.append((names[0], names[1], names[2], src, jp, part))
                prev_plus = names[0]
        bpy.ops.object.mode_set(mode="POSE")
        pbs = arm.pose.bones
        new_names = []
        for dup_name, ik_name, tip_name, src_name, jp, part in created:
            dup, handle, tip = pbs.get(dup_name), pbs.get(ik_name), pbs.get(tip_name)
            if dup is None or handle is None:
                continue
            src = pbs.get(src_name)
            if src is not None:
                _ik_copy_from(src, dup)
            _ik_setup(arm, s, dup, handle, tip, 1, True)
            dup.mmd_bone.name_j = jp + part + dupsuf
            handle.mmd_bone.name_j = jp + part + iksuf
            if tip is not None:
                tip.mmd_bone.name_j = jp + part + tipsuf
            new_names += [dup_name, ik_name, tip_name]
        _ik_finish_ids_layers(arm, new_names)
        bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        _tag_redraw_view3d()
        if not created:
            self.report({"INFO"}, "キャンセルボーンはもうあります（%d か所）" % n_have)
            return {"CANCELLED"}
        self.report({"INFO"}, "腕のキャンセルボーンを %d か所に作りました（ボーン %d 本）%s"
                    % (len(created), len(new_names), "。もうあった %d か所はそのまま" % n_have if n_have else ""))
        return {"FINISHED"}


class MMDPBE_OT_arm_weights_to_cancel(Operator):
    bl_idname = "mmd_pbe.arm_weights_to_cancel"
    bl_label = "腕のウェイトをキャンセルボーンへ移す"
    bl_description = ("選択中のメッシュ（服）の、腕まわりのウェイトを、キャンセルボーンへ移す。"
                      "肩 → 肩+、腕・腕捩 → 腕+、ひじ・手捩 → ひじ+、手首 → 手首+（左右とも）。"
                      "腕をねじっても服がねじれなくなる。体のメッシュは選ばないこと。"
                      "キャンセルボーンの無い部位は移さない")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        if not meshes:
            self.report({"WARNING"}, "服のメッシュを選択してください")
            return {"CANCELLED"}
        dupsuf = s.ik_dup_suffix.strip() or "+"
        prev_obj = context.object
        prev_mode = prev_obj.mode if prev_obj else "OBJECT"
        if prev_obj is not None and prev_obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        n_mesh = n_vert = 0
        used = {}
        no_arm = no_dst = 0
        for ob in meshes:
            arm = next((m.object for m in ob.modifiers if m.type == "ARMATURE" and m.object is not None), None)
            if arm is None and ob.parent is not None and ob.parent.type == "ARMATURE":
                arm = ob.parent
            if arm is None:
                no_arm += 1
                continue
            wmap = _armc_weight_map(arm, dupsuf)
            pairs = [(ob.vertex_groups[a], b) for a, b in wmap.items() if a in ob.vertex_groups]
            if not pairs:
                if not wmap:
                    no_dst += 1
                continue
            moved = set()
            for src_vg, dst_name in pairs:
                si = src_vg.index
                add = {}
                for v in ob.data.vertices:
                    for g in v.groups:
                        if g.group == si and g.weight > 0.0:
                            add[v.index] = g.weight
                            break
                if not add:
                    continue
                dst_vg = ob.vertex_groups.get(dst_name) or ob.vertex_groups.new(name=dst_name)
                for vi, w in add.items():
                    dst_vg.add([vi], w, "ADD")
                src_vg.remove(list(add))
                moved.update(add)
                used[src_vg.name] = dst_name
            if moved:
                n_mesh += 1
                n_vert += len(moved)
                ob.data.update()
        if prev_obj is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        _tag_redraw_view3d()
        if not n_vert:
            if no_dst:
                self.report({"WARNING"}, "キャンセルボーン（肩%s など）がありません。先に「腕のキャンセルボーンを作成」を押してください" % dupsuf)
            elif no_arm:
                self.report({"WARNING"}, "選択したメッシュにアーマチュアが付いていません")
            else:
                self.report({"INFO"}, "移すウェイトがありません（腕まわりのウェイトが無いか、もう移してあります）")
            return {"CANCELLED"}
        self.report({"INFO"}, "メッシュ %d 個、頂点 %d 個のウェイトをキャンセルボーンへ移しました（%s）"
                    % (n_mesh, n_vert, "、".join("%s→%s" % kv for kv in sorted(used.items())[:6])
                       + (" ほか" if len(used) > 6 else "")))
        return {"FINISHED"}


class MMDPBE_OT_selected_to_ik(Operator):
    bl_idname = "mmd_pbe.selected_to_ik"
    bl_label = "選択ボーンをキャンセルIK化"
    bl_description = ("選択した実ボーン自体をIK保持ボーンにして、対応するIKハンドル(○○IK)とIK先(○○IK先)を生成する"
                      "（複製は作らない）。名前は各選択ボーン名を基に IK接尾/先接尾 を付ける。"
                      "IK/IK角度制限/IK先の各設定は『IKボーン作成』と同じ。mmd_toolsのshadow/dummyは対象外")
    bl_options = {"REGISTER", "UNDO"}

    def _find_arm(self, context):
        ao = context.active_object
        if ao is not None and ao.type == "ARMATURE":
            return ao
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        root = _find_root(ao) if ao else None
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
        if root is not None and FnModel:
            return FnModel.find_armature_object(root)
        return None

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = self._find_arm(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません（アーマチュアを選択してください）")
            return {"CANCELLED"}
        sel = _arm_selected_bone_names(arm)
        # mmd_toolsのshadow/dummyは除外
        sel = [n for n in sel
               if not getattr(arm.pose.bones.get(n), "is_mmd_shadow_bone", False)]
        if not sel:
            self.report({"WARNING"}, "IK化したい実ボーンを選択してください")
            return {"CANCELLED"}

        iksuf = s.ik_ik_suffix.strip()
        tipsuf = s.ik_tip_suffix.strip()
        length = s.ik_length
        chain = s.ik_chain
        use_tail = s.ik_use_tail

        prev_active = context.view_layer.objects.active
        prev_obj = context.object
        prev_mode = prev_obj.mode if prev_obj else "OBJECT"
        if prev_obj is not None and prev_obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm

        created = []   # (carrier_name, handle_name, tip_name)
        skipped = []
        bpy.ops.object.mode_set(mode="EDIT")
        ebs = arm.data.edit_bones
        up = Vector((0.0, 0.0, length))
        for ename in sel:
            e = ebs.get(ename)
            if e is None:
                continue
            suf = _side_suffix(ename)
            stem = ename[:-len(suf)] if suf else ename
            handle_name = stem + iksuf + suf
            tip_name = stem + tipsuf + suf
            if ebs.get(handle_name) is not None or ebs.get(tip_name) is not None:
                skipped.append(ename)
                continue
            goal = (e.tail.copy() if use_tail else e.head.copy())
            # IKハンドルの親 = チェーン最上位ボーンの親（チェーン外＝循環回避）
            top = e
            for _ in range(max(1, chain) - 1):
                if top.parent is not None:
                    top = top.parent
            handle_parent = top.parent
            handle = ebs.new(handle_name)
            handle.head = goal
            handle.tail = goal + up
            handle.parent = handle_parent
            handle.use_connect = False
            handle_name = handle.name
            tip = ebs.new(tip_name)
            tip.head = goal
            tip.tail = goal + up
            tip.parent = e
            tip.use_connect = False
            created.append((ename, handle_name, tip.name))

        bpy.ops.object.mode_set(mode="POSE")
        pbs = arm.pose.bones
        new_names = []
        for carrier_name, handle_name, tip_name in created:
            carrier = pbs.get(carrier_name)
            handle = pbs.get(handle_name)
            tip = pbs.get(tip_name)
            if carrier is None or handle is None:
                continue
            _ik_setup(arm, s, carrier, handle, tip, chain, use_tail, show=s.ik_show_created)
            base_jp = carrier.mmd_bone.name_j or carrier_name
            try:
                handle.mmd_bone.name_j = base_jp + iksuf
                if tip is not None:
                    tip.mmd_bone.name_j = base_jp + tipsuf
            except Exception:
                pass
            new_names += [handle_name, tip_name]
        _ik_finish_ids_layers(arm, new_names)

        bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        _tag_redraw_view3d()
        msg = "%d 本の選択ボーンをIK化しました（IK＋IK先を生成）" % len(created)
        if skipped:
            msg += " / 既存IK名のためスキップ %d 本" % len(skipped)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_bone_to_frame(Operator):
    bl_idname = "mmd_pbe.bone_to_frame"
    bl_label = "選択ボーンを表示枠へ"
    bl_description = ("ボーン一覧で選択中のボーン（無ければポーズ選択ボーン）を、"
                     "アクティブな表示枠へ登録する。表情（モーフ）枠の場合はRoot枠に入れる。"
                     "枠と同じ名前のボーングループにも入れる")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        arm = _model_armature(root)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        names = [it.name for it in s.pmxe_bones if it.select and arm.data.bones.get(it.name)]
        if not names:
            names = [pb.name for pb in arm.pose.bones if pb.select]
        if not names:
            self.report({"WARNING"}, "ボーン一覧でボーンを選択してください")
            return {"CANCELLED"}
        mr = root.mmd_root
        frames = mr.display_item_frames
        fi = getattr(mr, "active_display_item_frame", 0)
        frame = frames[fi] if 0 <= fi < len(frames) else None
        if frame is None or frame.name in ("表情", "Facial"):
            frame = frames[0] if len(frames) else None  # Root枠へ
        if frame is None:
            self.report({"ERROR"}, "表示枠が見つかりません")
            return {"CANCELLED"}
        existing = {d.name for d in frame.data if d.type == "BONE"}
        added = 0
        for nm in names:
            if nm in existing:
                continue
            d = frame.data.add()
            d.type = "BONE"
            d.name = nm
            added += 1
        # 同じ名前のボーングループ（ボーンコレクション）にも入れる
        _frame_bones_to_group(arm, frame.name, names)
        self.report({"INFO"}, "表示枠『%s』へ %d 本のボーンを登録しました" % (frame.name, added))
        return {"FINISHED"}


class MMDPBE_OT_frame_add(Operator):
    bl_idname = "mmd_pbe.frame_add"
    bl_label = "表示枠を追加"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mr = root.mmd_root
        f = mr.display_item_frames.add()
        f.name = "新規枠"
        mr.active_display_item_frame = len(mr.display_item_frames) - 1
        return {"FINISHED"}


class MMDPBE_OT_frame_remove(Operator):
    bl_idname = "mmd_pbe.frame_remove"
    bl_label = "表示枠を削除"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mr = root.mmd_root
        i = mr.active_display_item_frame
        frames = mr.display_item_frames
        if not (0 <= i < len(frames)):
            return {"CANCELLED"}
        if frames[i].is_special:
            self.report({"WARNING"}, "特殊枠（Root/表情）は削除できません")
            return {"CANCELLED"}
        frames.remove(i)
        mr.active_display_item_frame = max(0, min(i, len(frames) - 1))
        return {"FINISHED"}


class MMDPBE_OT_frame_move(Operator):
    bl_idname = "mmd_pbe.frame_move"
    bl_label = "表示枠を移動"
    bl_description = "表示枠の並びを変更する（特殊枠Root/表情より下の範囲で移動・mmd_toolsに反映）"
    bl_options = {"REGISTER", "UNDO"}
    direction: EnumProperty(
        items=[("TOP", "頂", ""), ("UP", "上", ""), ("DOWN", "下", ""), ("BOTTOM", "底", "")],
        default="UP", options={"HIDDEN"})

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mr = root.mmd_root
        frames = mr.display_item_frames
        i = mr.active_display_item_frame
        if not (0 <= i < len(frames)):
            return {"CANCELLED"}
        if frames[i].is_special:
            self.report({"WARNING"}, "特殊枠（Root/表情）は移動できません")
            return {"CANCELLED"}
        specials = [k for k, f in enumerate(frames) if f.is_special]
        lo = (max(specials) + 1) if specials else 0
        hi = len(frames) - 1
        if self.direction == "TOP":
            j = lo
        elif self.direction == "BOTTOM":
            j = hi
        elif self.direction == "UP":
            j = max(lo, i - 1)
        else:
            j = min(hi, i + 1)
        if j < lo:
            j = lo
        if j != i:
            frames.move(i, j)
            mr.active_display_item_frame = j
        return {"FINISHED"}


class MMDPBE_OT_frame_item_remove(Operator):
    bl_idname = "mmd_pbe.frame_item_remove"
    bl_label = "枠内アイテムを削除"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mr = root.mmd_root
        i = mr.active_display_item_frame
        frames = mr.display_item_frames
        if not (0 <= i < len(frames)):
            return {"CANCELLED"}
        fr = frames[i]
        j = fr.active_item
        if 0 <= j < len(fr.data):
            fr.data.remove(j)
            fr.active_item = max(0, min(j, len(fr.data) - 1))
            return {"FINISHED"}
        return {"CANCELLED"}


class MMDPBE_OT_frame_item_move(Operator):
    bl_idname = "mmd_pbe.frame_item_move"
    bl_label = "枠内アイテムを移動"
    bl_description = "アクティブ表示枠内の項目の並びを変更する（mmd_tools/PMXの表示順に反映）"
    bl_options = {"REGISTER", "UNDO"}
    direction: EnumProperty(
        items=[("TOP", "頂", ""), ("UP", "上", ""), ("DOWN", "下", ""), ("BOTTOM", "底", "")],
        default="UP", options={"HIDDEN"})

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mr = root.mmd_root
        fi = mr.active_display_item_frame
        frames = mr.display_item_frames
        if not (0 <= fi < len(frames)):
            return {"CANCELLED"}
        fr = frames[fi]
        n = len(fr.data)
        i = fr.active_item
        if not (0 <= i < n):
            return {"CANCELLED"}
        if self.direction == "TOP":
            j = 0
        elif self.direction == "BOTTOM":
            j = n - 1
        elif self.direction == "UP":
            j = max(0, i - 1)
        else:
            j = min(n - 1, i + 1)
        if j != i:
            fr.data.move(i, j)
            fr.active_item = j
        return {"FINISHED"}


class MMDPBE_OT_organize_std_bones(Operator):
    bl_idname = "mmd_pbe.organize_std_bones"
    bl_label = "標準・準標準ボーンの整理"
    bl_description = ("内蔵の標準テンプレ（または指定したCSV）を基に、対象モデルの"
                     "表示枠へ標準・準標準ボーンを自動振り分けする")
    bl_options = {"REGISTER", "UNDO"}

    def _namej(self, arm, bname):
        pb = arm.pose.bones.get(bname)
        if pb is not None and pb.mmd_bone.name_j:
            return pb.mmd_bone.name_j
        return bname

    def execute(self, context):
        s = context.scene.mmd_pbe
        target = _pmxe_root(context)
        if target is None:
            self.report({"ERROR"}, "対象MMDモデルが見つかりません")
            return {"CANCELLED"}
        tgt_arm = _model_armature(target)
        if tgt_arm is None:
            self.report({"ERROR"}, "対象のアーマチュアが見つかりません")
            return {"CANCELLED"}
        # テンプレ取得: 外部CSV指定があればそれを、無ければ内蔵テンプレ
        src = "内蔵テンプレ"
        template = None
        if s.bone_frame_csv_path:
            path = bpy.path.abspath(s.bone_frame_csv_path)
            template = _parse_bone_frame_csv(path)
            if template is None:
                self.report({"ERROR"}, "指定CSVを読み込めません: %s" % path)
                return {"CANCELLED"}
            src = "CSV"
        if template is None:
            template = _BONE_FRAME_TEMPLATE
        # 対象: name_j / Blender名 -> Blenderボーン名
        tgt_map = {}
        for b in tgt_arm.data.bones:
            nj = self._namej(tgt_arm, b.name)
            tgt_map.setdefault(nj, b.name)
            tgt_map.setdefault(b.name, b.name)
        frames = target.mmd_root.display_item_frames
        created = 0
        added = 0
        for fname, names in template:
            fr = next((x for x in frames if x.name == fname and not x.is_special), None)
            if fr is None:
                fr = frames.add()
                fr.name = fname
                created += 1
            existing = {d.name for d in fr.data if d.type == "BONE"}
            for nm in names:
                bn = tgt_map.get(nm)
                if bn is None or bn in existing:
                    continue
                d = fr.data.add()
                d.type = "BONE"
                d.name = bn
                existing.add(bn)
                added += 1
            # 同じ名前のボーングループ（ボーンコレクション）にも入れる
            _frame_bones_to_group(tgt_arm, fname,
                                  [tgt_map[nm] for nm in names if tgt_map.get(nm)])
        self.report({"INFO"}, "表示枠を整理しました（%s / %d枠作成・%dボーン振分）"
                    % (src, created, added))
        return {"FINISHED"}


class MMDPBE_OT_fix_deform_order(Operator):
    bl_idname = "mmd_pbe.fix_deform_order"
    bl_label = "変形階層を整える"
    bl_description = ("MMD（と同じ処理のビューア）で正しく動くよう、変形階層を必要なだけ上げる。"
                      "子 ≧ 親、付与先 ≧ 付与親、回転付与ボーンを親にした IK ≧ 親 + 1、"
                      "IK リンクから付与を受けるボーン ≧ その IK、IK ≧ そのリンク")
    bl_options = {"REGISTER", "UNDO"}

    def _find_arm(self, context):
        ao = context.active_object
        if ao is not None and ao.type == "ARMATURE":
            return ao
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        root = _find_root(ao) if ao else None
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
        if root is not None and FnModel:
            return FnModel.find_armature_object(root)
        return None

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = self._find_arm(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        pbs = arm.pose.bones
        bones = arm.data.bones
        plan = _deform_order_plan(arm)
        # 対象: 全ボーン、または選択ボーンとその子孫（選択が無ければ全ボーン）
        picked = set(_arm_selected_bone_names(arm))
        if s.deform_order_whole or not picked:
            scope = set(plan["order"])
        else:
            scope = set()
            stack = [b for b in bones if b.name in picked]
            while stack:
                b = stack.pop()
                if b.name not in scope:
                    scope.add(b.name)
                    stack.extend(b.children)
        counts, rounds, done = _deform_order_fix(pbs, plan, scope)
        _tag_redraw_view3d()
        labels = (("parent", "子≧親"), ("ik_grant", "回転付与の親を持つIK"),
                  ("grant", "付与"), ("grant_ik", "IKリンクからの付与"), ("ik_link", "IKのリンク"))
        total = sum(counts.values())
        detail = " / ".join("%s %d" % (lab, counts[k]) for k, lab in labels if counts.get(k))
        msg = "変形階層を補正しました（%d 件変更%s）" % (total, ("：" + detail) if detail else "")
        if plan["after_mix"]:
            msg += "。物理後の親・付与親を持つ物理前ボーン %d 件は物理後にしないと動きが遅れる" % len(plan["after_mix"])
        if not done:
            msg += "。条件が循環していて %d 回で打ち切った" % rounds
        self.report({"WARNING"} if (plan["after_mix"] or not done) else {"INFO"}, msg)
        return {"FINISHED"}


def _deform_order_plan(arm):
    """変形階層の補正に使う、PMX での並び（番号）と IK・付与の関係を mmd_tools の書き出しと同じ方法で集める。"""
    pbs = arm.pose.bones
    real = [pb for pb in pbs if not getattr(pb, "is_mmd_shadow_bone", False)]
    # PMX のボーン番号 = mmd_tools の書き出し順（bone_id 順、無いものは名前順で最後）
    ordered = sorted(real, key=lambda p: (p.mmd_bone.bone_id if p.mmd_bone.bone_id >= 0 else float("inf"), p.name))
    index = {p.name: i for i, p in enumerate(ordered)}
    ik_parts = {}      # IK ボーン -> リンクとターゲット
    ik_of_link = {}    # リンク -> それを動かす IK ボーン
    for pb in real:
        for c in pb.constraints:
            if c.type != "IK" or c.mute or c.target != arm or not c.subtarget:
                continue
            ikb = pbs.get(c.subtarget)
            if ikb is not None and getattr(ikb, "mmd_shadow_bone_type", "") == "IK_TARGET":
                ikb = ikb.parent
            if ikb is None or ikb.name not in index:
                continue
            links = []
            b = pb if c.use_tail else pb.parent
            while b is not None and (c.chain_count == 0 or len(links) < c.chain_count):
                if b.name in index:
                    links.append(b.name)
                b = b.parent
            parts = set(links)
            if not c.use_tail:
                parts.add(pb.name)          # ターゲット（use_tail のときは子なので、リンクの条件で足りる）
            ik_parts[ikb.name] = parts
            for nm in links:
                ik_of_link.setdefault(nm, []).append(ikb.name)
    # 物理前のボーンが物理後のボーンを親・付与親にしていると、MMD では 1 フレーム遅れる（階層では直せない）
    after_mix = []
    for pb in real:
        if pb.mmd_bone.transform_after_dynamics:
            continue
        src = pb.mmd_bone.additional_transform_bone if (pb.mmd_bone.has_additional_rotation or pb.mmd_bone.has_additional_location) else ""
        for o in (pb.parent, pbs.get(src) if src else None):
            if o is not None and o.name in index and o.mmd_bone.transform_after_dynamics:
                after_mix.append(pb.name)
                break
    return dict(order=[p.name for p in ordered], index=index, ik_parts=ik_parts, ik_of_link=ik_of_link,
                after_mix=after_mix)


def _deform_order_fix(pbs, plan, scope, max_rounds=64):
    """変形階層を、MMD（と同じ処理のビューア）で正しく動く最小の値まで上げる。下げることはしない。

    MMD の処理（1つの階層の中で）: ローカル行列（付与もここ）→ 番号順にワールド行列 → IK → IK の結果を付与へ渡し直す。
    MMD は読み込み時に「子 ≧ 親」へ自動で直すが、IK リンクから付与を受けるボーンとその子孫は直さない。
    そこで、次をファイルの値として満たす:
      parent   子 ≧ 親
      ik_grant 回転付与ボーンを親にした IK ボーン ≧ 親 + 1（付与の結果が出てから IK を解く）
      grant    付与先 ≧ 付与親（付与親のローカル行列を読むので、先に計算されている必要がある）
      grant_ik 付与親が IK リンクなら、付与先 ≧ その IK ボーン（IK の後で付与を計算し直すのは同じ階層の中だけ）
      ik_link  IK ボーン ≧ リンクとターゲット（IK はその IK ボーンの階層で解く）
    同じ階層の中では番号順に計算するので、親や付与親は番号も前である必要がある。
    これは mmd_tools が書き出しのとき（fix_bone_order）に並べ替えて直すので、ここでは階層を上げない。
    戻り値: (理由ごとの変更数, 回数, 収まったか)"""
    index = plan["index"]
    ik_parts, ik_of_link = plan["ik_parts"], plan["ik_of_link"]
    counts = {}

    def lay(nm):
        return pbs[nm].mmd_bone.transform_order

    for rnd in range(1, max_rounds + 1):
        moved = False
        for nm in plan["order"]:
            if nm not in scope:
                continue
            pb = pbs[nm]
            mb = pb.mmd_bone
            req = []
            par = pb.parent
            if par is not None and par.name in index:
                req.append((lay(par.name), "parent"))
                if nm in ik_parts and par.mmd_bone.has_additional_rotation:
                    req.append((lay(par.name) + 1, "ik_grant"))
            if mb.has_additional_rotation or mb.has_additional_location:
                src = mb.additional_transform_bone
                if src and src in index and src != nm:
                    req.append((lay(src), "grant"))
                    for ikb in ik_of_link.get(src, ()):
                        req.append((lay(ikb), "grant_ik"))
            if nm in ik_parts:
                for part in ik_parts[nm]:
                    if part != nm and part in index:
                        req.append((lay(part), "ik_link"))
            if not req:
                continue
            need, why = max(req, key=lambda t: t[0])
            if mb.transform_order < need:
                mb.transform_order = need
                counts[why] = counts.get(why, 0) + 1
                moved = True
        if not moved:
            return counts, rnd, True
    return counts, max_rounds, False


class MMDPBE_OT_pmxe_bone_click(Operator):
    bl_idname = "mmd_pbe.pmxe_bone_click"
    bl_label = "ボーン選択"
    bl_description = ("クリック=単独選択 / Ctrl+クリック=トグル / "
                     "Shift+クリック=範囲選択（複数選択はビューのボーン選択に反映）")
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"HIDDEN"})

    def _apply(self, context, shift, ctrl):
        s = context.scene.mmd_pbe
        bones = s.pmxe_bones
        n = len(bones)
        i = self.index
        if not (0 <= i < n):
            return {"CANCELLED"}
        if shift:
            anchor = s.pmxe_bone_index if 0 <= s.pmxe_bone_index < n else i
            lo, hi = (anchor, i) if anchor <= i else (i, anchor)
            for j in range(lo, hi + 1):
                if not bones[j].select:
                    bones[j].select = True
        elif ctrl:
            bones[i].select = not bones[i].select
        else:
            for it in bones:
                if it.select:
                    it.select = False
            bones[i].select = True
        s.pmxe_bone_index = i
        _pmxe_sync_selection(context)
        return {"FINISHED"}

    def invoke(self, context, event):
        return self._apply(context, event.shift, event.ctrl)

    def execute(self, context):
        return self._apply(context, False, False)


def _keep_active_row(s, prop, new):
    """並べ替えのあと、アクティブ行を同じ項目の新しい位置へ動かす。
    動かさないと、パネルが入れ替わって来た別の項目を表示・編集してしまう。new は元の番号の新しい並び。"""
    old = getattr(s, prop, -1)
    if 0 <= old < len(new):
        try:
            setattr(s, prop, new.index(old))
        except Exception:
            pass


class MMDPBE_OT_pmxe_move(Operator):
    bl_idname = "mmd_pbe.pmxe_move"
    bl_label = "並べ替え"
    bl_description = ("選択した項目をまとめて移動し、エクスポート順（ボーン順序／剛体・Joint名の連番）も更新する")
    bl_options = {"REGISTER", "UNDO"}
    direction: EnumProperty(
        items=[("TOP", "頂", "一番上へ"), ("UP", "↑", "1つ上へ"),
               ("DOWN", "↓", "1つ下へ"), ("BOTTOM", "底", "一番下へ")],
        default="UP", options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        # ボタンはアイコンだけなので、どちらへ動かすかをツールチップで出す
        where = {"TOP": "一番上へ", "UP": "1つ上へ", "DOWN": "1つ下へ", "BOTTOM": "一番下へ"}.get(properties.direction, "")
        return "選択した項目を%s動かす（エクスポート順も更新）" % where

    def execute(self, context):
        s = context.scene.mmd_pbe
        if s.pmxe_mode == "BONE":
            return self._move_bones(context)
        if s.pmxe_mode == "MORPH":
            return self._move_morphs(context)
        if s.pmxe_mode == "MATERIAL":
            return self._move_mats(context)
        return self._move_items(context)

    def _move_morphs(self, context):
        s = context.scene.mmd_pbe
        n = len(s.pmxe_morphs)
        sel = [i for i, it in enumerate(s.pmxe_morphs) if it.select]
        if not sel:
            self.report({"WARNING"}, "リストでモーフを選択してください")
            return {"CANCELLED"}
        new = _reorder_indices(n, sel, self.direction)
        data = [(s.pmxe_morphs[i].name, s.pmxe_morphs[i].mtype, s.pmxe_morphs[i].select)
                for i in new]
        root = _pmxe_root(context)
        moved = 0
        if root is not None:
            for mtype, _l, _p in _MORPH_COLLS:
                coll = _morph_coll_by_type(root, mtype)
                if not coll or len(coll) == 0:
                    continue
                desired = [nm for nm, mt, se in data if mt == mtype]
                moved += _reorder_collection_to(coll, desired)
        s.pmxe_morphs.clear()
        for nm, mt, se in data:
            it = s.pmxe_morphs.add()
            it.name = nm
            it.mtype = mt
            it.select = se
        _keep_active_row(s, "pmxe_morph_index", new)
        framed = 0
        if root is not None:
            framed = _sync_morphs_to_display_frame(root, [(nm, mt) for nm, mt, se in data])
            # 種別混在の並びはコレクションにも表示枠にも残らないので root へ控える
            _morph_order_save(root, [(mt, nm) for nm, mt, se in data])
        self.report({"INFO"}, "モーフ順を更新しました（コレクション %d / 表示枠 %d）" % (moved, framed))
        return {"FINISHED"}

    def _move_mats(self, context):
        s = context.scene.mmd_pbe
        n = len(s.pmxe_mats)
        sel = [i for i, it in enumerate(s.pmxe_mats) if it.select]
        if not sel:
            self.report({"WARNING"}, "リストで材質を選択してください")
            return {"CANCELLED"}
        new = _reorder_indices(n, sel, self.direction)
        data = [(s.pmxe_mats[i].name, s.pmxe_mats[i].faces, s.pmxe_mats[i].select)
                for i in new]
        root = _pmxe_root(context)
        desired = [nm for nm, fc, se in data]
        moved = 0
        order_obj = _mat_order_object()
        if order_obj is not None and order_obj.type == "MESH":
            # 順序オブジェクトのスロット順がPMX材質順を決めるので、そこを並べ替える
            moved += _reorder_material_slots(context, order_obj, desired)
        elif root is not None:
            for me in _model_meshes(root):
                moved += _reorder_material_slots(context, me, desired)
        s.pmxe_mats.clear()
        for nm, fc, se in data:
            it = s.pmxe_mats.add()
            it.name = nm
            it.faces = fc
            it.select = se
        _keep_active_row(s, "pmxe_mat_index", new)
        self.report({"INFO"}, "材質順（スロット順）を更新しました（%d 件移動）" % moved)
        return {"FINISHED"}

    def _move_bones(self, context):
        s = context.scene.mmd_pbe
        n = len(s.pmxe_bones)
        sel = [i for i, it in enumerate(s.pmxe_bones) if it.select]
        if not sel:
            self.report({"WARNING"}, "リストでボーンを選択してください")
            return {"CANCELLED"}
        new = _reorder_indices(n, sel, self.direction)
        data = [(s.pmxe_bones[i].name, s.pmxe_bones[i].select) for i in new]
        s.pmxe_bones.clear()
        for nm, se in data:
            it = s.pmxe_bones.add()
            it.name = nm
            it.select = se
        _keep_active_row(s, "pmxe_bone_index", new)
        arm = _pmxe_armature(context)
        moved = 0
        if arm is not None:
            moved = _reorder_bone_ids(context, arm, [d[0] for d in data])
        self.report({"INFO"}, "ボーン順(bone_id)を更新しました（%d 件変更）" % moved)
        return {"FINISHED"}

    def _move_items(self, context):
        s = context.scene.mmd_pbe
        for it in s.items:
            if it.obj is not None:
                it.select = it.obj.select_get()
        n = len(s.items)
        sel = [i for i, it in enumerate(s.items) if it.select]
        if not sel:
            self.report({"WARNING"}, "リストで項目を選択してください")
            return {"CANCELLED"}
        new = _reorder_indices(n, sel, self.direction)
        act = s.items[s.active_index].obj if 0 <= s.active_index < n else None
        objs = [s.items[i].obj for i in new if s.items[i].obj is not None]
        selflags = [s.items[i].select for i in new if s.items[i].obj is not None]
        _renumber_objects(objs)
        s.items.clear()
        for o, se in zip(objs, selflags):
            it = s.items.add()
            it.name = o.name
            it.obj = o
            it.select = se
        if act is not None and act in objs:
            s.active_index = objs.index(act)     # パネルが動かした項目を指したままにする
        kind = "剛体" if s.pmxe_mode == "RIGID" else "Joint"
        self.report({"INFO"}, "%s の順番（名前連番）を更新しました" % kind)
        return {"FINISHED"}


class MMDPBE_OT_pmxe_add(Operator):
    bl_idname = "mmd_pbe.pmxe_add"
    bl_label = "新規追加"
    bl_description = "ボーン/剛体/Jointを新規追加する（モードに応じて）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        if s.pmxe_mode == "MORPH":
            root = _pmxe_root(context)
            if root is None:
                self.report({"ERROR"}, "MMDモデルが見つかりません")
                return {"CANCELLED"}
            mt = s.pmxe_add_morph_type
            coll = getattr(root.mmd_root, mt, None)
            if coll is None:
                self.report({"ERROR"}, "モーフ種別が不正です")
                return {"CANCELLED"}
            m = coll.add()
            m.name = _unique_morph_name(root.mmd_root, "新規モーフ")
            m.category = "OTHER"
            it = s.pmxe_morphs.add()
            it.name = m.name
            it.mtype = mt
            it.select = False
            label = dict((c[0], c[1]) for c in _MORPH_COLLS).get(mt, mt)
            self.report({"INFO"}, "%s モーフを追加しました" % label)
            return {"FINISHED"}
        if s.pmxe_mode == "MATERIAL":
            self.report({"WARNING"}, "材質の新規追加は未対応です（メッシュ側で追加してください）")
            return {"CANCELLED"}
        if s.pmxe_mode == "RIGID":
            try:
                bpy.ops.mmd_pbe.add_rigid_mmd("INVOKE_DEFAULT")
            except Exception as e:
                self.report({"ERROR"}, "剛体追加に失敗: %s" % e)
                return {"CANCELLED"}
            return {"FINISHED"}
        if s.pmxe_mode == "JOINT":
            try:
                bpy.ops.mmd_pbe.add_joint_mmd("INVOKE_DEFAULT")
            except Exception as e:
                self.report({"ERROR"}, "Joint追加に失敗: %s" % e)
                return {"CANCELLED"}
            return {"FINISHED"}
        # BONE: 新規ボーンを追加
        arm = _pmxe_armature(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        ebs = arm.data.edit_bones
        eb = ebs.new("new_bone")
        loc = context.scene.cursor.location.copy()
        eb.head = loc
        eb.tail = loc + Vector((0.0, 0.0, 1.0))
        ebs.active = eb
        new_name = eb.name
        bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        # 一覧へ追加
        it = s.pmxe_bones.add()
        it.name = new_name
        it.select = False
        self.report({"INFO"}, "ボーン「%s」を追加しました" % new_name)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 通常のボーン削除（アーマチュアの編集モードの X キー・メニュー・溶解）でも、ウェイトを親へ統合する。
#   Blender の削除は頂点グループに触らないので、消したボーンのウェイトが宙に浮く（その頂点が動かなくなる）。
#   アーマチュアのボーンの一覧を覚えておき、編集モードを抜けてボーンが減っていたら、
#   覚えていた親子から移す先を決めて統合する（頂点グループの書き換えはタイマーで。ハンドラーの中ではデータを変えない）。
#   名前を変えただけのボーンは、Blender が頂点グループも一緒に改名するので、移すものが無く何も起きない。
# ---------------------------------------------------------------------
_BDW_CACHE = {}             # アーマチュアデータの名前 -> {ボーン名: 親の名前（無ければ None）}
_BDW_PENDING = []           # [(アーマチュアオブジェクトの名前, {消えたボーン: 移す先}, ウェイトを統合するか, 剛体を消すか)]
_BDW_LAST = [None]          # 最後に統合した結果（確認用）


def _bdw_timer():
    items = list(_BDW_PENDING)
    del _BDW_PENDING[:]
    total = dict(verts=0, groups=0, meshes=0, normalized=0, orphan=[], skipped=[], bones=0,
                 rigids=0, joints=0, cleared=0, rigid_names=[])
    for arm_name, target, do_merge, do_phys in items:
        arm = bpy.data.objects.get(arm_name)
        if arm is None or arm.type != "ARMATURE" or arm.mode == "EDIT":
            continue
        # 消えたあと、同じ名前でまた作られたボーンは対象から外す。
        # （ボーンを消して同じ名前で作り直す処理のあとにここへ来ると、作り直した分のウェイトと物理を消してしまう。
        #   2026-11-15、前垂れの作り直しで、剛体 39・ジョイント 89・頂点グループ 42 が数秒後に消えた）
        target = {n: t for n, t in target.items() if n not in arm.data.bones}
        if not target:
            continue
        total["bones"] += len(target)
        if do_merge:
            try:
                r = _bone_weights_to_parent(arm, list(target), target=target)
                for k in ("verts", "groups", "meshes", "normalized"):
                    total[k] += r[k]
                total["orphan"] += r["orphan"]
                total["skipped"] += r["skipped"]
            except Exception:
                pass
        if do_phys:
            try:
                r = _bone_physics_remove(arm, list(target))
                total["rigids"] += r["rigids"]
                total["joints"] += r["joints"]
                total["cleared"] += r["cleared"]
                total["rigid_names"] += r["rigid_names"]
            except Exception:
                pass
    _BDW_LAST[0] = total
    if total["verts"] or total["groups"] or total["rigids"] or total["joints"]:
        what = [w for f, w in ((total["verts"] or total["groups"], "ウェイトを親へ統合"),
                               (total["rigids"] or total["joints"], "剛体とジョイントを削除")) if f]
        try:
            bpy.ops.ed.undo_push(message="ボーン削除: " + "・".join(what))
        except Exception:
            pass
        if total["rigids"] or total["joints"]:
            try:
                bpy.ops.mmd_pbe.refresh()       # 剛体・ジョイントの一覧から、消したものを外す
            except Exception:
                pass
        try:
            _tag_redraw_view3d()
        except Exception:
            pass
    return None


@bpy.app.handlers.persistent
def _bdw_on_depsgraph(scene, depsgraph=None):
    try:
        arm = bpy.context.view_layer.objects.active
        if arm is None or arm.type != "ARMATURE" or arm.data is None:
            return
        key = arm.data.name
        # 編集モード中の data.bones は、編集に入ったときのまま（抜けるまで変わらない）
        cur = {b.name: (b.parent.name if b.parent is not None else None) for b in arm.data.bones}
        prev = _BDW_CACHE.get(key)
        _BDW_CACHE[key] = cur
        if prev is None or arm.mode == "EDIT":
            return
        removed = [n for n in prev if n not in cur]
        if not removed:
            return
        sc = scene if scene is not None else bpy.context.scene
        do_merge = bool(sc.mmd_pbe.bone_del_merge)
        do_phys = bool(sc.mmd_pbe.bone_del_physics)
        if not (do_merge or do_phys):
            return
        target = {}
        for n in removed:
            t = prev.get(n)
            while t is not None and t not in cur:
                t = prev.get(t)
            target[n] = t
        # 名前を変えただけのボーンは、頂点グループも剛体の付け先も Blender が一緒に改名するので、
        # 古い名前で探しても何も見つからない（消えない）
        _BDW_PENDING.append((arm.name, target, do_merge, do_phys))
        if not bpy.app.timers.is_registered(_bdw_timer):
            bpy.app.timers.register(_bdw_timer, first_interval=0.0)
    except Exception:
        pass


@bpy.app.handlers.persistent
def _bdw_on_load(*_args):
    _BDW_CACHE.clear()
    del _BDW_PENDING[:]


def _bdw_unregister():
    for lst in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.load_post):
        for fn in list(lst):
            if getattr(fn, "__name__", "") in {"_bdw_on_depsgraph", "_bdw_on_load"} and \
                    getattr(fn, "__module__", "").endswith("ops_physics"):
                try:
                    lst.remove(fn)
                except Exception:
                    pass
    try:
        if bpy.app.timers.is_registered(_bdw_timer):
            bpy.app.timers.unregister(_bdw_timer)
    except Exception:
        pass
    _BDW_CACHE.clear()
    del _BDW_PENDING[:]


def _bdw_register():
    """通常のボーン削除の見張りを登録する。読み込み直しで古いものが残らないよう、先に外す。"""
    _bdw_unregister()
    bpy.app.handlers.depsgraph_update_post.append(_bdw_on_depsgraph)
    bpy.app.handlers.load_post.append(_bdw_on_load)


class MMDPBE_OT_pmxe_remove(Operator):
    bl_idname = "mmd_pbe.pmxe_remove"
    bl_label = "削除"
    bl_description = ("選択中の項目を削除する（モーフ=モーフ削除 / 剛体・ジョイント="
                     "オブジェクト削除 / ボーン=アーマチュアから削除）。"
                     "ボーンを消すときは、右のボタンしだいで、ウェイトを親ボーンへ統合して正規化し、"
                     "そのボーンの剛体とジョイントも消す")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mode = s.pmxe_mode
        if mode == "MORPH":
            return self._remove_morph(context)
        if mode in {"RIGID", "JOINT"}:
            return self._remove_objects(context)
        if mode == "BONE":
            return self._remove_bones(context)
        self.report({"WARNING"}, "このモードでは削除できません")
        return {"CANCELLED"}

    def _remove_objects(self, context):
        s = context.scene.mmd_pbe
        _sync_list_from_view(context)
        targets = [it.obj for it in s.items if it.select and it.obj is not None]
        if not targets:
            self.report({"WARNING"}, "リストまたはビューで削除する項目を選択してください")
            return {"CANCELLED"}
        label = "剛体" if s.pmxe_mode == "RIGID" else "ジョイント"
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        n = 0
        for ob in targets:
            try:
                bpy.data.objects.remove(ob, do_unlink=True)
                n += 1
            except Exception:
                pass
        try:
            bpy.ops.mmd_pbe.refresh()
        except Exception:
            pass
        self.report({"INFO"}, "%s %d 件を削除しました" % (label, n))
        return {"FINISHED"}

    def _remove_bones(self, context):
        s = context.scene.mmd_pbe
        _sync_list_from_view(context)
        names = [it.name for it in s.pmxe_bones if it.select]
        arm = _pmxe_armature(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        if not names:
            self.report({"WARNING"}, "リストまたはビューで削除するボーンを選択してください")
            return {"CANCELLED"}
        prev_active = context.view_layer.objects.active
        prev_mode = arm.mode
        prev_active_mode = prev_active.mode if prev_active is not None else "OBJECT"
        # 消す前に、ウェイトを親ボーンへ移して正規化する（頂点グループはオブジェクトモードでないと書けない）
        try:
            if context.object is not None and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        context.view_layer.objects.active = arm
        try:
            if arm.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        if s.bone_del_merge:
            wres = _bone_weights_to_parent(arm, names)
        else:
            wres = dict(verts=0, groups=0, meshes=0, normalized=0, orphan=[], skipped=[])
        pres = _bone_physics_remove(arm, names) if s.bone_del_physics else None
        try:
            bpy.ops.object.mode_set(mode="EDIT")
        except Exception:
            self.report({"ERROR"}, "編集モードへ移行できません")
            return {"CANCELLED"}
        ebs = arm.data.edit_bones
        n = 0
        for nm in names:
            eb = ebs.get(nm)
            if eb is not None:
                ebs.remove(eb)
                n += 1
        try:
            bpy.ops.object.mode_set(mode=prev_mode if prev_mode != "EDIT" else "OBJECT")
        except Exception:
            pass
        if prev_active is not None:
            context.view_layer.objects.active = prev_active
            if prev_active != arm and prev_active_mode != "OBJECT":
                try:
                    bpy.ops.object.mode_set(mode=prev_active_mode)      # 元のモード（メッシュの編集など）へ戻す
                except Exception:
                    pass
        try:
            bpy.ops.mmd_pbe.pmxe_refresh_bones()
        except Exception:
            pass
        if pres and (pres["rigids"] or pres["joints"]):
            try:
                bpy.ops.mmd_pbe.refresh()       # 剛体・ジョイントの一覧から、消したものを外す
            except Exception:
                pass
        msg = "ボーン %d 本を削除しました" % n
        if wres["verts"]:
            msg += "（頂点 %d 個のウェイトを親ボーンへ移して正規化。頂点グループ %d 個を削除）" % (wres["verts"], wres["groups"])
        elif wres["groups"]:
            msg += "（空の頂点グループ %d 個を削除）" % wres["groups"]
        if pres and (pres["rigids"] or pres["joints"]):
            msg += "。剛体 %d 個とジョイント %d 個も削除" % (pres["rigids"], pres["joints"])
        warn = False
        if wres["orphan"]:
            msg += "。親の無いボーン %s のウェイトは、移す先が無いので頂点グループを残しました" % "・".join(wres["orphan"][:4])
            warn = True
        if wres["skipped"]:
            msg += "。編集モード中のメッシュ %s は、ウェイトを移せませんでした" % "・".join(wres["skipped"][:4])
            warn = True
        self.report({"WARNING"} if warn else {"INFO"}, msg)
        return {"FINISHED"}

    def _remove_morph(self, context):
        s = context.scene.mmd_pbe
        mtype, m = _active_morph_item(context)
        if m is None:
            self.report({"WARNING"}, "リストでモーフを選択してください")
            return {"CANCELLED"}
        root = _pmxe_root(context)
        name = m.name
        coll = _morph_coll_by_type(root, mtype)
        idx = coll.find(name)
        if idx >= 0:
            coll.remove(idx)
        frame = _facial_frame(root)
        if frame is not None:
            for di in range(len(frame.data) - 1, -1, -1):
                d = frame.data[di]
                if d.type == "MORPH" and d.name == name:
                    frame.data.remove(di)
        try:
            bpy.ops.mmd_pbe.morph_refresh()
        except Exception:
            pass
        self.report({"INFO"}, "モーフ '%s' を削除しました" % name)
        return {"FINISHED"}


class MMDPBE_OT_mm_offset_add(Operator):
    bl_idname = "mmd_pbe.mm_offset_add"
    bl_label = "材質オフセットを追加"
    bl_description = "材質モードで選択中の材質を、アクティブ材質モーフのオフセットとして追加する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        m = _active_material_morph(context)
        if m is None:
            self.report({"WARNING"}, "材質モーフを選択してください")
            return {"CANCELLED"}
        root = _pmxe_root(context)
        mats = [it.name for it in context.scene.mmd_pbe.pmxe_mats if it.select]
        if mats:
            for mn in mats:
                d = m.data.add()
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
                d.offset_type = "ADD"
            m.active_data = len(m.data) - 1
            self.report({"INFO"}, "%d 材質をオフセットに追加しました" % len(mats))
        else:
            d = m.data.add()
            d.offset_type = "ADD"
            m.active_data = len(m.data) - 1
            self.report({"INFO"}, "空のオフセットを追加しました（材質欄で材質を指定してください）")
        return {"FINISHED"}


class MMDPBE_OT_mm_offset_remove(Operator):
    bl_idname = "mmd_pbe.mm_offset_remove"
    bl_label = "材質オフセットを削除"
    bl_description = "アクティブ材質モーフの選択中オフセット（材質）を削除する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        m = _active_material_morph(context)
        if m is None:
            self.report({"WARNING"}, "材質モーフを選択してください")
            return {"CANCELLED"}
        i = m.active_data
        if 0 <= i < len(m.data):
            m.data.remove(i)
            m.active_data = max(0, min(i, len(m.data) - 1))
            self.report({"INFO"}, "オフセットを削除しました")
            return {"FINISHED"}
        self.report({"WARNING"}, "削除するオフセットがありません")
        return {"CANCELLED"}


class MMDPBE_OT_gm_offset_add(Operator):
    bl_idname = "mmd_pbe.gm_offset_add"
    bl_label = "グループ構成を追加"
    bl_description = "アクティブなグループモーフに、参照モーフ枠を1件追加する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mtype, m = _active_morph_item(context)
        if mtype != "group_morphs" or m is None:
            self.report({"WARNING"}, "グループモーフを選択してください")
            return {"CANCELLED"}
        d = m.data.add()
        d.morph_type = "vertex_morphs"
        d.factor = 1.0
        m.active_data = len(m.data) - 1
        self.report({"INFO"}, "構成を追加しました（種別とモーフを指定してください）")
        return {"FINISHED"}


class MMDPBE_OT_gm_offset_remove(Operator):
    bl_idname = "mmd_pbe.gm_offset_remove"
    bl_label = "グループ構成を削除"
    bl_description = "アクティブなグループモーフの選択中構成を削除する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mtype, m = _active_morph_item(context)
        if mtype != "group_morphs" or m is None:
            self.report({"WARNING"}, "グループモーフを選択してください")
            return {"CANCELLED"}
        i = m.active_data
        if 0 <= i < len(m.data):
            m.data.remove(i)
            m.active_data = max(0, min(i, len(m.data) - 1))
            self.report({"INFO"}, "構成を削除しました")
            return {"FINISHED"}
        self.report({"WARNING"}, "削除する構成がありません")
        return {"CANCELLED"}


class MMDPBE_OT_bm_offset_add(Operator):
    bl_idname = "mmd_pbe.bm_offset_add"
    bl_label = "ボーンオフセットを追加"
    bl_description = "アクティブなボーンモーフに、ボーン変位の枠を1件追加する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mtype, m = _active_morph_item(context)
        if mtype != "bone_morphs" or m is None:
            self.report({"WARNING"}, "ボーンモーフを選択してください")
            return {"CANCELLED"}
        d = m.data.add()
        d.location = (0.0, 0.0, 0.0)
        d.rotation = (1.0, 0.0, 0.0, 0.0)
        m.active_data = len(m.data) - 1
        self.report({"INFO"}, "オフセットを追加しました（ボーンを指定してください）")
        return {"FINISHED"}


class MMDPBE_OT_bm_offset_remove(Operator):
    bl_idname = "mmd_pbe.bm_offset_remove"
    bl_label = "ボーンオフセットを削除"
    bl_description = "アクティブなボーンモーフの選択中オフセットを削除する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mtype, m = _active_morph_item(context)
        if mtype != "bone_morphs" or m is None:
            self.report({"WARNING"}, "ボーンモーフを選択してください")
            return {"CANCELLED"}
        i = m.active_data
        if 0 <= i < len(m.data):
            m.data.remove(i)
            m.active_data = max(0, min(i, len(m.data) - 1))
            self.report({"INFO"}, "オフセットを削除しました")
            return {"FINISHED"}
        self.report({"WARNING"}, "削除するオフセットがありません")
        return {"CANCELLED"}


class MMDPBE_OT_bm_pose_edit(Operator):
    bl_idname = "mmd_pbe.bm_pose_edit"
    bl_label = "編集開始（ポーズ表示）"
    bl_description = ("アーマチュアをポーズモードにし、このボーンモーフの現在のオフセットを"
                     "ポーズへ反映する。以後ビューでボーンを動かして「このポーズで登録」を押す")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root, arm, idx = _bm_set_active(context)
        if arm is None:
            self.report({"ERROR"}, "ボーンモーフ／アーマチュアが見つかりません")
            return {"CANCELLED"}
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        try:
            arm.select_set(True)
        except Exception:
            pass
        bpy.ops.object.mode_set(mode="POSE")
        try:
            bpy.ops.mmd_tools.view_bone_morph()
        except Exception as e:
            self.report({"WARNING"}, "ポーズ表示に失敗: %s" % e)
        self.report({"INFO"}, "ポーズモードでボーンを動かし「このポーズで登録」を押してください")
        return {"FINISHED"}


class MMDPBE_OT_bm_pose_apply(Operator):
    bl_idname = "mmd_pbe.bm_pose_apply"
    bl_label = "このポーズで登録"
    bl_description = ("現在のポーズ（動かしたボーン）を、このボーンモーフのオフセットとして"
                     "登録する。動かしていないボーンは登録されません")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root, arm, idx = _bm_set_active(context)
        if arm is None:
            self.report({"ERROR"}, "ボーンモーフ／アーマチュアが見つかりません")
            return {"CANCELLED"}
        if context.view_layer.objects.active is not arm:
            if context.object is not None and context.object.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            context.view_layer.objects.active = arm
        try:
            bpy.ops.mmd_tools.apply_bone_morph()
        except Exception as e:
            self.report({"ERROR"}, "登録に失敗: %s" % e)
            return {"CANCELLED"}
        n = len(root.mmd_root.bone_morphs[idx].data)
        m = root.mmd_root.bone_morphs[idx]
        if len(m.data):
            m.active_data = 0
        self.report({"INFO"}, "%d 本のボーン変位を登録しました" % n)
        return {"FINISHED"}


class MMDPBE_OT_bm_pose_clear(Operator):
    bl_idname = "mmd_pbe.bm_pose_clear"
    bl_label = "ポーズをクリア"
    bl_description = "プレビュー用のポーズを初期化する（登録済みのモーフデータは消えません）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root, arm, idx = _bm_set_active(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        if context.view_layer.objects.active is not arm:
            context.view_layer.objects.active = arm
        try:
            bpy.ops.mmd_tools.clear_bone_morph_view()
        except Exception as e:
            self.report({"WARNING"}, "クリアに失敗: %s" % e)
        return {"FINISHED"}


class MMDPBE_OT_pmxe_apply_selected(Operator):
    bl_idname = "mmd_pbe.pmxe_apply_selected"
    bl_label = "選択中すべてに適用"
    bl_description = ("アクティブ項目の設定値を、リストで選択中の全項目へコピーする"
                     "（名前・関連ボーン・位置・回転は除く）。単一項目だけ揃えたい時は項目入力欄をAlt+クリックでも可")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        if s.pmxe_mode == "BONE":
            return self._apply_bones(context)
        if s.pmxe_mode == "MORPH":
            return self._apply_morphs(context)
        if s.pmxe_mode == "MATERIAL":
            return self._apply_materials(context)
        return self._apply_items(context)

    def _apply_materials(self, context):
        s = context.scene.mmd_pbe
        src = _active_material(context)
        if src is None or not hasattr(src, "mmd_material"):
            self.report({"WARNING"}, "アクティブ材質がありません")
            return {"CANCELLED"}
        names = {it.name for it in s.pmxe_mats if it.select}
        sm = src.mmd_material
        fields = ["diffuse_color", "alpha", "specular_color", "shininess", "ambient_color",
                  "is_double_sided", "enabled_drop_shadow", "enabled_self_shadow_map",
                  "enabled_self_shadow", "enabled_toon_edge", "edge_color", "edge_weight",
                  "sphere_texture_type", "is_shared_toon_texture"]
        cnt = 0
        for nm in names:
            mat = bpy.data.materials.get(nm)
            if mat is None or mat is src or not hasattr(mat, "mmd_material"):
                continue
            dm = mat.mmd_material
            for f in fields:
                try:
                    setattr(dm, f, getattr(sm, f))
                except Exception:
                    pass
            cnt += 1
        self.report({"INFO"}, "%d 個の材質へ適用しました" % cnt)
        return {"FINISHED"}

    def _apply_morphs(self, context):
        s = context.scene.mmd_pbe
        mtype, m = _active_morph_item(context)
        if m is None:
            self.report({"WARNING"}, "アクティブモーフがありません")
            return {"CANCELLED"}
        root = _pmxe_root(context)
        names = {it.name for it in s.pmxe_morphs if it.select}
        cat = m.category
        cnt = 0
        for mt, _l, _p in _MORPH_COLLS:
            coll = _morph_coll_by_type(root, mt)
            if not coll:
                continue
            for mm in coll:
                if mm.name in names and mm is not m:
                    try:
                        mm.category = cat
                        cnt += 1
                    except Exception:
                        pass
        self.report({"INFO"}, "%d 個のモーフへカテゴリを適用しました" % cnt)
        return {"FINISHED"}

    def _apply_bones(self, context):
        s = context.scene.mmd_pbe
        arm, pb = _pmxe_active_pb(context)
        if arm is None or pb is None:
            self.report({"WARNING"}, "アクティブボーンがありません")
            return {"CANCELLED"}
        names = [it.name for it in s.pmxe_bones if it.select]
        if not names:
            self.report({"WARNING"}, "リストでボーンを選択してください")
            return {"CANCELLED"}
        src = pb.mmd_bone
        fields = ["transform_order", "transform_after_dynamics", "is_controllable",
                  "is_tip", "enabled_fixed_axis", "enabled_local_axes",
                  "has_additional_rotation", "has_additional_location",
                  "additional_transform_influence", "ik_rotation_constraint",
                  "fixed_axis", "local_axis_x", "local_axis_z",
                  "additional_transform_bone"]
        cnt = 0
        for nm in names:
            tb = arm.pose.bones.get(nm)
            if tb is None or tb is pb:
                continue
            dst = tb.mmd_bone
            for f in fields:
                if hasattr(src, f) and hasattr(dst, f):
                    try:
                        setattr(dst, f, getattr(src, f))
                    except Exception:
                        pass
            # 移動可能/回転可能フラグ（pose bone側）もコピー
            for f in ("lock_location", "lock_rotation"):
                try:
                    setattr(tb, f, getattr(pb, f))
                except Exception:
                    pass
            # 表示フラグもコピー（Blender 5 はポーズボーン側。_pb_visible を参照）
            try:
                _pb_set_visible(tb, _pb_visible(pb))
            except Exception:
                pass
            cnt += 1
        self.report({"INFO"}, "%d 本へ適用しました" % cnt)
        return {"FINISHED"}

    def _apply_items(self, context):
        s = context.scene.mmd_pbe
        for it in s.items:
            if it.obj is not None:
                it.select = it.obj.select_get()
        src = _active_obj(context)
        if src is None:
            self.report({"WARNING"}, "アクティブ項目がありません")
            return {"CANCELLED"}
        sel = [it.obj for it in s.items if it.select and it.obj is not None and it.obj is not src]
        if not sel:
            self.report({"WARNING"}, "リストで2つ以上選択してください")
            return {"CANCELLED"}
        cnt = 0
        if s.pmxe_mode == "RIGID":
            sr = src.mmd_rigid
            for o in sel:
                if _mmd_type(o) != "RIGID_BODY":
                    continue
                dr = o.mmd_rigid
                for f in ["type", "shape", "collision_group_number", "size"]:
                    try:
                        setattr(dr, f, getattr(sr, f))
                    except Exception:
                        pass
                try:
                    for k in range(len(sr.collision_group_mask)):
                        dr.collision_group_mask[k] = sr.collision_group_mask[k]
                except Exception:
                    pass
                if src.rigid_body and o.rigid_body:
                    for f in ["mass", "linear_damping", "angular_damping",
                              "restitution", "friction"]:
                        try:
                            setattr(o.rigid_body, f, getattr(src.rigid_body, f))
                        except Exception:
                            pass
                cnt += 1
        else:  # JOINT
            sj = src.mmd_joint
            src_rbc = src.rigid_body_constraint
            limf = []
            for lim in ("lin", "ang"):
                for ax in "xyz":
                    limf.append("limit_%s_%s_lower" % (lim, ax))
                    limf.append("limit_%s_%s_upper" % (lim, ax))
                    limf.append("use_limit_%s_%s" % (lim, ax))
            for o in sel:
                if _mmd_type(o) != "JOINT":
                    continue
                for sp in ("spring_linear", "spring_angular"):
                    if hasattr(sj, sp):
                        try:
                            setattr(o.mmd_joint, sp, getattr(sj, sp))
                        except Exception:
                            pass
                drbc = o.rigid_body_constraint
                if src_rbc and drbc:
                    for f in limf:
                        try:
                            setattr(drbc, f, getattr(src_rbc, f))
                        except Exception:
                            pass
                cnt += 1
        self.report({"INFO"}, "%d 項目へ適用しました" % cnt)
        return {"FINISHED"}


class MMDPBE_OT_pmxe_select_all(Operator):
    bl_idname = "mmd_pbe.pmxe_select_all"
    bl_label = "一括選択"
    bl_description = "ボーン一覧の選択をまとめて変更する"
    bl_options = {"REGISTER", "UNDO"}
    mode: EnumProperty(
        items=[("ALL", "全選択", ""), ("NONE", "全解除", ""), ("INVERT", "反転", "")],
        default="ALL", options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        return {"ALL": "ボーンをすべて選ぶ", "NONE": "ボーンの選択をすべて外す",
                "INVERT": "ボーンの選択を反転する"}.get(properties.mode, cls.bl_description)

    def execute(self, context):
        s = context.scene.mmd_pbe
        for it in s.pmxe_bones:
            if self.mode == "ALL":
                it.select = True
            elif self.mode == "NONE":
                it.select = False
            else:
                it.select = not it.select
        _pmxe_sync_selection(context)
        return {"FINISHED"}


class MMDPBE_OT_pmxe_refresh_bones(Operator):
    bl_idname = "mmd_pbe.pmxe_refresh_bones"
    bl_label = "ボーン一覧を更新"
    bl_description = "対象アーマチュアのボーンをPMX順（mmd_bone.bone_id順）で一覧に取り込む（隠しボーンは除外）"
    bl_options = {"REGISTER"}

    def execute(self, context):
        _ensure_live_timer()
        s = context.scene.mmd_pbe
        arm = _pmxe_armature(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        _rebuild_pmxe_bones(context)
        self.report({"INFO"}, "%d 本のボーンを取り込みました（隠しボーン除外）" % len(s.pmxe_bones))
        return {"FINISHED"}


class MMDPBE_OT_pmxe_morph_click(Operator):
    bl_idname = "mmd_pbe.pmxe_morph_click"
    bl_label = "選択"
    bl_description = "クリック=単独 / Ctrl+クリック=トグル / Shift+クリック=範囲"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"HIDDEN"})

    def invoke(self, context, event):
        return self._apply(context, event.shift, event.ctrl)

    def execute(self, context):
        return self._apply(context, False, False)

    def _apply(self, context, shift, ctrl):
        s = context.scene.mmd_pbe
        items = s.pmxe_morphs
        i = self.index
        n = len(items)
        if not (0 <= i < n):
            return {"CANCELLED"}
        if shift:
            anchor = s.pmxe_morph_index if 0 <= s.pmxe_morph_index < n else i
            lo, hi = (anchor, i) if anchor <= i else (i, anchor)
            for j in range(lo, hi + 1):
                items[j].select = True
        elif ctrl:
            items[i].select = not items[i].select
        else:
            for it in items:
                it.select = False
            items[i].select = True
        s.pmxe_morph_index = i
        return {"FINISHED"}


class MMDPBE_OT_morph_refresh(Operator):
    bl_idname = "mmd_pbe.morph_refresh"
    bl_label = "モーフ一覧を更新"
    bl_description = "対象モデルのモーフを一覧に取り込む（全種別）"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        # 未バインドのモデルでも、メッシュのシェイプキー／UVモーフ用頂点グループを
        # mmd_root へ登録してから集める（mmd_tools はバインド時しか登録しない）
        added = _register_unbound_morphs(root)
        # 控えてある並び順を mmd_root 側へ戻し、再バインド等で崩れた順序を復元する
        if _morph_order_load(root):
            _morph_order_apply(root)
        s.pmxe_morphs.clear()
        total = 0
        for mtype, name in _morph_order_resolved(root):
            it = s.pmxe_morphs.add()
            it.name = name
            it.mtype = mtype
            it.select = False
            total += 1
        if s.pmxe_morph_index >= len(s.pmxe_morphs):
            s.pmxe_morph_index = 0
        bound_msg = ""
        if added:
            bound_msg = " / 未登録のモーフ %d 個を登録しました" % added
        if s.auto_bind_on_refresh:
            if not _morphs_bound(root):
                if _ensure_morphs_bound(root):
                    bound_msg += " / 未バインドのためバインドしました"
            else:
                # バインドしたあとに足したモーフは、スライダーもドライバも無く動かない。バインドし直してつなぐ
                # （ユーザー質問 2026-11-28「mmdtoolsからバインドしないと更新されない」）
                missing = _morphs_without_slider(root)
                if missing and _ensure_morphs_bound(root, rebind=True):
                    bound_msg += " / 新しいモーフ %d 個をつなぐため、バインドし直しました" % len(missing)
                else:
                    bound_msg += " / バインド済み"
        self.report({"INFO"}, "%d 個のモーフを取り込みました%s" % (total, bound_msg))
        return {"FINISHED"}


class MMDPBE_OT_morph_bind(Operator):
    bl_idname = "mmd_pbe.morph_bind"
    bl_label = "バインド"
    bl_description = ("mmd_toolsのモーフをバインドし、モーフスライダーで動かせるようにする"
                     "（既にバインド済みなら何もしないので軽い）")
    bl_options = {"REGISTER"}

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        if _morphs_bound(root):
            self.report({"INFO"}, "既にバインド済みです")
            return {"FINISHED"}
        if _ensure_morphs_bound(root):
            self.report({"INFO"}, "モーフをバインドしました")
        else:
            self.report({"WARNING"}, "バインドできませんでした")
        return {"FINISHED"}


class MMDPBE_OT_morph_unbind(Operator):
    bl_idname = "mmd_pbe.morph_unbind"
    bl_label = "解除"
    bl_description = "mmd_toolsのモーフのバインドを解除する"
    bl_options = {"REGISTER"}

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        ms = _model_morph_slider(root)
        if ms is not None:
            try:
                ms.unbind()
                self.report({"INFO"}, "バインドを解除しました")
            except Exception as e:
                self.report({"WARNING"}, "解除に失敗: %s" % e)
        return {"FINISHED"}


class MMDPBE_OT_morph_value_reset(Operator):
    bl_idname = "mmd_pbe.morph_value_reset"
    bl_label = "値をリセット"
    bl_description = "アクティブモーフの値を0に戻す"
    bl_options = {"REGISTER"}

    def execute(self, context):
        context.scene.mmd_pbe.pmxe_morph_value = 0.0
        return {"FINISHED"}


class MMDPBE_OT_morph_value_reset_all(Operator):
    bl_idname = "mmd_pbe.morph_value_reset_all"
    bl_label = "全メッシュの値を0"
    bl_description = "アクティブ頂点モーフの各メッシュのシェイプキー値を一括で0に戻す"
    bl_options = {"REGISTER"}

    def execute(self, context):
        root = _pmxe_root(context)
        _mtype, m = _active_morph_item(context)
        if root is None or m is None:
            return {"CANCELLED"}
        n = 0
        for o in _model_meshes(root):
            sk = o.data.shape_keys
            if sk and m.name in sk.key_blocks:
                try:
                    sk.key_blocks[m.name].value = 0.0
                    n += 1
                except Exception:
                    pass
        self.report({"INFO"}, "%d メッシュの値を0にしました" % n)
        return {"FINISHED"}


class MMDPBE_OT_mat_refresh(Operator):
    bl_idname = "mmd_pbe.mat_refresh"
    bl_label = "材質一覧を更新"
    bl_description = "対象モデルの材質を一覧に取り込む"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        # 面数を1パスで集計（毎描画では計算しない）
        face_by_mat = {}
        for o in _model_meshes(root):
            counts = {}
            for poly in o.data.polygons:
                counts[poly.material_index] = counts.get(poly.material_index, 0) + 1
            for idx, c in counts.items():
                if idx < len(o.material_slots):
                    m = o.material_slots[idx].material
                    if m is not None:
                        face_by_mat[m.name] = face_by_mat.get(m.name, 0) + c
        s.pmxe_mats.clear()
        for mat in _model_materials(root):
            it = s.pmxe_mats.add()
            it.name = mat.name
            it.select = False
            it.faces = face_by_mat.get(mat.name, 0)
        if s.pmxe_mat_index >= len(s.pmxe_mats):
            s.pmxe_mat_index = 0
        self.report({"INFO"}, "%d 個の材質を取り込みました" % len(s.pmxe_mats))
        return {"FINISHED"}


class MMDPBE_OT_pmxe_mat_click(Operator):
    bl_idname = "mmd_pbe.pmxe_mat_click"
    bl_label = "選択"
    bl_description = "クリック=単独 / Ctrl+クリック=トグル / Shift+クリック=範囲"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"HIDDEN"})

    def invoke(self, context, event):
        return self._apply(context, event.shift, event.ctrl)

    def execute(self, context):
        return self._apply(context, False, False)

    def _apply(self, context, shift, ctrl):
        s = context.scene.mmd_pbe
        items = s.pmxe_mats
        i = self.index
        n = len(items)
        if not (0 <= i < n):
            return {"CANCELLED"}
        if shift:
            anchor = s.pmxe_mat_index if 0 <= s.pmxe_mat_index < n else i
            lo, hi = (anchor, i) if anchor <= i else (i, anchor)
            for j in range(lo, hi + 1):
                items[j].select = True
        elif ctrl:
            items[i].select = not items[i].select
        else:
            for it in items:
                it.select = False
            items[i].select = True
        s.pmxe_mat_index = i
        return {"FINISHED"}


class MMDPBE_OT_edge_to_linear(Operator):
    bl_idname = "mmd_pbe.edge_to_linear"
    bl_label = "sRGB → Linear"
    bl_description = "Blender上の色(sRGB)をLinearに変換してMMD用フィールドへ反映"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.mmd_pbe
        p.ct_edge_linear = _vec_srgb_to_linear(p.ct_edge_srgb)
        return {"FINISHED"}


class MMDPBE_OT_edge_to_srgb(Operator):
    bl_idname = "mmd_pbe.edge_to_srgb"
    bl_label = "Linear → sRGB"
    bl_description = "MMD用の色(Linear)をsRGBに変換してBlenderフィールドへ反映"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.mmd_pbe
        p.ct_edge_srgb = _vec_linear_to_srgb(p.ct_edge_linear)
        return {"FINISHED"}


class MMDPBE_OT_edge_get_from_mat(Operator):
    bl_idname = "mmd_pbe.edge_get_from_mat"
    bl_label = "アクティブ材質から取得"
    bl_description = "アクティブ材質のedge_colorを読み込む"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mat = _active_material(context)
        if mat is None or not hasattr(mat, "mmd_material"):
            self.report({"WARNING"}, "アクティブ材質がありません")
            return {"CANCELLED"}
        ec = tuple(mat.mmd_material.edge_color[:3])
        p = context.scene.mmd_pbe
        p.ct_edge_srgb = ec
        p.ct_edge_linear = _vec_srgb_to_linear(ec)
        self.report({"INFO"}, "エッジカラーを読み込みました")
        return {"FINISHED"}


class MMDPBE_OT_edge_apply(Operator):
    bl_idname = "mmd_pbe.edge_apply"
    bl_label = "エッジカラーを一括適用"
    bl_description = "設定した色を対象材質のedge_colorへ一括適用"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p = context.scene.mmd_pbe
        targets = _ct_target_materials(context)
        if not targets:
            self.report({"WARNING"}, "対象材質がありません（一覧を更新/選択してください）")
            return {"CANCELLED"}
        color = _vec_srgb_to_linear(p.ct_edge_srgb) if p.ct_use_linear_apply else tuple(p.ct_edge_srgb)
        cnt = 0
        for mat in targets:
            try:
                mat.mmd_material.edge_color = (*color, 1.0)
                cnt += 1
            except Exception:
                pass
        self.report({"INFO"}, "%d 材質にエッジカラーを適用しました" % cnt)
        return {"FINISHED"}


class MMDPBE_OT_morph_sync_frame(Operator):
    bl_idname = "mmd_pbe.morph_sync_frame"
    bl_label = "表示枠へ反映"
    bl_description = ("現在のモーフ一覧の順番を「表情」表示枠へ反映する。"
                     "mmd_toolsはこの表示枠順をモーフのエクスポート順として優先する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        if _facial_frame(root) is None:
            self.report({"ERROR"}, "表情表示枠が見つかりません")
            return {"CANCELLED"}
        ordered = [(it.name, it.mtype) for it in s.pmxe_morphs]
        cnt = _sync_morphs_to_display_frame(root, ordered)
        _morph_order_save(root, [(mt, nm) for nm, mt in ordered])
        self.report({"INFO"}, "表示枠へ %d 件のモーフを反映しました" % cnt)
        return {"FINISHED"}


class MMDPBE_OT_morph_split_lr(Operator):
    bl_idname = "mmd_pbe.morph_split_lr"
    bl_label = "左右分割モーフを作成"
    bl_description = ("口/目/眉カテゴリの頂点モーフを、頂点の左右(±X)で分割した左右モーフを作成する。"
                     "一覧で選択中があればそれを対象、無ければ口/目/眉の全頂点モーフが対象")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import numpy as np
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        sl = s.split_suffix_l or "左"
        sr = s.split_suffix_r or "右"
        pos = s.split_affix_pos
        vm = root.mmd_root.vertex_morphs
        cats = {m.name: m.category for m in vm}
        sel = [it.name for it in s.pmxe_morphs if it.select and it.mtype == "vertex_morphs"]
        targets = [nm for nm in sel if vm.find(nm) >= 0]
        if not targets:
            self.report({"WARNING"}, "リストで分割したい頂点モーフを選択してください")
            return {"CANCELLED"}
        meshes = _model_meshes(root)
        was_bound = _morphs_bound(root)
        if was_bound:
            ms0 = _model_morph_slider(root)
            if ms0 is not None:
                try:
                    ms0.unbind()  # メッシュ操作前にドライバ/プレースホルダを解除
                except Exception:
                    pass
        mirrored = []
        # 対象シェイプキーを持つメッシュに Mirror があれば、先に適用して-X側の実ジオメトリを作る
        if s.split_apply_mirror:
            target_set = set(targets)
            for me in meshes:
                sk = me.data.shape_keys
                if not sk:
                    continue
                if not any(nm in sk.key_blocks for nm in target_set):
                    continue
                mmods = [m for m in me.modifiers if m.type == "MIRROR"]
                if mmods:
                    try:
                        _apply_modifiers_preserve_shapekeys(context, me, mmods)
                        mirrored.append(me.name)
                    except Exception as e:
                        self.report({"WARNING"}, "%s のミラー適用に失敗: %s" % (me.name, e))
        made = 0
        for src_name in targets:
            ln, rn = _split_morph_names(src_name, sl, sr, pos)
            touched = False
            for me in meshes:
                sk = me.data.shape_keys
                if not sk or src_name not in sk.key_blocks:
                    continue
                n = len(me.data.vertices)
                basis = sk.key_blocks[0]
                src = sk.key_blocks[src_name]
                bco = np.empty(n * 3, dtype=np.float32)
                basis.data.foreach_get("co", bco)
                bco = bco.reshape(-1, 3)
                sco = np.empty(n * 3, dtype=np.float32)
                src.data.foreach_get("co", sco)
                sco = sco.reshape(-1, 3)
                maskL = bco[:, 0] >= 0.0
                for nm, keep in ((ln, maskL), (rn, ~maskL)):
                    if nm in sk.key_blocks:
                        me.shape_key_remove(sk.key_blocks[nm])
                    k = me.shape_key_add(name=nm, from_mix=False)
                    k.value = 0.0
                    co = np.where(keep[:, None], sco, bco)
                    k.data.foreach_set("co", co.ravel())
                touched = True
            if not touched:
                continue
            cat = cats.get(src_name, "OTHER")
            for nm in (ln, rn):
                if vm.find(nm) < 0:
                    m = vm.add()
                    m.name = nm
                    m.category = cat
            made += 1
        # 新規の左右モーフを駆動させるためバインド（元々バインド済み or 自動バインドON時）
        rebound = False
        if was_bound or s.auto_bind_on_refresh:
            # すでにバインドしていれば、作った左右のモーフにスライダーを付けるため、バインドし直す
            if _ensure_morphs_bound(root, rebind=was_bound):
                rebound = True
        # 一覧を更新
        try:
            bpy.ops.mmd_pbe.morph_refresh()
        except Exception:
            pass
        msg = "%d 個のモーフを左右分割しました（接尾 左:%s 右:%s）" % (made, sl, sr)
        if mirrored:
            msg += " / ミラー適用: %s" % "、".join(mirrored)
        if rebound:
            msg += " / バインド更新"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_create_mat_order_obj(Operator):
    bl_idname = "mmd_pbe.create_mat_order_obj"
    bl_label = "材質順オブジェクトを作成"
    bl_description = ("現在の材質一覧順で材質を並べた '!_mmd_material_order' を作成。"
                     "上半身2の位置に極小で作り、mat_moveシェイプキーで頭上へ大きく展開、"
                     "全頂点を上半身2へ100%ウェイトする（PMX材質順を一覧順に固定）")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import bmesh
        from mathutils import Vector
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        arm = _model_armature(root)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        # 一覧の順（並べ替えた順）を使い、一覧にまだ無い材質（あとから足したもの）は後ろへ足す。
        # どのメッシュでも使っていない材質は入れない
        scanned = [m.name for m in _scan_materials(root)]
        names = [it.name for it in s.pmxe_mats if it.name in scanned] if len(s.pmxe_mats) else []
        names += [n for n in scanned if n not in names]
        mats = [bpy.data.materials.get(n) for n in names]
        mats = [m for m in mats if m is not None]
        if not mats:
            self.report({"WARNING"}, "材質がありません（材質一覧を更新してください）")
            return {"CANCELLED"}
        bone = arm.data.bones.get("上半身2")
        head = bone.head_local.copy() if bone else Vector((0.0, 0.0, 0.0))
        # モデル上端z（アーマチュア空間近似）
        ztop = head.z
        for me in _model_meshes(root):
            for v in me.bound_box:
                z = (me.matrix_world @ Vector(v)).z
                if z > ztop:
                    ztop = z
        ztop = (arm.matrix_world.inverted() @ Vector((0, 0, ztop))).z

        name = "!_mmd_material_order"
        ex = bpy.data.objects.get(name)
        if ex:
            bpy.data.objects.remove(ex, do_unlink=True)
        mesh = bpy.data.meshes.new(name + "_mesh")
        obj = bpy.data.objects.new(name, mesh)
        col = next((c for c in bpy.data.collections if arm.name in c.objects), None) \
            or context.scene.collection
        col.objects.link(obj)
        obj.parent = arm
        obj.matrix_world = arm.matrix_world.copy()
        for m in mats:
            obj.data.materials.append(m)
        # 極小の面を上半身2位置に作成（基準シェイプ）
        size = 0.002
        bm = bmesh.new()
        for i in range(len(mats)):
            cx, cy, cz = head.x, head.y, head.z + i * size * 0.5
            v0 = bm.verts.new((cx, cy, cz))
            v1 = bm.verts.new((cx + size, cy, cz))
            v2 = bm.verts.new((cx + size, cy, cz + size))
            v3 = bm.verts.new((cx, cy, cz + size))
            f = bm.faces.new([v0, v1, v2, v3])
            f.material_index = i
        bm.to_mesh(mesh)
        bm.free()
        # 全頂点を上半身2へ100%ウェイト + アーマチュアモディファイア
        vg = obj.vertex_groups.new(name="上半身2")
        vg.add(list(range(len(mesh.vertices))), 1.0, "REPLACE")
        md = obj.modifiers.new("mmd_bone_order_support", "ARMATURE")
        md.object = arm
        # mat_move シェイプキー（頭上のグリッドへ大きく展開）
        obj.shape_key_add(name="Basis", from_mix=False)
        mk = obj.shape_key_add(name="mat_move", from_mix=False)
        cols = 8
        cell = 1.0
        rows = (len(mats) + cols - 1) // cols
        place_z = ztop + 3.0 + rows * cell
        for i in range(len(mats)):
            r = i // cols
            c = i % cols
            x0 = c * cell
            z0 = place_z - r * cell
            quad = [(x0, 0.0, z0), (x0 + cell, 0.0, z0),
                    (x0 + cell, 0.0, z0 - cell), (x0, 0.0, z0 - cell)]
            for j in range(4):
                mk.data[i * 4 + j].co = Vector(quad[j])
        mk.value = 0.0
        self.report({"INFO"}, "'%s' を作成しました（%d 材質）。mat_moveシェイプキーで頭上へ展開できます"
                    % (name, len(mats)))
        return {"FINISHED"}


class MMDPBE_OT_matmorph_create(Operator):
    bl_idname = "mmd_pbe.matmorph_create"
    bl_label = "材質モーフを作成（選択材質）"
    bl_description = "材質タブで選択中の材質に対し、現在の設定値で材質モーフを作成する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mats = _matmorph_selected_materials(context)
        if not mats:
            self.report({"WARNING"}, "材質タブ(材質モード)で対象材質を選択してください")
            return {"CANCELLED"}
        mm = _create_material_morph(
            root, s.mm_morph_name or "材質モーフ", s.mm_offset_type,
            tuple(s.mm_diffuse), tuple(s.mm_specular), s.mm_shininess,
            tuple(s.mm_ambient), tuple(s.mm_edge_color), s.mm_edge_weight, mats)
        try:
            bpy.ops.mmd_pbe.morph_refresh()
        except Exception:
            pass
        self.report({"INFO"}, "材質モーフ '%s' を作成しました（%d 材質）" % (mm.name, len(mats)))
        return {"FINISHED"}


class MMDPBE_OT_matmorph_preset(Operator):
    bl_idname = "mmd_pbe.matmorph_preset"
    bl_label = "材質モーフ プリセット"
    bl_description = "選択中の材質に対してプリセット材質モーフを作成する"
    bl_options = {"REGISTER", "UNDO"}
    preset: EnumProperty(
        items=[("AL", "AL", "反射強度を 10 加算（ほかは何も変えない）"),
               ("TRANSPARENT", "透明", "非透過度とエッジの不透明度を 0 倍（乗算。ほかは 1 倍で何も変えない）"),
               ("OPAQUE", "不透明", "非透過度を +1.0 加算（ほかは何も変えない）")],
        default="AL", options={"HIDDEN"})

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        mats = _matmorph_selected_materials(context)
        if not mats:
            self.report({"WARNING"}, "材質タブ(材質モード)で対象材質を選択してください")
            return {"CANCELLED"}
        # ほかのモデルの値に合わせ、必要な所だけに値を入れる（加算は 0、乗算は 1 が「変えない」）。
        #   AL: 加算で反射だけ / 透明: 乗算で拡散色とエッジのアルファだけ 0（輪郭線も消える）/ 不透明: 加算で拡散色のアルファだけ
        z3 = (0.0, 0.0, 0.0)
        z4 = (0.0, 0.0, 0.0, 0.0)
        o3 = (1.0, 1.0, 1.0)
        presets = {
            "AL": ("AL", "ADD", z4, z3, 10.0, z3, z4, 0.0),
            "TRANSPARENT": ("透明", "MULT", (1.0, 1.0, 1.0, 0.0), o3, 1.0, o3, (1.0, 1.0, 1.0, 0.0), 1.0),
            "OPAQUE": ("不透明", "ADD", (0.0, 0.0, 0.0, 1.0), z3, 0.0, z3, z4, 0.0),
        }
        nm, ot, dif, spc, shi, amb, ec, ew = presets[self.preset]
        mm = _create_material_morph(root, nm, ot, dif, spc, shi, amb, ec, ew, mats)
        try:
            bpy.ops.mmd_pbe.morph_refresh()
        except Exception:
            pass
        self.report({"INFO"}, "材質モーフ '%s' を作成しました（%d 材質）" % (mm.name, len(mats)))
        return {"FINISHED"}


class MMDPBE_OT_morph_apply_template(Operator):
    bl_idname = "mmd_pbe.morph_apply_template"
    bl_label = "テンプレートから自動設定"
    bl_description = ("アドオン内蔵のモーフ・テンプレート（標準的なモーフ名→パネル対応）で、"
                      "名前が一致するモーフのカテゴリを自動設定する")
    bl_options = {"REGISTER", "UNDO"}
    only_listed: BoolProperty(
        name="一覧の選択中のみ", default=False,
        description="ONの場合、モーフ一覧で選択中のモーフだけに適用")

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        s = context.scene.mmd_pbe
        listed = {it.name for it in s.pmxe_morphs if it.select} if self.only_listed else None
        applied = 0
        unmatched = 0
        for mtype, _label, _panel in _MORPH_COLLS:
            coll = _morph_coll_by_type(root, mtype)
            if not coll:
                continue
            for m in coll:
                if listed is not None and m.name not in listed:
                    continue
                panel = _MORPH_TEMPLATE.get(m.name)
                if panel is None:
                    unmatched += 1
                    continue
                cat = _PANEL_TO_CAT.get(panel)
                if cat is None:
                    continue
                try:
                    m.category = cat
                    applied += 1
                except Exception:
                    pass
        self.report({"INFO"}, "%d 個のモーフにカテゴリを設定（テンプレ %d 件 / 未一致 %d）"
                    % (applied, len(_MORPH_TEMPLATE), unmatched))
        return {"FINISHED"}


class MMDPBE_OT_pmxe_bone_panel(Operator):
    bl_idname = "mmd_pbe.pmxe_bone_panel"
    bl_label = "PMXE風ボーン編集（ポップアップ）"
    bl_description = "アクティブボーンの設定をPMXEのボーンパネル風レイアウトでポップアップ表示する"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=620)

    def draw(self, context):
        _draw_pmxe_bone(self.layout, context)

    def execute(self, context):
        return {"FINISHED"}


class MMDPBE_OT_load_active(Operator):
    bl_idname = "mmd_pbe.load_active"
    bl_label = "アクティブから設定をロード"
    bl_description = "リストでハイライト中の項目の現在値を、適用フィールドに読み込む（テンプレートとして利用）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        want = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        # 取得元は「3Dビューのアクティブ」を優先（種別一致時）。無ければリストのアクティブ。
        o = context.active_object
        if o is None or _mmd_type(o) != want:
            o = _active_obj(context)
        if o is None:
            self.report({"WARNING"}, "取得元の項目がありません（ビューでアクティブにするかリストで選択）")
            return {"CANCELLED"}

        s.num_op = "SET"  # ロードした値は絶対値なので「設定」にする（チェックの有無は変更しない）
        if s.list_mode == "RIGID" and _mmd_type(o) == "RIGID_BODY":
            mr, rb = o.mmd_rigid, o.rigid_body
            s.rb_type = mr.type
            s.rb_group = mr.collision_group_number
            s.rb_mask = tuple(mr.collision_group_mask); s.mask_mode = "REPLACE"
            s.rb_shape = mr.shape
            # 箱は格納が (x, z, y) なので MMD軸(x,y,z) に戻す
            if mr.shape == "BOX":
                s.rb_size = (mr.size[0], mr.size[2], mr.size[1])
            else:
                s.rb_size = tuple(mr.size)
            if rb:
                s.rb_mass = rb.mass
                s.rb_friction = rb.friction
                s.rb_restitution = rb.restitution
                s.rb_lin_damp = rb.linear_damping
                s.rb_ang_damp = rb.angular_damping
            self.report({"INFO"}, "「%s」の数値をロードしました（チェックは据え置き）" % o.name)
        elif s.list_mode == "JOINT" and _mmd_type(o) == "JOINT":
            mj, rbc = o.mmd_joint, o.rigid_body_constraint
            s.jt_spring_lin = _mmd_xzy(mj.spring_linear)
            s.jt_spring_ang = _mmd_xzy(mj.spring_angular)
            if rbc:
                s.jt_lin_lower = _mmd_xzy((rbc.limit_lin_x_lower, rbc.limit_lin_y_lower, rbc.limit_lin_z_lower))
                s.jt_lin_upper = _mmd_xzy((rbc.limit_lin_x_upper, rbc.limit_lin_y_upper, rbc.limit_lin_z_upper))
                # rbc → MMD回転下限/上限（上下入替＋符号反転＋軸入替）
                s.jt_ang_lower = (-rbc.limit_ang_x_upper, -rbc.limit_ang_z_upper, -rbc.limit_ang_y_upper)
                s.jt_ang_upper = (-rbc.limit_ang_x_lower, -rbc.limit_ang_z_lower, -rbc.limit_ang_y_lower)
            self.report({"INFO"}, "「%s」の数値をロードしました（チェックは据え置き）" % o.name)
        else:
            self.report({"WARNING"}, "対象モードとアクティブ項目の種別が一致しません")
            return {"CANCELLED"}
        return {"FINISHED"}


class MMDPBE_OT_rename(Operator):
    bl_idname = "mmd_pbe.rename"
    bl_label = "名前を一括変更"
    bl_description = "チェック中の項目の名前を一括変更（オブジェクト名 / MMD名 日・英）"
    bl_options = {"REGISTER", "UNDO"}

    def _new_name(self, s, old, idx):
        if s.rn_mode == "REPLACE":
            return old.replace(s.rn_search, s.rn_replace)
        if s.rn_mode == "PREFIX":
            return s.rn_affix + old
        if s.rn_mode == "SUFFIX":
            return old + s.rn_affix
        # NUMBER
        return "%s%0*d" % (s.rn_base, s.rn_digits, s.rn_start + idx)

    def execute(self, context):
        s = context.scene.mmd_pbe
        if not (s.rn_obj or s.rn_name_j or s.rn_name_e):
            self.report({"WARNING"}, "変更対象（オブジェクト名 / MMD名）を1つ以上選んでください")
            return {"CANCELLED"}
        if s.rn_mode == "REPLACE" and s.rn_search == "":
            self.report({"WARNING"}, "検索文字列が空です")
            return {"CANCELLED"}

        mmd_type = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        n = 0
        idx = 0
        for it in s.items:
            o = it.obj
            if not (it.select and o is not None and _mmd_type(o) == mmd_type):
                continue
            mmd_prop = o.mmd_rigid if mmd_type == "RIGID_BODY" else o.mmd_joint
            if s.rn_obj:
                o.name = self._new_name(s, o.name, idx)
            if s.rn_name_j:
                mmd_prop.name_j = self._new_name(s, mmd_prop.name_j, idx)
            if s.rn_name_e:
                mmd_prop.name_e = self._new_name(s, mmd_prop.name_e, idx)
            idx += 1
            n += 1

        # リスト表示名を実オブジェクト名に同期（チェック状態は維持）
        for it in s.items:
            if it.obj is not None:
                it.name = it.obj.name

        if n == 0:
            self.report({"WARNING"}, "チェックされた項目がありません")
            return {"CANCELLED"}
        self.report({"INFO"}, "%d 件の名前を変更しました" % n)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 名前の変換（MMD 用の名前 ⇔ Blender の名前）
#   同じ名前になる組は、どちらも変えない（Blender の「.001」を作らない）。変えなかった名前は報告する。
#   ボーンを変えるときは、頂点グループ・表示枠・付与用の補助ボーン（_dummy_／_shadow_）もそろえる。
# ---------------------------------------------------------------------
_NC_TMP = "~pbe_nc_%05d"


def _nc_drop_clashes(plan, keep_names, extra_taken=None):
    """plan（旧 → 新）から、行き先が重なる組・残る名前とぶつかる組を外す。
    外すと旧の名前が残るので、ぶつかりが無くなるまで繰り返す。戻り値: 外した旧の名前の一覧"""
    from collections import Counter
    dropped = []
    while True:
        kept = set(keep_names) - set(plan)              # 変えない名前
        cnt = Counter(plan.values())
        bad = [o for o, n in plan.items()
               if cnt[n] > 1 or n in kept or (extra_taken is not None and extra_taken(n, plan))]
        if not bad:
            return dropped
        for o in bad:
            plan.pop(o)
        dropped.extend(bad)


def _nc_bone_meshes(arm):
    """このアーマチュアで変形するメッシュ（頂点グループを持つもの）"""
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if o.parent is arm or any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers):
            out.append(o)
    return out


def _nc_rename_bones(arm, root, plan):
    """ボーンを plan（旧 → 新）のとおりに改名する。仮の名前を挟む 2 回で、入れ替わる名前もぶつけない。
    頂点グループは Blender が連動して改名するが、連動しなかった分（行き先が残っていた等）は自分で直す"""
    meshes = _nc_bone_meshes(arm)
    steps = [{}, {}]
    for k, (old, new) in enumerate(plan.items()):
        tmp = _NC_TMP % k
        steps[0][old] = tmp
        steps[1][tmp] = new
    for step in steps:
        for a, b in step.items():
            bone = arm.data.bones.get(a)
            if bone is not None:
                bone.name = b
            for o in meshes:
                vg = o.vertex_groups.get(a)
                if vg is not None and o.vertex_groups.get(b) is None:
                    vg.name = b
    # 頂点グループの名前を文字で持つ所（モディファイア・シェイプキー）
    for o in meshes:
        for m in o.modifiers:
            vgn = getattr(m, "vertex_group", None)
            if vgn and vgn in plan:
                m.vertex_group = plan[vgn]
        keys = o.data.shape_keys
        if keys is not None:
            for kb in keys.key_blocks:
                if kb.vertex_group in plan:
                    kb.vertex_group = plan[kb.vertex_group]
    # 表示枠（ボーン名を文字で持つ）
    if root is not None:
        for f in root.mmd_root.display_item_frames:
            for d in f.data:
                if d.type == "BONE" and d.name in plan:
                    d.name = plan[d.name]


def _nc_rename_objects(plan):
    """オブジェクトを plan（オブジェクト → 新しい名前）のとおりに改名（仮の名前を挟む）"""
    for k, o in enumerate(plan):
        o.name = _NC_TMP % k
    for o, new in plan.items():
        o.name = new


class MMDPBE_OT_name_convert(Operator):
    bl_idname = "mmd_pbe.name_convert"
    bl_label = "名前の変換"
    bl_description = ("MMD 用の名前の欄と、Blender のボーン名・オブジェクト名を写し合う。"
                      "左右は MMD では先頭の 左／右、Blender では末尾の _L／_R。"
                      "剛体・ジョイントの並び順の番号（NNN_）は残す。"
                      "同じ名前になる組は変えずに報告する")
    bl_options = {"REGISTER", "UNDO"}

    direction: EnumProperty(
        name="向き",
        items=[("TO_BLENDER", "MMD名 → Blender名", "MMD 用の名前の欄から、ボーン名・オブジェクト名を作る"),
               ("TO_MMD", "Blender名 → MMD名", "ボーン名・オブジェクト名から、MMD 用の名前の欄を作る")],
        default="TO_BLENDER")
    scope: EnumProperty(
        name="対象",
        items=[("SELECTED", "選択", "いまのタブで選んだもの（ボーン・剛体・ジョイント）"),
               ("MODEL", "モデル全体", "モデルのボーン・剛体・ジョイントすべて")],
        default="SELECTED")

    def _targets(self, context, s):
        """(root, arm, bones, objects) を返す。bones はポーズボーン、objects は剛体・ジョイント"""
        arm = _pmxe_armature(context)
        ao = context.active_object
        root = (_find_root(ao) if ao is not None else None) or (_find_root(arm) if arm is not None else None)
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT"), None)
        if root is not None:
            model_mod, _rb, _mo = _import_mmd_tools_api()
            if model_mod is not None:
                arm = model_mod.FnModel.find_armature_object(root) or arm
        bones, objs = [], []
        if self.scope == "MODEL":
            if arm is not None:
                bones = [pb for pb in arm.pose.bones if not getattr(pb, "is_mmd_shadow_bone", False)]
            objs = [o for o in context.scene.objects
                    if _mmd_type(o) in ("RIGID_BODY", "JOINT") and (root is None or _find_root(o) is root)]
            return root, arm, bones, objs
        mode = s.pmxe_mode
        if mode == "BONE" and arm is not None:
            names = [it.name for it in s.pmxe_bones if it.select]
            bones = [arm.pose.bones[n] for n in names if n in arm.pose.bones
                     and not getattr(arm.pose.bones[n], "is_mmd_shadow_bone", False)]
        elif mode in ("RIGID", "JOINT"):
            objs = _checked_or_selected(context, "RIGID_BODY" if mode == "RIGID" else "JOINT")
        return root, arm, bones, objs

    @staticmethod
    def _mmd_prop(o):
        return o.mmd_rigid if _mmd_type(o) == "RIGID_BODY" else o.mmd_joint

    def execute(self, context):
        from .utils import mmd_name_to_blender, blender_name_to_mmd
        from .ops_ap_frames import _ap_order_base, _AP_ORDER_PREFIX_RE
        s = context.scene.mmd_pbe
        if self.scope == "SELECTED" and s.pmxe_mode not in ("BONE", "RIGID", "JOINT"):
            self.report({"WARNING"}, "ボーン・剛体・ジョイントのタブで使ってください")
            return {"CANCELLED"}
        root, arm, bones, objs = self._targets(context, s)
        if not bones and not objs:
            self.report({"WARNING"}, "対象がありません（一覧でチェックするか、モデル全体を選んでください）")
            return {"CANCELLED"}
        attr = "name_j" if s.nc_field == "J" else "name_e"
        english = s.nc_field == "E"
        changed, skipped = 0, []

        # 並び順の番号（NNN_）。番号の無い名前は ""
        def prefix_of(o):
            base = _ap_order_base(o)
            m = _AP_ORDER_PREFIX_RE.match(o.name)
            return m.group(0) if (m and base != o.name) else ""

        if self.direction == "TO_BLENDER":
            # ---- ボーン ----
            if bones:
                edit = arm.mode == "EDIT"
                if edit:
                    bpy.ops.object.mode_set(mode="POSE")      # 編集中は edit_bones が実体なので抜ける
                plan = {}
                for pb in bones:
                    src = getattr(pb.mmd_bone, attr, "")
                    new = mmd_name_to_blender(src, s.nc_sep, english) if src else ""
                    if new and new != pb.name:
                        plan[pb.name] = new
                # 付与用の補助ボーンも新しい名前に（mmd_tools は「_dummy_」「_shadow_」＋ボーン名で探す）
                for old, new in list(plan.items()):
                    for pre in ("_dummy_", "_shadow_"):
                        if pre + old in arm.pose.bones:
                            plan[pre + old] = pre + new
                vg_names = set()
                for o in _nc_bone_meshes(arm):
                    vg_names.update(o.vertex_groups.keys())
                # 頂点グループだけが先にある名前（ボーンが無い）へは変えない。連動されずウェイトがずれる
                stray = lambda n, p: n in vg_names and n not in p and n not in arm.pose.bones
                skipped += [n for n in _nc_drop_clashes(plan, arm.pose.bones.keys(), stray)
                            if not n.startswith(("_dummy_", "_shadow_"))]
                # 補助ボーンだけ残った組は外す（本体が変わらないなら補助も変えない）
                for k in [k for k in plan if k.startswith(("_dummy_", "_shadow_"))]:
                    body = k.split("_", 2)[2]
                    if body not in plan:
                        plan.pop(k)
                _nc_rename_bones(arm, root, plan)
                changed += sum(1 for k in plan if not k.startswith(("_dummy_", "_shadow_")))
                if edit:
                    bpy.ops.object.mode_set(mode="EDIT")
                # 一覧の表示名
                for it in s.pmxe_bones:
                    if it.name in plan:
                        it.name = plan[it.name]
            # ---- 剛体・ジョイント ----
            if objs:
                plan = {}
                for o in objs:
                    src = getattr(self._mmd_prop(o), attr, "")
                    if not src:
                        continue
                    new = prefix_of(o) + mmd_name_to_blender(src, s.nc_sep, english)
                    if new != o.name:
                        plan[o.name] = new
                skipped += _nc_drop_clashes(plan, bpy.data.objects.keys())
                _nc_rename_objects({bpy.data.objects[k]: v for k, v in plan.items()})
                changed += len(plan)
        else:
            # ---- ボーン: 名前 → MMD の欄。ボーンの名前（日・英）は重ならないようにする ----
            if bones:
                plan = {}
                for pb in bones:
                    new = blender_name_to_mmd(pb.name, english)
                    if new and new != getattr(pb.mmd_bone, attr):
                        plan[pb.name] = new
                others = [getattr(pb.mmd_bone, attr) for pb in arm.pose.bones
                          if pb.name not in plan and not getattr(pb, "is_mmd_shadow_bone", False)]
                taken = lambda n, p: n in others
                skipped += _nc_drop_clashes(plan, [], taken)
                for name, new in plan.items():
                    setattr(arm.pose.bones[name].mmd_bone, attr, new)
                changed += len(plan)
            # ---- 剛体・ジョイント: 番号（NNN_）を外した名前 → MMD の欄（同じ名前は MMD でも使える）----
            for o in objs:
                new = blender_name_to_mmd(_ap_order_base(o), english)
                mp = self._mmd_prop(o)
                if new and new != getattr(mp, attr):
                    setattr(mp, attr, new)
                    changed += 1

        for it in s.items:
            if it.obj is not None:
                it.name = it.obj.name
        _tag_redraw_view3d()
        msg = "%d 件の名前を変えました" % changed
        if skipped:
            msg += "。同じ名前になるため変えなかった %d 件: %s" % (
                len(skipped), "、".join(skipped[:6]) + ("…" if len(skipped) > 6 else ""))
            self.report({"WARNING"}, msg)
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_set_display_children(Operator):
    bl_idname = "mmd_pbe.set_display_children"
    bl_label = "表示先を各自の子ボーンへ設定"
    bl_description = ("選択中の各ボーンの表示先を、それぞれ自分の子ボーンに設定する"
                     "（各ボーンごとに別々の子へ）。子が複数ある分岐ボーンはスルー。"
                     "1本だけ選択時はそのボーンと子孫を連鎖設定する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm, pb = _pmxe_active_pb(context)
        if arm is None:
            self.report({"WARNING"}, "アーマチュアがありません")
            return {"CANCELLED"}
        # 実ボーンのみで 親名→子名リスト を構築（シャドウ/ダミーは除外）
        child_map = {}
        for b in arm.pose.bones:
            if getattr(b, "is_mmd_shadow_bone", False):
                continue
            par = b.parent
            if par is not None and not getattr(par, "is_mmd_shadow_bone", False):
                child_map.setdefault(par.name, []).append(b.name)
        # 選択中の実ボーン
        sel = [it.name for it in s.pmxe_bones if it.select
               and arm.pose.bones.get(it.name) is not None
               and not getattr(arm.pose.bones[it.name], "is_mmd_shadow_bone", False)]
        if len(sel) >= 2:
            # 複数選択: 選択した各ボーンをそれぞれ自分の子へ（子孫展開はしない）
            targets = sel
        else:
            # 単一/未選択: アクティブとその子孫を連鎖設定
            if pb is None:
                self.report({"WARNING"}, "ボーンを選択してください")
                return {"CANCELLED"}
            targets = []
            seen = set()
            stack = [pb.name]
            while stack:
                n = stack.pop()
                if n in seen:
                    continue
                seen.add(n)
                targets.append(n)
                stack.extend(child_map.get(n, []))
        cnt = 0
        skipped = 0
        for n in targets:
            kids = child_map.get(n, [])
            if len(kids) == 1:
                mb = arm.pose.bones[n].mmd_bone
                if hasattr(mb, "display_connection_type"):
                    mb.display_connection_type = "BONE"
                if hasattr(mb, "display_connection_bone"):
                    mb.display_connection_bone = kids[0]
                cnt += 1
            elif len(kids) > 1:
                skipped += 1  # 分岐（複数の子の親）はスルー
        _tag_redraw_view3d()
        msg = "%d 本の表示先を各自の子ボーンに設定" % cnt
        if skipped:
            msg += "（分岐 %d 本はスルー）" % skipped
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_set_tip_bones(Operator):
    bl_idname = "mmd_pbe.set_tip_bones"
    bl_label = "選択をティップ化（表示先-1）"
    bl_description = ("リストで選択中のボーンをティップボーンにし、表示先を"
                     "「ボーン」かつ -1（なし）に設定する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = _pmxe_armature(context)
        if arm is None:
            self.report({"WARNING"}, "アーマチュアがありません")
            return {"CANCELLED"}
        names = [it.name for it in s.pmxe_bones if it.select]
        if not names:
            self.report({"WARNING"}, "リストでボーンを選択してください")
            return {"CANCELLED"}
        cnt = 0
        for nm in names:
            pb = arm.pose.bones.get(nm)
            if pb is None or getattr(pb, "is_mmd_shadow_bone", False):
                continue
            mb = pb.mmd_bone
            if hasattr(mb, "is_tip"):
                mb.is_tip = True
            if hasattr(mb, "display_connection_type"):
                mb.display_connection_type = "BONE"
            if hasattr(mb, "display_connection_bone"):
                mb.display_connection_bone = ""   # 空文字=-1（なし）
            cnt += 1
        _tag_redraw_view3d()
        self.report({"INFO"}, "%d 本をティップ化（表示先-1）" % cnt)
        return {"FINISHED"}


class MMDPBE_OT_set_bone_parent(Operator):
    bl_idname = "mmd_pbe.set_bone_parent"
    bl_label = "親ボーンを設定"
    bl_description = ("『親ボーン』で指定したボーンを、アクティブ＋リスト選択中の"
                     "全ボーンの親に設定する。空欄なら親なし。循環になる場合はスキップ")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        arm = _pmxe_armature(context)
        if arm is None:
            self.report({"WARNING"}, "アーマチュアがありません")
            return {"CANCELLED"}
        _a, apb = _pmxe_active_pb(context)
        target = (s.pmxe_parent_pick or "").strip()
        names = []
        if apb is not None:
            names.append(apb.name)
        for it in s.pmxe_bones:
            if it.select and it.name not in names:
                names.append(it.name)
        names = [n for n in names
                 if arm.pose.bones.get(n) is not None
                 and not getattr(arm.pose.bones[n], "is_mmd_shadow_bone", False)]
        if not names:
            self.report({"WARNING"}, "対象ボーンがありません")
            return {"CANCELLED"}
        if target and arm.pose.bones.get(target) is None:
            self.report({"WARNING"}, "親ボーンが見つかりません: %s" % target)
            return {"CANCELLED"}
        prev_mode = arm.mode
        prev_active = context.view_layer.objects.active
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        context.view_layer.objects.active = arm
        try:
            bpy.ops.object.mode_set(mode="EDIT")
        except Exception as e:
            self.report({"ERROR"}, "編集モードに入れません: %s" % e)
            return {"CANCELLED"}
        eb = arm.data.edit_bones

        def _is_desc(name, of_name):
            e = eb.get(name)
            while e is not None:
                if e.name == of_name:
                    return True
                e = e.parent
            return False

        cnt = 0
        skipped = 0
        pe = eb.get(target) if target else None
        for n in names:
            e = eb.get(n)
            if e is None:
                continue
            if not target:
                e.parent = None
                e.use_connect = False
                cnt += 1
                continue
            if n == target or _is_desc(target, n):
                skipped += 1
                continue
            if pe is not None:
                e.parent = pe
                e.use_connect = False
                cnt += 1
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        try:
            if prev_mode != "OBJECT":
                bpy.ops.object.mode_set(mode=prev_mode)
        except Exception:
            pass
        try:
            context.view_layer.objects.active = prev_active
        except Exception:
            pass
        try:
            bpy.ops.mmd_pbe.refresh()
        except Exception:
            pass
        _tag_redraw_view3d()
        if not target:
            msg = "%d 本の親を解除" % cnt
        else:
            msg = "%d 本の親を『%s』に設定" % (cnt, target)
        if skipped:
            msg += "（循環回避で %d 本スキップ）" % skipped
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_collect_phys(Operator):
    bl_idname = "mmd_pbe.collect_phys"
    bl_label = "剛体・ジョイントの収集"
    bl_description = ("剛体/ジョイントをmmd_tools標準構成（rigidbodies/joints エンプティ配下・"
                     "同一コレクション）へ整理し、一覧をPMXE既定どおりに更新する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        if FnModel is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        root = _pmxe_model_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}

        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass

        # グループemptyを確保
        FnModel.ensure_rigid_group_object(context, root)
        FnModel.ensure_joint_group_object(context, root)
        rg = FnModel.find_rigid_group_object(root)
        jg = FnModel.find_joint_group_object(root)

        alive = set(context.scene.objects)

        # 孤立(0/00)剛体・Jointの掃除:
        # 削除済みなのにRigidBodyWorld/RigidBodyConstraints等へ参照だけ残る
        # オブジェクトを完全削除する。再作成時の名前重複や誤検出を防ぐ。
        purged = 0
        for o in list(bpy.data.objects):
            if _mmd_type(o) in ("RIGID_BODY", "JOINT") and o not in alive:
                try:
                    bpy.data.objects.remove(o, do_unlink=True)
                    purged += 1
                except Exception:
                    pass

        def _cols_of(o):
            return list(o.users_collection)

        def _relink(o, grp):
            # grp と同じコレクション集合へ揃える（他からは外す）
            target = _cols_of(grp)
            if not target:
                return
            cur = set(o.users_collection)
            for c in target:
                if o.name not in c.objects:
                    try:
                        c.objects.link(o)
                    except Exception:
                        pass
            for c in cur:
                if c not in target:
                    try:
                        c.objects.unlink(o)
                    except Exception:
                        pass

        def _reparent(o, grp):
            if o.parent is grp:
                return False
            mw = o.matrix_world.copy()
            try:
                o.parent = grp
                o.matrix_world = mw
            except Exception:
                return False
            return True

        moved_r = relinked_r = moved_j = relinked_j = 0
        for o in list(context.scene.objects):
            if o not in alive:
                continue
            t = _mmd_type(o)
            if t == "RIGID_BODY":
                r_of = _find_root(o)
                if r_of is not None and r_of is not root:
                    continue  # 別モデルの剛体は触らない
                if _reparent(o, rg):
                    moved_r += 1
                before = set(o.users_collection)
                _relink(o, rg)
                if set(o.users_collection) != before:
                    relinked_r += 1
            elif t == "JOINT":
                r_of = _find_root(o)
                if r_of is not None and r_of is not root:
                    continue
                if _reparent(o, jg):
                    moved_j += 1
                before = set(o.users_collection)
                _relink(o, jg)
                if set(o.users_collection) != before:
                    relinked_j += 1

        # 一覧を再構築
        try:
            _rebuild_list(context)
        except Exception:
            pass

        # 空のMMDルートが複数残っている場合は注意喚起（削除はしない）
        empty_roots = []
        for o in context.scene.objects:
            if _mmd_type(o) != "ROOT" or o is root:
                continue
            has = FnModel.find_armature_object(o) is not None or any(
                _mmd_type(d) in ("RIGID_BODY", "JOINT") for d in _iter_descendants(o))
            if not has:
                empty_roots.append(o.name)
        if empty_roots:
            self.report({"WARNING"},
                        "空のMMDルートが残っています: %s（取り違えの原因になるので"
                        "不要なら削除してください）" % "、".join(empty_roots))

        self.report({"INFO"},
                    "収集完了: 剛体 移動%d/再リンク%d、ジョイント 移動%d/再リンク%d、"
                    "孤立(0/00)削除%d（対象: %s）"
                    % (moved_r, relinked_r, moved_j, relinked_j, purged, root.mmd_root.name))
        return {"FINISHED"}


class MMDPBE_OT_joint_batch_apply(Operator):
    bl_idname = "mmd_pbe.joint_batch_apply"
    bl_label = "一括適用"
    bl_description = ("入力値を、選択中のJoint全ての該当項目へ一括適用する"
                     "（制限は 下限=-値/上限=+値、ばねはXYZへ同値）")
    bl_options = {"REGISTER", "UNDO"}
    field: EnumProperty(
        items=[("LIN_LIMIT", "移動制限", ""), ("ANG_LIMIT", "回転制限", ""),
               ("LIN_SPRING", "移動ばね", ""), ("ANG_SPRING", "回転ばね", "")],
        default="LIN_LIMIT", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        act, sel = _me_sel_same_type(context)
        joints = [o for o in sel if _mmd_type(o) == "JOINT"]
        if not joints and act is not None and _mmd_type(act) == "JOINT":
            joints = [act]
        if not joints:
            self.report({"WARNING"}, "Jointを選択してください")
            return {"CANCELLED"}
        n = 0
        for o in joints:
            rbc = o.rigid_body_constraint
            mj = o.mmd_joint
            if self.field == "LIN_LIMIT" and rbc is not None:
                v = s.jb_lin_lim
                for ax in "xyz":
                    setattr(rbc, "use_limit_lin_%s" % ax, True)
                    setattr(rbc, "limit_lin_%s_lower" % ax, -v)
                    setattr(rbc, "limit_lin_%s_upper" % ax, v)
                n += 1
            elif self.field == "ANG_LIMIT" and rbc is not None:
                v = s.jb_ang_lim
                for ax in "xyz":
                    setattr(rbc, "use_limit_ang_%s" % ax, True)
                    setattr(rbc, "limit_ang_%s_lower" % ax, -v)
                    setattr(rbc, "limit_ang_%s_upper" % ax, v)
                n += 1
            elif self.field == "LIN_SPRING" and hasattr(mj, "spring_linear"):
                v = s.jb_lin_spr
                mj.spring_linear = (v, v, v)
                n += 1
            elif self.field == "ANG_SPRING" and hasattr(mj, "spring_angular"):
                v = s.jb_ang_spr
                mj.spring_angular = (v, v, v)
                n += 1
        try:
            _tag_redraw_view3d()
        except Exception:
            pass
        self.report({"INFO"}, "%d 件のJointへ一括適用しました" % n)
        return {"FINISHED"}


class MMDPBE_OT_setup_mmd_bones(Operator):
    bl_idname = "mmd_pbe.setup_mmd_bones"
    bl_label = "MMDボーン化（未登録ボーンを整備）"
    bl_description = ("細分化・複製などで増えたボーンをmmd_toolsのMMDボーンとして登録する"
                     "（bone_id付与・name_j補完・特殊コレクション整備）。一覧にも反映される")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        arm = _pmxe_armature(context)
        if arm is None or arm.type != "ARMATURE":
            ao = context.active_object
            arm = ao if (ao and ao.type == "ARMATURE") else None
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}

        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnBone = None
        if model_mod is not None:
            try:
                import importlib
                base = model_mod.__name__.rsplit(".core.model", 1)[0]
                FnBone = importlib.import_module(base + ".core.bone").FnBone
            except Exception:
                FnBone = None

        # 特殊ボーンコレクション（mmd_shadow/mmd_dummy等）を整備
        if FnBone is not None and hasattr(FnBone, "setup_special_bone_collections"):
            try:
                FnBone.setup_special_bone_collections(arm)
            except Exception:
                pass

        pbs = [b for b in arm.pose.bones
               if not getattr(b, "is_mmd_shadow_bone", False)
               and "_dummy" not in b.name and "_shadow" not in b.name]
        assigned = 0
        named = 0
        nxt_fallback = max([b.mmd_bone.bone_id for b in pbs
                            if b.mmd_bone.bone_id >= 0] + [-1]) + 1
        for b in pbs:
            mb = b.mmd_bone
            if mb.bone_id < 0:
                done = False
                if FnBone is not None and hasattr(FnBone, "get_or_assign_bone_id"):
                    try:
                        FnBone.get_or_assign_bone_id(b)
                        done = mb.bone_id >= 0
                    except Exception:
                        done = False
                if not done and mb.bone_id < 0:
                    try:
                        mb.bone_id = nxt_fallback
                        nxt_fallback += 1
                    except Exception:
                        pass
                if mb.bone_id >= 0:
                    assigned += 1
            if not mb.name_j:
                try:
                    mb.name_j = b.name
                    named += 1
                except Exception:
                    pass

        try:
            _rebuild_pmxe_bones(context)
        except Exception:
            pass
        try:
            arm.data.update_tag()
            _tag_redraw_view3d()
        except Exception:
            pass
        self.report({"INFO"},
                    "MMDボーン化: bone_id付与 %d 本 / name_j補完 %d 本" % (assigned, named))
        return {"FINISHED"}


_MMD_HEIGHT_TRANS = 0.12595
_MEASURE_PREFIX = "身長メジャー_"


def _delete_measures():
    targets = [o for o in bpy.data.objects if o.name.startswith(_MEASURE_PREFIX)]
    n = len(targets)
    for o in targets:
        try:
            bpy.data.objects.remove(o, do_unlink=True)
        except Exception:
            pass
    return n


class MMDPBE_OT_height_measure_create(Operator):
    bl_idname = "mmd_pbe.height_measure_create"
    bl_label = "作成"
    bl_description = ("身長(cm)×0.12595 の高さで基準メジャー(細い柱)を作成する。"
                     "モデルの隣に立てて身長合わせの目安に使う")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        cm = s.height_cm
        h = cm * _MMD_HEIGHT_TRANS
        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        # モデルの横に立てる（重ならないようX方向へ少しオフセット）
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(2.0, 0.0, h / 2.0))
        obj = context.active_object
        obj.name = "%s%gcm" % (_MEASURE_PREFIX, cm)
        obj.scale = (0.05, 0.05, h)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.show_in_front = True
        obj.display_type = "WIRE"
        try:
            context.view_layer.objects.active = prev_active
            if prev_active is not None and prev_mode != "OBJECT":
                bpy.ops.object.mode_set(mode=prev_mode)
        except Exception:
            pass
        self.report({"INFO"}, "メジャー作成: %gcm (Blender %.3f)" % (cm, h))
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 身長に合わせて、モデルの大きさを焼き込む
#   オブジェクトの拡大縮小（スケール）は使わない。数値そのものに倍率を掛ける。
#   ルートを縮める方法だと、mmd_tools の書き出しでボーンモーフの移動量が逆向き（1/倍率）になる
#   （モデル F で 0.9 倍のはずが 1.111 倍。2026-11-22 に確かめた）。
#   掛けるもの: メッシュの頂点とシェイプキー（頂点モーフ・SDEF の座標もシェイプキー）、ボーン、
#               剛体の位置と大きさ、ジョイントの位置と移動制限、ボーンモーフの移動量、
#               オブジェクトの位置、ボーンに付ける拘束（CHILD_OF）の逆行列の位置
#   掛けないもの: 回転、回転制限、質量、バネ、減衰、ウェイト、UV
# ---------------------------------------------------------------------
_HF_CAGE_KEYS = ("mmd_pbe_cage", "mmd_pbe_cage_handle", "mmd_pbe_points")


def _hf_descendants(root):
    out, todo = [], list(root.children)
    while todo:
        o = todo.pop()
        out.append(o)
        todo.extend(o.children)
    return out


def _hf_height(root):
    """モデルの身長（Blender の長さ）。見た目のメッシュ（剛体・ケージは除く）のいちばん上から、ルートの高さを引く。"""
    import numpy as np
    top = None
    for o in _hf_descendants(root):
        if o.type != "MESH" or _mmd_type(o) != "NONE" or any(k in o for k in _HF_CAGE_KEYS):
            continue
        n = len(o.data.vertices)
        if not n:
            continue
        co = np.empty(n * 3, dtype="f4")
        o.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = o.matrix_world
        z = co @ np.array(mw.to_3x3()[2], dtype="f4") + mw.translation.z
        t = float(z.max())
        top = t if top is None else max(top, t)
    if top is None:
        return 0.0
    return top - root.matrix_world.translation.z


def _hf_bake(root, k):
    """root のモデルを、ルートの位置を中心に k 倍にする（数値へ焼き込む）。変えた数を種類ごとに返す。"""
    S = Matrix.Scale(k, 4)
    seen = set()
    n = {"mesh": 0, "rigid": 0, "joint": 0, "bone": 0, "morph": 0}
    for o in _hf_descendants(root):
        o.location = o.location * k
        o.delta_location = o.delta_location * k
        mpi = o.matrix_parent_inverse.copy()
        if mpi.translation.length > 0.0:
            mpi.translation = mpi.translation * k
            o.matrix_parent_inverse = mpi
        for c in o.constraints:
            if c.type == "CHILD_OF":
                im = c.inverse_matrix.copy()
                im.translation = im.translation * k
                c.inverse_matrix = im
        mt = _mmd_type(o)
        data = o.data
        # データは種類ごとに覚える。名前だけで覚えると、アーマチュアとメッシュのデータが同じ名前のとき
        # （mmd_tools で読み込んだままのモデル）に、あとの方が飛ばされてメッシュだけ拡大されなかった
        key = (o.type, data.name_full) if data is not None else None
        if data is not None and key not in seen and hasattr(data, "transform"):
            seen.add(key)
            if o.type == "MESH":
                data.transform(S, shape_keys=True)
                data.update()
                n["rigid" if mt == "RIGID_BODY" else "mesh"] += 1
            elif o.type == "ARMATURE":
                data.transform(S)
                n["bone"] += len(data.bones)
            else:
                try:
                    data.transform(S)
                except Exception:
                    pass
        if o.type == "ARMATURE":
            for pb in o.pose.bones:
                if pb.location.length > 0.0:
                    pb.location = pb.location * k
            # ポーズ側のボーン位置（pb.head など）を作り直させる。印を付けないと古い大きさのまま残り、
            # 直後に自動物理を作る・作り直すと、剛体が元の大きさの位置に置かれた
            try:
                o.data.update_tag()
                o.update_tag(refresh={"OBJECT", "DATA"})
            except Exception:
                pass
        if o.type == "EMPTY":
            o.empty_display_size *= k
        if mt == "JOINT" and o.rigid_body_constraint is not None:
            rbc = o.rigid_body_constraint
            for ax in "xyz":
                for side in ("lower", "upper"):
                    nm = "limit_lin_%s_%s" % (ax, side)
                    setattr(rbc, nm, getattr(rbc, nm) * k)
            n["joint"] += 1
        # 貫通の調整で細らせる前の大きさの控え
        if "mmd_pbe_size0" in o:
            try:
                o["mmd_pbe_size0"] = [float(v) * k for v in o["mmd_pbe_size0"]]
            except Exception:
                pass
    try:
        root.empty_display_size *= k
    except Exception:
        pass
    for m in getattr(root.mmd_root, "bone_morphs", ()):
        for d in m.data:
            if tuple(d.location) != (0.0, 0.0, 0.0):
                d.location = [v * k for v in d.location]
                n["morph"] += 1
    return n


class MMDPBE_OT_height_fit(Operator):
    bl_idname = "mmd_pbe.height_fit"
    bl_label = "この身長にモデルを合わせる"
    bl_description = ("モデルの大きさを、上の身長（cm×0.12595）に合わせる。"
                      "頂点・シェイプキー・ボーン・剛体の位置と大きさ・ジョイントの位置と移動制限・ボーンモーフの移動量・SDEF に"
                      "同じ倍率を掛けて、数値へ焼き込む（オブジェクトの拡大縮小は使わない）。"
                      "回転制限・質量・バネ・減衰は変えない。身長は、見た目のメッシュのいちばん上で測る（髪・帽子を含む）")
    bl_options = {"REGISTER", "UNDO"}

    factor: FloatProperty(default=0.0, min=0.0, options={"HIDDEN", "SKIP_SAVE"},
                          description="0 より大きければ、身長ではなくこの倍率を掛ける")

    def _root(self, context):
        ao = context.active_object
        root = _find_root(ao) if ao else None
        if root is None:
            root = next((o for o in context.scene.objects if _mmd_type(o) == "ROOT" and o.visible_get()), None)
        return root

    def _plan(self, context):
        root = self._root(context)
        if root is None:
            return None, 0.0, 0.0
        h = _hf_height(root)
        if self.factor > 0.0:
            return root, h, float(self.factor)
        target = context.scene.mmd_pbe.height_cm * _MMD_HEIGHT_TRANS
        return root, h, (target / h if h > 1e-6 else 0.0)

    def invoke(self, context, event):
        root, h, k = self._plan(context)
        if root is None or k <= 0.0:
            return self.execute(context)
        return context.window_manager.invoke_confirm(
            self, event, title="モデルの大きさを変える",
            message="「%s」 いま %.1fcm 相当 → %.1fcm（×%.4f）。剛体・ジョイント・モーフにも掛けます"
                    % (root.name, h / _MMD_HEIGHT_TRANS, h * k / _MMD_HEIGHT_TRANS, k),
            confirm_text="合わせる")

    def execute(self, context):
        root, h, k = self._plan(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません（モデルのどれかを選択してください）")
            return {"CANCELLED"}
        if k <= 0.0:
            self.report({"ERROR"}, "身長を測れません（見た目のメッシュがありません）")
            return {"CANCELLED"}
        if abs(k - 1.0) < 1e-5:
            self.report({"INFO"}, "もうこの身長です（%.1fcm 相当）" % (h / _MMD_HEIGHT_TRANS))
            return {"CANCELLED"}
        bad = [o.name for o in [root] + _hf_descendants(root)
               if any(abs(v - 1.0) > 1e-4 for v in o.scale) and _mmd_type(o) != "RIGID_BODY"]
        if bad:
            self.report({"ERROR"}, "拡大縮小が 1 でないオブジェクトがあります（先にスケールを適用してください）: %s"
                        % "、".join(bad[:4]))
            return {"CANCELLED"}
        prev_active = context.view_layer.objects.active
        prev_obj = context.object
        prev_mode = prev_obj.mode if prev_obj else "OBJECT"
        if prev_obj is not None and prev_obj.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        # 物理をビルドしてあると、剛体が仮のオブジェクトにつながっていて位置がずれるので、いったん外して戻す
        was_built = bool(getattr(root.mmd_root, "is_built", False))
        if was_built:
            try:
                context.view_layer.objects.active = root
                bpy.ops.mmd_tools.clean_rig()
            except Exception:
                self.report({"ERROR"}, "物理のビルドを外せませんでした。mmd_tools の「物理 → 削除」を押してからやり直してください")
                return {"CANCELLED"}
        n = _hf_bake(root, k)
        context.view_layer.update()
        if was_built:
            try:
                context.view_layer.objects.active = root
                bpy.ops.mmd_tools.build_rig()
            except Exception:
                self.report({"WARNING"}, "物理のビルドをやり直せませんでした。mmd_tools の「物理 → ビルド」を押してください")
        try:
            context.view_layer.objects.active = prev_active
            if prev_active is not None and prev_mode != "OBJECT":
                bpy.ops.object.mode_set(mode=prev_mode)
        except Exception:
            pass
        _tag_redraw_view3d()
        self.report({"INFO"}, "「%s」を ×%.4f にしました（%.1fcm → %.1fcm 相当）。メッシュ %d・ボーン %d・剛体 %d・ジョイント %d・ボーンモーフ %d"
                    % (root.name, k, h / _MMD_HEIGHT_TRANS, h * k / _MMD_HEIGHT_TRANS,
                       n["mesh"], n["bone"], n["rigid"], n["joint"], n["morph"]))
        return {"FINISHED"}


class MMDPBE_OT_height_measure_delete(Operator):
    bl_idname = "mmd_pbe.height_measure_delete"
    bl_label = "削除"
    bl_description = "作成した身長メジャーを全て削除する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = _delete_measures()
        self.report({"INFO"}, "%d 個のメジャーを削除しました" % n)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_height_measure_create,
    MMDPBE_OT_height_measure_delete,
    MMDPBE_OT_height_fit,
    MMDPBE_OT_setup_mmd_bones,
    MMDPBE_OT_joint_batch_apply,
    MMDPBE_OT_collect_phys,
    MMDPBE_OT_apply_rigid,
    MMDPBE_OT_apply_rigid_field,
    MMDPBE_OT_joint_set_rigid,
    MMDPBE_OT_joint_copy_rigid,
    MMDPBE_OT_bone_flag_toggle,
    MMDPBE_OT_set_display_children,
    MMDPBE_OT_set_tip_bones,
    MMDPBE_OT_set_bone_parent,
    MMDPBE_OT_ik_limit_reset,
    MMDPBE_OT_rigid_to_bone,
    MMDPBE_OT_rigid_rot_to_bone,
    MMDPBE_OT_apply_joint,
    MMDPBE_OT_apply_joint_field,
    MMDPBE_OT_gradient,
    MMDPBE_OT_gradient_by_name,
    MMDPBE_OT_show_overlapping,
    MMDPBE_OT_recolor_rigid_mats,
    MMDPBE_OT_connect_joints,
    MMDPBE_OT_joint_align,
    MMDPBE_OT_symmetrize,
    MMDPBE_OT_mirror,
    MMDPBE_OT_bone_symmetrize,
    MMDPBE_OT_create_ik_bones,
    MMDPBE_OT_arm_cancel_create,
    MMDPBE_OT_arm_weights_to_cancel,
    MMDPBE_OT_selected_to_ik,
    MMDPBE_OT_bone_to_frame,
    MMDPBE_OT_frame_add,
    MMDPBE_OT_frame_remove,
    MMDPBE_OT_frame_move,
    MMDPBE_OT_frame_item_remove,
    MMDPBE_OT_frame_item_move,
    MMDPBE_OT_organize_std_bones,
    MMDPBE_OT_fix_deform_order,
    MMDPBE_OT_pmxe_bone_click,
    MMDPBE_OT_pmxe_move,
    MMDPBE_OT_pmxe_add,
    MMDPBE_OT_pmxe_remove,
    MMDPBE_OT_mm_offset_add,
    MMDPBE_OT_mm_offset_remove,
    MMDPBE_OT_gm_offset_add,
    MMDPBE_OT_gm_offset_remove,
    MMDPBE_OT_bm_offset_add,
    MMDPBE_OT_bm_offset_remove,
    MMDPBE_OT_bm_pose_edit,
    MMDPBE_OT_bm_pose_apply,
    MMDPBE_OT_bm_pose_clear,
    MMDPBE_OT_pmxe_apply_selected,
    MMDPBE_OT_pmxe_select_all,
    MMDPBE_OT_pmxe_refresh_bones,
    MMDPBE_OT_pmxe_morph_click,
    MMDPBE_OT_morph_refresh,
    MMDPBE_OT_morph_bind,
    MMDPBE_OT_morph_unbind,
    MMDPBE_OT_morph_value_reset,
    MMDPBE_OT_morph_value_reset_all,
    MMDPBE_OT_mat_refresh,
    MMDPBE_OT_pmxe_mat_click,
    MMDPBE_OT_edge_to_linear,
    MMDPBE_OT_edge_to_srgb,
    MMDPBE_OT_edge_get_from_mat,
    MMDPBE_OT_edge_apply,
    MMDPBE_OT_morph_sync_frame,
    MMDPBE_OT_morph_split_lr,
    MMDPBE_OT_create_mat_order_obj,
    MMDPBE_OT_matmorph_create,
    MMDPBE_OT_matmorph_preset,
    MMDPBE_OT_morph_apply_template,
    MMDPBE_OT_pmxe_bone_panel,
    MMDPBE_OT_load_active,
    MMDPBE_OT_rename,
    MMDPBE_OT_name_convert,
)
