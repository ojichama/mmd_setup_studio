# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_io module



import bpy
import csv
import math
from mathutils import Vector, Euler, Matrix
from bpy.props import BoolProperty, FloatProperty, StringProperty, EnumProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper, ExportHelper
from .utils import *


class MMDPBE_OT_morph_apply_csv(Operator, ImportHelper):
    bl_idname = "mmd_pbe.morph_apply_csv"
    bl_label = "CSVからカテゴリ自動設定"
    bl_description = ("PMXエクスポート用モーフCSVを読み込み、名前が一致するモーフの"
                      "パネル(カテゴリ)を自動設定する")
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".csv"
    filter_glob: StringProperty(default="*.csv", options={"HIDDEN"})
    only_listed: BoolProperty(
        name="一覧の選択中のみ", default=False,
        description="ONの場合、モーフ一覧で選択中のモーフだけに適用")

    def execute(self, context):
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        # CSV解析: PmxMorph 行 → {名前: パネル番号}
        name_to_panel = {}
        try:
            with open(self.filepath, encoding="utf-8-sig", newline="") as f:
                for row in csv.reader(f):
                    if len(row) >= 5 and row[0].strip() == "PmxMorph":
                        nm = row[1].strip()
                        try:
                            panel = int(row[3])
                        except ValueError:
                            continue
                        if nm:
                            name_to_panel[nm] = panel
        except Exception as e:
            self.report({"ERROR"}, "CSV読み込み失敗: %s" % e)
            return {"CANCELLED"}
        if not name_to_panel:
            self.report({"WARNING"}, "CSVにPmxMorph行が見つかりませんでした")
            return {"CANCELLED"}

        s = context.scene.mmd_pbe
        listed = None
        if self.only_listed:
            listed = {it.name for it in s.pmxe_morphs if it.select}

        applied = 0
        unmatched = 0
        for mtype, _label, _panel in _MORPH_COLLS:
            coll = _morph_coll_by_type(root, mtype)
            if not coll:
                continue
            for m in coll:
                if listed is not None and m.name not in listed:
                    continue
                panel = name_to_panel.get(m.name)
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
        self.report({"INFO"}, "%d 個のモーフにカテゴリを設定（CSV %d 件 / 未一致 %d）"
                    % (applied, len(name_to_panel), unmatched))
        return {"FINISHED"}


class MMDPBE_OT_bone_order_export(Operator):
    bl_idname = "mmd_pbe.bone_order_export"
    bl_label = "順序テキストを書き出し"
    bl_description = "現在のMMDボーン順（順序用メッシュの頂点グループ順）をテキストに保存する"
    bl_options = {"REGISTER"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mesh = _bone_order_mesh(context)
        if mesh is None:
            self.report({"ERROR"}, "ボーン順序用メッシュが見つかりません")
            return {"CANCELLED"}
        path = bpy.path.abspath(s.bone_order_path) if s.bone_order_path else ""
        if not path:
            self.report({"ERROR"}, "保存先の順序テキストパスを指定してください")
            return {"CANCELLED"}
        try:
            with open(path, "w", encoding="utf-8") as f:
                for vg in mesh.vertex_groups:
                    f.write(vg.name + "\n")
        except Exception as e:
            self.report({"ERROR"}, "書き出し失敗: %s" % e)
            return {"CANCELLED"}
        self.report({"INFO"}, "%d 件の順序を書き出しました" % len(mesh.vertex_groups))
        return {"FINISHED"}


class MMDPBE_OT_bone_order_apply(Operator):
    bl_idname = "mmd_pbe.bone_order_apply"
    bl_label = "順序テキストを適用"
    bl_description = "テキストの並び順に合わせて、順序用メッシュの頂点グループ（＝MMDボーン順）を並べ替える"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mesh = _bone_order_mesh(context)
        if mesh is None:
            self.report({"ERROR"}, "ボーン順序用メッシュが見つかりません")
            return {"CANCELLED"}
        path = bpy.path.abspath(s.bone_order_path) if s.bone_order_path else ""
        if not path:
            self.report({"ERROR"}, "順序テキストのパスを指定してください")
            return {"CANCELLED"}
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = [ln.strip() for ln in f.readlines()]
        except Exception as e:
            self.report({"ERROR"}, "読み込み失敗: %s" % e)
            return {"CANCELLED"}
        order = [ln for ln in lines if ln and not ln.startswith("#")]
        present = {vg.name for vg in mesh.vertex_groups}
        target = [n for n in order if n in present]
        if not target:
            self.report({"WARNING"}, "テキスト内に一致する頂点グループ名がありません")
            return {"CANCELLED"}

        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = mesh
        moved = 0
        try:
            with context.temp_override(object=mesh, active_object=mesh):
                for target_pos, name in enumerate(target):
                    vg = mesh.vertex_groups.get(name)
                    if vg is None:
                        continue
                    cur = vg.index
                    if cur <= target_pos:
                        continue
                    mesh.vertex_groups.active_index = cur
                    steps = cur - target_pos
                    for _ in range(steps):
                        bpy.ops.object.vertex_group_move(direction="UP")
                    moved += 1
        except Exception as e:
            self.report({"ERROR"}, "並べ替え失敗: %s" % e)

        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        skipped = len(order) - len(target)
        msg = "順序を適用しました（対象 %d 件" % len(target)
        if skipped:
            msg += " / 不一致 %d 件" % skipped
        msg += "）"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_import_csv_physics(Operator, ImportHelper):
    bl_idname = "mmd_pbe.import_csv_physics"
    bl_label = "PMXE CSVから物理を取り込み"
    bl_description = "PMXエディタ出力CSVの剛体/ジョイントを、アクティブのMMDモデル(アーマチュア)にmmd_tools仕様で生成する"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".csv"
    filter_glob: StringProperty(default="*.csv", options={"HIDDEN"})

    scale: FloatProperty(
        name="スケール",
        description="MMD座標→Blender座標の倍率。対象モデルの取込スケールに合わせる（mmd_tools標準は1.0）",
        default=1.0, min=1e-4, max=1000.0,
    )
    mode: EnumProperty(
        name="動作",
        items=[
            ("BOTH", "作成＋更新", "同名は新しい数値で更新し、無いものは新規作成"),
            ("UPDATE", "更新のみ", "同名(MMD名一致)の剛体/ジョイントだけ新しい数値に更新（新規は作らない）"),
            ("CREATE", "新規のみ", "無いものだけ新規作成し、同名はそのまま（更新しない）"),
        ],
        default="BOTH",
    )

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "scale")
        col.prop(self, "mode")

    def execute(self, context):
        model_mod, rb_mod, MoveObject = _import_mmd_tools_api()
        if model_mod is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません。先に mmd_tools を有効化してください")
            return {"CANCELLED"}
        FnModel = model_mod.FnModel
        FnRigidBody = rb_mod.FnRigidBody

        # --- 対象アーマチュア / モデルROOT ---
        act = context.active_object
        if act is None:
            self.report({"ERROR"}, "アクティブオブジェクトがありません")
            return {"CANCELLED"}
        root = FnModel.find_root_object(act)
        if root is None:
            self.report({"ERROR"}, "アクティブがmmd_toolsのMMDモデルに属していません（先にモデル化が必要）")
            return {"CANCELLED"}
        arm = FnModel.find_armature_object(root)
        if arm is None:
            self.report({"ERROR"}, "モデルにアーマチュアが見つかりません")
            return {"CANCELLED"}

        # --- MMDボーン名 → Blenderボーン名 の対応表（リネーム済みでも引ける） ---
        mmd2bone = {}
        for pb in arm.pose.bones:
            nj = getattr(getattr(pb, "mmd_bone", None), "name_j", "") or ""
            key = nj if nj else pb.name
            mmd2bone.setdefault(key, pb.name)
            mmd2bone.setdefault(pb.name, pb.name)

        # --- CSV読込 ---
        try:
            with open(self.filepath, "r", encoding="utf-8-sig", newline="") as fp:
                rows = list(csv.reader(fp))
        except Exception as e:
            self.report({"ERROR"}, "CSV読込失敗: %s" % e)
            return {"CANCELLED"}
        bodies = [r for r in rows if r and r[0] == "PmxBody" and len(r) >= 22]
        joints = [r for r in rows if r and r[0] == "PmxJoint" and len(r) >= 30]
        if not bodies and not joints:
            self.report({"ERROR"}, "PmxBody/PmxJoint 行が見つかりません")
            return {"CANCELLED"}

        S = self.scale
        ctx = context

        # --- 既存オブジェクトを MMD名 で索引（更新判定用） ---
        def _in_model(o):
            return _find_root(o) is root
        rig_by = {}
        joint_by = {}
        for o in context.scene.objects:
            t = _mmd_type(o)
            if t == "RIGID_BODY" and _in_model(o):
                rig_by[o.mmd_rigid.name_j] = o
            elif t == "JOINT" and _in_model(o):
                joint_by[o.mmd_joint.name_j] = o

        rigid_group = FnModel.ensure_rigid_group_object(ctx, root)

        created_rigid = 0
        updated_rigid = 0
        skipped_no_bone = []      # (剛体名, CSVボーン名)
        skipped_exist_r = 0       # 新規のみモードで既存だったもの
        no_target_r = 0           # 更新のみモードで該当が無かったもの

        # --- 剛体: 作成 / 更新 ---
        for i, r in enumerate(bodies):
            name = r[1]; name_e = r[2]; csv_bone = r[3]
            dyn = int(_f(r[4])); group = int(_f(r[5])); noncol = r[6]; shape = int(_f(r[7]))
            sx, sy, sz = _f(r[8]), _f(r[9]), _f(r[10])
            lx, ly, lz = _f(r[11]), _f(r[12]), _f(r[13])
            rxd, ryd, rzd = _f(r[14]), _f(r[15]), _f(r[16])
            mass, lin_d, ang_d, rest, fric = _f(r[17]), _f(r[18]), _f(r[19]), _f(r[20]), _f(r[21])

            existing = rig_by.get(name)
            if existing is not None:
                if self.mode == "CREATE":   # 既存はそのまま
                    skipped_exist_r += 1
                    continue
                target = existing
                is_update = True
            else:
                if self.mode == "UPDATE":   # 更新のみ → 新規は作らない
                    no_target_r += 1
                    continue
                target = None
                is_update = False

            # 対象ボーン解決（無ければスキップ）
            bone_name = mmd2bone.get(csv_bone) if csv_bone else None
            if csv_bone == "" or bone_name is None:
                skipped_no_bone.append((name, csv_bone))
                continue

            loc = Vector((lx, lz, ly)) * S
            rr = (math.radians(rxd), math.radians(ryd), math.radians(rzd))
            rot = Euler((-rr[0], -rr[2], -rr[1]))  # .xzy * -1
            if shape == 1:  # BOX はサイズも xzy 入替
                size = Vector((sx, sz, sy)) * S
            else:
                size = Vector((sx, sy, sz)) * S
            mask = [False] * 16
            for tok in noncol.split():
                try:
                    idx = int(tok) - 1
                    if 0 <= idx < 16:
                        mask[idx] = True
                except Exception:
                    pass

            if target is None:
                target = FnRigidBody.new_rigid_body_object(ctx, rigid_group)
            elif is_update:
                # 既存メッシュがあると size が相対スケールになるため、絶対再生成させる
                try:
                    target.data.clear_geometry()
                except Exception:
                    pass
            FnRigidBody.setup_rigid_body_object(
                obj=target, shape_type=shape, location=loc, rotation=rot, size=size,
                dynamics_type=dyn, collision_group_number=group, collision_group_mask=mask,
                name=name, name_e=name_e, bone=bone_name,
                mass=mass, friction=fric, angular_damping=ang_d, linear_damping=lin_d, bounce=rest,
            )
            if not is_update:
                target.hide_set(True)
                # 追加した剛体は PMXE のグループ色で表示する
                _pmxe_color_rigid_group(group)
                created_rigid += 1
            else:
                updated_rigid += 1
            # CSV並び順を反映（mmd_tools同様の 000_ プレフィックス）
            if MoveObject is not None:
                MoveObject.set_index(target, i)
            rig_by[name] = target

        # --- ジョイント解決用：モデル内の全剛体（既存+新規）を MMD名 で再索引 ---
        rig_by = {}
        for o in context.scene.objects:
            if _mmd_type(o) == "RIGID_BODY" and _in_model(o):
                rig_by[o.mmd_rigid.name_j] = o

        joint_group = FnModel.ensure_joint_group_object(ctx, root)
        disp = FnModel.get_empty_display_size(root)

        created_joint = 0
        updated_joint = 0
        skipped_exist_j = 0
        no_target_j = 0
        unconnected = []  # (joint名, "A:xxx / B:yyy")

        for i, r in enumerate(joints):
            jname = r[1]; jname_e = r[2]; a_name = r[3]; b_name = r[4]
            jlx, jly, jlz = _f(r[6]), _f(r[7]), _f(r[8])
            jrxd, jryd, jrzd = _f(r[9]), _f(r[10]), _f(r[11])
            ll = (_f(r[12]), _f(r[13]), _f(r[14]))  # 移動下限
            lu = (_f(r[15]), _f(r[16]), _f(r[17]))  # 移動上限
            rl = (_f(r[18]), _f(r[19]), _f(r[20]))  # 回転下限[deg]
            ru = (_f(r[21]), _f(r[22]), _f(r[23]))  # 回転上限[deg]
            spl = (_f(r[24]), _f(r[25]), _f(r[26]))  # バネ移動
            spa = (_f(r[27]), _f(r[28]), _f(r[29]))  # バネ回転

            existing_j = joint_by.get(jname)
            if existing_j is not None:
                if self.mode == "CREATE":
                    skipped_exist_j += 1
                    continue
                jtarget = existing_j
                is_update_j = True
            else:
                if self.mode == "UPDATE":
                    no_target_j += 1
                    continue
                jtarget = None
                is_update_j = False

            rigid_a = rig_by.get(a_name)
            rigid_b = rig_by.get(b_name)
            if rigid_a is None or rigid_b is None:
                miss = []
                if rigid_a is None:
                    miss.append("A:" + a_name)
                if rigid_b is None:
                    miss.append("B:" + b_name)
                unconnected.append((jname, " / ".join(miss)))
                continue

            loc = Vector((jlx, jlz, jly)) * S
            jr = (math.radians(jrxd), math.radians(jryd), math.radians(jrzd))
            rot = Euler((-jr[0], -jr[2], -jr[1]))
            max_loc = Vector((lu[0], lu[2], lu[1])) * S
            min_loc = Vector((ll[0], ll[2], ll[1])) * S
            rlr = (math.radians(rl[0]), math.radians(rl[1]), math.radians(rl[2]))
            rur = (math.radians(ru[0]), math.radians(ru[1]), math.radians(ru[2]))
            max_rot = Euler((-rlr[0], -rlr[2], -rlr[1]))  # 下限.xzy*-1
            min_rot = Euler((-rur[0], -rur[2], -rur[1]))  # 上限.xzy*-1
            spring_lin = Vector((spl[0], spl[2], spl[1]))
            spring_ang = Vector((spa[0], spa[2], spa[1]))

            if jtarget is None:
                jtarget = FnRigidBody.new_joint_object(ctx, joint_group, disp)
            FnRigidBody.setup_joint_object(
                obj=jtarget, name=jname, name_e=jname_e, location=loc, rotation=rot,
                rigid_a=rigid_a, rigid_b=rigid_b,
                maximum_location=max_loc, minimum_location=min_loc,
                maximum_rotation=max_rot, minimum_rotation=min_rot,
                spring_angular=spring_ang, spring_linear=spring_lin,
            )
            if not is_update_j:
                jtarget.hide_set(True)
                created_joint += 1
            else:
                updated_joint += 1
            if MoveObject is not None:
                MoveObject.set_index(jtarget, i)
            joint_by[jname] = jtarget

        # --- レポート（テキストデータブロックへ） ---
        lines = []
        lines.append("MMD Physics CSV Import レポート")
        lines.append("CSV: %s" % self.filepath)
        lines.append("動作モード: %s / スケール: %s" % (self.mode, S))
        lines.append("対象モデル: %s / アーマチュア: %s" % (root.name, arm.name))
        lines.append("")
        lines.append("剛体: 生成 %d / 更新 %d / ボーン無しでスキップ %d / 既存でスキップ %d / 該当無し %d (CSV総数 %d)"
                     % (created_rigid, updated_rigid, len(skipped_no_bone), skipped_exist_r, no_target_r, len(bodies)))
        lines.append("ジョイント: 生成 %d / 更新 %d / 未接続でスキップ %d / 既存でスキップ %d / 該当無し %d (CSV総数 %d)"
                     % (created_joint, updated_joint, len(unconnected), skipped_exist_j, no_target_j, len(joints)))
        lines.append("")
        lines.append("=== 対象ボーンが無くスキップした剛体 (%d) ===" % len(skipped_no_bone))
        for nm, bn in skipped_no_bone:
            lines.append("  剛体 '%s'  (関連ボーン: '%s')" % (nm, bn if bn else "(なし)"))
        lines.append("")
        lines.append("=== 剛体A/Bが未接続でスキップしたジョイント (%d) ===" % len(unconnected))
        for jn, miss in unconnected:
            lines.append("  Joint '%s'  未接続-> %s" % (jn, miss))
        text = "\n".join(lines)

        tname = "MMD_physics_import_report.txt"
        txt = bpy.data.texts.get(tname) or bpy.data.texts.new(tname)
        txt.clear()
        txt.write(text)

        self.report({"INFO"},
                    "剛体 生成%d/更新%d ジョイント 生成%d/更新%d ボーン無%d 未接続%d (詳細: %s)"
                    % (created_rigid, updated_rigid, created_joint, updated_joint,
                       len(skipped_no_bone), len(unconnected), tname))
        return {"FINISHED"}


class MMDPBE_OT_export_csv(Operator, ExportHelper):
    bl_idname = "mmd_pbe.export_csv"
    bl_label = "物理をCSV書き出し"
    bl_description = "アクティブMMDモデルの剛体/ジョイントをPMXE互換CSVとして書き出す"
    bl_options = {"REGISTER"}
    filename_ext = ".csv"
    filter_glob: StringProperty(default="*.csv", options={"HIDDEN"})
    scale: FloatProperty(name="スケール", default=1.0, min=1e-4, max=1000.0,
                         description="取込時と同じスケール。CSVへは座標をこの値で割って書き出す")

    def draw(self, context):
        self.layout.prop(self, "scale")

    def execute(self, context):
        model_mod, rb_mod, _mo = _import_mmd_tools_api()
        if model_mod is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        FnModel = model_mod.FnModel
        act = context.active_object
        root = FnModel.find_root_object(act) if act else None
        if root is None:
            self.report({"ERROR"}, "アクティブがMMDモデルに属していません")
            return {"CANCELLED"}
        arm = FnModel.find_armature_object(root)
        S = self.scale

        # Blenderボーン名 -> MMD名
        bone2mmd = {}
        if arm:
            for pb in arm.pose.bones:
                nj = getattr(getattr(pb, "mmd_bone", None), "name_j", "") or ""
                bone2mmd[pb.name] = nj if nj else pb.name

        def in_model(o):
            return _find_root(o) is root
        rigids = _sorted_by_index([o for o in context.scene.objects
                                   if _mmd_type(o) == "RIGID_BODY" and in_model(o)])
        joints = _sorted_by_index([o for o in context.scene.objects
                                   if _mmd_type(o) == "JOINT" and in_model(o)])
        shape2i = {"SPHERE": 0, "BOX": 1, "CAPSULE": 2}

        def r3(v):
            return [round(v[0], 6), round(v[1], 6), round(v[2], 6)]

        body_rows = []
        for o in rigids:
            mr = o.mmd_rigid
            loc = o.location
            mmd_loc = [loc.x / S, loc.z / S, loc.y / S]  # xzy / S
            e = o.rotation_euler
            mmd_rot = [math.degrees(-e.x), math.degrees(-e.z), math.degrees(-e.y)]
            sz = mr.size
            if mr.shape == "BOX":
                mmd_size = [sz[0] / S, sz[2] / S, sz[1] / S]
            else:
                mmd_size = [sz[0] / S, sz[1] / S, sz[2] / S]
            noncol = " ".join(str(i + 1) for i, v in enumerate(mr.collision_group_mask) if v)
            bone_mmd = bone2mmd.get(mr.bone, mr.bone)
            rb = o.rigid_body
            mass = rb.mass if rb else 1.0
            lind = rb.linear_damping if rb else 0.0
            angd = rb.angular_damping if rb else 0.0
            rest = rb.restitution if rb else 0.0
            fric = rb.friction if rb else 0.0
            body_rows.append(["PmxBody", mr.name_j, mr.name_e, bone_mmd, int(mr.type),
                              mr.collision_group_number, noncol, shape2i[mr.shape],
                              *r3(mmd_size), *r3(mmd_loc), *r3(mmd_rot),
                              round(mass, 6), round(lind, 6), round(angd, 6),
                              round(rest, 6), round(fric, 6)])

        joint_rows = []
        for o in joints:
            mj = o.mmd_joint
            rbc = o.rigid_body_constraint
            a = rbc.object1.mmd_rigid.name_j if (rbc and rbc.object1) else ""
            b = rbc.object2.mmd_rigid.name_j if (rbc and rbc.object2) else ""
            loc = o.location
            mmd_loc = [loc.x / S, loc.z / S, loc.y / S]
            e = o.rotation_euler
            mmd_rot = [math.degrees(-e.x), math.degrees(-e.z), math.degrees(-e.y)]
            if rbc:
                ll = [rbc.limit_lin_x_lower, rbc.limit_lin_y_lower, rbc.limit_lin_z_lower]
                lu = [rbc.limit_lin_x_upper, rbc.limit_lin_y_upper, rbc.limit_lin_z_upper]
                mmd_ll = [ll[0] / S, ll[2] / S, ll[1] / S]
                mmd_lu = [lu[0] / S, lu[2] / S, lu[1] / S]
                # 角度: 下限/上限が入替＋符号反転
                mmd_rlo = [math.degrees(-rbc.limit_ang_x_upper),
                           math.degrees(-rbc.limit_ang_z_upper),
                           math.degrees(-rbc.limit_ang_y_upper)]
                mmd_rup = [math.degrees(-rbc.limit_ang_x_lower),
                           math.degrees(-rbc.limit_ang_z_lower),
                           math.degrees(-rbc.limit_ang_y_lower)]
            else:
                mmd_ll = mmd_lu = mmd_rlo = mmd_rup = [0, 0, 0]
            spl = mj.spring_linear
            spa = mj.spring_angular
            mmd_spl = [spl[0], spl[2], spl[1]]
            mmd_spa = [spa[0], spa[2], spa[1]]
            joint_rows.append(["PmxJoint", mj.name_j, mj.name_e, a, b, 0,
                               *r3(mmd_loc), *r3(mmd_rot), *r3(mmd_ll), *r3(mmd_lu),
                               *r3(mmd_rlo), *r3(mmd_rup), *r3(mmd_spl), *r3(mmd_spa)])

        try:
            with open(self.filepath, "w", encoding="utf-8-sig", newline="") as fp:
                w = csv.writer(fp, lineterminator="\r\n")
                w.writerow([";PmxBody", "名前", "名前(英)", "関連ボーン名", "剛体タイプ",
                            "グループ", "非衝突グループ", "形状", "サイズX", "サイズY", "サイズZ",
                            "位置X", "位置Y", "位置Z", "回転X", "回転Y", "回転Z", "質量",
                            "移動減衰", "回転減衰", "反発力", "摩擦力"])
                w.writerows(body_rows)
                w.writerow([";PmxJoint", "名前", "名前(英)", "剛体A", "剛体B", "種類",
                            "位置X", "位置Y", "位置Z", "回転X", "回転Y", "回転Z",
                            "移動下限X", "移動下限Y", "移動下限Z", "移動上限X", "移動上限Y", "移動上限Z",
                            "回転下限X", "回転下限Y", "回転下限Z", "回転上限X", "回転上限Y", "回転上限Z",
                            "バネ移動X", "バネ移動Y", "バネ移動Z", "バネ回転X", "バネ回転Y", "バネ回転Z"])
                w.writerows(joint_rows)
        except Exception as e:
            self.report({"ERROR"}, "書き出し失敗: %s" % e)
            return {"CANCELLED"}
        self.report({"INFO"}, "剛体 %d / ジョイント %d 件を書き出しました" % (len(body_rows), len(joint_rows)))
        return {"FINISHED"}


class MMDPBE_OT_export_order_csv(Operator, ExportHelper):
    bl_idname = "mmd_pbe.export_order_csv"
    bl_label = "並べ替えCSV書き出し"
    bl_description = "現在の剛体/ジョイントの並び順をCSVに書き出す（編集して読み込むと並べ替え）"
    bl_options = {"REGISTER"}
    filename_ext = ".csv"
    filter_glob: StringProperty(default="*.csv", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, _rb, _mo = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        act = context.active_object
        root = FnModel.find_root_object(act) if (FnModel and act) else None
        if root is None:
            self.report({"ERROR"}, "アクティブがMMDモデルに属していません")
            return {"CANCELLED"}
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        objs = _sorted_by_index([o for o in context.scene.objects
                                 if _mmd_type(o) == mt and _find_root(o) is root])
        try:
            with open(self.filepath, "w", encoding="utf-8-sig", newline="") as fp:
                w = csv.writer(fp, lineterminator="\r\n")
                w.writerow([";Order", "種別=%s" % mt, "（この行は無視されます。下の行を並べ替えて保存）"])
                for o in objs:
                    nm = o.mmd_rigid.name_j if mt == "RIGID_BODY" else o.mmd_joint.name_j
                    w.writerow([nm])
        except Exception as e:
            self.report({"ERROR"}, "書き出し失敗: %s" % e)
            return {"CANCELLED"}
        self.report({"INFO"}, "%s の並び順 %d 件を書き出しました" % (mt, len(objs)))
        return {"FINISHED"}


class MMDPBE_OT_import_order_csv(Operator, ImportHelper):
    bl_idname = "mmd_pbe.import_order_csv"
    bl_label = "並べ替えCSV読み込み"
    bl_description = "CSVの順番に合わせて剛体/ジョイントの連番(NNN_)を振り直す"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".csv"
    filter_glob: StringProperty(default="*.csv", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        model_mod, _rb, MoveObject = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        if MoveObject is None or FnModel is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        act = context.active_object
        root = FnModel.find_root_object(act) if act else None
        if root is None:
            self.report({"ERROR"}, "アクティブがMMDモデルに属していません")
            return {"CANCELLED"}
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        by_name = {}
        for o in context.scene.objects:
            if _mmd_type(o) == mt and _find_root(o) is root:
                nm = o.mmd_rigid.name_j if mt == "RIGID_BODY" else o.mmd_joint.name_j
                by_name.setdefault(nm, o)
        try:
            with open(self.filepath, "r", encoding="utf-8-sig", newline="") as fp:
                rows = list(csv.reader(fp))
        except Exception as e:
            self.report({"ERROR"}, "読込失敗: %s" % e)
            return {"CANCELLED"}
        order = []
        for r in rows:
            if not r or r[0].startswith(";"):
                continue
            order.append(r[0])
        idx = 0
        renamed = 0
        missing = []
        for nm in order:
            o = by_name.get(nm)
            if o is None:
                missing.append(nm)
                continue
            MoveObject.set_index(o, idx)
            idx += 1
            renamed += 1
        msg = "%d 件を並べ替え" % renamed
        if missing:
            msg += " (CSVにあってモデルに無い: %d件)" % len(missing)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_add_rigid_mmd(Operator):
    bl_idname = "mmd_pbe.add_rigid_mmd"
    bl_label = "剛体を生成(選択ボーン)"
    bl_description = "mmd_toolsの剛体追加で選択ボーンに剛体を作り、連番の末尾へ番号付けする"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        model_mod, rb_mod, MoveObject = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        if FnModel is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        s = context.scene.mmd_pbe
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        arm = FnModel.find_armature_object(root)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}
        # 対象ボーン: 現在選択中のポーズボーン → ボーン一覧の選択 → アクティブボーン
        names = [pb.name for pb in arm.pose.bones if pb.select]
        if not names:
            names = [it.name for it in s.pmxe_bones
                     if it.select and arm.pose.bones.get(it.name)]
        if not names and arm.data.bones.active is not None:
            names = [arm.data.bones.active.name]
        if not names:
            self.report({"ERROR"}, "剛体を作るボーンを選択してください（ボーンを選択して＋）")
            return {"CANCELLED"}
        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="POSE")
        for pb in arm.pose.bones:
            pb.select = False
        for nm in names:
            pb = arm.pose.bones.get(nm)
            if pb is not None:
                pb.select = True
        ab = arm.pose.bones.get(names[0])
        if ab is not None:
            arm.data.bones.active = ab.bone
        before = {o for o in context.scene.objects if _mmd_type(o) == "RIGID_BODY"}
        try:
            bpy.ops.mmd_tools.rigid_body_add(
                rigid_type=s.rb_type, rigid_shape=s.rb_shape,
                collision_group_number=s.rb_group,
                mass=s.rb_mass, friction=s.rb_friction, bounce=s.rb_restitution,
                linear_damping=s.rb_lin_damp, angular_damping=s.rb_ang_damp,
            )
        except Exception as e:
            bpy.ops.object.mode_set(mode="OBJECT")
            context.view_layer.objects.active = prev_active
            self.report({"ERROR"}, "mmd_tools剛体追加に失敗: %s" % e)
            return {"CANCELLED"}
        new = [o for o in context.scene.objects if _mmd_type(o) == "RIGID_BODY" and o not in before]
        base = _next_index(context, root, "RIGID_BODY")
        rg = FnModel.find_rigid_group_object(root)
        for k, o in enumerate(_sorted_by_index(new)):
            if MoveObject:
                MoveObject.set_index(o, base + k)
            # rigidbodiesエンプティと同じコレクションへ格納
            _link_obj_to_group_collections(o, rg)
        bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        self.report({"INFO"}, "剛体 %d 件を生成（ボーン: %s）" % (len(new), "、".join(names)))
        return {"FINISHED"}


class MMDPBE_OT_add_joint_mmd(Operator):
    bl_idname = "mmd_pbe.add_joint_mmd"
    bl_label = "ジョイントを生成(選択剛体)"
    bl_description = "mmd_toolsのジョイント追加で選択剛体間にジョイントを作り、連番の末尾へ番号付けする"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        model_mod, rb_mod, MoveObject = _import_mmd_tools_api()
        FnModel = model_mod.FnModel if model_mod else None
        if FnModel is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        root = _pmxe_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデルが見つかりません")
            return {"CANCELLED"}
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        rigids = [o for o in context.selected_objects if _mmd_type(o) == "RIGID_BODY"]
        if len(rigids) < 2:
            self.report({"ERROR"}, "ビューポートで剛体を2つ以上選択してから＋を押してください")
            return {"CANCELLED"}
        if _mmd_type(context.active_object) != "RIGID_BODY":
            context.view_layer.objects.active = rigids[0]
        before = {o for o in context.scene.objects if _mmd_type(o) == "JOINT"}
        try:
            bpy.ops.mmd_tools.joint_add()
        except Exception as e:
            self.report({"ERROR"}, "mmd_toolsジョイント追加に失敗: %s" % e)
            return {"CANCELLED"}
        new = [o for o in context.scene.objects if _mmd_type(o) == "JOINT" and o not in before]
        base = _next_index(context, root, "JOINT")
        jg = FnModel.find_joint_group_object(root)
        for k, o in enumerate(_sorted_by_index(new)):
            if MoveObject:
                MoveObject.set_index(o, base + k)
            # jointsエンプティと同じコレクションへ格納
            _link_obj_to_group_collections(o, jg)
        self.report({"INFO"}, "ジョイント %d 件を生成し連番末尾(%d〜)へ" % (len(new), base))
        return {"FINISHED"}


class MMDPBE_OT_pick_bone(Operator):
    bl_idname = "mmd_pbe.pick_bone"
    bl_label = "ボーンをスポイト"
    bl_description = "3Dビューでボーンをクリックして、表示先/付与親に設定する（右クリック・ESCで中止）"
    bl_options = {"REGISTER", "UNDO"}

    field: bpy.props.StringProperty(default="display")  # "display" or "additional"

    def invoke(self, context, event):
        arm = _pmxe_armature(context)
        if arm is None or arm.type != "ARMATURE":
            ao = context.active_object
            arm = ao if (ao and ao.type == "ARMATURE") else None
        if arm is None or arm.data.bones.active is None:
            self.report({"WARNING"}, "アクティブボーンがありません")
            return {"CANCELLED"}
        self._arm = arm
        self._edit = arm.data.bones.active.name
        context.window_manager.modal_handler_add(self)
        try:
            context.workspace.status_text_set(
                "スポイト: 設定したいボーンをクリック / 右クリック・ESCで中止")
        except Exception:
            pass
        return {"RUNNING_MODAL"}

    def _finish(self, context):
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass
        try:
            for a in context.screen.areas:
                a.tag_redraw()
        except Exception:
            pass

    def modal(self, context, event):
        if event.type in {"RIGHTMOUSE", "ESC"}:
            self._finish(context)
            return {"CANCELLED"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            arm = self._arm
            new = arm.data.bones.active
            picked = new.name if new else None
            if picked and picked != self._edit:
                pb = arm.pose.bones.get(self._edit)
                if pb is not None:
                    try:
                        if self.field == "display":
                            pb.mmd_bone.display_connection_bone = picked
                        else:
                            pb.mmd_bone.additional_transform_bone = picked
                    except Exception as e:
                        self.report({"WARNING"}, "設定できませんでした: %s" % e)
            # 編集対象ボーンをアクティブに戻す
            eb = arm.data.bones.get(self._edit)
            if eb is not None:
                arm.data.bones.active = eb
            self._finish(context)
            return {"FINISHED"}
        return {"PASS_THROUGH"}


class MMDPBE_OT_create_tip_bones(Operator):
    bl_idname = "mmd_pbe.create_tip_bones"
    bl_label = "選択ボーンに先ボーンを作成"
    bl_description = ("選択中の各ボーンの末端に先ボーンを作成する。"
                     "先ボーン＝ティップ(is_tip)・表示先タイプ=ボーン・接続先ボーン空欄")
    bl_options = {"REGISTER", "UNDO"}

    hide_tip: bpy.props.BoolProperty(
        name="先ボーンを非表示にする", default=True,
        description="作成する先ボーンを非表示ボーン（PMX表示OFF）にする")

    @staticmethod
    def _tip_name(base):
        for suf in ("_L", "_R"):
            if base.endswith(suf):
                return base[:-len(suf)] + "先" + suf
        return base + "先"

    def execute(self, context):
        arm = _pmxe_armature(context)
        if arm is None or arm.type != "ARMATURE":
            ao = context.active_object
            arm = ao if (ao and ao.type == "ARMATURE") else None
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}

        # 選択ボーン名を収集（編集/ポーズ/オブジェクト いずれの選択も拾う）
        sel = []
        if context.mode == "EDIT_ARMATURE":
            sel = [b.name for b in arm.data.edit_bones if b.select]
        else:
            sel = _arm_selected_bone_names(arm)
        if not sel:
            self.report({"WARNING"}, "ボーンが選択されていません")
            return {"CANCELLED"}

        # 親の name_j を先に取得（編集モードでは mmd_bone を参照できないため）
        parent_namej = {}
        for bn in sel:
            pb = arm.pose.bones.get(bn)
            parent_namej[bn] = (pb.mmd_bone.name_j or bn) if pb else bn

        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        eb = arm.data.edit_bones
        created = []  # (tip_blender_name, parent_blender_name)
        for bn in sel:
            pe = eb.get(bn)
            if pe is None:
                continue
            t = eb.new(self._tip_name(bn))
            head = pe.tail.copy()
            d = (pe.tail - pe.head)
            d = d.normalized() if d.length > 1e-6 else Vector((0.0, 0.0, 1.0))
            length = max(pe.length * 0.4, 0.05)
            t.head = head
            t.tail = (head[0] + d[0] * length,
                      head[1] + d[1] * length,
                      head[2] + d[2] * length)
            t.roll = pe.roll
            t.parent = pe
            t.use_connect = True
            created.append((t.name, bn))
        bpy.ops.object.mode_set(mode="OBJECT")

        n = 0
        for tip_name, bn in created:
            pb = arm.pose.bones.get(tip_name)
            if pb is None:
                continue
            mb = pb.mmd_bone
            # 先ボーンの定義: ティップ＋表示先タイプ=ボーン＋接続先空欄
            mb.name_j = parent_namej.get(bn, bn) + "先"
            mb.is_tip = True
            mb.display_connection_type = "BONE"
            mb.display_connection_bone = ""
            if self.hide_tip:
                # Blender 5.0+ は pose_bone.hide が PMX表示フラグに対応
                try:
                    pb.hide = True
                except Exception:
                    pass
                try:
                    arm.data.bones[tip_name].hide = True
                except Exception:
                    pass
            n += 1

        try:
            bpy.ops.mmd_pbe.refresh()
        except Exception:
            pass
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        try:
            arm.data.update_tag()
            for _area in context.screen.areas:
                _area.tag_redraw()
        except Exception:
            pass
        self.report({"INFO"}, "先ボーンを作成しました: %d 本%s"
                    % (n, "（非表示）" if self.hide_tip else ""))
        return {"FINISHED"}


class MMDPBE_OT_connect_by_display(Operator):
    bl_idname = "mmd_pbe.connect_by_display"
    bl_label = "表示先ボーンで接続"
    bl_description = ("表示先(接続先)がボーンに設定されているボーンについて、その接続先が"
                     "自分の子なら use_connect で接続する（末端を接続先ボーンの頭に合わせる）")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        root = _pmxe_model_root(context)
        arm = None
        try:
            _mm, _rb, _mo = _import_mmd_tools_api()
            if _mm is not None and root is not None:
                arm = _mm.FnModel.find_armature_object(root)
        except Exception:
            arm = None
        if arm is None:
            arm = _pmxe_armature(context)
        if arm is None:
            self.report({"ERROR"}, "アーマチュアが見つかりません")
            return {"CANCELLED"}

        # 表示先=ボーン の (親ボーン名, 接続先ボーン名) を集める。
        # display_connection_bone は既に Blender ボーン名。
        pairs = []
        for pb in arm.pose.bones:
            if getattr(pb, "is_mmd_shadow_bone", False):
                continue
            mb = pb.mmd_bone
            if mb.display_connection_type == "BONE" and getattr(mb, "display_connection_bone", ""):
                pairs.append((pb.name, mb.display_connection_bone))

        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        try:
            bpy.ops.object.mode_set(mode="EDIT")
        except Exception as e:
            self.report({"ERROR"}, "編集モードに入れません: %s" % e)
            return {"CANCELLED"}
        eb = arm.data.edit_bones
        connected = 0
        skipped_not_child = 0
        for pname, cname in pairs:
            p = eb.get(pname)
            c = eb.get(cname)
            if p is None or c is None:
                continue
            if c.parent is None or c.parent.name != pname:
                # 接続先が子でない（単なる表示ポインタ）場合は use_connect できない
                skipped_not_child += 1
                continue
            # 末端を接続先ボーンの頭へ合わせてから接続
            p.tail = (c.head[0], c.head[1], c.head[2])
            if not c.use_connect:
                c.use_connect = True
                connected += 1
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
        context.view_layer.objects.active = prev_active
        if prev_active is not None and prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode=prev_mode)
            except Exception:
                pass
        self.report({"INFO"},
                    "接続しました: %d 本（接続先が子でない %d 本はスキップ）"
                    % (connected, skipped_not_child))
        return {"FINISHED"}


def _conv_pmx_lr(pmx_name):
    """PMX名(name_j)をmmd_tools流のBlenderボーン名へ変換する。
    接頭の「左/右」を除去し、末尾に _L / _R を付ける。
    例: 左手捩1 -> 手捩1_L / 右ｼﾞｬｹすそA-C -> ｼﾞｬｹすそA-C_R。
    左右接頭が無ければそのまま返す。"""
    if not pmx_name:
        return pmx_name
    if pmx_name.startswith("左"):
        return pmx_name[1:] + "_L"
    if pmx_name.startswith("右"):
        return pmx_name[1:] + "_R"
    return pmx_name


class MMDPBE_OT_import_bones_csv(Operator, ImportHelper):
    bl_idname = "mmd_pbe.import_bones_csv"
    bl_label = "CSVからボーン入れ替え"
    bl_description = ("PMXエクスポートのボーンCSVを読み込み、アーマチュアのボーン構成をCSVに合わせる。"
                      "CSVにあって無いボーンは追加、同名の実ボーンは位置等を更新、CSVに無い実ボーンは削除する。"
                      "mmd_toolsが内部で持つ shadow/dummy ボーンは対象外（保持）")
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".csv"
    filter_glob: StringProperty(default="*.csv", options={"HIDDEN"})

    do_add: BoolProperty(name="追加する", default=True,
                         description="CSVにあってアーマチュアに無いボーンを追加する")
    do_update: BoolProperty(name="既存ボーンの位置等を更新", default=True,
                            description="CSVと同名の実ボーンの位置・親・表示先・性能フラグをCSVに合わせて更新する")
    do_delete: BoolProperty(name="削除する", default=False,
                            description="CSVに無い実ボーンを削除する。"
                            "消すボーンのウェイトの統合と、剛体・ジョイントの削除は、"
                            "ボーン一覧の下のボタンの設定に従う")
    dry_run: BoolProperty(name="プレビューのみ（変更しない）", default=False,
                          description="ONのときは実際には変更せず、追加/更新/削除の件数だけ報告する。"
                          "実際に適用するにはOFF（既定）")
    pos_scale: FloatProperty(name="位置スケール", default=1.0, min=1e-4, max=10000.0,
                             description="CSVのPMX位置に掛けるスケール。mmd_tools標準の"
                             "取り込み(実寸=1.0)ならそのまま1.0。0.08等で取り込んだモデルは"
                             "その値にする")
    match_csv_order: BoolProperty(
        name="ボーン順序をCSVに合わせる", default=True,
        description="bone_idをCSVの行順で振り直し、一覧・PMX出力の順序をCSVと一致させる（付与親/表示先の参照は自動修正）")
    import_ik: BoolProperty(
        name="IKを取り込む", default=True,
        description="CSVのIK設定（IKTarget/Loop/リンク/角度制限）からmmd_tools流のIK制約を構築する")
    auto_scale: BoolProperty(name="スケール自動推定", default=False,
                             description="既存ボーン位置とCSVの比からスケールを推定する。"
                             "CSVで位置を大きく変える場合は誤推定するのでOFF推奨")

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "dry_run")
        layout.prop(self, "do_add")
        layout.prop(self, "do_update")
        layout.prop(self, "do_delete")
        layout.separator()
        layout.prop(self, "match_csv_order")
        layout.prop(self, "import_ik")
        layout.prop(self, "auto_scale")
        row = layout.row()
        row.enabled = not self.auto_scale
        row.prop(self, "pos_scale")

    def execute(self, context):
        # 空ルートを避け、実体のあるモデルのアーマチュアを対象にする
        root = _pmxe_model_root(context)
        arm = None
        try:
            _mm, _rb, _mo = _import_mmd_tools_api()
            if _mm is not None and root is not None:
                arm = _mm.FnModel.find_armature_object(root)
        except Exception:
            arm = None
        if arm is None:
            arm = _pmxe_armature(context)
        if root is None or arm is None:
            self.report({"ERROR"}, "MMDモデル/アーマチュアが見つかりません")
            return {"CANCELLED"}
        bones = _parse_pmx_bone_csv(self.filepath)
        if not bones:
            self.report({"ERROR"}, "CSVを読み込めない、またはPmxBone行がありません")
            return {"CANCELLED"}
        csv_names = [b["name"] for b in bones if b["name"]]
        csv_set = set(csv_names)
        bdict = {b["name"]: b for b in bones}
        # 実ボーン（shadow/dummy除外）。CSVはPMX名、Blenderのボーン名は
        # mmd_toolsにより別名(例: 左腕→腕_L)の場合があるので、PMX名(mmd_bone.name_j)で照合する。
        real_pbs = [pb for pb in arm.pose.bones
                    if not getattr(pb, "is_mmd_shadow_bone", False)]
        # PMX名 → Blenderボーン名 の解決表（name_j優先、Blender名でも引けるよう登録）
        bname_of = {}
        real_pmx = set()
        _nj_seen = {}
        _dup_nj = []
        for pb in real_pbs:
            nj = pb.mmd_bone.name_j or pb.name
            real_pmx.add(nj)
            # 同じ PMX名(name_j) を持つボーンが複数あると、CSVの親名/付与親名を
            # 一意に解決できず、片方にしか反映されない。検出して後で警告する。
            if nj in _nj_seen:
                _dup_nj.append((nj, _nj_seen[nj], pb.name))
            else:
                _nj_seen[nj] = pb.name
            bname_of.setdefault(nj, pb.name)
            bname_of.setdefault(pb.name, pb.name)
            # LR変換名でも引けるように別名登録（name_jが欠落/不一致でも
            # 末尾_L/_R形式のBlender名へ解決できるようにする）
            _cv = _conv_pmx_lr(nj)
            if _cv and _cv != nj:
                bname_of.setdefault(_cv, pb.name)

        def _resolve(pmx_name):
            r = bname_of.get(pmx_name)
            if r is None:
                r = bname_of.get(_conv_pmx_lr(pmx_name))
            return r

        add_list = [n for n in csv_names if _resolve(n) is None]
        update_list = [n for n in csv_names if _resolve(n) is not None]
        del_list = [pb.name for pb in real_pbs
                    if (pb.mmd_bone.name_j or pb.name) not in csv_set
                    and pb.name not in csv_set]
        # 削除対象のウェイト有無（頂点グループはBlenderボーン名）
        weighted = set()
        try:
            meshes = _model_meshes(root)
        except Exception:
            meshes = [o for o in bpy.data.objects if o.type == "MESH"]
        for o in meshes:
            if o.type != "MESH":
                continue
            vg = {v.name for v in o.vertex_groups}
            for n in del_list:
                if n in vg:
                    weighted.add(n)
        scale = _derive_pmx_scale(arm, bdict) if self.auto_scale else self.pos_scale

        if self.dry_run:
            self.report({"INFO"},
                        "プレビュー: 追加 %d / 更新 %d / 削除 %d（削除のうちウェイト有 %d）"
                        "・shadow/dummyは保持。実行は『プレビューのみ』を外す"
                        % (len(add_list), len(update_list) if self.do_update else 0,
                           len(del_list), len(weighted)))
            return {"FINISHED"}

        prev_active = context.view_layer.objects.active
        prev_mode = context.object.mode if context.object else "OBJECT"
        if context.object is not None and context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        context.view_layer.objects.active = arm
        try:
            arm.select_set(True)
        except Exception:
            pass
        added = 0
        deleted = 0
        # 消すボーンのウェイトは、消す前に親ボーンへ移して正規化する
        wres = None
        pres = None
        if self.do_delete and del_list:
            s_ = context.scene.mmd_pbe
            try:
                if s_.bone_del_merge:
                    wres = _bone_weights_to_parent(arm, del_list)
            except Exception:
                wres = None
            try:
                if s_.bone_del_physics:
                    pres = _bone_physics_remove(arm, del_list)
            except Exception:
                pres = None
        try:
            bpy.ops.object.mode_set(mode="EDIT")
        except Exception as e:
            self.report({"ERROR"}, "編集モードに入れません（アーマチュアがビューレイヤーにある必要があります）: %s" % e)
            return {"CANCELLED"}
        eb = arm.data.edit_bones
        step = max(0.01, 0.1 * scale)
        try:
            if self.do_delete:
                for n in del_list:
                    b = eb.get(n)
                    if b is not None:
                        eb.remove(b)
                        deleted += 1
                        bname_of.pop(n, None)
            # 追加: 新規ボーン（Blender名＝PMX名）を作り、解決表へ登録
            if self.do_add:
                for n in add_list:
                    # 既存Blender名 or LR変換名のボーンが既にあればそれを使う
                    _bl = _conv_pmx_lr(n)
                    if eb.get(n) is not None:
                        bname_of[n] = n
                        continue
                    if eb.get(_bl) is not None:
                        bname_of[n] = _bl
                        continue
                    # 新規: Blender名はmmd_tools流(_L/_R)で作成し、name_jは
                    # 後段のフラグ設定で元のPMX名(n)を設定する
                    nb = eb.new(_bl)
                    nb.head = (0.0, 0.0, 0.0)
                    nb.tail = (0.0, 0.0, step)
                    nb.use_connect = False
                    bname_of[n] = nb.name
                    added += 1
            # 位置等を設定する対象 = (CSV名, Blenderボーン名)
            target_pairs = []
            if self.do_add:
                target_pairs += [(n, bname_of.get(n)) for n in add_list]
            if self.do_update:
                target_pairs += [(n, _resolve(n)) for n in update_list]
            target_pairs = [(cn, bn) for (cn, bn) in target_pairs
                            if bn is not None and eb.get(bn) is not None]
            tset = {bn for (_cn, bn) in target_pairs}
            # 連結解除（親の移動で子の頭が引きずられないように）
            for bn in tset:
                e = eb.get(bn)
                if e is not None:
                    e.use_connect = False
            for e in eb:
                if e.parent is not None and e.parent.name in tset:
                    e.use_connect = False
            # 頭位置をCSVへ（ボーンごとに保護：1本失敗しても他へ波及させない）
            for cn, bn in target_pairs:
                try:
                    e = eb.get(bn)
                    info = bdict.get(cn)
                    if e is None or info is None:
                        continue
                    e.head = _pmx_to_blender(info["pos"], scale)
                except Exception:
                    pass
            # 親と表示先(tail)。CSVの親名/表示先名はPMX名なので解決する。
            # ボーンごとに保護し、循環になる親指定はスキップ（1本の失敗で
            # 以降の親・位置・tailが未適用のまま止まるのを防ぐ）。
            def _eb_is_descendant(cand, of_eb):
                x = cand
                while x is not None:
                    if x == of_eb:
                        return True
                    x = x.parent
                return False
            for cn, bn in target_pairs:
              try:
                e = eb.get(bn)
                info = bdict.get(cn)
                if e is None or info is None:
                    continue
                pname = info["parent"]
                pbn = bname_of.get(pname) if pname else None
                if pbn and eb.get(pbn) is not None:
                    pe = eb.get(pbn)
                    # 自分自身や自分の子孫を親にすると循環するのでスキップ
                    if pe is not e and not _eb_is_descendant(pe, e):
                        e.parent = pe
                    e.use_connect = False
                elif not pname:
                    e.parent = None
                # IK保持ボーン（IK制約あり）は、表示先がPMXでは(0,0,0)等になりがちで
                # 縮退tailを作るとIKがターゲットへ向けて大きく回転し、ポーズで崩れる。
                # そこで tail をIKターゲット(subtarget)の頭に合わせ、rest時点でIKを満たす。
                ikc = None
                _pb = arm.pose.bones.get(bn)
                if _pb is not None:
                    ikc = next((c for c in _pb.constraints if c.type == "IK"), None)
                if ikc is not None and ikc.subtarget and eb.get(ikc.subtarget) is not None:
                    tgt = eb.get(ikc.subtarget)
                    e.tail = (tgt.head[0], tgt.head[1], tgt.head[2])
                    if (Vector(e.tail) - Vector(e.head)).length < 1e-4:
                        e.tail = (e.head[0], e.head[1], e.head[2] + step)
                    continue
                tail_bn = bname_of.get(info["tail_bone"]) if info["tail_bone"] else None
                if info["tail_type"] == 1 and tail_bn and eb.get(tail_bn) is not None:
                    e.tail = eb.get(tail_bn).head
                else:
                    off = _pmx_to_blender(info["tail_off"], scale)
                    e.tail = (e.head[0] + off[0], e.head[1] + off[1], e.head[2] + off[2])
                if (Vector(e.tail) - Vector(e.head)).length < 1e-4:
                    e.tail = (e.head[0], e.head[1], e.head[2] + step)
              except Exception:
                pass
            # 接続先がボーン(tail_type=1)で、その接続先が自分の子なら
            # use_connect でボーンを実際に接続する（PMXの「接続先=ボーン」を再現）
            for cn, bn in target_pairs:
                e = eb.get(bn)
                info = bdict.get(cn)
                if e is None or info is None:
                    continue
                if info["tail_type"] == 1 and info["tail_bone"]:
                    cbn = bname_of.get(info["tail_bone"])
                    child = eb.get(cbn) if cbn else None
                    if (child is not None and child.parent == e
                            and (Vector(child.head) - Vector(e.tail)).length < 1e-4):
                        child.use_connect = True
        finally:
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        # 追加＋更新ボーンの mmd_bone / ロック / 表示 を設定
        flag_pairs = []
        if self.do_add:
            flag_pairs += [(n, bname_of.get(n)) for n in add_list]
        if self.do_update:
            flag_pairs += [(n, _resolve(n)) for n in update_list]
        updated = 0
        for cn, bn in flag_pairs:
            if bn is None:
                continue
            pb = arm.pose.bones.get(bn)
            if pb is None:
                continue
            info = bdict.get(cn)
            if info is None:
                continue
            if cn in set(update_list):
                updated += 1
            mb = pb.mmd_bone

            # 各フィールドを個別に適用する（1つが失敗しても他へ波及させない）。
            # 以前は全体を1つの try/except で囲っていたため、表示先など前半の
            # 設定で例外が出ると「付与率・付与親」まで丸ごとスキップされ、
            # ボーンによって反映されたりされなかったりする原因になっていた。
            def _ss(fn):
                try:
                    fn()
                except Exception:
                    pass

            if cn in add_list:
                _ss(lambda: setattr(mb, "name_j", cn))
            if info.get("name_e"):
                _ss(lambda: setattr(mb, "name_e", info["name_e"]))
            _ss(lambda: setattr(mb, "transform_order", info["order"]))
            _ss(lambda: setattr(mb, "transform_after_dynamics",
                                bool(info["after_phys"])))
            _ss(lambda: setattr(mb, "is_controllable", bool(info["ctrl"])))
            # 付与（回転付与/移動付与/付与率/付与親）を最優先で確実に適用
            _ss(lambda: setattr(mb, "has_additional_rotation",
                                bool(info.get("inherit_rot"))))
            _ss(lambda: setattr(mb, "has_additional_location",
                                bool(info.get("inherit_mov"))))
            _ss(lambda: setattr(mb, "additional_transform_influence",
                                info.get("inherit_ratio", 0.0)))
            _ipn = bname_of.get(info.get("inherit_parent") or "")
            _ss(lambda: setattr(mb, "additional_transform_bone",
                                _ipn if _ipn else ""))
            # 表示先（接続先）: CSV tail_type 1=ボーン / 0=オフセット
            def _apply_disp():
                # mmd_tools の取り込みと同じく、表示先なし（ボーン指定が空）とオフセット (0,0,0) は先端扱い。
                # 先端扱いでないと、書き出しで表示先なし(-1)がオフセットに変わる
                off0 = all(abs(v) < 1e-6 for v in info["tail_off"])
                if info["tail_type"] == 1:
                    tbn = bname_of.get(info["tail_bone"]) if info["tail_bone"] else None
                    if tbn and arm.pose.bones.get(tbn) is None:
                        tbn = None              # 表示先のボーンが消えている（削除した）なら表示先なし
                    mb.display_connection_type = "BONE"
                    mb.is_tip = not tbn
                    if tbn:
                        mb.display_connection_bone = tbn
                    else:
                        mb.display_connection_bone_id = -1
                else:
                    mb.display_connection_type = "OFFSET"
                    mb.is_tip = off0
            _ss(_apply_disp)
            # 固定軸（mmd_toolsはPMX座標のまま保持＝スウィズル不要）
            _ss(lambda: setattr(mb, "enabled_fixed_axis",
                                bool(info.get("fixed_axis_on"))))
            if bool(info.get("fixed_axis_on")):
                _ss(lambda: setattr(mb, "fixed_axis",
                                    info.get("fixed_axis", (0.0, 0.0, 0.0))))
            # ローカル軸（同上）
            _ss(lambda: setattr(mb, "enabled_local_axes",
                                bool(info.get("local_axes_on"))))
            if bool(info.get("local_axes_on")):
                _ss(lambda: setattr(mb, "local_axis_x",
                                    info.get("local_x", (1.0, 0.0, 0.0))))
                _ss(lambda: setattr(mb, "local_axis_z",
                                    info.get("local_z", (0.0, 0.0, 1.0))))
            try:
                pb.lock_rotation = [not bool(info["rot"])] * 3
                pb.lock_location = [not bool(info["mov"])] * 3
            except Exception:
                pass
            # 表示: Blender 5 はポーズボーンの hide、4.x はボーンの hide（mmd_tools の書き出しが見る方）
            try:
                if hasattr(pb, "hide"):
                    pb.hide = (info["vis"] == 0)
                else:
                    pb.bone.hide = (info["vis"] == 0)
            except Exception:
                pass
        # --- ボーン順序をCSVに合わせる（bone_idをCSV行順で再割当） ---
        # エクスポータ/一覧はbone_id順で並ぶため、CSV順に振り直すと出力・一覧とも一致する。
        if self.match_csv_order and not self.dry_run:
            try:
                # 重要: bone_idを変えると付与親/表示先の「名前ゲッター」は
                # 変更後には解決できなくなるため、必ず変更前に名前を退避する。
                ref = {}
                for pb in arm.pose.bones:
                    if getattr(pb, "is_mmd_shadow_bone", False):
                        continue
                    mb = pb.mmd_bone
                    ref[pb.name] = (mb.additional_transform_bone,
                                    mb.display_connection_bone)
                # --- 新しい並びを構築 ---
                # CSVに無い実ボーン（手動追加したキャンセルIK等）を末尾送りにせず、
                # 現在のbone_id順で「直前にあるCSVボーン」に紐付けて位置を保つ。
                def _is_real(pb):
                    return (not getattr(pb, "is_mmd_shadow_bone", False)
                            and "_dummy" not in pb.name and "_shadow" not in pb.name)
                real_pbs = [pb for pb in arm.pose.bones if _is_real(pb)]
                cur_order = sorted(
                    real_pbs,
                    key=lambda b: (b.mmd_bone.bone_id if b.mmd_bone.bone_id >= 0
                                   else 1 << 30, b.name))
                csv_present = set()
                for cn in csv_names:
                    bn = bname_of.get(cn)
                    if bn and arm.pose.bones.get(bn) is not None:
                        pb = arm.pose.bones[bn]
                        if _is_real(pb):
                            csv_present.add(bn)
                # 現在順で各CSVボーンの直後に続く非CSVボーンをグループ化
                head = []
                after = {}
                last = None
                for b in cur_order:
                    if b.name in csv_present:
                        last = b.name
                    elif last is None:
                        head.append(b.name)
                    else:
                        after.setdefault(last, []).append(b.name)
                new_order = list(head)
                seen = set(new_order)
                for cn in csv_names:
                    bn = bname_of.get(cn)
                    if not bn or bn not in csv_present or bn in seen:
                        continue
                    new_order.append(bn)
                    seen.add(bn)
                    for nb in after.get(bn, []):
                        if nb not in seen:
                            new_order.append(nb)
                            seen.add(nb)
                # どのグループにも入らなかった実ボーンは現在順のまま末尾へ
                for b in cur_order:
                    if b.name not in seen:
                        new_order.append(b.name)
                        seen.add(b.name)
                # bone_id を新しい並びで振り直し
                for i, bn in enumerate(new_order):
                    pb = arm.pose.bones.get(bn)
                    if pb is not None:
                        pb.mmd_bone.bone_id = i
                # 退避した名前で付与親/表示先を再設定→新しいbone_idで解決される
                for pb in arm.pose.bones:
                    an, dn = ref.get(pb.name, ("", ""))
                    mb = pb.mmd_bone
                    if an and arm.pose.bones.get(an) is not None:
                        mb.additional_transform_bone = an
                    if dn and arm.pose.bones.get(dn) is not None:
                        mb.display_connection_bone = dn
            except Exception:
                pass
        # --- IKを取り込む（mmd_tools流のIK制約を構築） ---
        n_ik = 0
        if self.import_ik and not self.dry_run:
            try:
                if arm.mode == "EDIT":
                    context.view_layer.objects.active = arm
                    bpy.ops.object.mode_set(mode="OBJECT")
                iklinks = _parse_pmx_iklinks(self.filepath)
                n_ik = _build_ik_from_csv(arm, arm, bones, iklinks, _resolve)
            except Exception:
                n_ik = 0
        try:
            bpy.ops.mmd_pbe.refresh()
        except Exception:
            pass
        try:
            context.view_layer.objects.active = prev_active
        except Exception:
            pass
        # プロパティパネル等が古い表示先/付与値をキャッシュしないよう再描画を促す
        try:
            arm.data.update_tag()
            for _area in context.screen.areas:
                _area.tag_redraw()
        except Exception:
            pass
        msg = "ボーン入れ替え: 追加 %d / 更新 %d / 削除 %d" % (added, updated, deleted)
        if self.import_ik:
            msg += " / IK構築 %d" % n_ik
        if pres and (pres["rigids"] or pres["joints"]):
            msg += "（剛体 %d 個とジョイント %d 個も削除）" % (pres["rigids"], pres["joints"])
        if self.do_delete and weighted:
            if wres is not None:
                msg += "（ウェイト有を %d 件削除。頂点 %d 個のウェイトを親ボーンへ移して正規化）" % (len(weighted), wres["verts"])
                if wres["orphan"]:
                    msg += "（親の無い %d 本は移す先が無く、頂点グループを残しました）" % len(wres["orphan"])
            else:
                msg += "（ウェイト有を %d 件削除→変形に注意）" % len(weighted)
        elif self.do_update and updated:
            msg += "（位置更新はメッシュ変形に影響する場合あり）"
        if _dup_nj:
            _names = "、".join(sorted({d[0] for d in _dup_nj}))
            self.report({"WARNING"},
                        "PMX名(name_j)が重複するボーンがあり、親/付与親を一意に"
                        "解決できません: %s（該当ボーンの親・付与親が正しく反映"
                        "されない場合があります）" % _names)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_morph_apply_csv,
    MMDPBE_OT_bone_order_export,
    MMDPBE_OT_bone_order_apply,
    MMDPBE_OT_import_csv_physics,
    MMDPBE_OT_export_csv,
    MMDPBE_OT_export_order_csv,
    MMDPBE_OT_import_order_csv,
    MMDPBE_OT_add_rigid_mmd,
    MMDPBE_OT_add_joint_mmd,
    MMDPBE_OT_create_tip_bones,
    MMDPBE_OT_pick_bone,
    MMDPBE_OT_connect_by_display,
    MMDPBE_OT_import_bones_csv,
)
