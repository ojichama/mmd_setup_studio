# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_list module



import bpy
from bpy.props import BoolProperty, IntProperty, EnumProperty
from bpy.types import Operator
from .utils import *


class MMDPBE_OT_refresh(Operator):
    bl_idname = "mmd_pbe.refresh"
    bl_label = "リスト更新"
    bl_description = "対象範囲から剛体/ジョイントの一覧を作り直す"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        _ensure_live_timer()
        # 削除済みなのに参照だけ残っている剛体/Jointを先に片付ける
        cleared, removed = _purge_dead_physics_all(context)
        _rebuild_list(context)
        msg = "%d 件" % len(context.scene.mmd_pbe.items)
        if cleared or removed:
            msg += "（残骸を整理: 参照%d / 削除%d）" % (cleared, removed)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MMDPBE_OT_open_window(Operator):
    bl_idname = "mmd_pbe.open_window"
    bl_label = "別ウィンドウで開く"
    bl_description = "現在の3DビューとNパネル（MMD物理）を複製した独立ウィンドウを開く"
    bl_options = {"REGISTER"}

    def execute(self, context):
        area = context.area
        if area is None or area.type != "VIEW_3D":
            # 3Dビューのエリアを探して上書き
            area = next((a for w in context.window_manager.windows
                         for a in w.screen.areas if a.type == "VIEW_3D"), None)
        before = set(context.window_manager.windows)
        try:
            if area is not None and area.type == "VIEW_3D":
                with context.temp_override(area=area):
                    bpy.ops.wm.window_new()
            else:
                bpy.ops.wm.window_new()
        except Exception as e:
            self.report({"ERROR"}, "別ウィンドウを開けませんでした: %s" % e)
            return {"CANCELLED"}
        # 新しいウィンドウのNパネルを開く
        new_wins = [w for w in context.window_manager.windows if w not in before]
        for w in new_wins:
            for a in w.screen.areas:
                if a.type == "VIEW_3D":
                    for sp in a.spaces:
                        if sp.type == "VIEW_3D":
                            try:
                                sp.show_region_ui = True
                            except Exception:
                                pass
        self.report({"INFO"}, "別ウィンドウを開きました（Nパネルで操作できます）")
        return {"FINISHED"}


class MMDPBE_OT_list_click(Operator):
    bl_idname = "mmd_pbe.list_click"
    bl_label = "選択"
    bl_description = ("クリック=単独選択 / Ctrl+クリック=トグル / "
                     "Shift+クリック=範囲選択（アウトライナー風）")
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"HIDDEN"})

    def _apply(self, context, shift, ctrl):
        s = context.scene.mmd_pbe
        items = s.items
        i = self.index
        n = len(items)
        if not (0 <= i < n):
            return {"CANCELLED"}
        if shift:
            anchor = s.active_index if 0 <= s.active_index < n else i
            lo, hi = (anchor, i) if anchor <= i else (i, anchor)
            for j in range(lo, hi + 1):
                if not items[j].select:
                    items[j].select = True
        elif ctrl:
            items[i].select = not items[i].select
        else:
            for it in items:
                if it.select:
                    it.select = False
            items[i].select = True
        s.active_index = i
        # シーン選択を一覧と同期（Alt+クリックの複数編集を効かせるため）。OBJECTモードのみ。
        if context.mode == "OBJECT":
            global _syncing
            _syncing = True
            try:
                for it in items:
                    if it.obj is not None:
                        it.obj.select_set(it.select)
                act = items[i].obj
                if act is not None:
                    context.view_layer.objects.active = act
            except Exception:
                pass
            finally:
                _syncing = False
        _tag_redraw_view3d()
        return {"FINISHED"}

    def invoke(self, context, event):
        return self._apply(context, event.shift, event.ctrl)

    def execute(self, context):
        return self._apply(context, False, False)


class MMDPBE_OT_select(Operator):
    bl_idname = "mmd_pbe.select"
    bl_label = "選択"
    bl_options = {"REGISTER", "UNDO"}
    action: EnumProperty(
        items=[("SELECT", "全選択", ""), ("DESELECT", "全解除", ""), ("INVERT", "反転", ""),
               ("VISIBLE", "表示中", "")],
        options={"HIDDEN"},
    )

    @classmethod
    def description(cls, context, properties):
        # ボタンはアイコンだけなので、何をするかをツールチップで出す
        return {"SELECT": "一覧の剛体／ジョイントをすべて選ぶ（非表示のものも表示して選ぶ）",
                "DESELECT": "一覧の選択をすべて外す",
                "INVERT": "見えているものの選択を反転する",
                "VISIBLE": "見えているものだけを選ぶ"}.get(properties.action, "選択")

    def execute(self, context):
        # 一覧のチェックは、ライブ同期のタイマーが 0.2 秒ごとに 3D ビューの選択で上書きする。
        # チェックだけを変えても元に戻るので、3D ビューの選択そのものを変える（一覧はそれに従う）。
        #   全選択 … 非表示のものも表示して選ぶ / 表示中 … 見えているものだけ選ぶ
        #   反転 … 見えているものの選択を入れ替える / 全解除 … すべて外す
        from . import utils as _U      # 同期中の印は utils 側の変数（import * では共有されない）
        items = [it for it in context.scene.mmd_pbe.items if it.obj is not None]
        _U._syncing = True
        try:
            for it in items:
                o = it.obj
                try:
                    if self.action == "SELECT":
                        o.hide_set(False)
                        v = True
                    elif self.action == "DESELECT":
                        v = False
                    elif self.action == "VISIBLE":
                        v = not o.hide_get()
                    else:
                        v = (not o.hide_get()) and not o.select_get()
                    o.select_set(v)
                    it.select = v
                except Exception:
                    it.select = False      # ビューレイヤーに無いものは選べない
            # アクティブが選択から外れたら、選んだものの先頭をアクティブにする
            chosen = [it.obj for it in items if it.select]
            act = context.view_layer.objects.active
            if chosen and act not in chosen:
                context.view_layer.objects.active = chosen[0]
        finally:
            _U._syncing = False
        _tag_redraw_view3d()
        return {"FINISHED"}


class MMDPBE_OT_filter_select(Operator):
    bl_idname = "mmd_pbe.filter_select"
    bl_label = "名前で一括"
    bl_options = {"REGISTER", "UNDO"}
    check: BoolProperty(default=True, options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        raw = s.name_filter.strip()
        if not raw:
            self.report({"WARNING"}, "絞り込み文字列が空です")
            return {"CANCELLED"}
        # カンマ/空白区切りで複数キーワード(OR)
        keys = [k.lower() for k in raw.replace(",", " ").replace("、", " ").split() if k]
        n = 0
        for it in s.items:
            nm = it.name.lower()
            if any(k in nm for k in keys):
                it.select = self.check
                n += 1
        self.report({"INFO"}, "%d 件を%s" % (n, "チェック" if self.check else "解除"))
        return {"FINISHED"}


class MMDPBE_OT_select_group(Operator):
    bl_idname = "mmd_pbe.select_group"
    bl_label = "グループでチェック"
    bl_description = "指定した衝突グループ番号の剛体をチェック（追加）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        n = 0
        for it in s.items:
            o = it.obj
            if o is not None and _mmd_type(o) == "RIGID_BODY" and o.mmd_rigid.collision_group_number == s.pick_group - 1:
                it.select = True
                n += 1
        self.report({"INFO"}, "グループ%d: %d 件をチェック" % (s.pick_group, n))
        return {"FINISHED"}


class MMDPBE_OT_sync_from_view(Operator):
    bl_idname = "mmd_pbe.sync_from_view"
    bl_label = "ビュー選択を取り込む"
    bl_description = "3Dビューで選択中のオブジェクトをチェック状態に反映"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        sel = set(o.name for o in context.selected_objects)
        for it in context.scene.mmd_pbe.items:
            it.select = it.name in sel
        return {"FINISHED"}


class MMDPBE_OT_select_in_view(Operator):
    bl_idname = "mmd_pbe.select_in_view"
    bl_label = "ビューで選択"
    bl_description = "チェック中の項目を3Dビュー上で選択する"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        if context.mode != "OBJECT":
            self.report({"WARNING"}, "オブジェクトモードで実行してください")
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        last = None
        for it in s.items:
            if it.select and it.obj is not None:
                try:
                    it.obj.select_set(True)
                    last = it.obj
                except Exception:
                    pass
        if last is not None:
            context.view_layer.objects.active = last
        return {"FINISHED"}


class MMDPBE_OT_select_related_joints(Operator):
    bl_idname = "mmd_pbe.select_related_joints"
    bl_label = "関連ジョイントを選択"
    bl_description = "選択／チェックした剛体に接続されているジョイントを表示・選択し、ジョイントモードに切り替える"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        rigids = set(_checked_or_selected(context, "RIGID_BODY"))
        if not rigids:
            self.report({"WARNING"}, "剛体をチェックまたはビュー選択してください")
            return {"CANCELLED"}
        related = []
        for o in context.scene.objects:
            if _mmd_type(o) != "JOINT":
                continue
            rbc = o.rigid_body_constraint
            if rbc and (rbc.object1 in rigids or rbc.object2 in rigids):
                related.append(o)
        if not related:
            self.report({"INFO"}, "接続されているジョイントが見つかりませんでした")
            return {"CANCELLED"}
        # 3Dビューで表示・選択
        if context.mode == "OBJECT":
            for o in context.selected_objects:
                o.select_set(False)
            for j in related:
                try:
                    j.hide_set(False)
                    j.select_set(True)
                except Exception:
                    pass
            context.view_layer.objects.active = related[0]
        # ジョイントモードに切替えてリスト上でもチェック
        s.list_mode = "JOINT"
        _rebuild_list(context)
        rel = set(related)
        for it in s.items:
            it.select = (it.obj in rel)
        _tag_redraw_view3d()
        self.report({"INFO"}, "関連ジョイント %d 件を選択しました" % len(related))
        return {"FINISHED"}


class MMDPBE_OT_visibility(Operator):
    bl_idname = "mmd_pbe.visibility"
    bl_label = "表示切替"
    bl_description = "剛体/ジョイントの表示・非表示を切り替える"
    bl_options = {"REGISTER", "UNDO"}
    target: EnumProperty(
        items=[("CHECKED", "チェック", ""), ("GROUP", "グループ", ""),
               ("VIEW", "ビュー選択", ""), ("ALL", "全て", "")],
        options={"HIDDEN"},
    )
    action: EnumProperty(items=[("SHOW", "表示", ""), ("HIDE", "非表示", "")], options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        what = {"CHECKED": "チェックした項目", "GROUP": "選んだグループの剛体",
                "VIEW": "3Dビューで選んだ項目", "ALL": "一覧の種類のものをすべて"}.get(properties.target, "")
        return "%sを%s" % (what, "表示する" if properties.action == "SHOW" else "隠す")

    def execute(self, context):
        s = context.scene.mmd_pbe
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        hide = (self.action == "HIDE")
        root = _find_root(context.active_object) if context.active_object else None

        def in_scope(o):
            return root is None or _find_root(o) is root

        objs = []
        if self.target == "CHECKED":
            objs = [it.obj for it in s.items
                    if it.select and it.obj is not None and _mmd_type(it.obj) == mt]
        elif self.target == "GROUP":
            groups = {i for i in range(16) if s.vis_mask[i]}
            objs = [o for o in context.scene.objects
                    if _mmd_type(o) == "RIGID_BODY" and in_scope(o)
                    and o.mmd_rigid.collision_group_number in groups]
        elif self.target == "VIEW":
            objs = [o for o in context.selected_objects
                    if _mmd_type(o) in {"RIGID_BODY", "JOINT"}]
        else:  # ALL（現在の種別）
            objs = [o for o in context.scene.objects
                    if _mmd_type(o) == mt and in_scope(o)]

        n = 0
        for o in objs:
            try:
                o.hide_set(hide)
                n += 1
            except Exception:
                pass
        self.report({"INFO"}, "%d 件を%s" % (n, "非表示" if hide else "表示"))
        return {"FINISHED"}


class MMDPBE_OT_con_get(Operator):
    bl_idname = "mmd_pbe.con_get"
    bl_label = "取得"
    bl_description = "チェックした剛体＋3Dビューで選択中の剛体を接続リストに取り込む（既存はクリア）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        sel = set(context.selected_objects)
        active_obj = None
        if 0 <= s.active_index < len(s.items):
            active_obj = s.items[s.active_index].obj
        s.con_items.clear()
        seen = set()
        n = 0
        # まずリスト順（チェック / ビュー選択 / アクティブ行）
        for it in s.items:
            o = it.obj
            if o is None or _mmd_type(o) != mt:
                continue
            if (it.select or o in sel or o == active_obj) and o not in seen:
                ci = s.con_items.add(); ci.obj = o
                seen.add(o); n += 1
        # リストに無いビュー選択も末尾へ
        for o in context.selected_objects:
            if _mmd_type(o) == mt and o not in seen:
                ci = s.con_items.add(); ci.obj = o
                seen.add(o); n += 1
        s.con_active_index = max(0, len(s.con_items) - 1)
        if n == 0:
            kind = "剛体" if mt == "RIGID_BODY" else "Joint"
            self.report({"WARNING"},
                        "%s を取得できませんでした。リストのチェックボックス☑で選ぶか、"
                        "%sタブに切り替えてください（非表示の%sはビューで選択できません）"
                        % (kind, kind, kind))
            return {"CANCELLED"}
        self.report({"INFO"}, "%d 件を順序リストに取得" % n)
        return {"FINISHED"}


class MMDPBE_OT_con_add(Operator):
    bl_idname = "mmd_pbe.con_add"
    bl_label = "追加"
    bl_description = "アクティブ剛体＋3Dビューで選択中の剛体を接続リスト末尾に追加（重複は無視）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        mt = "RIGID_BODY" if s.list_mode == "RIGID" else "JOINT"
        present = {ci.obj for ci in s.con_items}
        cand = []
        # リストのチェック / アクティブ行
        if 0 <= s.active_index < len(s.items):
            ao = s.items[s.active_index].obj
            if ao is not None:
                cand.append(ao)
        for it in s.items:
            if it.select and it.obj is not None:
                cand.append(it.obj)
        a = _active_obj(context)
        if a is not None and _mmd_type(a) == mt:
            cand.append(a)
        for o in context.selected_objects:
            if _mmd_type(o) == mt:
                cand.append(o)
        n = 0
        for o in cand:
            if o is not None and _mmd_type(o) == mt and o not in present:
                ci = s.con_items.add(); ci.obj = o
                present.add(o); n += 1
        if n == 0:
            self.report({"WARNING"}, "追加できる項目がありません（リストのチェック☑/アクティブ行/ビュー選択を確認）")
            return {"CANCELLED"}
        s.con_active_index = len(s.con_items) - 1
        self.report({"INFO"}, "%d 件を追加" % n)
        return {"FINISHED"}


class MMDPBE_OT_con_remove(Operator):
    bl_idname = "mmd_pbe.con_remove"
    bl_label = "削除"
    bl_description = "接続リストからアクティブ項目を削除"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        if 0 <= s.con_active_index < len(s.con_items):
            s.con_items.remove(s.con_active_index)
            s.con_active_index = min(s.con_active_index, len(s.con_items) - 1)
        return {"FINISHED"}


class MMDPBE_OT_con_clear(Operator):
    bl_idname = "mmd_pbe.con_clear"
    bl_label = "クリア"
    bl_description = "接続リストを空にする"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        context.scene.mmd_pbe.con_items.clear()
        context.scene.mmd_pbe.con_active_index = 0
        return {"FINISHED"}


class MMDPBE_OT_con_move(Operator):
    bl_idname = "mmd_pbe.con_move"
    bl_label = "並べ替え"
    bl_description = "接続リストのアクティブ項目を上下に移動"
    bl_options = {"REGISTER", "UNDO"}
    direction: EnumProperty(items=[("UP", "上", ""), ("DOWN", "下", "")], options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        i = s.con_active_index
        n = len(s.con_items)
        if n < 2:
            return {"CANCELLED"}
        j = i - 1 if self.direction == "UP" else i + 1
        if 0 <= j < n:
            s.con_items.move(i, j)
            s.con_active_index = j
        return {"FINISHED"}


class MMDPBE_OT_overlap_refresh(Operator):
    bl_idname = "mmd_pbe.overlap_refresh"
    bl_label = "重なりを今すぐ再計算"
    bl_description = "表示中の剛体の重なりを一度だけ判定して赤表示を更新する"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            for area in context.screen.areas:
                if area.type == "VIEW_3D":
                    for sp in area.spaces:
                        if sp.type == "VIEW_3D":
                            sp.shading.color_type = "OBJECT"
        except Exception:
            pass
        n = _apply_overlap_colors(context)
        _tag_redraw_view3d()
        self.report({"INFO"}, "重なっている剛体: %d 件" % n)
        return {"FINISHED"}


class MMDPBE_OT_overlap_reset(Operator):
    bl_idname = "mmd_pbe.overlap_reset"
    bl_label = "赤表示をリセット"
    bl_description = "重なり検出をオフにし、すべての剛体の赤色を解除する"
    bl_options = {"REGISTER"}

    def execute(self, context):
        context.scene.mmd_pbe.overlap_check = False
        _overlap_clear()
        _tag_redraw_view3d()
        self.report({"INFO"}, "赤表示をリセットしました")
        return {"FINISHED"}


class MMDPBE_OT_list_invalid_joints(Operator):
    bl_idname = "mmd_pbe.list_invalid_joints"
    bl_label = "不正ジョイントを抽出"
    bl_description = "剛体A/B未設定・同一・物理未構築などの不正なジョイントをチェック状態にして一覧化"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.mmd_pbe
        if s.list_mode != "JOINT":
            s.list_mode = "JOINT"  # ジョイントモードへ（リストは update で再構築）
        s.inv_items.clear()
        invalid_objs = set()
        for o in context.scene.objects:
            if _mmd_type(o) != "JOINT":
                continue
            rbc = o.rigid_body_constraint
            reasons = []
            if rbc is None:
                reasons.append("物理未構築")
            else:
                a, b = rbc.object1, rbc.object2
                if a is None:
                    reasons.append("剛体A未設定")
                if b is None:
                    reasons.append("剛体B未設定")
                if a is not None and a is b:
                    reasons.append("剛体A=B")
                if a is not None and _mmd_type(a) != "RIGID_BODY":
                    reasons.append("Aが剛体でない")
                if b is not None and _mmd_type(b) != "RIGID_BODY":
                    reasons.append("Bが剛体でない")
            if reasons:
                invalid_objs.add(o)
                ii = s.inv_items.add()
                ii.obj = o
                ii.reason = " / ".join(reasons)
        # リストへチェック反映
        for it in s.items:
            it.select = (it.obj in invalid_objs)
        if len(s.inv_items):
            s.inv_active_index = 0
            self.report({"WARNING"}, "不正ジョイント %d 件（下の一覧から項目を選ぶと選択できます）" % len(s.inv_items))
        else:
            self.report({"INFO"}, "不正なジョイントは見つかりませんでした")
        return {"FINISHED"}


classes = (
    MMDPBE_OT_refresh,
    MMDPBE_OT_open_window,
    MMDPBE_OT_list_click,
    MMDPBE_OT_select,
    MMDPBE_OT_filter_select,
    MMDPBE_OT_select_group,
    MMDPBE_OT_sync_from_view,
    MMDPBE_OT_select_in_view,
    MMDPBE_OT_select_related_joints,
    MMDPBE_OT_visibility,
    MMDPBE_OT_con_get,
    MMDPBE_OT_con_add,
    MMDPBE_OT_con_remove,
    MMDPBE_OT_con_clear,
    MMDPBE_OT_con_move,
    MMDPBE_OT_overlap_refresh,
    MMDPBE_OT_overlap_reset,
    MMDPBE_OT_list_invalid_joints,
)
