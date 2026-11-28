# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_preview module



import bpy
import json
import os
import shutil
import subprocess
import time
from bpy.props import (BoolProperty, EnumProperty, FloatProperty,
                       IntProperty, StringProperty)
from bpy.types import AddonPreferences, Operator
from . import fast_pmx
from . import fx_shader
from . import preview_clean
from . import viewer_path
from .utils import *


# 起動したビューアの記録は、アドオンの外に置いた入れ物へも写しておく。
# アドオンを更新・再読み込みするとこのモジュールの変数は消えるが、ビューアは動き続けている。
# 記録を失うと「起動していない」と判断して、もう1つ起動してしまう。
import sys as _sys
import types as _types

_RT = _sys.modules.get("_mmd_pbe_runtime")
if _RT is None:
    _RT = _types.ModuleType("_mmd_pbe_runtime")
    _sys.modules["_mmd_pbe_runtime"] = _RT

# このアドオンから起動したビューアのプロセス。再起動・終了の対象。
_viewer_proc = getattr(_RT, "viewer_proc", None)
# 起動時に渡した MIKUDANCESTUDIO_* の内容。設定が変わったら渡し直す必要がある。
_viewer_env_used = getattr(_RT, "viewer_env_used", {})


def _viewer_remember():
    _RT.viewer_proc = _viewer_proc
    _RT.viewer_env_used = _viewer_env_used


def _viewer_alive():
    return _viewer_proc is not None and _viewer_proc.poll() is None


_exe_seen = {"t": 0.0, "exe": "", "ok": False}


def _exe_running(exe_path):
    """その実行ファイルのプロセスが動いているか（Windows は API、Mac・Linux は ps で調べる）。
    このアドオンの記録に無いビューア（再読み込み前に起動したもの、手で起動したもの）を見つけるために使う。"""
    if not exe_path:
        return False
    if os.name != "nt":
        now = time.time()
        if _exe_seen["exe"] == exe_path and now - _exe_seen["t"] < 1.5:
            return _exe_seen["ok"]
        ok = viewer_path.running(exe_path)
        _exe_seen.update(t=now, exe=exe_path, ok=ok)
        return ok
    now = time.time()
    if _exe_seen["exe"] == exe_path and now - _exe_seen["t"] < 1.5:
        return _exe_seen["ok"]
    ok = False
    try:
        import ctypes
        from ctypes import wintypes
        psapi = ctypes.WinDLL("psapi")
        k32 = ctypes.WinDLL("kernel32")
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                   ctypes.POINTER(wintypes.DWORD)]
        arr = (wintypes.DWORD * 8192)()
        needed = wintypes.DWORD()
        if psapi.EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(needed)):
            want = os.path.normcase(os.path.normpath(exe_path))
            buf = ctypes.create_unicode_buffer(2048)
            for i in range(needed.value // ctypes.sizeof(wintypes.DWORD)):
                h = k32.OpenProcess(0x1000, False, arr[i])      # PROCESS_QUERY_LIMITED_INFORMATION
                if not h:
                    continue
                try:
                    size = wintypes.DWORD(2048)
                    if (k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
                            and os.path.normcase(os.path.normpath(buf.value)) == want):
                        ok = True
                        break
                finally:
                    k32.CloseHandle(h)
    except Exception:
        ok = False
    _exe_seen.update(t=now, exe=exe_path, ok=ok)
    return ok


def _viewer_running(prefs):
    """ビューアが起動しているか。このアドオンから起動したもののほか、設定の exe が動いていればそう扱う。"""
    if _viewer_alive():
        return True
    exe = viewer_path.resolve(_viewer_setting(prefs)) if prefs is not None else ""
    # 同梱のビューアは、アドオンの外へ写した方が動いている
    exe = viewer_path.run_copy(exe, _ADDON_DIR, viewer_path.default_cache_root(), make=False)
    return _exe_running(exe) if exe else False


_ADDON_DIR = os.path.dirname(os.path.abspath(__file__))


def _viewer_setting(prefs):
    """設定のビューアの場所。空なら、配布 zip に同梱した viewer/ のビューア。"""
    given = bpy.path.abspath(prefs.viewer_exe) if prefs.viewer_exe else ""
    return viewer_path.pick(given, os.path.dirname(os.path.abspath(__file__)))


def fill_viewer_setting():
    """プリファレンスの「ビューア」が空か、もう無い場所を指しているとき、同梱のビューアの場所を入れる。
    空のままでも同梱のビューアで起動はできるが、欄が空だと設定されていないように見えるため。
    手で選んだ場所（いまある場所）は変えない。登録のあとにタイマーで 1 回だけ呼ぶ。"""
    try:
        prefs = bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None
    bundled = viewer_path.pick("", os.path.dirname(os.path.abspath(__file__)))
    if not bundled:
        return None  # 同梱のビューアが無い（開発用のフォルダなど）
    given = bpy.path.abspath(prefs.viewer_exe) if prefs.viewer_exe else ""
    if given and os.path.exists(given):
        return None
    prefs.viewer_exe = bundled
    return None


# ---------------------------------------------------------------------
# ボタン操作のあとの自動更新
#   このアドオンのボタン（データを書き換える操作）が終わったら、ビューアが起動しているときだけ
#   PMX を書き出す。ホットリロード対応のビューアは、書き出されたファイルを見て読み直す。
#   続けて呼ばれる操作（まとめて実行など）は、最後に1回だけ書き出す。
# ---------------------------------------------------------------------
_auto_state = {"pending": False, "busy": False}

# 選択・表示・一覧・設定の読み込みだけで、モデルの中身を変えない操作。自動更新の対象にしない。
_AUTO_SKIP = {
    "refresh", "list_click", "select", "filter_select", "select_group", "sync_from_view",
    "select_in_view", "select_related_joints", "visibility", "con_get", "list_invalid_joints",
    "pmxe_bone_click", "pmxe_select_all", "pmxe_morph_click", "pmxe_mat_click", "pmxe_bone_panel",
    "load_active", "pick_bone", "ap_preset", "ap_user_preset_load", "ap_user_preset_save",
    "ap_user_preset_delete", "ap_preset_pick", "ap_group_select", "ap_group_visibility", "ap_unit_pick",
    "sdef_select", "sdef_bind", "sdef_unbind", "sdef_bind_all", "sdef_unbind_all", "ssb_select_all",
    "bm_pose_edit", "edge_get_from_mat", "edge_to_linear", "edge_to_srgb",
    "height_measure_create", "height_measure_delete", "import_selection",
}


def _auto_update_timer():
    _auto_state["pending"] = False
    if _auto_state["busy"]:
        return None
    try:
        prefs = _preview_prefs()
        if prefs is None or not getattr(prefs, "auto_update", True):
            return None
        if not _viewer_running(prefs):
            return None
        ctx = bpy.context
        if ctx.view_layer.objects.active is None or _preview_find_root(ctx) is None:
            return None
        _auto_state["busy"] = True
        try:
            bpy.ops.mmd_pbe.preview_export(launch=False)
        finally:
            _auto_state["busy"] = False
    except Exception:
        _auto_state["busy"] = False
    return None


def _preview_request_update():
    """ボタン操作が終わったあとに呼ぶ。少し待ってから、ビューアが起動していれば書き出す。"""
    if bpy.app.background or _auto_state["pending"] or _auto_state["busy"]:
        return
    try:
        prefs = _preview_prefs()
        if prefs is None or not getattr(prefs, "auto_update", True):
            return
        _auto_state["pending"] = True
        bpy.app.timers.register(_auto_update_timer, first_interval=0.25)
    except Exception:
        _auto_state["pending"] = False


def _install_auto_update(modules):
    """modules のオペレータのうち、データを書き換えるもの（UNDO 付き）の execute を包み、
    終わったら自動更新を頼むようにする。登録（register_class）の前に呼ぶ。包んだ数を返す。"""
    n = 0
    for m in modules:
        for c in getattr(m, "classes", ()):
            try:
                if not issubclass(c, Operator):
                    continue
                idn = getattr(c, "bl_idname", "")
                if not idn.startswith("mmd_pbe.") or idn.split(".", 1)[1] in _AUTO_SKIP:
                    continue
                if "UNDO" not in (getattr(c, "bl_options", None) or ()):
                    continue
                orig = c.__dict__.get("execute")
                if orig is None or getattr(orig, "_pbe_auto", False):
                    continue

                def make(fn):
                    def execute(self, context):
                        r = fn(self, context)
                        try:
                            if r is not None and "FINISHED" in r:
                                _preview_request_update()
                        except Exception:
                            pass
                        return r
                    execute._pbe_auto = True
                    execute.__doc__ = fn.__doc__
                    return execute

                c.execute = make(orig)
                n += 1
            except Exception:
                pass
    return n


# ビューアが書く <モデル名>.sel.json を見張って、更新されたら取り込む。
# ボタンを押しに行かなくても選択が反映されるようにするための仕組み。
_selection_seen = {}


def _selection_file_path(prefs):
    root = _any_mmd_root()
    if root is None:
        return None
    pmx = _preview_pmx_path(prefs, root)
    if not pmx:
        return None
    return os.path.splitext(pmx)[0] + ".sel.json"


def _selection_watch():
    try:
        prefs = _preview_prefs()
        if prefs is None or not prefs.auto_import_selection:
            return 1.0
        path = _selection_file_path(prefs)
        if not path or not os.path.isfile(path):
            return 0.7
        stamp = (os.path.getmtime(path), os.path.getsize(path))
        if _selection_seen.get(path) == stamp:
            return 0.4
        first = path not in _selection_seen
        _selection_seen[path] = stamp
        # 起動直後に残っていたファイルで勝手に選択を変えない
        if not first:
            bpy.ops.mmd_pbe.import_selection()
    except Exception:
        pass
    return 0.4


def _ensure_selection_timer():
    try:
        if not bpy.app.timers.is_registered(_selection_watch):
            bpy.app.timers.register(_selection_watch, first_interval=1.0, persistent=True)
        if not bpy.app.timers.is_registered(_mesh_watch):
            bpy.app.timers.register(_mesh_watch, first_interval=1.0, persistent=True)
    except Exception:
        pass


# 書き出すメッシュと材質の顔ぶれ。通常書き出しのたびにリファレンスの隣（<リファレンス>.meshes.txt）へ残し、
# 高速書き出しの前と、見張りのタイマーで、いまの顔ぶれと比べる。
# 高速書き出しはリファレンスのメッシュ・材質・テクスチャを使い回すので、ここが変わったら通常書き出しにする。
# メッシュの表示・非表示や、画像の場所の変更はこのアドオンの操作ではないので、ボタン操作のあとの自動更新では拾えない。
def _mesh_signature(root, prefs):
    """mmd_tools が書き出すメッシュ（「表示中のメッシュだけ」なら、見えているものだけ）と、その材質の値・画像。"""
    model_mod, _rb, _mo = _import_mmd_tools_api()
    meshes = []
    if model_mod is not None:
        try:
            meshes = list(model_mod.FnModel.iterate_mesh_objects(root))
        except Exception:
            meshes = []
    if prefs.visible_meshes_only:
        # mmd_tools は context.visible_objects に入っているかで決める（＝ビューレイヤーで見えている）
        meshes = [o for o in meshes if o.visible_get()]
    lines = []
    mats = {}
    for o in sorted(meshes, key=lambda x: x.name):
        slots = [s.material for s in o.material_slots]
        lines.append(o.name + "\t" + "\t".join(m.name if m else "" for m in slots))
        for m in slots:
            if m is not None:
                mats[m.name] = m
    stamp_files = prefs.copy_textures == "OVERWRITE"
    for name in sorted(mats):
        lines.append("material\t" + name + "\t" + _material_signature(mats[name], stamp_files))
    return "\n".join(lines)


def _material_signature(mat, stamp_files):
    """材質の MMD の値と、使っている画像の場所。stamp_files なら画像のファイルの時刻と大きさも
    （「毎回上書き」で、画像を描き直したら写し直すため）。"""
    parts = []
    mmd = getattr(mat, "mmd_material", None)
    if mmd is not None:
        for p in mmd.bl_rna.properties:
            if p.identifier == "rna_type" or p.type in ("POINTER", "COLLECTION"):
                continue
            try:
                v = getattr(mmd, p.identifier)
            except Exception:
                continue
            if hasattr(v, "__len__") and not isinstance(v, str):
                v = tuple(round(x, 6) if isinstance(x, float) else x for x in v)
            elif isinstance(v, float):
                v = round(v, 6)
            parts.append("%s=%r" % (p.identifier, v))
    tree = getattr(mat, "node_tree", None)
    for node in (tree.nodes if tree is not None else ()):
        img = getattr(node, "image", None) if node.type == "TEX_IMAGE" else None
        if img is None:
            continue
        path = bpy.path.abspath(img.filepath, library=img.library) if img.filepath else img.name
        stamp = ""
        if stamp_files:
            try:
                st = os.stat(path)
                stamp = "@%d:%d" % (st.st_mtime_ns, st.st_size)
            except OSError:
                stamp = "@missing"
        parts.append("%s:%s%s" % (node.name, os.path.normpath(path), stamp))
    return "|".join(sorted(parts))


def _mesh_signature_path(ref_path):
    return ref_path + ".meshes.txt"


def _read_mesh_signature(ref_path):
    """前の通常書き出しの顔ぶれ。無ければ None。"""
    try:
        with open(_mesh_signature_path(ref_path), "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _write_mesh_signature(ref_path, sig):
    try:
        with open(_mesh_signature_path(ref_path), "w", encoding="utf-8", newline="\n") as f:
            f.write(sig)
    except OSError:
        pass


_mesh_watch_asked = {"sig": None}


def _mesh_watch_changed(prefs):
    """いまの顔ぶれが、前に書き出した顔ぶれと違えば、いまの顔ぶれを返す（同じ・まだ書き出していなければ None）。"""
    root = _any_mmd_root()
    if root is None:
        return None
    pmx = _preview_pmx_path(prefs, root)
    if not pmx:
        return None
    saved = _read_mesh_signature(fast_pmx.ref_path_for(pmx))
    if saved is None:
        return None
    now = _mesh_signature(root, prefs)
    return now if now != saved else None


def _mesh_watch():
    """メッシュを表示・非表示にしたり「表示中のメッシュだけ」を切り替えたら、自動更新を頼む（同じ変化には 1 回だけ）。"""
    try:
        prefs = _preview_prefs()
        if prefs is None or not getattr(prefs, "auto_update", True):
            return 1.0
        now = _mesh_watch_changed(prefs)
        if now is None:
            _mesh_watch_asked["sig"] = None
        elif _mesh_watch_asked["sig"] != now:
            _mesh_watch_asked["sig"] = now
            _preview_request_update()
    except Exception:
        pass
    return 0.5


def _live_keys(env):
    return {k: v for k, v in env.items() if k.startswith("MIKUDANCESTUDIO_")}


def _viewer_needs_relaunch(prefs, pmx_path):
    """起動中のビューアに渡した設定と現在の設定を比べる。

    監視間隔などは環境変数でプロセス起動時にしか渡せないので、
    変わっていたら起動し直さないと反映されない。
    """
    if not _viewer_alive():
        return True, "ビューアが起動していない"
    want = _live_keys(_viewer_env(prefs, pmx_path))
    have = _viewer_env_used
    if want == have:
        return False, ""
    changed = sorted(set(want) | set(have))
    names = [k.replace("MIKUDANCESTUDIO_LIVE_", "") for k in changed
             if want.get(k) != have.get(k)]
    return True, "設定変更(%s)" % "/".join(names)


def _any_mmd_root():
    """シーンの中から MMD モデルの ROOT をひとつ返す。"""
    roots = [o for o in bpy.data.objects if getattr(o, "mmd_type", "NONE") == "ROOT"]
    return roots[0] if len(roots) == 1 else (roots[0] if roots else None)


def _preview_find_root(context):
    """アクティブから辿ってMMDモデルのROOTを返す。mmd_toolsのAPIを優先する。"""
    act = context.active_object
    if act is None:
        return _any_mmd_root()
    model_mod, _rb, _mo = _import_mmd_tools_api()
    if model_mod is not None:
        try:
            root = model_mod.FnModel.find_root_object(act)
            if root is not None:
                return root
        except Exception:
            pass
    return _find_root(act) or _any_mmd_root()


def _preview_filename(root):
    """モデル名からファイル名を作る。毎回同じ名前にしてビューア側の再読込を楽にする。"""
    mmd = getattr(root, "mmd_root", None)
    name = ((mmd.name if mmd is not None else "") or "").strip() or root.name
    name = "".join(("_" if c in _PREVIEW_BAD_CHARS else c) for c in name).strip()
    return (name or "preview") + ".pmx"


def _preview_model_dir(prefs, root):
    """モデルごとの書き出し先（書き出し先フォルダ\モデル名）。無ければ空文字。
    どのモデルも同じフォルダへ出すと、テクスチャ（texture\髪.png など）が同じ名前で重なり、
    「無ければコピー」の設定では先に書き出した別モデルの画像が残って、色が入れ替わる。"""
    out_dir = _preview_out_dir(prefs)
    if not out_dir:
        return ""
    return os.path.join(out_dir, os.path.splitext(_preview_filename(root))[0])


def _preview_pmx_path(prefs, root):
    """モデルの PMX の書き出し先（モデルごとのフォルダの中）。付随ファイル（.ref.pmx・.sel.json）も同じ場所になる。"""
    d = _preview_model_dir(prefs, root)
    return os.path.join(d, _preview_filename(root)) if d else ""


def _viewer_env(prefs, pmx_path):
    """ライブリロード対応ビューアに渡す環境変数。非対応版では無視される。"""
    env = dict(os.environ)
    # ray-mmd と AlternativeFull のフォルダ（ビューアの ray モード・AlternativeFull モードが使う）。
    # 末尾の区切りは落として渡す。空なら渡さず、ビューアはモデルごとに覚えている場所を使う。
    for key, value in (("MIKUDANCESTUDIO_RAY_ROOT", getattr(prefs, "ray_mmd_dir", "")),
                       ("MIKUDANCESTUDIO_ALT_ROOT", getattr(prefs, "alt_full_dir", ""))):
        env.pop(key, None)
        if value:
            env[key] = os.path.normpath(bpy.path.abspath(value))
    if not prefs.live_reload:
        return env
    env["MIKUDANCESTUDIO_LIVE_PMX"] = os.path.normpath(pmx_path)
    env["MIKUDANCESTUDIO_LIVE_INTERVAL_MS"] = str(prefs.interval_ms)
    return env


def _launch_viewer(prefs, pmx_path):
    """ビューアを起動する。失敗なら理由の文字列、成功なら None を返す。"""
    global _viewer_proc, _viewer_env_used
    given = _viewer_setting(prefs)
    if not given:
        return "設定でビューアのexeを指定してください"
    # Mac の .app（フォルダ）は、中の実行ファイルを起動する。
    exe = viewer_path.resolve(given)
    if not exe:
        return "ビューアが見つかりません: %s" % os.path.normpath(given)
    # 同梱のビューアは、アドオンのフォルダの外へ写してから起動する（動いている exe があると、
    # Windows ではアドオンを更新するときに消せず、読み込めないアドオンが残るため）
    exe = viewer_path.run_copy(exe, _ADDON_DIR, viewer_path.default_cache_root())

    # ライブリロード中でも、環境変数で渡す設定が変わったら起動し直すしかない
    if (prefs.restart_viewer or prefs.live_reload) and _viewer_alive():
        try:
            _viewer_proc.terminate()
            for _ in range(40):
                if _viewer_proc.poll() is not None:
                    break
                time.sleep(0.05)
        except Exception:
            pass
    _viewer_proc = None

    args = [exe]
    launch_file = bpy.path.abspath(prefs.launch_file) if prefs.launch_file else ""
    if launch_file:
        args.append(os.path.normpath(launch_file))
    env = _viewer_env(prefs, pmx_path)
    try:
        # Data\ 配下のDLLやトゥーンを見つけられるよう、exeの場所で起動する
        _viewer_proc = subprocess.Popen(args, cwd=os.path.dirname(exe), env=env)
    except Exception as e:
        return "%s: %s" % (type(e).__name__, e)
    _viewer_env_used = _live_keys(env)
    _viewer_remember()
    return None


class MMDPBE_Prefs(AddonPreferences):
    bl_idname = __package__

    viewer_exe: StringProperty(
        name="ビューアのexe",
        description="PMXを読めるMMD互換ビューアの実行ファイル。空なら、アドオンに同梱したビューアを使う。"
                    "Mac では MMDSetupStudioViewer.app を選ぶ（中の実行ファイルを起動する）",
        subtype="FILE_PATH", default="")
    out_dir: StringProperty(
        name="書き出し先",
        description="プレビュー用PMXの出力フォルダ。空ならテンポラリ下の "
                    "mmd_pbe_preview を使う",
        subtype="DIR_PATH", default="")
    launch_file: StringProperty(
        name="起動時に渡すファイル",
        description="ビューアの引数に渡すファイル。ふつうは空のままにする",
        subtype="FILE_PATH", default="")
    ray_mmd_dir: StringProperty(
        name="ray-mmd のフォルダ",
        description="ray-mmd を置いたフォルダ（中に Materials・Skybox・Shader がある所）。"
                    "ビューアの ray モードと、ray 用の .fx の書き出しに使う。"
                    "空なら、ビューアでモデルごとに選んだ場所を使う。"
                    "変えたら、次にビューアを起動したときから効く",
        subtype="DIR_PATH", default="")
    alt_full_dir: StringProperty(
        name="AlternativeFull のフォルダ",
        description="AlternativeFull.fxsub がある、AlternativeFull のフォルダ。"
                    "ビューアの AlternativeFull モードと、その .fx の書き出しに使う。"
                    "空なら、ビューアで選んだ場所を使う。"
                    "変えたら、次にビューアを起動したときから効く",
        subtype="DIR_PATH", default="")
    scale: FloatProperty(
        name="スケール",
        description="PMX書き出しスケール。取込時と違う値にすると剛体の大きさだけが狂う",
        default=1.0, min=0.001, soft_max=100.0)
    copy_textures: EnumProperty(
        name="テクスチャ",
        items=[("NONE", "コピーしない", "テクスチャを書き出さない。最速だが材質は崩れる"),
               ("SKIP_EXISTING", "無ければコピー", "既にあるものは飛ばす。2回目以降が速い"),
               ("OVERWRITE", "毎回上書き", "常に上書きコピーする")],
        default="SKIP_EXISTING")
    visible_meshes_only: BoolProperty(
        name="表示中のメッシュのみ",
        description="非表示メッシュを書き出さない。軽くなるが材質構成が変わる",
        default=False)
    save_log: BoolProperty(
        name="書き出しログを残す",
        description="pmxと同じ場所にmmd_toolsの書き出しログを出す。"
                    "落ちた剛体や見つからない表示枠の確認に使える",
        default=True)
    restart_viewer: BoolProperty(
        name="ビューアを再起動",
        description="このアドオンから起動したビューアを終了してから起動し直す。"
                    "保存確認なしで終了するので注意。自分で起動したビューアは対象外",
        default=True)
    auto_update: BoolProperty(
        name="ボタンを押すたびに自動で更新",
        description="このアドオンのボタン（剛体・ジョイント・ボーンなどを書き換える操作）を押したあと、"
                    "ビューアが起動していれば自動で PMX を書き出して、プレビューを更新する。"
                    "ビューアが起動していなければ何もしない。"
                    "選択や表示の切り替え、プリセットの読み込みだけでは更新しない。"
                    "書き出しの間（高速書き出しで1秒前後）は Blender が止まる",
        default=True)
    dev_auto_reload: BoolProperty(
        name="アドオンの更新を自動で読み込む",
        description="このアドオンのファイルが更新されたら、開いている Blender で読み込み直す。"
                    "MMD モデルのあるファイルだけが対象。"
                    "操作が2秒止まり、マウスがサイドバーやプロパティの上から外れるまで待ってから行う",
        default=True)
    live_reload: BoolProperty(
        name="ホットリロード",
        description="ライブリロード対応ビューア（MIKUDANCESTUDIO_LIVE_PMX を見る版）に"
                    "環境変数を渡して起動する。起動中なら再起動せず、書き出しただけで"
                    "ビューア側が読み直す",
        default=True)
    auto_import_selection: BoolProperty(
        name="ビューアの選択を自動で取り込む",
        description="ビューアで「選択をBlenderへ」を押したら、こちらで何もしなくても"
                    "メッシュやボーンの選択に反映する",
        default=True)
    interval_ms: IntProperty(
        name="監視間隔(ms)",
        description="ビューアがPMXの更新を確認する間隔",
        default=200, min=50, max=10000)
    fast_export: BoolProperty(
        name="高速書き出し",
        description="頂点・UV・材質・モーフを前回の結果から流用し、ボーン・IK・"
                    "表示枠・剛体・ジョイントだけを作り直す。通常書き出しが遅いのは"
                    "シェイプキーごとにシーン全体を再評価してモーフを焼くためで、"
                    "そこを省くと大幅に速くなる。ボーン構成が変わった場合は"
                    "自動的に通常書き出しに切り替わる",
        default=True)
    tex_search_dir: StringProperty(
        name="テクスチャの探索先",
        description="テクスチャが見つからないときに、ここから下を探して貼り直す。"
                    "MMDのモデルフォルダ（UserFile\\Model の親など）を指定する",
        subtype="DIR_PATH", default="")
    rest_pose: BoolProperty(
        name="REST姿勢で書き出す",
        description="書き出しの間だけアーマチュアをレスト姿勢にする。"
                    "IKなどの制約でボーンがレスト位置からずれているモデルでは、"
                    "ずれがPMXに焼き付くのを防げる。表示連結の判定閾値(0.01)を"
                    "またぐ変位があると、書き出すたびに接続先が入れ替わる",
        default=False)
    lr_sep: EnumProperty(
        name="L/R の前の文字",
        description="自動ボーン＋ウェイトで「接尾詞に L/R」をオンにしたとき、L/R の前に付ける文字",
        items=[("UNDER", "_（例: 髪1-2_L）", "アンダーバー（mmd_tools の取り込みと同じ形）", "NONE", 0),
               ("DOT", ".（例: 髪1-2.L）", "ドット（Blender の左右対称の名前と同じ形）", "NONE", 1)],
        default="UNDER")

    def draw(self, context):
        _draw_preview_box(self.layout, self)
        box = self.layout.box()
        box.label(text="エフェクトの場所（ビューアで使う）", icon="SHADING_RENDERED")
        col = box.column(align=True)
        col.prop(self, "ray_mmd_dir", text="ray-mmd")
        col.prop(self, "alt_full_dir", text="AlternativeFull")
        for path, mark, name in ((self.ray_mmd_dir, "Materials", "ray-mmd"),
                                 (self.alt_full_dir, "AlternativeFull.fxsub", "AlternativeFull")):
            if path and not os.path.exists(os.path.join(bpy.path.abspath(path), mark)):
                box.label(text="%s のフォルダに %s がありません" % (name, mark), icon="ERROR")
        box = self.layout.box()
        box.label(text="プレビュー用フォルダの片付け", icon="TRASH")
        box.label(text=_preview_out_dir(self))
        box.operator("mmd_pbe.preview_clean", icon="TRASH")
        box = self.layout.box()
        box.label(text="自動ボーン＋ウェイト", icon="MOD_ARMATURE")
        box.prop(self, "lr_sep")


class MMDPBE_OT_preview_export(Operator):
    bl_idname = "mmd_pbe.preview_export"
    bl_label = "プレビュー"
    bl_description = "PMXを書き出して外部ビューアで開き直す。書き出し中はBlenderが止まる"
    bl_options = {"REGISTER"}

    launch: BoolProperty(
        name="ビューアを起動",
        description="書き出し後にビューアを起動する。オフなら書き出しのみ",
        default=True)

    @classmethod
    def description(cls, context, properties):
        # 「書き出しのみ」はアイコンだけのボタンなので、ツールチップで違いを出す
        if not properties.launch:
            return "PMXを書き出すだけでビューアは起動しない。ホットリロード中のビューアは読み直す"
        return cls.bl_description
    rebuild_reference: BoolProperty(
        name="リファレンスを作り直す",
        description="高速書き出しの土台を通常書き出しで作り直す。"
                    "頂点・ウェイト・材質・モーフを変更したらこれを実行する",
        default=False)

    @classmethod
    def poll(cls, context):
        return context.active_object is not None

    def execute(self, context):
        prefs = _preview_prefs(context)
        if prefs is None:
            self.report({"ERROR"}, "アドオン設定を読めません")
            return {"CANCELLED"}
        if not hasattr(bpy.ops.mmd_tools, "export_pmx"):
            self.report({"ERROR"}, "mmd_tools が見つかりません。先に mmd_tools を有効化してください")
            return {"CANCELLED"}

        root = _preview_find_root(context)
        if root is None:
            self.report({"ERROR"}, "アクティブがmmd_toolsのMMDモデルに属していません")
            return {"CANCELLED"}

        # モデルごとのフォルダへ書き出す（テクスチャが別モデルと取り合わないように）
        out_dir = _preview_model_dir(prefs, root)
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as e:
            self.report({"ERROR"}, "書き出し先を作れません: %s" % e)
            return {"CANCELLED"}
        path = os.path.join(out_dir, _preview_filename(root))

        # 書き出しでモード・選択・アクティブが変わるので退避して必ず戻す
        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        prev_selected = list(context.selected_objects)
        back_to = {"EDIT_ARMATURE": "EDIT", "EDIT_MESH": "EDIT", "POSE": "POSE",
                   "SCULPT": "SCULPT", "PAINT_WEIGHT": "WEIGHT_PAINT",
                   "PAINT_VERTEX": "VERTEX_PAINT",
                   "PAINT_TEXTURE": "TEXTURE_PAINT"}.get(prev_mode)
        if prev_mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception as e:
                self.report({"ERROR"}, "オブジェクトモードに切り替えられません: %s" % e)
                return {"CANCELLED"}

        # テクスチャが行方不明のまま書き出すと、mmd_tools はログに一行書くだけで
        # 成功してしまい、テクスチャの無いPMXが出来上がる。先に拾っておく。
        tex_note = ""
        force_rebuild = False
        try:
            missing = _missing_images(root)
            if missing:
                fixed = 0
                search = bpy.path.abspath(prefs.tex_search_dir) if prefs.tex_search_dir else ""
                if search and os.path.isdir(search):
                    fixed, _err = _relink_images(missing, search)
                left = len(missing) - fixed
                if fixed:
                    tex_note += " / テクスチャ%d件を貼り直し" % fixed
                    # 高速書き出しは材質をリファレンスから流用するので、
                    # 貼り直しただけでは古い（テクスチャ無しの）材質が残る。
                    force_rebuild = True
                if left > 0:
                    hint = ""
                    if _blend_is_autosave():
                        hint = ("。開いているのが Temp の自動保存なので、"
                                "相対パスの起点がずれています。元の .blend を開き直してください")
                    elif not search:
                        hint = "。設定の「テクスチャの探索先」を指定すると自動で探します"
                    self.report({"WARNING"},
                                "テクスチャが%d件見つかりません%s" % (left, hint))
                    tex_note += " / テクスチャ未解決%d件" % left
        except Exception:
            pass

        # 削除済みなのに参照だけ残っている剛体/Jointは、mmd_tools の列挙が
        # 親子を辿るだけなのでPMXに乗ってしまう。書き出す前に落とす。
        purge_note = ""
        try:
            pc, pr = _purge_dead_physics(root)
            if pc or pr:
                purge_note = " / 残骸を整理（参照%d 削除%d）" % (pc, pr)
        except Exception:
            pass

        t0 = time.time()
        err = None
        how = ""
        ref_path = fast_pmx.ref_path_for(path)
        # 高速書き出しはリファレンスのメッシュ・材質・テクスチャを使い回すので、書き出すメッシュの顔ぶれ
        # （表示・非表示、「表示中のメッシュだけ」、足した・消したメッシュ）や、材質の値・画像の場所
        # （「毎回上書き」なら画像の中身も）が変わったら通常書き出しにする
        mesh_sig = _mesh_signature(root, prefs)
        if (prefs.fast_export and not self.rebuild_reference and not force_rebuild
                and os.path.isfile(ref_path) and _read_mesh_signature(ref_path) != mesh_sig):
            force_rebuild = True
            how = "メッシュか材質・テクスチャが変わった"
        arm = None
        prev_pose = None
        try:
            if prefs.rest_pose:
                model_mod, _rb, _mo = _import_mmd_tools_api()
                if model_mod is not None:
                    arm = model_mod.FnModel.find_armature_object(root)
                if arm is not None:
                    prev_pose = arm.data.pose_position
                    arm.data.pose_position = "REST"
                    context.view_layer.update()

            fast_done = False
            if (prefs.fast_export and not self.rebuild_reference and not force_rebuild
                    and os.path.isfile(ref_path)):
                ok, fmsg, stats = fast_pmx.fast_export(root, path, ref_path,
                                                       scale=prefs.scale)
                if ok:
                    how = "高速 %dms（ボーン%d / 剛体%d / ジョイント%d / ウェイト%d）" % (
                        stats.get("total_ms", 0), stats.get("bones", 0),
                        stats.get("rigids", 0), stats.get("joints", 0),
                        stats.get("weights_changed", 0))
                    missed = stats.get("weights_missed", 0)
                    if missed > 0:
                        how += ("（位置が合わない頂点%d: メッシュを編集したなら"
                                "リファレンス再作成）" % missed)
                    if stats.get("weights_error"):
                        how += "（ウェイト再構成に失敗: %s）" % stats["weights_error"]
                    fast_done = True
                else:
                    how = "通常書き出しへ切替: " + fmsg
            if not fast_done:
                # mmd_tools の書き出しは「アクティブが選択されていること」を求める。
                # ジョイントの範囲表示中はジョイント以外を選択できないので、そのときはモデルのジョイントを使う
                # （選択とアクティブは、下の finally で元へ戻す）。
                act = context.view_layer.objects.active
                if act is not None and not act.select_get():
                    act.select_set(True)
                if act is None or not act.select_get():
                    for o in _iter_descendants(root):
                        if _mmd_type(o) == "JOINT" and not o.hide_select and o.visible_get():
                            o.select_set(True)
                            context.view_layer.objects.active = o
                            break
                bpy.ops.mmd_tools.export_pmx(
                    filepath=path,
                    check_existing=False,
                    scale=prefs.scale,
                    copy_textures_mode=prefs.copy_textures,
                    visible_meshes_only=prefs.visible_meshes_only,
                    log_level="WARNING",
                    save_log=prefs.save_log,
                )
                # 次回以降の土台にする
                shutil.copy2(path, ref_path)
                _write_mesh_signature(ref_path, mesh_sig)
                fast_pmx.invalidate_cache()
                fast_pmx.load_reference(ref_path)
                how = (how + " / " if how else "") + "通常書き出し（リファレンス更新）"
        except Exception as e:
            err = "%s: %s" % (type(e).__name__, e)
        finally:
            if arm is not None and prev_pose is not None:
                try:
                    arm.data.pose_position = prev_pose
                except Exception:
                    pass
            for o in list(context.selected_objects):
                try:
                    o.select_set(False)
                except Exception:
                    pass
            for o in prev_selected:
                try:
                    o.select_set(True)
                except Exception:
                    pass
            try:
                context.view_layer.objects.active = prev_active
            except Exception:
                pass
            if back_to:
                try:
                    bpy.ops.object.mode_set(mode=back_to)
                except Exception:
                    pass
        if err:
            self.report({"ERROR"}, "PMX書き出しに失敗: %s" % err)
            return {"CANCELLED"}

        size_mb = (os.path.getsize(path) / 1048576.0) if os.path.isfile(path) else 0.0
        msg = "%s （%.1f秒 / %.1fMB / %s）" % (path, time.time() - t0, size_mb, how)
        msg += purge_note + tex_note

        if self.launch:
            need, why = _viewer_needs_relaunch(prefs, path)
            if prefs.live_reload and not need:
                # ライブリロード対応ビューアは起動したままPMXを読み直すので触らない
                msg += " → 起動中のビューアがリロード"
            else:
                reason = _launch_viewer(prefs, path)
                if reason:
                    self.report({"WARNING"}, "書き出し: %s / ビューア起動不可: %s" % (msg, reason))
                    return {"FINISHED"}
                msg += (" → ビューア起動（%s）" % why) if why else " → ビューア起動"
        self.report({"INFO"}, "書き出し: " + msg)
        return {"FINISHED"}


class MMDPBE_OT_preview_rebuild_ref(Operator):
    bl_idname = "mmd_pbe.preview_rebuild_ref"
    bl_label = "リファレンス再作成"
    bl_description = ("通常書き出しで高速書き出しの土台を作り直す。"
                      "頂点・ウェイト・材質・モーフ・ボーン構成を変更したら実行する")
    bl_options = {"REGISTER"}

    def execute(self, context):
        return bpy.ops.mmd_pbe.preview_export(launch=False, rebuild_reference=True)


class MMDPBE_OT_preview_quit(Operator):
    bl_idname = "mmd_pbe.preview_quit"
    bl_label = "ビューアを終了"
    bl_description = "このアドオンから起動したビューアを終了する。保存確認は出ない"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _viewer_alive()

    def execute(self, context):
        global _viewer_proc
        try:
            _viewer_proc.terminate()
        except Exception as e:
            self.report({"WARNING"}, "終了できません: %s" % e)
            return {"CANCELLED"}
        _viewer_proc = None
        _viewer_remember()
        self.report({"INFO"}, "ビューアを終了しました")
        return {"FINISHED"}


class MMDPBE_OT_preview_open_dir(Operator):
    bl_idname = "mmd_pbe.preview_open_dir"
    bl_label = "書き出し先を開く"
    bl_description = "プレビュー用PMXの出力フォルダをエクスプローラで開く"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = _preview_prefs(context)
        d = _preview_out_dir(prefs) if prefs is not None else ""
        if not d or not os.path.isdir(d):
            self.report({"WARNING"}, "まだ書き出していません")
            return {"CANCELLED"}
        bpy.ops.wm.path_open(filepath=d)
        return {"FINISHED"}


class MMDPBE_OT_fix_textures(Operator):
    bl_idname = "mmd_pbe.fix_textures"
    bl_label = "テクスチャを探して貼り直す"
    bl_description = ("見つからないテクスチャを探索先から探して貼り直す。"
                      ".blend を別の場所から開くと相対パスがずれて見つからなくなる")
    bl_options = {"REGISTER", "UNDO"}

    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN"})

    def invoke(self, context, event):
        prefs = _preview_prefs(context)
        start = bpy.path.abspath(prefs.tex_search_dir) if (
            prefs is not None and prefs.tex_search_dir) else ""
        if start and os.path.isdir(start):
            self.directory = start
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        prefs = _preview_prefs(context)
        search = os.path.normpath(bpy.path.abspath(self.directory or ""))
        if not search or not os.path.isdir(search):
            self.report({"ERROR"}, "探索先のフォルダを指定してください")
            return {"CANCELLED"}
        # どのモデルが欠けていたかを先に控える（リファレンスを落とす対象）
        affected = [o for o in context.scene.objects
                    if getattr(o, "mmd_type", "NONE") == "ROOT" and _missing_images(o)]
        missing = _missing_images_all(context)
        if not missing:
            self.report({"INFO"}, "見つからないテクスチャはありません")
            return {"FINISHED"}
        fixed, err = _relink_images(missing, search)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        if prefs is not None:
            prefs.tex_search_dir = search
            try:
                bpy.ops.wm.save_userpref()
            except Exception:
                pass
        if fixed:
            # 材質が変わったので、直したモデルのリファレンスは古い。
            # 消しておかないと、高速書き出しがテクスチャ無しの材質を
            # 流用し続けて、直したはずなのにビューアは真っ白のままになる。
            dropped = 0
            try:
                for obj in affected:
                    ref = fast_pmx.ref_path_for(_preview_pmx_path(prefs, obj))
                    if os.path.isfile(ref):
                        os.remove(ref)
                        dropped += 1
                if dropped:
                    fast_pmx.invalidate_cache()
            except Exception:
                pass
        left = len(missing) - fixed
        if fixed == 0:
            self.report({"WARNING"}, "%s の下には見つかりませんでした（%d件）"
                        % (search, len(missing)))
            return {"CANCELLED"}
        self.report({"INFO"}, "%d件のテクスチャを貼り直しました%s"
                    % (fixed, "" if left == 0 else "（残り%d件）" % left))
        return {"FINISHED"}


class MMDPBE_OT_export_fx(Operator):
    bl_idname = "mmd_pbe.export_fx"
    bl_label = "fx と emd を書き出す"
    bl_description = ("ビューアの「シェーダー」カードで調整した見た目を、MMD＋MME 用に書き出す。"
                      "モデルの隣に <モデル名>.emd（材質ごとの割り当て）、fx フォルダにグループごとの .fx が"
                      "できる。先にプレビューを開き、ビューアで見た目を調整しておく")
    bl_options = {"REGISTER"}

    # 選ぶのは、MMD で使うモデル（.pmx）か、その隣に作る .emd。どちらを選んでも同じ場所・同じ名前に出す。
    filepath: StringProperty(subtype="FILE_PATH", options={"HIDDEN"})
    filter_glob: StringProperty(default="*.pmx;*.emd", options={"HIDDEN"})

    def _look_path(self, context):
        """ビューアが書く <モデル名>.look.txt の場所。無ければ空文字。"""
        prefs = _preview_prefs(context)
        root = _preview_find_root(context)
        if prefs is None or root is None:
            return ""
        pmx_path = _preview_pmx_path(prefs, root)
        return os.path.splitext(pmx_path)[0] + fx_shader.LOOK_SUFFIX if pmx_path else ""

    def invoke(self, context, event):
        look_path = self._look_path(context)
        if not look_path or not os.path.isfile(look_path):
            self.report({"ERROR"}, "見た目の調整がまだありません。プレビューを開き、ビューアの"
                                   "「シェーダー」で調整してください")
            return {"CANCELLED"}
        # 既定の出し先は、プレビュー用 PMX の隣。MMD で使う PMX を選べば、その隣に出す。
        self.filepath = look_path[:-len(fx_shader.LOOK_SUFFIX)] + ".emd"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        look_path = self._look_path(context)
        if not look_path or not os.path.isfile(look_path):
            self.report({"ERROR"}, "見た目の調整がありません: %s" % (look_path or "（書き出し先が未設定）"))
            return {"CANCELLED"}
        picked = bpy.path.abspath(self.filepath or "")
        folder, stem = os.path.dirname(picked), os.path.splitext(os.path.basename(picked))[0]
        if not folder or not stem:
            self.report({"ERROR"}, "モデル（.pmx）か、その隣に作る .emd を指定してください")
            return {"CANCELLED"}
        kept = ""
        try:
            with open(look_path, encoding="utf-8") as f:
                look = fx_shader.parse_look(f.read())
            kept = fx_shader.readable_images(look, folder)
            files = fx_shader.build_files(look, stem)
            for relative, text in files.items():
                path = os.path.join(folder, *relative.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                # 前からある .emd（配布モデルに付いてきた割り当てなど）と、このアドオンが作ったのではない .fx は、
                # 最初の 1 回だけ .bak に控える。
                if os.path.isfile(path) and not os.path.isfile(path + ".bak"):
                    with open(path, "rb") as f:
                        own = path.lower().endswith(".fx") and b"MMD Setup Studio" in f.read()
                    if not own:
                        shutil.copyfile(path, path + ".bak")
                        if ".bak" not in kept:
                            kept = "（前のファイルは .bak に控えました）" + kept
                # MME は Shift_JIS で読む。入らない文字（コメントの中のグループ名）は ? にする。
                with open(path, "w", encoding="cp932", errors="replace", newline="\r\n") as f:
                    f.write(text)
        except Exception as e:
            self.report({"ERROR"}, "書き出せません: %s" % e)
            return {"CANCELLED"}
        self.report({"INFO"}, "emd と fx %d 本を書き出しました%s: %s"
                    % (len(files) - 1, kept, os.path.join(folder, stem + ".emd")))
        return {"FINISHED"}


class MMDPBE_OT_import_selection(Operator):
    bl_idname = "mmd_pbe.import_selection"
    bl_label = "ビューアの選択を取り込む"
    bl_description = ("ビューアで選んだ頂点・面を Blender のメッシュに反映する。"
                      "ビューア側の「選択をBlenderへ」を押してから実行する")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        import json
        from mathutils import kdtree

        prefs = _preview_prefs(context)
        if prefs is None:
            self.report({"ERROR"}, "アドオン設定を読めません")
            return {"CANCELLED"}
        root = _preview_find_root(context)
        if root is None:
            self.report({"ERROR"}, "MMDモデル（mmd_type が ROOT の空オブジェクト）が"
                                   "シーンにありません")
            return {"CANCELLED"}

        pmx_path = _preview_pmx_path(prefs, root)
        sel_path = os.path.splitext(pmx_path)[0] + ".sel.json"
        if not os.path.isfile(sel_path):
            self.report({"ERROR"}, "選択ファイルがありません: %s" % sel_path)
            return {"CANCELLED"}
        try:
            with open(sel_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            self.report({"ERROR"}, "選択ファイルを読めません: %s" % e)
            return {"CANCELLED"}
        picks = data.get("vertices") or []
        names = data.get("names") or []
        mode = data.get("mode", "vertex")
        if not picks and not names:
            self.report({"WARNING"}, "選択が空です")
            return {"CANCELLED"}

        model_mod, _rb0, _mo0 = _import_mmd_tools_api()
        if model_mod is None:
            self.report({"ERROR"}, "mmd_tools が見つかりません")
            return {"CANCELLED"}
        FnModel = model_mod.FnModel

        # ボーン・剛体・ジョイントは名前で引き当てる。
        if names:
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            wanted = set(names)
            if mode == "bone":
                arm = FnModel.find_armature_object(root)
                if arm is None:
                    self.report({"ERROR"}, "アーマチュアが見つかりません")
                    return {"CANCELLED"}
                for o in context.selected_objects:
                    o.select_set(False)
                arm.select_set(True)
                context.view_layer.objects.active = arm
                hit = 0
                first = None
                for pb in arm.pose.bones:
                    mmd_name = getattr(getattr(pb, "mmd_bone", None), "name_j", "") or pb.name
                    on = mmd_name in wanted or pb.name in wanted
                    # Bone.select は 5.x で廃止。4.x には PoseBone.select が無い。
                    if hasattr(pb, "select"):
                        pb.select = on
                    else:
                        pb.bone.select = on
                    if on:
                        hit += 1
                        if first is None:
                            first = pb.bone
                if first is not None:
                    arm.data.bones.active = first
                bpy.ops.object.mode_set(mode="POSE")
                self.report({"INFO"}, "ボーンを%d本選択しました" % hit)
                return {"FINISHED"} if hit else {"CANCELLED"}

            if mode in ("rigid", "joint"):
                rigid = mode == "rigid"
                objects = list(FnModel.iterate_rigid_body_objects(root) if rigid
                               else FnModel.iterate_joint_objects(root))
                for o in context.selected_objects:
                    o.select_set(False)
                hit = 0
                last = None
                for o in objects:
                    holder = getattr(o, "mmd_rigid" if rigid else "mmd_joint", None)
                    mmd_name = getattr(holder, "name_j", "") or ""
                    on = mmd_name in wanted or o.name in wanted
                    if not on:
                        o.select_set(False)
                        continue
                    o.select_set(True)
                    if not o.select_get():
                        # mmd_tools は剛体やジョイントを隠しておくことが多い。
                        # 選べるように、当たったものだけ表示に戻す。
                        try:
                            o.hide_set(False)
                        except Exception:
                            pass
                        o.select_set(True)
                    hit += 1
                    last = o
                if last is not None:
                    context.view_layer.objects.active = last
                self.report({"INFO"}, "%sを%d個選択しました" % ("剛体" if rigid else "ジョイント", hit))
                return {"FINISHED"} if hit else {"CANCELLED"}

        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

        meshes = sorted(FnModel.iterate_mesh_objects(root), key=lambda x: x.name)
        scale = prefs.scale
        depsgraph = context.evaluated_depsgraph_get()

        # 書き出しと同じ座標系に揃えて、座標でBlender側の頂点を引き当てる。
        points = []  # [(co, mesh_index, vertex_index), ...]
        for mi, obj in enumerate(meshes):
            evaluated = obj.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh()
            try:
                matrix = obj.matrix_world * scale
                matrix[1], matrix[2] = matrix[2].copy(), matrix[1].copy()
                # 評価後メッシュの頂点番号は、モディファイアが頂点を増やして
                # いなければ元メッシュと一致する（ミラーなどで増えたぶんは
                # 元メッシュに無いので落とす）。
                base = len(obj.data.vertices)
                for vi, v in enumerate(mesh.vertices):
                    if vi >= base:
                        break
                    co = matrix @ v.co
                    points.append(((co.x, co.y, co.z), mi, vi))
            finally:
                evaluated.to_mesh_clear()
        if not points:
            self.report({"ERROR"}, "メッシュがありません")
            return {"CANCELLED"}

        tree = kdtree.KDTree(len(points))
        for i, (co, _mi, _vi) in enumerate(points):
            tree.insert(co, i)
        tree.balance()

        for obj in meshes:
            for v in obj.data.vertices:
                v.select = False
            for e in obj.data.edges:
                e.select = False
            for poly in obj.data.polygons:
                poly.select = False

        tolerance = 0.02 * (scale if scale > 1.0 else 1.0)
        hits = {}
        missed = 0
        for entry in picks:
            if len(entry) < 4:
                continue
            co = (float(entry[1]), float(entry[2]), float(entry[3]))
            _c, index, distance = tree.find(co)
            if index is None or distance > tolerance:
                missed += 1
                continue
            _p, mi, vi = points[index]
            meshes[mi].data.vertices[vi].select = True
            hits[mi] = hits.get(mi, 0) + 1

        if not hits:
            self.report({"WARNING"},
                        "一致する頂点がありません（%d件）。メッシュを編集したなら"
                        "リファレンスを作り直してから書き出してください" % missed)
            return {"CANCELLED"}

        # いちばん当たった数の多いメッシュを編集対象にする
        target = meshes[max(hits, key=lambda k: hits[k])]
        for obj in context.selected_objects:
            obj.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target
        face_mode = mode == "face"
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE" if face_mode else "VERT")

        note = "" if missed == 0 else "（%d件は一致せず）" % missed
        self.report({"INFO"}, "%s に %d頂点を選択%s" % (target.name, sum(hits.values()), note))
        return {"FINISHED"}


class MMDPBE_OT_preview_clean(Operator):
    bl_idname = "mmd_pbe.preview_clean"
    bl_label = "プレビューの写しを消す"
    bl_description = ("プレビュー用フォルダの PMX・.ref.pmx・選択・ログ・写した画像を消す（次のプレビューで作り直される）。"
                      "見た目の設定（.look.txt・.ray.txt・.alt.txt）と、それが使う画像、hint の画像は残す。"
                      "自分で起動したビューアで開いているときは、先に閉じておく")
    bl_options = {"REGISTER"}

    def _files(self, context):
        return preview_clean.plan(_preview_out_dir(_preview_prefs(context)))

    def invoke(self, context, event):
        if _viewer_alive():
            self.report({"ERROR"}, "ビューアが開いています。閉じてから消してください")
            return {"CANCELLED"}
        files = self._files(context)
        if not files:
            self.report({"INFO"}, "消すものはありません")
            return {"CANCELLED"}
        size = sum(os.path.getsize(p) for p in files if os.path.isfile(p))
        return context.window_manager.invoke_confirm(
            self, event, title="プレビューの写しを消す",
            message="%d 個（%.1f MB）を消します。ごみ箱には入りません。見た目の設定は残ります"
                    % (len(files), size / 1048576.0),
            confirm_text="消す", icon="WARNING")

    def execute(self, context):
        if _viewer_alive():
            self.report({"ERROR"}, "ビューアが開いています。閉じてから消してください")
            return {"CANCELLED"}
        out_dir = _preview_out_dir(_preview_prefs(context))
        try:
            count, size = preview_clean.remove(preview_clean.plan(out_dir), out_dir)
        except Exception as e:
            self.report({"ERROR"}, "消せません: %s" % e)
            return {"CANCELLED"}
        # .ref.pmx を消したので、高速書き出しの覚えも捨てる（次は通常の書き出しから）。
        fast_pmx.invalidate_cache()
        _selection_seen.clear()
        self.report({"INFO"}, "%d 個（%.1f MB）を消しました: %s" % (count, size / 1048576.0, out_dir))
        return {"FINISHED"}


classes = (
    MMDPBE_Prefs,
    MMDPBE_OT_preview_clean,
    MMDPBE_OT_preview_export,
    MMDPBE_OT_preview_rebuild_ref,
    MMDPBE_OT_preview_quit,
    MMDPBE_OT_preview_open_dir,
    MMDPBE_OT_fix_textures,
    MMDPBE_OT_import_selection,
    MMDPBE_OT_export_fx,
)
