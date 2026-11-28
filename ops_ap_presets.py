# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - ops_ap_presets module
#
# 自動物理の「自作プリセット」。
#   ・いまの設定に名前を付けて保存する（追加）
#   ・「2. プリセット」のプルダウンに、組み込みの下へ並べる
#   ・いらなくなったものを削除する
# 作る物理の分類（以前の「用途タグ」）もプリセットで決まる。
#   組み込みはキー（SKIRT など）、追加プリセットは「USER:名前」が剛体・ジョイントの目印になる。
#   追加プリセットごとのグループ番号などは、シーンの ap_user_grps に1行ずつ持つ（6章の表）。
# 保存先は Blender の設定フォルダ（config/mmd_setup_studio/ap_presets。前の名前のフォルダからは自動で写す）。
# .blend ごとではなく Blender 全体で共有され、アドオンを入れ直しても残る。
# 1プリセット＝1つの JSON ファイル。中身は設定値だけで、コードは実行しない。

import bpy
import json
import os
import math
import zlib
import xml.etree.ElementTree as ET
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper
from .autophys import _AP_SINGLE_STRAND, _AP_GROUP_KEY, _AP_USER_PREFIX

_AP_UP_EXT = ".json"
_AP_UP_BAD_CHARS = '\\/:*?"<>|'
_AP_UP_FORMAT = 1

# プルダウン（ap_preset）での自作プリセットの識別子は「USER:名前」
_AP_UP_PREFIX = _AP_USER_PREFIX

# 組み込みのプリセット。番号は以前の固定リストの並び順と同じ。
_AP_PRESET_BUILTIN_ITEMS = [
    ("SKIRT", "スカート", "横ジョイントあり・円周を閉じる・自己衝突あり", "NONE", 0),
    ("HAIR", "髪", "縦ジョイントのみ・自己衝突なし", "NONE", 1),
    ("SLEEVE", "袖・裾", "横ジョイントあり・円周を閉じる", "NONE", 2),
    ("RIBBON", "紐・リボン", "縦ジョイントのみ・軽く柔らかい", "NONE", 3),
    ("CHAIN", "チェーン",
     "鎖・チェーン用。両端がモデルにつながった鎖（両側からボーンを伸ばして合流させた作り）は、合流点をジョイントでつなぎ、"
     "両端は動きを小さく、真ん中へ行くほど大きく動くようにする。片側だけつながった鎖は、根元から先へ向かって大きく動く", "NONE", 8),
    ("TAIL", "尻尾", "縦ジョイントのみ・太めのカプセル", "NONE", 4),
    ("BREAST", "胸", "1段のみ・バネで戻す", "NONE", 5),
    ("KEEP", "形状キープ",
     "重力で垂れず、動くと全方向に揺れて元の形へ戻る（SpringBone に近い動き）。"
     "立った耳・上向きの尻尾・はねた髪のように、物理を入れても元の形を保ちたいもの向き", "NONE", 6),
]
_AP_PRESET_DEFAULT = "SKIRT"
_AP_BUILTIN_KEYS = {it[0] for it in _AP_PRESET_BUILTIN_ITEMS}

# 保存しない項目（作業の対象や編集中の種類を選ぶ欄。設定値ではない）
_AP_UP_SKIP = {"ap_preset", "ap_preset_key", "ap_user_preset", "ap_group",
               "ap_joint_edit", "ap_grad_scope", "ap_pen_scope",
               "ap_unit_active", "ap_unit_name"}

# 以前の版のプリセットに入っている、いまは使わない項目（読み込み時は黙って飛ばす）
_AP_UP_LEGACY = {"ap_group", "ap_preset", "ap_preset_key", "ap_user_preset",
                 "ap_pen_body_share", "ap_hardness",
                 "ap_grp_num_float", "ap_grp_self_float", "ap_grp_body_float",
                 "ap_grp_num_mcloth", "ap_grp_self_mcloth", "ap_grp_body_mcloth",
                 "ap_grp_num_nosag", "ap_grp_self_nosag", "ap_grp_body_nosag"}

# 更新コールバックがほかの値を書き換える項目。先に入れて、あとから保存値で上書きする。
_AP_UP_FIRST = ()

# 区分の表示名
_AP_UP_SECTION_LABELS = {
    "MAIN": "剛体とジョイント",
    "PEN": "貫通回避",
    "GROUP": "グループ分け・ガード",
    "BODY": "体の基礎剛体",
}


def _ap_up_section(ident):
    """プロパティ名 → 区分（MAIN / PEN / GROUP / BODY）。保存対象外は None。"""
    if not ident.startswith("ap_") or ident in _AP_UP_SKIP:
        return None
    if ident.startswith(("ap_body_", "ap_cage_")):
        return "BODY"
    if ident.startswith(("ap_grp_", "ap_guard_")) or ident == "ap_mask_mode":
        return "GROUP"
    if ident.startswith("ap_pen_") or ident == "ap_margin":
        return "PEN"
    return "MAIN"


def _ap_up_dir(create=False):
    """自作プリセットの保存フォルダ（config/mmd_setup_studio/ap_presets）。
    前の名前（mmd_physics_batch_editor）のフォルダにあって、新しいフォルダがまだ無ければ、最初の 1 回だけ写す。"""
    new = bpy.utils.user_resource("CONFIG", path=os.path.join("mmd_setup_studio", "ap_presets"), create=False) or ""
    if new and not os.path.isdir(new):
        old = bpy.utils.user_resource("CONFIG", path=os.path.join("mmd_physics_batch_editor", "ap_presets"),
                                      create=False) or ""
        if old and os.path.isdir(old):
            try:
                import shutil
                shutil.copytree(old, new)
            except OSError:
                pass
    sub = os.path.join("mmd_setup_studio", "ap_presets")
    return bpy.utils.user_resource("CONFIG", path=sub, create=create) or ""


def _ap_up_clean_name(name):
    """ファイル名に使えない文字を _ に置き換えた名前を返す。"""
    out = "".join("_" if (c in _AP_UP_BAD_CHARS or ord(c) < 32) else c
                  for c in (name or ""))
    return out.strip().rstrip(".").strip()


def _ap_up_path(name):
    name = _ap_up_clean_name(name)
    if not name:
        return ""
    d = _ap_up_dir()
    return os.path.join(d, name + _AP_UP_EXT) if d else ""


def _ap_up_exists(name):
    p = _ap_up_path(name)
    return bool(p) and os.path.isfile(p)


# ---------------------------------------------------------------------
# 組み込みプリセットの編集
#   組み込みの値はコードの中にあるので、書き換えたぶんを保存フォルダの builtin\<キー>.json に持つ。
#   組み込みを読み込むとき、コードの値のあとにこのファイルの値を重ねる。消せば元の値に戻る。
# ---------------------------------------------------------------------
_AP_BI_SUB = "builtin"
_AP_BI_SECTIONS = {"MAIN", "PEN"}


def _ap_bi_path(key, create=False):
    d = _ap_up_dir(create=create)
    if not d or key not in _AP_BUILTIN_KEYS:
        return ""
    sub = os.path.join(d, _AP_BI_SUB)
    if create:
        os.makedirs(sub, exist_ok=True)
    return os.path.join(sub, key + _AP_UP_EXT)


def _ap_bi_has(key):
    """組み込みプリセット key が編集されているか。"""
    p = _ap_bi_path(key)
    return bool(p) and os.path.isfile(p)


def _ap_bi_values(key):
    """組み込みプリセット key の編集した値。編集していなければ（読めなければ）None。"""
    p = _ap_bi_path(key)
    if not p or not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            vals = json.load(f).get("values")
        return vals if isinstance(vals, dict) else None
    except Exception:
        return None


def _ap_bi_write(key, s):
    """いまの設定 s を、組み込みプリセット key の編集した値として保存する。項目数を返す。"""
    path = _ap_bi_path(key, create=True)
    if not path:
        raise OSError("保存フォルダを作れません")
    vals = _ap_up_collect(s, _AP_BI_SECTIONS)
    data = {"format": _AP_UP_FORMAT, "addon_version": _ap_up_addon_version(), "builtin": key,
            "sections": [k for k in _AP_UP_SECTION_LABELS if k in _AP_BI_SECTIONS], "values": vals}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    _ap_preset_invalidate()
    return len(vals)


def _ap_up_list():
    """保存済みの自作プリセット名（名前順）。"""
    d = _ap_up_dir()
    if not d or not os.path.isdir(d):
        return []
    names = []
    try:
        for fn in os.listdir(d):
            stem, ext = os.path.splitext(fn)
            if ext.lower() == _AP_UP_EXT and stem:
                names.append(stem)
    except OSError:
        return []
    return sorted(names, key=lambda n: n.casefold())


# ---------------------------------------------------------------------
# プルダウン（ap_preset）の中身：組み込み ＋ 区切り線 ＋ 自作プリセット
# ---------------------------------------------------------------------
# Blender は items コールバックが返した文字列を覚えておかないので、
# こちらでリストを持ち続ける（古いリストも捨てずに残す）。
_AP_PRESET_CACHE = {"stamp": None, "items": list(_AP_PRESET_BUILTIN_ITEMS),
                    "names": [], "meta": {}}
_AP_PRESET_KEEP = []


def _ap_up_read_meta(name):
    """プリセットの付帯情報を読む。

    sections … 保存した区分
    base     … 元になった組み込みの種類（SKIRT など）。横ジョイントの自動オンオフと、
               グループの行の初期値に使う。旧形式は保存されていた用途タグを使う。
    group    … 保存時のグループの行 (番号, 自己衝突, 体と衝突)。無ければ None。"""
    meta = {"sections": [], "base": "OTHER", "group": None}
    try:
        with open(_ap_up_path(name), "r", encoding="utf-8") as f:
            data = json.load(f)
        vals = data.get("values") or {}
        secs = data.get("sections")
        meta["sections"] = secs if isinstance(secs, list) else []
        base = data.get("base") or vals.get("ap_group")
        if base in _AP_BUILTIN_KEYS:
            meta["base"] = base
        g = data.get("group")
        if isinstance(g, dict):
            meta["group"] = (max(1, min(16, int(g.get("num", 10)))),
                             bool(g.get("self", False)), bool(g.get("body", True)))
    except Exception:
        pass
    return meta


def _ap_up_item_desc(meta):
    """プルダウンのツールチップ用に、何を保存したプリセットかを返す。"""
    secs = meta.get("sections") or []
    labels = [_AP_UP_SECTION_LABELS[k] for k in _AP_UP_SECTION_LABELS if k in secs]
    return "自作プリセット（%s）" % "・".join(labels) if labels else "自作プリセット"


def _ap_preset_invalidate():
    _AP_PRESET_CACHE["stamp"] = None


def _ap_preset_enum_items():
    """ap_preset の選択肢。保存フォルダが変わったときだけ作り直す。"""
    d = _ap_up_dir()
    try:
        stamp = (d, os.stat(d).st_mtime_ns) if d else (d, 0)
    except OSError:
        stamp = (d, 0)
    try:
        stamp += (os.stat(os.path.join(d, _AP_BI_SUB)).st_mtime_ns,) if d else (0,)
    except OSError:
        stamp += (0,)
    c = _AP_PRESET_CACHE
    if stamp == c["stamp"]:
        return c["items"]
    names = _ap_up_list()
    # 編集した組み込みには印を付ける
    items = [(it[0], it[1] + "（編集済み）", it[2], it[3], it[4]) if _ap_bi_has(it[0]) else it
             for it in _AP_PRESET_BUILTIN_ITEMS]
    used = {it[4] for it in items}
    if names:
        items.append(None)            # 区切り線
    metas = {}
    for n in names:
        metas[n] = _ap_up_read_meta(n)
        # 番号は名前から決める（追加や削除で、ほかのプリセットの番号がずれないように）。
        # 2の24乗より小さくすること。Blender のメニューは選んだ項目の番号を float で受け渡すので、
        # 大きい番号は丸められて別の値になり、どの項目にも一致しなくなる。
        num = 100 + (zlib.crc32(n.encode("utf-8")) & 0x7FFFFF)
        while num in used:
            num += 1
        used.add(num)
        items.append((_AP_UP_PREFIX + n, n, _ap_up_item_desc(metas[n]), "NONE", num))
    _AP_PRESET_KEEP.append(c["items"])
    del _AP_PRESET_KEEP[:-64]
    c["stamp"], c["items"], c["names"], c["meta"] = stamp, items, names, metas
    return items


def _ap_preset_items_cb(self, context):
    return _ap_preset_enum_items()


def _ap_preset_get(self):
    """ap_preset の読み出し。選択は名前（ap_preset_key）で持ち、番号へ引き直す。
    消されたプリセットを指していたら先頭（スカート）に戻す。"""
    key = self.ap_preset_key
    for it in _ap_preset_enum_items():
        if it is not None and it[0] == key:
            return it[4]
    return 0


def _ap_preset_set(self, value):
    key = None
    for it in _ap_preset_enum_items():
        if it is not None and it[4] == value:
            key = it[0]
            break
    if key is None:
        return                  # 見つからないときは、いまの選択のまま（別のプリセットへ飛ばさない）
    self.ap_preset_key = key
    _ap_kind_adjust(self)
    # 選ぶと同時に、そのプリセットの数値も読み込む（1クリック減らす。設定でオフにできる）
    if getattr(self, "ui_preset_autoload", True):
        _ap_load_preset_into(self, key)


# 組み込みプリセットの読み込み処理は ops_autophys にあるので、あちらから入れてもらう
_AP_PRESET_LOADER = [None]


def _ap_load_preset_into(s, key):
    """プリセット key の数値を設定 s へ読み込む（メッセージは出さない）。読めたら True。"""
    if isinstance(key, str) and key.startswith(_AP_UP_PREFIX):
        try:
            vals, _secs = _ap_up_read(key[len(_AP_UP_PREFIX):])
        except Exception:
            return False
        _ap_up_apply(s, vals)
        from .ops_autophys import _ap_preset_no_rev_diag, _ap_retired_off
        _ap_preset_no_rev_diag(s)
        _ap_retired_off(s)
        return True
    fn = _AP_PRESET_LOADER[0]
    try:
        return bool(fn is not None and fn(s, key))
    except Exception:
        return False


def _ap_current_key(s):
    """いま選んでいるプリセットのキー。これから作る物理の目印（以前の用途タグ）になる。
    組み込みは SKIRT など、追加プリセットは USER:名前。消えたものを指していたら先頭に戻す。"""
    key = s.ap_preset_key
    for it in _ap_preset_enum_items():
        if it is not None and it[0] == key:
            return key
    return _AP_PRESET_DEFAULT


def _ap_up_base_of_key(key):
    """プリセットのキー → 元になった組み込みの種類（SKIRT など）。分からなければ OTHER。"""
    if key in _AP_BUILTIN_KEYS:
        return key
    if isinstance(key, str) and key.startswith(_AP_UP_PREFIX):
        _ap_preset_enum_items()
        meta = _AP_PRESET_CACHE["meta"].get(key[len(_AP_UP_PREFIX):])
        if meta:
            return meta.get("base") or "OTHER"
    return "OTHER"


def _ap_kind_adjust(s):
    """プリセットを選び直したときの自動調整。

    髪・紐・尻尾・胸のように1本ずつぶら下がる物理は、横ジョイントを張る相手が
    そもそも無い（張ると隣の房どうしが引っぱり合って暴れる）ので自動で外す。
    スカート・袖裾のように輪になるものは入れ直す。
    追加プリセットは、元になった組み込みの種類で判断する。"""
    try:
        base = _ap_up_base_of_key(s.ap_preset_key)
        if base in _AP_SINGLE_STRAND:
            s.ap_side_joints = False
        elif base in ("SKIRT", "SLEEVE"):
            s.ap_side_joints = True
    except Exception:
        pass


# 以前の「用途タグ」（ap_group）は廃止。古いコードやスクリプト向けに、
# 選択中のプリセットのキーを読み書きする別名として残してある。
def _ap_group_get(self):
    return _ap_current_key(self)


def _ap_group_set(self, value):
    for it in _ap_preset_enum_items():
        if it is not None and it[0] == value:
            self.ap_preset_key = value
            _ap_kind_adjust(self)
            return


def _ap_up_current(s):
    """プルダウンで自作プリセットを選んでいればその名前、そうでなければ空文字。"""
    key = s.ap_preset_key
    if not key.startswith(_AP_UP_PREFIX):
        return ""
    name = key[len(_AP_UP_PREFIX):]
    _ap_preset_enum_items()
    return name if name in _AP_PRESET_CACHE["names"] else ""


# ---------------------------------------------------------------------
# 追加プリセットごとのグループの行（6章の表）
# ---------------------------------------------------------------------
def _ap_up_row_default(s, name):
    """追加プリセット name の行の初期値 (番号, 自己衝突, 体と衝突)。

    プリセットに保存された行があればそれ。無ければ番号は 10 以降の空き、
    自己衝突・体と衝突は元になった組み込みの種類の設定をまねる。"""
    _ap_preset_enum_items()
    meta = _AP_PRESET_CACHE["meta"].get(name) or {}
    if meta.get("group"):
        return meta["group"]
    used = {e.num for e in s.ap_user_grps}
    num = next((i for i in range(10, 17) if i not in used), 16)
    low = (meta.get("base") or "OTHER").lower()
    return (num, bool(getattr(s, "ap_grp_self_" + low, False)),
            bool(getattr(s, "ap_grp_body_" + low, True)))


def _ap_up_row(s, name):
    """追加プリセット name の行（無ければ None）。"""
    for e in s.ap_user_grps:
        if e.name == name:
            return e
    return None


def _ap_up_groups_pending(s):
    """行のまだ無い追加プリセットがあるか（描画中は書き込めないので判定だけ）。"""
    _ap_preset_enum_items()
    have = {e.name for e in s.ap_user_grps}
    return any(n not in have for n in _AP_PRESET_CACHE["names"])


def _ap_up_sync_groups(s):
    """追加プリセットごとの行を s.ap_user_grps にそろえる。変えたら True。

    ・プリセットがあるのに行が無ければ足す
    ・プリセットが消えていて、その目印の付いた物理もどこにも無ければ行を片付ける"""
    _ap_preset_enum_items()
    names = list(_AP_PRESET_CACHE["names"])
    have = {e.name for e in s.ap_user_grps}
    changed = False
    for n in names:
        if n in have:
            continue
        num, sc, bc = _ap_up_row_default(s, n)
        e = s.ap_user_grps.add()
        e.name, e.num, e.self_col, e.body_col = n, num, sc, bc
        changed = True
    gone = [e.name for e in s.ap_user_grps if e.name not in names]
    if gone:
        in_use = set()
        for o in bpy.data.objects:
            try:
                t = o.get(_AP_GROUP_KEY)
            except Exception:
                t = None
            if isinstance(t, str) and t.startswith(_AP_UP_PREFIX):
                in_use.add(t[len(_AP_UP_PREFIX):])
        for i in range(len(s.ap_user_grps) - 1, -1, -1):
            n = s.ap_user_grps[i].name
            if n in gone and n not in in_use:
                s.ap_user_grps.remove(i)
                changed = True
    return changed


_AP_UP_SYNC = {"pending": False}


def _ap_up_sync_timer():
    _AP_UP_SYNC["pending"] = False
    try:
        for sc in bpy.data.scenes:
            st = getattr(sc, "mmd_pbe", None)
            if st is not None:
                _ap_up_sync_groups(st)
        _ap_up_redraw(bpy.context)
    except Exception:
        pass
    return None


def _ap_up_request_sync():
    """パネルの描画から呼ぶ。描画中は書き込めないので、直後のタイマーで行をそろえる。"""
    if _AP_UP_SYNC["pending"]:
        return
    _AP_UP_SYNC["pending"] = True
    try:
        bpy.app.timers.register(_ap_up_sync_timer, first_interval=0.0)
    except Exception:
        _AP_UP_SYNC["pending"] = False


# ---------------------------------------------------------------------
# 保存と読み込み
# ---------------------------------------------------------------------
def _ap_up_collect(s, sections):
    """設定 s から、指定した区分の値を {プロパティ名: 値} で取り出す。"""
    vals = {}
    for p in s.bl_rna.properties:
        ident = p.identifier
        if _ap_up_section(ident) not in sections:
            continue
        if p.type in {"POINTER", "COLLECTION"}:
            continue
        v = getattr(s, ident)
        if p.type == "ENUM":
            v = sorted(v) if p.is_enum_flag else v
        elif getattr(p, "array_length", 0) > 0:
            v = [round(x, 7) if isinstance(x, float) else x for x in v]
        elif isinstance(v, float):
            v = round(v, 7)
        vals[ident] = v
    return vals


def _ap_up_apply(s, vals):
    """保存値を設定 s へ書き戻す（大きさの欄を書いても、剛体は変えない）。"""
    from . import autophys as _apm
    _apm._AP_DIM_QUIET[0] += 1
    try:
        return _ap_up_apply_inner(s, vals)
    finally:
        _apm._AP_DIM_QUIET[0] -= 1


def _ap_up_apply_inner(s, vals):
    """保存値を設定 s へ書き戻す。戻り値: (入れた数, 入れられなかった名前)。

    いまの版に無い項目や、型・選択肢が合わなくなった項目は飛ばす
    （古い版で作ったプリセットも読めるようにするため）。"""
    props = s.bl_rna.properties
    keys = [k for k in _AP_UP_FIRST if k in vals]
    keys += [k for k in vals if k not in _AP_UP_FIRST]
    done, skipped = 0, []
    # 重力バランサーの無い版で保存した設定を読むときは、オフへ戻す（前に読んだプリセットのオンが残らないように）
    if "ap_shape" in vals and "ap_bal_on" not in vals and props.get("ap_bal_on") is not None:
        s.ap_bal_on = False
    if "ap_shape" in vals and "ap_sup_on" not in vals and props.get("ap_sup_on") is not None:
        s.ap_sup_on = False
    for k in keys:
        if k in _AP_UP_LEGACY:
            continue
        p = props.get(k) if isinstance(k, str) else None
        if p is None or _ap_up_section(k) is None:
            skipped.append(str(k))
            continue
        v = vals[k]
        try:
            if p.type == "ENUM" and p.is_enum_flag:
                v = set(v)
            elif isinstance(v, list):
                v = tuple(v)
            setattr(s, k, v)
            done += 1
        except Exception:
            skipped.append(k)
    return done, skipped


def _ap_up_addon_version():
    """このアドオンの版数。拡張機能のパッケージには bl_info が残らないので
    blender_manifest.toml から読む。読めなければ空のリスト。"""
    try:
        import tomllib
        path = os.path.join(os.path.dirname(__file__), "blender_manifest.toml")
        with open(path, "rb") as f:
            ver = str(tomllib.load(f).get("version", ""))
        return [int(x) for x in ver.split(".")]
    except Exception:
        return []


def _ap_up_write(name, s, sections):
    """プリセットを書き出す。戻り値: (保存した名前, 項目数)。"""
    name = _ap_up_clean_name(name)
    if not name:
        raise ValueError("名前が空です")
    d = _ap_up_dir(create=True)
    if not d:
        raise OSError("保存フォルダを作れません")
    vals = _ap_up_collect(s, sections)
    # 元になった種類と、グループの行（番号・自己衝突・体と衝突）も一緒に書いておく
    base = _ap_up_base_of_key(_ap_current_key(s))
    row = _ap_up_row(s, name)
    if row is not None:
        grp = (row.num, row.self_col, row.body_col)
    else:
        used = {e.num for e in s.ap_user_grps}
        low = base.lower()
        grp = (next((i for i in range(10, 17) if i not in used), 16),
               bool(getattr(s, "ap_grp_self_" + low, False)),
               bool(getattr(s, "ap_grp_body_" + low, True)))
    data = {
        "format": _AP_UP_FORMAT,
        "addon_version": _ap_up_addon_version(),
        "name": name,
        "base": base,
        "group": {"num": int(grp[0]), "self": bool(grp[1]), "body": bool(grp[2])},
        "sections": [k for k in _AP_UP_SECTION_LABELS if k in sections],
        "values": vals,
    }
    path = os.path.join(d, name + _AP_UP_EXT)
    tmp = path + ".tmp"
    # 途中で失敗しても元のファイルを壊さないよう、別名で書いてから置き換える
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    _ap_preset_invalidate()
    return name, len(vals)


def _ap_up_read(name):
    """プリセットを読む。戻り値: (値の辞書, 区分のリスト)。"""
    path = _ap_up_path(name)
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(name)
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    vals = data.get("values") if isinstance(data, dict) else None
    if not isinstance(vals, dict):
        raise ValueError("プリセットの形式が違います")
    secs = data.get("sections")
    return vals, (secs if isinstance(secs, list) else [])


def _ap_up_redraw(context):
    wm = getattr(context, "window_manager", None)
    for win in (wm.windows if wm else ()):
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _ap_up_select(s, name):
    """プルダウンの選択を自作プリセット name に合わせ、グループの行もそろえる。"""
    _ap_preset_invalidate()
    s.ap_preset_key = _AP_UP_PREFIX + _ap_up_clean_name(name)
    _ap_up_sync_groups(s)


def _ap_up_load(op, context, name):
    """自作プリセット name を読み込み、結果を op.report で知らせる。
    オペレータの戻り値（{"FINISHED"} か {"CANCELLED"}）を返す。"""
    s = context.scene.mmd_pbe
    try:
        vals, secs = _ap_up_read(name)
    except FileNotFoundError:
        op.report({"ERROR"}, "自作プリセット「%s」が見つかりません" % name)
        return {"CANCELLED"}
    except Exception as e:
        op.report({"ERROR"}, "自作プリセット「%s」を読めません: %s" % (name, e))
        return {"CANCELLED"}
    done, skipped = _ap_up_apply(s, vals)
    from .ops_autophys import _ap_preset_no_rev_diag, _ap_retired_off
    _ap_preset_no_rev_diag(s)
    _ap_retired_off(s)
    _ap_up_select(s, name)
    _ap_up_redraw(context)
    if skipped:
        op.report({"WARNING"}, "自作プリセット「%s」を読み込みました（%d 項目。"
                  "いまの版に合わない %d 項目は飛ばしました）"
                  % (name, done, len(skipped)))
    else:
        op.report({"INFO"}, "自作プリセット「%s」を読み込みました（%d 項目）"
                  % (name, done))
    return {"FINISHED"}


def _ap_up_unused_name(base):
    """base をもとに、まだ使われていないプリセット名を返す。"""
    base = _ap_up_clean_name(base) or "新しいプリセット"
    if not _ap_up_exists(base):
        return base
    n = 2
    while _ap_up_exists("%s %d" % (base, n)):
        n += 1
    return "%s %d" % (base, n)


def _ap_preset_label(key):
    """プリセットのキー → 表示名（編集済みの印は付けない）。"""
    for it in _AP_PRESET_BUILTIN_ITEMS:
        if it[0] == key:
            return it[1]
    for it in _ap_preset_enum_items():
        if it is not None and it[0] == key:
            return it[1]
    return ""


class MMDPBE_OT_ap_user_preset_save(Operator):
    bl_idname = "mmd_pbe.ap_user_preset_save"
    bl_label = "プリセットを新規作成"
    bl_description = ("いまの自動物理の設定に名前を付けて、新しいプリセットを作る。"
                      "作ったものは左のプルダウンに並び、ほかの .blend からも読み込める。"
                      "すでにあるプリセットを更新するときは、隣の上書きボタンを使う")
    bl_options = {"REGISTER"}

    name: StringProperty(name="名前", default="")
    inc_pen: BoolProperty(
        name="貫通回避の設定も含める", default=True,
        description="「8. 貫通回避」の設定も一緒に保存する")
    inc_group: BoolProperty(
        name="グループ分け・ガードの設定も含める", default=False,
        description="「6. グループ / 干渉」のグループ番号や布受けガードの設定も一緒に保存する")
    inc_body: BoolProperty(
        name="体の基礎剛体の設定も含める", default=False,
        description="「1. 体の基礎剛体」の設定も一緒に保存する")

    def invoke(self, context, event):
        # 選んでいるプリセットの名前をもとに、まだ使われていない名前を初期値にする
        s = context.scene.mmd_pbe
        self.name = _ap_up_unused_name(_ap_preset_label(_ap_current_key(s)))
        return context.window_manager.invoke_props_dialog(self, width=340, title="プリセットを新規作成",
                                                          confirm_text="作成")

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "name")
        col.label(text="保存する内容:")
        sub = col.column(align=True)
        sub.label(text="剛体とジョイントの設定（2〜5章）", icon="CHECKMARK")
        sub.prop(self, "inc_pen")
        sub.prop(self, "inc_group")
        sub.prop(self, "inc_body")
        clean = _ap_up_clean_name(self.name)
        if clean and _ap_up_exists(clean):
            col.label(text="同じ名前のプリセットがあります。別の名前にしてください", icon="ERROR")

    def execute(self, context):
        s = context.scene.mmd_pbe
        if not _ap_up_clean_name(self.name):
            self.report({"ERROR"}, "プリセットの名前を入れてください")
            return {"CANCELLED"}
        sections = {"MAIN"}
        if self.inc_pen:
            sections.add("PEN")
        if self.inc_group:
            sections.add("GROUP")
        if self.inc_body:
            sections.add("BODY")
        if _ap_up_exists(self.name):
            self.report({"ERROR"}, "プリセット「%s」はすでにあります。別の名前にするか、上書きボタンを使ってください"
                        % _ap_up_clean_name(self.name))
            return {"CANCELLED"}
        try:
            name, n = _ap_up_write(self.name, s, sections)
        except Exception as e:
            self.report({"ERROR"}, "プリセットを保存できませんでした: %s" % e)
            return {"CANCELLED"}
        _ap_up_select(s, name)
        _ap_up_redraw(context)
        self.report({"INFO"}, "プリセット「%s」を作成しました（%d 項目）" % (name, n))
        return {"FINISHED"}


class MMDPBE_OT_ap_user_preset_overwrite(Operator):
    bl_idname = "mmd_pbe.ap_user_preset_overwrite"
    bl_label = "プリセットを上書き"
    bl_description = ("プルダウンで選んでいるプリセットを、いまの設定で上書きする。"
                      "自作プリセットの保存する内容（貫通回避・グループ分け・体の基礎剛体を含めるか）は、作ったときのまま。"
                      "組み込みプリセットも上書きでき、隣のボタンで元の値へ戻せる")
    bl_options = {"REGISTER"}

    name: StringProperty(default="", options={"HIDDEN"})

    def invoke(self, context, event):
        s = context.scene.mmd_pbe
        name = self.name or _ap_up_current(s)
        if name:
            msg = "「%s」を、いまの設定で上書きしますか？" % name
        else:
            msg = "組み込みの「%s」を、いまの設定で上書きしますか？（元の値へ戻せます）" % _ap_preset_label(_ap_current_key(s))
        return context.window_manager.invoke_confirm(
            self, event, title="プリセットを上書き", message=msg, confirm_text="上書き")

    def execute(self, context):
        s = context.scene.mmd_pbe
        name = self.name or _ap_up_current(s)
        if not name:
            key = _ap_current_key(s)
            try:
                n = _ap_bi_write(key, s)
            except Exception as e:
                self.report({"ERROR"}, "プリセットを保存できませんでした: %s" % e)
                return {"CANCELLED"}
            _ap_up_redraw(context)
            self.report({"INFO"}, "組み込みの「%s」を上書きしました（%d 項目）" % (_ap_preset_label(key), n))
            return {"FINISHED"}
        if not _ap_up_exists(name):
            self.report({"ERROR"}, "自作プリセット「%s」が見つかりません" % name)
            return {"CANCELLED"}
        sections = set(_ap_up_read_meta(name).get("sections") or ()) & set(_AP_UP_SECTION_LABELS)
        sections.add("MAIN")
        try:
            saved, n = _ap_up_write(name, s, sections)
        except Exception as e:
            self.report({"ERROR"}, "プリセットを保存できませんでした: %s" % e)
            return {"CANCELLED"}
        _ap_up_select(s, saved)
        _ap_up_redraw(context)
        self.report({"INFO"}, "プリセット「%s」を上書きしました（%d 項目）" % (saved, n))
        return {"FINISHED"}


class MMDPBE_OT_ap_builtin_preset_reset(Operator):
    bl_idname = "mmd_pbe.ap_builtin_preset_reset"
    bl_label = "組み込みプリセットを元に戻す"
    bl_description = ("プルダウンで選んでいる組み込みプリセットの編集を取り消して、元の値へ戻す。"
                      "いまの設定の数値も元の値になる。作った物理は変わらない")
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if _ap_bi_has(_ap_current_key(context.scene.mmd_pbe)):
            return True
        cls.poll_message_set("このプリセットは編集されていません")
        return False

    def invoke(self, context, event):
        key = _ap_current_key(context.scene.mmd_pbe)
        return context.window_manager.invoke_confirm(
            self, event, title="組み込みプリセットを元に戻す",
            message="組み込みの「%s」を元の値へ戻しますか？" % _ap_preset_label(key), confirm_text="元に戻す")

    def execute(self, context):
        s = context.scene.mmd_pbe
        key = _ap_current_key(s)
        try:
            os.remove(_ap_bi_path(key))
        except OSError as e:
            self.report({"ERROR"}, "元に戻せませんでした: %s" % e)
            return {"CANCELLED"}
        _ap_preset_invalidate()
        _ap_load_preset_into(s, key)
        _ap_up_redraw(context)
        self.report({"INFO"}, "組み込みの「%s」を元の値へ戻しました" % _ap_preset_label(key))
        return {"FINISHED"}


class MMDPBE_OT_ap_user_preset_load(Operator):
    bl_idname = "mmd_pbe.ap_user_preset_load"
    bl_label = "自作プリセットを読み込む"
    bl_description = "追加しておいた自作プリセットの設定を読み込む"
    bl_options = {"REGISTER", "UNDO"}

    name: StringProperty(default="", options={"HIDDEN"})

    def execute(self, context):
        name = self.name or _ap_up_current(context.scene.mmd_pbe)
        return _ap_up_load(self, context, name)


class MMDPBE_OT_ap_user_preset_delete(Operator):
    bl_idname = "mmd_pbe.ap_user_preset_delete"
    bl_label = "自作プリセットを削除"
    bl_description = ("プルダウンで選んでいる自作プリセットを削除する"
                      "（組み込みのプリセットは消せない。いまの設定値も、作った物理も変わらない）")
    bl_options = {"REGISTER"}

    name: StringProperty(default="", options={"HIDDEN"})

    def invoke(self, context, event):
        name = self.name or _ap_up_current(context.scene.mmd_pbe)
        return context.window_manager.invoke_confirm(
            self, event, title="自作プリセットを削除",
            message="「%s」を削除しますか？" % name, confirm_text="削除")

    def execute(self, context):
        s = context.scene.mmd_pbe
        name = self.name or _ap_up_current(s)
        path = _ap_up_path(name)
        if not path or not os.path.isfile(path):
            self.report({"ERROR"}, "自作プリセット「%s」が見つかりません" % name)
            return {"CANCELLED"}
        try:
            os.remove(path)
        except OSError as e:
            self.report({"ERROR"}, "削除できませんでした: %s" % e)
            return {"CANCELLED"}
        base = _ap_up_base_of_key(_AP_UP_PREFIX + _ap_up_clean_name(name))
        _ap_preset_invalidate()
        if s.ap_preset_key == _AP_UP_PREFIX + _ap_up_clean_name(name):
            # 消したものを選んでいたら、元になった組み込みへ戻す
            s.ap_preset_key = base if base in _AP_BUILTIN_KEYS else _AP_PRESET_DEFAULT
        _ap_up_sync_groups(s)
        _ap_up_redraw(context)
        self.report({"INFO"}, "自作プリセット「%s」を削除しました" % name)
        return {"FINISHED"}


class MMDPBE_OT_ap_user_preset_folder(Operator):
    bl_idname = "mmd_pbe.ap_user_preset_folder"
    bl_label = "保存フォルダを開く"
    bl_description = ("自作プリセットの保存フォルダを開く。"
                      "中の .json を別のPCへコピーすればプリセットを持ち運べる")
    bl_options = {"REGISTER"}

    def execute(self, context):
        d = _ap_up_dir(create=True)
        if not d:
            self.report({"ERROR"}, "保存フォルダを作れません")
            return {"CANCELLED"}
        bpy.ops.wm.path_open(filepath=d)
        return {"FINISHED"}


class MMDPBE_OT_ap_preset_pick(Operator):
    bl_idname = "mmd_pbe.ap_preset_pick"
    bl_label = "このプリセットを選ぶ"
    bl_description = ("このプリセットを選ぶ（上のプルダウンで選ぶのと同じ）。"
                      "これから作る物理と、グラデーション・貫通回避などの対象がこのプリセットになる")
    bl_options = {"REGISTER", "UNDO"}

    group: StringProperty(default="", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        try:
            s.ap_preset = self.group
        except Exception:
            self.report({"ERROR"}, "プリセット「%s」が見つかりません" % self.group)
            return {"CANCELLED"}
        _ap_up_redraw(context)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 数値プリセット
#   「数値（質量・減衰・回転制限・バネ）」の欄だけを、読み込む・保存する。
#   形・列のつなぎ方・貫通回避など、ほかの設定と、選んでいるプリセット（作る物理の分類）は変えない。
#   ・組み込み: 組み込みプリセット（スカート・髪 …）の数値の部分だけ
#   ・自作: いまの数値に名前を付けて保存したもの（保存フォルダの ap_num_presets\<名前>.json）
#   プルダウンの識別子は、組み込みが「B:キー」、自作が「U:名前」。
# ---------------------------------------------------------------------
_NP_SUB = "ap_num_presets"
_NP_KEEP = []           # EnumProperty の項目の文字列を Python 側で持っておく（Blender が参照を持たないため）


def _np_props(s):
    """「数値」の欄にある設定の名前（縦・横・斜めの 根元・末端 を含む）。"""
    names = ["ap_grad_mass", "ap_mass_top", "ap_mass_bottom",
             "ap_grad_damp", "ap_lin_damp_top", "ap_lin_damp_bottom", "ap_ang_damp_top", "ap_ang_damp_bottom",
             "ap_grad_ang", "ap_grad_lin", "ap_grad_spring"]
    for pre in ("", "s_", "d_"):
        for nm in ("ang_lower", "ang_upper", "lin_lower", "lin_upper", "spring_lin", "spring_ang"):
            for end in ("top", "bottom"):
                names.append("ap_%s%s_%s" % (pre, nm, end))
    props = s.bl_rna.properties
    return [n for n in names if props.get(n) is not None]


def _np_collect(s):
    out = {}
    for n in _np_props(s):
        v = getattr(s, n)
        try:
            out[n] = [float(x) for x in v]
        except TypeError:
            out[n] = v
    return out


def _np_apply(s, vals):
    """数値の項目だけを s へ入れる。入れた数を返す（知らない項目・型の合わない項目は飛ばす）。"""
    n = 0
    for k in _np_props(s):
        if k not in vals:
            continue
        try:
            v = vals[k]
            setattr(s, k, tuple(v) if isinstance(v, (list, tuple)) else v)
            n += 1
        except Exception:
            pass
    return n


def _np_dir(create=False):
    d = _ap_up_dir(create=create)
    if not d:
        return ""
    sub = os.path.join(d, _NP_SUB)
    if create:
        os.makedirs(sub, exist_ok=True)
    return sub


def _np_path(name, create=False):
    name = _ap_up_clean_name(name)
    d = _np_dir(create=create)
    return os.path.join(d, name + _AP_UP_EXT) if (name and d) else ""


def _np_user_names():
    d = _np_dir()
    if not d or not os.path.isdir(d):
        return []
    try:
        return sorted(f[:-len(_AP_UP_EXT)] for f in os.listdir(d) if f.lower().endswith(_AP_UP_EXT))
    except OSError:
        return []


def _np_items(self=None, context=None):
    """プルダウンの項目。組み込みの数値 → 自作の順。"""
    items = [("B:" + key, label, "プリセット「%s」の数値だけを読み込む" % label, "NONE", i)
             for i, (key, label, _d, _ic, _n) in enumerate(_AP_PRESET_BUILTIN_ITEMS)]
    for name in _np_user_names():
        # 番号は名前から決める（並びが変わっても、選んでいるものがずれないように）
        items.append(("U:" + name, name, "保存した数値「%s」を読み込む" % name, "FILE",
                      1000 + (zlib.crc32(name.encode("utf-8")) & 0x3FFFFFFF)))
    _NP_KEEP[:] = [items]
    return items


def _np_builtin_values(s, key):
    """組み込みプリセット key の数値の部分。ほかの設定は変えない（いったん読み込んで、元へ戻す）。知らないキーなら None。"""
    from . import ops_autophys as _oa
    if key not in _oa._AP_PRESETS:
        return None
    skip = set(_AP_UP_SKIP)
    saved = []
    for p in s.bl_rna.properties:
        ident = p.identifier
        if not ident.startswith("ap_") or ident in skip or p.is_readonly or p.type in {"POINTER", "COLLECTION"}:
            continue
        v = getattr(s, ident)
        if p.type == "ENUM" and p.is_enum_flag:
            v = set(v)
        elif getattr(p, "array_length", 0) > 0:
            v = tuple(v)
        saved.append((ident, v))
    try:
        _oa._ap_load_builtin_preset(s, key)
        vals = _np_collect(s)
    finally:
        num = set(_np_props(s))
        for ident, v in saved:
            if ident in num:
                continue            # 数値は、このあと呼び出し側が入れる
            try:
                if getattr(s, ident) != v:
                    setattr(s, ident, v)
            except Exception:
                pass
        for ident, v in saved:
            if ident in num:
                try:
                    setattr(s, ident, v)
                except Exception:
                    pass
    return vals


class MMDPBE_OT_np_load(Operator):
    bl_idname = "mmd_pbe.np_load"
    bl_label = "数値を読み込む"
    bl_description = ("選んだ数値プリセットを、「数値」の欄（質量・減衰・回転制限・移動制限・バネ。縦・横・斜めとも）へ読み込む。"
                      "形や列のつなぎ方など、ほかの設定は変えない")
    bl_options = {"REGISTER", "UNDO"}

    preset: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        key = self.preset or s.np_preset
        if key.startswith("B:"):
            vals = _np_builtin_values(s, key[2:])
            label = next((it[1] for it in _AP_PRESET_BUILTIN_ITEMS if it[0] == key[2:]), key[2:])
        elif key.startswith("U:"):
            label = key[2:]
            try:
                with open(_np_path(label), "r", encoding="utf-8") as f:
                    vals = json.load(f).get("values")
            except Exception:
                vals = None
        else:
            vals, label = None, key
        if not isinstance(vals, dict):
            self.report({"ERROR"}, "数値プリセット「%s」を読み込めません" % label)
            return {"CANCELLED"}
        n = _np_apply(s, vals)
        _ap_up_redraw(context)
        self.report({"INFO"}, "数値「%s」を読み込みました（%d 項目）" % (label, n))
        return {"FINISHED"}


class MMDPBE_OT_np_save(Operator):
    bl_idname = "mmd_pbe.np_save"
    bl_label = "数値を保存"
    bl_description = "いまの「数値」の欄（縦・横・斜めとも）に、名前を付けて保存する。同じ名前があれば上書きする"
    bl_options = {"REGISTER"}

    name: StringProperty(name="名前", default="")

    def invoke(self, context, event):
        cur = context.scene.mmd_pbe.np_preset
        if not self.name and cur.startswith("U:"):
            self.name = cur[2:]             # 自作を選んでいれば、その名前で上書きしやすくする
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, context):
        self.layout.prop(self, "name")
        if self.name and os.path.isfile(_np_path(self.name)):
            self.layout.label(text="同じ名前があります。上書きします", icon="ERROR")

    def execute(self, context):
        s = context.scene.mmd_pbe
        name = _ap_up_clean_name(self.name)
        if not name:
            self.report({"ERROR"}, "名前を入れてください")
            return {"CANCELLED"}
        path = _np_path(name, create=True)
        if not path:
            self.report({"ERROR"}, "保存フォルダを作れません")
            return {"CANCELLED"}
        vals = _np_collect(s)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"format": _AP_UP_FORMAT, "kind": "numbers", "values": vals}, f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.report({"ERROR"}, "保存できませんでした: %s" % e)
            return {"CANCELLED"}
        _np_items()
        try:
            s.np_preset = "U:" + name
        except Exception:
            pass
        _ap_up_redraw(context)
        self.report({"INFO"}, "数値「%s」を保存しました（%d 項目）" % (name, len(vals)))
        return {"FINISHED"}


class MMDPBE_OT_np_delete(Operator):
    bl_idname = "mmd_pbe.np_delete"
    bl_label = "数値プリセットを削除"
    bl_description = "保存した数値プリセットを削除する（組み込みは削除できない）"
    bl_options = {"REGISTER"}

    name: StringProperty(default="", options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        cur = context.scene.mmd_pbe.np_preset
        name = self.name or (cur[2:] if cur.startswith("U:") else "")
        if not name:
            self.report({"WARNING"}, "組み込みの数値は削除できません")
            return {"CANCELLED"}
        self.name = name
        return context.window_manager.invoke_confirm(
            self, event, title="数値プリセットを削除", message="「%s」を削除しますか？" % name, confirm_text="削除")

    def execute(self, context):
        s = context.scene.mmd_pbe
        cur = s.np_preset
        name = self.name or (cur[2:] if cur.startswith("U:") else "")
        path = _np_path(name) if name else ""
        if not path or not os.path.isfile(path):
            self.report({"ERROR"}, "保存した数値プリセット「%s」が見つかりません" % name)
            return {"CANCELLED"}
        try:
            os.remove(path)
        except OSError as e:
            self.report({"ERROR"}, "削除できませんでした: %s" % e)
            return {"CANCELLED"}
        if cur == "U:" + name:
            try:
                s.np_preset = "B:" + _AP_PRESET_DEFAULT
            except Exception:
                pass
        _ap_up_redraw(context)
        self.report({"INFO"}, "数値プリセット「%s」を削除しました" % name)
        return {"FINISHED"}


# ---------------------------------------------------------------------
# 曲面自動設定プラグイン（PMXEditor 用）の設定ファイル（.xml）を、「数値」の欄へ読み込む
#   プラグインは、剛体・縦 Joint・横 Joint のそれぞれに「左の値」と「右の値（線形補間にチェックした項目だけ）」を持ち、
#   最上段が左の値、最下段が右の値になるように段ごとに等間隔で変える。自動物理の 根元 → 末端 と同じ考え方なので、
#   左の値を根元、右の値を末端へ入れる（線形補間にチェックの無い項目は、末端も左の値）。
#   読み込むもの: 質量・移動減衰・回転減衰・反発・摩擦、縦と横の 回転制限・移動制限・バネ。
#   読み込まないもの: グループと非衝突グループ、剛体の形・種類・大きさ、列数・段数、名前、制御点、斜め（プラグインに無い）。
#
#   軸の向き（プラグインで作ったモデル「シル子」の Joint と、自動物理で作ったスカートの Joint を比べて決めた）:
#     プラグインの Joint は 縦・横とも  X = 円周の向き、Y = 上、Z = 外。
#     自動物理の縦は               X = 円周の向き（逆向き）、Y = 下（ボーンの向き）、Z = 外。
#       → Z を軸に半回転した関係なので、X と Y は下限と上限を入れ替えて符号を反転、Z はそのまま。
#          （プラグインは外へ開く向きが X の＋、自動物理は X の −）
#     自動物理の横は               X = 上、Y = 円周の向き（逆向き）、Z = 外。
#       → 自動物理の X ← プラグインの Y、自動物理の Y ← プラグインの X（下限と上限を入れ替えて符号を反転）、Z はそのまま。
#   移動制限の単位は MMD のまま入れる（自動物理のほかの数値と同じで、モデルの縮尺は掛けない）。
# ---------------------------------------------------------------------
_SE_ROOT = "AMPFileAdapter"
_SE_DAMP_MAX = 0.999999         # 減衰の上限（1.0 だと剛体が動けない）


def _se_text(node, path, default=None):
    e = node.find(path) if node is not None else None
    return e.text.strip() if (e is not None and e.text) else default


def _se_float(node, path, default=0.0):
    try:
        return float(_se_text(node, path))
    except (TypeError, ValueError):
        return default


def _se_bool(node, path):
    return (_se_text(node, path, "false") or "").lower() == "true"


def _se_vec(node, path):
    return tuple(_se_float(node, "%s/%s" % (path, a)) for a in "XYZ")


def _se_pick(base, ln, flags):
    """根元（左の値）と末端。線形補間にチェックした軸だけ、末端を右の値にする。"""
    return tuple(base), tuple(ln[i] if flags[i] else base[i] for i in range(3))


def _se_swap_neg(lo, hi, axes):
    """axes の軸だけ、下限と上限を入れ替えて符号を反転する（軸の向きが逆のとき）。"""
    lo, hi = list(lo), list(hi)
    for i in axes:
        lo[i], hi[i] = 0.0 - hi[i], 0.0 - lo[i]         # 0 が -0 にならないように引き算で書く
    return tuple(lo), tuple(hi)


def _se_joint(upd, base_tag, ln_tag, lerp_tag, pre, side):
    """Joint 1 種類ぶん（縦 or 横）を、自動物理の設定名 → 値 にする。"""
    b, ln, lp = upd.find(base_tag), upd.find(ln_tag), upd.find(lerp_tag)
    if b is None:
        return {}
    if ln is None:
        ln = b
    fl = lambda names: tuple(_se_bool(lp, n) for n in names)
    out = {}
    rad = lambda v: tuple(math.radians(x) for x in v)
    for word, lo_tag, hi_tag, flags, conv in (
            ("ang", "Limit_AngleLow", "Limit_AngleHigh", fl(("AngleX", "AngleY", "AngleZ")), rad),
            ("lin", "Limit_MoveLow", "Limit_MoveHigh", fl(("MoveX", "MoveY", "MoveZ")), tuple)):
        lo_t, lo_b = _se_pick(_se_vec(b, lo_tag), _se_vec(ln, lo_tag), flags)
        hi_t, hi_b = _se_pick(_se_vec(b, hi_tag), _se_vec(ln, hi_tag), flags)
        for end, lo, hi in (("top", lo_t, hi_t), ("bottom", lo_b, hi_b)):
            if side:
                lo, hi = (lo[1], lo[0], lo[2]), (hi[1], hi[0], hi[2])     # X ← Y、Y ← X
                lo, hi = _se_swap_neg(lo, hi, (1,))
            else:
                lo, hi = _se_swap_neg(lo, hi, (0, 1))
            out["ap_%s%s_lower_%s" % (pre, word, end)] = conv(lo)
            out["ap_%s%s_upper_%s" % (pre, word, end)] = conv(hi)
    for word, tag, flags in (("spring_lin", "SpringConst_Move", fl(("SpringMoveX", "SpringMoveY", "SpringMoveZ"))),
                             ("spring_ang", "SpringConst_Rotate", fl(("SpringRotX", "SpringRotY", "SpringRotZ")))):
        top, bot = _se_pick(_se_vec(b, tag), _se_vec(ln, tag), flags)
        for end, v in (("top", top), ("bottom", bot)):
            if side:
                v = (v[1], v[0], v[2])
            out["ap_%s%s_%s" % (pre, word, end)] = tuple(max(0.0, x) for x in v)
    return out


def _se_parse(text):
    """曲面自動設定プラグインの .xml の文字列 → {自動物理の設定名: 値}。このプラグインの設定でなければ None。"""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    upd = root.find("update") if root.tag == _SE_ROOT else None
    if upd is None:
        return None
    out = {}
    body, ln, lp = upd.find("BaseBody"), upd.find("BaseLnBody"), upd.find("BodyLerp")
    if body is not None:
        if ln is None:
            ln = body
        for tag, top_name, bot_name, hi in (("Mass", "ap_mass_top", "ap_mass_bottom", None),
                                            ("PositionDamping", "ap_lin_damp_top", "ap_lin_damp_bottom", _SE_DAMP_MAX),
                                            ("RotationDamping", "ap_ang_damp_top", "ap_ang_damp_bottom", _SE_DAMP_MAX),
                                            ("Restitution", "ap_rest_top", "ap_rest_bottom", 1.0),
                                            ("Friction", "ap_friction", "ap_friction_bottom", 10.0)):
            top = _se_float(body, tag)
            bot = _se_float(ln, tag) if _se_bool(lp, tag) else top
            clamp = (lambda x: max(0.0, x)) if hi is None else (lambda x, hi=hi: max(0.0, min(hi, x)))
            out[top_name], out[bot_name] = clamp(top), clamp(bot)
        # プラグインは、段ごとに同じ量ずつ変える
        out["ap_mass_geo"] = False
        out["ap_grad_mass"] = out["ap_grad_damp"] = True
    jv = _se_joint(upd, "BaseJoint", "BaseLnJoint", "JointLerp", "", False)
    js = _se_joint(upd, "BaseSideJoint", "BaseLnSideJoint", "SideJointLerp", "s_", True)
    out.update(jv)
    out.update(js)
    if jv or js:
        out["ap_grad_ang"] = out["ap_grad_lin"] = out["ap_grad_spring"] = True
    return out or None


def _se_load_file(s, path):
    """.xml を読んで s の数値へ入れる。入れた項目の数を返す（このプラグインの設定でなければ 0）。開けなければ OSError。"""
    with open(path, "rb") as f:
        raw = f.read()
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp932"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeError:
            continue
    vals = _se_parse(text) if text else None
    if not vals:
        return 0
    props = s.bl_rna.properties
    n = 0
    for k, v in vals.items():
        if props.get(k) is None:
            continue
        try:
            setattr(s, k, v)
            n += 1
        except Exception:
            pass
    return n


# 読み込んだ数値を、作るとき・適用するときに書き換える設定（オンなら知らせる）
_SE_OVERRIDES = (("ap_theory_auto", "作るたびに理論値を入れる"), ("ap_spring_auto", "バネを自動で決める"),
                 ("ap_hold_gravity", "垂れる向きを止める"), ("ap_root_open", "根元は外へだけ開く"),
                 ("ap_cols_loosen", "列数に応じてゆるめる"))


class MMDPBE_OT_np_import_se(Operator, ImportHelper):
    bl_idname = "mmd_pbe.np_import_se"
    bl_label = "曲面自動設定の設定を読み込む"
    bl_description = ("PMXEditor の「曲面自動設定プラグイン」の設定ファイル（.xml）を、「数値」の欄へ読み込む。"
                      "剛体の質量・減衰・反発・摩擦と、縦・横 Joint の回転制限・移動制限・バネを、"
                      "左の値は根元、線形補間の右の値は末端へ入れる。"
                      "グループ、剛体の形や大きさ、列数・段数、斜めのジョイントは変えない")
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".xml"
    filter_glob: StringProperty(default="*.xml", options={"HIDDEN"})

    def execute(self, context):
        s = context.scene.mmd_pbe
        name = os.path.basename(self.filepath)
        try:
            n = _se_load_file(s, self.filepath)
        except OSError as e:
            self.report({"ERROR"}, "開けませんでした: %s" % e)
            return {"CANCELLED"}
        if not n:
            self.report({"ERROR"}, "「%s」は曲面自動設定プラグインの設定ファイルではありません" % name)
            return {"CANCELLED"}
        s.se_xml = self.filepath            # 方式「曲面自動」が、プリセットを変えたときに入れ直す
        _ap_up_redraw(context)
        on = [label for key, label in _SE_OVERRIDES if getattr(s, key, False)]
        msg = "「%s」を読み込みました（%d 項目）" % (name, n)
        if on:
            msg += "。オンの設定が一部の数値を書き換えます: " + "、".join(on)
        self.report({"WARNING"} if on else {"INFO"}, msg)
        return {"FINISHED"}


classes = (
    MMDPBE_OT_ap_preset_pick,
    MMDPBE_OT_ap_user_preset_save,
    MMDPBE_OT_ap_user_preset_overwrite,
    MMDPBE_OT_ap_builtin_preset_reset,
    MMDPBE_OT_ap_user_preset_load,
    MMDPBE_OT_ap_user_preset_delete,
    MMDPBE_OT_ap_user_preset_folder,
    MMDPBE_OT_np_load,
    MMDPBE_OT_np_save,
    MMDPBE_OT_np_delete,
    MMDPBE_OT_np_import_se,
)
