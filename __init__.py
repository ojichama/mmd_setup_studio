# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - package init module

bl_info = {
    "name": "MMD Setup Studio",
    "author": "generated for user",
    "version": (4, 57, 0),
    "blender": (4, 2, 0),
    "location": "3D View > サイドバー(Nキー) > MMD物理",
    "description": "MMD剛体/ジョイントの物理設定をチェックボックスで複数選択して一括変更",
    "category": "Object",
}

import bpy
from . import (utils, autophys, properties, ui, ops_list, ops_physics, ops_io,
               ops_sdef, ops_validate, ops_preview, ops_autophys, fast_pmx, ops_semistd,
               ops_ap_presets, ops_ap_frames, ops_jrange, ops_autobone, ops_ikskirt, dev_reload, ap_live, weight_color, sel_only, body_fit)

_MODULES = (properties, fast_pmx, ops_preview, ops_list, ops_physics, ops_io,
            ops_sdef, ops_autophys, ops_ap_presets, ops_semistd, ops_ap_frames, ops_autobone, ops_ikskirt, ui,
            ops_jrange, ops_validate, sel_only, body_fit)   # ops_jrange のパネルは ui の PMXE風エディタの子なので、ui より後


def register():
    # ボタン操作のあと、プレビューが起動していれば自動で更新する（登録の前に execute を包む）
    try:
        ops_preview._install_auto_update(_MODULES)
    except Exception:
        pass
    # 剛体を作る・置き直す操作は、物理の開始フレームで動かす（ほかのフレームでは、ずれた所に置かれて落ちる）
    try:
        utils._install_start_frame(_MODULES)
    except Exception:
        pass
    # ほかの項目も書き換えたボタンのあとは、ライブ一括編集でアクティブの値を写さない
    try:
        utils._install_le_guard(_MODULES)
    except Exception:
        pass
    for m in _MODULES:
        for c in m.classes:
            # 起動中アドオンへの上書きインストール対策: 古い登録が残っていれば解除してから登録
            try:
                bpy.utils.register_class(c)
            except Exception:
                try:
                    bpy.utils.unregister_class(getattr(bpy.types, c.__name__, c))
                except Exception:
                    pass
                bpy.utils.register_class(c)
    bpy.types.Scene.mmd_pbe = bpy.props.PointerProperty(type=properties.MMDPBE_Settings)
    utils._ensure_live_timer()
    utils._le_undo_handlers(True)
    if utils._on_load_post_ensure_timer not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(utils._on_load_post_ensure_timer)
    utils._build_group_icons()
    utils._build_cat_icons()
    ops_preview._ensure_selection_timer()
    # プリファレンスの「ビューア」が空なら、同梱のビューアの場所を入れる（登録が終わってから）
    if not bpy.app.timers.is_registered(ops_preview.fill_viewer_setting):
        bpy.app.timers.register(ops_preview.fill_viewer_setting, first_interval=0.2, persistent=True)
    ops_jrange._jr_register()           # ジョイントの動く範囲の描画
    ops_autobone._ab_register()         # ケージの表示と、制御点でケージを動かす処理
    ops_physics._bdw_register()         # 通常のボーン削除でも、ウェイトを親へ統合する
    ap_live.start()                     # 編集中のグループへ、変えた設定をすぐ反映する
    weight_color.register()             # ウェイトの色表示（オンのままなら描き続ける）
    sel_only.register()                 # ツールヘッダーの「剛体」「ジョイント」（その種類だけ選ぶ）
    # ファイルが更新されたら自動で読み込み直す（失敗しても、アドオン本体の登録は止めない）
    try:
        dev_reload.start()
    except Exception:
        import traceback
        traceback.print_exc()


def unregister():
    try:
        dev_reload.stop()
    except Exception:
        pass
    try:
        ap_live.stop()
    except Exception:
        pass
    try:
        weight_color.unregister()
    except Exception:
        pass
    try:
        sel_only.unregister()
    except Exception:
        pass
    try:
        ops_jrange._jr_unregister()
    except Exception:
        pass
    try:
        ops_autobone._ab_unregister()
    except Exception:
        pass
    try:
        ops_physics._bdw_unregister()
    except Exception:
        pass
    try:
        utils._le_undo_handlers(False)
    except Exception:
        pass
    utils._free_group_icons()
    utils._free_cat_icons()
    try:
        if utils._on_load_post_ensure_timer in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(utils._on_load_post_ensure_timer)
    except Exception:
        pass
    for _t in (utils._live_timer, utils._overlap_timer, ops_preview._selection_watch, ops_preview._mesh_watch):
        try:
            if bpy.app.timers.is_registered(_t):
                bpy.app.timers.unregister(_t)
        except Exception:
            pass
    try:
        del bpy.types.Scene.mmd_pbe
    except Exception:
        pass
    for m in reversed(_MODULES):
        for c in reversed(m.classes):
            try:
                bpy.utils.unregister_class(c)
            except Exception:
                pass


if __name__ == "__main__":
    register()
