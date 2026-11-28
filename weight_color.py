# SPDX-License-Identifier: GPL-3.0-or-later
# ウェイトの色表示（4.267.0、4.268.0 で選んだ頂点の表示と、塗りながらの更新）
#
# ユーザー指示 2026-11-27「ケージの時のウェイトのシミュレーションと同じように、ウェイトが乗ってる頂点を色でぬる表示方法を追加してください」
#   「選択した頂点がわかるようにしてください」「塗ってる最中もリアルタイムで色が変わるようにすると重いでしょうか」
#
# ケージのウェイトの予定（ops_autobone の _ab_wp_compute）と同じ塗り方で、いまのウェイトを描く。
#   ・ボーンごとに色を決める。親子でつながる列は色相を少しずつ進め（赤 → 黄 → 緑 → 青 → 紫）、別の列は別の色から始める
#   ・頂点は、乗っているボーン（多い順に 4 本まで）の色を、ウェイトの割合で混ぜた色。混ぜても暗くならないよう明るさをそろえる
#   ・ボーンのウェイトが無い頂点は暗い灰色
#   ・編集モードの選択と、ウェイトペイントの頂点選択（マスク）は、白い点で描く
# 重くしないために
#   ・変わったメッシュだけ計算し直す（ウェイトペイントで塗っているのは 1 つのメッシュだけ）。
#     モデル D のいちばん大きいメッシュ（5,892 頂点）で 1 回 10 ミリ秒ほど
#   ・計算し直す間隔は、前の計算にかかった時間の 2 倍（0.03〜0.3 秒）。大きい 1 枚のメッシュ（モデル B 7 万頂点）でも、塗る手を止めない
#   ・1 回の計算が 0.08 秒より重いときは、塗る手が止まってから（0.2 秒）計算する。止まらずに塗れることを優先する
#   ・アーマチュアが動いたとき（ポーズ・フレーム）は、全部のメッシュの位置が変わるので全部を計算し直す
import colorsys
import time
import bpy

_WC = {"handle": None, "data": None, "dirty": set(), "all": False, "last": 0.0, "cost": 0.02, "timer": False,
       "sel": {}, "changed": 0.0}
_LIVE_MAX = 0.08            # 1 回の計算がこれより重いメッシュは、塗る手が止まってから計算する（モデル B 7 万頂点で 0.26 秒）
_COL_NONE = (0.24, 0.24, 0.27)
_STEP_DEPTH = 0.13          # 列の中で、親から子へ進む色相
_STEP_CHAIN = 0.37          # 列が変わるたびに進む色相（隣の列と離れた色になる）
_COL_SEL = (1.0, 1.0, 1.0, 1.0)
_COL_SEL_EDGE = (0.0, 0.0, 0.0, 1.0)


def _real_bones(arm):
    return [b for b in arm.data.bones
            if not b.name.startswith(("_dummy_", "_shadow_")) and not getattr(b, "is_mmd_shadow_bone", False)]


def _wc_bone_hues(arm):
    """ボーン名 → RGB。親子でつながる列は色相を少しずつ進め、枝分かれしたら新しい列にする。"""
    bones = _real_bones(arm)
    keep = {b.name for b in bones}
    out = {}
    n_chain = 0

    def walk(b, ci, depth):
        nonlocal n_chain
        out[b.name] = colorsys.hsv_to_rgb((ci * _STEP_CHAIN + depth * _STEP_DEPTH) % 1.0, 0.85, 1.0)
        kids = [c for c in b.children if c.name in keep]
        for i, c in enumerate(kids):
            if i == 0:
                walk(c, ci, depth + 1)          # 最初の子は同じ列の続き
            else:
                n_chain += 1
                walk(c, n_chain, 0)

    for b in bones:
        if (b.parent is None or b.parent.name not in keep) and b.name not in out:
            walk(b, n_chain, 0)
            n_chain += 1
    return out


def _model_meshes(context):
    """塗る対象: アクティブ（なければ PMXE で選んでいる）モデルのメッシュ。設定で選んでいるメッシュだけにもできる。"""
    from .utils import _pmxe_model_root, _model_armature
    s = context.scene.mmd_pbe
    root = _pmxe_model_root(context)
    arm = _model_armature(root) if root is not None else None
    if arm is None:
        ao = context.active_object
        if ao is not None and ao.type == "ARMATURE":
            arm = ao
        elif ao is not None and ao.type == "MESH":
            arm = next((m.object for m in ao.modifiers if m.type == "ARMATURE" and m.object), None)
    if arm is None:
        return None, []
    meshes = [o for o in context.scene.objects if o.type == "MESH"
              and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if getattr(s, "wc_scope", "MODEL") == "SELECTED":
        meshes = [o for o in meshes if o.select_get() or o.mode in ("EDIT", "WEIGHT_PAINT")]
    return arm, meshes


def _wc_mesh(context, obj, hue, dg):
    """メッシュ 1 つ分の描画データ（chunk）と、頂点ごとの色。描けなければ (None, None)。"""
    import numpy as np
    me = obj.data
    nv = len(me.vertices)
    if nv == 0:
        return None, None
    gcol = {}
    for vg in obj.vertex_groups:
        h = hue.get(vg.name)
        if h is not None:
            gcol[vg.index] = h
    col = np.zeros((nv, 4), dtype=np.float32)
    col[:, :3] = _COL_NONE
    col[:, 3] = 1.0
    for v in me.vertices:
        gs = [(g.weight, g.group) for g in v.groups if g.group in gcol and g.weight > 0.0]
        if not gs:
            continue
        gs.sort(reverse=True)
        gs = gs[:4]                     # PMX と同じく、多い順に 4 本まで
        tot = sum(w for w, _g in gs)
        r = g_ = b = 0.0
        for w, gi in gs:
            c = gcol[gi]
            f = w / tot
            r += c[0] * f
            g_ += c[1] * f
            b += c[2] * f
        mx = max(r, g_, b)
        if mx > 1e-6:
            col[v.index, :3] = (r / mx, g_ / mx, b / mx)
    # 位置は、いま見えている形（ポーズやモディファイアーの後）。頂点の数が違えば、元の形
    pos = np.empty(nv * 3)
    me.vertices.foreach_get("co", pos)
    try:
        em = obj.evaluated_get(dg).data if dg is not None else None
        if em is not None and len(em.vertices) == nv:
            em.vertices.foreach_get("co", pos)
    except Exception:
        pass
    pos = pos.reshape(-1, 3)
    Wm = np.array([list(r) for r in obj.matrix_world])
    wpos = (pos @ Wm[:3, :3].T + Wm[:3, 3]).astype(np.float32)
    me.calc_loop_triangles()
    lt = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("vertices", lt)
    if len(lt) == 0:
        return None, col
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    show_wire = getattr(context.scene.mmd_pbe, "wc_wire", True)
    chunk = dict(obj=obj.name, nv=nv, vpos=wpos, pos=np.ascontiguousarray(wpos[lt]), col=np.ascontiguousarray(col[lt]),
                 epos=np.ascontiguousarray(wpos[ed]) if show_wire else np.zeros((0, 3), dtype=np.float32),
                 tris=len(lt) // 3)
    return chunk, col


def _wc_compute(context):
    """いまのウェイトを色にした描画用データ。dict(chunks, vcol, tris) か None。
    chunks は ops_autobone._ab_draw_weights と同じ形（obj, pos, col, epos）。vcol はメッシュ名 → 頂点ごとの色。"""
    arm, meshes = _model_meshes(context)
    if arm is None or not meshes:
        return None
    hue = _wc_bone_hues(arm)
    try:
        dg = context.evaluated_depsgraph_get()
    except Exception:
        dg = None
    chunks, vcol = [], {}
    for obj in meshes:
        ch, col = _wc_mesh(context, obj, hue, dg)
        if col is not None:
            vcol[obj.name] = col
        if ch is not None:
            chunks.append(ch)
    if not chunks:
        return None
    return dict(chunks=chunks, vcol=vcol, hue=hue, arm=arm.name, tris=sum(c["tris"] for c in chunks))


def _wc_refresh(context, names=None):
    """計算し直す。names を渡せば、そのメッシュだけ（ほかのメッシュの描画データはそのまま使う）。"""
    t = time.perf_counter()
    data = _WC.get("data")
    if names is None or data is None:
        _WC["data"] = _wc_compute(context)
    else:
        arm = bpy.data.objects.get(data.get("arm", ""))
        try:
            dg = context.evaluated_depsgraph_get()
        except Exception:
            dg = None
        hue = data.get("hue") or (_wc_bone_hues(arm) if arm is not None else {})
        chunks = data["chunks"]
        for i, c in enumerate(list(chunks)):
            if c["obj"] not in names:
                continue
            obj = bpy.data.objects.get(c["obj"])
            if obj is None:
                continue
            ch, col = _wc_mesh(context, obj, hue, dg)
            if col is not None:
                data["vcol"][obj.name] = col
            if ch is not None:
                chunks[i] = ch
        data["tris"] = sum(c["tris"] for c in chunks)
    _WC["cost"] = time.perf_counter() - t
    _WC["last"] = time.time()


def _wc_interval():
    """計算し直す間隔: 前の計算にかかった時間の 2 倍（0.03〜0.3 秒）。塗っている手を止めない。"""
    return min(0.3, max(0.03, 2.0 * float(_WC.get("cost", 0.02))))


def _wc_selected(obj, nv):
    """選んでいる頂点の番号（numpy）。編集モードの選択と、ウェイトペイントの頂点選択・面選択のマスク。
    ほかのモードでは None（選択は描かない）。"""
    import numpy as np
    me = obj.data
    if obj.mode == "EDIT":
        import bmesh
        try:
            bm = bmesh.from_edit_mesh(me)
        except Exception:
            return None
        if len(bm.verts) != nv:
            return None
        return np.array([v.index for v in bm.verts if v.select and not v.hide], dtype=np.int32)
    if obj.mode == "WEIGHT_PAINT" and (me.use_paint_mask_vertex or me.use_paint_mask):
        if len(me.vertices) != nv:
            return None
        if me.use_paint_mask:
            sel = np.zeros(len(me.polygons), dtype=bool)
            me.polygons.foreach_get("select", sel)
            out = set()
            for p in np.nonzero(sel)[0]:
                out.update(me.polygons[int(p)].vertices)
            return np.array(sorted(out), dtype=np.int32)
        sel = np.zeros(nv, dtype=bool)
        me.vertices.foreach_get("select", sel)
        return np.nonzero(sel)[0].astype(np.int32)
    return None


def _redraw():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except Exception:
        pass


def _timer():
    if _WC["handle"] is None or not (_WC["dirty"] or _WC["all"]):
        _WC["timer"] = False
        return None
    wait = _wc_interval() - (time.time() - _WC["last"])
    if wait > 0.0:
        return wait
    if _WC["cost"] > _LIVE_MAX and time.time() - _WC["changed"] < 0.2:
        return 0.1                          # 重いメッシュ: 塗っている間は前の色のまま
    names = None if _WC["all"] else set(_WC["dirty"])
    _WC["dirty"] = set()
    _WC["all"] = False
    try:
        _wc_refresh(bpy.context, names)
    except Exception as e:
        print("[mmd_pbe] ウェイトの色を計算できませんでした:", e)
        _WC["data"] = None
    _redraw()
    if _WC["dirty"] or _WC["all"]:
        return _wc_interval()
    _WC["timer"] = False
    return None


def _mark_dirty(names=None):
    """計算し直す印。names はメッシュのオブジェクト名の集合。None なら全部。"""
    _WC["changed"] = time.time()
    if names is None:
        _WC["all"] = True
    else:
        _WC["dirty"].update(names)
    if not _WC["timer"]:
        _WC["timer"] = True
        try:
            bpy.app.timers.register(_timer, first_interval=0.01)
        except Exception:
            _WC["timer"] = False


def _draw_selected(gpu, batch_for_shader, data, space):
    """選んでいる頂点を、白い点（黒い縁つき）で描く。面とちらつかないよう、色の面より少し手前。"""
    import numpy as np
    proj = gpu.matrix.get_projection_matrix()
    p = proj.copy()
    for j in range(4):
        p[2][j] -= 6e-4 * p[3][j]
    # 点の大きさを効かせるには、点用のシェーダー（POINT_UNIFORM_COLOR）を使う。UNIFORM_COLOR では点が出なかった
    try:
        sh = gpu.shader.from_builtin("POINT_UNIFORM_COLOR")
    except Exception:
        sh = gpu.shader.from_builtin("UNIFORM_COLOR")
    with gpu.matrix.push_pop_projection():
        gpu.matrix.load_projection_matrix(p)
        gpu.state.depth_test_set("LESS_EQUAL")
        for c in data.get("chunks", []):
            obj = bpy.data.objects.get(c["obj"])
            if obj is None or obj.mode not in ("EDIT", "WEIGHT_PAINT"):
                continue
            try:
                if not obj.visible_get(viewport=space):
                    continue
            except Exception:
                continue
            idx = _wc_selected(obj, c["nv"])
            if idx is None or len(idx) == 0:
                continue
            key = (c["obj"], id(c), hash(idx.tobytes()))
            cache = _WC["sel"].get(c["obj"])
            if cache is None or cache[0] != key:
                pts = np.ascontiguousarray(c["vpos"][idx])
                try:
                    b = batch_for_shader(sh, "POINTS", {"pos": pts})
                except Exception:
                    b = batch_for_shader(sh, "POINTS", {"pos": pts.tolist()})
                cache = (key, b)
                _WC["sel"][c["obj"]] = cache
            sh.bind()
            gpu.state.point_size_set(7.0)
            sh.uniform_float("color", _COL_SEL_EDGE)
            cache[1].draw(sh)
            gpu.state.point_size_set(4.0)
            sh.uniform_float("color", _COL_SEL)
            cache[1].draw(sh)
        gpu.state.point_size_set(1.0)


def _draw_colors(gpu, batch_for_shader, data, space):
    """色の面を描く。2 回に分けて、いちばん手前の面だけに色が出るようにする。
    1 回目は奥行きだけを書き、2 回目に同じ奥行きの所だけ色を塗る。
    1 回で描くと、少し手前へずらした分だけ、すぐ下にある別のメッシュ（体・服の裏など）の色が突き抜けた
    （ユーザー指摘 2026-11-27「違うメッシュがはみだします」）"""
    proj = gpu.matrix.get_projection_matrix()

    def nearer(e):
        p = proj.copy()
        for j in range(4):
            p[2][j] -= e * p[3][j]
        return p

    shown = []
    for d in data.get("chunks", []):
        try:
            o = bpy.data.objects.get(d["obj"])
            if o is None or not o.visible_get(viewport=space):
                continue
        except Exception:
            continue
        shown.append(d)
    if not shown:
        return
    sh = gpu.shader.from_builtin("SMOOTH_COLOR")
    for d in shown:
        if d.get("batch") is None:
            try:
                d["batch"] = batch_for_shader(sh, "TRIS", {"pos": d["pos"], "color": d["col"]})
            except Exception:
                d["batch"] = batch_for_shader(sh, "TRIS", {"pos": d["pos"].tolist(), "color": d["col"].tolist()})
    gpu.state.face_culling_set("NONE")
    with gpu.matrix.push_pop_projection():
        gpu.matrix.load_projection_matrix(nearer(2e-4))
        # 1 回目: 奥行きだけ
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.state.depth_mask_set(True)
        gpu.state.color_mask_set(False, False, False, False)
        sh.bind()
        for d in shown:
            d["batch"].draw(sh)
        # 2 回目: いちばん手前の面にだけ色
        gpu.state.color_mask_set(True, True, True, True)
        gpu.state.depth_mask_set(False)
        sh.bind()
        for d in shown:
            d["batch"].draw(sh)
        # 辺（面より少しだけ手前）
        gpu.matrix.load_projection_matrix(nearer(2.6e-4))
        ush = gpu.shader.from_builtin("UNIFORM_COLOR")
        for d in shown:
            if not len(d["epos"]):
                continue
            if d.get("ebatch") is None:
                try:
                    d["ebatch"] = batch_for_shader(ush, "LINES", {"pos": d["epos"]})
                except Exception:
                    d["ebatch"] = batch_for_shader(ush, "LINES", {"pos": d["epos"].tolist()})
            ush.bind()
            ush.uniform_float("color", (0.08, 0.08, 0.12, 0.55))
            d["ebatch"].draw(ush)
    gpu.state.depth_mask_set(True)


def _draw():
    _WC["draws"] = _WC.get("draws", 0) + 1     # 描いた回数（確かめる用）
    data = _WC.get("data")
    if data is None:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    space = bpy.context.space_data
    try:
        _draw_colors(gpu, batch_for_shader, data, space)
    except Exception as e:
        _WC["err"] = repr(e)
        gpu.state.color_mask_set(True, True, True, True)
        gpu.state.depth_mask_set(True)
    try:
        _draw_selected(gpu, batch_for_shader, data, space)
        _WC["err"] = None
    except Exception as e:
        _WC["err"] = repr(e)            # 描けなかった理由（確かめる用）


def _on_depsgraph(scene, depsgraph):
    if _WC["handle"] is None:
        return
    data = _WC.get("data")
    names = {c["obj"] for c in data["chunks"]} if data else set()
    by_mesh = {}
    for n in names:
        o = bpy.data.objects.get(n)
        if o is not None:
            by_mesh.setdefault(o.data.name, set()).add(n)
    hit = set()
    for u in depsgraph.updates:
        idt = getattr(u.id, "id_type", "")
        if idt == "ARMATURE" or (idt == "OBJECT" and getattr(u.id, "type", "") == "ARMATURE"):
            if u.is_updated_transform or u.is_updated_geometry or idt == "ARMATURE":
                _mark_dirty(None)               # ポーズが動いた: 全部の位置が変わる
                return
        elif idt == "MESH":
            hit |= by_mesh.get(u.id.name, set())
        elif idt == "OBJECT" and getattr(u.id, "type", "") == "MESH":
            if u.id.name in names:
                hit.add(u.id.name)
            elif data is None:
                _mark_dirty(None)
                return
    if hit:
        _mark_dirty(hit)


def _on_frame(scene, *_a):
    if _WC["handle"] is not None:
        _mark_dirty(None)


def set_shown(on):
    """表示のオン・オフ。オンで描く関数とハンドラを付け、すぐ計算する。"""
    if on and _WC["handle"] is None:
        _WC["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")
        if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
            bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
        if _on_frame not in bpy.app.handlers.frame_change_post:
            bpy.app.handlers.frame_change_post.append(_on_frame)
        try:
            _wc_refresh(bpy.context, None)
        except Exception:
            _WC["data"] = None
    elif not on and _WC["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_WC["handle"], "WINDOW")
        except Exception:
            pass
        _WC["handle"] = None
        _WC["data"] = None
        _WC["sel"] = {}
        for lst, fn in ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                        (bpy.app.handlers.frame_change_post, _on_frame)):
            while fn in lst:
                lst.remove(fn)
    _redraw()


def _changed(self, context):
    """設定の update から呼ぶ。"""
    set_shown(bool(getattr(self, "wc_show", False)))
    if _WC["handle"] is not None:
        _mark_dirty(None)


def _keep():
    """1 秒ごとに、設定のオン・オフと、描いているかどうかをそろえる。
    読み込み直し（dev_reload）は、設定を書き戻す前にアドオンを有効にするので、登録のときだけでは取りこぼした"""
    try:
        on = bool(getattr(bpy.context.scene.mmd_pbe, "wc_show", False))
    except Exception:
        return 1.0
    if on != (_WC["handle"] is not None):
        set_shown(on)
    return 1.0


def register():
    if not bpy.app.timers.is_registered(_keep):
        bpy.app.timers.register(_keep, first_interval=0.5, persistent=True)


def unregister():
    try:
        if bpy.app.timers.is_registered(_keep):
            bpy.app.timers.unregister(_keep)
    except Exception:
        pass
    set_shown(False)


classes = ()
