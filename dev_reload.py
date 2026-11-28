# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - dev_reload module
#
# アドオンのファイルが更新されたら、開いている Blender で自動で読み込み直す。
#
#   ・MMD モデルのあるファイルを開いている Blender だけが対象（関係のないファイルでは何もしない）
#   ・パネルのボタンを操作中に読み込み直すと Blender が落ちる
#     （操作中のボタンが指すプロパティの定義を解放してしまう。2026-11-07 に発生）。
#     そこで、次の条件がそろうまで待つ:
#       - ファイルの更新が止まってから 2 秒
#       - この Blender を操作していない（前面にあるときは、入力が 2 秒ない。
#         別のアプリや別の Blender を操作しているだけなら、入力が続いていても待たない）
#       - モーダルの操作（移動・回転・ハンドルのドラッグなど）をしていない
#       - マウスがサイドバーやプロパティエディタの上にない（乗っているだけでボタンはアクティブになる）
#     文字の入力欄を開いたまま、ダイアログを開いたままの状態は検知できない
#   ・構文エラーのあるファイルは読み込まず、次の更新を待つ
#   ・結果は %TEMP%\mmd_pbe_reload_status_<pid>.json に書く

import ast
import importlib
import json
import os
import sys
import tempfile
import time
import traceback

import addon_utils
import bpy

PKG = __package__
_DIR = os.path.dirname(os.path.abspath(__file__))
# 依存される順。ここに無いモジュールは最後に読み込み直す
_ORDER = ("utils", "ap_theory", "autophys", "ops_ap_presets", "properties", "fast_pmx", "fx_surface", "fx_shader", "ops_preview", "ops_list",
          "ops_physics", "ops_io", "ops_sdef", "ops_validate", "ops_autophys", "ops_semistd",
          "ops_ap_frames", "ops_jrange", "ops_autobone", "weight_color", "sel_only", "body_fit", "ui", "dev_reload")
_INTERVAL = 1.0
_SETTLE = 2.0
_IDLE_MS = 2000
_MARGIN = 24                # ウィンドウ座標の誤差を見込んだ余白（ピクセル）

_st = {"loaded": None, "seen": None, "changed_at": 0.0, "bad": None, "busy": False, "state": ""}


def _stamp():
    """アドオンのファイルの状態。変わったら更新があったということ。"""
    out = []
    try:
        for e in os.scandir(_DIR):
            if e.is_file() and (e.name.endswith(".py") or e.name == "blender_manifest.toml"):
                st = e.stat()
                out.append((e.name, st.st_mtime_ns, st.st_size))
    except OSError:
        return None
    return tuple(sorted(out))


def _version():
    try:
        import tomllib
        with open(os.path.join(_DIR, "blender_manifest.toml"), "rb") as f:
            return str(tomllib.load(f).get("version", ""))
    except Exception:
        return ""


def _status_path():
    return os.path.join(tempfile.gettempdir(), "mmd_pbe_reload_status_%d.json" % os.getpid())


def _write_status(state, **extra):
    _st["state"] = state
    data = {"pid": os.getpid(), "state": state, "version": _version(), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        data["blend"] = bpy.data.filepath       # Blender の起動中（アドオンの登録中）は読めない
    except Exception:
        data["blend"] = ""
    data.update(extra)
    try:
        tmp = _status_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _status_path())
    except OSError:
        pass


def _has_mmd_model():
    return any(getattr(o, "mmd_type", "") == "ROOT" for o in bpy.data.objects)


def _enabled():
    """設定「ファイルが更新されたら自動で読み込み直す」。"""
    try:
        return bool(bpy.context.preferences.addons[PKG].preferences.dev_auto_reload)
    except Exception:
        return True


def _cursor_over_panels(cx, cy, screen_h):
    """マウスが、このアドオンのボタンが並ぶ領域（サイドバー・プロパティ・設定）の上にあるか。"""
    for win in bpy.context.window_manager.windows:
        x = cx - win.x
        y = (screen_h - cy) - win.y
        if not (-_MARGIN <= x <= win.width + _MARGIN and -_MARGIN <= y <= win.height + _MARGIN):
            continue
        for area in win.screen.areas:
            if not (area.x - _MARGIN <= x <= area.x + area.width + _MARGIN
                    and area.y - _MARGIN <= y <= area.y + area.height + _MARGIN):
                continue
            if area.type in {"PROPERTIES", "PREFERENCES"}:
                return True
            for reg in area.regions:
                if reg.type not in {"UI", "TOOL_PROPS", "HUD"} or reg.width <= 1 or reg.height <= 1:
                    continue
                if (reg.x - _MARGIN <= x <= reg.x + reg.width + _MARGIN
                        and reg.y - _MARGIN <= y <= reg.y + reg.height + _MARGIN):
                    return True
    return False


def _why_not_safe():
    """いま読み込み直してはいけない理由。問題なければ空文字。"""
    if os.name != "nt":
        return "Windows 以外では入力の状態を調べられない"
    import ctypes
    from ctypes import wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    # 入力の記録はパソコン全体のものなので、この Blender が前面のときだけ見る
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    fg_pid = wintypes.DWORD(0)
    fg = user32.GetForegroundWindow()
    if fg:
        user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
    if fg_pid.value == os.getpid():
        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return "入力の状態を調べられない"
        kernel32.GetTickCount.restype = wintypes.DWORD
        idle = (kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
        if idle < _IDLE_MS:
            return "操作中"
    for win in bpy.context.window_manager.windows:
        try:
            if len(win.modal_operators):
                return "モーダルの操作中"
        except Exception:
            pass
    pt = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return "マウスの位置を調べられない"
    if _cursor_over_panels(pt.x, pt.y, user32.GetSystemMetrics(1)):
        return "マウスがパネルの上にある"
    return ""


def _syntax_error():
    """アドオンのファイルに構文エラーがあれば、その説明。"""
    for name in sorted(os.listdir(_DIR)):
        if not name.endswith(".py"):
            continue
        try:
            with open(os.path.join(_DIR, name), encoding="utf-8") as f:
                ast.parse(f.read())
        except Exception as e:
            return "%s: %s" % (name, e)
    return ""


def _snapshot():
    """読み込み直しで消えないよう、設定を控える（数値欄の jr_p* はジョイントそのものの値なので除く）。"""
    prefs = {}
    try:
        p = bpy.context.preferences.addons[PKG].preferences
        for k in p.bl_rna.properties.keys():
            if k not in {"rna_type", "bl_idname"}:
                try:
                    prefs[k] = getattr(p, k)
                except Exception:
                    pass
    except Exception:
        pass
    scenes = {}
    for sc in bpy.data.scenes:
        s = getattr(sc, "mmd_pbe", None)
        if s is None:
            continue
        vals = {}
        for k, pr in s.bl_rna.properties.items():
            if (k in {"rna_type", "name"} or k.startswith("jr_p") or pr.is_readonly
                    or pr.type in {"COLLECTION", "POINTER"}):
                continue
            # 一度も設定していない欄は控えない（控えると、新しい既定値の代わりに古い既定値が書き戻される）
            try:
                if not s.is_property_set(k):
                    continue
            except Exception:
                pass
            try:
                v = getattr(s, k)
                vals[k] = tuple(v) if (hasattr(v, "__len__") and not isinstance(v, str)) else v
            except Exception:
                pass
        scenes[sc.name] = vals
    return prefs, scenes


def _restore(prefs, scenes):
    # 値を書き戻している間は、「値を変えたら作り直す」類の処理を止める（ケージの列数・段数など）
    rt = sys.modules.get("_mmd_pbe_runtime")
    if rt is not None:
        rt.ab_no_regrid = True
    try:
        _restore_values(prefs, scenes)
    finally:
        if rt is not None:
            rt.ab_no_regrid = False


def _restore_values(prefs, scenes):
    try:
        p = bpy.context.preferences.addons[PKG].preferences
        for k, v in prefs.items():
            try:
                if getattr(p, k) != v:
                    setattr(p, k, v)
            except Exception:
                pass
    except Exception:
        pass
    for name, vals in scenes.items():
        sc = bpy.data.scenes.get(name)
        s = getattr(sc, "mmd_pbe", None) if sc is not None else None
        if s is None:
            continue
        for k, v in vals.items():
            try:
                cur = getattr(s, k)
                cur = tuple(cur) if (hasattr(cur, "__len__") and not isinstance(cur, str)) else cur
                if cur != v:
                    setattr(s, k, v)
            except Exception:
                pass


def _reload_now():
    """アドオンを読み込み直す。失敗したら例外を投げる。"""
    prefs, scenes = _snapshot()
    addon_utils.disable(PKG)
    done = set()
    for sub in _ORDER:
        m = sys.modules.get(PKG + "." + sub)
        if m is not None:
            importlib.reload(m)
            done.add(m.__name__)
    for name in sorted(n for n in sys.modules if n.startswith(PKG + ".")):
        if name not in done:
            importlib.reload(sys.modules[name])
    importlib.reload(sys.modules[PKG])
    mod = addon_utils.enable(PKG)
    if mod is None:
        raise RuntimeError("アドオンを有効にできませんでした")
    _restore(prefs, scenes)
    # 重なり検出のタイマーは読み込み直しで止まるので、オンのシーンがあれば動かし直す
    try:
        from . import utils
        if any(getattr(getattr(sc, "mmd_pbe", None), "overlap_check", False) for sc in bpy.data.scenes):
            if not bpy.app.timers.is_registered(utils._overlap_timer):
                bpy.app.timers.register(utils._overlap_timer, first_interval=0.05)
    except Exception:
        pass
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                area.tag_redraw()
    except Exception:
        pass


def _watch():
    if _st["busy"]:
        return _INTERVAL
    try:
        cur = _stamp()
        if cur is None or cur == _st["loaded"] or cur == _st["bad"]:
            return _INTERVAL
        now = time.time()
        if cur != _st["seen"]:
            _st["seen"], _st["changed_at"] = cur, now      # 書き込みの途中かもしれないので待つ
            return 0.5
        if now - _st["changed_at"] < _SETTLE or not _enabled() or not _has_mmd_model():
            return 0.5
        why = _why_not_safe()
        if why:
            if why != _st["state"]:
                _write_status(why)
            return 0.5
        err = _syntax_error()
        if err:
            _st["bad"] = cur
            _write_status("構文エラーのため読み込まない", error=err)
            print("MMD Setup Studio: 構文エラーのため読み込みませんでした:", err)
            return _INTERVAL
    except Exception:
        return _INTERVAL
    _st["busy"] = True
    try:
        _reload_now()
    except Exception:
        tb = traceback.format_exc()
        print("MMD Setup Studio: 読み込み直しに失敗しました\n" + tb)
        _st.update(busy=False, bad=_stamp())     # 次の更新で、もう一度試す
        _write_status("失敗", error=tb[-1500:])
        return _INTERVAL
    _write_status("読み込み直しました")
    return None                 # 新しいモジュールの start() が、続きを見張る


def start():
    if bpy.app.background:
        return
    # 開発用の見張り。git の記録がある開発中のフォルダだけで動かす（配布 zip から入れた先では動かさない）
    if not os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".git")):
        return
    _st.update(loaded=_stamp(), seen=None, bad=None, busy=False)
    # 再読み込み前の古い見張りが残っていても、それは自分で終わる（_watch が None を返す）
    if not bpy.app.timers.is_registered(_watch):
        bpy.app.timers.register(_watch, first_interval=_INTERVAL, persistent=True)
    _write_status("起動")


def stop():
    # 自分の中から読み込み直している最中は、タイマーの解除を _watch の戻り値に任せる
    if _st["busy"]:
        return
    try:
        if bpy.app.timers.is_registered(_watch):
            bpy.app.timers.unregister(_watch)
    except Exception:
        pass
