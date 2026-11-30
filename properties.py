# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - properties module



import math

import bpy
from bpy.props import BoolProperty, IntProperty, FloatProperty, StringProperty, EnumProperty, CollectionProperty, PointerProperty, FloatVectorProperty, BoolVectorProperty
from bpy.types import PropertyGroup
from .utils import *
from .autophys import _AP_PHYS_GROUPS, _AP_SINGLE_STRAND
from .ops_ap_presets import (_ap_preset_items_cb, _ap_preset_get, _ap_preset_set,
                             _ap_group_get, _ap_group_set, _AP_PRESET_DEFAULT)


def _ab_grid_update(self, context, which):
    # 「列数」「段数」を変えたら、選んでいるケージをその場で作り直す（処理は ops_autobone 側）
    try:
        from . import ops_autobone
        ops_autobone._ab_grid_prop_update(self, context, which)
    except Exception:
        pass


def _rad(deg):
    return math.radians(deg)


def _vis_group_rigids():
    """グループ指定の対象: アクティブなモデルの剛体（モデルが決まらなければシーンの剛体すべて）。"""
    ctx = bpy.context
    ao = ctx.active_object
    root = _find_root(ao) if ao is not None else None
    objs = _iter_descendants(root) if root is not None else ctx.scene.objects
    return [o for o in objs if _mmd_type(o) == "RIGID_BODY"]


def _vis_group_get(self):
    """グループごとに、剛体が1つでも見えていれば True。剛体の無いグループは False。"""
    vis = [False] * 16
    try:
        for o in _vis_group_rigids():
            g = o.mmd_rigid.collision_group_number
            if 0 <= g < 16 and not vis[g]:
                try:
                    vis[g] = not o.hide_get()
                except Exception:
                    pass        # ビューレイヤーに無い剛体は数えない
    except Exception:
        pass
    return vis


def _vis_group_set(self, value):
    """押しているグループの剛体を表示し、外したグループの剛体を隠す。"""
    for o in _vis_group_rigids():
        g = o.mmd_rigid.collision_group_number
        if not 0 <= g < 16:
            continue
        try:
            hide = not value[g]
            if o.hide_get() != hide:
                o.hide_set(hide)
        except Exception:
            pass


def _parent_pick_update(self, context):
    """親ボーン欄を変えたら、その場でアクティブ＋選択中のボーンへ反映する（以前の「設定」ボタンと同じ処理）。
    欄に今の親を表示するための書き込み（選択の同期）では何もしない。
    更新の中でモードを切り替えられないので、すぐあとのタイマーで実行する。"""
    from . import utils as _u
    if _u._PARENT_PICK_QUIET[0]:
        return
    # 欄の値が、アクティブボーンの今の親と同じなら何もしない。
    # 欄は「アクティブの親」を表示しているので、値を変えずに確定されたとき
    # （欄を開いたまま一覧をクリックした等）に、選択中のボーン全部の親が
    # アクティブの親へ付け替わっていた。
    try:
        _arm, _apb = _u._pmxe_active_pb(context)
        if _apb is not None:
            _cur = _apb.parent.name if _apb.parent else ""
            if (self.pmxe_parent_pick or "").strip() == _cur:
                return
    except Exception:
        pass

    def run():
        try:
            wm = bpy.context.window_manager
            win = wm.windows[0] if wm.windows else None
            if win is not None:
                with bpy.context.temp_override(window=win):
                    bpy.ops.mmd_pbe.set_bone_parent()
                    bpy.ops.ed.undo_push(message="親ボーンを設定")
            else:
                bpy.ops.mmd_pbe.set_bone_parent()
        except Exception:
            pass
        return None
    bpy.app.timers.register(run, first_interval=0.0)


def _jr_show_update(self, context):
    from . import ops_jrange
    ops_jrange._jr_show_changed(self, context)


def _jr_pget(pax, side):
    """ジョイントの動く範囲の数値欄（PMXE の表記）の読み出し。アクティブなジョイントから読む。"""
    def get(self):
        try:
            from . import ops_jrange
            return float(ops_jrange._jr_pmx_get(bpy.context, pax, side))
        except Exception:
            return 0.0
    return get


def _jr_lget(pax, side):
    """ジョイントの動く範囲の、移動制限の数値欄（PMXE の表記）の読み出し。"""
    def get(self):
        try:
            from . import ops_jrange
            return float(ops_jrange._jr_pmx_lin_get(bpy.context, pax, side))
        except Exception:
            return 0.0
    return get


def _jr_lset(pax, side):
    """ジョイントの動く範囲の、移動制限の数値欄（PMXE の表記）の書き込み。"""
    def set(self, value):
        try:
            from . import ops_jrange
            ops_jrange._jr_pmx_lin_set(bpy.context, pax, side, float(value))
        except Exception:
            pass
    return set


def _jr_pset(pax, side):
    """ジョイントの動く範囲の数値欄（PMXE の表記）の書き込み。アクティブなジョイントへ入れる。"""
    def set(self, value):
        try:
            from . import ops_jrange
            ops_jrange._jr_pmx_set(bpy.context, pax, side, float(value))
        except Exception:
            pass
    return set


def _ap_dim_changed(self, context, prop):
    """大きさの欄を変えたとき、編集中のグループの剛体をその場で変える（autophys._ap_dims_live）。"""
    try:
        from .autophys import _ap_dims_live
        _ap_dims_live(self, context, prop)
    except Exception:
        pass


class MMDPBE_Item(PropertyGroup):
    # name は PropertyGroup 標準の文字列。絞り込み・表示・選択保持に使用。
    obj: PointerProperty(type=bpy.types.Object)
    select: BoolProperty(name="", default=False, update=lambda self, ctx: _on_item_select(self, ctx))


class MMDPBE_ConItem(PropertyGroup):
    # 接続ジョイント生成用の並べ替えリスト項目
    obj: PointerProperty(type=bpy.types.Object)


class MMDPBE_InvItem(PropertyGroup):
    # 不正ジョイント一覧の項目
    obj: PointerProperty(type=bpy.types.Object)
    reason: StringProperty(default="")


class MMDPBE_BoneItem(PropertyGroup):
    # PMXE風ボーンリストの項目
    name: StringProperty(default="")
    select: BoolProperty(default=False)


class MMDPBE_MorphItem(PropertyGroup):
    # PMXE風モーフリストの項目
    name: StringProperty(default="")
    mtype: StringProperty(default="vertex_morphs")
    select: BoolProperty(default=False)


class MMDPBE_ValItem(PropertyGroup):
    header: BoolProperty(default=False)
    label: StringProperty()
    value: StringProperty()
    ok: BoolProperty(default=True)
    detail: StringProperty()
    sel_kind: StringProperty(default="")   # "" / OBJ / MAT / VERT_LONE / FRAME
    sel_payload: StringProperty(default="")


class MMDPBE_MatItem(PropertyGroup):
    # PMXE風材質リストの項目（name=bpyマテリアル名）
    name: StringProperty(default="")
    faces: IntProperty(default=0)
    select: BoolProperty(default=False)


_RB_TYPE_ITEMS = [
    ("0", "ボーン追従 (Static)", "ボーンに完全追従（物理演算しない）"),
    ("1", "物理演算 (Dynamic)", "物理演算でボーンを動かす"),
    ("2", "物理+ボーン", "親ボーンと物理の合成"),
]


_SHAPE_ITEMS = [
    ("SPHERE", "球", ""),
    ("BOX", "箱", ""),
    ("CAPSULE", "カプセル", ""),
]


class MMDPBE_UserGrp(PropertyGroup):
    """追加プリセット1つぶんのグループ設定（6章の表の1行）。name がプリセット名。"""
    num: IntProperty(name="グループ番号", default=10, min=1, max=16,
                     description="この追加プリセットで作った剛体の衝突グループ番号")
    self_col: BoolProperty(name="自己衝突", default=False)
    body_col: BoolProperty(name="体と衝突", default=True)


def _np_items_cb(self, context):
    from . import ops_ap_presets
    return ops_ap_presets._np_items(self, context)


class MMDPBE_Settings(PropertyGroup):
    items: CollectionProperty(type=MMDPBE_Item)
    active_index: IntProperty(default=0, update=_pmxe_active_index_update)
    # --- SDEF設定 ---
    sdef_c_mode: EnumProperty(
        name="C配置", default="JOINT",
        items=[("JOINT", "関節(自動)", "回転ピボットC=関節(子ボーン頭)に配置。膨らむ正しいSDEF"),
               ("MID", "中点", "2ボーン頭の中点に配置"),
               ("MANUAL", "手動", "C位置スライダでボーン頭間を手動指定")])
    sdef_c_blend: FloatProperty(name="C位置", default=0.5, min=0.0, max=1.0,
                                description="親ボーン頭(0.0)〜子ボーン頭(1.0)間でのC位置")
    pmxe_parent_pick: StringProperty(
        name="親ボーン", default="",
        description="親ボーン。選ぶと、その場でアクティブ＋選択中のボーンすべての親になる。空欄にすると親なし",
        update=_parent_pick_update)
    sdef_count: IntProperty(default=-1)
    con_items: CollectionProperty(type=MMDPBE_ConItem)
    con_active_index: IntProperty(default=0)
    inv_items: CollectionProperty(type=MMDPBE_InvItem)
    inv_active_index: IntProperty(default=0, update=_inv_active_update)
    pmxe_bones: CollectionProperty(type=MMDPBE_BoneItem)
    pmxe_bone_index: IntProperty(default=0, update=_pmxe_bone_index_update)
    pmxe_morphs: CollectionProperty(type=MMDPBE_MorphItem)
    pmxe_morph_index: IntProperty(default=0, update=_pmxe_morph_index_update)
    pmxe_mats: CollectionProperty(type=MMDPBE_MatItem)
    val_results: CollectionProperty(type=MMDPBE_ValItem)
    val_deep: BoolProperty(name="頂点・面も検証（重い）", default=True,
        description="頂点/面レベルの検証も行う（大きいモデルでは時間がかかる）")
    val_done: BoolProperty(default=False)
    model_name: StringProperty(name="モデル名", get=_model_name_get, set=_model_name_set)
    model_name_e: StringProperty(name="モデル名(英)", get=_model_name_e_get, set=_model_name_e_set)
    model_comment: StringProperty(name="コメント", get=_model_comment_get, set=_model_comment_set)
    pmxe_mat_index: IntProperty(default=0, update=_pmxe_mat_index_update)
    pmxe_mat_name_j: StringProperty(
        name="材質名",
        description="アクティブ材質のMMD名。入力どおりに設定する（元の名前へ戻しても『.001』が付かない）",
        get=_get_pmxe_mat_name_j, set=_set_pmxe_mat_name_j)
    ct_edge_srgb: FloatVectorProperty(
        name="Blender上の色 (sRGB)", subtype="COLOR",
        default=(0.5, 0.5, 0.5), min=0.0, max=1.0)
    ct_edge_linear: FloatVectorProperty(
        name="MMD用の色 (Linear)", subtype="COLOR",
        default=(0.2, 0.2, 0.2), min=0.0, max=1.0)
    ct_use_linear_apply: BoolProperty(
        name="Linearに変換して適用", default=True,
        description="ON: sRGB→Linear変換して書き込む / OFF: そのまま書き込む")
    ct_apply_scope: EnumProperty(
        name="適用対象",
        items=[("SELECTED", "一覧の選択中", "材質一覧で選択中の材質"),
               ("ALL", "全材質", "一覧の全材質")],
        default="SELECTED")
    split_suffix_l: StringProperty(name="左(+X)接尾語", default="左")
    split_suffix_r: StringProperty(name="右(-X)接尾語", default="右")
    split_affix_pos: EnumProperty(
        name="付与位置",
        items=[("SUFFIX", "接尾", "名前の後ろに付ける（例：あ左）"),
               ("PREFIX", "接頭", "名前の前に付ける（例：左あ）")],
        default="SUFFIX")
    split_apply_mirror: BoolProperty(
        name="分割前にミラーを適用",
        default=True,
        description="対象メッシュにMirrorモディファイアがある場合、シェイプキーを保持したまま適用してから左右分割する（-X側の実ジオメトリを生成）")
    auto_bind_on_refresh: BoolProperty(
        name="一覧更新時に自動バインド",
        default=True,
        description="モーフ一覧の更新時、mmd_tools側でモーフが未バインドなら自動でバインドする（バインドするとモーフスライダーがシェイプキーを駆動する）")
    pmxe_morph_value: FloatProperty(
        name="値",
        default=0.0, soft_min=0.0, soft_max=1.0,
        description="アクティブモーフの値。mmd_tools同様にスライダーで動かす（バインド時はモーフスライダー経由で全メッシュ、未バインド時はシェイプキー値を直接駆動）",
        get=_get_pmxe_morph_value, set=_set_pmxe_morph_value)
    pmxe_morph_name: StringProperty(
        name="モーフ名",
        description="アクティブモーフの名前。変更するとモーフ名・シェイプキー名と一覧表示を同時に更新する",
        get=_get_pmxe_morph_name, set=_set_pmxe_morph_name)
    # 材質モーフ編集用
    mm_morph_name: StringProperty(name="モーフ名", default="材質モーフ")
    mm_offset_type: EnumProperty(
        name="演算形式",
        items=[("ADD", "加算", "加算オフセット"), ("MULT", "乗算", "乗算オフセット")],
        default="ADD")
    mm_diffuse: FloatVectorProperty(name="拡散色(RGBA)", size=4, default=(0.0, 0.0, 0.0, 0.0))
    mm_specular: FloatVectorProperty(name="反射色(RGB)", size=3, default=(0.0, 0.0, 0.0))
    mm_shininess: FloatProperty(name="反射強度", default=0.0)
    mm_ambient: FloatVectorProperty(name="環境色(RGB)", size=3, default=(0.0, 0.0, 0.0))
    mm_edge_color: FloatVectorProperty(name="エッジ色(RGBA)", size=4, default=(0.0, 0.0, 0.0, 0.0))
    mm_edge_weight: FloatProperty(name="エッジサイズ", default=0.0)
    bone_del_merge: BoolProperty(
        name="ボーン削除でウェイトを親へ統合", default=True,
        description="ボーンを消すとき、そのボーンのウェイトを親ボーンへ統合して正規化する"
                    "（親も一緒に消すなら、残るいちばん近い祖先へ。消したボーンの頂点グループは削除する）。"
                    "この一覧の削除ボタンと、Blender の通常の削除（アーマチュアの編集モードの X キーやメニュー、溶解）の両方に効く。"
                    "通常の削除は、編集モードを抜けたときに処理する。"
                    "オフにすると、頂点グループを残したままボーンだけが消える")
    bone_del_physics: BoolProperty(
        name="ボーン削除で剛体とジョイントも消す", default=True,
        description="ボーンを消すとき、そのボーンに付いた剛体と、その剛体につながるジョイントも消す"
                    "（重力バランサーのおもりも一緒に）。剛体は完全に消すので、ジョイントの接続欄に名前だけが残ることはない。"
                    "この一覧の削除ボタンと、Blender の通常の削除（X キー・溶解）の両方に効く。"
                    "通常の削除は、編集モードを抜けたときに処理する。"
                    "消した剛体の下にぶら下がっていた剛体は、つなぎ先が無くなる")
    pmxe_add_morph_type: EnumProperty(
        name="追加するモーフ種別",
        items=[("vertex_morphs", "頂点", "頂点モーフを追加"),
               ("bone_morphs", "ボーン", "ボーンモーフを追加"),
               ("material_morphs", "材質", "材質モーフを追加"),
               ("uv_morphs", "UV", "UVモーフを追加"),
               ("group_morphs", "グループ", "グループモーフを追加")],
        default="vertex_morphs")
    pmxe_mode: EnumProperty(
        name="PMXE対象",
        items=[("MATERIAL", "材質", "材質を編集"),
               ("BONE", "ボーン", "ボーンを編集"),
               ("RIGID", "剛体", "剛体を編集"),
               ("JOINT", "Joint", "ジョイントを編集"),
               ("MORPH", "モーフ", "モーフを編集"),
               ("AUTOPHYS", "自動物理", "剛体・ジョイントを自動で一括設定する"),
               ("VALIDATE", "検証", "モデルデータを検証")],
        default="BONE", update=_pmxe_mode_update)
    live_sync: BoolProperty(
        name="ライブ同期",
        description="リストのチェックと3Dビューの選択をリアルタイムで双方向同期する",
        default=False,
        update=_live_sync_update,
    )
    live_multi_edit: BoolProperty(
        name="値変更を選択中へ即反映",
        description="ボーン・剛体・ジョイントで複数選択中、アクティブ項目の数値・変形階層・"
                    "各設定を変更すると、ボタンやAltなしで選択中の他項目へ自動で反映する",
        default=True,
    )
    overlap_check: BoolProperty(
        name="重なり検出（赤表示）",
        description="表示中の剛体同士の重なりをリアルタイムに検出し、重なっている剛体を赤く表示する",
        default=False,
        update=_overlap_update,
    )
    overlap_checked_only: BoolProperty(
        name="チェックのみ判定",
        description="チェックした剛体だけを重なり判定の対象にする（高速）",
        default=False,
    )
    overlap_collide_only: BoolProperty(
        name="衝突する組のみ",
        description="非衝突グループの設定上ぶつかる組み合わせだけを重なりとして赤表示する",
        default=True,
    )
    overlap_interval: FloatProperty(
        name="更新間隔(秒)", default=0.3, min=0.1, max=2.0,
    )
    grad_param: EnumProperty(name="対象パラメータ", items=_grad_items)
    grad_lower: FloatProperty(name="下限(末尾)", default=0.0, update=_grad_update)
    grad_upper: FloatProperty(name="上限(先頭)", default=1.0, update=_grad_update)
    grad_live: BoolProperty(
        name="数値変更で即時適用", default=False,
        description="下限/上限を変えるたびに順序リストへグラデーション適用する",
    )

    list_mode: EnumProperty(
        name="対象",
        items=[("RIGID", "剛体", "剛体を編集"), ("JOINT", "ジョイント", "ジョイントを編集")],
        default="RIGID",
        update=_mode_update,
    )
    scope: EnumProperty(
        name="範囲",
        items=[
            ("ACTIVE_MODEL", "アクティブモデル", "選択中オブジェクトが属するMMDモデルのみ"),
            ("SCENE", "シーン全体", "シーン内の全MMD剛体/ジョイント"),
        ],
        default="ACTIVE_MODEL",
        update=_mode_update,
    )

    name_filter: StringProperty(name="名前", description="この文字列を含む項目を一括チェック/解除")
    pick_group: IntProperty(name="Group", min=1, max=16, default=1)
    vis_mask: BoolVectorProperty(
        name="表示グループ", size=16, subtype="LAYER",
        description="表示/非表示の対象にする衝突グループ（複数選択可・非衝突マスクと同じ形式）",
    )
    # グループ指定のボタン。押している=そのグループの剛体を表示、外す=非表示。
    # 値は持たず、実際の表示状態を読み書きする（全表示などで表示が変わってもボタンがずれない）
    vis_group: BoolVectorProperty(
        name="表示するグループ", size=16, subtype="LAYER",
        description="押すとその衝突グループの剛体を表示し、外すと非表示にする（アクティブなモデルの剛体が対象）",
        get=lambda self: _vis_group_get(self),
        set=lambda self, value: _vis_group_set(self, value),
    )
    bone_anchor: EnumProperty(
        name="基準",
        items=[("HEAD", "ボーン始点", "ボーンのヘッド位置"),
               ("CENTER", "ボーン中央", "ヘッドとテールの中点"),
               ("TAIL", "ボーン終点", "ボーンのテール位置")],
        default="HEAD",
    )
    rot_to_bone_mode: EnumProperty(
        name="回転の合わせ方",
        items=[("MATCH", "ボーン姿勢に一致", "剛体の各軸をボーンの各軸に合わせる"),
               ("AIM_Z", "長軸(Z)をボーンへ", "剛体のローカルZ（カプセルの長さ方向）をボーンの向きに沿わせる")],
        default="MATCH",
    )
    sym_scope: EnumProperty(
        name="対称化範囲",
        items=[("ALL", "位置+設定", "位置・回転と設定の両方を反対側へ反映"),
               ("TRANSFORM", "位置・回転のみ", "位置・回転だけを反対側へ反映"),
               ("SETTINGS", "設定のみ", "サイズ/制限/グループ等の設定だけを反対側へ反映")],
        default="ALL",
    )
    sym_direction: EnumProperty(
        name="方向",
        items=[("L2R", "左→右", "左側を基準に右側へ反映/生成"),
               ("R2L", "右→左", "右側を基準に左側へ反映/生成")],
        default="L2R",
    )
    sym_match: EnumProperty(
        name="対応付け",
        items=[("NAME", "名前", "左↔右 / .L↔.R で反対側を探す（標準）"),
               ("POSITION", "位置", "名前に左右が無くても、X反転位置に最も近い相手を反対側とみなす")],
        default="NAME",
    )
    sym_pos_tol: FloatProperty(
        name="位置許容", default=0.15, min=0.001, max=5.0,
        description="位置対応付けで反対側とみなす距離の許容値")
    tip_create_hidden: BoolProperty(
        name="先ボーンを非表示にする",
        default=True,
        description="作成する先ボーンを非表示ボーン（PMX表示OFF）にする")
    bone_sym_pos: BoolProperty(
        name="位置", default=True,
        description="head/tail を左右対称（X反転）にする")
    bone_sym_roll: BoolProperty(
        name="ロール", default=False,
        description="ロールをクリアミラー(-roll)で対称化（向きによっては既存対称を崩すので注意）")
    bone_sym_mmd: BoolProperty(
        name="MMD設定", default=True,
        description="固定軸/ローカル軸/付与親/各フラグなど mmd_bone 設定を左右対称にする")
    bone_sym_ik: BoolProperty(
        name="IK", default=True,
        description="IK制約（ターゲットを左右反転）とIK角度制限/ロック/剛性を左右対称にする")

    # --- IKボーン作成 ---
    ik_base_name: StringProperty(
        name="ベース名", default="腕",
        description="生成名の共通ベース（例: 腕 → 複製=腕+ / IK=腕IK / 先=腕IK先）。選択ボーンの左右接尾(_L/.L等)を自動付加")
    ik_dup_suffix: StringProperty(
        name="複製接尾", default="+",
        description="複製した制御ボーンの接尾（ベース名の後ろ。例: + → 腕+）")
    ik_ik_suffix: StringProperty(
        name="IK接尾", default="IK",
        description="IKハンドルボーンの接尾（ベース名の後ろに付く）")
    ik_tip_suffix: StringProperty(
        name="先接尾", default="IK先",
        description="IK先ボーンの接尾（ベース名の後ろに付く）")
    ik_chain: IntProperty(
        name="リンク数", default=1, min=1, max=64,
        description="IKのチェーン数（選択ボーンから親へ何段使うか）")
    ik_length: FloatProperty(
        name="長さ", default=1.0, min=0.001,
        description="生成するIK系ボーンの長さ（Z上方向）")
    ik_use_tail: BoolProperty(
        name="末端=尾", default=True,
        description="ON: 選択ボーンの尾を目標位置にする / OFF: 頭を目標にする")
    ik_add_limit_override: BoolProperty(
        name="IK角度制限制約を付与(mmd_ik_limit_override)", default=True,
        description="IK角度制限が入っているリンクボーンにmmd_ik_limit_override(LIMIT_ROTATION)を付与し、"
                    "MMDのIK角度制限として書き出せるようにする（制限の無いリンクには付けない）")
    ik_show_created: BoolProperty(
        name="作ったボーンを表示", default=False,
        description="オン: 作った複製・IK・IK先を表示し、IK をつかんで動かせるようにする（足IK のような使い方）。"
                    "オフ: 複製・IK・IK先を補助のボーンとして非表示にし、IK は親に付いて動くだけにする（キャンセル用の作り）")
    ik_loop: IntProperty(
        name="ループ回数", default=20, min=1, max=1000,
        description="PMXのIKループ回数（初期値20）。Blenderの制約の繰り返し回数には、モデルのIKループ係数を掛けて入れる")
    # 単位角はラジアンで持ち、ラジアンで入力する。矢印は 1 ラジアンずつ（step=100 は 1.0）。初期値 1 = 57.29578°
    ik_unit_angle: FloatProperty(
        name="単位角(rad)", default=1.0, min=0.0, soft_max=4.0, step=100, precision=5,
        description="PMXのIK単位角をラジアンで入れる（1回の計算で回せる角度）。"
                    "矢印で1ラジアンずつ変わる。初期値1（57.29578°）")
    # 画面ではプルダウンで選ぶ。値は上の ik_unit_angle（ラジアン）にそのまま入る
    ik_unit_angle_menu: EnumProperty(
        name="単位角",
        description="PMXのIK単位角（1回の計算で回せる角度）をラジアン単位で選ぶ",
        items=[("1", "1 rad（57.29578°）", "初期値"),
               ("2", "2 rad（114.59156°）", "標準の足IK"),
               ("3", "3 rad（171.88734°）", ""),
               ("4", "4 rad（229.18312°）", "標準のつま先IK")],
        get=lambda self: min(4, max(1, int(round(self.ik_unit_angle)))) - 1,
        set=lambda self, v: setattr(self, "ik_unit_angle", float(v + 1)))

    # --- 自動ボーン＋ウェイト（試作） ---
    ab_mode: EnumProperty(
        name="形",
        # 番号（最後の数）は .blend に保存される値。並びを変えても、保存済みのファイルの選択が変わらないよう固定する
        items=[("STRAND", "房（1本ずつ）", "髪の房・リボン・しっぽなど。つながった頂点のかたまりごとに 1 列のボーンを作る", "NONE", 0),
               ("CLOTH", "布", "前掛け・垂れ布・マントなど、筒になっていない 1 枚の布。上端を根元に、布の端から端までを列に分け、"
                "板（格子の面）のケージで位置を決める", "NONE", 3),
               ("SKIRT", "スカート（輪）", "スカートやコートの裾など。上端を根元に、真上から見た角度で列に分ける", "NONE", 1),
               ("CHAIN", "チェーン",
                "腰の鎖や紐のように、両端がモデルにつながったもの。両端からボーンを伸ばし、途中の 1 点で合流させる。"
                "形はベジエカーブのケージで調整できる。合流点は、自動物理がジョイントでつなぐ", "NONE", 2)],
        default="STRAND")
    ab_parent_b: StringProperty(
        name="親ボーン（終点側）", default="",
        description="チェーンの終点側（短い列）の親。空なら、その端の頂点のいまのウェイトが一番多いボーンを使う")
    ab_chain_meet: IntProperty(
        name="終点側の本数", default=1, min=1, max=23,
        description="終点側から伸ばすボーンの本数。残りは始点側から伸ばし、この位置で合流する",
        update=lambda self, context: _tag_redraw_view3d())
    ab_chain_ctrl: IntProperty(
        name="カーブの点", default=6, min=2, max=12,
        description="チェーン・房のケージ（ベジエカーブ）を作るときの、点の数（房は 1 本あたり）。少ないほど大きく直しやすい")
    ab_chain_rigid: BoolProperty(
        name="輪ごとに固める", default=True,
        description="鎖の輪 1 個ぶん（つながった頂点のかたまり）を、同じウェイトにする。輪が曲がったり伸びたりしない。"
                    "ボーン 1 本ぶんより大きいかたまり（紐やベルトのように 1 枚でつながったメッシュ）は固めず、頂点ごとに付ける",
        update=lambda self, context: _tag_redraw_view3d())
    ab_name: StringProperty(
        name="名前", default="髪",
        description="作るボーンの名前の頭。房が 1 本なら 名前1、名前2…、複数の列なら 名前1-1、名前1-2… になる"
                    "（つなぎの文字は「番号のつなぎ」で変えられる）")
    ab_sep: EnumProperty(
        name="番号のつなぎ",
        items=[("HYPHEN", "-", "列と段の番号を「-」でつなぐ（例: スカート1-2）"),
               ("UNDER", "_", "列と段の番号を「_」でつなぐ（例: スカート1_2）"),
               ("DOT", ".", "列と段の番号を「.」でつなぐ（例: スカート1.2）。Maya へ持っていくモデルでは避ける"),
               ("CUSTOM", "その他", "好きな文字でつなぐ（右の欄に入れる）")],
        default="HYPHEN",
        description="列の番号と段の番号をつなぐ文字")
    ab_sep_custom: StringProperty(
        name="つなぎの文字", default="-", maxlen=8,
        description="「その他」を選んだときに使う、番号のつなぎ文字。空なら「-」")
    ab_sep_base: BoolProperty(
        name="名前と番号の間にも入れる", default=False,
        description="ON: 名前の後ろにもつなぎ文字を入れる（例: スカート_1_2、髪_1） / OFF: 名前のすぐ後ろに番号（例: スカート1_2、髪1）")
    ab_add_frame: BoolProperty(
        name="表示枠に入れる", default=True,
        description="作ったボーンを、MMD の表示枠に入れる。その名前の枠が無ければ作る。"
                    "もうどこかの枠に入っているボーンは動かさない")
    ab_frame: StringProperty(
        name="表示枠", default="",
        description="ボーンを入れる表示枠の名前。空なら「名前」と同じ")
    ab_add_group: BoolProperty(
        name="ボーングループに入れる", default=True,
        description="作ったボーンを、ボーングループ（ボーンコレクション）に入れる。その名前のグループが無ければ作る。"
                    "グループに色が決めてあれば、ボーンにも同じ色を付ける")
    ab_group: StringProperty(
        name="ボーングループ", default="",
        description="ボーンを入れるボーングループの名前。空なら「名前」と同じ")
    ab_parent: StringProperty(
        name="親ボーン", default="",
        description="作るボーンの親。空なら、房は根元が触れている物のボーン（下の設定）、"
                    "それ以外は選んだ頂点のいまのウェイトが一番多いボーンを使う")
    ab_preset_last: StringProperty(
        name="プリセット", default="",
        description="最後に保存・読み込みした自動ボーンのプリセットの名前（表示用）")
    ab_lr: BoolProperty(
        name="接尾詞に L/R", default=False,
        description="名前の最後に、列の根元がモデルの左なら _L、右なら _R を付ける（例: スカート1-2_L）。"
                    "列の番号は左右それぞれ正面に近い列から数えるので、左右で同じ番号が鏡の位置になる",
        update=lambda self, context: _tag_redraw_view3d())
    ab_lr_center: EnumProperty(
        name="真ん中の列",
        description="接尾詞に L/R を付けるとき、体の真ん中（正面・真後ろ）にある列の名前。列数が奇数のスカートなどで使う",
        items=[("NONE", "なし", "真ん中の列は L/R を付けず、真ん中の列だけで番号を数える", "NONE", 0),
               ("L", "L に入れる", "真ん中の列を左（_L）の列として数える", "NONE", 1),
               ("R", "R に入れる", "真ん中の列を右（_R）の列として数える", "NONE", 2)],
        default="NONE")
    ab_skirt_split: BoolProperty(
        name="左右で分ける（正面に列を置かない）", default=False,
        description="スカートの列を半列ずらして、正面と真後ろに列を置かない。列数が偶数なら、左右がちょうど鏡写しの同じ数になる。"
                    "オフなら、正面の真ん中が 1 列目")
    ab_tip: BoolProperty(
        name="先ボーンを作る", default=False,
        description="列ごとに、最後のボーンの先へ先ボーンを作る（ウェイトは入れない）")
    ab_tip_numbered: BoolProperty(
        name="連番にする", default=False,
        description="オン: 先ボーンを段の続きの名前（例: 髪1-6）で作る。自動物理で列の続きとして扱われる。"
                    "オフ: 「先」を付けた名前（例: 髪1-5先）で作る。"
                    "どちらもティップボーン（表示先タイプ=ボーン、接続先は空）にする")
    ik_skirt_prefix: StringProperty(
        name="接頭語", default="S",
        description="IK制御スカートで作る補助ボーンの名前の頭（S なら S_01-01_L など）。"
                    "スカートが2枚あるときは別の接頭語にする。同じ接頭語で作ると作り直しになる")
    ik_skirt_both_legs: BoolProperty(
        name="前後の列は両脚で押す", default=True,
        description="前と後ろの列は、反対の脚が出たときにも押されて開くようにする（横の列は自分の側の脚だけ）")
    ab_cloth_branch: BoolProperty(
        name="枝分かれを自動で分ける", default=True,
        description="布で、選んだ頂点が途中で枝分かれしていれば、分かれる前の部分（幹）と枝に分けて格子を作る。"
                    "幹の列が、そのまま真下の枝へ続く（枝の列数は、その枝の上にある幹の列の数。枝の根元は幹の列の下の関節）。"
                    "列数が奇数なら、真ん中の列は分かれ目で止め、左右の枝の一番内側の列はどちらもその列の下の関節から始める"
                    "（真ん中のボーンの子。名前は真ん中の列の番号＋_L/_R）。"
                    "枝ごとに 2 列以上要るので、足りないときは「列数」を増やす。"
                    "「段数」は幹と枝を合わせた 1 本の列の段数で、幹と枝の長さの比で分け、1 段の長さをそろえる"
                    "（0 なら自動で決めた段数の合計）。"
                    "全体の高さの 2 割より短い切れ込みは枝にしない。"
                    "「ケージを作る」でも、枝と枝の間に面の無い 1 枚のケージを作る（列数・段数の作り直しはできない）")
    ab_cloth_touch: BoolProperty(
        name="列ごとに、根元の近くのボーンを親にする", default=False,
        description="布で「親ボーン」が空のとき、列ごとに、根元の関節にいちばん近い、選んでいない頂点のウェイトから親を決める。"
                    "途中で枝分かれする布なら、先に分かれる前の部分のボーンを作っておき、枝ごとに選んで作ると、"
                    "枝の各列が真上のボーンの子になる。見つからない列は、ふつうの親（選んだ頂点のいまのウェイト）にする。"
                    "ケージを動かしたあとは、動かした根元の位置で決め直す")
    ab_parent_touch: BoolProperty(
        name="根元が触れている物のボーンを親にする", default=True,
        description="房（1本ずつ）で「親ボーン」が空のとき、房の根元にいちばん近い、ほかのメッシュの頂点のウェイトから親を決める。"
                    "スカートの裾から垂れ下がる飾りなら、裾のボーンが親になる（スカートのボーンを先に作っておく）。"
                    "選んだ頂点にウェイトがあるときは、そのボーンの子孫だけを親にする（髪がとなりの房につながらないように）。"
                    "見つからなければ、選んだ頂点のいまのウェイトから決める")
    ab_cols: IntProperty(
        name="列数", default=12, min=3, max=64,
        description="スカートを真上から見て何列に分けるか（正面の中央が 1 列目）。布は、布の端から端までを何列に分けるか。"
                    "ケージ（かそのハンドル）を選んでいる間に変えると、いまの形を保ったまま、その場でケージを作り直す",
        update=lambda self, context: _ab_grid_update(self, context, "cols"))
    ab_rows: IntProperty(
        name="段数", default=0, min=0, max=24,
        description="根元から先端までのボーンの本数。0 なら長さから自動で決める。"
                    "ケージ（かそのハンドル）を選んでいる間に変えると、いまの形を保ったまま、その場でケージを作り直す（0 のときは変えない）",
        update=lambda self, context: _ab_grid_update(self, context, "rows"))
    ab_len_pct: FloatProperty(
        name="1本の長さ(身長比%)", default=6.0, min=1.0, max=30.0,
        description="段数が自動のとき、ボーン 1 本の長さの目安（身長に対する割合）。形が「布」のときは、布用の値を使う")
    # 布だけ別の値（既定 2.6%）。モデル A の前垂れで、4%（7 段）だと手付け（11 段）より揺れ幅が小さく、
    # 2.6%（11 段）でビューアの揺れが手付けに近くなった。静止の震えは増えない
    ab_len_pct_cloth: FloatProperty(
        name="1本の長さ(身長比%)", default=2.6, min=1.0, max=30.0,
        description="形が「布」で段数が自動のとき、ボーン 1 本の長さの目安（身長に対する割合）。"
                    "短いほど段が増えて、布がしなやかに揺れる。既定の 2.6% は、身長の 4 割ほどの前垂れで 11 段になる")
    ab_root: EnumProperty(
        name="根元",
        # 番号は前の版と同じ（保存してある選択がずれないように）。並びと既定だけ「一番上」を先にした
        items=[("TOP", "一番上（上から下へ）", "高い側を根元にして、ボーンを上から下へ並べる", 1),
               ("AUTO", "親ボーンに近い端", "親ボーンに一番近い頂点の側を根元にする。"
                                         "上向きに立った房など、根元が下にあるとき用", 0),
               ("CURSOR", "3Dカーソルに近い端", "3D カーソルに一番近い頂点の側を根元にする", 2)],
        default="TOP",
        description="房のどちらの端を根元（親ボーンにつながる側）にするか")
    ab_blend: FloatProperty(
        name="根元のなじませ(段)", default=0.5, min=0.0, max=2.0,
        description="根元から何段ぶんを、元のウェイトへなじませるか。0 ならなじませない（根元から新しいボーンだけで動く）")
    # 面（スカート・布）のウェイトのぼかし方。物理の講座の曲面式の塗り方:
    #   段の中は 1 ウェイト、関節（段の境目）の近くだけ縦にぼかして 2 ウェイト、列の境目の近くだけ横にぼかして 2 ウェイト、
    #   両方の境目の角だけ 4 ウェイト。全体をぼかすと、剛体が足に当たって止まっても、布の頂点が付いてこないので貫通する。
    #   1.0 は前の版と同じ（段の真ん中だけが 1、関節と列の真ん中で半々になるまで、全体を直線でぼかす）
    ab_start_extend: BoolProperty(
        name="開始位置を太ももの上まで広げる", default=True,
        description="スカート・布で、選んだ頂点の上端が、太ももの剛体の上面（足の付け根の高さ＋太ももの半径）より低いとき、"
                    "つながっている上の頂点を自動で対象に足す。"
                    "物理の始まりが足の剛体より低いと、足を上げたりしゃがんだりしたときに、太ももが布の根元を突き抜ける。"
                    "オフにすると足さずに、低いことだけを知らせる")
    ab_snap_surface: BoolProperty(
        name="関節を布の面に乗せる", default=True,
        description="布のボーンの関節を、布の面のいちばん近い点へ寄せる（スカートの輪には使わない）。"
                    "関節は段・列の頂点の平均なので、曲がった布では体の中に入り、ボーンに沿う剛体が最初から刺さる")
    ab_weight_mode: EnumProperty(
        name="ウェイトの塗り方",
        description="スカート・布のウェイトの塗り方（物理の講座の 2 つの方式）",
        items=[("JOINT", "柔軟剤式", "ボーンの位置（根元の関節）の頂点が、そのボーンに 100%。関節と関節の間は直線で移る。"
                                 "自動物理の「柔軟剤式」（剛体位置＝ボーン位置）と組で使う"),
               ("SEGMENT", "曲面式", "ボーン 1 本の区間が、そのボーンに 100%。段と列の境目のまわりだけぼかす")],
        default="JOINT")
    ab_align_roll: BoolProperty(
        name="ロールを布の面にそろえる", default=True,
        description="スカート・布のボーンのロールを、ローカル Z が布の面の外向きになるようにそろえる。"
                    "物理の板は、ボーンのロールを厚みの向きにして置くので、そろえないと板が布から傾く")
    ab_weight_band: FloatProperty(
        name="ぼかす幅", default=0.3, min=0.05, max=1.0, step=5,
        description="スカート・布のウェイトで、段の境目（関節）と列の境目の近くだけをぼかす幅（ボーン 1 本・列の間隔に対する割合）。"
                    "それより内側は 1 つのボーンに 100% 付くので、剛体が足に当たって止まると、布もそこで止まる。"
                    "小さいほど剛体の動きにぴったり付く（折れ目は硬く見える）。1 なら全体をなめらかにぼかす（前の版と同じ）。"
                    "房（線のケージ）には効かない")
    ab_merge: BoolProperty(
        name="近い房をまとめる", default=True,
        description="ON: 近くにある別々のかたまり（アイランド）を 1 本の房として扱い、ボーンを 1 列にする / "
                    "OFF: かたまりごとに 1 列ずつ作る")
    ab_merge_pct: FloatProperty(
        name="まとめる距離(身長比%)", default=1.0, min=0.0, max=20.0,
        description="この距離より近いかたまりどうしを、同じ房としてまとめる")
    ab_cage: PointerProperty(
        type=bpy.types.Object, name="ケージ",
        description="ボーンの位置を決めるケージ（「ケージを作る」で作ったワイヤーのメッシュ）",
        poll=lambda self, o: bool(o.get("mmd_pbe_cage")) and (o.type == "MESH" or (o.type == "CURVE"
                                                                                   and o.get("kind") in ("CHAIN", "STRAND"))))
    ab_skirt_open: BoolProperty(
        name="途切れた所にはボーンを作らない", default=True,
        description="前が開いたスカートのように、途中で途切れているスカートは、布のある所だけに列を並べる"
                    "（両端の列は、高さごとの布の端に沿わせる）。途切れた所には列（ボーン）を作らず、ケージも両端をつながない。"
                    "真上から見て 15° 以上のすき間があり、そこで布がつながっていない（またぐ辺が無い）と、途切れているとみなす")
    ab_cage_mirror: EnumProperty(
        name="ケージを左右対称に作る",
        description="スカート・布のケージを、左右対称（X 反転）の形で作るか。アクセサリーなどで片側だけ形が違うときに使う",
        items=[
            ("AUTO", "自動", "左右対称に近いときだけ、ぴったり対称にそろえる（対称でない形はそのまま）"),
            ("AVG", "強制（平均）", "対称でない形でも、左右の平均の形で強制的に左右対称にする"),
            ("L", "強制（左を写す）", "左（+X）側の形を右へ写して、強制的に左右対称にする（右側にアクセサリーがあるとき）"),
            ("R", "強制（右を写す）", "右（-X）側の形を左へ写して、強制的に左右対称にする（左側にアクセサリーがあるとき）"),
        ], default="AUTO")
    ab_cage_fit: BoolProperty(
        name="ケージを面に合わせる", default=True,
        description="スカートのケージの点を、その角度・高さでの布の面（重なっていれば、いちばん外）に合わせる。"
                    "プリーツや、円から外れた形、途切れた輪の端でも、ケージが面に乗る。"
                    "角度と高さは変えず、軸からの距離だけを合わせる。"
                    "オフにすると、周りの頂点の平均と、輪の方向のならしで決める（面から少し離れることがある）")
    ab_cage_smooth: FloatProperty(
        name="ケージのなめらかさ", default=1.0, min=0.0, max=1.0,
        description="スカートのケージ（と、そこから作るボーン）のガタつきをならす強さ。"
                    "1: 列も輪もなめらかな曲線にする / 0: メッシュの凹凸をそのまま拾う")
    ab_handle_w: IntProperty(
        name="制御点の段", default=4, min=2, max=8,
        description="ハンドルの上下方向の点の数。多いほど細かく変形できる")
    ab_handle_cols: IntProperty(
        name="制御点の周り", default=8, min=3, max=24,
        description="輪のケージ（スカート）のハンドルで、1 周に置く制御点の数")
    ab_preview: BoolProperty(
        name="ボーンをプレビュー", default=True,
        description="ケージから作られる予定のボーンを、3D ビューに八面体で表示する（オレンジの点が根元）。"
                    "ケージや制御点を動かすと、その場で付いてくる",
        update=lambda self, context: _tag_redraw_view3d())
    ab_weight_preview: BoolProperty(
        name="ウェイトをプレビュー", default=True,
        description="ケージから振られる予定のウェイトを、対象のメッシュに色で表示する。"
                    "ボーンごとに色が決まり、頂点はウェイトの割合で混ざった色になる（暗い灰色は、親や元のウェイトに残る分）。"
                    "ボーンの表示も同じ色になる。ケージを動かすと、少し遅れて付いてくる",
        update=lambda self, context: _tag_redraw_view3d())
    # ツールヘッダーの「剛体」「ジョイント」（sel_only.py）。いま、どちらだけを選べるようにしているか
    sel_only: EnumProperty(
        name="この種類だけ選ぶ",
        items=[("NONE", "なし", ""), ("RIGID", "剛体", ""), ("JOINT", "ジョイント", "")],
        default="NONE")
    # ウェイトの色表示（weight_color.py）。ケージのウェイトの予定と同じ塗り方で、いまのウェイトを描く
    wc_show: BoolProperty(
        name="ウェイトの色", default=False,
        description="ウェイトが乗っている頂点を、ボーンごとの色で塗る。頂点は乗っているボーンの色をウェイトの割合で混ぜた色。"
                    "親子でつながるボーンは少しずつ色が変わり、別の列は別の色。暗い灰色はボーンのウェイトが無い頂点",
        update=lambda self, context: __import__(__package__ + ".weight_color", fromlist=["x"])._changed(self, context))
    wc_scope: EnumProperty(
        name="塗る範囲",
        items=[("MODEL", "モデル全体", "モデルのメッシュをすべて塗る"),
               ("SELECTED", "選択中のメッシュ", "選んでいるメッシュだけ塗る")],
        default="MODEL",
        update=lambda self, context: __import__(__package__ + ".weight_color", fromlist=["x"])._changed(self, context))
    wc_wire: BoolProperty(
        name="辺", default=True, description="塗った面の上に辺も描く",
        update=lambda self, context: __import__(__package__ + ".weight_color", fromlist=["x"])._changed(self, context))
    ab_cage_color: BoolProperty(
        name="ケージを黄緑で表示", default=True,
        description="ケージを黄緑の格子で、制御点を白い点で表示する",
        update=lambda self, context: _tag_redraw_view3d())
    ab_cage_wire_width: FloatProperty(
        name="ワイヤーの幅", default=2.0, min=0.5, max=10.0, step=10, precision=1, subtype="PIXEL",
        description="ケージの黄緑の線の太さ（画面のピクセル）。チェーンのカーブとハンドルの線にも効く",
        update=lambda self, context: _tag_redraw_view3d())
    ab_handle_point_size: FloatProperty(
        name="点の大きさ", default=4.6, min=1.5, max=20.0, step=10, precision=1, subtype="PIXEL",
        description="ハンドルの制御点（白い丸）の半径（画面のピクセル）。チェーンのカーブの点にも効く"
                    "（カーブのハンドルの先は、この 3 分の 2 の大きさ）",
        update=lambda self, context: _tag_redraw_view3d())
    ab_handle_uv: IntProperty(
        name="ハンドルの横", default=2, min=2, max=4,
        description="箱のハンドル（線のケージ用）の、左右・前後方向の点の数")
    ab_cage_mix: BoolProperty(
        name="近い列どうしをなじませる", default=True,
        description="線だけのケージ（房）で、列が複数あるとき、列の間の頂点を両方の列のボーンへ混ぜる。"
                    "OFF なら一番近い列だけに付ける")
    ab_keep_root: BoolProperty(
        name="根元はいまのウェイトを残す", default=True,
        description="ON: 根元のなじませに、いまのウェイトの割合を使う / OFF: 親ボーンだけを使う")

    # --- 変形階層の補正（子 ≥ 親） ---
    deform_order_whole: BoolProperty(
        name="全ボーン対象", default=False,
        description="ON: アーマチュア全体 / OFF: 選択ボーンとその子孫のみ")

    # --- ボーン順序（テキスト指定） ---
    # --- 準標準ボーン ---
    ssb_root: BoolProperty(name="全ての親", default=True,
        description="原点に 全ての親 を作り、センター（と親の無いボーン）をぶら下げる")
    ssb_arm_twist: BoolProperty(name="腕捩れボーン *", default=True,
        description="腕→ひじ の60%位置に 腕捩（軸制限）と、25/50/75%に付与0.25/0.5/0.75の 腕捩1〜3 を作る。"
                    "ひじ の親を 腕捩 にする")
    ssb_arm_twist_axis: BoolProperty(name="回転軸自動補正", default=True,
        description="捩りボーンの軸制限を 腕→ひじ（ひじ→手首）の向きに合わせる。"
                    "オフだと親ボーンのY軸（Blenderのボーン方向）をそのまま使う")
    ssb_wrist_twist: BoolProperty(name="手捩れボーン *", default=True,
        description="ひじ→手首 の60%位置に 手捩 と 手捩1〜3 を作り、手首 の親を 手捩 にする")
    ssb_upper2: BoolProperty(name="上半身2ボーン *", default=True,
        description="上半身→首 の30%位置に 上半身2 を作り、上半身の子（首・肩など）を付け替える。"
                    "ウェイトは高さで 上半身／上半身2 に分ける")
    ssb_groove: BoolProperty(name="グルーブボーン", default=True,
        description="センターの少し上に グルーブ を作り、センターの子（足ＩＫ以外）をぶら下げる")
    ssb_waist: BoolProperty(name="腰ボーン", default=True,
        description="下半身と足の付け根の間に 腰 を作り、上半身・下半身をぶら下げる。"
                    "足には 腰キャンセル左/右（付与 腰×-1）を挟む")
    ssb_leg_ik_parent: BoolProperty(name="足IK親", default=True,
        description="足ＩＫの真下（床）に 足IK親 を作り、足ＩＫの親にする")
    ssb_control_center: BoolProperty(name="操作中心", default=True,
        description="原点に 操作中心 を作り、ボーン順の先頭に置く")
    ssb_toe_ex: BoolProperty(name="足先EX *", default=True,
        description="足D・ひざD・足首D（足・ひざ・足首の付与1.0、変形階層+1）と、"
                    "足首→つま先 の2/3位置に 足先EX を作る。ウェイトは D ボーンへ移す")
    ssb_leg_d_control: BoolProperty(name="足Dボーンを操作可能に", default=True,
        description="足D・ひざD・足首D を表示・操作できるボーンにして表示枠にも入れる")
    ssb_dummy: BoolProperty(name="手持ちアクセサリ用ダミー", default=True,
        description="手のひら（手首→中指１の半分）に 左/右ダミー（回転・移動）を作る")
    ssb_shoulder_cancel: BoolProperty(name="肩キャンセルボーン", default=True,
        description="肩P（肩の位置、肩の親）と 肩C（腕の位置、付与 肩P×-1）を作り、"
                    "肩→肩P、腕→肩C に親を付け替える")
    ssb_thumb0: BoolProperty(name="親指0ボーン *", default=True,
        description="手首→親指１ の2/3位置に 親指０ を作り、親指１の親にする。"
                    "ウェイトは手首の親指付け根側を移す")
    ssb_thumb0_axis: BoolProperty(name="親指ローカル軸設定", default=True,
        description="親指０ にローカル軸（X=指先向き）を設定する")
    ssb_auto_frame: BoolProperty(name="ボーン表示枠に自動登録", default=True,
        description="作ったボーンを対応する表示枠（Root／センター／腕／指／足 など、"
                    "基準ボーンの隣）に登録する")
    ssb_replace_weights: BoolProperty(name="ウェイトを置換（捩り・足D・上半身2・親指0）", default=True,
        description="作成と同時に、対応する頂点グループからウェイトを移す。"
                    "足→足D・ひざ→ひざD・足首→足首D（つま先側は足先EX）、"
                    "腕→腕捩1〜3・腕捩、ひじ→手捩1〜3・手捩、上半身→上半身2、手首→親指０")
    bone_order_path: StringProperty(
        name="順序テキスト", default="", subtype="FILE_PATH",
        description="ボーン順を1行1名で記したテキストファイル（頂点グループ名＝Blenderボーン名）")

    bone_frame_csv_path: StringProperty(
        name="表示枠CSV", default="", subtype="FILE_PATH",
        description="表示枠テンプレCSV（PMXE出力のPmxNode/PmxNodeItem）。"
                    "空欄ならアドオン内蔵の標準テンプレを使用")

    num_op: EnumProperty(
        name="数値演算",
        items=[("SET", "設定", "値で上書き"), ("ADD", "加算", "現在値に加算"), ("MUL", "乗算", "現在値に乗算")],
        default="SET",
    )

    # --- 剛体 一括適用 ---
    use_type: BoolProperty(default=False)
    rb_type: EnumProperty(name="剛体タイプ", items=_RB_TYPE_ITEMS, default="1")

    use_group: BoolProperty(default=False)
    rb_group: IntProperty(name="衝突グループ", min=0, max=15, default=0)
    rigid_group_ui: IntProperty(
        name="グループ", min=1, max=16,
        description="PMXEと同じ1始まりの衝突グループ番号（内部0始まりに変換）",
        get=_get_rigid_group_ui, set=_set_rigid_group_ui)

    # 複数選択した剛体/Jointへ位置・回転をまとめて反映するためのミラー。
    # get=アクティブの現在値を表示 / set=同種別の選択全体へ書き込み。
    me_loc: FloatVectorProperty(
        name="位置", size=3, subtype="TRANSLATION",
        get=_me_loc_get, set=_me_loc_set)
    me_rot: FloatVectorProperty(
        name="回転", size=3, subtype="EULER", unit="ROTATION",
        get=_me_rot_get, set=_me_rot_set)
    # 質量のミラー。単位なしの数値（PMX に書き出される値そのもの）で表示・入力する。
    me_mass: FloatProperty(
        name="質量", min=0.0, precision=3, step=10,
        description="剛体の質量。PMX に書き出される値そのもの"
                    "（シーンの単位設定に左右されない）。選択中の剛体すべてへ反映する",
        get=_me_mass_get, set=_me_mass_set)

    # Joint一括適用（下限=-値 / 上限=+値、ばねはxyzへ同値）。選択Joint全てへ。
    jb_lin_lim: FloatProperty(
        name="移動制限", default=0.15, subtype="DISTANCE", unit="LENGTH",
        description="▶で 下限=-値 / 上限=+値 を移動XYZ全てへ一括設定（選択Joint全て）")
    jb_ang_lim: FloatProperty(
        name="回転制限", default=0.4363323, subtype="ANGLE", unit="ROTATION",
        description="▶で 下限=-値 / 上限=+値 を回転XYZ全てへ一括設定（選択Joint全て）")
    jb_lin_spr: FloatProperty(
        name="移動ばね", default=50.0, min=0.0,
        description="▶で 移動ばねXYZ全てへ一括設定（選択Joint全て）")
    jb_ang_spr: FloatProperty(
        name="回転ばね", default=50.0, min=0.0,
        description="▶で 回転ばねXYZ全てへ一括設定（選択Joint全て）")

    # 身長メジャー（MMD換算係数0.12595）
    height_cm: FloatProperty(
        name="身長(cm)", default=158.0, min=1.0, max=300.0,
        description="MMD換算係数0.12595で基準メジャー(細い柱)を作成する身長")

    use_mask: BoolProperty(default=False)
    mask_mode: EnumProperty(
        name="マスク操作",
        items=[("REPLACE", "置換", "選んだ状態でマスクを上書き"),
               ("ADD", "ビット追加", "選んだグループを非衝突に追加"),
               ("REMOVE", "ビット除去", "選んだグループを非衝突から外す")],
        default="REPLACE",
    )
    rb_mask: BoolVectorProperty(name="非衝突グループ", size=16, subtype="LAYER")

    use_shape: BoolProperty(default=False)
    rb_shape: EnumProperty(name="形状", items=_SHAPE_ITEMS, default="CAPSULE")

    use_size: BoolProperty(default=False)
    rb_size: FloatVectorProperty(
        name="サイズ", size=3, subtype="XYZ", min=0.0, default=(0.5, 0.5, 0.5),
        description="球=X:半径 / 箱=X:幅,Y:高さ,Z:奥行 / カプセル=X:半径,Y:高さ",
    )

    use_mass: BoolProperty(default=False)
    rb_mass: FloatProperty(name="質量", default=1.0, min=0.0)
    use_friction: BoolProperty(default=False)
    rb_friction: FloatProperty(name="摩擦", default=0.5, min=0.0)
    use_restitution: BoolProperty(default=False)
    rb_restitution: FloatProperty(name="反発", default=0.0, min=0.0, max=1.0)
    use_lin_damp: BoolProperty(default=False)
    # 減衰は 1.0 にすると剛体が動けなくなるので上限は DAMP_MAX（0.999999）
    rb_lin_damp: FloatProperty(name="移動減衰", default=0.04, min=0.0, max=DAMP_MAX, precision=6)
    use_ang_damp: BoolProperty(default=False)
    rb_ang_damp: FloatProperty(name="回転減衰", default=0.1, min=0.0, max=DAMP_MAX, precision=6)

    # --- ジョイント 一括適用 ---
    use_spring_lin: BoolProperty(default=False)
    jt_spring_lin: FloatVectorProperty(name="バネ(移動)", size=3, subtype="XYZ", min=0.0)
    use_spring_ang: BoolProperty(default=False)
    jt_spring_ang: FloatVectorProperty(name="バネ(回転)", size=3, subtype="XYZ", min=0.0)

    use_limit_lin: BoolProperty(default=False)
    jt_lin_lower: FloatVectorProperty(name="移動下限", size=3, subtype="XYZ")
    jt_lin_upper: FloatVectorProperty(name="移動上限", size=3, subtype="XYZ")
    use_limit_ang: BoolProperty(default=False)
    jt_ang_lower: FloatVectorProperty(name="回転下限", size=3, subtype="EULER")
    jt_ang_upper: FloatVectorProperty(name="回転上限", size=3, subtype="EULER")

    # --- 名前の一括変更 ---
    rn_mode: EnumProperty(
        name="方式",
        items=[
            ("REPLACE", "置換", "検索文字列を置換文字列に置き換え"),
            ("PREFIX", "前に追加", "名前の先頭に文字列を付ける"),
            ("SUFFIX", "後に追加", "名前の末尾に文字列を付ける"),
            ("NUMBER", "連番", "基準名+連番で付け直す"),
        ],
        default="REPLACE",
    )
    rn_search: StringProperty(name="検索")
    rn_replace: StringProperty(name="置換")
    rn_affix: StringProperty(name="文字列")
    rn_base: StringProperty(name="基準名", default="rigid_")
    rn_start: IntProperty(name="開始番号", default=0, min=0)
    rn_digits: IntProperty(name="桁数", default=3, min=1, max=8)
    rn_obj: BoolProperty(name="オブジェクト名", default=True)
    rn_name_j: BoolProperty(name="MMD名(日)", default=False)
    rn_name_e: BoolProperty(name="MMD名(英)", default=False)
    # --- 名前の変換（MMD 用の名前 ⇔ Blender の名前） ---
    nc_field: EnumProperty(
        name="MMD の欄",
        description="変換に使う MMD 用の名前の欄",
        items=[("J", "日本語名", "名前（日）。左右は先頭の 左／右"),
               ("E", "英語名", "名前（英）。左右は末尾の _L／_R")],
        default="J",
    )
    nc_sep: EnumProperty(
        name="左右の区切り",
        description="Blender の名前の末尾に付ける左右の形",
        items=[("_", "_L / _R", "腕_L（保存時の名前の整形と同じ形）"),
               (".", ".L / .R", "腕.L（Blender の左右反転が使う形）")],
        default="_",
    )

    # --- 接続ジョイント生成（チェックした剛体をリスト順に連結） ---
    con_order: EnumProperty(
        name="接続順",
        items=[("FORWARD", "正順", "リストの上から下へ"), ("REVERSE", "逆順", "リストの下から上へ")],
        default="FORWARD",
    )
    con_loop: BoolProperty(name="ループ", description="末尾の剛体を先頭の剛体へも接続する", default=False)
    con_prefix: StringProperty(name="接頭文字列", default="↓",
                               description="生成するジョイント名の接頭辞（名前は 接頭辞+剛体A->剛体B）")

    # =================================================================
    # 自動物理設定（PMXEタブ「自動物理」）
    # =================================================================
    # 以前の「用途タグ」は廃止。作る物理の分類はプリセットで決まる。
    # これは選択中のプリセットのキー（SKIRT など／USER:名前）を返すだけの別名。
    ap_group: StringProperty(
        name="プリセットのキー",
        description="選択中のプリセットのキー。これから作る剛体/ジョイントに目印として付き、"
                    "あとからプリセットごとに選択・再設定できる",
        get=_ap_group_get, set=_ap_group_set, options={"HIDDEN"})
    # 追加プリセットごとのグループ設定（6章の表の、組み込みの下の行）
    ap_user_grps: CollectionProperty(type=MMDPBE_UserGrp)
    # --- グループ（一覧で選んで、作り直したり数値を変えたりする単位） ---
    ap_unit_active: StringProperty(
        name="編集中のグループ", default="", options={"HIDDEN"},
        description="一覧で選んでいるグループの名前。空なら、設定はこれから作る物理のもの")
    ap_unit_name: StringProperty(
        name="グループ名", default="",
        description="これから作る物理のグループ名。一覧にこの名前で並び、あとから選んで作り直せる。"
                    "空欄なら自動で付ける（選んだボーンがひとつの表示枠に入っていればその枠の名前、"
                    "そうでなければプリセットの名前）。すでにあるグループの名前を入れると、そのグループに足す")
    # 選択肢は 組み込み6種＋区切り線＋自作プリセット（＋で追加したもの）。
    # 自作ぶんは増減するので、選択は番号ではなく名前（ap_preset_key）で持つ。
    ap_preset: EnumProperty(
        name="プリセット",
        description="これから作る物理のプリセット。作った剛体/ジョイントにはこのプリセットの"
                    "目印が付き、あとからプリセットごとに選択・再設定できる。"
                    "「読み込む」で既定値をまとめて設定する。＋で追加した自作プリセットもここに並ぶ",
        items=_ap_preset_items_cb,
        get=_ap_preset_get, set=_ap_preset_set)
    ap_preset_key: StringProperty(
        name="選択中のプリセット",
        description="プルダウンで選んでいるプリセット（組み込みはキー、自作は USER:名前）",
        default=_AP_PRESET_DEFAULT, options={"HIDDEN"})

    # --- 剛体の作り方 ---
    ap_shape: EnumProperty(
        name="形状",
        items=[("CAPSULE", "カプセル", "長い房・紐・腕脚向き"),
               ("BOX", "箱", "スカートの面・板状のもの向き"),
               ("SPHERE", "球", "丸いもの向き")],
        default="CAPSULE")
    ap_shape_split: IntProperty(
        name="ここまで別の形", default=0, min=0, max=999,
        description="根元から数えて何段目（または何列目）までを、右で選んだ形にする。"
                    "それより先は上の「形状」になる。0 なら全部「形状」のまま")
    ap_shape_split_shape: EnumProperty(
        name="その形",
        description="「ここまで別の形」の範囲に使う形",
        items=[("SPHERE", "球", "丸いもの向き"),
               ("CAPSULE", "カプセル", "長い房・紐・腕脚向き"),
               ("BOX", "箱", "スカートの面・板状のもの向き")],
        default="SPHERE")
    ap_shape_split_by: EnumProperty(
        name="数え方",
        description="何で数えるか",
        items=[("LEVEL", "段", "1本の房や列の中で、根元から数える（根元は球、その先はカプセル、など）"),
               ("CHAIN", "列", "列（房）の番号で数える。列ごと形を変える")],
        default="LEVEL")
    ap_fit_mesh: BoolProperty(
        name="メッシュ実形状に合わせる", default=True,
        description="そのボーンにウェイトが乗っている頂点から太さ・長さを測って剛体の大きさを決める")
    ap_size_scale: FloatProperty(
        name="太さ倍率", default=0.75, min=0.05, max=4.0,
        description="測ったメッシュ半径に掛ける倍率。"
                    "セットアップ済みモデルの剛体はメッシュ半径p90の約0.74倍だった")
    ap_length_scale: FloatProperty(
        name="全長倍率", default=1.0, min=0.1, max=4.0,
        description="剛体の全長をボーン長の何倍にするか。"
                    "既定の1.0はボーンの長さとぴったり同じ。"
                    "手付けモデルは 1.2〜2.0 倍にして上下の段とわざと重ねてある。"
                    "重ねておかないと、揺れたときに段のすき間から体が出てしまう")
    ap_uniform_size: BoolProperty(
        name="大きさを段ごとに揃える", default=True,
        description="同じ段の剛体の幅・厚み・長さを揃える。"
                    "メッシュの当て方で列ごとに大きさがばらつくのを防ぐ")
    ap_friction: FloatProperty(
        name="摩擦", default=0.5, min=0.0, max=10.0,
        description="生成する剛体の摩擦。実モデルでは布0.5・髪0.0が多い")
    ap_radius_q: FloatProperty(
        name="太さの分位", default=0.9, min=0.5, max=1.0,
        description="太さを決めるときの分位。1.0で最外周、下げると外れ値を無視して細くなる")
    ap_min_weight: FloatProperty(
        name="ウェイト閾値", default=0.25, min=0.0, max=1.0,
        description="この重み以上でそのボーンに属する頂点だけを形状の計算に使う")
    ap_rb_type: EnumProperty(
        name="剛体種別",
        items=[("0", "ボーン追従", "物理演算しない"),
               ("1", "物理", "物理でボーンを動かす"),
               ("2", "物理+ボーン位置合わせ", "物理と親ボーンの合成")],
        default="1")

    # --- 表示の粒度（簡易／詳細） ---
    ui_level: EnumProperty(
        name="設定の表示",
        description="簡易設定はチェック項目と主なボタンだけ。数値の細かい調整は詳細設定で出す",
        items=[("SIMPLE", "簡易設定", "チェック項目と主なボタンだけを表示する"),
               ("ADVANCED", "詳細設定", "倍率・分位・制限値などの数値もすべて表示する")],
        default="SIMPLE")

    # 簡易設定の「方式」。選んだ方式を覚えておき、組み込みプリセットを読み込むたびに重ねる。
    # 名前を ap_ で始めないのは、グループごとの記録や自作プリセットに入れないため（方式そのものは ap_method などに入る）
    style_keep: EnumProperty(
        name="方式",
        description="物理の方式。プリセット（スカート・髪など）を変えても、選んだ方式を保つ",
        items=[("PRESET", "プリセットのまま", "プリセットが決めた方式をそのまま使う"),
               ("SOFT", "柔軟剤（おすすめ）", "柔軟剤式。剛体の位置＝ボーンの位置。数値は段数と長さから自動で入れる"),
               ("SE", "曲面自動", "曲面式。曲面自動設定プラグインと同じ作り（縦・横のジョイント）。"
                                  "数値はプラグインの設定（.xml）を読み込める")],
        default="PRESET")
    se_xml: StringProperty(
        name="曲面自動設定の設定ファイル", default="", subtype="FILE_PATH",
        description="最後に読み込んだ、曲面自動設定プラグインの設定ファイル（.xml）。"
                    "方式が「曲面自動」のとき、プリセットを変えるたびにこの数値を入れ直す")

    # --- 自動物理タブの折りたたみ（開閉の状態）と操作の設定 ---
    ui_open_body: BoolProperty(
        name="体の基礎剛体の設定", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_body"))
    ui_open_shape: BoolProperty(
        name="剛体の形", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_shape"))
    ui_open_joint: BoolProperty(
        name="向きとジョイント", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_joint"))
    ui_open_grad: BoolProperty(
        name="数値（質量・減衰・回転制限・バネ）", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_grad"))
    ui_open_group: BoolProperty(
        name="グループと非衝突グループ", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_group"))
    ui_open_pen: BoolProperty(
        name="貫通回避の設定", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_pen"))
    ui_open_tools: BoolProperty(
        name="そのほかの操作", default=False,
        description="押すと開閉する。閉じているときは、いまの設定の要約が右に出る",
        update=lambda self, context: _ui_accordion(self, "ui_open_tools"))
    ui_open_jbatch: BoolProperty(
        name="回転制限の一括調整", default=False,
        description="押すと開閉する。上の欄（縦・横・斜めの根元と末端）の回転制限を、まとめて足す・掛ける・正負を入れる")
    ui_sort_by_frame: BoolProperty(
        name="作ったら表示枠順に並べる", default=True,
        description="物理を作るたびに、剛体とジョイントの並び順（PMX での番号順）を"
                    "表示枠の順、同じ枠の中はボーンの順に並べ直す。"
                    "ジョイントは枠ごとに、縦、横、斜めの順にまとめる。"
                    "オフにすると、作ったものは末尾に足される")
    ui_preset_autoload: BoolProperty(
        name="プリセットを選んだら数値も読み込む", default=True,
        description="プルダウンでプリセットを選ぶと、その数値をすぐ読み込む。"
                    "オフにすると、選ぶだけでは数値は変わらず、↻ を押したときだけ読み込む。"
                    "手で変えた数値を残したままプリセットを切り替えたいときはオフにする")

    # --- 剛体・ジョイントの向き ---
    ap_orient: EnumProperty(
        name="向きの決め方",
        description="剛体とジョイントの残り2軸（長さ以外）をどう決めるか",
        items=[("ROLL", "ボーンロール",
                "ボーンのローカルZ軸（ロール）を板の厚み方向にする。"
                "先に「ロールを中心へ向ける」で揃えておくと、PMXEで手置きしたのと同じ向きになる"),
               ("OUTWARD", "外向き",
                "体の中心軸から見た外向きを厚み方向にする（ロールは見ない）。"
                "メッシュの法線で補正することもできる"),
               ("AXIS", "ボーン軸のみ",
                "長さ方向だけボーンに合わせ、残りは固定の基準で決める。全部同じ向きの板が並ぶ")],
        default="ROLL")
    ap_roll_center: EnumProperty(
        name="ロールの中心",
        description="「ロールを中心へ向ける」で、ローカルZ軸を向ける先",
        items=[("AUTO", "列の重心",
                "選択した列の根元の重心。列が体の周りを囲んでいなければ（前掛けなど）自動で体の軸を使う"),
               ("BODY", "体の軸", "下半身／センターなど背骨のボーンの位置（左右は0）"),
               ("CURSOR", "3Dカーソル", "3Dカーソルの位置（高さは無視）")],
        default="AUTO")
    ap_roll_auto_fix: BoolProperty(
        name="作る前にロールを揃える", default=False,
        description="「選択ボーンに物理を作る」の前に、選択ボーンのロールを中心へ向ける。"
                    "ボーンを書き換えるので、揃えたくない髪などでは切っておく")

    # --- ジョイントの張り方 ---
    ap_face_outward: BoolProperty(
        name="外向きに揃える", default=True,
        description="スカートや裾の板を、体の中心軸から見て外向きに揃える。"
                    "厚みの向きが放射方向、幅が円周方向になる。"
                    "オフだとボーンの軸だけで向きが決まるので、全部同じ向きの板が"
                    "並んでしまう")
    ap_vert_joints: BoolProperty(
        name="縦ジョイント", default=True,
        description="連鎖の上下（親→子）をつなぐ")
    ap_side_joints: BoolProperty(
        name="横ジョイント", default=False,
        description="隣の列の同じ段どうしをつなぐ（スカートのように輪になっているもの用。髪には不要）")
    ap_diag_joints: BoolProperty(
        name="斜めジョイント", default=False,
        description="隣の列のひとつ下の段へも繋ぐ筋交い。布が平行四辺形に崩れるのを防ぐ。"
                    "制限値は横ジョイントと同じものを使う"
                    "（参考にした手付けのモデル 2 体と同じ張り方）")
    ap_straight: BoolProperty(
        name="物理をまっすぐ入れる", default=False,
        description="剛体とジョイントを回転0（ワールド軸そのまま）で作り、"
                    "ボーンの根元から真下へ吊るす。"
                    "斜めに生えた髪ボーンでも剛体が垂直に立つので、"
                    "MMD側の回転値が 0,0,0 になって手で直しやすい")
    ap_side_loop: BoolProperty(
        name="円周を閉じる", default=True,
        description="横ジョイントで最後の列と最初の列もつなぐ（360度のスカート用）")
    # --- 逆ジョイント ---
    ap_reverse_joints: BoolProperty(
        name="逆ジョイントも作る", default=False,
        description="縦ジョイント1本ごとに、剛体AとBを入れ替えたジョイントを同じ位置にもう1本作る。"
                    "両側から同じ強さで引き合うので、長い房や布が伸びにくくなる。"
                    "ジョイントの数は縦の分だけ倍になる")
    # --- バネで元の形へ戻す ---
    ap_spring_auto: BoolProperty(
        name="バネを重さと長さから決める", default=False,
        description="縦ジョイントの回転バネを、剛体の重さと長さから自動で決める。"
                    "形を保つにはバネが強いほどよいが、軽い剛体に強すぎるバネを掛けると計算が発散する。"
                    "発散しない範囲でできるだけ強い値を、ジョイントごとに入れる。"
                    "全方向に揺れて元の形へ戻る、SpringBone のような動きになる")
    ap_spring_ratio: FloatProperty(
        name="バネの強さ", default=0.05, min=0.0, max=1.0, step=1, precision=3,
        description="発散する限界に対する割合。目安は 0.03〜0.10。"
                    "大きいほど形を保ち、揺れは小刻みで速くなる。小さいほど大きくゆっくり揺れる。"
                    "0.25 を超えると止まったあとも振れ続けた（モデル G のしっぽで確認）")
    # --- 重力で垂れないようにする ---
    ap_hold_gravity: BoolProperty(
        name="重力で垂れる向きを止める", default=False,
        description="縦ジョイントの回転制限のうち、重力で垂れる向きだけを止める。"
                    "横向きや斜め上に伸びた耳・尻尾・はねた髪が、物理を入れても形を保つ。"
                    "反対向きと左右の振れ・ねじりは元の制限のままなので、動けば揺れる。"
                    "真下に垂れているものには何もしない")
    ap_hold_slack: FloatProperty(
        name="垂れる側の遊び", default=0.0, min=0.0, max=_rad(45.0),
        subtype="ANGLE", unit="ROTATION",
        description="重力で垂れる向きに、先端のジョイントがどこまで回ってよいか。"
                    "根元は 0 で、先端へ向かってこの角度まで増やす"
                    "（根元は先の房ぜんぶの重さを受けるので、遊びがあるとその分だけ垂れるため）。"
                    "0 なら元の形より下がらない")
    # --- ジョイントの動く範囲の表示・調整（ops_jrange） ---
    jr_show: BoolProperty(
        name="動く範囲を表示", default=False,
        description="選択中のジョイントの回転制限を、3Dビューに扇形で描く（赤=X、緑=Y、青=Z。PMXE の軸）。"
                    "扇形は、子の剛体がその軸まわりにどこまで振れるかを表す。白い線が今の向き。"
                    "移動制限は、軸に沿った線で描く。"
                    "オンの間は全ジョイントを最前面に出し、ジョイント以外は選択できなくする。オフで元へ戻す",
        update=_jr_show_update)
    jr_handles: BoolProperty(
        name="ハンドルで調整", default=True,
        description="アクティブなジョイントの扇形の両端に、丸いハンドルを出す。"
                    "ドラッグすると、その端の角度（下限・上限）が変わる",
        update=lambda self, context: _tag_redraw_view3d())
    jr_labels: BoolProperty(
        name="角度を表示", default=True,
        description="アクティブなジョイントの下限・上限の角度を、扇形の端に文字で出す",
        update=lambda self, context: _tag_redraw_view3d())
    jr_sym: BoolProperty(
        name="上下対称に動かす", default=False,
        description="ハンドルを動かしたとき、反対側も同じ角度（±）にそろえる")
    jr_all: BoolProperty(
        name="選択中すべてに適用", default=True,
        description="ハンドルで変えた範囲を、選択中のほかのジョイントにも入れる。"
                    "オフならアクティブなジョイントだけ変える。"
                    "逆ジョイント（剛体A・Bを入れ替えた写し）は、どちらの設定でも元のジョイントと同じ範囲にそろえる")
    jr_snap: FloatProperty(
        name="丸める角度", default=1.0, min=0.0, max=15.0, step=100, precision=1,
        description="ハンドルで動かした角度を、この度数の倍数に丸める。0 なら丸めない")
    jr_scale: FloatProperty(
        name="表示の大きさ", default=1.0, min=0.2, max=5.0, step=10, precision=2,
        description="扇形の大きさ。1 で、ジョイントから子の剛体の中心までの長さ",
        update=lambda self, context: _tag_redraw_view3d())
    jr_kind: EnumProperty(
        name="調整するもの",
        items=[("ANG", "角度", "回転制限を扇形で描き、扇形の端の丸で調整する"),
               ("LIN", "移動", "移動制限を軸の線で描き、線の端の十字で調整する")],
        default="ANG",
        update=lambda self, context: _tag_redraw_view3d())
    jr_lin_snap: FloatProperty(
        name="丸める距離", default=0.01, min=0.0, max=1.0, step=1, precision=3,
        description="移動のハンドルで動かした距離を、この値の倍数に丸める。0 なら丸めない")
    jr_lin_step: FloatProperty(
        name="移動の刻み", default=0.1, min=0.001, max=10.0, step=1, precision=3,
        description="移動制限の「広げる」「狭める」で、下限と上限を動かす量")
    # アクティブなジョイントの移動制限を、PMXE の表記で出し入れする欄（Y と Z が入れ替わる。符号はそのまま）
    jr_plx_lo: FloatProperty(name="移動 X 下限", precision=3, step=1, description="PMXE の移動制限 X の下限",
                             get=_jr_lget("x", "lower"), set=_jr_lset("x", "lower"))
    jr_plx_hi: FloatProperty(name="移動 X 上限", precision=3, step=1, description="PMXE の移動制限 X の上限",
                             get=_jr_lget("x", "upper"), set=_jr_lset("x", "upper"))
    jr_ply_lo: FloatProperty(name="移動 Y 下限", precision=3, step=1, description="PMXE の移動制限 Y の下限（Blender ではローカル Z）",
                             get=_jr_lget("y", "lower"), set=_jr_lset("y", "lower"))
    jr_ply_hi: FloatProperty(name="移動 Y 上限", precision=3, step=1, description="PMXE の移動制限 Y の上限（Blender ではローカル Z）",
                             get=_jr_lget("y", "upper"), set=_jr_lset("y", "upper"))
    jr_plz_lo: FloatProperty(name="移動 Z 下限", precision=3, step=1, description="PMXE の移動制限 Z の下限（Blender ではローカル Y）",
                             get=_jr_lget("z", "lower"), set=_jr_lset("z", "lower"))
    jr_plz_hi: FloatProperty(name="移動 Z 上限", precision=3, step=1, description="PMXE の移動制限 Z の上限（Blender ではローカル Y）",
                             get=_jr_lget("z", "upper"), set=_jr_lset("z", "upper"))
    # アクティブなジョイントの回転制限を、PMXE の表記で出し入れする欄（値は保存しない。ジョイントを直接読み書きする）
    jr_px_lo: FloatProperty(name="X 下限", subtype="ANGLE", unit="ROTATION", soft_min=-math.pi, soft_max=math.pi,
                            description="PMXE の回転制限 X の下限", get=_jr_pget("x", "lower"), set=_jr_pset("x", "lower"))
    jr_px_hi: FloatProperty(name="X 上限", subtype="ANGLE", unit="ROTATION", soft_min=-math.pi, soft_max=math.pi,
                            description="PMXE の回転制限 X の上限", get=_jr_pget("x", "upper"), set=_jr_pset("x", "upper"))
    jr_py_lo: FloatProperty(name="Y 下限", subtype="ANGLE", unit="ROTATION", soft_min=-math.pi, soft_max=math.pi,
                            description="PMXE の回転制限 Y の下限（Blender ではローカル Z。ふつうはボーンの軸＝ねじり）",
                            get=_jr_pget("y", "lower"), set=_jr_pset("y", "lower"))
    jr_py_hi: FloatProperty(name="Y 上限", subtype="ANGLE", unit="ROTATION", soft_min=-math.pi, soft_max=math.pi,
                            description="PMXE の回転制限 Y の上限（Blender ではローカル Z。ふつうはボーンの軸＝ねじり）",
                            get=_jr_pget("y", "upper"), set=_jr_pset("y", "upper"))
    jr_pz_lo: FloatProperty(name="Z 下限", subtype="ANGLE", unit="ROTATION", soft_min=-math.pi, soft_max=math.pi,
                            description="PMXE の回転制限 Z の下限（Blender ではローカル Y）",
                            get=_jr_pget("z", "lower"), set=_jr_pset("z", "lower"))
    jr_pz_hi: FloatProperty(name="Z 上限", subtype="ANGLE", unit="ROTATION", soft_min=-math.pi, soft_max=math.pi,
                            description="PMXE の回転制限 Z の上限（Blender ではローカル Y）",
                            get=_jr_pget("z", "upper"), set=_jr_pset("z", "upper"))
    # --- 数値プリセット（「数値」の欄だけを読み込む・保存する） ---
    np_preset: EnumProperty(
        name="数値プリセット", items=_np_items_cb,
        description="「数値」の欄へ読み込む数値プリセット。上は組み込みプリセットの数値の部分、下は保存したもの。"
                    "選んだだけでは変わらない（右のボタンで読み込む）")
    # --- 「数値」の欄の一括調整（対象は、表示している 縦／横／斜め の回転制限などの欄）。軸は PMXE の表記 ---
    jb_xu: BoolProperty(name="X上限", default=True, description="回転制限 X の上限を変える")
    jb_yu: BoolProperty(name="Y上限", default=True, description="回転制限 Y の上限を変える")
    jb_zu: BoolProperty(name="Z上限", default=True, description="回転制限 Z の上限を変える")
    jb_xl: BoolProperty(name="X下限", default=True, description="回転制限 X の下限を変える")
    jb_yl: BoolProperty(name="Y下限", default=True, description="回転制限 Y の下限を変える")
    jb_zl: BoolProperty(name="Z下限", default=True, description="回転制限 Z の下限を変える")
    jb_mode: EnumProperty(
        name="計算",
        items=[("ADD", "加算", "チェックした値に、数値（度）を足す。下限を広げるにはマイナスの数値を入れる"),
               ("MUL", "乗算", "チェックした値に、数値を掛ける（1.2 で 2 割広がる、0.5 で半分）")],
        default="MUL")
    jb_value: FloatProperty(
        name="数値", default=1.0, soft_min=-180.0, soft_max=180.0, precision=2,
        description="加算なら足す角度（度）、乗算なら掛ける倍率")
    jb_fill_kind: EnumProperty(
        name="項目",
        items=[("ANG", "回転制限", "x・y・z とも 下限 −数値／上限 ＋数値（度）にする"),
               ("LIN", "移動制限", "x・y・z とも 下限 −数値／上限 ＋数値 にする"),
               ("SPRING_LIN", "バネ（移動）", "移動のバネを x・y・z とも数値にする"),
               ("SPRING_ANG", "バネ（回転）", "回転のバネを x・y・z とも数値にする")],
        default="ANG")
    jb_fill_value: FloatProperty(
        name="数値", default=30.0, min=0.0, soft_max=180.0, precision=2,
        description="入れる数値。回転制限は度")
    # --- 長い房を支える ---
    ap_sup_on: BoolProperty(
        name="形を保つ（重力で回る向きを止める）", default=False,
        description="静止時に物理なしの形を保つ。質量を根元から先端へ減らし、ジョイントを鉛直にそろえ、"
                    "重力で回る向きだけを止めて、バネは重力で回す力から決める。"
                    "房の根元は体と当てない。長い房には体から中ほどへ補助ジョイントを張る。"
                    "質量はこの設定の根元・末端の値を使い、回転制限とバネの値は使わない")
    ap_sup_chain: IntProperty(
        name="長いチェーンの段数", default=16, min=2, max=200,
        description="いちばん長い筋がこの段数を超える房は、ジョイントの制限を 0 にして質量で調整する作りにする。"
                    "MMD はチェーンが長いほどジョイントの制御が効かなくなるため")
    ap_sup_angle: FloatProperty(
        name="バネの目安の角度", default=math.radians(1.0), min=math.radians(0.1), max=math.radians(30.0), subtype="ANGLE",
        description="バネを、先にぶら下がる重さが回す力÷この角度で決める。"
                    "小さいほど強くなり、計算が発散しない範囲で頭打ちになる")
    ap_sup_stop: FloatProperty(
        name="止める向きの余裕", default=math.radians(0.3), min=0.0, max=math.radians(30.0), subtype="ANGLE",
        description="重力で回る向きへ動ける角度。小さいほど形を保つ")
    ap_sup_free: FloatProperty(
        name="反対の向きの範囲", default=math.radians(30.0), min=0.0, max=math.radians(90.0), subtype="ANGLE",
        description="重力と反対の向きへ動ける角度。揺れの大きさになる")
    ap_sup_long: FloatProperty(
        name="長い房の目安", default=0.2, min=0.02, max=1.0, step=1, precision=2, subtype="FACTOR",
        description="いちばん長い筋がモデルの高さの何倍以上なら、補助ジョイントを張るか")
    ap_sup_mid: FloatProperty(
        name="補助を付ける位置", default=0.6, min=0.1, max=1.0, step=5, precision=2, subtype="FACTOR",
        description="補助ジョイントを、いちばん長い筋の根元から先端までのどこへ付けるか")
    ap_sup_drop: FloatProperty(
        name="下へ動ける量", default=0.2, min=0.0, max=10.0, step=10, precision=2,
        description="補助ジョイントで、房の中ほどが下へ動ける量（高さ20のモデルでの値。モデルの高さに合わせて換算する）")
    ap_sup_range: FloatProperty(
        name="上へ動ける量", default=5.0, min=0.0, max=30.0, step=10, precision=2,
        description="補助ジョイントで、房の中ほどが上へ動ける量（高さ20のモデルでの値）")
    ap_sup_side: FloatProperty(
        name="横へ動ける量", default=0.1, min=0.0, max=30.0, step=10, precision=2,
        description="補助ジョイントで、房の中ほどが横へ動ける量（高さ20のモデルでの値）。"
                    "広いと、長い房が下がる代わりに横へ逃げて、外へ広がる")
    ap_sup_spring: FloatProperty(
        name="補助のバネ", default=900.0, min=0.0, max=5000.0, step=1000, precision=0,
        description="補助ジョイントの縦の移動バネと回転バネ。形へ戻す強さ")
    # --- 重力バランサー（おもりの剛体で重力を釣り合わせる） ---
    ap_density_auto: BoolProperty(
        name="ボーンの密度で回転と質量を決める", default=False,
        description="房（布は列）ごとに、段数とボーンの長さから縦ジョイントの曲げの範囲と質量を決める。"
                    "房全体で 120° まで曲がれるように関節の数で分け、ロックしても出る曲がり（ボーンが短いほど大きい）を引く。"
                    "ボーンが多い・短いほど小さく、ほぼ 0 になる（モデル F の髪と同じ）。"
                    "質量は、段数から決まる比で、根元から先へ等比に軽くする。"
                    "髪・紐は減衰も 0.95 にする。布（スカート・裾）は、縦の曲げと質量だけを決め、減衰と横・斜めは理論値のまま。"
                    "作り方「柔軟剤」でオンになる")
    ap_breast_soft: BoolProperty(
        name="胸は補助を挟んでロックする", default=False,
        description="胸の剛体と体の間に、軽い補助の剛体を 1 つ挟み、ジョイントは回転も移動も 0 にして両向きにつなぐ。"
                    "ジョイントを止めても軽い剛体はわずかに遅れて動くので、それが揺れになる。"
                    "立っているだけでは垂れず、動いたときだけ小さく揺れる。"
                    "胸の剛体は質量 0.2・減衰 0.9、補助は質量 0.2・減衰 0.95（ボーンなし・どれとも当たらない）。"
                    "組み込みの「胸」プリセットでオンになる")
    ap_bal_on: BoolProperty(
        name="重力バランサーを付ける", default=False,
        description="物理剛体ごとに、親とつなぐジョイントを挟んだ反対側へ、おもりの剛体を付ける"
                    "（やじろべえ式。PMXE の重力バランサー剛体プラグインと同じ考え方）。"
                    "重力で回す力が釣り合うので、バネや回転制限で支えなくても形が垂れず、"
                    "動くと慣性でゆっくりふわふわ揺れる。"
                    "おもりは関連ボーンなし・どれとも当たらない物理剛体で、全部 0 のジョイントで固定する。"
                    "剛体1個につき、剛体とジョイントが1つずつ増える")
    ap_bal_arm: FloatProperty(
        name="おもりの腕の長さ", default=4.0, min=1.0, max=12.0, step=10, precision=2,
        description="おもりを、支点（親とつなぐジョイント）からどれだけ離して置くか。"
                    "支点から剛体の中心までの距離の何倍か。"
                    "長いほどおもりは軽くて済み、長い房でも根元の質量が大きくなりにくい。"
                    "短いと、段を重ねるごとに質量が何倍にも増える（1倍で1段ごとに約3倍、4倍で約1.5〜2倍）。"
                    "長すぎると回りにくくなり、揺れが鈍くなる")
    ap_bal_cap: FloatProperty(
        name="おもりの質量比の上限", default=2.0, min=0.1, max=100.0, step=10, precision=2,
        description="おもりの質量を、持ち主の剛体の何倍までにするか。"
                    "超えるときは、持ち主の剛体のほうを重くして釣り合わせる。"
                    "おもりが持ち主よりずっと重いと、ビューアの計算が収束せず震える"
                    "（モデル G で、上限なしだと静止中の震えが形状キープの2〜3倍。1倍にそろえると同じ程度）。"
                    "小さいほど震えにくいが、根元の剛体が重くなる")
    ap_bal_ratio: FloatProperty(
        name="釣り合わせる割合", default=1.0, min=0.0, max=1.0, step=1, precision=2,
        subtype="FACTOR",
        description="重力のうち、おもりで打ち消す割合。1 で完全に釣り合い、まったく垂れない。"
                    "完全に釣り合うと、体が平行に動くだけでは揺れず、向きが変わったときだけ揺れる。"
                    "少し下げると、平行移動でも揺れるようになる（そのぶんは自動バネで支えるので少し垂れる）")
    # --- 列数でジョイントをゆるめる ---
    ap_cols_loosen: BoolProperty(
        name="列数でジョイントをゆるめる", default=True,
        description="輪になった布（スカート・袖裾など）で、列が少ないほど横・斜めジョイントの"
                    "回転制限と移動制限を広げ、バネを弱める。"
                    "基準は参考にした手付けのモデルのスカート（22列）で、22列以上なら数値はそのまま。"
                    "髪・紐・尻尾・胸の1本物理と、横ジョイントを張らない作りは対象外")
    ap_cols_base: IntProperty(
        name="基準の列数", default=22, min=2, max=64,
        description="この列数のときに設定した数値どおりになる。"
                    "参考にした手付けのモデルのスカートは22列（服すそは13列）")
    ap_cols_power: FloatProperty(
        name="効き", default=1.0, min=0.0, max=2.0, step=10,
        description="ゆるめ方の強さ。1.0 で列数に反比例（11列なら2倍）。"
                    "0.5 なら控えめ（11列で約1.4倍）、0 で効かない")
    ap_cols_max: FloatProperty(
        name="倍率の上限", default=3.0, min=1.0, max=10.0, step=10,
        description="列がとても少ないときに、ゆるめすぎないための上限")
    ap_cols_vert: BoolProperty(
        name="縦ジョイントもゆるめる", default=False,
        description="縦ジョイント（同じ列の上下）にも同じ倍率を掛ける。"
                    "ふつうは横・斜めだけで足りる")
    ap_joint_at_center: BoolProperty(
        name="ジョイントをボーンの中心（親剛体の中心）に置く", default=True,
        description="縦ジョイントを子ボーンの始点ではなく、親剛体の中心（親ボーンの中点）に置く。"
                    "参考のモデルの作り。一段目が基礎剛体なら、その球の位置になる。"
                    "剛体はどちらでもボーンの中点に置く")
    ap_first_static: BoolProperty(
        name="一段目は基礎剛体", default=False,
        description="連鎖の一段目を、ボーン始点に置いた小さな球のボーン追従剛体にして、"
                    "そこへ下の段をぶら下げる。参考のモデルの作り。"
                    "オンのときは親剛体へのジョイントは作らない。"
                    "1段しかない連鎖には適用しない")
    ap_first_align: BoolProperty(
        name="物理の一段目は位置合わせ", default=False,
        description="物理になるいちばん上の段を「物理＋ボーン位置合わせ」にする。"
                    "「一段目は基礎剛体」がオンなら、その次の段（二段目）が位置合わせになる。"
                    "ほかの段は「種別」のまま")
    ap_place_outside: BoolProperty(
        name="体に当たる用途は外へ出す", default=True,
        description="裾・スカート・アクセサリーなど「体と衝突」する設定の物理が、"
                    "最初から体の基礎剛体に埋まっていたら外へずらす。"
                    "体と当たらない設定の用途はボーンの位置のままにする")
    ap_layer_factor: FloatProperty(
        name="倍率", default=0.5, min=0.01, max=1.0, step=5, precision=2,
        description="「作ったグループ」で質量を下げる・上げるときの倍率。下げるはこの値を掛け、上げるはこの値で割る。"
                    "「上の行ほど軽くする」は、1 行上がるごとにこの値を掛ける")
    ap_skip_foreign: BoolProperty(
        name="ほかの物理用の剛体とは当てない", default=True,
        description="作った剛体が、ほかの物理のために置かれたボーン追従剛体（髪用の大きな腰の剛体など。"
                    "非衝突グループで当てる相手を選んである剛体）に、ボーンの位置のままで埋まっていたら、"
                    "外へ押し出さずに、その剛体と当たらない設定にする（埋まっている剛体だけ、非衝突グループに相手のグループを足す。"
                    "モデルにもとからある剛体は変えない）。"
                    "オフにすると、当たる設定のまま外へ押し出すので、剛体がボーンから離れて浮くことがある")
    ap_no_arm: BoolProperty(
        name="腕の剛体とは当てない", default=False,
        description="作る物理を、腕の範囲（腕・ひじ・手首）のボーン追従剛体と当てない。"
                    "下ろした腕がスカートや裾を押して、布が暴れたり腕の中へ入ったりするのを防ぐ。"
                    "腕の剛体の側の非衝突グループに、この物理のグループを足す（この物理のグループ番号は変えない。"
                    "足・胴・肩・指とは当たるまま）。スカートと袖・裾のプリセットは既定でオン")
    ap_place_pass: IntProperty(
        name="押し出し回数", default=4, min=1, max=20,
        description="体の外へ押し出す処理を何回繰り返すか")
    ap_anchor_to_parent: BoolProperty(
        name="根元を親剛体へつなぐ", default=True,
        description="連鎖の先頭を、祖先ボーンに付いている既存剛体（体の基礎剛体）へジョイントでつなぐ")


    # --- グラデーション（根元→末端） ---
    ap_width_scale: FloatProperty(
        name="板の幅の倍率", default=1.6, min=0.5, max=4.0,
        description="布の板の横幅を、隣の列との間隔の何倍にするか。"
                    "手付けのモデルは 1.1〜1.7 倍で、隣の板とわざと重ねてある。"
                    "1.0 だと隣とちょうど接するだけなので、揺れた拍子に"
                    "板のすき間から体が出てしまう")
    # 剛体の大きさ（根元, 先）。値は剛体タブの 横幅・高さ・奥行（半径・高さ）と同じ、半分の長さ。
    # 作ると、実際に作った大きさが入る。数値を変えた欄だけ、その値で作る（根元から先へまっすぐ変える）。
    # 変えていない欄は、これまでどおりメッシュと隣の列に合わせて自動で決める
    ap_live: BoolProperty(
        name="すぐ反映", default=True,
        description="編集中のグループへ、変えた設定をすぐ反映する。"
                    "大きさ（幅・高さ・奥行・半径）はその場で、数値（質量・減衰・回転など）は変更が止まってから「数値だけ反映」、"
                    "形やジョイントの張り方は変更が止まってから作り直す。重いときはオフにして、ボタンで反映する")
    ap_dim_w: FloatVectorProperty(
        name="幅", size=2, default=(0.0, 0.0), min=0.0, soft_max=10.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_w"),
        description="板（箱）の横幅（剛体タブの「横幅」と同じ値）。根元と先。変えた値で作り、変えなければ自動")
    ap_dim_h: FloatVectorProperty(
        name="高さ", size=2, default=(0.0, 0.0), min=0.0, soft_max=10.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_h"),
        description="板（箱）のボーンに沿った長さ（剛体タブの「高さ」と同じ値）。根元と先。変えた値で作り、変えなければ自動")
    ap_dim_d: FloatVectorProperty(
        name="奥行", size=2, default=(0.0, 0.0), min=0.0, soft_max=10.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_d"),
        description="板（箱）の厚み（剛体タブの「奥行」と同じ値）。根元と先。変えた値で作り、変えなければ自動")
    ap_dim_r: FloatVectorProperty(
        name="半径", size=2, default=(0.0, 0.0), min=0.0, soft_max=10.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_r"),
        description="カプセル・球の半径（剛体タブの「半径」と同じ値）。根元と先。変えた値で作り、変えなければ自動")
    ap_dim_c: FloatVectorProperty(
        name="高さ（カプセル）", size=2, default=(0.0, 0.0), min=0.0, soft_max=20.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_c"),
        description="カプセルの高さ（剛体タブの「高さ」と同じ値）。根元と先。変えた値で作り、変えなければ自動")
    ap_dim_top_r: FloatVectorProperty(
        name="上の段の半径", size=2, default=(0.0, 0.0), min=0.0, soft_max=10.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_top_r"),
        description="「上の段の形」で球か横向きのカプセルにした段の半径（剛体タブの「半径」と同じ値）。"
                    "上の段の根元と先（上の段数が 1 なら根元の値）。変えた値で作り、変えなければ自動（箱の大きさから）")
    ap_dim_tip_r: FloatVectorProperty(
        name="先端の半径", size=2, default=(0.0, 0.0), min=0.0, soft_max=10.0, precision=3, step=1,
        update=lambda self, context: _ap_dim_changed(self, context, "ap_dim_tip_r"),
        description="「先端の形」で球かカプセルにした段の半径（剛体タブの「半径」と同じ値）。"
                    "先端の段の根元と先（先端の段数が 1 なら根元の値）。変えた値で作り、変えなければ自動（箱の大きさから）")
    ap_thick_top: FloatProperty(
        name="厚みの倍率（根元）", default=0.36, min=0.02, max=2.0,
        description="布の板の奥行き（厚み）を、メッシュから測った厚みの何倍にするか。"
                    "根元側の値。1.0 で実測どおり。"
                    "上の段は腰や太ももの基礎剛体と重なる場所なので、"
                    "薄くしておくと食い込みが浅くなる")
    ap_thick_bottom: FloatProperty(
        name="厚みの倍率（先）", default=0.64, min=0.02, max=2.0,
        description="末端側の厚みの倍率。体から離れる下の段ほど厚くして、"
                    "布としての当たりを確保する")
    # 布の板の厚みの下限（ボーン 1 本の長さに対する割合。根元→末端）。0 なら下限なし。
    # 布はメッシュが薄いので、実測の厚み×倍率だけだと 0.02〜0.08 の紙のような板になり、
    # 足（半径 0.7 ほどのカプセル）が板と板の間を抜ける（物理の講座「剛体が少ない・小さいと間を抜ける」）。
    # 手付けのモデル A の前垂れは、ボーンの長さの 2〜6 割ほどの厚みで、裾ほど厚い
    ap_thick_min_top: FloatProperty(
        name="厚みの下限（根元）", default=0.0, min=0.0, max=2.0, step=5,
        description="布の板の厚み（半分の値）の下限を、ボーン 1 本の長さに対する割合で決める。根元側の値。"
                    "0 なら下限なし（メッシュから測った厚み×倍率のまま）。"
                    "薄すぎる板は、足が板と板の間を抜ける")
    ap_thick_min_bottom: FloatProperty(
        name="厚みの下限（先）", default=0.0, min=0.0, max=2.0, step=5,
        description="末端側の厚みの下限（ボーン 1 本の長さに対する割合）。体から離れる裾ほど厚くすると、足に押されても抜けにくい")
    # 先端の段だけ別の形にする（物理の講座: スカートの先端は箱だと地面や足との当たりで変な動きをするので、球かカプセルに）
    ap_tip_shape: EnumProperty(
        name="先端の形",
        description="列の先端（いちばん下）の段だけ、ここで選んだ形にする。箱の板の大きさから作る"
                    "（球は板の幅、カプセルは板の幅を半径にした縦長）",
        items=[("NONE", "変えない", "先端も「形状」のまま"),
               ("CAPSULE", "カプセル", "板の幅を半径にした縦長のカプセル。地面や足に当たっても角で引っかからない"),
               ("SPHERE", "球", "板の幅を半径にした球")],
        default="NONE")
    ap_tip_shape_rows: IntProperty(
        name="先端の段数", default=1, min=1, max=10,
        description="先端から何段を「先端の形」にするか")
    # 剛体より先にメッシュが当たらないように、布の剛体の厚みで基礎剛体とのすき間を埋める
    ap_thick_fill: BoolProperty(
        name="基礎剛体とのすき間を厚みで埋める", default=True,
        description="スカート・布の剛体を、体の基礎剛体とのすき間が無くなるまで厚くする（中心はボーンの位置のまま）。"
                    "基礎剛体は肌の少し内側にあるので、板が薄いと、剛体どうしが当たる前に肌が布を突き抜ける。"
                    "基礎剛体の「物理のあるメッシュに触れない」がオンのときだけ働く。"
                    "厚くする上限は、厚みの下限（末端）と同じ割合")
    ap_edge_cover: BoolProperty(
        name="端の列は布の端まで覆う", default=True,
        description="開いた布（スカートの輪でない物）の両端の列は、板の幅を布の端まで広げる。"
                    "端の列の外には隣の板が無いので、狭いと足の横が布の端を突き抜ける")
    ap_method: EnumProperty(
        name="置き方",
        description="物理の置き方（物理の講座の 2 つの方式）",
        items=[("CURVED", "曲面式", "剛体はボーンの中ほどに置き、ボーンの長さに合わせる。動きは回転が主"),
               ("SOFT", "柔軟剤式", "剛体の位置＝ボーンの位置（根元の関節）。JOINT は剛体と剛体の間。"
                                 "布の先には先ボーン（連番）を作り、そこにも剛体を置く。"
                                 "ウェイトは「柔軟剤式」（ボーンの位置で 100%）で塗ること")],
        default="CURVED")
    ap_build_trim: BoolProperty(
        name="布の剛体の内側を基礎剛体の外まで下げる", default=False,
        description="布の剛体が体の基礎剛体に重なるとき、基礎剛体を細くする前に、布の剛体の内側の面だけを外へ下げる。"
                    "外側の面は動かさない。基礎剛体が肌を覆ったままになるので、剛体が当たる前に肌が布を突き抜けにくい")
    ap_shift_outward: BoolProperty(
        name="布の剛体を外へ寄せる", default=False,
        description="布の剛体が体の基礎剛体に重なるとき、厚みを保ったまま外向きへ寄せる（厚みの半分まで）。"
                    "剛体がボーンの位置から離れるので、既定はオフ")
    ap_thick_skin_cap: BoolProperty(
        name="厚みを肌の手前で止める", default=False,
        description="（試作。既定はオフ: モデル A ではビューアで止めたときの体との交差が 433 → 607 面に増えた。"
                    "厚い板が体の基礎剛体に乗っていることが、布を肌の外に支えている）"
                    "スカート・布の剛体の厚みを、体の肌に入り込まない所までにする（中心はボーンの位置のまま）。"
                    "厚い板が肌の中まで入ると、体の基礎剛体と布ガードがそれを避けて肌の内側へ下がり、"
                    "肌がどの剛体にも覆われなくなって、布が体に入る")
    ap_thick_skin_floor: FloatProperty(
        name="薄くする下限(身長比)", default=0.0025, min=0.0, max=0.05, step=0.01, precision=4,
        description="「厚みを肌の手前で止める」で、厚み（半分の値）をこれより薄くはしない（身長に対する割合）")
    ap_thick_fill_margin: FloatProperty(
        name="残すすき間", default=0.02, min=0.0, max=0.5, precision=3,
        description="すき間を埋めるとき、基礎剛体との間に残す距離")
    # 上の段だけ別の形にする（物理の講座: 上部は小さめで、干渉が安定する球かカプセル。下部は板）
    ap_top_shape: EnumProperty(
        name="上の段の形",
        description="物理の最初の何段かだけ、ここで選んだ形にする。腰や足の付け根の基礎剛体と当たる所で、"
                    "箱の角や面が引っかかって根元が震えるのを防ぐ。太さは板の厚みまで",
        items=[("NONE", "変えない", "上の段も「形状」のまま"),
               ("CAPSULE", "横向きのカプセル", "板の幅を覆う、横に寝かせたカプセル。列の少ない布でも列の間が空かない"),
               ("SPHERE", "球", "小さめの球。列の数が多い（円周 8〜12 以上の）ときに向く")],
        default="NONE")
    ap_top_shape_rows: IntProperty(
        name="上の段数", default=2, min=1, max=10,
        description="物理の最初の段から何段を「上の段の形」にするか")
    # 最上段の縦ジョイントの片側制限（物理の講座: 外には回ってほしいが、内には回ってほしくない）
    ap_root_open: BoolProperty(
        name="根元は外へだけ開く", default=False,
        description="最上段の縦ジョイントの前後の回転を、外へは大きく・内へは回らない片側の制限にする。"
                    "足に押されたとき根元から大きく開けるので、体へ食い込みにくい")
    ap_root_open_out: FloatProperty(
        name="外へ", default=math.radians(60.0), min=0.0, max=math.pi, subtype="ANGLE",
        description="最上段の縦ジョイントが、外へ開ける角度")
    ap_root_open_in: FloatProperty(
        name="内へ", default=0.0, min=0.0, max=math.pi, subtype="ANGLE",
        description="最上段の縦ジョイントが、内（体の側）へ回れる角度。0 で内へは回らない")
    ap_size_smooth: IntProperty(
        name="大きさを列に沿ってならす", default=2, min=0, max=6,
        description="同じ列の中で、幅と厚みを前後の段と平均する回数。"
                    "ボーンの長さが段ごとにばらつく布では幅が段差状に変わり、"
                    "板の並びがガタガタになる")
    ap_face_mesh: BoolProperty(
        name="面の向きをメッシュに合わせる", default=True,
        description="板の厚み方向を、その段のメッシュがいちばん薄い向き（法線）に合わせる。"
                    "切ると体の中心から見た外向きだけで決める。"
                    "ひらひらした前掛けのように体を向いていない布では、"
                    "外向きだけだと段ごとに角度が振れて板がガタガタに並ぶ")
    ap_face_smooth: IntProperty(
        name="面の向きをならす回数", default=2, min=0, max=6,
        description="列に沿って面の向きを前後の段と平均する回数。"
                    "増やすほど並びが滑らかになるが、裾の広がりへの追従は鈍くなる")
    ap_width_max: FloatProperty(
        name="幅の上限(実測比)", default=2.0, min=1.0, max=6.0,
        description="板の横幅を、メッシュから測った幅の何倍までなら"
                    "隣の列に合わせて広げてよいか。"
                    "列が少なく離れている布（前掛けなど）では隣までの距離が"
                    "体の反対側まで届いてしまい、放っておくと板が極端に長くなる")
    ap_skip_tip: BoolProperty(
        name="末端ボーンには作らない", default=False,
        description="各列のいちばん先のボーン（子を持たない先端）に剛体を作らない。"
                    "手付けのスカートは先端ボーンを剛体なしにして、"
                    "ひとつ上の段の剛体に追従させている")
    ap_close_loop: BoolProperty(
        name="先端が出会う列をつなぐ（チェーン）", default=True,
        description="2 つの列の先端が同じ位置にあるとき（両端がモデルにつながった鎖を、両側から 1 列ずつ伸ばした作り）、"
                    "その合流点にジョイントを作って、最後の剛体どうしをつなぐ。"
                    "その 2 列には「末端ボーンには作らない」を効かせず、"
                    "質量などのグラデーションは両方の付け根から輪の奥へ向かってかける")
    ap_loop_nocol: BoolProperty(
        name="重なっている剛体とは当てない", default=False,
        description="OFF（既定）: 合流する列（チェーン）の剛体を、重なっているほかの剛体の外へずらしてから当てる。"
                    "鎖がスカートの上に乗って動く / "
                    "ON: 作った時点で重なっている剛体のグループとは当たらないようにする。"
                    "暴れにくいが、スカートが動くと鎖が中へもぐって見えなくなることがある")
    ap_part_split: BoolProperty(
        name="部位ごとに分けて作る", default=True,
        description="横・斜めジョイントを張るとき、選んだボーンを部位（上着・襟・袖ベルト など）ごとに分け、"
                    "同じ部位の列どうしだけを繋ぐ。部位は、ボーン名（番号・左右・前後を除いた名前）と"
                    "ぶら下げ先のボーンで見分ける。左右の袖や左右の襟も別々になる。"
                    "オフにすると、選んだ列を全部ひとつの輪として繋ぐ")
    ap_skip_saki: BoolProperty(
        name="先ボーンは対象外", default=True,
        description="「しっぽ6先」「横髪2先_R」のように名前が「先」で終わるボーンには、物理を作らない。"
                    "選択や表示枠に入っていても飛ばす。ひとつ手前のボーンの剛体が、先ボーンの位置まで伸びる。"
                    "先ボーンを外した列では「末端ボーンには作らない」をさらに重ねて効かせることはしない")
    ap_grad_mass: BoolProperty(name="質量", default=True)
    ap_mass_geo: BoolProperty(
        name="質量を等比で変える", default=False,
        description="根元→末端の質量を、1 段ごとに同じ割合で軽くする（オフだと、同じ量ずつ軽くする）。"
                    "等比だと、どの段も「自分より下の合計 ÷ 自分の質量」が同じになり、上の段だけに重さが集まらない。"
                    "「段数から理論値を入れる」はこれをオンにする")
    ap_theory_auto: BoolProperty(
        name="作るたびに理論値を入れる", default=False,
        description="物理を作るとき、選んだボーンの段数と長さから「段数から理論値を入れる」と同じ値を入れてから作る。"
                    "部位ごとに段数と長さが違うので、部位ごとに違う値になる")
    ap_theory_keep: BoolProperty(
        name="形を保つ（縦の回転も止める）", default=False,
        description="理論値を入れるとき、縦のジョイントの回転も 0 にする（モデル F のスカートと同じ作り）。"
                    "布は作ったときの形を保ち、重力では垂れない。足に押されたときだけ動いて、元の形へ戻る。"
                    "止めたジョイントも無限に硬いわけではなく、1 個あたり「ロックした関節の曲がり」ぶんは曲がる"
                    "（ボーンが短いほど、段が多いほど、柔らかい）。根元の「外へだけ開く」はオフになる")
    ap_theory_bend: FloatProperty(
        name="横のしなり", default=20.0, min=0.0, max=90.0, step=100, precision=0,
        description="理論値を入れるとき、横・斜めのジョイントの回転（布が体に沿って丸まる向き）に開ける遊び（度）。"
                    "0 だと布が 1 枚の板のように動いて硬く見える。20 で体に沿って丸まり、重力で自然に垂れる。"
                    "それより大きくしてもほとんど変わらない。移動は 0 のままなので震えは増えない"
                    "（モデル A の静止: 0° で動いた画素 505、20° で 193）。「形を保つ」のときは 0 として扱う")
    ap_theory_play: FloatProperty(
        name="横の遊び", default=0.0, min=0.0, max=3.0, step=10, precision=2,
        description="理論値を入れるとき、横・斜めのジョイントの移動に開ける遊び（先端での量。根元は 0 で、段ごとになだらかに増える）。"
                    "0 だと震えないが硬め。1.2 で、元のモデル（モデル A）と同じくらい柔らかく揺れる。戻すバネ 50 を一緒に入れ、"
                    "回転の遊び（横のしなり）も 3 軸に広げる。遊びを入れると震えは増える"
                    "（モデル A の静止で動いた画素: 0 で 197、1.2 で 1978、元のモデルは 9968）。「形を保つ」のときは 0 として扱う")
    ap_theory_zeta: FloatProperty(
        name="揺り返し", default=0.3, min=0.05, max=2.0, step=5, precision=2,
        description="理論値の減衰を決める、揺り返しの少なさ（減衰比）。0.3 でよく揺れる（4 回ほど揺り返す）、"
                    "0.5 で布らしい（2 回ほど）、0.7 でほぼ揺り返さない。"
                    "同じ値でも、長い布ほど減衰の数値は小さくなる（揺れがゆっくりなので）")
    ap_mass_top: FloatProperty(name="質量(根元)", default=1.0, min=0.0)
    ap_mass_bottom: FloatProperty(name="質量(末端)", default=0.7, min=0.0)
    ap_grad_damp: BoolProperty(name="減衰", default=True)
    # 減衰は根元を大きく、末端へ向けて小さくする。上限は DAMP_MAX（1.0 だと剛体が動けない）
    ap_lin_damp_top: FloatProperty(name="移動減衰(根元)", default=0.99, min=0.0, max=DAMP_MAX, precision=6)
    ap_lin_damp_bottom: FloatProperty(name="移動減衰(末端)", default=0.95, min=0.0, max=DAMP_MAX, precision=6)
    ap_ang_damp_top: FloatProperty(name="回転減衰(根元)", default=0.99, min=0.0, max=DAMP_MAX, precision=6)
    ap_ang_damp_bottom: FloatProperty(name="回転減衰(末端)", default=0.95, min=0.0, max=DAMP_MAX, precision=6)
    ap_friction_bottom: FloatProperty(
        name="摩擦(末端)", default=1.0, min=0.0, max=10.0,
        description="末端側の摩擦。手付けのモデルは根元 0.1 から末端 1.0 まで上げて、"
                    "裾が体にまとわりついて暴れないようにしている")
    ap_rest_top: FloatProperty(name="反発(根元)", default=0.0, min=0.0, max=1.0)
    ap_rest_bottom: FloatProperty(name="反発(末端)", default=0.1, min=0.0, max=1.0)
    ap_grad_ang: BoolProperty(name="回転制限", default=True)
    # MMD軸 (x, y, z)。y はボーン軸＝ねじりで、縦ジョイントでは 0（ロック）が実モデルの作り方
    ap_ang_lower_top: FloatVectorProperty(
        name="回転下限(根元)", size=3, subtype="EULER",
        default=(_rad(-30), _rad(-5), _rad(-15)))
    ap_ang_upper_top: FloatVectorProperty(
        name="回転上限(根元)", size=3, subtype="EULER",
        default=(_rad(30), _rad(5), _rad(15)))
    ap_ang_lower_bottom: FloatVectorProperty(
        name="回転下限(末端)", size=3, subtype="EULER",
        default=(_rad(-30), _rad(-5), _rad(-15)))
    ap_ang_upper_bottom: FloatVectorProperty(
        name="回転上限(末端)", size=3, subtype="EULER",
        default=(_rad(30), _rad(5), _rad(15)))
    # --- 横ジョイント専用（根元→末端） ---
    ap_s_ang_lower_top: FloatVectorProperty(
        name="横の回転下限(根元)", size=3, subtype="EULER", default=(_rad(-15.0), _rad(-15.0), _rad(-15.0)),
        description="横ジョイントの回転制限。MMD軸 (x, y=ねじり, z)。"
                    "縦とは別に持てるので、横だけ固くする/緩めるができる")
    ap_s_ang_upper_top: FloatVectorProperty(
        name="横の回転上限(根元)", size=3, subtype="EULER", default=(_rad(15.0), _rad(15.0), _rad(15.0)))
    ap_s_ang_lower_bottom: FloatVectorProperty(
        name="横の回転下限(末端)", size=3, subtype="EULER", default=(_rad(-15.0), _rad(-15.0), _rad(-15.0)))
    ap_s_ang_upper_bottom: FloatVectorProperty(
        name="横の回転上限(末端)", size=3, subtype="EULER", default=(_rad(15.0), _rad(15.0), _rad(15.0)))
    ap_s_lin_lower_top: FloatVectorProperty(
        name="横の移動下限(根元)", size=3, subtype="XYZ", default=(0.0, -0.1, 0.0))
    ap_s_lin_upper_top: FloatVectorProperty(
        name="横の移動上限(根元)", size=3, subtype="XYZ", default=(0.0, 0.1, 0.0))
    ap_s_lin_lower_bottom: FloatVectorProperty(
        name="横の移動下限(末端)", size=3, subtype="XYZ", default=(0.0, -0.1, 0.0))
    ap_s_lin_upper_bottom: FloatVectorProperty(
        name="横の移動上限(末端)", size=3, subtype="XYZ", default=(0.0, 0.1, 0.0))
    ap_s_spring_lin_top: FloatVectorProperty(
        name="横のバネ移動(根元)", size=3, subtype="XYZ", min=0.0)
    ap_s_spring_lin_bottom: FloatVectorProperty(
        name="横のバネ移動(末端)", size=3, subtype="XYZ", min=0.0)
    ap_s_spring_ang_top: FloatVectorProperty(
        name="横のバネ回転(根元)", size=3, subtype="XYZ", min=0.0,
        default=(10.0, 10.0, 10.0))
    ap_s_spring_ang_bottom: FloatVectorProperty(
        name="横のバネ回転(末端)", size=3, subtype="XYZ", min=0.0,
        default=(10.0, 10.0, 10.0))
    # --- 斜めジョイント専用（根元→末端） ---
    ap_d_ang_lower_top: FloatVectorProperty(
        name="斜めの回転下限(根元)", size=3, subtype="EULER", default=(_rad(-15.0), _rad(-15.0), _rad(-15.0)),
        description="斜めジョイントの回転制限。MMD軸 (x, y=ねじり, z)。"
                    "縦とは別に持てるので、斜めだけ固くする/緩めるができる")
    ap_d_ang_upper_top: FloatVectorProperty(
        name="斜めの回転上限(根元)", size=3, subtype="EULER", default=(_rad(15.0), _rad(15.0), _rad(15.0)))
    ap_d_ang_lower_bottom: FloatVectorProperty(
        name="斜めの回転下限(末端)", size=3, subtype="EULER", default=(_rad(-15.0), _rad(-15.0), _rad(-15.0)))
    ap_d_ang_upper_bottom: FloatVectorProperty(
        name="斜めの回転上限(末端)", size=3, subtype="EULER", default=(_rad(15.0), _rad(15.0), _rad(15.0)))
    ap_d_lin_lower_top: FloatVectorProperty(
        name="斜めの移動下限(根元)", size=3, subtype="XYZ", default=(0.0, -0.1, 0.0))
    ap_d_lin_upper_top: FloatVectorProperty(
        name="斜めの移動上限(根元)", size=3, subtype="XYZ", default=(0.0, 0.1, 0.0))
    ap_d_lin_lower_bottom: FloatVectorProperty(
        name="斜めの移動下限(末端)", size=3, subtype="XYZ", default=(0.0, -0.1, 0.0))
    ap_d_lin_upper_bottom: FloatVectorProperty(
        name="斜めの移動上限(末端)", size=3, subtype="XYZ", default=(0.0, 0.1, 0.0))
    ap_d_spring_lin_top: FloatVectorProperty(
        name="斜めのバネ移動(根元)", size=3, subtype="XYZ", min=0.0)
    ap_d_spring_lin_bottom: FloatVectorProperty(
        name="斜めのバネ移動(末端)", size=3, subtype="XYZ", min=0.0)
    ap_d_spring_ang_top: FloatVectorProperty(
        name="斜めのバネ回転(根元)", size=3, subtype="XYZ", min=0.0,
        default=(10.0, 10.0, 10.0))
    ap_d_spring_ang_bottom: FloatVectorProperty(
        name="斜めのバネ回転(末端)", size=3, subtype="XYZ", min=0.0,
        default=(10.0, 10.0, 10.0))
    ap_grad_lin: BoolProperty(name="移動制限", default=True)
    ap_lin_lower_top: FloatVectorProperty(name="移動下限(根元)", size=3, subtype="XYZ", default=(0.0, 0.001, 0.0))
    ap_lin_upper_top: FloatVectorProperty(name="移動上限(根元)", size=3, subtype="XYZ", default=(0.0, 0.001, 0.0))
    ap_lin_lower_bottom: FloatVectorProperty(name="移動下限(末端)", size=3, subtype="XYZ", default=(0.0, 0.001, 0.0))
    ap_lin_upper_bottom: FloatVectorProperty(name="移動上限(末端)", size=3, subtype="XYZ", default=(0.0, 0.001, 0.0))
    ap_grad_spring: BoolProperty(name="バネ", default=False)
    ap_spring_lin_top: FloatVectorProperty(name="バネ移動(根元)", size=3, subtype="XYZ", min=0.0)
    ap_spring_lin_bottom: FloatVectorProperty(name="バネ移動(末端)", size=3, subtype="XYZ", min=0.0)
    ap_spring_ang_top: FloatVectorProperty(name="バネ回転(根元)", size=3, subtype="XYZ", min=0.0)
    ap_spring_ang_bottom: FloatVectorProperty(name="バネ回転(末端)", size=3, subtype="XYZ", min=0.0)
    ap_joint_edit: EnumProperty(
        name="編集する種類",
        description="グラデーションの数値を、縦・横・斜めのどれについて編集するか。"
                    "3種類それぞれ別の値を持つ",
        items=[("V", "縦", "同じ列の上下をつなぐジョイント"),
               ("S", "横", "隣の列の同じ段をつなぐジョイント"),
               ("D", "斜め", "隣の列のひとつ下の段をつなぐ筋交い")],
        default="V")
    ap_grad_scope: EnumProperty(
        name="適用範囲",
        items=[("GROUP", "選んでいるグループ", "一覧で選んでいるグループの剛体/ジョイント全部"
                                               "（選んでいなければ、選択中のプリセットで作ったもの全部）"),
               ("SELECTED", "選択中", "ビューで選択中の剛体/ジョイント")],
        default="GROUP")

    # --- グループ分け / 非衝突グループ（用途ごと） ---
    ap_mask_mode: EnumProperty(
        name="非衝突グループ",
        description="作った剛体の非衝突グループで、どの番号をオンにするか",
        items=[("SELF", "自分のグループのみ",
                "その剛体のグループ番号だけオンにする（3 で作った剛体なら 3 のみ）。"
                "同じグループどうしは当たらず、ほかのグループとは全部当たる。"
                "ただし表の「体」をオフにしたプリセット（初期設定では胸）は、"
                "体の基礎剛体の番号もオンにして、体とは当てない"),
               ("AUTO", "プリセットごとに自動",
                "プリセットの違う布どうしは当てない、布はガードだけに当てる、など"
                "プリセットと下の設定から相手を決めて、当てない番号を全部オンにする")],
        default="SELF")
    ap_grp_num_body: IntProperty(name="体(基礎)", default=1, min=1, max=16)
    ap_grp_self_body: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_body: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_hair: IntProperty(name="髪", default=2, min=1, max=16)
    ap_grp_self_hair: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_hair: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_skirt: IntProperty(name="スカート", default=3, min=1, max=16)
    ap_grp_self_skirt: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_skirt: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_sleeve: IntProperty(name="袖・裾", default=4, min=1, max=16)
    ap_grp_self_sleeve: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_sleeve: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_ribbon: IntProperty(name="紐・リボン", default=5, min=1, max=16)
    ap_grp_self_ribbon: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_ribbon: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_chain: IntProperty(name="チェーン", default=10, min=1, max=16)
    ap_grp_self_chain: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_chain: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_tail: IntProperty(name="尻尾", default=6, min=1, max=16)
    ap_grp_self_tail: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_tail: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_breast: IntProperty(name="胸", default=7, min=1, max=16)
    ap_grp_self_breast: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_breast: BoolProperty(
        name="体と衝突", default=False,
        description="胸の剛体は体の中に置くものなので、体の基礎剛体とは当てない")
    ap_grp_num_keep: IntProperty(name="形状キープ", default=16, min=1, max=16)
    ap_grp_self_keep: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_keep: BoolProperty(name="体と衝突", default=True)
    ap_grp_num_guard: IntProperty(name="布受け(ガード)", default=9, min=1, max=16)
    ap_grp_self_guard: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_guard: BoolProperty(name="体と衝突", default=False)
    ap_guard_rows: IntProperty(
        name="ガードの段数", default=0, min=0, max=8,
        description="1つの部位ボーンを何段のカプセルに分けてガードを置くか。"
                    "0 で自動（太さの2倍くらいの長さになる段数を選ぶ）。"
                    "太ももやすねのように細長い部位は分けたほうが体に沿う")
    ap_guard_cover_all: BoolProperty(
        name="布以外のメッシュも覆う", default=True,
        description="その範囲にある「物理の付いていないメッシュ」を全部、"
                    "いちばん近い部位ボーンの受けに含める。"
                    "切ると部位ボーンのウェイトが乗った所だけを覆う。"
                    "帯・袖・腰アクセのように別のボーンにぶら下がった衣装は、"
                    "切ったままだと受けから抜けて布がめり込む")
    ap_guard_reach: FloatProperty(
        name="覆う範囲(部位の太さ比)", default=1.6, min=1.0, max=4.0,
        description="その部位のウェイト半径の何倍までを受けに含めるか。"
                    "ブーツや帯のように体に沿った衣装は含めたいが、"
                    "袖のように脚の横へ垂れている別の布まで巻き込むと"
                    "半径が何倍にも膨れて使い物にならなくなる")
    ap_guard_split: FloatProperty(
        name="段を2本に分ける断面比", default=1.4, min=0.0, max=4.0,
        description="段の断面の長辺÷短辺がこの値を超えたら、広いほうの軸で"
                    "2本のカプセルに分ける。0 で分けない。"
                    "ブーツの張り出しのように片側へ広がった所を1本で包むと、"
                    "半径がその張り出しぶん太って体から浮く")
    ap_guard_gap: FloatProperty(
        name="布との隙間(身長比)", default=0.005, min=0.0, max=0.05,
        description="受けの表面を布剛体の内側面からどれだけ離すか（身長に対する割合。"
                    "0.005 ≒ 身長20で0.1）。布剛体は体の表面に貼り付いているので、"
                    "受けは皮膚のやや内側に置く。重なると再生した瞬間に震える")
    ap_guard_floor: FloatProperty(
        name="布を避けて縮める下限", default=0.5, min=0.1, max=1.0,
        description="受けが布剛体と重なっているとき、重ならなくなるまで半径を削る。"
                    "その下限（元の何倍まで）。静止状態で重なっていると再生した瞬間に"
                    "押し出しが起きて布が震える")
    ap_guard_shape: EnumProperty(
        name="ガードの形",
        items=[("CAPSULE", "カプセル", "ボーンに沿った丸い柱。長い部位向け"),
               ("SPHERE", "球", "ウェイト範囲を包む球。頭や短い部位向け")],
        default="CAPSULE",
        description="布受けガードの形。箱は角で布に段差が出るので使わない")
    ap_guard_scale: FloatProperty(
        name="ガードの太さ倍率", default=1.0, min=0.3, max=2.0,
        description="体のメッシュから測った太さの何倍でガードを作るか。"
                    "1より大きくすると布が体から浮く")
    ap_guard_huge_cross: FloatProperty(
        name="大きなガードが中心を越える割合", default=0.25, min=0.0, max=1.0, step=5, precision=2, subtype="FACTOR",
        description="「大きく作る」で、左右の部位（足など）のガードが体の中心面を越えてよい量（半径に対する割合）。"
                    "0 で越えない。大きくするほどガードは大きくなるが、足を上げたとき反対側の布まで持ち上がりやすい。"
                    "1 で制限なし")
    ap_guard_skin_reach: FloatProperty(
        name="肌ガードの範囲(身長比)", default=0.05, min=0.005, max=0.2, step=0.1, precision=3,
        description="肌に沿うガードで、布の剛体の面からどこまでの肌を覆うか（身長に対する割合）。"
                    "足を上げたときに布へ近づく肌まで含めるよう、太ももの太さくらいにする")
    ap_guard_cover_len: FloatProperty(
        name="区間の長さ(身長比)", default=0.04, min=0.005, max=0.2, step=0.1, precision=3,
        description="「布の当たる所を覆う」ガードを、ボーンに沿って何ずつに区切るか（身長に対する割合）。"
                    "短いほど肌の形に沿うが、剛体が増え、止まっているときの布の震えも増えた"
                    "（モデル A の前垂れで 0.025 → 震え 66〜77、0.04 → 39〜44、0.05 以上 → 93〜112）")
    ap_guard_cover_trim: BoolProperty(
        name="布の剛体の内側を肌の外まで下げる", default=False,
        description="「布の当たる所を覆う」と「選択範囲に足す」で、布の剛体がガード（肌ぴったり）に重なる所は、布の剛体の内側の面だけを外へ下げる。"
                    "外側の面は動かさない（厚みは肌の中に入っていた分だけ減り、中心はその半分だけ外へ動く）。"
                    "オフだと、ガードのほうを下げる（布の剛体は動かさない）。"
                    "オンにすると布の剛体の中心がボーンから離れ、ビューアで止まっているときの震えが 3〜10 倍に増えた（モデル A の前垂れ）ので、既定はオフ")
    ap_guard_cover_gap: FloatProperty(
        name="布とのすき間(身長比)", default=0.00025, min=0.0, max=0.01, step=0.01, precision=5,
        description="「布の当たる所を覆う」ガードと、布の剛体との間に残すすき間（身長に対する割合）")
    ap_guard_cover_sectors: IntProperty(
        name="周りの分け数", default=4, min=1, max=8,
        description="「布の当たる所を覆う」ガードを、区間ごとに周りの向きで何本に分けるか。1 本だと、布に当たる側を下げたとき横や後ろまで細くなる（モデル A の前垂れで、震えが 5000 を超えた）")
    ap_guard_cover_max: IntProperty(
        name="1 ボーンの上限", default=12, min=0, max=64,
        description="「布の当たる所を覆う」ガードを、1 ボーンにつき何個までにするか。0 で制限なし。"
                    "同じ番号の布（前垂れと後ろ裾など）は、同じガードを一緒に使う。"
                    "上限に収まるよう、布の近くだけを「区間 × 周りの向き」で大きめに区切る。"
                    "既定の 12 は、モデル A の前垂れ＋後ろ裾で、ビューアで止めたときの交差した面がいちばん少なかった値"
                    "（5 → 約 435、8 → 395、12 → 275、16 → 311、24 → 310、制限なし → 322）。"
                    "5 個だと太もものガードが粗くなり、布を支えきれない")
    ap_guard_cover_far: FloatProperty(
        name="部位から離れてよい距離(身長比)", default=0.2, min=0.0, max=1.0, step=1, precision=2,
        description="「布の当たる所を覆う」で、部位のボーンからこれより遠い頂点は包まない（身長に対する割合）。0 で制限なし。"
                    "頭のウェイトだけで付いた三つ編みや髪飾りが腰の高さまで垂れていると、そこに頭のガードができてしまうのを防ぐ")
    ap_guard_cover_body_tol: FloatProperty(
        name="体から離れてよい距離(身長比)", default=0.04, min=0.0, max=0.5, step=1, precision=3,
        description="「布の当たる所を覆う」で、その部位の体の基礎剛体の面からこれより外にある頂点は包まない（身長に対する割合）。0 で制限なし。"
                    "腰から下がる飾りや背中のリボンのような、物理の無い小物を「体」として包んでしまうのを防ぐ。"
                    "体の基礎剛体が無い部位には効かない。"
                    "既定の 0.04 は、モデル A でビューアの静止の交差した面がいちばん少なかった値"
                    "（制限なし → 305、0.02 → 411、0.04 → 260、0.07 → 260。0.07 では背中のリボンを包むガードが戻る）")
    ap_guard_cover_scale: FloatProperty(
        name="太さの倍率", default=1.3, min=0.5, max=2.0, step=5, precision=2,
        description="「布の当たる所を覆う」ガードの太さを、肌の何倍にするか。"
                    "1 より大きくすると、布が肌に届く前にガードへ当たる（VRMSpringBoneTool の「手足の太さより少し大きく」と同じ考え方）。"
                    "止まっているとき布の剛体に重なる所は、これまでどおり布の側だけ下げる。"
                    "既定の 1.3 は、モデル A の前垂れで足との交差がいちばん少なかった値（1.0 → 4646、1.15 → 3251、1.3 → 2726）")
    ap_guard_cover_rows: BoolProperty(
        name="体と同じ並べ方", default=False,
        description="「布の当たる所を覆う」ガードを、ボーンに沿って輪切りに並べる（周りの向きでは分けない）。"
                    "体のコライダーを関節に沿って並べる作り方と同じ")
    ap_guard_wall_scale: FloatProperty(
        name="壁の大きさ(太さ比)", default=2.5, min=1.0, max=10.0, step=10, precision=2,
        description="「片側の壁で覆う」ガードの半径を、その部位の太さの何倍にするか。"
                    "大きいほど当たる面が平らになり、布が左右へ逃げにくい。1 で肌と同じ太さ")
    ap_guard_wall_span: FloatProperty(
        name="壁 1 枚の向きの幅(度)", default=100.0, min=30.0, max=360.0, step=100, precision=0,
        description="「片側の壁で覆う」で、布が体を囲む向きの広がりがこれを超えるとき、壁を複数に分ける")
    ap_guard_cover_friction: FloatProperty(
        name="ガードの摩擦", default=0.0, min=0.0, max=1.0,
        description="「布の当たる所を覆う」ガードの摩擦。布が触れたまま滑れるよう、既定は 0")
    ap_guard_cover_keep: FloatProperty(
        name="残す厚み", default=0.3, min=0.05, max=1.0,
        description="内側の面を下げるとき、布の剛体の厚みを元の何割まで残すか")
    ap_guard_skin_spacing: FloatProperty(
        name="肌ガードの間隔(身長比)", default=0.015, min=0.003, max=0.1, step=0.1, precision=3,
        description="肌に沿うガードの球を置く間隔（身長に対する割合）。小さいほど肌にぴったり沿うが、剛体が増える")
    ap_guard_own_only: BoolProperty(
        name="ガードは受け持つグループとだけ当てる", default=True,
        description="布ガードの非衝突グループを、受け持つ布のグループ番号だけオフにして作る。"
                    "髪や尻尾など、ほかのグループはそのガードをすり抜ける。"
                    "オフにすると、ガード用の番号だけオン＝ほかのグループ全部と当たる。"
                    "非衝突グループが「自分のグループのみ」のときに効く"
                    "（「プリセットごとに自動」では、いつも受け持つ布とだけ当てる）")
    ap_guard_only: BoolProperty(
        name="布は体に当てずガードだけに当てる", default=True,
        description="その布の衝突相手をガード剛体だけに絞る。"
                    "手付けモデルの服すそはこの作りで、体の細かい剛体に"
                    "引っかからないぶん動きが素直になる。"
                    "非衝突グループが「プリセットごとに自動」のときだけ効く")
    ap_grp_num_other: IntProperty(name="その他", default=8, min=1, max=16)
    ap_grp_self_other: BoolProperty(name="自己衝突", default=False)
    ap_grp_body_other: BoolProperty(name="体と衝突", default=True)

    # --- 貫通回避（位置・大きさの自動調整） ---
    ap_margin: FloatProperty(
        name="隙間", default=0.002, min=0.0, max=0.1, precision=4,
        description="剛体同士に残す隙間。接していてもポリゴンが貫通しないようにするための余裕")
    ap_pen_pass: IntProperty(
        name="繰り返し回数", default=8, min=1, max=40,
        description="重なりを直す処理を何回繰り返すか")
    ap_pen_move: BoolProperty(
        name="位置を動かす", default=True,
        description="重なっている剛体を離す（ボーン追従の基礎剛体は動かさない）")
    ap_pen_shrink: BoolProperty(
        name="大きさを縮める", default=True,
        description="重なっている剛体を細らせる")
    ap_pen_min_size: FloatProperty(
        name="最小サイズ", default=0.004, min=0.0005, max=0.1, precision=4,
        description="縮めるときにこれ以下にはしない")
    ap_pen_keep_length: BoolProperty(
        name="長さは変えない", default=True,
        description="貫通を直すとき、ボーンに沿った長さ（箱の縦・カプセルの胴）は"
                    "削らず、太さだけで調整する。剛体の長さがボーン長からズレないため")
    ap_pen_vs_mesh: BoolProperty(
        name="体のメッシュにも食い込まない", default=True,
        description="剛体どうしだけでなく、肌やズボンなど体のメッシュへ"
                    "布の剛体（板の剛体と、スカート・袖裾）が入り込んでいないかも見て、入っていたら厚みを詰める。"
                    "髪・尻尾・胸などは対象外（根元が体のメッシュを含むのは普通なので）。"
                    "体の剛体を細らせたあと、実際の服の中に布が埋まったままになるのを防ぐ。"
                    "基礎剛体の「物理のあるメッシュに触れない」がオンのときは働かない（布の厚みを減らさないため）")
    ap_pen_mesh_allow: IntProperty(
        name="許容する頂点数", default=0, min=0, max=500,
        description="体のメッシュの頂点がこの数までなら剛体の中にあってもよいとする。"
                    "0 なら1点も入れない")
    ap_pen_keep_depth: BoolProperty(
        name="厚みを保って動かす", default=False,
        description="重なりを直すとき、物理剛体はまず位置を動かして直し、厚み（大きさ）は減らさない。"
                    "厚みを減らすのは、別のグループの剛体 2 つに反対側から挟まれていて、動かしても逃げ場が無い物理剛体だけ。"
                    "体のメッシュへの食い込みも、厚みを詰めずに外へ動かして直す。"
                    "厚みが無いほど、足などが布の剛体の間を抜けやすい。"
                    "動かすのは外向き（板の厚みの向き）にだけで、ボーンの長さの半分まで（「動かせる距離」のほうが大きければそちら）")
    ap_pen_push_out: BoolProperty(
        name="物理を外へ出す", default=True,
        description="体の基礎剛体に食い込んだ物理剛体を、体から離れる向き（板は厚みの外向き）へ動かして直す。"
                    "体の基礎剛体は細らせず、動かさない。動かせるのは、ボーンに合わせて置いた位置からボーン長の半分まで。"
                    "それで足りない分だけ、物理剛体を細らせる。"
                    "オフにすると前の動き（体の基礎剛体を細らせて引っ込める）")
    ap_pen_body_adjust: BoolProperty(
        name="体の基礎剛体も調整する", default=True,
        description="体の基礎剛体と物理剛体が食い込んでいるとき、物理剛体だけでなく"
                    "体の基礎剛体も細らせて直す。オフだと体はいっさい触らず、物理剛体だけを細くする。"
                    "物理剛体だけでは下限（残す割合）に当たって直しきれない食い込みが残りやすい。"
                    "体を細らせすぎると服のメッシュより内側になるので、プレビューで確かめること")
    ap_pen_body_move: BoolProperty(
        name="体は当たる側だけ引っ込める", default=True,
        description="体の基礎剛体（球・カプセル）を細らせるとき、細らせた分だけ位置を反対側へずらす。"
                    "当たっている側の面だけが下がり、反対側の面は元の位置のまま残る。"
                    "同じ食い込みを、半分の細らせ方で直せる。"
                    "オフにすると位置は変えず、太さだけで直す")
    ap_pen_body_ratio: FloatProperty(
        name="体が受け持つ割合", default=0.5, min=0.05, max=1.0,
        description="体の基礎剛体と物理剛体が食い込んでいるとき、削る量のうち体のほうが受け持つ割合。"
                    "0.5 なら半分ずつ。片方が下限に当たったら、残りはもう片方が受け持つ")
    ap_pen_body_keep: FloatProperty(
        name="体を残す割合", default=0.3, min=0.1, max=1.0,
        description="体の基礎剛体を細らせるとき、最初の太さの何割を必ず残すか。"
                    "0.3 なら最初の3割より細くはしない（何度実行しても、最初の太さから数える）。"
                    "上着のように体から離れた服のウェイトが乗った腕や肩は、基礎剛体が服ごと包む太さに"
                    "なっているので、半分以下まで細らせないと直らないことがある")
    ap_pen_symmetrize: BoolProperty(
        name="左右の大きさを揃える", default=True,
        description="調整で体の基礎剛体を細らせたとき、左右で対になっている相手（左肩と右肩、"
                    "肩_L と 肩_R など）も同じ大きさへ揃える。片側だけ削れて左右非対称になるのを防ぐ")
    ap_pen_max_move: FloatProperty(
        name="動かせる距離", default=0.0, min=0.0, max=2.0,
        description="貫通を直すとき、剛体を元の位置からどこまで動かしてよいかを"
                    "ボーン長に対する割合で指定する。"
                    "既定の 0 は位置をまったく変えず、大きさだけで直す"
                    "（剛体がボーンからズレないので、ボーンに追従させる物理向き）。"
                    "上げると大きさを保ちやすくなる代わりにボーンから離れていく")
    ap_pen_keep_ratio: FloatProperty(
        name="残す割合", default=0.5, min=0.0, max=1.0,
        description="縮めるとき、最初の大きさの何割を必ず残すか。"
                    "0.5なら半分より小さくはしない（削りすぎ防止）。"
                    "何度実行しても、最初に作ったときの大きさから数える")
    ap_pen_skip_jointed: BoolProperty(
        name="つながった組は見逃す", default=True,
        description="ジョイントでつながっている物理剛体どうしの食い込みは直さない。"
                    "連鎖の隣り合う剛体は布に隙間を作らないよう元々重ねて作るもので、"
                    "実モデルでも中心間距離の1.7〜1.9倍の長さがある。"
                    "ぶら下げ先の体の基礎剛体との重なりは、衝突する設定なら震えの原因になるので直す")
    ap_pen_root_deep: FloatProperty(
        name="根元を埋没とみなす割合", default=0.5, min=0.05, max=1.0,
        description="連鎖の根元が体の剛体にどれだけ埋まっていたら「直すべき食い込み」と"
                    "みなすか。根元の頂点のうちこの割合以上が体の剛体の中にあると、"
                    "見逃さずに位置と大きさを直す。"
                    "スカーフのように体の前へ回り込む物理が胴の剛体に飲まれるのを防ぐ")
    ap_pen_skip_root: BoolProperty(
        name="根元は見逃す", default=False,
        description="連鎖の根元（段0）が体の基礎剛体へ浅くめり込んでいるのを直さない。"
                    "オフなら、ぶら下げ先の剛体も含めて、重なり検出で赤く出る組をすべて直す。"
                    "オンにすると、根元の重なりは赤く出たまま残る。"
                    "スカーフのように体の前へ回り込む物理が胴へ埋まったままになることもある")
    ap_pen_scope: EnumProperty(
        name="対象",
        items=[("GROUP", "選んでいるグループ", "一覧で選んでいるグループの剛体と、その衝突相手との貫通を直す"
                                               "（グループを選んでいなければ、このアドオンで作った物理すべて）"),
               ("TAGGED", "自動生成した全部", "このアドオンで作った剛体すべて"),
               ("SELECTED", "選択中", "ビューで選択中の剛体"),
               ("ALL", "モデル全部", "モデルの全剛体")],
        default="GROUP")

    # --- 体の基礎剛体 ---
    ap_body_overwrite: BoolProperty(
        name="既存を作り直す", default=False,
        description="同じボーンに既に剛体があるとき、消してから作り直す（オフなら飛ばす）")
    ap_body_scale: FloatProperty(
        name="太さ倍率", default=1.0, min=0.05, max=4.0,
        description="部位ごとの実測倍率にさらに掛ける倍率。"
                    "全体を細く／太くしたいときだけ 1.0 から動かす")
    ap_body_torso_sideways: BoolProperty(
        name="胴は横向きカプセル", default=False,
        description="上半身・上半身2・下半身のカプセルを左右方向に寝かせて積む（手置きの参考と同じ）。"
                    "オフならボーンに沿った縦向きのカプセルにする。"
                    "「胴は左右2つで覆う」がオンなら左右2本（太さは奥行きの半分）、"
                    "オフなら幅と奥行きを包む1本")
    ap_body_torso_pair: BoolProperty(
        name="胴は左右2つで覆う", default=True,
        description="胴を縦向きで作るとき、左上半身2／右上半身2 のように左右対称な"
                    "カプセルを2本並べて胴ぜんたいを覆う。"
                    "1本だと体の幅か奥行きのどちらかしか合わないため。"
                    "「胴は横向きカプセル」がオンのときは使わない")
    ap_body_torso_quad: BoolProperty(
        name="胴は前後にも分ける", default=True,
        description="胴の左右2本を、さらに前後に分けた4本で作る"
                    "（左前上半身2／左後上半身2／右前上半身2／右後上半身2）。"
                    "2本だと太さが奥行きで決まり、段ごとの厚みの差が段になって残る。"
                    "4本なら幅と奥行きを別々に合わせられ、境目で前後の面もそろう。"
                    "前だけ・後ろだけの手直しもしやすい。"
                    "「胴は左右2つで覆う」がオンのときだけ使う")
    ap_body_torso_smooth: BoolProperty(
        name="胴の境目をなめらかに", default=True,
        description="上半身2・上半身・下半身の境目にくびれや段ができないようにつなぐ。"
                    "境目側は円筒を関節まで延ばして丸い端を隣の段に埋め、"
                    "境目での幅と中心を上下の段でそろえる（カプセルが少し傾く）。"
                    "オフなら段ごとに別々のカプセルを置く。"
                    "「胴は横向きカプセル」がオンのときは使わない")
    ap_body_head_cover: FloatProperty(
        name="顔の覆い率", default=0.9, min=0.1, max=1.0,
        description="頭剛体の球が顔のメッシュを何割くらい覆うか。"
                    "中心は顔側（前半分）の重心に置くので、後頭部の髪には寄らない")
    ap_body_head_core: BoolProperty(
        name="頭は内側の面だけ包む", default=True,
        description="頭の球を、方向ごとにいちばん内側にある面（顔・頭皮）を包む大きさにする。"
                    "フード・帽子・静止した髪の外殻は含めない。"
                    "オフだと頭ボーンのウェイトが乗った全部を包む")
    ap_body_head_avoid_hair: BoolProperty(
        name="髪の付け根は避ける", default=True,
        description="頭剛体が、頭にぶら下がる髪などの連鎖の根元ボーンを飲み込まない"
                    "ところで止める。髪物理が頭剛体に押し出されるのを防ぐ。"
                    "髪が頭に貼り付いているモデルでは顔を覆いきれなくなるので、"
                    "そのときはオフにする")
    ap_body_head_fwd: FloatProperty(
        name="頭を前へ", default=0.06, min=-0.5, max=0.8,
        description="頭剛体の中心を、頭メッシュの重心から顔側へずらす量（奥行きに対する割合）。"
                    "大きくすると顔を覆えるが、前髪のボーンに食い込みやすくなる")
    ap_body_head_down: FloatProperty(
        name="頭を下へ", default=0.10, min=-0.5, max=0.8,
        description="頭剛体の中心を、頭メッシュの重心から下へずらす量（高さに対する割合）")
    ap_body_head_hair_margin: FloatProperty(
        name="髪への食い込み許容", default=0.39, min=0.0, max=1.0,
        description="頭剛体が髪ボーンへどこまで食い込んでよいかを、髪ボーン長に対する"
                    "割合で指定する。髪の剛体は根元が頭に埋まるのが普通なので、"
                    "0 にすると頭が小さくなりすぎる。"
                    "既定0.35は実モデルで測った髪の太さ/骨長の中央値")
    ap_body_enclose: BoolProperty(
        name="メッシュを包む太さにする", default=True,
        description="腕・脚・首などの剛体を、そのボーンのメッシュが中に収まる太さにする。"
                    "他モデルの寸法に合わせた倍率だと体より細くなり、"
                    "スカートが剛体をすり抜けて服のメッシュへ刺さってしまうため。"
                    "長さはボーン長のまま変えない")
    ap_body_enclose_ratio: FloatProperty(
        name="包む割合", default=0.95, min=0.5, max=1.0,
        description="メッシュ頂点の何割が剛体の中に入るようにするか。"
                    "1.0 にすると飛び出した頂点1つに引っぱられて太くなりすぎることがある")
    ap_body_inner_mesh: BoolProperty(
        name="手足は内側のメッシュで測る", default=True,
        description="腕・脚の基礎剛体の太さを、ボーンにいちばん近いメッシュ（肌）を基準に測る。"
                    "腕のボーンに袖や飾りが直接ウェイトされているモデルで、袖の広がりまで包んで"
                    "基礎剛体が何倍にも太くなるのを防ぐ。"
                    "基準のメッシュより 1.6 倍以上外に広がるメッシュを計測から外す")
    ap_body_arm_bone_len: BoolProperty(
        name="腕の長さはボーン長", default=True,
        description="腕・ひじの基礎剛体の長さ（カプセルの胴）をボーンの長さに合わせ、ボーンの中点に置く。"
                    "オフにすると、メッシュの広がりから長さを決める")
    ap_body_limb_pair: BoolProperty(
        name="手足も断面に応じて2本に分ける", default=True,
        description="太ももなど断面が楕円の部位を、太いほうの軸に沿って2本に分ける。"
                    "1本だと太いほうに合わせるしかなく、細い側へはみ出して"
                    "スカートを押しのけてしまうため")
    ap_body_limb_split_min: FloatProperty(
        name="分ける断面比", default=1.15, min=1.0, max=3.0,
        description="断面の長辺÷短辺がこの値以上のときだけ2本に分ける。"
                    "丸い断面を分けても太さはほとんど変わらず、"
                    "剛体の数と当たり判定の組だけが増えるので1本のままにする")
    ap_body_cage: BoolProperty(
        name="ケージ（ポリゴンに沿わせる）", default=True,
        description="体の剛体を、その部位のポリゴンを全部包む最小の大きさで作る。"
                    "分位で切らないので、メッシュが剛体から飛び出さず、"
                    "表面からうっすら外へ出た「ケージ」になる")
    ap_cage_margin: FloatProperty(
        name="ケージの余裕", default=0.03, min=0.0, max=0.5,
        description="ポリゴンの外側へどれだけ出すか（半径に対する割合）。"
                    "0 でぴったり、0.03 で3%ぶん外側")
    ap_cage_quantile: FloatProperty(
        name="包む割合", default=0.95, min=0.5, max=1.0,
        description="体のケージに入れる頂点の割合（分位）。1.0 で全頂点を包む。"
                    "ベルトの小物やコートの脇が胴のウェイトに乗っているモデルでは、"
                    "全部包むと胴が倍の幅になる。手置きの参考モデルはおおむね"
                    "9割の頂点が入る大きさ。布ガードはこの設定に関係なく全部包む")
    ap_body_avoid_phys: BoolProperty(
        name="物理のあるメッシュに触れない", default=True,
        description="体の基礎剛体を、物理が設定されている（設定される）メッシュ（スカート・布・髪など、物理ボーンのウェイトが付いた頂点）に"
                    "触れない大きさと位置にする。布が体のすぐ外にある所では、布のある側の面だけが下がるように、"
                    "中心を反対側へ寄せて細くする（長さと向きは変えない）。"
                    "基礎剛体と布の剛体が最初から重なっていると、物理が震える。"
                    "あわせて、布の板の厚みも「離す距離」までに収める")
    ap_body_avoid_clear: FloatProperty(
        name="離す距離(身長比)", default=0.001, min=0.0, max=0.05, step=0.1, precision=4,
        description="基礎剛体を、物理のあるメッシュからどれだけ離すか（身長に対する割合）。"
                    "布の板の厚みの半分は、この距離より少し小さい値までになる")
    ap_cage_clear: FloatProperty(
        name="物理ボーンから離す距離(身長比)", default=0.015, min=0.0, max=0.1,
        description="髪・スカート・袖などの物理ボーンからこの距離以内の頂点は、"
                    "体のケージに含めない。身長に対する割合（0.015 ≒ 身長20で0.3）。"
                    "含めると剛体がそこまで膨らんで物理ボーンを飲み込み、"
                    "物理剛体が体剛体の中から始まって暴れる")
    ap_cage_floor: FloatProperty(
        name="避けるために縮める下限", default=0.85, min=0.2, max=1.0,
        description="物理ボーンを外へ出すために半径を削るときの下限（元の何倍まで）。"
                    "それでも中に残るボーンは体のメッシュの内側から生えているので、"
                    "剛体側では避けようがない。件数を結果に出す")
    ap_body_limb_rows: IntProperty(
        name="脚の剛体の段数", default=1, min=1, max=6,
        description="足・ひざの剛体を、ボーンの長さ方向に何段へ分けて作るか。"
                    "太ももは付け根が太く膝側が細いので、1本だと太いほうに合わせる"
                    "ことになり裾を押しのける。段に分ければ脚の形に沿い、"
                    "1本ずつ手で微調整もしやすい")
    ap_body_leg_split: BoolProperty(
        name="脚を前後に分ける", default=False,
        description="断面が丸くても脚の剛体を前後2本にする。"
                    "前だけ縮める・後ろだけ下げるといった手直しをしやすくするため。"
                    "外側の面は動かないよう、ずらした分だけ半径を縮める")
    ap_body_leg_split_gap: FloatProperty(
        name="前後のずらし量", default=0.15, min=0.0, max=0.9,
        description="前後に分けるとき、半径の何割だけ前後へずらすか。"
                    "太さは1本のときのままなので、ずらした分だけ前後へ膨らむ。"
                    "大きいほど前後を別々に動かしやすいが、裾に当たりやすくなる")
    ap_body_torso_shape: EnumProperty(
        name="胴の形",
        items=[("CAPSULE", "カプセル", "1部位につき左右1組。ボーン区間にちょうど収まる長さにする"),
               ("BOX", "箱", "段に分けて積む。段差は小さいが角が立つ")],
        default="CAPSULE")
    ap_body_torso_rows: IntProperty(
        name="胴の段数", default=2, min=1, max=8,
        description="胴の各部位（上半身・上半身2・下半身）を縦に何段へ分けるか。"
                    "段ごとにその高さのメッシュから太さを測るので、"
                    "体のくびれに沿ってシルエットの段差が小さくなる。"
                    "カプセルは段に切ると球に潰れるので1段扱いになる")
    ap_body_center_x: BoolProperty(
        name="胴は左右中央へ", default=True,
        description="横向きカプセルの中心をX=0へ寄せる（左右非対称なウェイトで"
                    "胴の剛体が片寄るのを防ぐ）")
    ap_body_min_verts: IntProperty(
        name="最低ウェイト頂点数", default=20, min=0, max=10000,
        description="そのボーンに属する頂点がこれ未満なら、ウェイトを見ずに"
                    "ボーンの周りのメッシュを直接拾って太さを測る。"
                    "肩のようにウェイトが別のボーン(上半身2 や 肩+)へ塗られていて"
                    "剛体が極端に細くなるモデルの対策")
    ap_body_joint_spheres: BoolProperty(
        name="ひじ・ひざに関節の球を置く", default=True,
        description="ひじ・ひざのボーン位置（関節）に球の剛体を足す。"
                    "前腕・すねのカプセルはボーン全体を覆い、関節は球で埋める。"
                    "半径は関節まわりの輪切りのメッシュを包む大きさ"
                    "（参考モデルではカプセルより1〜2割大きい）")
    ap_body_include_children: BoolProperty(
        name="子ボーンのウェイトも含める", default=False,
        description="そのボーンの子（別の基礎剛体になるボーンは除く）のウェイトまで含めて太さを測る。"
                    "髪や装飾のボーンまで巻き込んで太りすぎることがあるので既定はオフ")


classes = (
    MMDPBE_Item,
    MMDPBE_ConItem,
    MMDPBE_InvItem,
    MMDPBE_BoneItem,
    MMDPBE_MorphItem,
    MMDPBE_MatItem,
    MMDPBE_ValItem,
    MMDPBE_UserGrp,
    MMDPBE_Settings,
)


# 自動物理タブの折りたたみは、一度に 1 つだけ開く（4.276.0、ユーザー指示 2026-11-28「詳細設定をできるだけコンパクトに」）
_UI_OPEN = ("ui_open_body", "ui_open_shape", "ui_open_joint", "ui_open_grad", "ui_open_group", "ui_open_pen", "ui_open_tools")


def _ui_accordion(self, prop):
    if not getattr(self, prop, False):
        return
    for p in _UI_OPEN:
        if p != prop and getattr(self, p, False):
            setattr(self, p, False)
