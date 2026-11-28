# SPDX-License-Identifier: GPL-3.0-or-later
# MMD Setup Studio - autophys module
#
# 物理の一括自動設定（③）で使う計算部分をまとめたモジュール。
#   ・体の基礎剛体をボーンとメッシュの実形状から作る
#   ・ボーン連鎖（髪・スカートなど）を列ごとに取り出す
#   ・剛体／ジョイントを生成する
#   ・根元→末端のグラデーション設定
#   ・グループ分けと非衝突グループ（干渉設定）の自動決定
#   ・剛体同士がポリゴン単位で貫通しないよう位置と大きさを直す
#
# 重なり判定は既存の _world_aabb / _gjk_intersect / _collides を流用している。

import bpy
import math
import re
from mathutils import Vector, Euler, Matrix

from .utils import (
    _mmd_type, _iter_descendants, _import_mmd_tools_api, _mmd_xzy,
    _link_obj_to_group_collections, _natural_key,
    _world_aabb, _aabb_overlap, _world_verts, _collides,
    _gjk_support, _gjk_intersect, _pmxe_color_rigid_group,
    _is_scene_alive, _model_armature, DAMP_MAX, _clamp_damp,
)


# ---------------------------------------------------------------------
# 用途グループ（物理の目的ごとの分類）
#   key, 表示名, 既定の衝突グループ番号(1-16), 自己衝突させるか, 体と衝突させるか
# ---------------------------------------------------------------------
_AP_PHYS_GROUPS = [
    ("BODY",   "体(基礎)",   1, False, True),
    ("HAIR",   "髪",         2, False, True),
    ("SKIRT",  "スカート",   3, True,  True),
    ("SLEEVE", "袖・裾",     4, True,  True),
    ("RIBBON", "紐・リボン", 5, False, True),
    ("CHAIN",  "チェーン",   10, False, True),
    ("TAIL",   "尻尾",       6, False, True),
    ("BREAST", "胸",         7, False, True),
    ("KEEP",   "形状キープ", 16, False, True),
    ("OTHER",  "その他",     8, False, True),
    ("GUARD",  "布受け(ガード)", 9, False, False),
]

# 1本ずつぶら下がる物理（髪・紐・尻尾・胸）。横ジョイントは使わない。
_AP_SINGLE_STRAND = {"HAIR", "RIBBON", "CHAIN", "TAIL", "BREAST", "KEEP"}

# 追加プリセット（自作）で作った物理の目印は「USER:プリセット名」。
# 組み込みは上の表のキー（SKIRT など）をそのまま使う。
_AP_USER_PREFIX = "USER:"

# 組み込みプリセットの回転制限・減衰・バネの基本の値。数値は PMXE の表記（x, y, z）そのまま。
# 参考モデルの実測値:
#   縦   回転 x±30 y±5 z±15 / 移動 x0 y0.001 z0
#   横   回転 x±15 y±15 z±15 / 移動 x0 y±0.1 z0
#   斜め 横と同じ
# Blender へは _mmd_xzy で (x, z, y) に入れ替えて渡す。
# 参考モデルは段によらず一定なので、根元と末端は同じ値にしてある
# （段で変えたいときは5章の欄で末端側だけ書き換える）。
_AP_HARDNESS = {
    "NORMAL": dict(
        ang=(30.0, 5.0, 15.0), side_ang=(15.0, 15.0, 15.0),
        lin_v=(0.0, 0.001, 0.0), lin_s=(0.0, 0.1, 0.0),
        # 減衰は（根元, 末端）。根元を大きく、末端へ向けて小さくする
        ldamp=(0.99, 0.95), adamp=(0.99, 0.95),
        spring=(10.0, 10.0, 10.0)),
}


def _ap_apply_hardness(s, key):
    """基本の値を 縦・横・斜め それぞれの制限へ流し込む。

    数値は PMXE 表記 (x, y, z)。回転は上下対称、縦の移動だけ上下同値
    （参考モデルが y を 0.001〜0.001 で固定しているのに合わせる）。
    形や質量は変えない（用途プリセット側の役目）。
    用途プリセットのあとに適用されるので、ここの値が最後に残る。"""
    import math as _m
    p = _AP_HARDNESS.get(key)
    if p is None:
        return False
    rad = lambda v: tuple(_m.radians(x) for x in v)
    av, as_ = rad(p["ang"]), rad(p["side_ang"])
    s.ap_grad_ang = True
    s.ap_grad_lin = True
    sets = (("", av, p["lin_v"], True),
            ("s_", as_, p["lin_s"], False),
            ("d_", as_, p["lin_s"], False))
    for pre, ang, lin, lin_same in sets:
        for suf in ("top", "bottom"):
            setattr(s, "ap_%sang_lower_%s" % (pre, suf), tuple(-v for v in ang))
            setattr(s, "ap_%sang_upper_%s" % (pre, suf), ang)
            # 縦は上下とも同じ値、横・斜めは ± で開く
            lo = tuple(lin) if lin_same else tuple(-v for v in lin)
            setattr(s, "ap_%slin_lower_%s" % (pre, suf), lo)
            setattr(s, "ap_%slin_upper_%s" % (pre, suf), tuple(lin))
    s.ap_grad_damp = True
    s.ap_lin_damp_top, s.ap_lin_damp_bottom = p["ldamp"]
    s.ap_ang_damp_top, s.ap_ang_damp_bottom = p["adamp"]
    sp = tuple(p["spring"])
    s.ap_grad_spring = any(sp)
    for pre in ("", "s_", "d_"):
        for suf in ("top", "bottom"):
            setattr(s, "ap_%sspring_ang_%s" % (pre, suf), sp)
    return True


_AP_GROUP_KEY = "mmd_pbe_phys_group"     # 生成した剛体/ジョイントに付ける用途タグ
_AP_LEVEL_KEY = "mmd_pbe_phys_level"     # 連鎖の何段目か（0=根元）
_AP_CHAIN_KEY = "mmd_pbe_phys_chain"     # 連鎖の識別子（円周の何列目か）
_AP_SIDE_KEY = "mmd_pbe_phys_side"       # 横ジョイントの目印（1なら横。旧データ用）
_AP_JKIND_KEY = "mmd_pbe_joint_kind"     # ジョイントの種類 "V"=縦 "S"=横 "D"=斜め "B"=おもりの固定 "H"=長い房の補助
_AP_COLS_KEY = "mmd_pbe_phys_cols"       # その物理を作ったときの列数（0=列数でゆるめる対象外）
_AP_REV_KEY = "mmd_pbe_joint_reverse"    # 逆ジョイント（剛体AとBを入れ替えた写し）の目印
_AP_SIZE0_KEY = "mmd_pbe_size0"          # 貫通の調整で細らせる前の大きさ（下限を決める基準）
_AP_STATIC_MASS = 10.0                   # 体の基礎剛体と布ガードの質量
_AP_BAL_KEY = "mmd_pbe_balancer"         # 重力バランサーのおもり剛体と、それを固定するジョイントの目印（値は持ち主のボーン名）
_AP_SUP_KEY = "mmd_pbe_support"          # 長い房を支える補助ジョイントの目印（値は付け根のボーン名）


_AP_BH_KEY = "mmd_pbe_breast_helper"     # 胸の補助の剛体と、胸を固定するジョイントの目印（値は胸のボーン名）
_AP_BM_KEY = "mmd_pbe_breast_main"       # 補助を挟んだ胸の剛体の目印（値は、つなぎ先の体の剛体の名前）


def _ap_is_balancer(o):
    """重力バランサーのおもり剛体、またはおもりを固定するジョイントか。
    胸の補助の剛体とそのジョイントも、同じ扱いにする（ボーンなし・数値は専用・グラデーションの対象外）。"""
    try:
        return bool(o.get(_AP_BAL_KEY)) or bool(o.get(_AP_BH_KEY))
    except Exception:
        return False


def _ap_is_support(o):
    """長い房を支える補助ジョイントか。"""
    try:
        return bool(o.get(_AP_SUP_KEY))
    except Exception:
        return False


def _ap_joint_kind(o):
    """ジョイントの種類を返す。タグが無い旧データは横フラグから推測する。"""
    k = o.get(_AP_JKIND_KEY)
    if k in ("V", "S", "D", "B"):
        return k
    return "S" if o.get(_AP_SIDE_KEY) else "V"


def _ap_joint_prefix(kind):
    """種類 → プロパティ名の接頭辞。縦は接頭辞なし。"""
    return {"S": "s_", "D": "d_"}.get(kind, "")
_AP_GUARD_KEY = "mmd_pbe_guard_for"      # ガード剛体がどの用途の布を受けるか
_AP_GUARD_UNIT_KEY = "mmd_pbe_guard_unit"      # ガード剛体がどのグループ（一覧の名前）用か。無ければプリセット全体用
_AP_GUARD_MANUAL_KEY = "mmd_pbe_guard_manual"  # 選択範囲から足したガードの目印（自動で作り直しても消さない）


def _ap_guard_owner(o):
    """ガード剛体が受け持つ布の用途キー。ガードでなければ空文字。"""
    try:
        return str(o.get(_AP_GUARD_KEY) or "")
    except Exception:
        return ""


def _ap_guard_unit(o):
    """ガード剛体が受け持つグループ名。グループ用でなければ空文字。"""
    try:
        return str(o.get(_AP_GUARD_UNIT_KEY) or "")
    except Exception:
        return ""


def _ap_guard_is_manual(o):
    """選択範囲から足したガードかどうか。"""
    try:
        return bool(o.get(_AP_GUARD_MANUAL_KEY))
    except Exception:
        return False


def _ap_guards_of(root, unit, key):
    """グループ unit 用のガード剛体。unit が空なら、プリセット key のガードすべて。

    グループ名の付いていない古いガード（プリセット全体用）は、同じプリセットなら含める。
    グループ用を作り直すとき、古いガードと二重にならないようにするため。"""
    out = []
    for o in _iter_descendants(root):
        if _mmd_type(o) != "RIGID_BODY" or _ap_tag_of(o) != "GUARD":
            continue
        gu = _ap_guard_unit(o)
        if unit:
            if gu == unit or (not gu and _ap_guard_owner(o) == key):
                out.append(o)
        elif _ap_guard_owner(o) == key:
            out.append(o)
    return out


def _ap_guard_mask(own_nums):
    """受け持つ布とだけ当たるガードの非衝突マスク（16個、True=その番号と衝突しない）。
    own_nums（1〜16）の番号だけオフ、ほかは全部オン。"""
    m = [True] * 16
    for n in own_nums or ():
        m[max(0, min(15, int(n) - 1))] = False
    return m


def _ap_entry_key(o):
    """グループ割り当ての単位。ガードは「GUARD:用途」で布ごとに分ける。

    手付けモデルは布ごとに別のガードを用意し、別の衝突グループに入れている
    （髪ガード/ﾈｸﾀｲガード/ｽｶｰﾄガード）。ひとつのガードグループに混ぜると、
    髪のガードがスカートまで受け止めてしまう。"""
    if _ap_is_balancer(o):
        return ""           # おもりはどれとも当てない設定のまま（グループの自動設定では触らない）
    t = _ap_tag_of(o)
    if t == "GUARD":
        own = _ap_guard_owner(o)
        return "GUARD:" + own if own else "GUARD"
    return t


def _ap_group_items(self=None, context=None):
    """EnumProperty 用の用途グループ項目。"""
    return [(k, label, "用途: %s" % label) for k, label, _g, _s, _b in _AP_PHYS_GROUPS]


def _ap_group_label(key):
    for k, label, _g, _sc, _cb in _AP_PHYS_GROUPS:
        if k == key:
            return label
    if isinstance(key, str) and key.startswith(_AP_USER_PREFIX):
        return key[len(_AP_USER_PREFIX):]      # 追加プリセットは名前そのもの
    # 削除したプリセットで作った物理がシーンに残っていれば、前の名前で表示する
    return {"FLOAT": "ふわふわ", "MCLOTH": "MagicaCloth風", "NOSAG": "垂れない髪"}.get(key, key)


def _ap_tag(o, group_key, level=None, chain=None):
    """生成物に用途タグを付ける。あとから選択・編集・再設定するための目印。"""
    if o is None:
        return
    try:
        o[_AP_GROUP_KEY] = group_key
        if level is not None:
            o[_AP_LEVEL_KEY] = int(level)
        if chain is not None:
            o[_AP_CHAIN_KEY] = int(chain)
    except Exception:
        pass


def _ap_tag_of(o):
    try:
        return o.get(_AP_GROUP_KEY) or ""
    except Exception:
        return ""


def _ap_tagged(root, group_key=None, mmd_type=None):
    """root配下の、用途タグ付きオブジェクトを返す。group_key=None なら全部。"""
    out = []
    for o in _iter_descendants(root):
        if mmd_type is not None and _mmd_type(o) != mmd_type:
            continue
        t = _ap_tag_of(o)
        if not t:
            continue
        if group_key is None or t == group_key:
            out.append(o)
    return out


def _ap_group_counts(root):
    """用途キー → (剛体数, ジョイント数) の辞書。パネルの一覧表示用。"""
    out = {}
    if root is None:
        return out
    for o in _iter_descendants(root):
        t = _ap_tag_of(o)
        if not t:
            continue
        mt = _mmd_type(o)
        r, j = out.get(t, (0, 0))
        if mt == "RIGID_BODY":
            r += 1
        elif mt == "JOINT":
            j += 1
        else:
            continue
        out[t] = (r, j)
    return out


# ---------------------------------------------------------------------
# 先ボーン（「しっぽ6先」「横髪2先_R」のように、名前が「先」で終わる末端の目印ボーン）
#   連鎖の終点を示すだけのボーンで、ふつうウェイトを持たない。物理は付けない。
#   「先」のあとに付いてよいのは、左右の印（_R .L 右 など）と、Blender の連番（.001）だけ。
#   「髪先1」「髪先2」のように番号が直接続く名前は、先ボーンとはみなさない（連鎖の途中かもしれない）。
# ---------------------------------------------------------------------
_AP_SAKI_RE = re.compile(r"先(?:[._\-\s]*(?:[LRlr]|左|右))?(?:[._]\d+)?$")


def _ap_is_saki_name(name):
    return bool(name) and _AP_SAKI_RE.search(str(name).strip()) is not None


def _ap_is_saki_bone(arm, name):
    """ボーン name が先ボーンか。Blender 上の名前と、MMD の日本語名のどちらかが当てはまればそう扱う。"""
    if _ap_is_saki_name(name):
        return True
    try:
        pb = arm.pose.bones.get(name)
        return pb is not None and _ap_is_saki_name(pb.mmd_bone.name_j)
    except Exception:
        return False


# ---------------------------------------------------------------------
# グループ（一覧で選んで、作り直したり数値を変えたりする単位）
#   ・グループ名は、作った剛体とジョイントに目印として持たせる
#   ・作ったときの設定（JSON）は、そのグループの根元の剛体に持たせる
#   プリセットのキー（_AP_GROUP_KEY）は、衝突グループの番号を決めるためにそのまま残す。
#   名前の記録が無い古い物理は、プリセットの名前をグループ名として扱う。
# ---------------------------------------------------------------------
import json as _json

_AP_UNIT_KEY = "mmd_pbe_phys_unit"            # グループ名
_AP_UNIT_CFG_KEY = "mmd_pbe_phys_unit_cfg"    # そのグループを作ったときの設定（JSON）
_AP_UNIT_NO_TAGS = ("", "BODY", "GUARD")      # グループにしないもの（体の基礎剛体・ガード）
# 「数値だけ反映」（グラデーション適用）で反映できる設定の名前。これ以外は作り直しが要る。
_AP_UNIT_GRAD_RE = re.compile(
    r"^ap_(grad_|mass_|rest_|friction|lin_damp|ang_damp|(s_|d_)?(ang|lin)_(lower|upper)|"
    r"(s_|d_)?spring_|cols_|hold_|bal_|sup_)")


def _ap_unit_of(o):
    """剛体/ジョイント o のグループ名。体の基礎剛体・ガード・目印なしは空文字。"""
    t = _ap_tag_of(o)
    if t in _AP_UNIT_NO_TAGS:
        return ""
    try:
        u = o.get(_AP_UNIT_KEY)
    except Exception:
        u = None
    return str(u) if u else _ap_group_label(t)


def _ap_units(root):
    """root 配下のグループを調べる。
    戻り値 {グループ名: {"preset": プリセットのキー, "nr": 剛体数, "nj": ジョイント数, "cfg": 設定のJSON文字列}}。"""
    out = {}
    if root is None:
        return out
    tags = {}
    for o in _iter_descendants(root):
        mt = _mmd_type(o)
        if mt not in ("RIGID_BODY", "JOINT"):
            continue
        u = _ap_unit_of(o)
        if not u or _ap_is_balancer(o):
            continue            # 重力バランサーのおもりは数に入れない
        e = out.get(u)
        if e is None:
            e = out[u] = {"preset": "", "nr": 0, "nj": 0, "cfg": "", "order": None, "mass_mul": None}
            tags[u] = {}
        t = _ap_tag_of(o)
        if mt == "RIGID_BODY":
            e["nr"] += 1
            tags[u][t] = tags[u].get(t, 0) + 1000      # プリセットは剛体の多数決（ジョイントは同点のときだけ）
            if not e["cfg"]:
                try:
                    c = o.get(_AP_UNIT_CFG_KEY)
                except Exception:
                    c = None
                if isinstance(c, str) and c:
                    e["cfg"] = c
            # 重なり順と、ボタンで掛けた質量の倍率（グループの剛体に同じ値を書いてある）
            try:
                if e["order"] is None and _AP_UNIT_ORDER_KEY in o:
                    e["order"] = int(o[_AP_UNIT_ORDER_KEY])
                if e["mass_mul"] is None and _AP_UNIT_MASS_KEY in o:
                    e["mass_mul"] = float(o[_AP_UNIT_MASS_KEY])
            except Exception:
                pass
        else:
            e["nj"] += 1
            tags[u][t] = tags[u].get(t, 0) + 1
    for u, e in out.items():
        if tags[u]:
            e["preset"] = max(tags[u], key=tags[u].get)
        if e["mass_mul"] is None:
            e["mass_mul"] = 1.0
    return out


# ---- 取り込み: モデルにもとからある剛体・ジョイントを、このアドオンの管理に入れた印 ----
_AP_ADOPT_KEY = "mmd_pbe_adopted"


def _ap_adopt_counts(root):
    """(まだ登録していない剛体の数, 取り込んだ剛体・ジョイントの数)。パネルの表示用。"""
    free = adopted = 0
    if root is None:
        return 0, 0
    for o in _iter_descendants(root):
        mt = _mmd_type(o)
        if mt not in ("RIGID_BODY", "JOINT"):
            continue
        try:
            if o.get(_AP_ADOPT_KEY):
                adopted += 1
            elif mt == "RIGID_BODY" and not o.get(_AP_GROUP_KEY):
                free += 1
        except Exception:
            pass
    return free, adopted


# ---- 重なり順と質量の倍率 ----
#   物理が重なっているとき（スカートの上の鎖など）、上に重なる物理を軽くすると、下の物理を押しつぶさない。
#   「作ったグループ」の一覧に順序を付け（上の行ほど上に重なる）、グループごとに質量を倍率で下げる・上げる。
#   順序と倍率は、グループの剛体に書く（名前を変えても付いていき、消せば一緒に消える）。
_AP_UNIT_ORDER_KEY = "mmd_pbe_unit_order"       # 一覧での順番（0 がいちばん上の行）
_AP_UNIT_MASS_KEY = "mmd_pbe_unit_mass_mul"     # ボタンで掛けた質量の倍率の合計（1.0 なら書かない）


def _ap_units_order(units):
    """グループ名を、一覧に出す順に並べる（上の行ほど、上に重なる物理）。
    まだ順序の無いもの（作ったばかり）はいちばん上、あとは付けた順序、同じなら名前順。"""
    return sorted(units, key=lambda n: (0 if units[n].get("order") is None else 1, units[n].get("order") or 0, n))


def _ap_unit_stamp(root, name, order=False, mass_mul=False):
    """グループ name の剛体に、重なり順と質量の倍率を書く。False は変えない。None（倍率は 1.0 も）は消す。"""
    for o in _ap_unit_objs(root, name, "RIGID_BODY"):
        try:
            if order is not False:
                if order is None:
                    if _AP_UNIT_ORDER_KEY in o:
                        del o[_AP_UNIT_ORDER_KEY]
                else:
                    o[_AP_UNIT_ORDER_KEY] = int(order)
            if mass_mul is not False:
                if mass_mul is None or abs(float(mass_mul) - 1.0) < 1e-9:
                    if _AP_UNIT_MASS_KEY in o:
                        del o[_AP_UNIT_MASS_KEY]
                else:
                    o[_AP_UNIT_MASS_KEY] = float(mass_mul)
        except Exception:
            pass


def _ap_unit_mass_scale(root, name, ratio, s=None):
    """グループ name の質量を ratio 倍にする。戻り値: (変えた剛体の数, 倍率の合計)。
    剛体（重力バランサーのおもりも。釣り合いが変わらないように）の質量と、作ったときの記録の質量を同じだけ変える
    （記録も変えるので、「この設定で作り直す」をしても変えた質量のままになる）。
    s を渡すと、そのグループを編集中なら、パネルの質量の欄も同じだけ変える。"""
    ratio = float(ratio)
    n = 0
    for o in _ap_unit_objs(root, name, "RIGID_BODY"):
        rb = o.rigid_body
        if rb is None:
            continue
        try:
            rb.mass = max(1e-4, rb.mass * ratio)
            n += 1
        except Exception:
            pass
    e = _ap_units(root).get(name) or {}
    mul = float(e.get("mass_mul") or 1.0) * ratio
    _ap_unit_stamp(root, name, mass_mul=mul)
    cfg = _ap_unit_cfg_parse(e.get("cfg", ""))
    if cfg and cfg.get("values"):
        vals = dict(cfg["values"])
        for k in ("ap_mass_top", "ap_mass_bottom"):
            if isinstance(vals.get(k), (int, float)) and not isinstance(vals.get(k), bool):
                vals[k] = float(vals[k]) * ratio
        new = dict(cfg)
        new["values"] = vals
        _ap_unit_store(root, name, new)
    if s is not None and getattr(s, "ap_unit_active", "") == name:
        try:
            s.ap_mass_top = s.ap_mass_top * ratio
            s.ap_mass_bottom = s.ap_mass_bottom * ratio
        except Exception:
            pass
    return n, mul


def _ap_unit_objs(root, name, mmd_type=None):
    """グループ name の剛体とジョイント（mmd_type を渡せばその種類だけ）。"""
    out = []
    if root is None or not name:
        return out
    for o in _iter_descendants(root):
        mt = _mmd_type(o)
        if mt not in ("RIGID_BODY", "JOINT") or (mmd_type is not None and mt != mmd_type):
            continue
        if _ap_unit_of(o) == name:
            out.append(o)
    return out


_AP_UNIT_CFG_CACHE = {}


def _ap_unit_cfg_parse(text):
    """設定のJSON文字列 → 辞書 {"preset", "values", "bones"}。読めなければ None。
    パネルの描画のたびに呼ばれるので、同じ文字列は使い回す（返した辞書は書き換えないこと）。"""
    if not text or not isinstance(text, str):
        return None
    if text in _AP_UNIT_CFG_CACHE:
        return _AP_UNIT_CFG_CACHE[text]
    try:
        cfg = _json.loads(text)
        if not isinstance(cfg, dict) or not isinstance(cfg.get("values"), dict):
            cfg = None
    except Exception:
        cfg = None
    if len(_AP_UNIT_CFG_CACHE) > 64:
        _AP_UNIT_CFG_CACHE.clear()
    _AP_UNIT_CFG_CACHE[text] = cfg
    return cfg


def _ap_unit_store(root, name, cfg):
    """グループ name に、作ったときの設定 cfg を記録する。
    連鎖の根元（段0）の剛体すべてに同じものを書く（1個消されても残るように）。書いた数を返す。"""
    rigids = [o for o in _ap_unit_objs(root, name, "RIGID_BODY") if not _ap_is_balancer(o)]
    if not rigids:
        return 0
    text = _json.dumps(cfg, ensure_ascii=False, separators=(",", ":"))
    roots = [o for o in rigids if o.get(_AP_LEVEL_KEY) == 0] or rigids[:1]
    keep = set(roots)
    n = 0
    for o in rigids:
        try:
            if o in keep:
                o[_AP_UNIT_CFG_KEY] = text
                n += 1
            elif _AP_UNIT_CFG_KEY in o:
                del o[_AP_UNIT_CFG_KEY]
        except Exception:
            pass
    return n


def _ap_scope_objs(root, s, mmd_type=None):
    """「選んでいるグループ」を対象にする操作（グラデーション・貫通回避・逆ジョイント）の対象。
    一覧でグループを選んでいればそのグループ、選んでいなければ選択中のプリセットで作ったもの全部。"""
    name = getattr(s, "ap_unit_active", "")
    if name:
        objs = _ap_unit_objs(root, name, mmd_type)
        if objs:
            return objs
    return _ap_tagged(root, s.ap_group, mmd_type)


_AP_PHYS_COLL_KEY = "mmd_pbe_phys_coll"     # モデルの Physics コレクションの名前（ルートに控える）


def _ap_model_base_collection(root):
    parents = list(root.users_collection)
    return parents[0] if parents else bpy.context.scene.collection


def _ap_phys_root_collection(root, create=True):
    """モデルの物理をまとめる Physics コレクション（モデルと同じコレクションの中）。
    ユーザー指示 2026-11-28「ジャンルごとに分け、Phisycsコレクションにまとめる」。
    名前は Physics。ほかのモデルが Physics を使っていれば Physics_<モデル名>。どれを使うかはルートに控える。"""
    if root is None:
        return None
    nm = root.get(_AP_PHYS_COLL_KEY)
    coll = bpy.data.collections.get(nm) if nm else None
    if coll is None:
        if not create:
            return None
        name = "Physics"
        if bpy.data.collections.get(name) is not None:
            name = "Physics_%s" % root.name
        coll = bpy.data.collections.get(name) or bpy.data.collections.new(name)
        try:
            root[_AP_PHYS_COLL_KEY] = coll.name
        except Exception:
            pass
    base = _ap_model_base_collection(root)
    if coll is not base and coll.name not in base.children:
        try:
            base.children.link(coll)
        except Exception:
            pass
    return coll


def _ap_phys_collection(root, group_key):
    """用途（ジャンル）ごとのコレクション（<モデル名>_物理_<用途>）を作って返す。Physics コレクションの中に置く。
    アウトライナーで用途別にまとめて編集できるようにするための入れ物。"""
    if root is None:
        return None
    name = "%s_物理_%s" % (root.name, _ap_group_label(group_key))
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
    parent = _ap_phys_root_collection(root)
    if parent is not None and coll.name not in parent.children:
        try:
            parent.children.link(coll)
        except Exception:
            pass
    # 前の版はモデルのコレクションの直下に置いていた。Physics の中へ移したら、直下からは外す
    base = _ap_model_base_collection(root)
    if parent is not None and coll.name in base.children:
        try:
            base.children.unlink(coll)
        except Exception:
            pass
    return coll


def _ap_phys_collect_all(root):
    """モデルの、作った・取り込んだ（印のある）剛体とジョイントを、ジャンルのコレクションへ入れ直す。
    印が無くなったもの（取り込みを外したなど）は、ジャンルのコレクションから外す。
    mmd_tools の入れ物などほかのコレクションへのリンクは、そのまま残す（リンクを足すだけ）。
    前の版でモデルのコレクションの直下に置いた <モデル名>_物理_* は、Physics の中へ移す。
    入れ直した数を返す。"""
    if root is None:
        return 0
    objs = [o for o in _iter_descendants(root) if _mmd_type(o) in ("RIGID_BODY", "JOINT")]
    pr = _ap_phys_root_collection(root, create=any(_ap_tag_of(o) for o in objs))
    if pr is None:
        return 0
    base = _ap_model_base_collection(root)
    pre = "%s_物理_" % root.name
    for ch in list(base.children):
        if ch.name.startswith(pre) and ch is not pr:
            try:
                if ch.name not in pr.children:
                    pr.children.link(ch)
                base.children.unlink(ch)
            except Exception:
                pass
    genre = set(pr.children)
    n = 0
    for o in objs:
        key = _ap_tag_of(o)
        target = _ap_phys_collection(root, key) if key else None
        for ch in list(o.users_collection):
            if ch in genre and ch is not target:
                try:
                    ch.objects.unlink(o)
                except Exception:
                    pass
        if target is not None and o.name not in target.objects:
            try:
                target.objects.link(o)
                n += 1
            except Exception:
                pass
    return n


def _ap_link_phys_collection(o, coll):
    """用途コレクションへリンクを足す（既存のリンクは消さない）。"""
    if o is None or coll is None:
        return
    try:
        if o.name not in coll.objects:
            coll.objects.link(o)
    except Exception:
        pass


# ---------------------------------------------------------------------
# ボーンとメッシュから実寸を測る
# ---------------------------------------------------------------------

_AP_ALIAS_SUFFIXES = ("", "D", "+", "捩", "捩1", "捩2", "捩3", "捩4")
# MMD標準では 腕捩 が腕のウェイトを、手捩 がひじ（前腕）のウェイトを持つ。
# ひじ側は接尾辞では辿れない（ひじ捩 ではなく 手捩）ので別名を直接試す。
# モデル C はこれが無いと ひじ の頂点が関節まわりの433個だけになり、前腕の
# カプセルが長さ0.4に潰れた。
_AP_ALIAS_EXTRA = {"ひじ": ("手捩",), "ヒジ": ("手捩",), "肘": ("手捩",)}


def _ap_weight_aliases(arm, bone_name):
    """そのボーンの「ウェイトを分け持っている仲間」のボーン名を集めて返す。

    MMDのモデルは、足のウェイトが 足D_L に、肩のウェイトが 肩+_L に、
    腕のウェイトが 腕捩1_L〜 に塗られていることが多い。
    ボーン自身の頂点グループだけを見ると空になり、剛体が極端に細くなる。"""
    out = {bone_name}
    base, side = bone_name, ""
    m = re.search(r"([._][LRlr])$", bone_name)
    if m:
        base, side = bone_name[:m.start()], m.group(1)
    elif bone_name[:1] in ("左", "右"):
        side, base = bone_name[:1], bone_name[1:]
    for suf in _AP_ALIAS_SUFFIXES:
        if not suf:
            continue
        for cand in ((base + suf + side) if side not in ("左", "右")
                     else (side + base + suf),):
            pb = arm.pose.bones.get(cand)
            if pb is not None and not getattr(pb, "is_mmd_shadow_bone", False):
                out.add(cand)
    for eb in _AP_ALIAS_EXTRA.get(base, ()):
        for suf in ("", "1", "2", "3", "4"):
            cand = (eb + suf + side) if side not in ("左", "右") else (side + eb + suf)
            pb = arm.pose.bones.get(cand)
            if pb is not None and not getattr(pb, "is_mmd_shadow_bone", False):
                out.add(cand)
    out |= _ap_same_segment_bones(arm, bone_name)
    return out


def _ap_same_segment_bones(arm, bone_name, tol=0.15):
    """そのボーンと同じ位置に重なっている別名ボーンを返す。

    名前の付け方はモデルごとにばらばらで、接尾辞の総当たりでは拾いきれない。
    （参考のモデルは 太ももが 足D+_L、すねが すね_L に塗ってあり、
      しかも すね_L は ひざ_L の head と tail が逆向きになっている）
    位置で見れば名前に関係なく見つかる。向きが逆のものも同じ区間として扱う。"""
    pb = arm.pose.bones.get(bone_name)
    if pb is None:
        return set()
    amw = arm.matrix_world
    h0, t0 = amw @ pb.head, amw @ pb.tail
    blen = (t0 - h0).length
    if blen < 1e-6:
        return set()
    lim = blen * tol
    out = set()
    for other in arm.pose.bones:
        if other.name == bone_name or getattr(other, "is_mmd_shadow_bone", False):
            continue
        h1, t1 = amw @ other.head, amw @ other.tail
        if ((h1 - h0).length <= lim and (t1 - t0).length <= lim) or            ((t1 - h0).length <= lim and (h1 - t0).length <= lim):
            out.add(other.name)
    return out


def _ap_nearest_seg(p, seglist):
    """seglist [(名前, head, tail)] のうち、点 p にいちばん近い区間の名前。"""
    best, bd = None, None
    for nm, a, b in seglist:
        d = _ap_seg_dist(p, a, b)
        if bd is None or d < bd:
            best, bd = nm, d
    return best


def _ap_verts_near_segment(context, meshes, p0, p1, cap, evaluated=True):
    """ボーン区間 p0-p1 から cap 以内にあるメッシュ頂点をワールド座標で返す。

    ウェイトがそのボーンに塗られていないモデル（肩が 上半身2 や 肩+ 塗り、など）でも
    メッシュの実形状から太さを測れるようにするための、ウェイトに頼らない拾い方。"""
    try:
        import numpy as np
    except Exception:
        return []
    a = np.array([p0.x, p0.y, p0.z], dtype="f8")
    b = np.array([p1.x, p1.y, p1.z], dtype="f8")
    ab = b - a
    denom = float(ab.dot(ab))
    deps = None
    if evaluated:
        try:
            deps = context.evaluated_depsgraph_get()
        except Exception:
            deps = None
    out = []
    for mo in meshes:
        me, mw = mo.data, mo.matrix_world
        if deps is not None:
            try:
                ev = mo.evaluated_get(deps)
                if ev is not None and getattr(ev, "data", None) is not None                         and hasattr(ev.data, "vertices"):
                    me, mw = ev.data, ev.matrix_world
            except Exception:
                pass
        n = len(me.vertices)
        if n == 0:
            continue
        co = np.empty(n * 3, dtype="f8")
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        m = np.array(mw.transposed(), dtype="f8")        # 行ベクトル用に転置
        co = co @ m[:3, :3] + m[3, :3]
        d = co - a
        t = (d @ ab) / denom if denom > 1e-18 else np.zeros(n)
        t = np.clip(t, 0.0, 1.0)
        perp = d - t[:, None] * ab
        dist = np.sqrt((perp * perp).sum(axis=1))
        hit = co[dist <= cap]
        out.extend(Vector((float(x), float(y), float(z))) for x, y, z in hit)
    return out


def _ap_collect_weighted(context, meshes, wanted, min_weight=0.25, evaluated=True, owners=None):
    """ほしいボーン名ごとに、ウェイトが乗っている頂点のワールド座標を集めて辞書で返す。

    evaluated=True では評価済みメッシュ（モディファイア適用後）を見る。
    ミラーモディファイアで反対側を作っているモデルは元メッシュに右側の頂点が
    無く、そのままでは右側の剛体だけ実形状を測れないため。
    アーマチュアモディファイアも効いた状態＝ポーズ空間になるが、
    ボーン位置も PoseBone.head/tail（ポーズ空間）で取るので揃っている。"""
    wanted = set(wanted)
    out = {n: [] for n in wanted}
    if not wanted:
        return out
    deps = None
    if evaluated:
        try:
            deps = context.evaluated_depsgraph_get()
        except Exception:
            deps = None
    # owners（辞書）を渡すと、頂点と同じ並びで「どのメッシュの頂点か」（meshes の番号）を入れる
    for mi, mo in enumerate(meshes):
        gi = {vg.index: vg.name for vg in mo.vertex_groups if vg.name in wanted}
        if not gi:
            continue
        me, mw = mo.data, mo.matrix_world
        if deps is not None:
            try:
                ev = mo.evaluated_get(deps)
                if ev is not None and getattr(ev, "data", None) is not None                         and hasattr(ev.data, "vertices"):
                    me, mw = ev.data, ev.matrix_world
            except Exception:
                pass
        for v in me.vertices:
            co = None
            for g in v.groups:
                nm = gi.get(g.group)
                if nm is None or g.weight < min_weight:
                    continue
                if co is None:
                    co = mw @ v.co
                out[nm].append(co)
                if owners is not None:
                    owners.setdefault(nm, []).append(mi)
    return out


def _ap_inner_mesh_verts(verts, owners, p0, p1, ratio=1.6, min_n=8):
    """手足の太さを測る頂点から、体より外に広がるメッシュ（袖・飾りなど）の頂点を除く。

    腕のボーンに袖が直接ウェイトされているモデルでは、ウェイトの付いた頂点を全部包むと、
    袖の広がりがそのまま基礎剛体の太さと長さになる（モデル A: 腕の半径 1.65、元の手付けは 0.3）。
    メッシュごとに「ボーン区間の中で、軸からの距離の 90% 点」を測り、ボーン区間の半分以上に
    またがるメッシュのうち、いちばん内側のもの（肌）を基準にする。基準の ratio 倍より外に
    広がるメッシュは、体ではないとして外す。
    verts と owners は同じ並び（owners はメッシュの番号）。戻り値 (残した頂点, 外したメッシュの数)。"""
    if not verts or not owners or len(owners) != len(verts):
        return verts, 0
    axis = Vector(p1) - Vector(p0)
    L = axis.length
    if L < 1e-6:
        return verts, 0
    z = axis / L
    o0 = Vector(p0)
    per = {}
    for v, m in zip(verts, owners):
        d = v - o0
        t = d.dot(z)
        per.setdefault(m, []).append((t, (d - z * t).length))
    if len(per) < 2:
        return verts, 0
    q90 = {}
    ref = None
    for m, lst in per.items():
        ins = [x for x in lst if 0.0 <= x[0] <= L]
        if len(ins) < min_n:
            ins = lst
        q90[m] = _ap_percentile([x[1] for x in ins], 0.9)
        ts = [x[0] for x in ins]
        cover = (min(L, max(ts)) - max(0.0, min(ts))) / L
        if len(ins) >= min_n and cover >= 0.5:
            if ref is None or q90[m] < ref:
                ref = q90[m]
    if ref is None or ref <= 1e-6:
        return verts, 0
    keep = {m for m in per if q90[m] <= ref * ratio}
    if len(keep) == len(per):
        return verts, 0
    out = [v for v, m in zip(verts, owners) if m in keep]
    if len(out) < min_n:
        return verts, 0
    return out, len(per) - len(keep)


def _ap_bone_weighted_verts(context, meshes, bone_names, min_weight=0.25, evaluated=True):
    """bone_names のどれかに min_weight 以上で属する頂点をワールド座標で返す。
    剛体の大きさを「メッシュの実形状」に合わせるための素材。"""
    d = _ap_collect_weighted(context, meshes, bone_names, min_weight, evaluated)
    out = []
    seen = set()
    for vs in d.values():
        for v in vs:
            k = (round(v.x, 6), round(v.y, 6), round(v.z, 6))
            if k not in seen:
                seen.add(k)
                out.append(v)
    return out


def _ap_percentile(vals, q):
    """数列の q 分位（0..1）。外れ値で剛体が太りすぎるのを防ぐ。"""
    if not vals:
        return 0.0
    v = sorted(vals)
    if len(v) == 1:
        return v[0]
    i = q * (len(v) - 1)
    lo = int(i)
    hi = min(lo + 1, len(v) - 1)
    f = i - lo
    return v[lo] * (1.0 - f) + v[hi] * f


def _ap_trim_mid(vals, q=1.0):
    """[1-q, q] 分位の中央。外れ値に引きずられない「範囲の中央」。
    重心だと頂点の密度が偏った側（太ももの内側の縫い目など）へ寄り、
    範囲の中央（単純な最小・最大の中点）だとコートの裾1枚で動いてしまう。"""
    if not vals:
        return 0.0
    if q >= 1.0:
        return (min(vals) + max(vals)) * 0.5
    return (_ap_percentile(vals, 1.0 - q) + _ap_percentile(vals, q)) * 0.5


def _ap_frame_from_dir(zdir, up=None):
    """ローカルZを zdir に向けた正規直交基底 Matrix(3x3) を作る。
    カプセルの長さ方向はローカルZなので、ボーンに沿わせるのに使う。"""
    z = Vector(zdir)
    if z.length_squared < 1e-12:
        z = Vector((0.0, 0.0, 1.0))
    z = z.normalized()
    ref = Vector(up) if up is not None else Vector((0.0, -1.0, 0.0))
    if abs(ref.dot(z)) > 0.95:
        ref = Vector((1.0, 0.0, 0.0))
    x = ref.cross(z)
    if x.length_squared < 1e-12:
        x = Vector((1.0, 0.0, 0.0))
    x = x.normalized()
    y = z.cross(x).normalized()
    return Matrix((x, y, z)).transposed()


def _ap_fit_capsule(verts, p0, p1, radius_q=0.92, scale=1.0, min_r=0.005,
                    cover_bone=True, center_on_bone=True, length_scale=1.0,
                    axis_dir=None, radius=None, cap_ratio=1.0, up=None):
    """p0→p1 を長軸として頂点群に当てはめたカプセルを返す。
    戻り値 (中心ワールド座標, 3x3基底, radius, height)。

    cover_bone=True なら長さはボーン区間と頂点の広がりの和集合にする。
    MMDの腕のように捩りボーンへウェイトが分かれていると、頂点の広がりだけでは
    ボーンの一部しか覆えないため。太さは頂点から測る。

    center_on_bone=True は中心をボーン区間の中点に固定する。実モデルを測ると
    剛体中心は例外なくボーン区間の中点（中心t/骨長=0.50）にあり、
    ウェイトの重心に合わせると位置が揺れるため。
    length_scale は全長の倍率。連鎖では隣の剛体と重なるよう 1.6 倍にするのが
    実モデルの作り方（全長/骨長の中央値が 1.6、重なり率 1.7〜1.9）。
    axis_dir を渡すとその向きを長軸にする（胴体を左右に寝かせる場合など）。"""
    axis = Vector(p1) - Vector(p0)
    if axis.length_squared < 1e-12:
        axis = Vector((0.0, 0.0, 1.0))
    blen = axis.length
    basis = _ap_frame_from_dir(axis if axis_dir is None else axis_dir, up)
    zc = Vector(basis.col[2]).normalized()
    origin = Vector(p0)
    if verts:
        ts = []
        rs = []
        for v in verts:
            d = v - origin
            t = d.dot(zc)
            ts.append(t)
            rs.append((d - zc * t).length)
        tmin, tmax = min(ts), max(ts)
        if cover_bone and axis_dir is None:
            tmin = min(tmin, 0.0)
            tmax = max(tmax, blen)
        radius = max(min_r, radius if radius is not None
                     else _ap_percentile(rs, radius_q) * scale)
    else:
        tmin, tmax = 0.0, (blen if axis_dir is None else blen * 0.5)
        radius = max(min_r, radius if radius is not None else blen * 0.18 * scale)
    length = max(0.0, (tmax - tmin) * max(0.05, length_scale))
    # cap_ratio=1.0 なら全長が length（球状の端が内側に収まる）。
    # 0.5 にすると胴の長さを length-radius にして端が外へ半分はみ出す＝
    # 太い胴でも上下の端まで半径いっぱいで覆える。
    height = max(0.0, length - radius * 2.0 * max(0.0, cap_ratio))
    if center_on_bone and axis_dir is None:
        center = origin + Vector(axis) * 0.5       # ボーン区間の中点
    else:
        center = origin + zc * ((tmin + tmax) * 0.5)
    return center, basis, radius, height


def _ap_keep_cylinder(r, h, min_ratio=0.18, min_r=0.005):
    """カプセルが球に潰れないよう、胴の長さを全長の min_ratio 以上に保つ。

    太さを実形状に合わせていくと、短いボーン（首・上半身2など）では
    半径が全長を食い切って h=0 の球になる。球は軸方向の端で急に細くなるので、
    その部位の上下が剛体から抜ける。全長は変えずに半径を少し削る。"""
    total = h + r * 2.0
    if total <= 0.0:
        return max(min_r, r), max(0.0, h)
    want = total * min_ratio
    if h >= want:
        return max(min_r, r), h
    return max(min_r, (total - want) * 0.5), want


def _ap_torso_bands(verts, p0, p1, rows=2, radius_q=0.99, scale=1.0, min_h=0.005,
                    shape="CAPSULE", cap_len=0.64):
    """胴を縦に rows 段へ切り、各段を左右対称の箱2つで覆う寸法を返す。

    [(中心, 半径ベクトル(x,y,z), 左右オフセット)] を p0 側から順に。

    ・高さの範囲はボーン区間に限る。メッシュにつられると上半身2が首まで伸びてしまう。
    ・段ごとにその高さのメッシュだけから幅と奥行きを測るので、体のくびれに沿う。
    ・カプセルは段に切れないので1部位につき左右1組だけ作る。胴の長さは
      ボーン長の cap_len 倍。丸い端のぶんは上下へはみ出すが、手付けモデルも
      そうなっている（上半身 ボーン長1.92 に対し 半径1.08・胴1.22）。
      区間に収まる長さ（区間長-2r）にすると胴が消えて球になり、
      中ほどしか覆えなくなる。
    ・箱は段がぴったり積み上がる。左右の箱は x=±W/2 に半幅 W/2 で置くので、
      中央で隙間なく接して外端が±Wになる。"""
    if shape == "CAPSULE":
        rows = 1
    if not verts:
        return []
    axis = Vector(p1) - Vector(p0)
    blen = axis.length
    if blen < 1e-6:
        return []
    zc = axis.normalized()
    o0 = Vector(p0)
    rows = max(1, int(rows))
    step = blen / rows
    buckets = [[] for _ in range(rows)]
    for v in verts:
        t = (v - o0).dot(zc)
        i = int(t / step)
        buckets[min(rows - 1, max(0, i))].append(v)
    out = []
    last = None
    for i, sl in enumerate(buckets):
        mid = o0 + zc * (step * i + step * 0.5)
        if len(sl) >= 8:
            ys = [v.y for v in sl]
            cy = (min(ys) + max(ys)) * 0.5
            half_w = max(min_h, _ap_percentile([abs(v.x) for v in sl], radius_q))
            half_d = max(min_h, _ap_percentile([abs(v.y - cy) for v in sl], radius_q))
            last = (half_w, half_d, cy)
        elif last is None:
            continue
        half_w, half_d, cy = last
        hw = max(min_h, half_w * scale)
        hd = max(min_h, half_d * scale)
        # 左右は必ず対称、前後はその段のメッシュ中心、高さは段の中央
        center = Vector((0.0, cy, mid.z))
        if shape == "CAPSULE":
            # 断面の楕円(半幅hw・半奥hd)を x=±d の円2つで覆いきる最小半径。
            # ボーン区間からはみ出さないよう半径は区間の半分までに抑える。
            r = max(min_h, (hw * hw + hd * hd) / (2.0 * hw))
            out.append((center, Vector((r, max(0.0, step * cap_len), 0.0)),
                        max(0.0, hw - r)))
        else:
            out.append((center, Vector((hw * 0.5, hd, max(min_h, step * 0.5))),
                        hw * 0.5))
    return out


def _ap_hair_swing_bones(arm, bone_name):
    """そのボーンにぶら下がる、あとで物理が付きそうなボーンの頭位置を返す。

    頭剛体をどこまで大きくしてよいかの上限を測るのに使う。
    目・眉・口・耳などの顔パーツと、先端（「先」）ボーンは物理が付かないので除く。"""
    pb = arm.pose.bones.get(bone_name)
    if pb is None:
        return []
    skip = ("目", "眉", "口", "舌", "歯", "あご", "顎", "鼻", "耳", "瞳", "まぶた",
            "ウィンク", "eye", "brow", "mouth", "tongue", "teeth", "ear", "jaw")
    out = []
    stack = list(pb.children)
    while stack:
        b = stack.pop()
        if getattr(b, "is_mmd_shadow_bone", False):
            continue
        nm = b.name
        if any(k in nm for k in skip):
            continue
        stack.extend(b.children)
        if nm.endswith("先") or "先" in nm or nm.endswith("+"):
            continue           # 先端・複製は剛体にならない
        out.append(b)
    return out


def _ap_seg_dist(p, a, b):
    """点 p とボーン区間 a-b の距離。"""
    ab = b - a
    d = ab.length_squared
    if d < 1e-12:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / d))
    return (p - (a + ab * t)).length


def _ap_fit_face_sphere(verts, radius_q=0.9, scale=1.0, min_r=0.005,
                        avoid_segments=None, fwd=0.06, down=0.10):
    """顔を覆う球の (中心, 半径) を返す。

    中心は頭のウェイト頂点の重心から、顔側へ fwd（奥行きに対する割合）、
    下へ down（高さに対する割合）だけずらした位置。
    覆い率がいちばん高くなる場所を探させると、球が顔の前へ飛び出したり
    前髪のボーンへ寄っていったりして前髪物理の居場所を潰すので、
    位置は決め打ちにして数値で調整できるようにしてある。

    avoid_segments は [(始点, 終点, 許容量)] で、あとで髪物理が付くボーンの区間。
    「区間までの距離＋許容量」を超えない大きさまでに抑える。
    髪のボーンは地肌のすぐ内側に埋まっていることが多いので、軸にぴたりと止めると
    頭が小さくなりすぎる。髪剛体の太さのぶんだけ食い込みを許し、
    髪剛体が丸ごと頭に埋まる手前で止める。"""
    if not verts:
        return None
    c0 = Vector((0.0, 0.0, 0.0))
    for v in verts:
        c0 = c0 + v
    c0 = c0 / len(verts)
    face = [v for v in verts if v.y < c0.y] or verts
    depth = max(1e-4, c0.y - min(v.y for v in face))
    zs = [v.z for v in verts]
    height = max(1e-4, max(zs) - min(zs))
    c = Vector((0.0, c0.y - depth * fwd, c0.z - height * down))
    # 頭の外へふくらまないよう、全頂点までの距離でも頭打ちにする
    r = min(_ap_percentile([(v - c).length for v in face], radius_q),
            _ap_percentile([(v - c).length for v in verts], 0.99)) * scale
    if avoid_segments:
        r = min(r, min(_ap_seg_dist(c, a, b) + m for a, b, m in avoid_segments))
    return c, max(min_r, r)


def _ap_enclose_radius(verts, center, zaxis, half_h, ratio=0.95, min_r=0.005):
    """カプセルの軸（center を中心に zaxis 方向へ ±half_h）から見て、
    頂点の ratio 割合が中に入る半径を返す。

    体の基礎剛体を「メッシュを包む大きさ」にするのに使う。
    他の作者の剛体に寸法を合わせた倍率だと体より細くなり、
    スカートが体の剛体をすり抜けて服のメッシュへ刺さってしまうため。

    太さは胴の範囲（軸方向 ±half_h）に入っている頂点だけで測る。
    太ももの付け根のように区間の外で急に広がる部分まで入れると、
    そこに引っぱられてカプセル全体が太くなり、スカートを押しのけてしまう。"""
    if not verts:
        return None
    z = Vector(zaxis).normalized()
    c = Vector(center)
    inner = []
    allds = []
    for v in verts:
        d = v - c
        t = d.dot(z)
        tc = max(-half_h, min(half_h, t))
        r = (d - z * tc).length
        allds.append(r)
        if -half_h <= t <= half_h:
            inner.append(r)
    ds = inner if len(inner) >= max(8, len(allds) // 5) else allds
    return max(min_r, _ap_percentile(ds, ratio))


def _ap_limb_pair(verts, center, basis, half_h, ratio=0.95, min_r=0.005,
                  split_min=1.15):
    """手足のカプセルを2本に分けて断面の楕円を覆う寸法を返す。

    戻り値 (ローカル軸の番号, 半径, オフセット) または None。
    オフセット0なら1本のまま。半径は断面を包む大きさ。

    太ももは前後と左右で太さが違う（例 左右0.82 / 前後0.99）。1本のカプセルだと
    太いほうに合わせるしかなく、細いほうへ 0.17 ぶんはみ出してスカートを押しのける。
    太いほうの軸に沿って2本並べれば、はみ出しなく断面を覆える。
    置き方の式は胴の左右ペアと同じ。"""
    if not verts:
        return None
    z = Vector(basis.col[2]).normalized()
    xa = Vector(basis.col[0]).normalized()
    ya = Vector(basis.col[1]).normalized()
    c = Vector(center)
    xs, ys = [], []
    for v in verts:
        d = v - c
        if abs(d.dot(z)) > half_h:
            continue
        xs.append(abs(d.dot(xa)))
        ys.append(abs(d.dot(ya)))
    if len(xs) < 8:
        return None
    hx = _ap_percentile(sorted(xs), ratio)
    hy = _ap_percentile(sorted(ys), ratio)
    axis_i, W, D = (0, hx, hy) if hx >= hy else (1, hy, hx)
    if W <= min_r:
        return None
    if W / max(D, 1e-6) < split_min:
        # 丸い断面は分けない。太さだけ断面に合わせる
        return axis_i, max(min_r, W), 0.0
    r = (W * W + D * D) / (2.0 * W)
    return axis_i, max(min_r, r), max(0.0, W - r)


def _ap_limb_bands(verts, p0, p1, basis, rows=1, ratio=0.95, split_min=1.15,
                   min_r=0.005, force_axis=None, force_gap=0.0):
    """手足のカプセルを長さ方向に rows 段へ切り、段ごとの寸法を返す。

    [(中心, 半径, 胴の長さ, 分ける軸の番号, 左右オフセット)] を p0 側から順に。

    太ももは付け根が太く膝側が細い。1本の一定太さだと太いほうに合わせるしかなく、
    細い側ではみ出してスカートを押しのける。段に切って段ごとに断面から太さを測れば
    脚の形に沿い、1本ずつ手で微調整もしやすい。
    段の中でさらに断面が扁平なら前後2本へ分ける。
    force_axis を指定すると丸い断面でも必ずその軸で2本に分ける。手で前後を別々に
    動かせるようにするためで、外側の面は動かさないよう 半径-ずらし量 で縮める。"""
    axis = Vector(p1) - Vector(p0)
    blen = axis.length
    if blen < 1e-6 or not verts:
        return []
    z = Vector(basis.col[2]).normalized()
    xa = Vector(basis.col[0]).normalized()
    ya = Vector(basis.col[1]).normalized()
    o0 = Vector(p0)
    rows = max(1, int(rows))
    step = blen / rows
    buckets = [[] for _ in range(rows)]
    for v in verts:
        t = (v - o0).dot(z)
        i = int(t / step)
        buckets[min(rows - 1, max(0, i))].append(v)
    out = []
    last = None
    for i, sl in enumerate(buckets):
        mid = o0 + z * (step * i + step * 0.5)
        if len(sl) >= 8:
            xs = [abs((v - mid).dot(xa)) for v in sl]
            ys = [abs((v - mid).dot(ya)) for v in sl]
            last = (_ap_percentile(sorted(xs), ratio),
                    _ap_percentile(sorted(ys), ratio))
        if last is None:
            continue
        hx, hy = last
        ai, W, D = (0, hx, hy) if hx >= hy else (1, hy, hx)
        W = max(min_r, W)
        if W / max(D, 1e-6) >= split_min:
            r = (W * W + D * D) / (2.0 * W)
            d = max(0.0, W - r)
        else:
            r, d = W, 0.0
        if force_axis is not None and d <= 1e-5 and force_gap > 0.0:
            # 丸い断面を無理に2本へ分ける。太さは1本のときのまま動かさない。
            # （2つの円で1つの円を覆うには、どちらも元と同じ半径が要る。
            #   細くすると脚の左右がメッシュから抜けてしまう）
            ai = int(force_axis)
            d = r * force_gap
        r = max(min_r, r)
        # 胴の長さは段の幅そのものにして、丸い端は隣の段と重ねる。
        # 段に収まる長さ（step-2r）にすると胴がほぼ無くなって球になり、
        # 段の境目で急に細くなって脚から抜けてしまうため。
        # 両端だけは丸い端のぶん詰めて、全体の長さをボーンに合わせる。
        a = step * i + (r if i == 0 else 0.0)
        b = step * (i + 1) - (r if i == rows - 1 else 0.0)
        if b < a:
            a = b = (a + b) * 0.5
        out.append((o0 + z * ((a + b) * 0.5), r, b - a, ai, d))
    return out


_AP_LEG_KEYS = ("足", "脚", "ひざ", "ヒザ", "膝")
_AP_JOINT_SPHERE_KEYS = ("ひじ", "ヒジ", "肘", "ひざ", "ヒザ", "膝")


_AP_LIMB_KEYS = ("肩", "腕", "ひじ", "ヒジ", "肘", "手首", "足", "脚", "ひざ", "ヒザ", "膝")


def _ap_limb_seg_name(name):
    """手足（肩・腕・ひじ・手首・足・ひざ）の区間か。胴の頂点を振り分けるのに使う。"""
    return any(k in name for k in _AP_LIMB_KEYS)


def _ap_drop_limb_side(verts, p0, p1, limb_segs, factor=0.6):
    """胴の頂点のうち、手足の区間のほうがずっと近い（factor 倍未満）ものを除く。

    上半身2 のウェイトは脇の下や肩の付け根まで塗られていることが多く、
    そのまま包むと胴の幅が肩幅いっぱい（モデル C 6.0、手置きは 3.3）になる。
    胴の軸より腕の区間のほうが近い頂点は腕・肩の剛体に任せる。
    ただの「どちらが近いか」だと胸の前面の外側まで肩に取られるので、
    腕側が 0.6 倍より近いときだけ除く。"""
    if not verts or not limb_segs:
        return verts
    verts = list(verts)
    dl = _ap_min_seg_dists(verts, limb_segs)
    dt = _ap_min_seg_dists(verts, [("self", Vector(p0), Vector(p1))])
    if dl is None or dt is None:
        return verts
    keep = [v for v, a, b in zip(verts, dl, dt) if not (a < b * factor)]
    return keep if len(keep) >= max(8, len(verts) // 3) else verts


def _ap_tip_has_cloth(verts, head, tail, min_n=4, reach=0.3, root_ok=False):
    """列のいちばん先のボーンが、布（メッシュ）を持っているか。

    「末端ボーンには作らない」は、手付けモデルの末端ボーン（ウェイトの無い目印）を省くための設定。
    末端ボーンに裾のウェイトがあるモデル（モデル Hのスカート: SK*-6 が裾の 0.5 を持つ）で省くと、
    裾が剛体で覆われず、そこから足が布を突き抜ける。
    ボーンの長さの reach 倍より先に、頂点が min_n 個以上あれば「持っている」。
    root_ok=True（柔軟剤式: 頂点はボーンの位置＝根元に 100%、剛体もそこに置く）なら、頂点が min_n 個あれば持っている。"""
    if not verts or len(verts) < min_n:
        return False
    if root_ok:
        return True
    axis = Vector(tail) - Vector(head)
    L = axis.length
    if L < 1e-6:
        return False
    z = axis / L
    o0 = Vector(head)
    return sum(1 for v in verts if (v - o0).dot(z) > L * reach) >= min_n


def _ap_clip_bone_span(verts, p0, p1, margin=0.15, min_n=8):
    """脚の寸法を測る頂点を、ボーンの区間（前後に長さの margin 倍の余裕）に入るものだけにする。

    ブーツやタイツの下に隠れる肌は、すねまで 足（太もも）のウェイトのまま残されていることがある
    （モデル H: 体メッシュの 足 の頂点が、ボーン長の 2 倍先まである）。
    そのまま包むと、太ももの剛体がすねまで伸び（ボーン長 5.1 に対して 8.0）、
    すねの飾り（靴ひも）に触れて細くされる。関節のウェイトのにじみ（1 割ほど）は残す。
    残りが少なすぎる（min_n 未満、または元の 1/5 未満）ときは元のまま返す。"""
    axis = Vector(p1) - Vector(p0)
    L = axis.length
    if L < 1e-6 or not verts:
        return verts
    z = axis / L
    o0 = Vector(p0)
    lo, hi = -L * margin - 1e-9, L * (1.0 + margin) + 1e-9
    keep = [v for v in verts if lo <= (v - o0).dot(z) <= hi]
    if len(keep) < max(min_n, len(verts) // 5):
        return verts
    return keep


def _ap_shoulder_capsule(arm_verts, a0, a1, p0, p1, q=1.0, margin=0.03,
                         lscale=1.43, min_r=0.005):
    """肩のカプセル (中心, 基底, 半径, 胴の長さ)。

    肩のウェイトはモデルごとにばらばら（無い／上半身2 に塗ってある／
    脇の下まで塗ってある）で、頂点から測ると半径が2倍にぶれる。
    手置きの参考（モデル C）は 肩 r0.67 ＝ 腕 r0.61 の1.1倍、長さはボーン長の
    1.4倍で、首の脇から上腕の付け根までを1本で覆っている。
    そこで太さは腕（上腕の中ほど、ボーンの 25〜75%）の断面から取り、
    長さはボーン長 × lscale、中心はボーンの中点にする。"""
    z = Vector(a1) - Vector(a0)
    L = z.length
    if L < 1e-6 or not arm_verts:
        return None
    z.normalize()
    o = Vector(a0)
    sel = [v for v in arm_verts if 0.25 * L <= (v - o).dot(z) <= 0.75 * L]
    if len(sel) < 8:
        return None
    fb = _ap_frame_from_dir(z)
    xa = Vector(fb.col[0]).normalized()
    ya = Vector(fb.col[1]).normalized()
    us = [(v - o).dot(xa) for v in sel]
    ws = [(v - o).dot(ya) for v in sel]
    cu, cw = _ap_trim_mid(us, q), _ap_trim_mid(ws, q)
    rs = [((u - cu) ** 2 + (w - cw) ** 2) ** 0.5 for u, w in zip(us, ws)]
    r = max(min_r, _ap_percentile(rs, q) * 1.1 * (1.0 + margin))
    d = Vector(p1) - Vector(p0)
    if d.length < 1e-6:
        return None
    basis = _ap_frame_from_dir(d)
    h = max(0.0, d.length * lscale - 2.0 * r)
    return (Vector(p0) + Vector(p1)) * 0.5, basis, r, h


def _ap_joint_sphere_bone(name):
    """関節位置に球を置くボーン（ひじ・ひざ）かどうか。"""
    return any(k in name for k in _AP_JOINT_SPHERE_KEYS)


def _ap_tip_bone(name):
    """手首・足首のように、子（指・つま先）のウェイトまで含めて覆うボーンか。"""
    return ("手首" in name) or ("足首" in name)


def _ap_suffix_name(name, sfx):
    """剛体名に接尾辞を足す。左右の接尾辞があればその手前に入れる
    （ひざ_L + 関節 → ひざ関節_L）。"""
    for side in ("_L", "_R", ".L", ".R", "_l", "_r"):
        if name.endswith(side):
            return name[:-len(side)] + sfx + side
    return name + sfx


def _ap_joint_sphere_radius(verts, parent_verts, joint, zdir, r_hint,
                            margin=0.03, min_r=0.005, q=1.0, cap=1.25, floor=1.1):
    """関節（ひじ・ひざ）に置く球の半径。

    参考モデルは関節のボーン位置に球があり、その半径は前腕・すねのカプセルより
    1〜2割大きい（ひざ：すね r0.85 に対し球 r1.0、ひじ：前腕 r0.50 に球 r0.63）。
    関節のまわりは曲がったとき2本のカプセルの間に隙間ができるので、
    そこを球で埋める。

    半径は、関節点を通る軸方向の薄い輪切り（±0.35×カプセル半径）に入る
    自分と親の部位の頂点を全部包む距離。輪切りにするのは、親の部位の
    反対側（太ももの付け根など）まで拾って巨大化しないため。"""
    j = Vector(joint)
    z = Vector(zdir)
    if z.length < 1e-6 or r_hint <= 0.0:
        return None
    z.normalize()
    slab = r_hint * 0.35
    ds = []
    for src in (verts, parent_verts or ()):
        for v in src:
            d = v - j
            if abs(d.dot(z)) <= slab:
                ds.append(d.length)
    if not ds:
        return None
    # カプセルと同じ分位で包み、カプセル半径の floor〜cap 倍に収める。
    # 上限：ひざ裏のズボンのたるみやコートの裾で球だけ1.5倍に膨らまないように。
    # 下限：参考のモデルのひざは輪切りの頂点がすねより細く、球がカプセルの中に
    # 埋まって意味が無くなった。参考の比は 1.15〜1.25 倍。
    best = min(max(_ap_percentile(ds, q), r_hint * floor), r_hint * cap)
    if best < min_r:
        return None
    return best * (1.0 + margin)


def _ap_is_leg_bone(name):
    """脚のボーン（足・ひざ）かどうか。足首・足先は小さいので含めない。"""
    if "足首" in name or "足先" in name or "足D" in name or "足ＩＫ" in name:
        return False
    return any(k in name for k in _AP_LEG_KEYS)


def _ap_num_name(name, i):
    """剛体名に通し番号を付ける。左右の接尾辞があればその手前に入れる。"""
    if i <= 0:
        return name
    for sfx in ("_L", "_R", ".L", ".R", "_l", "_r"):
        if name.endswith(sfx):
            return name[:-len(sfx)] + str(i + 1) + sfx
    return name + str(i + 1)


def _ap_fit_box(verts, basis, fallback_center, fallback_size, scale=1.0, min_h=0.005):
    """basis（3x3）のローカル軸で頂点群のAABBを取り、BOX剛体の中心と半径を返す。"""
    if not verts:
        return Vector(fallback_center), Vector(fallback_size)
    bi = basis.transposed()   # 正規直交なので転置＝逆行列
    locs = [bi @ v for v in verts]
    mn = Vector((min(p.x for p in locs), min(p.y for p in locs), min(p.z for p in locs)))
    mx = Vector((max(p.x for p in locs), max(p.y for p in locs), max(p.z for p in locs)))
    half = (mx - mn) * 0.5 * scale
    half = Vector((max(min_h, half.x), max(min_h, half.y), max(min_h, half.z)))
    center_local = (mx + mn) * 0.5
    return basis @ center_local, half


def _ap_fit_sphere(verts, fallback_center, fallback_r, radius_q=0.92, scale=1.0, min_r=0.005):
    """頂点群に当てはめた球の (中心, 半径) を返す。"""
    if not verts:
        return Vector(fallback_center), max(min_r, fallback_r * scale)
    c = Vector((0.0, 0.0, 0.0))
    for v in verts:
        c = c + v
    c = c / len(verts)
    r = _ap_percentile([(v - c).length for v in verts], radius_q) * scale
    return c, max(min_r, r)


# ---------------------------------------------------------------------
# 剛体 / ジョイントの生成
# ---------------------------------------------------------------------

def _ap_fn_rigid():
    """mmd_tools の (FnRigidBody, FnModel) を返す。無ければ (None, None)。"""
    model_mod, rb_mod, _mo = _import_mmd_tools_api()
    if model_mod is None or rb_mod is None:
        return None, None
    return getattr(rb_mod, "FnRigidBody", None), model_mod.FnModel


def _ap_unique_obj_name(base):
    """bpy.data.objects で衝突しない名前を返す。"""
    if base not in bpy.data.objects:
        return base
    i = 1
    while "%s.%03d" % (base, i) in bpy.data.objects:
        i += 1
    return "%s.%03d" % (base, i)


_AP_SHAPE_ID = {"SPHERE": 0, "BOX": 1, "CAPSULE": 2}

# 生成の雛形。mmd_tools の new_rigid_body_object / new_joint_object は中で
# bpy.ops（rigidbody.object_add / constraint_add）を1回呼ぶが、オブジェクトが
# 3000個・剛体ワールドに900体あるシーンでは op 1回に 0.3〜0.4 秒かかる
# （前布60個＋ジョイント128本で 79 秒、うち 77 秒がここ）。
# bpy.data の Object.copy() は rigid_body / rigid_body_constraint ごと複製でき
# 1ms なので、op は雛形1個だけに使い、2個目以降は複製して作る。
_AP_TEMPLATE = {}


def _ap_template_reset():
    """生成の雛形キャッシュを捨てる。各オペレータの最初に呼ぶ。"""
    _AP_TEMPLATE.clear()


def _ap_template_alive(o):
    try:
        return o is not None and o.name in bpy.data.objects and o.data is not None or             (o is not None and o.name in bpy.data.objects and o.type == "EMPTY")
    except Exception:
        return False


def _ap_clone_from_template(context, tmpl, kind):
    """雛形を複製して、雛形と同じコレクション・剛体ワールドへリンクして返す。"""
    obj = tmpl.copy()
    if tmpl.data is not None:
        obj.data = tmpl.data.copy()
    obj.animation_data_clear()
    # 雛形に付いた用途タグは引き継がない（呼び出し側が付け直す）
    for k in (_AP_GROUP_KEY, _AP_LEVEL_KEY, _AP_CHAIN_KEY, _AP_SIDE_KEY,
              _AP_JKIND_KEY, _AP_GUARD_KEY, _AP_COLS_KEY, _AP_REV_KEY,
              _AP_UNIT_KEY, _AP_UNIT_CFG_KEY, _AP_SIZE0_KEY,
              _AP_GUARD_UNIT_KEY, _AP_GUARD_MANUAL_KEY, _AP_BAL_KEY):
        if k in obj:
            del obj[k]
    sc = context.scene
    rbw = sc.rigidbody_world
    skip = set()
    if rbw is not None:
        if rbw.collection is not None:
            skip.add(rbw.collection.name)
        if rbw.constraints is not None:
            skip.add(rbw.constraints.name)
    for c in tmpl.users_collection:
        if c.name in skip:
            continue
        try:
            if obj.name not in c.objects:
                c.objects.link(obj)
        except Exception:
            pass
    if rbw is not None:
        try:
            if kind == "RIGID" and rbw.collection is not None:
                rbw.collection.objects.link(obj)
            elif kind == "JOINT" and rbw.constraints is not None:
                rbw.constraints.objects.link(obj)
        except Exception:
            pass
    return obj


def _ap_write_rigid_mesh(obj, shape, size):
    """剛体メッシュの頂点を size に合わせて直接書き換える。

    mmd_tools の mmd_rigid.size セッターと同じ数式だが、あちらは最後に
    bpy.context.view_layer.update()（シーン全体の再評価。3000オブジェクトで
    0.2秒）を呼ぶ。剛体1個につき2回（形と大きさ）呼ばれ、前布60個で24秒
    かかっていた。ここでは頂点だけ書き、評価は呼び出し側で1回だけ行う。
    メッシュが空、または形が違うときは False（呼び出し側で通常経路へ）。"""
    me = obj.data
    if me is None or len(me.vertices) == 0:
        return False
    rb = obj.rigid_body
    if rb is not None and rb.collision_shape != shape:
        return False
    if shape == "SPHERE":
        r = max(size[0], 1e-3)
        for v in me.vertices:
            v.co = v.co.normalized() * r
    elif shape == "BOX":
        x, y, z = (max(size[0], 1e-3), max(size[1], 1e-3), max(size[2], 1e-3))
        for v in me.vertices:
            x0, y0, z0 = v.co
            v.co = (-x if x0 < 0 else x, -y if y0 < 0 else y, -z if z0 < 0 else z)
    elif shape == "CAPSULE":
        r0 = max(v.co.xy.length for v in me.vertices)
        if r0 < 1e-6:
            return False
        r = max(size[0], 1e-3)
        hh = max(size[1], 1e-3) * 0.5
        for v in me.vertices:
            d = v.co.xy.normalized()
            n = min(v.co.xy.length / r0, 1.0)
            cap = (max(0.0, 1.0 - n * n)) ** 0.5 * r
            d *= r * n
            sz = -1.0 if v.co.z < 0 else 1.0
            v.co = (d.x, d.y, sz * (hh + cap))
    else:
        return False
    me.update()
    return True


def _ap_fast_setup_rigid(obj, shape, center, rot, size, rb_type, group, mask,
                         name, bone, friction, mass, ang_damp, lin_damp, bounce):
    """複製した剛体へ、mmd_tools の setup_rigid_body_object と同じ内容を
    シーン再評価なしで流し込む。形は雛形と同じ前提（違えば False）。"""
    if not _ap_write_rigid_mesh(obj, shape, size):
        return False
    obj.location = Vector(center)
    obj.rotation_euler = rot
    mr = obj.mmd_rigid
    mr.type = str(rb_type) if int(rb_type) in (0, 1, 2) else "1"
    mr.collision_group_number = max(0, min(15, int(group) - 1))
    mr.collision_group_mask = list(mask) if mask else [False] * 16
    nm = _ap_unique_obj_name(name)
    obj.name = nm
    mr.name_j = name
    try:
        obj.data.name = nm
    except Exception:
        pass
    mr.name_e = ""
    mr.bone = bone or ""
    rb = obj.rigid_body
    if rb is not None:
        rb.friction = friction
        rb.mass = mass
        rb.angular_damping = _clamp_damp(ang_damp)
        rb.linear_damping = _clamp_damp(lin_damp)
        rb.restitution = bounce
    return True


def _ap_create_rigid(context, root, name, shape, center, basis, size,
                     rb_type="0", bone="", group=1, mask=None,
                     mass=1.0, friction=0.5, restitution=0.0,
                     lin_damp=0.04, ang_damp=0.1):
    """剛体を1つ生成して返す。

    size は mmd_tools の格納形式（球:(r,0,0) / 箱:(x,y,z)半径＝Blender軸 /
    カプセル:(r,h,0) で長さ方向はローカルZ）で渡す。
    group は MMD と同じ 1〜16。mask は16要素（True=その番号と衝突しない）。"""
    FnRigidBody, FnModel = _ap_fn_rigid()
    if FnRigidBody is None:
        return None
    rg = FnModel.ensure_rigid_group_object(context, root)
    gi = max(0, min(15, int(group) - 1))
    rot = basis.to_quaternion().to_euler("YXZ") if basis is not None else Euler((0, 0, 0), "YXZ")
    # 形ごとに雛形を持つ。同じ形なら頂点を伸縮するだけで済み、
    # mmd_tools のセッター（毎回シーン再評価）を通さずに作れる。
    key = ("RIGID", root.name, shape)
    tmpl = _AP_TEMPLATE.get(key)
    if (tmpl is not None and _ap_template_alive(tmpl) and tmpl.rigid_body is not None
            and tmpl.mmd_rigid.shape == shape):
        obj = _ap_clone_from_template(context, tmpl, "RIGID")
        if _ap_fast_setup_rigid(obj, shape, center, rot, size, rb_type, group, mask,
                                name, bone, friction, mass, ang_damp, lin_damp,
                                restitution):
            _link_obj_to_group_collections(obj, rg)
            # 追加した剛体は PMXE のグループ色で表示する（色はグループ単位のマテリアル）
            _pmxe_color_rigid_group(gi)
            return obj
        # 速い経路に乗らなければ通常どおり（下で mmd_tools に任せる）
    else:
        obj = FnRigidBody.new_rigid_body_object(context, rg)
        _AP_TEMPLATE[key] = obj
    FnRigidBody.setup_rigid_body_object(
        obj=obj,
        shape_type=_AP_SHAPE_ID.get(shape, 2),
        location=Vector(center),
        rotation=rot,
        size=Vector(size),
        dynamics_type=int(rb_type),
        collision_group_number=max(0, min(15, int(group) - 1)),
        collision_group_mask=list(mask) if mask else [False] * 16,
        name=_ap_unique_obj_name(name),
        name_e="",
        bone=bone,
        friction=friction, mass=mass,
        angular_damping=_clamp_damp(ang_damp), linear_damping=_clamp_damp(lin_damp), bounce=restitution,
    )
    obj.mmd_rigid.name_j = name
    _link_obj_to_group_collections(obj, rg)
    _pmxe_color_rigid_group(gi)
    return obj


def _ap_create_joint(context, root, name, rigid_a, rigid_b, center, basis,
                     lin_lo=(0, 0, 0), lin_hi=(0, 0, 0),
                     ang_lo=(0, 0, 0), ang_hi=(0, 0, 0),
                     spring_lin=(0, 0, 0), spring_ang=(0, 0, 0)):
    """ジョイントを1つ生成して返す。制限・バネは MMD軸(x,y,z)で渡す。"""
    FnRigidBody, FnModel = _ap_fn_rigid()
    if FnRigidBody is None or rigid_a is None or rigid_b is None:
        return None
    jg = FnModel.ensure_joint_group_object(context, root)
    key = ("JOINT", root.name)
    tmpl = _AP_TEMPLATE.get(key)
    if tmpl is not None and _ap_template_alive(tmpl) and tmpl.rigid_body_constraint is not None:
        obj = _ap_clone_from_template(context, tmpl, "JOINT")
    else:
        obj = FnRigidBody.new_joint_object(context, jg, FnModel.get_empty_display_size(root))
        _AP_TEMPLATE[key] = obj
    rot = basis.to_quaternion().to_euler("YXZ") if basis is not None else Euler((0, 0, 0), "YXZ")
    # MMD軸 → 格納(Blender)軸。移動は (x,z,y)、回転は上下限が入れ替わって符号反転。
    sl = _mmd_xzy(lin_lo)
    su = _mmd_xzy(lin_hi)
    au = (-ang_lo[0], -ang_lo[2], -ang_lo[1])
    al = (-ang_hi[0], -ang_hi[2], -ang_hi[1])
    FnRigidBody.setup_joint_object(
        obj=obj,
        location=Vector(center),
        rotation=rot,
        rigid_a=rigid_a, rigid_b=rigid_b,
        maximum_location=Vector(su), minimum_location=Vector(sl),
        maximum_rotation=Euler(au), minimum_rotation=Euler(al),
        spring_angular=Vector(_mmd_xzy(spring_ang)),
        spring_linear=Vector(_mmd_xzy(spring_lin)),
        name=name,
    )
    obj.name = _ap_unique_obj_name(name)
    obj.mmd_joint.name_j = name
    _link_obj_to_group_collections(obj, jg)
    return obj


# ---------------------------------------------------------------------
# ボーン連鎖の解析
# ---------------------------------------------------------------------

def _ap_chains_from_bones(arm, names):
    """選択ボーン名の集合から、親→子の連鎖（根元が先頭のリスト）を取り出す。
    髪やスカートのように同じ形の列が何本もある構造を、列ごとに分けるのが目的。"""
    pbs = {}
    for nm in names:
        pb = arm.pose.bones.get(nm)
        if pb is not None and not getattr(pb, "is_mmd_shadow_bone", False):
            pbs[nm] = pb
    def _starts_here(pb):
        """ここから新しい列を始めるか。"""
        par = pb.parent
        if par is None or par.name not in pbs:
            return True     # 選択の外が親＝根元
        # 親が枝分かれしているなら、枝それぞれを別の列として扱う。
        # ここで打ち切ると、髪の A/B/C のような枝が丸ごと抜け落ちる。
        sib = [c for c in par.children if c.name in pbs]
        return len(sib) > 1

    chains = []
    for nm, pb in pbs.items():
        if not _starts_here(pb):
            continue
        chain = [pb]
        cur = pb
        while True:
            kids = [c for c in cur.children if c.name in pbs]
            if len(kids) != 1:
                break
            cur = kids[0]
            chain.append(cur)
        chains.append(chain)
    chains.sort(key=lambda c: _natural_key(c[0].name))
    return chains


def _ap_order_chains_spatial(arm, chains, want_open=False):
    """列を、体のまわりの位置の順に並べ直す（横・斜めジョイントは、この並びで隣どうしをつなぐ）。
    名前の順だと、L/R の付いた名前（布_1_1_L、布_1_1_R、布_2_1_L…）で左右が交互に並び、
    左の外と右の外のように、離れた列どうしがつながってしまう。
    ・真上から見て、列のボーンの頭の平均の位置で並べる（根元だけだと、途中から分かれる列が真ん中に寄る）
    ・ほぼ一直線（平らな布）: 線に沿って
    ・開いた並び（布・途切れたスカート）: いちばん広く空いた所の次から（両端が最初と最後）
    ・輪（スカート）: 正面（-Y）から左回り
    左右の名前の列は、同じ側の隣どうしと、真ん中で左右をまたいでつながる並びになる。
    途切れたスカート（大きく空いた所がある）は、空いた所の両端をつながない（真ん中だけ左右をまたぐ）。
    戻り値: (並べ直した列, 開いているか)"""
    import numpy as np
    if len(chains) < 2:
        return list(chains), True
    M = arm.matrix_world
    xy = []
    for ch in chains:
        ps = [M @ pb.head for pb in ch]
        xy.append([sum(p.x for p in ps) / len(ps), sum(p.y for p in ps) / len(ps)])
    xy = np.array(xy)
    cen = xy.mean(axis=0)
    # 角度の中心は体（列の根元がぶら下がる親ボーンの頭）。列の平均だと、浅い弧（背中側の布）で中心が弧の上に来て、
    # 角度の順が崩れる
    par = [M @ ch[0].parent.head for ch in chains if ch[0].parent is not None]
    if par:
        body = np.array([sum(p.x for p in par) / len(par), sum(p.y for p in par) / len(par)])
    else:
        body = cen
    n = len(chains)
    if n >= 3:
        cov = np.cov((xy - cen).T)
        ev, evec = np.linalg.eigh(cov)
        if ev[1] > 1e-12 and ev[0] / ev[1] < 0.004:
            ax = evec[:, 1]
            order = sorted(range(n), key=lambda i: float((xy[i] - cen) @ ax))
            return [chains[i] for i in order], True
    ang = np.arctan2(xy[:, 0] - body[0], -(xy[:, 1] - body[1])) % (2 * math.pi)
    order = sorted(range(n), key=lambda i: float(ang[i]))
    is_open = n < 3
    if n >= 3:
        a = ang[order]
        g = np.diff(np.concatenate([a, [a[0] + 2 * math.pi]]))
        j = int(np.argmax(g))
        g2 = float(np.partition(g, -2)[-2])
        if float(g[j]) >= max(math.radians(60.0), 2.0 * g2):
            order = order[j + 1:] + order[:j + 1]
            is_open = True
    else:
        order = [0, 1]
    return [chains[i] for i in order], is_open


# ---------------------------------------------------------------------
# 部位（横ジョイントで繋いでよい列のまとまり）
#   同じ表示枠や同じ選択に、上着・襟・袖ベルトのように別々の部位が混ざっていることがある。
#   そのまま輪に並べて横ジョイントを張ると、上着の列と襟や袖ベルトが繋がってしまう。
#   列を「部位の名前」と「ぶら下げ先のボーン」で分け、同じ部位どうしだけを繋ぐ。
# ---------------------------------------------------------------------
_AP_POS_WORDS = ("手前", "後ろ", "うしろ", "前", "後", "横", "左", "右", "上", "下", "中", "内", "外", "奥")
_AP_POS_ASCII_RE = re.compile(r"[._\-\s]+(front|back|side|left|right|inner|outer|fr|bk|f|b)$", re.I)


def _ap_name_stem(name):
    """ボーン名の幹。末尾の番号・左右・「先」を落とす（上着_0_12 → 上着、ジャケット1-1.L → ジャケット）。"""
    s = name
    if s[:1] in ("左", "右") and len(s) > 1:
        s = s[1:]
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"(?:[._\-\s]+[LRlr]|[._\-\s]*[0-9０-９]+|先)$", "", s)
    return s.strip("._- ") or name


def _ap_part_base(name):
    """ボーン名 → 部位の名前。幹から、頭や末尾に付いた位置の言葉（前・後・横 など）も落とす。
    「スカート前」「前スカート」「スカート_後」はどれも「スカート」。
    落とすと1文字以下になる言葉（上着・外套・横髪）は落とさない。"""
    s = _ap_name_stem(name)
    changed = True
    while changed:
        changed = False
        m = _AP_POS_ASCII_RE.search(s)
        if m and len(s[:m.start()].strip("._- ")) >= 2:
            s = s[:m.start()].strip("._- ")
            changed = True
            continue
        for w in _AP_POS_WORDS:
            for t in ((s[len(w):] if s.startswith(w) else None), (s[:-len(w)] if s.endswith(w) else None)):
                if t is None:
                    continue
                t = t.strip("._- ")
                if len(t) >= 2:
                    s = t
                    changed = True
                    break
            if changed:
                break
    return s


def _ap_part_groups(arm, chains):
    """列（ポーズボーンのリスト）を、部位ごとのまとまりに分ける。
    戻り値 [[列の番号, ...], ...]。ぶら下げ先が根元に近い部位から順。

    同じ部位とみなす条件:
      ・部位の名前が同じで、ぶら下げ先のボーン（列の外にある最初の親）も同じ
        … 上着の左右の列（どちらも上半身2 からぶら下がる）、スカートの全列
      ・部位の名前が同じで、ぶら下げ先は違うが、隣どうしと言える近さにある
        … 左右の足にぶら下げたスカートの前後の合わせ目
    別の部位になるもの:
      ・部位の名前が違う（上着と襟、上着と袖ベルト）
      ・名前は同じでも、ぶら下げ先が違って離れている（左右の袖、左右の襟）"""
    n = len(chains)
    if n <= 1:
        return [list(range(n))]
    mw = arm.matrix_world
    inside = {pb.name for ch in chains for pb in ch}
    info = []
    for ch in chains:
        anchor = ch[0].parent
        while anchor is not None and anchor.name in inside:
            anchor = anchor.parent
        pts = [mw @ pb.head for pb in ch] + [mw @ ch[-1].tail]
        length = sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1))
        depth = len(ch[0].bone.parent_recursive)
        info.append((_ap_part_base(ch[0].name), anchor.name if anchor is not None else "", pts[:-1], length, depth))

    def dist(i, j):
        return min((p - q).length for p in info[i][2] for q in info[j][2])

    link = list(range(n))

    def find(i):
        while link[i] != i:
            link[i] = link[link[i]]
            i = link[i]
        return i

    classes = {}
    for i in range(n):
        classes.setdefault((info[i][0], info[i][1]), []).append(i)
    for members in classes.values():
        for i in members[1:]:
            link[find(i)] = find(members[0])
    # 列の間隔の目安。同じ仲間がいればいちばん近い列までの距離、ひとりなら自分の長さから
    space = {}
    for members in classes.values():
        for i in members:
            near = [dist(i, j) for j in members if j != i]
            space[i] = min(near) if near else info[i][3] * 0.75
    for i in range(n):
        for j in range(i + 1, n):
            if info[i][0] != info[j][0] or info[i][1] == info[j][1] or find(i) == find(j):
                continue
            if dist(i, j) <= 1.5 * max(space[i], space[j]):
                link[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    out = list(groups.values())
    out.sort(key=lambda g: (min(info[i][4] for i in g), min(g)))
    return out


def _ap_body_axis_xy(arm):
    """体の縦軸の水平位置 (x, y)。見つからなければ (0.0, None)。

    左右は必ず 0（左右対称なモデル前提）。前後だけ背骨のボーンから取る。"""
    for nm in ("下半身", "上半身", "センター", "ｾﾝﾀｰ", "グルーブ", "全ての親", "腰"):
        pb = arm.pose.bones.get(nm)
        if pb is not None:
            return 0.0, (arm.matrix_world @ pb.head).y
    heads = [arm.matrix_world @ pb.head for pb in arm.pose.bones
             if not getattr(pb, "is_mmd_shadow_bone", False)]
    if not heads:
        return 0.0, None
    return 0.0, sum(p.y for p in heads) / len(heads)


def _ap_plane_normal(verts, hint=None, min_n=6):
    """頂点群がいちばん薄い向き＝板の法線を返す。取れなければ None。

    布の板は「メッシュのいちばん薄い方向」を厚み方向にしたい。
    体の中心から見た外向きで代用すると、ひらひらした前掛けのように
    面が体の方を向いていない布で、段ごとに板がバラバラの角度になる。
    共分散行列のいちばん小さい固有値の向き＝面の法線。
    hint（外向きの目安）と逆を向いていたら反転して、段ごとに表裏が
    入れ替わらないようにする。"""
    if verts is None or len(verts) < min_n:
        return None
    try:
        import numpy as np
    except Exception:
        return None
    P = np.array([[v.x, v.y, v.z] for v in verts], dtype=float)
    P -= P.mean(axis=0)
    try:
        _w, V = np.linalg.eigh(P.T @ P)
    except Exception:
        return None
    n = Vector((float(V[0][0]), float(V[1][0]), float(V[2][0])))
    if n.length < 1e-9:
        return None
    n.normalize()
    if hint is not None and n.dot(hint) < 0.0:
        n = -n
    return n


def _ap_smooth_dirs(dirs, passes=1):
    """列に沿って向きをならす。None はそのまま残す。

    段ごとに法線を測ると、メッシュの細かい凹凸で1段ずつ角度が振れて
    板がガタガタに並ぶ。前後の段と平均して並びを揃える。"""
    out = list(dirs)
    for _ in range(max(0, int(passes))):
        cur = list(out)
        for i, d in enumerate(cur):
            if d is None:
                continue
            acc = d.copy()
            for j in (i - 1, i + 1):
                if 0 <= j < len(cur) and cur[j] is not None:
                    acc += cur[j] * 0.5
            if acc.length > 1e-6:
                out[i] = acc.normalized()
    return out


def _ap_chain_radials(chains, arm):
    """連鎖ごとに「体の軸から外へ向かう向き」を返す。

    スカートや裾の板は、円周に沿って並べて厚み方向を外向きにしたい。
    剛体のローカル軸は長軸(Z)しかボーンから決まらず、残り2軸は適当な
    基準ベクトルから作られるため、放っておくと全部の板が同じ向きになる。
    段ごとに、そのボーンの根元が体の縦軸からどちらにあるかを見て決める。
    列の先頭だけで決めると、同じ列の末尾に別方向の飾りがぶら下がっている
    モデルでその飾りが90度ねじれる。

    中心は「体の縦軸」を使う。選んだ列だけの重心にすると、前掛けのように
    前面にしか列が無いとき重心まで前へ寄ってしまい、外向きが横や後ろを
    向いて板が90度ねじれる。"""
    if not chains:
        return []
    amw = arm.matrix_world
    cx, cy = _ap_body_axis_xy(arm)
    if cy is None:
        pts = [(amw @ c[0].head) for c in chains]
        cx = sum(p.x for p in pts) / len(pts)
        cy = sum(p.y for p in pts) / len(pts)
    out = []
    for ch in chains:
        col = []
        last = None
        for pb in ch:
            p = amw @ pb.head
            d = Vector((p.x - cx, p.y - cy, 0.0))
            if d.length < 1e-5:
                # 中心にある段は、その列で直前に取れた向き（無ければ前）
                d = last if last is not None else Vector((0.0, -1.0, 0.0))
            d = d.normalized()
            last = d
            col.append(d)
        out.append(col)
    return out


def _ap_roll_center_xy(arm, names, mode="AUTO", cursor=None):
    """ロールを向ける中心の水平位置 (x, y)。

    AUTO: 選んだ列の根元（親が選択外のボーン）の重心。ただし根元が体の軸を
          180度以上囲んでいなければ（前掛け・片側だけの飾り）体の軸にする。
          重心にすると前へ寄って、外向きが横を向いてしまうため。
    BODY: 背骨のボーン（下半身など）の位置。CURSOR: 3Dカーソル。"""
    amw = arm.matrix_world
    bx, by = _ap_body_axis_xy(arm)
    if mode == "CURSOR" and cursor is not None:
        return float(cursor[0]), float(cursor[1])
    sel = set(names)
    roots = []
    for nm in names:
        pb = arm.pose.bones.get(nm)
        if pb is None:
            continue
        if pb.parent is None or pb.parent.name not in sel:
            roots.append(amw @ pb.head)
    if not roots:
        roots = [amw @ arm.pose.bones[nm].head for nm in names if nm in arm.pose.bones]
    if not roots:
        return bx, (by if by is not None else 0.0)
    cx = sum(p.x for p in roots) / len(roots)
    cy = sum(p.y for p in roots) / len(roots)
    if mode == "BODY":
        return (bx, by) if by is not None else (cx, cy)
    if by is None or len(roots) < 3:
        return cx, cy
    # 体の軸まわりの角度の広がり。最大のすき間が 180度 より狭ければ囲んでいる
    angs = sorted(math.atan2(p.y - by, p.x - bx) for p in roots)
    gaps = [angs[i + 1] - angs[i] for i in range(len(angs) - 1)]
    gaps.append(angs[0] + 2.0 * math.pi - angs[-1])
    if max(gaps) <= math.pi:
        return cx, cy
    return bx, by


def _ap_fix_bone_rolls(arm, names, cx, cy):
    """選択ボーンのロールを、ローカルZ軸が水平に (cx, cy) の軸を向くように揃える。
    編集モードで呼ぶ。板の厚み方向＝Z、幅（円周方向）＝X になる。
    （Blenderの「ロールの再計算→カーソル」をスカートの中心でかけたのと同じ）
    戻り値は直したボーン数。"""
    amw = arm.matrix_world
    inv3 = amw.to_3x3().inverted()
    ebs = arm.data.edit_bones
    n = 0
    for nm in names:
        eb = ebs.get(nm)
        if eb is None:
            continue
        h = amw @ eb.head
        d = Vector((cx - h.x, cy - h.y, 0.0))
        if d.length < 1e-6:
            continue
        ax = (amw @ eb.tail) - h
        if ax.length < 1e-9 or abs(d.normalized().dot(ax.normalized())) > 0.999:
            continue        # 真横に寝たボーンは中心方向＝軸なので決められない
        eb.align_roll((inv3 @ d).normalized())
        n += 1
    return n


def _ap_chain_roll_dirs(chains, arm):
    """ボーンロールから「板の厚み方向」を返す（_ap_chain_radials と同じ形）。

    ボーンのローカルZ軸を使う。PMXEで手置きしたスカートは Z が体の中心を向くように
    ロールを揃えてあるので、符号は体の軸から見て外向きに揃え直す
    （「外向き」で作ったときと同じ向きになり、ジョイントの軸も一致する）。"""
    if not chains:
        return []
    amw = arm.matrix_world
    m3 = amw.to_3x3()
    cx, cy = _ap_body_axis_xy(arm)
    if cy is None:
        pts = [(amw @ c[0].head) for c in chains]
        cx = sum(p.x for p in pts) / len(pts)
        cy = sum(p.y for p in pts) / len(pts)
    out = []
    for ch in chains:
        col = []
        for pb in ch:
            z = m3 @ pb.z_axis
            if z.length < 1e-9:
                z = Vector((0.0, -1.0, 0.0))
            z = z.normalized()
            p = amw @ pb.head
            d = Vector((p.x - cx, p.y - cy, 0.0))
            if d.length > 1e-5 and z.dot(d) < 0.0:
                z = -z
            col.append(z)
        out.append(col)
    return out


def _ap_ring_sort(chains, arm):
    """連鎖を円周順（モデル中心まわりの角度順）に並べ替える。
    スカートの横ジョイントを隣同士で張るため。"""
    if len(chains) < 3:
        return chains
    pts = [(arm.matrix_world @ c[0].head) for c in chains]
    cx = sum(p.x for p in pts) / len(pts)
    cy = sum(p.y for p in pts) / len(pts)
    order = sorted(range(len(chains)),
                   key=lambda i: math.atan2(pts[i].y - cy, pts[i].x - cx))
    return [chains[i] for i in order]


def _ap_chain_widths(spans, loop=True):
    """各(列, 段)について「隣の列の同じ段までの距離」を返す。

    スカートの板の横幅を決めるのに使う。隣が無い段は同じ列の他の段から借りる。
    spans は [[(head, end), ...], ...]（列ごと・段ごとのボーン区間）。

    距離は区間の中点どうしで測る。剛体は中点に置くので、ボーンの根元で測ると
    裾広がりのスカートでは板の位置での間隔より狭くなり、隣との隙間が開く。

    左右の隣までの距離は**遠いほう**を採る。平均にすると、間隔が広い側に
    隙間ができてしまう。遠いほうに合わせれば必ず隣と接するか少し重なる
    （同じ用途の剛体は自己非衝突なので、重なっても害はない）。"""
    n = len(spans)
    if n < 2:
        return [[0.0] * len(c) for c in spans]
    def mid(sp):
        return (sp[0] + sp[1]) * 0.5

    out = []
    for ci, col in enumerate(spans):
        row = []
        for li in range(len(col)):
            p = mid(col[li])
            ds = []
            for d in (-1, 1):
                cj = ci + d
                if loop:
                    cj %= n            # 輪になっているなら端から端へ回り込む
                elif not (0 <= cj < n):
                    continue
                if cj == ci or li >= len(spans[cj]):
                    continue
                ds.append((mid(spans[cj][li]) - p).length)
            row.append(max(ds) if ds else 0.0)
        # 隣が無かった段は、その列で取れた値で埋める
        known = [v for v in row if v > 0.0]
        if known:
            avg = sum(known) / len(known)
            row = [v if v > 0.0 else avg for v in row]
        out.append(row)
    return out


def _ap_rigid_by_bone(root, exclude=None, guards=True):
    """root配下の「ボーン名 → 剛体のリスト」辞書。連鎖の根元のぶら下げ先を探すのに使う。
    胴のように同じボーンへ左右2つ付いていることがあるので全部持つ。

    guards=False ならガード剛体を入れない。ガードは体のボーンに付いたボーン追従の剛体なので、
    入れておくと根元のジョイントがガードへぶら下がることがある。ガードは作り直しや削除で
    消えるものなので、そのたびにジョイントの剛体Aが空になる（不正ジョイント）。"""
    by_bone = {}
    for o in _iter_descendants(root):
        if _mmd_type(o) != "RIGID_BODY":
            continue
        if exclude and o in exclude:
            continue
        if not guards and _ap_tag_of(o) == "GUARD":
            continue
        b = o.mmd_rigid.bone
        if b:
            by_bone.setdefault(b, []).append(o)
    return by_bone


def _ap_parent_rigid(root, pb, exclude=None, by_bone=None, at=None):
    """ボーン pb の祖先に割り当てられた既存剛体を返す。
    連鎖の先頭をどこへぶら下げるか（体の基礎剛体）を決めるのに使う。

    at（連鎖の根元のワールド位置）を渡すと、同じボーンに複数ある場合
    （胴の左右ペアなど）はそこから一番近いものを選ぶ。
    左右対称なものが片側だけにぶら下がるのを防ぐ。"""
    if by_bone is None:
        by_bone = _ap_rigid_by_bone(root, exclude)
    cur = pb.parent
    while cur is not None:
        lst = by_bone.get(cur.name)
        if lst:
            if at is not None and len(lst) > 1:
                return min(lst, key=lambda o: (o.matrix_world.translation - at).length)
            return lst[0]
        cur = cur.parent
    return None


# つなぎ直しを止めておく数。部位ごと・表示枠ごとに続けて作っている途中は、親になる剛体が
# まだ出来ていないことがある。そこでつなぎ直すと、もっと遠い親（頭など）へ繋いでしまうので、
# 全部作り終わるまで待つ。
_AP_HEAL_HOLD = [0]


def _ap_anchor_for_bone(arm, bone_name, by_bone, at=None, skip=None, include_self=False):
    """ボーン bone_name の親筋をさかのぼり、最初に見つかった剛体を返す（無ければ None）。
    同じボーンに複数あれば at（ワールド位置）にいちばん近いもの。skip の剛体は選ばない。"""
    pb = arm.pose.bones.get(bone_name) if arm is not None else None
    if pb is None:
        return None
    cur = pb if include_self else pb.parent
    while cur is not None:
        lst = [o for o in by_bone.get(cur.name, ()) if o is not skip]
        if lst:
            if at is not None and len(lst) > 1:
                return min(lst, key=lambda o: (o.matrix_world.translation - at).length)
            return lst[0]
        cur = cur.parent
    return None


def _ap_heal_joints(root, arm=None, remove_orphans=False, force=False):
    """このアドオンで作ったジョイントのうち、つなぎ先が空になったものをつなぎ直す。
    戻り値 {"relinked": つなぎ直した数, "removed": 消した数, "left": 直せず残った数}。

    剛体を消す操作（ガードの削除・作り直し、グループの削除・作り直し、体の基礎剛体の作り直し）の
    あとで呼ぶ。消えた剛体を指していたジョイントは参照が空になり、そのままだと不正ジョイントになる。

    ・縦ジョイントの親側が空 → 子側の剛体のボーンから親筋をさかのぼり、最初に見つかった剛体へ繋ぐ
      （作るときと同じ決め方。ガード剛体は選ばない）
    ・親側がガード剛体 → 同じ決め方で体の基礎剛体などへ繋ぎ替える（ガードを消しても空にならないように）
    ・親筋に剛体が1つも無い → そのまま残す（体の基礎剛体を作れば、そのときつなぎ直す）
    ・子側が空、横・斜めジョイントの片側が空 → 相手を決められない残骸。
      remove_orphans=True のときだけ消す（ボタンから直すとき）。自動では消さない

    逆ジョイントは剛体A・Bが入れ替わっているので、親側・子側を読み替える。
    触るのはこのアドオンの目印が付いたジョイントだけ。"""
    stats = {"relinked": 0, "removed": 0, "left": 0}
    if root is None or (_AP_HEAL_HOLD[0] > 0 and not force):
        return stats

    def ok(o):
        return o is not None and _mmd_type(o) == "RIGID_BODY" and _is_scene_alive(o)

    todo = []
    for j in _iter_descendants(root):
        if _mmd_type(j) != "JOINT" or not _ap_tag_of(j):
            continue
        rbc = getattr(j, "rigid_body_constraint", None)
        if rbc is None:
            continue
        pa_attr, ch_attr = (("object2", "object1") if _ap_is_reverse(j) else ("object1", "object2"))
        pa, ch = getattr(rbc, pa_attr), getattr(rbc, ch_attr)
        if ok(pa) and ok(ch) and pa is not ch and _ap_tag_of(pa) != "GUARD":
            continue
        todo.append((j, rbc, pa_attr, pa, ch))
    if not todo:
        return stats
    if arm is None:
        arm = _model_armature(root)
    try:
        bpy.context.view_layer.update()       # 作ったばかりの剛体の位置を確定させる
    except Exception:
        pass
    by_bone = _ap_rigid_by_bone(root, guards=False)
    dead = []
    for j, rbc, pa_attr, pa, ch in todo:
        if _ap_is_support(j):
            # 長い房の補助ジョイントは、覚えておいた付け根のボーンの剛体へつなぎ直す
            new = None
            if ok(ch):
                new = _ap_anchor_for_bone(arm, j.get(_AP_SUP_KEY), by_bone, at=j.matrix_world.translation,
                                          skip=ch, include_self=True)
            if new is None:
                if remove_orphans:
                    dead.append(j)
                else:
                    stats["left"] += 1
                continue
            try:
                setattr(rbc, pa_attr, new)
                stats["relinked"] += 1
            except Exception:
                stats["left"] += 1
            continue
        vertical = _ap_joint_kind(j) == "V"
        if not ok(ch) or not vertical:
            # 子側が無い／横・斜めの片側が無い: 相手を決められない
            if not ok(ch) or not ok(pa):
                if remove_orphans:
                    dead.append(j)
                else:
                    stats["left"] += 1
            continue
        new = _ap_anchor_for_bone(arm, ch.mmd_rigid.bone, by_bone,
                                  at=j.matrix_world.translation, skip=ch)
        if new is None:
            if not ok(pa) or pa is ch:
                stats["left"] += 1
            continue                      # ガードに繋がっていて、ほかに繋ぐ先が無い: そのまま
        try:
            setattr(rbc, pa_attr, new)
            stats["relinked"] += 1
        except Exception:
            stats["left"] += 1
    for j in dead:
        try:
            bpy.data.objects.remove(j, do_unlink=True)
            stats["removed"] += 1
        except Exception:
            stats["left"] += 1
    return stats


# ---------------------------------------------------------------------
# グラデーション（根元→末端）
# ---------------------------------------------------------------------

def _ap_lerp(a, b, t):
    return a + (b - a) * t


def _ap_lerp3(a, b, t):
    return tuple(_ap_lerp(a[i], b[i], t) for i in range(3))


_AP_STRAND_DAMP = 0.95         # ボーンの密度で決めるとき（柔軟剤の髪・紐など）の減衰


# ---------------------------------------------------------------------
# 手で変えた数値を見分ける
#   自動で数値を入れたとき（プリセット・方式・グループを選んだとき、理論値を入れたとき）の値を、シーンに覚えておく。
#   作るときに、覚えた値と違う欄は「手で変えた」とみなし、理論値やボーンの密度の自動の値で上書きしない。
#   それまでは、柔軟剤で作り直すと、手で入れた質量や回転が自動の値に戻っていた（ユーザー指摘 2026-11-27）。
# ---------------------------------------------------------------------
_AP_AUTO_FP_KEY = "mmd_pbe_auto_values"
_AP_AUTO_GROUPS = {
    "MASS": ("ap_mass_top", "ap_mass_bottom"),
    "DAMP": ("ap_lin_damp_top", "ap_lin_damp_bottom", "ap_ang_damp_top", "ap_ang_damp_bottom"),
    "VANG": ("ap_ang_upper_top", "ap_ang_upper_bottom", "ap_ang_lower_top", "ap_ang_lower_bottom"),
    "SIDE": tuple("ap_%s%s_%s_%s" % (p, k, e, t) for p in ("s_", "d_") for k in ("ang", "lin") for e in ("lower", "upper")
                  for t in ("top", "bottom"))
            + tuple("ap_%sspring_%s_%s" % (p, k, t) for p in ("s_", "d_") for k in ("lin", "ang") for t in ("top", "bottom")),
    # 剛体の大きさ（数値で決める欄）
    "DIMW": ("ap_dim_w",), "DIMH": ("ap_dim_h",), "DIMD": ("ap_dim_d",), "DIMR": ("ap_dim_r",), "DIMC": ("ap_dim_c",),
    "DIMTR": ("ap_dim_top_r",), "DIMPR": ("ap_dim_tip_r",),
}
# 大きさの欄 → (形, 剛体の大きさの添字)。箱は 横幅=0・奥行=1・高さ=2、カプセルは 半径=0・高さ=1、球は 半径=0
_AP_DIM_FIELDS = (("DIMW", "ap_dim_w", "BOX", 0), ("DIMD", "ap_dim_d", "BOX", 1), ("DIMH", "ap_dim_h", "BOX", 2),
                  ("DIMR", "ap_dim_r", "CAPSULE", 0), ("DIMC", "ap_dim_c", "CAPSULE", 1), ("DIMR", "ap_dim_r", "SPHERE", 0))


def _ap_dims_apply(s, plan):
    """作る前の大きさ（plan[列][段] = [中心, 向き, 大きさ, 頂点数, 形, ...]）に、数値で決めた欄を入れる。
    t は段の位置（根元 0 → 先 1）。数値で決めた欄の集合を返す。"""
    edited = _ap_user_edited(s)
    for g, prop, shape, k in _AP_DIM_FIELDS:
        if g not in edited:
            continue
        a, b = getattr(s, prop)
        for col in plan:
            rows = [li for li, it in enumerate(col) if it[4] == shape]
            if not rows:
                continue
            lo, hi = rows[0], rows[-1]
            for li in rows:
                t = 0.0 if hi == lo else (li - lo) / float(hi - lo)
                col[li][2][k] = max(1e-4, a + (b - a) * t)
    return edited


# 大きさの欄を、プログラムが書くとき（作ったあとの書き戻し・グループを選んで読み込む・プリセット）は 1 以上。
# そのあいだは、欄を変えても剛体を変えない（変えるのは、画面で数値を入れたときだけ）
_AP_DIM_QUIET = [0]

# 大きさの欄 → (手で変えた印の欄, どの剛体か, 大きさの添字)。
#   "BOX" … 箱の段（布の板）、"TOP" / "TIP" … 箱の布で、上の段・先端の段を球・カプセルにした段、
#   "ROUND" … 球・カプセルの布（箱でない布）
_AP_DIM_LIVE = {
    "ap_dim_w": ("DIMW", "BOX", 0), "ap_dim_d": ("DIMD", "BOX", 1), "ap_dim_h": ("DIMH", "BOX", 2),
    "ap_dim_r": ("DIMR", "ROUND", 0), "ap_dim_c": ("DIMC", "ROUND", 1),
    "ap_dim_top_r": ("DIMTR", "TOP", 0), "ap_dim_tip_r": ("DIMPR", "TIP", 0),
}


def _ap_dims_live(s, context, prop):
    """大きさの欄 prop を画面で変えたとき、編集中のグループの剛体の大きさを、その場で変える（作り直さない）。
    列ごとに、その種類の段の根元 → 先へまっすぐ。位置とジョイントは変えない。グループの記録にも残す。"""
    if _AP_DIM_QUIET[0] or prop not in _AP_DIM_LIVE:
        return 0
    unit = getattr(s, "ap_unit_active", "")
    if not unit:
        return 0
    try:
        from .utils import _pmxe_model_root
        root = _pmxe_model_root(context)
    except Exception:
        root = None
    if root is None:
        return 0
    g, kind, k = _AP_DIM_LIVE[prop]
    a, b = getattr(s, prop)
    cols = {}
    for o in _ap_unit_objs(root, unit, "RIGID_BODY"):
        if o.mmd_rigid.type == "0" or _ap_is_balancer(o) or o.get(_AP_BH_KEY):
            continue
        cols.setdefault(o.get(_AP_CHAIN_KEY), {})[int(o.get(_AP_LEVEL_KEY) or 0)] = o
    n = 0
    for col in cols.values():
        seq = [col.get(i) for i in range(max(col) + 1)]
        if kind == "BOX":
            rows = [(li, o) for li, o in enumerate(seq) if o is not None and o.mmd_rigid.shape == "BOX"]
        elif kind == "ROUND":
            rows = [(li, o) for li, o in enumerate(seq) if o is not None and o.mmd_rigid.shape in ("SPHERE", "CAPSULE")]
        else:
            rows = _ap_round_rows(seq, "top" if kind == "TOP" else "tip")
        if not rows:
            continue
        lo, hi = rows[0][0], rows[-1][0]
        for li, o in rows:
            if kind == "ROUND" and k == 1 and o.mmd_rigid.shape != "CAPSULE":
                continue
            t = 0.0 if hi == lo else (li - lo) / float(hi - lo)
            sz = list(o.mmd_rigid.size)
            sz[k] = max(1e-4, a + (b - a) * t)
            # 頂点を直接書く（モデル B のジャケット 112 剛体で 0.28 秒 → 数ミリ秒。大きさは頂点から読まれる）
            if not _ap_write_rigid_mesh(o, o.mmd_rigid.shape, sz):
                o.mmd_rigid.size = sz
            n += 1
    if n:
        try:
            context.view_layer.update()     # 頂点を書いた剛体の大きさを確定する（1 回だけ）
        except Exception:
            pass
    # グループの記録にも、変えた値と「手で変えた」印を残す（選び直しても、作り直しても、この値のまま）
    e = _ap_units(root).get(unit)
    cfg = _ap_unit_cfg_parse(e["cfg"]) if e else None
    if cfg is not None:
        vals = dict(cfg.get("values") or {})
        vals[prop] = [round(float(x), 7) for x in getattr(s, prop)]
        cfg["values"] = vals
        cfg["edited"] = sorted(set(cfg.get("edited", ())) | {g})
        _ap_unit_store(root, unit, cfg)
    return n


def _ap_round_rows(col, which):
    """列（段の順の剛体）のうち、箱の布の上の段（which="top"）・先端の段（"tip"）として球・カプセルにした段の (段, 剛体)。
    箱の段より上（根元側）・下（先側）にある、球かカプセルの段。"""
    box = [li for li, o in enumerate(col) if o is not None and o.mmd_rigid.shape == "BOX"]
    if not box:
        return []
    lo, hi = min(box), max(box)
    out = []
    for li, o in enumerate(col):
        if o is None or o.mmd_rigid.type == "0" or o.mmd_rigid.shape not in ("SPHERE", "CAPSULE"):
            continue
        if (which == "top" and li < lo) or (which == "tip" and li > hi):
            out.append((li, o))
    return out


def _ap_dims_apply_round(s, plan):
    """作る前の大きさ（plan）で、上の段（it[7]）・先端の段（it[6]）を球・カプセルにした段の半径を、
    数値で決めた欄（上の段の半径・先端の半径）の値にする。根元 → 先へまっすぐ（その段の中で）。"""
    edited = _ap_user_edited(s)
    for g, prop, idx in (("DIMTR", "ap_dim_top_r", 7), ("DIMPR", "ap_dim_tip_r", 6)):
        if g not in edited:
            continue
        a, b = getattr(s, prop)
        for col in plan:
            rows = [li for li, it in enumerate(col) if len(it) > idx and it[idx] and it[4] in ("SPHERE", "CAPSULE")]
            if not rows:
                continue
            lo, hi = min(rows), max(rows)
            for li in rows:
                t = 0.0 if hi == lo else (li - lo) / float(hi - lo)
                col[li][2][0] = max(1e-4, a + (b - a) * t)


def _ap_dims_fill(s, grid):
    """自動のままの大きさの欄に、作り終えた剛体の実際の大きさを書き戻す（画面に出すため）。
    grid[列][段] = 剛体。根元の段と先の段の、列の真ん中の値。
    箱の布では、上の段・先端の段の球・カプセルの半径は「上の段の半径」「先端の半径」へ入れ、「半径」には入れない。"""
    import statistics as _st
    edited = _ap_user_edited(s)
    wrote = []
    box_cloth = getattr(s, "ap_shape", "BOX") == "BOX"
    for g, prop, which in (("DIMTR", "ap_dim_top_r", "top"), ("DIMPR", "ap_dim_tip_r", "tip")):
        if g in edited:
            continue
        rows = []
        for col in grid:
            try:
                rows.extend((li, float(o.mmd_rigid.size[0])) for li, o in _ap_round_rows(col, which))
            except ReferenceError:
                pass
        if not rows:
            continue
        first = min(li for li, _v in rows)
        last = max(li for li, _v in rows)
        _AP_DIM_QUIET[0] += 1
        try:
            setattr(s, prop, (round(_st.median([v for li, v in rows if li == first]), 4),
                              round(_st.median([v for li, v in rows if li == last]), 4)))
        finally:
            _AP_DIM_QUIET[0] -= 1
        wrote.append(g)
    for g, prop, shape, k in _AP_DIM_FIELDS:
        if g in edited:
            continue
        if box_cloth and shape != "BOX":
            continue                    # 箱の布の球・カプセルは、上の段・先端の欄で扱う
        rows = []
        for col in grid:
            for li, o in enumerate(col):
                try:
                    if o is not None and o.mmd_rigid.type != "0" and o.mmd_rigid.shape == shape:
                        rows.append((li, float(o.mmd_rigid.size[k])))
                except ReferenceError:
                    pass
        if not rows:
            continue
        first = min(li for li, _v in rows)
        last = max(li for li, _v in rows)
        _AP_DIM_QUIET[0] += 1
        try:
            setattr(s, prop, (round(_st.median([v for li, v in rows if li == first]), 4),
                              round(_st.median([v for li, v in rows if li == last]), 4)))
        finally:
            _AP_DIM_QUIET[0] -= 1
        if g not in wrote:
            wrote.append(g)
    if wrote:
        _ap_auto_stamp(s, wrote)



def _ap_auto_values(s, group):
    out = []
    for n in _AP_AUTO_GROUPS[group]:
        v = getattr(s, n, 0.0)
        try:
            out.extend(round(float(x), 5) for x in v)
        except TypeError:
            out.append(round(float(v), 5))
    return out


def _ap_auto_stamp(s, groups=None, user=()):
    """いまの数値を「自動で入れた値」として覚える（groups を渡せば、その欄だけ）。
    user に入れた欄は「手で変えた」印にする（値が同じでも、自動の値で上書きしない）。"""
    try:
        sc = s.id_data
        d = _json.loads(sc.get(_AP_AUTO_FP_KEY) or "{}")
    except Exception:
        return
    for g in (_AP_AUTO_GROUPS if groups is None else groups):
        d[g] = _ap_auto_values(s, g)
    for g in user:
        if g in _AP_AUTO_GROUPS:
            d[g] = "USER"
    sc[_AP_AUTO_FP_KEY] = _json.dumps(d)


def _ap_user_edited(s):
    """自動で入れた値から、手で変えた欄の集合（MASS / DAMP / VANG / SIDE）。覚えた値が無い欄は数えない。"""
    try:
        d = _json.loads(s.id_data.get(_AP_AUTO_FP_KEY) or "{}")
    except Exception:
        return set()
    return {g for g in _AP_AUTO_GROUPS if g in d and (d[g] == "USER" or d[g] != _ap_auto_values(s, g))}


def _ap_strand_info(o):
    """房（同じグループ・同じ列の物理剛体）の (段数, ボーンの平均の長さ, 自分の段)。分からなければ None。"""
    unit = _ap_unit_of(o)
    chain = o.get(_AP_CHAIN_KEY)
    if not unit or chain is None:
        return None
    root = o
    while root is not None and _mmd_type(root) != "ROOT":
        root = root.parent
    if root is None:
        return None
    arm = _model_armature(root)
    if arm is None:
        return None
    sca = arm.matrix_world.to_scale()
    sca = (abs(sca.x) + abs(sca.y) + abs(sca.z)) / 3.0
    rows, lens = 0, []
    for r in _ap_unit_objs(root, unit, "RIGID_BODY"):
        if r.get(_AP_CHAIN_KEY) != chain or _ap_is_balancer(r) or r.mmd_rigid.type == "0":
            continue
        rows += 1
        b = arm.data.bones.get(r.mmd_rigid.bone)
        if b is not None and b.length > 1e-6:
            pb = arm.pose.bones.get(b.name)
            if pb is not None and _ap_is_dummy_tip(pb):
                lens.append((_ap_bone_end(arm, pb) - arm.matrix_world @ pb.head).length)   # 仮の先の長さ 1 は使わない
            else:
                lens.append(b.length * sca)
    if not rows or not lens:
        return None
    return rows, sum(lens) / len(lens), int(o.get(_AP_LEVEL_KEY) or 0)


def _ap_grad_rigid(o, t, s):
    """剛体へ根元→末端のグラデーションを適用（t=0が根元、1が末端）。"""
    rb = o.rigid_body
    if rb is None or _ap_is_balancer(o):
        return False            # おもりの質量は、持ち主の剛体から計算で決まる
    if o.get(_AP_BM_KEY):
        return False            # 補助を挟んだ胸の剛体は、専用の質量と減衰（_ap_breast_build）のまま
    if s.ap_grad_mass:
        # 合流する列（両端がつながった鎖）は、質量だけ一様にする（根元の値）。
        # 輪の真ん中はスカートに触れる所で、そこを軽くするとスカートの剛体に蹴られて跳ね上がる
        tm = 0.0 if o.get(_AP_T_KEY) is not None else t
        if getattr(s, "ap_mass_geo", False) and s.ap_mass_top > 1e-6 and s.ap_mass_bottom > 1e-6:
            # 等比: 1 段ごとに同じ割合で軽くする（理論値。どの段も、支える重さ ÷ 自分の質量 が同じになる）
            rb.mass = max(1e-4, s.ap_mass_top * (s.ap_mass_bottom / s.ap_mass_top) ** tm)
        else:
            rb.mass = max(1e-4, _ap_lerp(s.ap_mass_top, s.ap_mass_bottom, tm))
        if getattr(s, "ap_density_auto", False) and o.get(_AP_T_KEY) is None and "MASS" not in _ap_user_edited(s):
            # 房ごとに等比で軽くする。比は「段数から決まる比（理論値）」と「プリセットの根元→先の比を段数で割った比」の軽いほう。
            # 長い房は理論値が効き（全部同じ重さだと長い紐が流れた）、短い房はプリセットが効く
            # （2 段のリボンを理論値どおり同じ重さにすると、先が重くて垂れた。モデル B の頭のリボン −0.2° → −1.8°）
            info = _ap_strand_info(o)
            if info is not None:
                from . import ap_theory as _apt
                rows, _L, lv = info
                q = _apt.mass_ratio_for(rows)
                if rows > 1 and s.ap_mass_top > 1e-6 and 0.0 < s.ap_mass_bottom < s.ap_mass_top:
                    q = min(q, (s.ap_mass_bottom / s.ap_mass_top) ** (1.0 / (rows - 1)))
                rb.mass = max(1e-4, s.ap_mass_top * q ** lv)
    if s.ap_grad_damp:
        rb.linear_damping = _clamp_damp(_ap_lerp(s.ap_lin_damp_top, s.ap_lin_damp_bottom, t))
        rb.angular_damping = _clamp_damp(_ap_lerp(s.ap_ang_damp_top, s.ap_ang_damp_bottom, t))
        if (getattr(s, "ap_density_auto", False) and not s.ap_side_joints and "DAMP" not in _ap_user_edited(s)
                and _ap_strand_info(o) is not None):
            # 髪・紐など（横ジョイントの無い物）: 手付けのモデル（モデル B・モデル E・モデル F の根元）にそろえて 0.95。
            # 布は理論値の減衰のまま（手付けの布は 0.9〜1.0 とばらばらで、理論値はビューアの震えで確かめてある）。
            # 髪のプリセットの 0.99 だと、手付けより振れが小さかった（モデル B の前髪: 揺らしたときの振れ 0.47 に対して 0.18）
            rb.linear_damping = rb.angular_damping = _AP_STRAND_DAMP
        # 摩擦と反発も根元→末端で変える（手付けモデルは摩擦 0.1→1.0）
        rb.friction = max(0.0, _ap_lerp(s.ap_friction, s.ap_friction_bottom, t))
        rb.restitution = min(1.0, max(0.0, _ap_lerp(s.ap_rest_top, s.ap_rest_bottom, t)))
    return True


def _ap_cols_factor(s, cols, kind="S"):
    """列数からジョイントをゆるめる倍率（1.0 以上）を返す。

    基準は参考にした手付けのモデルのスカート（22列）。硬さ「ふつう」の数値はこのモデルの
    実測なので、22列のときが倍率1。列が減ると隣の列との角度（360°÷列数）が開き、
    同じ制限値のままでは1か所の動きが輪の広い範囲へ伝わって布が硬く見える。
    そこで 基準の列数÷列数 を「効き」乗した倍率を掛ける（効き1で列数に反比例）。

    cols が 0 や None のもの（1本物理・横ジョイントを張らない作り）は対象外で 1.0。
    縦ジョイントは「縦ジョイントもゆるめる」がオンのときだけ掛ける。
    基準より列が多いときは締めない（1.0）。"""
    if not getattr(s, "ap_cols_loosen", False) or not cols:
        return 1.0
    if kind == "V" and not getattr(s, "ap_cols_vert", False):
        return 1.0
    base = max(1, int(getattr(s, "ap_cols_base", 22)))
    n = max(1, int(cols))
    if n >= base:
        return 1.0
    f = (float(base) / n) ** max(0.0, float(getattr(s, "ap_cols_power", 1.0)))
    return max(1.0, min(float(getattr(s, "ap_cols_max", 3.0)), f))


def _ap_joint_grad_values(s, kind, t, cols=None):
    """ジョイントの種類と段位置 t から (回転下限, 回転上限, 移動下限, 移動上限,
    バネ移動, バネ回転) を返す。いずれも MMD 軸 (x, y=ねじり, z)。

    縦・横・斜めはそれぞれ別のプロパティ組を持つ。接頭辞で引き分ける。
    cols（その物理の列数）を渡すと、列数に応じてゆるめた値を返す
    （回転制限と移動制限は倍率を掛け、バネは倍率で割る。回転は ±180° まで）。"""
    p = _ap_joint_prefix(kind)
    g = lambda n: getattr(s, "ap_%s%s" % (p, n))
    vals = (_ap_lerp3(g("ang_lower_top"), g("ang_lower_bottom"), t),
            _ap_lerp3(g("ang_upper_top"), g("ang_upper_bottom"), t),
            _ap_lerp3(g("lin_lower_top"), g("lin_lower_bottom"), t),
            _ap_lerp3(g("lin_upper_top"), g("lin_upper_bottom"), t),
            _ap_lerp3(g("spring_lin_top"), g("spring_lin_bottom"), t),
            _ap_lerp3(g("spring_ang_top"), g("spring_ang_bottom"), t))
    f = _ap_cols_factor(s, cols, kind)
    if f <= 1.0:
        return vals
    alo, ahi, llo, lhi, spl, spa = vals
    lim = math.pi
    ca = lambda v: tuple(max(-lim, min(lim, x * f)) for x in v)
    cl = lambda v: tuple(x * f for x in v)
    cs = lambda v: tuple(x / f for x in v)
    return (ca(alo), ca(ahi), cl(llo), cl(lhi), cs(spl), cs(spa))


# 重力側を止めるときの符号。モデル G の耳としっぽで +1 と -1 の両方を書き出し、ビューアで見比べて決めた
# （-1 だと耳が立ったまま・しっぽが輪の形のまま。+1 だと止めないときと同じく垂れる）。
_AP_HOLD_SIGN = -1.0
_AP_HOLD_MIN_TILT = math.radians(10.0)   # 鉛直からこれ以上傾いている軸だけ止める


def _ap_joint_world(o):
    """ジョイントのワールド行列。作った直後は matrix_world がまだ更新されていないので、
    親の行列と自分の位置・回転から組み立てる。"""
    try:
        if o.parent is not None:
            return o.parent.matrix_world @ o.matrix_parent_inverse @ o.matrix_basis
    except Exception:
        pass
    return o.matrix_basis.copy()


def _ap_hold_gravity_limits(o, s, t=1.0):
    """縦ジョイントの回転制限のうち、重力で垂れる向きだけを止める（もう片方はそのまま）。

    強いバネで形を保とうとすると、軽い剛体では計算が不安定になって逆に崩れる。
    そこで、子の剛体が重力で回ろうとする向きを調べ、その向きの回転制限だけを 0（＋遊び）にする。
    反対向きと、重力の掛からない軸（左右の振れ・ねじり）は元の制限のままなので揺れは残る。
    真下に垂れているもの・真上に立っているものは、重力で回す力が弱いので何もしない。
    変えたら True。"""
    rbc = o.rigid_body_constraint
    child = _ap_joint_child(o)
    if rbc is None or child is None:
        return False
    mw = _ap_joint_world(o)
    R = mw.to_3x3().normalized()
    r = child.matrix_world.translation - mw.translation
    L = r.length
    if L < 1e-5:
        return False
    # 重力が子を回そうとする向き（ジョイントのローカル軸まわり）。大きさは鉛直からの傾きの sin。
    tq = (R.transposed() @ r.cross(Vector((0.0, 0.0, -1.0)))) / L
    thr = math.sin(_AP_HOLD_MIN_TILT)
    # 遊びは根元で 0、先端へ向かって ap_hold_slack まで増やす。
    # 根元のジョイントは先の房ぜんぶの重さを受けるので、遊びがあるとその分だけ必ず垂れる。
    # 先端は受ける重さが小さくバネで支えられるので、遊びを持たせても垂れず、下向きにも揺れられる。
    slack = max(0.0, float(getattr(s, "ap_hold_slack", 0.0))) * max(0.0, min(1.0, float(t)))
    changed = False
    for i, ax in enumerate("xy"):        # z はボーン軸（ねじり）なので対象外
        if abs(tq[i]) < thr:
            continue
        lo_n, hi_n = "limit_ang_%s_lower" % ax, "limit_ang_%s_upper" % ax
        if tq[i] * _AP_HOLD_SIGN > 0:
            setattr(rbc, hi_n, min(getattr(rbc, hi_n), slack))
        else:
            setattr(rbc, lo_n, max(getattr(rbc, lo_n), -slack))
        changed = True
    return changed


def _ap_root_open_limits(o, s):
    """最上段の縦ジョイントを、外へは大きく・内へは回らない片側の制限にする（前後の回転だけ）。

    物理の講座: スカートや裾の上段は、外には回ってほしいが内には回ってほしくない。± で入れるとはみ出す。
    開く向きに 10°20°しか無いと、足に押されたとき回れずに体側へ貫通する。大きく動ければ貫通しにくい。
    外向きはジョイントのローカル Y（列の外向きを基準に作ってある）。どちらの符号が外かは、
    重力側を止める処理（_ap_hold_gravity_limits）と同じ求め方で決める。変えたら True。"""
    rbc = o.rigid_body_constraint
    child = _ap_joint_child(o)
    if rbc is None or child is None:
        return False
    mw = _ap_joint_world(o)
    R = mw.to_3x3().normalized()
    r = child.matrix_world.translation - mw.translation
    L = r.length
    if L < 1e-5:
        # 柔軟剤式の最上段は、JOINT が子の剛体の中心にある。ボーンの向き（ジョイントのローカル Z）で代える
        r = Vector(R.col[2])
        L = r.length
        if L < 1e-5:
            return False
    outward = Vector(R.col[1])
    tq = (R.transposed() @ r.cross(outward)) / L
    if abs(tq[0]) < 0.3:
        return False        # 子が外向きの方向にぶら下がっている（布として普通でない）ので触らない
    out_a = max(0.0, float(s.ap_root_open_out))
    in_a = max(0.0, float(s.ap_root_open_in))
    if tq[0] * _AP_HOLD_SIGN > 0:
        rbc.limit_ang_x_lower, rbc.limit_ang_x_upper = -in_a, out_a
    else:
        rbc.limit_ang_x_lower, rbc.limit_ang_x_upper = -out_a, in_a
    return True


# ---------------------------------------------------------------------
# 逆ジョイント
#   同じ2つの剛体を、AとBを入れ替えてもう1本つなぐジョイント。位置と向きは元のジョイントと同じ。
#   MMD の物理は拘束を順番に解くので、片方向だけだと引っぱられた側がずれやすい。
#   逆向きを重ねると両側から同じ強さで引き合い、長い房や布が伸びにくくなる。
#   A・Bを入れ替えると「Aから見たBの回転・移動」の符号が反転するので、制限値は
#   下限と上限を入れ替えて符号を反転して持つ（上下非対称な制限でも同じ範囲になる）。
# ---------------------------------------------------------------------
def _ap_is_reverse(o):
    try:
        return bool(o.get(_AP_REV_KEY))
    except Exception:
        return False


def _ap_joint_child(o):
    """ジョイントの「子」側の剛体。ふつうは剛体B、逆ジョイントは剛体A。"""
    rbc = o.rigid_body_constraint
    if rbc is None:
        return None
    return rbc.object1 if _ap_is_reverse(o) else rbc.object2


def _ap_mirror_joint_limits(rbc):
    """回転・移動の制限を、AとBを入れ替えた向きの値に直す（もう一度呼ぶと元に戻る）。"""
    for kind in ("ang", "lin"):
        for ax in "xyz":
            lo_n = "limit_%s_%s_lower" % (kind, ax)
            hi_n = "limit_%s_%s_upper" % (kind, ax)
            lo, hi = getattr(rbc, lo_n), getattr(rbc, hi_n)
            setattr(rbc, lo_n, -hi)
            setattr(rbc, hi_n, -lo)


def _ap_reverse_partner(j, joints):
    """j の逆ジョイント（同じ2つの剛体をA・B入れ替えて繋いだもの）が joints の中にあれば返す。"""
    rbc = j.rigid_body_constraint
    if rbc is None:
        return None
    for o in joints:
        if o is j or not _ap_is_reverse(o):
            continue
        rc = o.rigid_body_constraint
        if (rc is not None and rc.object1 == rbc.object2 and rc.object2 == rbc.object1
                and (o.location - j.location).length < 1e-3):
            return o
    return None


def _ap_make_reverse_joint(context, j):
    """ジョイント j の逆ジョイントを作って返す。作れなければ None。"""
    rbc = j.rigid_body_constraint
    if (rbc is None or rbc.object1 is None or rbc.object2 is None or _ap_is_reverse(j)
            or _ap_is_balancer(j) or _ap_is_support(j)):
        return None
    obj = _ap_clone_from_template(context, j, "JOINT")
    # 複製では目印を外すので、元のジョイントのものを写す
    for k in (_AP_GROUP_KEY, _AP_LEVEL_KEY, _AP_CHAIN_KEY, _AP_SIDE_KEY, _AP_JKIND_KEY, _AP_COLS_KEY,
              _AP_UNIT_KEY):
        try:
            if k in j:
                obj[k] = j[k]
        except Exception:
            pass
    obj[_AP_REV_KEY] = 1
    rc = obj.rigid_body_constraint
    rc.object1, rc.object2 = rbc.object2, rbc.object1
    _ap_mirror_joint_limits(rc)
    name = "逆" + (j.mmd_joint.name_j or j.name)
    obj.name = _ap_unique_obj_name(name)
    obj.mmd_joint.name_j = name
    return obj


# ---------------------------------------------------------------------
# 重力バランサー（やじろべえ式のおもり剛体）
#   RGBA さん考案の「重力バランサー剛体」、千成さんの PMXE プラグインと同じ考え方。
#   物理剛体ごとに、支点（親とつなぐ縦ジョイント）を挟んで反対側へおもりの剛体を付け、
#   支点から先の重心が支点の真上に来るようにする。重力で回す力が釣り合うので、
#   バネや回転制限で支えなくても形が垂れない。動いたときは慣性でゆっくり揺れる。
#
#   ・おもりは「物理演算」の剛体。関連ボーンなし、非衝突グループは全部オン（どれとも当たらない）。
#     全部 0 で固定したジョイントで、持ち主の剛体につなぐ
#   ・連なった剛体は先端から順に決める。先にぶら下がる分（剛体＋おもり）は、釣り合っていれば
#     その支点に全部の重さが掛かるのと同じなので、親のおもりはその分も打ち消す
#   ・おもりの位置は「支点 − 腕の長さ × (重さのかかる向き)」。腕の長さは、支点から剛体の中心までの
#     距離の何倍か（ap_bal_arm）。長いほどおもりは軽くて済む
#   ・おもりが持ち主よりずっと重いと、ビューアの計算が収束せず震える（モデル G で確認。1倍の腕では
#     おもりが剛体の 300 倍を超え、形が崩れた）。そこで「おもり ÷ 剛体」の質量比に上限（ap_bal_cap）を
#     設け、超える分は持ち主の剛体のほうを重くする
# ---------------------------------------------------------------------
def _ap_balancers_of(root, unit=None):
    """(おもり剛体のリスト, おもりを固定するジョイントのリスト)。unit を渡せばそのグループのものだけ。"""
    rig, jts = [], []
    if root is None:
        return rig, jts
    for o in _iter_descendants(root):
        if not o.get(_AP_BAL_KEY):
            continue                # 胸の補助は、おもりではない（_ap_breast_build が作り直す）
        if unit is not None and _ap_unit_of(o) != unit:
            continue
        mt = _mmd_type(o)
        if mt == "RIGID_BODY":
            rig.append(o)
        elif mt == "JOINT":
            jts.append(o)
    return rig, jts


def _ap_balancers_remove(root, unit=None):
    """おもりと、それを固定するジョイントを消す。消した数を返す。"""
    rig, jts = _ap_balancers_of(root, unit)
    n = 0
    for o in jts + rig:              # 先にジョイント
        try:
            bpy.data.objects.remove(o, do_unlink=True)
            n += 1
        except Exception:
            pass
    return n


def _ap_balancers_prune(root):
    """持ち主を失ったおもり（固定するジョイントが無い、またはジョイントの片側が空）を消す。消した数を返す。"""
    rig, jts = _ap_balancers_of(root)
    held, dead = set(), []
    for j in jts:
        rbc = getattr(j, "rigid_body_constraint", None)
        a = rbc.object1 if rbc is not None else None
        b = rbc.object2 if rbc is not None else None
        if (a is not None and b is not None and _mmd_type(a) == "RIGID_BODY" and _is_scene_alive(a)
                and _ap_is_balancer(b) and not _ap_is_balancer(a)):
            held.add(b)
        else:
            dead.append(j)
    dead += [o for o in rig if o not in held]
    n = 0
    for o in dead:
        try:
            bpy.data.objects.remove(o, do_unlink=True)
            n += 1
        except Exception:
            pass
    return n


def _ap_balancer_plan(rigids, joints, arm_ratio=4.0, balance=1.0, cap=1.0):
    """おもりの位置と質量を決める。
    戻り値 ({持ち主: (おもりの位置, おもりの質量)}, {持ち主: 重くしたあとの質量})。

    rigids は対象の剛体、joints はそれらをつなぐ縦ジョイント（逆ジョイントは除いたもの）。
    balance は釣り合わせる割合（1 で完全に釣り合う。下げると、その分だけ重力が残って垂れる）。"""
    pivot, kids = {}, {}
    for j in joints:
        rbc = getattr(j, "rigid_body_constraint", None)
        if rbc is None:
            continue
        a, b = rbc.object1, rbc.object2
        if a is None or b is None or b in pivot:
            continue
        pivot[b] = _ap_joint_world(j).translation.copy()
        kids.setdefault(a, []).append(b)
    rset = set(rigids)
    k = max(0.5, float(arm_ratio))
    bal = max(0.0, min(1.0, float(balance)))
    cap = max(0.0, float(cap))
    total, plan, masses = {}, {}, {}

    def movable(o):
        return (o in rset and o in pivot and o.rigid_body is not None
                and o.mmd_rigid.type != "0")

    def solve(o):
        if o in total:
            return
        total[o] = 0.0                      # 輪になったつなぎ方で止まらなくならないように
        p = pivot[o]
        arm = o.matrix_world.translation - p
        m = max(1e-4, float(o.rigid_body.mass))
        sub = Vector((0.0, 0.0, 0.0))        # 先にぶら下がる分が、この支点を回そうとする量
        mc = 0.0
        for ch in kids.get(o, ()):
            if ch is not o and movable(ch):
                solve(ch)
                sub += (pivot[ch] - p) * total[ch]
                mc += total[ch]
        d = arm.length
        if d < 1e-5:
            total[o] = m + mc
            return
        L = k * d
        S = arm * m + sub
        mb = bal * S.length / L
        if cap > 0.0 and mb > cap * m and k * cap > bal * 1.05:
            # おもりが重すぎる: 持ち主の剛体を重くして、質量比を上限に収める
            for _ in range(40):
                m = max(m, mb / cap)
                S = arm * m + sub
                mb = bal * S.length / L
                if mb <= cap * m * 1.0005:
                    break
            masses[o] = m
        if S.length < 1e-9 or mb < 1e-6:
            total[o] = m + mc
            return
        plan[o] = (p - S.normalized() * L, mb)
        total[o] = m + mb + mc

    for o in rigids:
        if movable(o):
            solve(o)
    return plan, masses


def _ap_bal_params(root, unit, s, use_cfg=False):
    """(腕の長さ, 釣り合いの割合, 質量比の上限)。use_cfg=True なら、そのグループを作ったときの
    設定を優先する（貫通の調整など、パネルの値とは関係なく作り直すとき）。"""
    vals = {}
    if use_cfg:
        try:
            cfg = _ap_unit_cfg_parse(_ap_units(root).get(unit, {}).get("cfg", ""))
            vals = (cfg or {}).get("values", {}) or {}
        except Exception:
            vals = {}

    def get(name, default):
        v = vals.get(name)
        if isinstance(v, (int, float)):
            return float(v)
        return float(getattr(s, name, default))

    return get("ap_bal_arm", 4.0), get("ap_bal_ratio", 1.0), get("ap_bal_cap", 1.0)


def _ap_balancers_build(context, root, unit, s, force=None, use_cfg=False):
    """グループ unit の重力バランサーを作り直す。設定（ap_bal_on）がオフなら、あるものを消すだけ。
    force を渡すと、設定の代わりにそれでオン・オフを決める。
    戻り値 {"made": 作ったおもりの数, "removed": 消した数, "raised": 重くした剛体の数,
            "max_mass": いちばん重いおもり, "rigids": [おもり], "joints": [固定するジョイント]}。

    おもりは持ち主の質量・位置・減衰から決まるので、それらを変えたあと（グラデーション適用、
    貫通の調整）にも呼ぶ。毎回、そのグループのおもりを全部消して作り直す。"""
    stats = {"made": 0, "removed": 0, "raised": 0, "max_mass": 0.0, "rigids": [], "joints": []}
    if root is None or not unit:
        return stats
    stats["removed"] = _ap_balancers_remove(root, unit)
    on = bool(getattr(s, "ap_bal_on", False)) if force is None else bool(force)
    if not on:
        return stats
    try:
        context.view_layer.update()
    except Exception:
        pass
    rigids = [o for o in _ap_unit_objs(root, unit, "RIGID_BODY") if not _ap_is_balancer(o)]
    joints = [j for j in _ap_unit_objs(root, unit, "JOINT")
              if _ap_joint_kind(j) == "V" and not _ap_is_reverse(j)]
    arm_ratio, balance, cap = _ap_bal_params(root, unit, s, use_cfg)
    plan, masses = _ap_balancer_plan(rigids, joints, arm_ratio, balance, cap)
    if not plan:
        return stats
    for o, m in masses.items():
        try:
            if abs(float(o.rigid_body.mass) - m) > 1e-6:
                o.rigid_body.mass = m
                stats["raised"] += 1
        except Exception:
            pass
    ident = Matrix.Identity(3)
    pairs = []
    for o, (q, mb) in plan.items():
        mr = o.mmd_rigid
        key = _ap_tag_of(o)
        b = _ap_create_rigid(
            context, root, "釣" + (mr.name_j or o.name), "SPHERE", q, ident,
            (max(0.03, 0.5 * float(mr.size[0])), 0.0, 0.0),
            rb_type="1", bone="", group=int(mr.collision_group_number) + 1, mask=[True] * 16,
            mass=mb, friction=0.0, restitution=0.0,
            lin_damp=o.rigid_body.linear_damping, ang_damp=o.rigid_body.angular_damping)
        if b is None:
            continue
        _ap_tag(b, key, level=o.get(_AP_LEVEL_KEY), chain=o.get(_AP_CHAIN_KEY))
        b[_AP_BAL_KEY] = mr.bone or "-"
        b[_AP_UNIT_KEY] = unit
        _ap_link_phys_collection(b, _ap_phys_collection(root, key))
        pairs.append((o, b, q))
        stats["rigids"].append(b)
        stats["max_mass"] = max(stats["max_mass"], mb)
    for o, b, q in pairs:
        mr = o.mmd_rigid
        key = _ap_tag_of(o)
        j = _ap_create_joint(context, root, "釣" + (mr.name_j or o.name), o, b, q, ident)
        if j is None:
            continue
        _ap_tag(j, key, level=o.get(_AP_LEVEL_KEY), chain=o.get(_AP_CHAIN_KEY))
        j[_AP_JKIND_KEY] = "B"
        j[_AP_BAL_KEY] = mr.bone or "-"
        j[_AP_UNIT_KEY] = unit
        _ap_link_phys_collection(j, _ap_phys_collection(root, key))
        stats["joints"].append(j)
    stats["made"] = len(stats["rigids"])
    return stats


# ---------------------------------------------------------------------
# 胸の補助（設定 ap_breast_soft。組み込みの「胸」プリセットでオン）
#   手本はユーザーの手付けのモデル E（ユーザー指示 2026-11-27「胸物理はモデル E が参考になる」）。
#     体（ボーン追従）— 補助（物理・質量 0.2・減衰 0.95）— 胸（物理・質量 0.2・減衰 0.9）
#     ジョイントは回転も移動も 0、バネなし。同じ 2 つを A・B を入れ替えてもう 1 本つなぐ。
#   ジョイントを全部止めても、MMD の物理は拘束を少しずつしか解かないので、軽い剛体はわずかに遅れて動く。
#   その遅れが胸の揺れになる。回転を開けてバネで戻す作りは、立っているだけで垂れた
#   （モデル B、物理だけの測定: 垂れ 0.28。モデル E は 0.13）。
#   補助を挟まずに体へ直接ロックすると、相手が動かない剛体なので硬すぎて、ほとんど揺れない（遅れ 0.06）。
#   補助はボーンなし・どれとも当たらない。位置は、胸のボーンの根元から、胸の剛体の中心へ 2 割進んだ所。
# ---------------------------------------------------------------------
_AP_BREAST_MAIN = (0.2, 0.9)        # 胸の剛体: 質量, 減衰（移動・回転とも）
_AP_BREAST_HELP = (0.2, 0.95)       # 補助の剛体: 質量, 減衰
_AP_BREAST_HELP_SIZE = 0.4          # 補助の半径（胸の剛体の半径に対する割合）
_AP_BREAST_GUARD_SIZE = 1.8         # 当たり用の球の半径（胸の剛体の半径に対する割合。モデル E は 0.88 ÷ 0.5）
_AP_BREAST_HELP_POS = 0.2           # 補助の位置（ボーンの根元 0 〜 胸の剛体の中心 1）。根元に寄せるほど、胸がよく揺れる


def _ap_breast_helpers_of(root, unit=None):
    """(補助の剛体のリスト, 胸を固定するジョイントのリスト)。unit を渡せばそのグループのものだけ。"""
    rig, jts = [], []
    if root is None:
        return rig, jts
    for o in _iter_descendants(root):
        if not o.get(_AP_BH_KEY):
            continue
        if unit is not None and _ap_unit_of(o) != unit:
            continue
        mt = _mmd_type(o)
        if mt == "RIGID_BODY":
            rig.append(o)
        elif mt == "JOINT":
            jts.append(o)
    return rig, jts


def _ap_sphere_dirs(n=160):
    """球の面に、ほぼ均等に並べた n 個の向き（フィボナッチ格子）。"""
    out = []
    ga = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n):
        y = 1.0 - 2.0 * (i + 0.5) / n
        rr = math.sqrt(max(0.0, 1.0 - y * y))
        out.append(Vector((math.cos(ga * i) * rr, y, math.sin(ga * i) * rr)))
    return out


def _ap_breast_guard_fit(context, root, margin=0.01):
    """胸の当たり用の球（胸G）の半径を、胸の剛体の _AP_BREAST_GUARD_SIZE 倍を上限に、
    置いた位置で当たる相手の物理剛体（ほかのグループ）と重ならない大きさまで縮める。下限は胸の剛体の半径。
    モデル B: 胸G（半径 0.91）がジャケットの前の合わせ目の列に重なり、立っているだけで端の列が震えた
    （物理だけの測定で震え 0.119、重ならない大きさにすると 0.049。ユーザーが重なり判定で見つけた。2026-11-27）。
    布をあとから作っても合うように、貫通を直すときにも呼ぶ。直した球の数を返す。"""
    if root is None:
        return 0
    from .utils import _collides, _gjk_intersect, _world_verts, _world_aabb, _aabb_overlap
    rig = [o for o in _iter_descendants(root) if _mmd_type(o) == "RIGID_BODY" and o.data is not None]
    guards = [o for o in rig if o.get(_AP_BH_KEY) and o.mmd_rigid.type == "0"]
    if not guards:
        return 0
    try:
        context.view_layer.update()
    except Exception:
        pass
    others = [o for o in rig if o.mmd_rigid.type != "0" and not o.get(_AP_BH_KEY)]
    dirs = _ap_sphere_dirs()
    n = 0
    for g in guards:
        unit = _ap_unit_of(g)
        main = next((o for o in rig if o.mmd_rigid.type != "0" and o.mmd_rigid.bone == g.mmd_rigid.bone
                     and _ap_unit_of(o) == unit and not o.get(_AP_BH_KEY)), None)
        if main is None:
            continue
        lo = float(main.mmd_rigid.size[0])
        r = max(lo, _AP_BREAST_GUARD_SIZE * lo)
        c = g.matrix_world.translation.copy()
        for o in others:
            if _ap_unit_of(o) == unit or not _collides(g, o):
                continue
            box = ((c.x - r, c.y - r, c.z - r), (c.x + r, c.y + r, c.z + r))
            if not _aabb_overlap(box, _world_aabb(o)):
                continue
            vo = _world_verts(o)
            if not _gjk_intersect([c + d * r for d in dirs], vo):
                continue
            a, b = 0.0, r          # 重ならない最大の半径を二分探索
            for _ in range(14):
                mid = (a + b) * 0.5
                if _gjk_intersect([c + d * mid for d in dirs], vo):
                    b = mid
                else:
                    a = mid
            r = max(lo, a - margin)
            if r <= lo:
                break
        if abs(float(g.mmd_rigid.size[0]) - r) > 1e-5:
            g.mmd_rigid.size = (r, 0.0, 0.0)
            n += 1
    return n


def _ap_breast_build(context, root, unit, s, force=None):
    """グループ unit の胸を、補助を挟んだ作りにする。もうあれば作り直す。設定がオフなら何もしない。
    戻り値 {"made": 補助の数, "rigids": [補助], "joints": [作ったジョイント]}。"""
    stats = {"made": 0, "rigids": [], "joints": []}
    if root is None or not unit:
        return stats
    on = bool(getattr(s, "ap_breast_soft", False)) if force is None else bool(force)
    if not on:
        return stats
    old_r, old_j = _ap_breast_helpers_of(root, unit)
    for o in old_j + old_r:
        try:
            bpy.data.objects.remove(o, do_unlink=True)
        except Exception:
            pass
    try:
        context.view_layer.update()
    except Exception:
        pass
    mains = [o for o in _ap_unit_objs(root, unit, "RIGID_BODY") if not _ap_is_balancer(o) and o.mmd_rigid.bone]
    mset = set(mains)
    # 体へつなぐ縦ジョイント（作った直後にだけある）から、つなぎ先を覚える。そのジョイントは消して、補助ごしにつなぎ直す
    anchor = {}
    for j in _ap_unit_objs(root, unit, "JOINT"):
        rbc = j.rigid_body_constraint
        if rbc is None:
            continue
        a, b = rbc.object1, rbc.object2
        if _ap_is_reverse(j):
            a, b = b, a
        if b in mset and a is not None and a not in mset:
            anchor[b] = a
            try:
                bpy.data.objects.remove(j, do_unlink=True)
            except Exception:
                pass
    by_name = {o.name: o for o in _iter_descendants(root) if _mmd_type(o) == "RIGID_BODY"}
    arm = _model_armature(root)
    ident = Matrix.Identity(3)
    for m in mains:
        a = anchor.get(m) or by_name.get(str(m.get(_AP_BM_KEY) or ""))
        if a is None:
            continue
        mr = m.mmd_rigid
        key = _ap_tag_of(m)
        pc = m.matrix_world.translation.copy()
        ph = pc.copy()
        try:
            pb = arm.pose.bones.get(mr.bone)
            if pb is not None:
                ph = arm.matrix_world @ pb.head
        except Exception:
            pass
        q = ph + (pc - ph) * _AP_BREAST_HELP_POS
        rad = max(0.03, _AP_BREAST_HELP_SIZE * float(mr.size[0]))
        h = _ap_create_rigid(
            context, root, (mr.name_j or m.name) + "補助", "SPHERE", q, ident, (rad, 0.0, 0.0),
            rb_type="1", bone="", group=int(mr.collision_group_number) + 1, mask=[True] * 16,
            mass=_AP_BREAST_HELP[0], friction=0.0, restitution=0.0,
            lin_damp=_AP_BREAST_HELP[1], ang_damp=_AP_BREAST_HELP[1])
        if h is None:
            continue
        _ap_tag(h, key, level=m.get(_AP_LEVEL_KEY), chain=m.get(_AP_CHAIN_KEY))
        h[_AP_BH_KEY] = mr.bone or "-"
        h[_AP_UNIT_KEY] = unit
        _ap_link_phys_collection(h, _ap_phys_collection(root, key))
        m[_AP_BM_KEY] = a.name
        try:
            m.rigid_body.mass = _AP_BREAST_MAIN[0]
            m.rigid_body.linear_damping = m.rigid_body.angular_damping = _AP_BREAST_MAIN[1]
        except Exception:
            pass
        stats["rigids"].append(h)
        nm = mr.name_j or m.name
        # 当たり用の球（モデル E の「胸G」）。胸のボーンに付くボーン追従の球で、胸の剛体より大きい。
        # 胸の剛体は揺れのための小さな球なので、それだけだと、ネクタイや髪が胸のメッシュの中へ入る
        # （モデル B: おまかせで作ると胸もとのリボンが服の中に潜った。もとのモデルは半径 1.0 の球で受けていた）。
        # グループは胸と同じ。胸の剛体・補助とは当てない（同じグループなので、非衝突に自分の番号を入れる）
        gi = int(mr.collision_group_number)
        gmask = [False] * 16
        gmask[gi] = True
        g = _ap_create_rigid(
            context, root, nm + "G", "SPHERE", pc, ident, (_AP_BREAST_GUARD_SIZE * float(mr.size[0]), 0.0, 0.0),
            rb_type="0", bone=mr.bone, group=gi + 1, mask=gmask,
            mass=1.0, friction=0.0, restitution=0.0, lin_damp=0.5, ang_damp=0.5)
        if g is not None:
            _ap_tag(g, key, level=m.get(_AP_LEVEL_KEY), chain=m.get(_AP_CHAIN_KEY))
            g[_AP_BH_KEY] = mr.bone or "-"
            g[_AP_UNIT_KEY] = unit
            _ap_link_phys_collection(g, _ap_phys_collection(root, key))
            try:
                m.mmd_rigid.collision_group_mask[gi] = True
            except Exception:
                pass
            stats["rigids"].append(g)
        for name, ra, rb_, pos in ((nm + "親", a, h, ph), ("_" + nm + "親", h, a, ph),
                                   (nm, h, m, pc), ("_" + nm, m, h, pc)):
            j = _ap_create_joint(context, root, name, ra, rb_, pos, ident)
            if j is None:
                continue
            _ap_tag(j, key, level=m.get(_AP_LEVEL_KEY), chain=m.get(_AP_CHAIN_KEY))
            j[_AP_JKIND_KEY] = "B"
            j[_AP_BH_KEY] = mr.bone or "-"
            j[_AP_UNIT_KEY] = unit
            _ap_link_phys_collection(j, _ap_phys_collection(root, key))
            stats["joints"].append(j)
    stats["made"] = len(stats["rigids"])
    _ap_breast_guard_fit(context, root)
    return stats


# ---------------------------------------------------------------------
# 長い房を支える（設定「長い房を支える」。プリセット「垂れない髪」は 4.180.0 で削除）
#   モデル G の髪としっぽだけを MMD 互換のビューアで表示し、静止時の形を物理なしの形と重ねて比べて決めた。
#   手付けのモデルもモデル G の自動生成も静止時に下がっていて、次の3つをそろえると、うねった髪でもほぼ重なった。
#
#   ・質量を根元→先端で減らす（1.0→0.1）。重さが回す力が減り、軽いものを重いものが支える並びは計算も安定する。
#     質量をそろえたままだと、回転制限を締めても、体との当たりをなくしても下がったままだった
#   ・バネは「先にぶら下がる重さが回す力÷許せる角度」で決め、先にぶら下がる分の慣性から決まる上限で抑える。
#     上限は発散する限界の 5%（強すぎると止まっていてもぷるぷるする）
#   ・重力で回る向きだけを止め、反対の向きは広く開ける（止める向きの余裕は 0.3°）。
#     動いたときは持ち上がる向きへ揺れ、バネで戻る。両方向へ開くと、静止中のぷるぷるが大きくなった
#
#   ほかに、比べて良かったもの:
#   ・ジョイントの枠は鉛直にそろえる（ボーンの向きのままより静かで、うねった髪でも垂れは変わらなかった）。
#     Y 軸を筋の水平の向きへ合わせるので、X 回転が筋の面内の振れ、Y 回転が横の振れ、Z 回転がねじれになる
#   ・長い房は、体の静的剛体から幹の中ほどへ補助ジョイントを張る（無いと大きく下がる）。枠は縦向きで、
#     上へは広く動けるが、下と横へはわずかしか動けない。横が広いと、長い房が下がる代わりに横へ逃げて、
#     外へ広がる（モデル F のツインテール。±5 で形の差 106%、±0.1 で 65%）
#   ・房の根元は体の剛体と当てない
#   ・剛体はメッシュに合わせた大きさのままにする（細くすると、ぷるぷるが大きくなった）
#
#   チェーンが長い房（ap_sup_chain 段以上）は別の作りにする。MMD はチェーンが長いほどジョイントの制御が
#   効かなくなり、質量で調整することになるため。セットアップ済みのモデル F（ツインテール 約30段）を写した:
#   ・ジョイントの制限は回転・移動とも 0、回転バネは (5, 5, 0)
#   ・分かれる前の束は質量 50→20、移動減衰 0.1→0.14。その先は質量 1→0.2、移動減衰 0.15→1
#   ・回転減衰は 1（セットアップ済みは 2.0。Bullet は 1 までに丸める）
#   ・剛体はボーンの長さによらず同じ大きさ。先頭の剛体はボーン追従
#   さらに補助ジョイントを足すと、静止時の形が物理なしにほぼ重なった（セットアップ済みは足首の近くまで下がる）。
# ---------------------------------------------------------------------
_AP_SUP_TRUNK_DAMP = (0.99, 0.99)       # 幹の減衰（移動, 回転）
_AP_SUP_BRANCH_DAMP = (0.9, 0.99)       # 枝の減衰（移動, 回転）
_AP_SUP_K_RATIO = 0.05                  # バネの上限。発散する限界に対する割合
_AP_SUP_ROOT_KEY = "mmd_pbe_sup_root"   # 房の根元の剛体の目印（体と当てない）
_AP_SUP_G = 98.0                        # MMD の重力
_AP_SUP_REF_H = 20.0                    # 移動量の基準にするモデルの高さ（MMD の標準的な身長）
_AP_SUP_CH_BUNDLE = (50.0, 20.0, 0.1, 0.14, 0.576, 1.382)   # 長いチェーンの束: 質量 根元, 先, 移動減衰 根元, 先, 半径, 高さ
# 移動減衰は元のモデル（モデル F）の髪と同じく根元→先で増やす。先の 1.0 は書き込むときに DAMP_MAX へ抑える
_AP_SUP_CH_HAIR = (1.0, 0.2, 0.15, 1.0, 0.776, 1.382)       # 長いチェーンの束より先: 同じ並び


def _ap_supports_of(root, unit=None):
    """補助ジョイントのリスト。unit を渡せばそのグループのものだけ。"""
    out = []
    if root is None:
        return out
    for o in _iter_descendants(root):
        if _mmd_type(o) == "JOINT" and _ap_is_support(o) and (unit is None or _ap_unit_of(o) == unit):
            out.append(o)
    return out


def _ap_supports_remove(root, unit=None):
    n = 0
    for o in _ap_supports_of(root, unit):
        try:
            bpy.data.objects.remove(o, do_unlink=True)
            n += 1
        except Exception:
            pass
    return n


def _ap_model_height(arm):
    """ボーンの高さの範囲。測れなければ標準の身長。"""
    try:
        zs = [(arm.matrix_world @ b.head_local).z for b in arm.data.bones]
        h = max(zs) - min(zs)
        return h if h > 1e-3 else _AP_SUP_REF_H
    except Exception:
        return _AP_SUP_REF_H


def _ap_sup_params(root, unit, s, use_cfg=False):
    """補助の設定の辞書。use_cfg=True なら、そのグループを作ったときの設定を優先する。"""
    vals = {}
    if use_cfg:
        try:
            cfg = _ap_unit_cfg_parse(_ap_units(root).get(unit, {}).get("cfg", ""))
            vals = (cfg or {}).get("values", {}) or {}
        except Exception:
            vals = {}

    def get(name, default):
        v = vals.get(name)
        if isinstance(v, (int, float)):
            return float(v)
        return float(getattr(s, name, default))

    return {"mass_top": get("ap_mass_top", 1.0), "mass_bottom": get("ap_mass_bottom", 0.1),
            "angle": get("ap_sup_angle", math.radians(1.0)), "stop": get("ap_sup_stop", math.radians(0.3)),
            "free": get("ap_sup_free", math.radians(30.0)), "mid": get("ap_sup_mid", 0.6),
            "long": get("ap_sup_long", 0.2), "drop": get("ap_sup_drop", 0.2), "range": get("ap_sup_range", 5.0),
            "side": get("ap_sup_side", 0.1), "chain": get("ap_sup_chain", 16.0),
            "k": get("ap_sup_spring", 900.0)}


def _ap_sup_strands(rigids, joints, long_len):
    """長い房を幹と枝へ分ける。枝でも long_len 以上あれば、それ自身を別の幹として扱う。
    戻り値は [{"length": 幹の長さ, "trunk": [(剛体, 親とつなぐジョイント)],
              "branches": [(剛体, ジョイント, 幹から直接出ているか)]}]。"""
    rset = set(rigids)
    parent, kids = {}, {}
    for j in joints:
        rbc = getattr(j, "rigid_body_constraint", None)
        if rbc is None:
            continue
        a, b = rbc.object1, rbc.object2
        if a is None or b is None or b not in rset or b in parent:
            continue
        parent[b] = (a, j)
        kids.setdefault(a, []).append(b)
    pivot = {b: _ap_joint_world(j).translation.copy() for b, (_a, j) in parent.items()}
    memo = {}

    def span(o, seen=()):
        """o の支点から、いちばん遠い先端までの長さ。"""
        if o in memo:
            return memo[o]
        best = 2.0 * (o.matrix_world.translation - pivot[o]).length
        for ch in kids.get(o, ()):
            if ch is not o and ch not in seen and ch in pivot:
                best = max(best, (pivot[ch] - pivot[o]).length + span(ch, seen + (o,)))
        memo[o] = best
        return best

    out = []
    # 根元（親が別のグループの剛体）から順に見る。親のジョイントが無い剛体は対象外
    starts = [o for o in rigids if o in parent and parent[o][0] not in rset]
    done = set()
    while starts:
        o = starts.pop()
        if o in done:
            continue
        trunk, cur = [], o
        while cur is not None and cur not in done:
            done.add(cur)
            trunk.append((cur, parent[cur][1]))
            nexts = [c for c in kids.get(cur, ()) if c in pivot and c not in done]
            cur = max(nexts, key=lambda c: (pivot[c] - pivot[trunk[-1][0]]).length + span(c)) if nexts else None
        tset = {t[0] for t in trunk}
        branches, stack = [], list(tset)
        while stack:
            cur = stack.pop()
            for c in kids.get(cur, ()):
                if c in done or c not in pivot:
                    continue
                if span(c) >= long_len:
                    starts.append(c)    # 長い枝は別の幹にする
                    continue
                done.add(c)
                branches.append((c, parent[c][1], cur in tset))
                stack.append(c)
        out.append({"length": span(o), "trunk": trunk, "branches": branches})
    return out


def _ap_sup_upright(j):
    """ジョイントの枠を鉛直にする。ローカル Y を、子の剛体の水平の向きへ合わせる。"""
    ch = _ap_joint_child(j)
    if ch is None:
        return
    p = _ap_joint_world(j).translation.copy()
    v = ch.matrix_world.translation - p
    yaw = math.atan2(-v.x, v.y) if (v.x * v.x + v.y * v.y) > 1e-8 else 0.0
    j.matrix_world = Matrix.Translation(p) @ Matrix.Rotation(yaw, 4, "Z")


def _ap_sup_root_masks(root):
    """房の根元の剛体を、つないでいる相手（体の剛体）と当てない。"""
    n = 0
    for j in _iter_descendants(root):
        if _mmd_type(j) != "JOINT" or _ap_joint_kind(j) != "V" or _ap_is_reverse(j):
            continue
        rbc = j.rigid_body_constraint
        if rbc is None or rbc.object1 is None or rbc.object2 is None or not rbc.object2.get(_AP_SUP_ROOT_KEY):
            continue
        g = int(rbc.object1.mmd_rigid.collision_group_number)
        mask = list(rbc.object2.mmd_rigid.collision_group_mask)
        if 0 <= g < len(mask) and not mask[g]:
            mask[g] = True
            rbc.object2.mmd_rigid.collision_group_mask = mask
            n += 1
    return n


def _ap_sup_load(j, kids):
    """ジョイント j の先にぶら下がる分の (水平のモーメント x, y, 支点まわりの慣性)。"""
    ch = _ap_joint_child(j)
    if ch is None:
        return 0.0, 0.0, 0.0
    p = _ap_joint_world(j).translation
    mx = my = inertia = 0.0
    seen, stack = set(), [ch]
    while stack:
        o = stack.pop()
        if o in seen or o.rigid_body is None:
            continue
        seen.add(o)
        c = o.matrix_world.translation
        m = float(o.rigid_body.mass)
        mx += m * (c.x - p.x)
        my += m * (c.y - p.y)
        inertia += m * (c - p).length_squared
        mr = o.mmd_rigid
        r = float(mr.size[0])
        L = float(mr.size[1]) + 2.0 * r if mr.shape == "CAPSULE" else 2.0 * r
        inertia += m / 12.0 * (L * L + 4.0 * r * r)
        stack.extend(kids.get(o, ()))
    return mx, my, inertia


def _ap_sup_long_chains(rigids, kids, by_child, rset, min_joints, joint_of):
    """チェーンが長い房に、質量で調整する作りを入れる。入れた剛体とジョイントの集合を返す。"""
    done_r, done_j = set(), set()

    def depth(o, seen=()):
        return 1 + max((depth(c, seen + (o,)) for c in kids.get(o, ()) if c in rset and c not in seen), default=0)

    scale = 1.0
    for head in [o for o in rigids if by_child.get(o) not in rset]:
        n = depth(head)
        if n <= int(min_joints):
            continue
        # 分かれる前の束。枝分かれが無ければ、根元の 3 分の 1 を束にする
        bundle, cur = [head], head
        while True:
            nx = [c for c in kids.get(cur, ()) if c in rset]
            if len(nx) != 1:
                break
            cur = nx[0]
            bundle.append(cur)
        if len(bundle) >= n:
            bundle = bundle[:max(1, n // 3)]
        bset = set(bundle)
        rows = []
        for i, o in enumerate(bundle):
            rows.append((o, _AP_SUP_CH_BUNDLE, i / max(1, len(bundle) - 1)))
        total = max(1, n - len(bundle) - 1)
        stack = [(c, 0) for c in kids.get(bundle[-1], ()) if c in rset and c not in bset]
        seen = set(bset)
        while stack:
            o, d = stack.pop()
            if o in seen:
                continue
            seen.add(o)
            rows.append((o, _AP_SUP_CH_HAIR, min(1.0, d / total)))
            stack.extend((c, d + 1) for c in kids.get(o, ()) if c in rset)
        for o, spec, t in rows:
            rb = o.rigid_body
            rb.mass = spec[0] + (spec[1] - spec[0]) * t
            rb.linear_damping = _clamp_damp(spec[2] + (spec[3] - spec[2]) * t)
            rb.angular_damping = DAMP_MAX
            # 大きさは作った直後だけ入れる。貫通の調整で細らせたあとに呼ばれたときは戻さない
            if o.mmd_rigid.shape == "CAPSULE" and not o.get(_AP_SIZE0_KEY):
                o.mmd_rigid.size = (spec[4], spec[5], 0.0)
            done_r.add(o)
            j = joint_of.get(o)
            if j is not None and j.rigid_body_constraint is not None:
                rbc = j.rigid_body_constraint
                for ax in "xyz":
                    setattr(rbc, "limit_ang_%s_lower" % ax, 0.0)
                    setattr(rbc, "limit_ang_%s_upper" % ax, 0.0)
                j.mmd_joint.spring_angular = (5.0, 5.0, 0.0)
                done_j.add(j)
        head.mmd_rigid.type = "0"
    return done_r, done_j


def _ap_sup_fit_joint(j, kids, p):
    """重力で回る向きだけを止め、バネを重力の力と慣性から決める。"""
    rbc = j.rigid_body_constraint
    if rbc is None:
        return
    mx, my, inertia = _ap_sup_load(j, kids)
    # 重力 (0, 0, -g) が回す力 r × F の向きを、ジョイントの枠で見る
    t = Vector((-my, mx, 0.0))
    rot = _ap_joint_world(j).to_3x3().normalized()
    stop, free = p["stop"], p["free"]
    for ax, col in (("x", 0), ("y", 1)):
        lo, hi = (-free, stop) if t.dot(rot.col[col]) * _AP_HOLD_SIGN > 0.0 else (-stop, free)
        setattr(rbc, "limit_ang_%s_lower" % ax, lo)
        setattr(rbc, "limit_ang_%s_upper" % ax, hi)
    rbc.limit_ang_z_lower, rbc.limit_ang_z_upper = -stop, stop
    k = _AP_SUP_G * math.hypot(mx, my) / max(1e-3, p["angle"])
    k = max(1.0, min(k, _AP_SUP_K_RATIO * _AP_SPRING_LIMIT * inertia))
    j.mmd_joint.spring_angular = (k, k, k)


def _ap_supports_build(context, root, unit, s, force=None, use_cfg=False):
    """グループ unit の質量・ジョイントの向きと制限・バネ・補助ジョイントを入れ直す。
    設定（ap_sup_on）がオフなら、ある補助ジョイントを消すだけ。force を渡すとそれでオン・オフを決める。
    戻り値 {"strands": 支えた長い房の数, "made": 作った補助の数, "removed": 消した数, "joints": [補助]}。

    グラデーション適用や貫通の調整のあとにも呼ぶ（値が上書きされ、剛体の位置も変わるため）。"""
    stats = {"strands": 0, "made": 0, "removed": 0, "joints": []}
    if root is None or not unit:
        return stats
    stats["removed"] = _ap_supports_remove(root, unit)
    on = bool(getattr(s, "ap_sup_on", False)) if force is None else bool(force)
    if not on:
        return stats
    try:
        context.view_layer.update()
    except Exception:
        pass
    arm = _model_armature(root)
    # 長いチェーンの先頭は前回ボーン追従にしたものなので、物理の剛体として数え直す
    rigids = [o for o in _ap_unit_objs(root, unit, "RIGID_BODY")
              if not _ap_is_balancer(o) and o.rigid_body is not None
              and (o.mmd_rigid.type != "0" or o.get(_AP_SUP_ROOT_KEY))]
    joints = [j for j in _ap_unit_objs(root, unit, "JOINT")
              if _ap_joint_kind(j) == "V" and not _ap_is_reverse(j)]
    p = _ap_sup_params(root, unit, s, use_cfg)
    height = _ap_model_height(arm)
    scale = height / _AP_SUP_REF_H
    by_bone = _ap_rigid_by_bone(root, guards=False)
    ident = Matrix.Identity(3)
    long_len = p["long"] * height
    rset = set(rigids)
    kids, by_child, joint_of = {}, {}, {}
    for j in joints:
        rbc = j.rigid_body_constraint
        if rbc is None or rbc.object1 is None or rbc.object2 is None:
            continue
        kids.setdefault(rbc.object1, []).append(rbc.object2)
        by_child[rbc.object2] = rbc.object1
        joint_of[rbc.object2] = j
        if rbc.object1 not in rset and rbc.object2 in rset:
            rbc.object2[_AP_SUP_ROOT_KEY] = 1
    # 質量: 支点からの道のりで、根元→先端へ減らす
    dist = {}

    def path(o, seen=()):
        if o in dist:
            return dist[o]
        pa = by_child.get(o)
        d = 0.0
        if pa is not None and pa in rset and pa not in seen:
            d = path(pa, seen + (o,)) + (o.matrix_world.translation - pa.matrix_world.translation).length
        dist[o] = d
        return d

    for o in rigids:
        path(o)
    # チェーンが長い房は、質量で調整する作りにする（先頭をボーン追従にするので、その前に数える）
    chain_r, chain_j = _ap_sup_long_chains(rigids, kids, by_child, rset, p["chain"], joint_of)
    rest = [o for o in rigids if o not in chain_r]
    far = max([dist[o] for o in rest] or [1.0]) or 1.0
    top = max(1e-3, p["mass_top"])
    bottom = max(1e-3, p["mass_bottom"])
    for o in rest:
        o.rigid_body.mass = top * (bottom / top) ** (dist[o] / far)
    # 長い房: 減衰と補助ジョイント
    for st in _ap_sup_strands(rigids, joints, long_len):
        if st["length"] < long_len or len(st["trunk"]) < 2:
            continue
        stats["strands"] += 1
        for o, _j in st["trunk"]:
            if o not in chain_r:
                o.rigid_body.linear_damping, o.rigid_body.angular_damping = _AP_SUP_TRUNK_DAMP
        for o, _j, _first in st["branches"]:
            if o not in chain_r:
                o.rigid_body.linear_damping, o.rigid_body.angular_damping = _AP_SUP_BRANCH_DAMP
        trunk = [t[0] for t in st["trunk"]]
        total, mid = 0.0, trunk[-1]
        tips = [o.matrix_world.translation for o in trunk]
        lens = [(tips[i + 1] - tips[i]).length for i in range(len(tips) - 1)]
        goal = p["mid"] * sum(lens)
        for i, d in enumerate(lens):
            total += d
            if total >= goal:
                mid = trunk[i + 1]
                break
        pa_rigid = st["trunk"][0][1].rigid_body_constraint.object1
        base, base_bone = None, ""
        bone = arm.data.bones.get(trunk[0].mmd_rigid.bone) if arm is not None else None
        bone = bone.parent if bone is not None else None
        at = trunk[0].matrix_world.translation
        while bone is not None and base is None:
            statics = [r for r in by_bone.get(bone.name, ()) if r.mmd_rigid.type == "0"]
            if statics:
                base = min(statics, key=lambda r: (r.matrix_world.translation - at).length)
                base_bone = bone.name
            bone = bone.parent
        if base is None:
            base, base_bone = pa_rigid, (pa_rigid.mmd_rigid.bone if pa_rigid is not None else "")
        if base is None or not base_bone or base is mid:
            continue
        mr = mid.mmd_rigid
        key = _ap_tag_of(mid)
        j = _ap_create_joint(context, root, "支" + (mr.name_j or mid.name), base, mid,
                             mid.matrix_world.translation.copy(), ident)
        if j is None:
            continue
        rbc = j.rigid_body_constraint
        side, drop, rise = p["side"] * scale, p["drop"] * scale, p["range"] * scale
        for ax, lo, hi in (("x", -side, side), ("y", -side, side), ("z", -drop, rise)):
            setattr(rbc, "use_limit_lin_" + ax, True)
            setattr(rbc, "limit_lin_%s_lower" % ax, lo)
            setattr(rbc, "limit_lin_%s_upper" % ax, hi)
        for ax, a in (("x", 90.0), ("y", 60.0), ("z", 60.0)):
            setattr(rbc, "use_limit_ang_" + ax, True)
            setattr(rbc, "limit_ang_%s_lower" % ax, math.radians(-a))
            setattr(rbc, "limit_ang_%s_upper" % ax, math.radians(a))
        j.mmd_joint.spring_linear = (0.0, 0.0, p["k"])
        j.mmd_joint.spring_angular = (p["k"], 0.0, 0.0)
        _ap_tag(j, key, level=mid.get(_AP_LEVEL_KEY), chain=mid.get(_AP_CHAIN_KEY))
        j[_AP_JKIND_KEY] = "H"
        j[_AP_SUP_KEY] = base_bone
        j[_AP_UNIT_KEY] = unit
        _ap_link_phys_collection(j, _ap_phys_collection(root, key))
        stats["joints"].append(j)
    # すべての筋: ジョイントを鉛直に。質量が決まってから、止める向きとバネを決める
    for j in joints:
        _ap_sup_upright(j)
        if j not in chain_j:
            _ap_sup_fit_joint(j, kids, p)
    _ap_sup_root_masks(root)
    stats["made"] = len(stats["joints"])
    return stats


# MMD（と互換ビューア）の物理は毎秒60回の固定刻み。バネ付きジョイントは「バネの力×刻み」を
# そのまま速度に足す作りなので、バネ k が 4×慣性×60² を超えると振動が発散する。
_AP_PHYS_HZ = 60.0
_AP_SPRING_LIMIT = 4.0 * _AP_PHYS_HZ * _AP_PHYS_HZ      # = 14400（慣性1あたりの上限）


def _ap_auto_spring(o, s):
    """縦ジョイントのバネ（回転）を、子の剛体の重さと長さから決める。

    形を保つにはバネが強いほどよいが、軽く短い剛体に強すぎるバネを掛けると計算が発散する。
    そこで、発散する限界（4×慣性×60²）に対する割合 ap_spring_ratio で決める。
    慣性は、ジョイントを支点にした子の剛体の慣性（重心まわり＋質量×距離²）。
    重力で垂れる角度は 質量×98×距離÷バネ なので、この決め方だと質量によらず
    「短い房ほど垂れにくい」値になる。
    戻り値は mmd_joint.spring_angular へ入れる並び（Blender 軸）。決められなければ None。"""
    b = _ap_joint_child(o)
    if b is None or b.rigid_body is None:
        return None
    m = max(1e-4, float(b.rigid_body.mass))
    mr = b.mmd_rigid
    size = mr.size
    if mr.shape == "SPHERE":
        r = max(1e-3, size[0])
        length = 2.0 * r
    elif mr.shape == "CAPSULE":
        r = max(1e-3, size[0])
        length = max(0.0, size[1]) + 2.0 * r
    else:
        r = max(1e-3, max(size[0], size[1]))
        length = 2.0 * max(1e-3, size[2])
    # Bullet は箱で近似した慣性を使う
    i_perp = m / 12.0 * (length * length + 4.0 * r * r)
    i_axis = m / 12.0 * (8.0 * r * r)
    d = (b.matrix_world.translation - _ap_joint_world(o).translation).length
    ratio = max(0.0, float(getattr(s, "ap_spring_ratio", 0.25)))
    k_bend = ratio * _AP_SPRING_LIMIT * (i_perp + m * d * d)
    k_twist = ratio * _AP_SPRING_LIMIT * i_axis
    # とても軽い剛体は別の不安定（1刻みで行き過ぎる）が先に来るので、小さな値で頭打ちにする
    if i_perp < 0.003:
        k_bend = min(k_bend, 10.0)
    k_twist = min(k_twist, k_bend) if i_axis >= 0.003 else min(k_twist, 10.0)
    return _mmd_xzy((k_bend, k_twist, k_bend))


def _ap_grad_joint(o, t, s, cols=None):
    """ジョイントへ根元→末端のグラデーションを適用（回転制限・移動制限・バネ）。

    縦・横・斜めで別々の値を使う。横は布が横に裂けるのを止める役、
    斜めは平行四辺形に崩れるのを止める筋交いで、求める硬さが違うため。
    cols を渡さなければ、作成時にジョイントへ記録した列数を使う。"""
    rbc = o.rigid_body_constraint
    mj = o.mmd_joint
    kind = _ap_joint_kind(o)
    if kind == "B":
        return False            # おもりを固定するジョイントは、全部 0 のまま動かさない
    if kind == "H":
        return False            # 長い房の補助ジョイントは、_ap_supports_build が決める
    # 逆ジョイントは、いったん元の向きの値へ戻してから設定し、最後に入れ替えた向きへ直す
    rev = _ap_is_reverse(o) and rbc is not None
    if rev:
        _ap_mirror_joint_limits(rbc)
    if cols is None:
        try:
            cols = int(o.get(_AP_COLS_KEY) or 0)
        except Exception:
            cols = 0
    alo, ahi, llo, lhi, spl, spa = _ap_joint_grad_values(s, kind, t, cols)
    if getattr(s, "ap_density_auto", False) and kind == "V" and rbc is not None and "VANG" not in _ap_user_edited(s):
        # 髪・紐・布: 曲げ（MMD の x・z）の範囲を、房（布は列）の段数とボーンの長さから決める（ねじりはそのまま）
        info = _ap_strand_info(_ap_joint_child(o)) if _ap_joint_child(o) is not None else None
        if info is not None:
            from . import ap_theory as _apt
            rows, L, _lv = info
            alo, ahi = list(alo), list(ahi)
            for i in (0, 2):
                cap = math.degrees(max(abs(alo[i]), abs(ahi[i])))
                lim = math.radians(_apt.strand_limit_deg(rows, L, cap))
                alo[i], ahi[i] = -lim, lim
            alo, ahi = tuple(alo), tuple(ahi)
    if s.ap_grad_ang and rbc is not None:
        au = (-alo[0], -alo[2], -alo[1])
        al = (-ahi[0], -ahi[2], -ahi[1])
        rbc.limit_ang_x_lower, rbc.limit_ang_y_lower, rbc.limit_ang_z_lower = al
        rbc.limit_ang_x_upper, rbc.limit_ang_y_upper, rbc.limit_ang_z_upper = au
    if s.ap_grad_lin and rbc is not None:
        lo, hi = _mmd_xzy(llo), _mmd_xzy(lhi)
        rbc.limit_lin_x_lower, rbc.limit_lin_y_lower, rbc.limit_lin_z_lower = lo
        rbc.limit_lin_x_upper, rbc.limit_lin_y_upper, rbc.limit_lin_z_upper = hi
    if s.ap_grad_spring:
        mj.spring_linear = _mmd_xzy([max(0.0, v) for v in spl])
        mj.spring_angular = _mmd_xzy([max(0.0, v) for v in spa])
    # バネを剛体の重さと長さから決める（縦ジョイントのみ）
    if getattr(s, "ap_spring_auto", False) and kind == "V" and rbc is not None:
        ks = _ap_auto_spring(o, s)
        if ks is not None:
            mj.spring_angular = ks
    # 重力で垂れる向きだけ止める（縦ジョイントのみ）
    if getattr(s, "ap_hold_gravity", False) and kind == "V" and rbc is not None:
        _ap_hold_gravity_limits(o, s, t)
    # 最上段の縦ジョイントだけ、外へ大きく・内へは回らない片側の制限にする
    if getattr(s, "ap_root_open", False) and kind == "V" and rbc is not None and t <= 1e-6:
        _ap_root_open_limits(o, s)
    if rev:
        _ap_mirror_joint_limits(rbc)
    return True


_AP_T_KEY = "mmd_pbe_phys_t"             # グラデーションの位置（0〜1）を直接決めた印。チェーンの合流する列で使う
_AP_CLOSE_KEY = "mmd_pbe_joint_close"    # チェーンの合流点をつなぐジョイントの印


def _ap_meeting_chains(arm, chains):
    """先端（最後のボーンの tail）が同じ位置で出会う列の組 [(列, 列)] を返す。
    両端がモデルにつながった鎖は、ボーンの親子を輪にできないので、両端から 1 列ずつ伸ばして
    途中で合流させてある。その合流点をジョイントでつなぐために探す。"""
    mw = arm.matrix_world
    tips = []
    for ch in chains:
        pb = ch[-1]
        kids = [c for c in pb.children if not getattr(c, "is_mmd_shadow_bone", False)]
        tips.append(None if kids else (mw @ pb.tail, max(1e-6, (mw @ pb.tail - mw @ pb.head).length)))
    pairs, used = [], set()
    for i in range(len(chains)):
        if tips[i] is None or i in used:
            continue
        for j in range(i + 1, len(chains)):
            if tips[j] is None or j in used:
                continue
            tol = 0.02 * min(tips[i][1], tips[j][1])
            if (tips[i][0] - tips[j][0]).length <= tol:
                pairs.append((i, j))
                used.update((i, j))
                break
    return pairs


def _ap_loop_ts(n_a, n_b):
    """合流する 2 列（剛体 n_a 個と n_b 個）の、グラデーションの位置。
    両方の付け根を 0、輪の真ん中を 1 にする（真ん中へ行くほど「末端」の値になる。
    チェーンのプリセットは、末端側の回転制限を広く・減衰を小さくしてあるので、真ん中ほど大きく動く）。
    質量だけは _ap_grad_rigid が一様にする。戻り値: (列 A の t のリスト, 列 B の t のリスト)"""
    n = n_a + n_b
    d = [min(p, n - 1 - p) for p in range(n)]
    mx = max(1, max(d))
    t = [x / mx for x in d]
    return t[:n_a], t[n_a:][::-1]


def _ap_chain_levels(objs):
    """用途タグ付きオブジェクトを (連鎖番号, 段数) で並べ、
    「同じ連鎖の中の 0..1」を各要素に割り当てた [(obj, t)] を返す。

    スカートなら列ごとに上→下、髪なら房ごとに根元→毛先でグラデーションがかかる。
    位置を直接決めてあるもの（チェーンの合流する列）は、その値を使う。"""
    chains = {}
    fixed = []
    for o in objs:
        tt = o.get(_AP_T_KEY)
        if tt is not None:
            fixed.append((o, float(tt)))
            continue
        ch = o.get(_AP_CHAIN_KEY)
        lv = o.get(_AP_LEVEL_KEY)
        if lv is None:
            continue
        # グループ（部位）ごと・列ごとに分ける。列の番号だけで分けると、別のグループの同じ番号の列が混ざり、
        # 短い列（前垂れ 5 段）が長い列（後ろ裾 8 段）の途中までの値にしかならない
        chains.setdefault((_ap_unit_of(o), -1 if ch is None else int(ch)), []).append((int(lv), o))
    out = list(fixed)
    for _ch, items in sorted(chains.items()):
        levels = [lv for lv, _o in items]
        lo, hi = min(levels), max(levels)
        span = hi - lo
        for lv, o in items:
            out.append((o, 0.0 if span <= 0 else (lv - lo) / span))
    return out


# ---------------------------------------------------------------------
# グループ分けと非衝突グループ（干渉設定）の自動決定
# ---------------------------------------------------------------------

def _ap_group_settings(s):
    """用途キー → (衝突グループ番号1-16, 自己衝突, 体と衝突) の辞書。
    UIで上書きできるよう、設定があればそれを優先する。"""
    out = {}
    for key, _label, g, sc, cb in _AP_PHYS_GROUPS:
        low = key.lower()
        out[key] = (getattr(s, "ap_grp_num_" + low, g),
                    getattr(s, "ap_grp_self_" + low, sc),
                    getattr(s, "ap_grp_body_" + low, cb))
    # 追加プリセットごとの行（6章の表の下の段）
    for e in getattr(s, "ap_user_grps", ()):
        out[_AP_USER_PREFIX + e.name] = (e.num, e.self_col, e.body_col)
    return out


def _ap_self_mask(num, self_col=False, body_num=None):
    """「自分のグループのみオン」の非衝突マスク（16個、True=その番号と衝突しない）。

    num は 1〜16。3 で作った剛体なら 3 だけオン＝同じグループどうしは当たらず、
    ほかのグループとは全部当たる。self_col（自己衝突）なら自分の番号もオフにする。
    body_num（体の基礎剛体のグループ番号）を渡すと、その番号もオンにする。
    胸のように「体と衝突」をオフにしたプリセット用。胸の剛体は体の中に置くものなので、
    体の基礎剛体と当たると最初から押し出されて震える。"""
    m = [False] * 16
    m[max(0, min(15, int(num) - 1))] = not self_col
    if body_num is not None:
        m[max(0, min(15, int(body_num) - 1))] = True
    return m


def _ap_mask_self_only(s):
    """非衝突グループを「自分のグループのみオン」で作る設定かどうか。"""
    return getattr(s, "ap_mask_mode", "SELF") == "SELF"


def _ap_build_masks(settings, used_keys, self_only=False):
    """用途キー → 16個の非衝突マスク（True=その番号と衝突しない）を作る。

    self_only=True なら用途に関係なく「自分のグループのみオン」（_ap_self_mask）。
    以下は self_only=False（用途ごとに自動）のときの決め方。

    方針:
      ・体の基礎剛体同士はぶつけない（ボーン追従なので無意味な上に重い）
      ・各用途は「体と衝突」に従って体グループとの当たりを決める
      ・用途が違うもの同士は既定で非衝突（髪がスカートを押さないように）
      ・自分のグループは「自己衝突」に従う（スカートは衝突＝貫通防止、髪は非衝突）"""
    used_keys = list(dict.fromkeys(used_keys))
    body_num = settings.get("BODY", (1, False, True))[0]
    bi = max(0, min(15, body_num - 1))
    masks = {}
    for key in used_keys:
        num, self_col, with_body = settings.get(key, (8, False, True))
        gi = max(0, min(15, num - 1))
        if self_only:
            # 体・ガードはボーン追従なので、自分どうしは常に当てない
            # 「体と衝突」がオフのプリセット（胸など）は、体の番号もオンにする
            fixed = key == "BODY" or key.startswith("GUARD")
            if fixed:
                masks[key] = _ap_self_mask(num, False)
            else:
                masks[key] = _ap_self_mask(num, self_col, None if with_body else body_num)
            continue
        m = [False] * 16
        if key == "BODY":
            m[bi] = True
            for other in used_keys:
                if other == "BODY":
                    continue
                onum, _sc, with_body_o = settings.get(other, (8, False, True))
                oi = max(0, min(15, onum - 1))
                if oi != bi:
                    m[oi] = not with_body_o
        else:
            m[bi] = not with_body
            for other in used_keys:
                if other in (key, "BODY"):
                    continue
                onum = settings.get(other, (8, False, True))[0]
                oi = max(0, min(15, onum - 1))
                if oi != gi and oi != bi:
                    m[oi] = True
            m[gi] = not self_col
        masks[key] = m
    return masks


def _ap_group_plan(s, root):
    """この模型にある用途から、衝突グループ番号と非衝突マスクを組み立てる。

    返り値 {entry_key: (グループ番号1-16, マスク16個)}。
    entry_key は用途キー、ガードだけ "GUARD:用途"。

    決め方:
      ・体の基礎剛体どうしは当てない（ボーン追従なので意味が無く重いだけ）
      ・布は自分のガードに必ず当てる
      ・ガードを持つ布は、設定しだいで体そのものには当てない
        （手付けモデルの 服すそ はガードだけに当ててある）
      ・用途の違う布どうしは当てない
      ・自分のグループは「自己衝突」の設定しだい"""
    settings = _ap_group_settings(s)
    self_only = _ap_mask_self_only(s)
    entries = []          # [(entry_key, 布かどうか)]
    guards = {}           # 用途キー -> ガードの entry_key
    seen = set()
    for o in _iter_descendants(root):
        if _mmd_type(o) != "RIGID_BODY":
            continue
        ek = _ap_entry_key(o)
        if not ek or ek in seen:
            continue
        seen.add(ek)
        entries.append(ek)
        if ek.startswith("GUARD:"):
            guards[ek.split(":", 1)[1]] = ek
    if not entries:
        return {}
    # 番号を割り当てる。まず設定どおり、重なったら空いている番号へ。
    used, nums = set(), {}
    for ek in entries:
        if ek.startswith("GUARD"):
            continue
        n = settings.get(ek, (8, False, True))[0]
        if n in used:
            n = next((i for i in range(1, 17) if i not in used), n)
        used.add(n)
        nums[ek] = n
    base = settings.get("GUARD", (9, False, False))[0]
    for ek in entries:
        if not ek.startswith("GUARD"):
            continue
        n = base if base not in used else next(
            (i for i in range(1, 17) if i not in used), base)
        used.add(n)
        nums[ek] = n

    out = {}
    for ek in entries:
        num = nums[ek]
        if self_only:
            # 「自分のグループのみオン」：3 で作った剛体なら 3 だけオン。
            # 体・ガードはボーン追従なので、自分どうしは常に当てない。
            # 「体と衝突」がオフのプリセット（胸など）は、体の番号もオンにする。
            if ek.startswith("GUARD:") and getattr(s, "ap_guard_own_only", True):
                # ガードは受け持つ布とだけ当てる（髪用のガードがスカートまで受け止めないように）
                own = ek.split(":", 1)[1]
                if own in nums:
                    out[ek] = (num, _ap_guard_mask([nums[own]]))
                    continue
            fixed = ek == "BODY" or ek.startswith("GUARD")
            if fixed:
                out[ek] = (num, _ap_self_mask(num, False))
            else:
                _n, sc, with_body = settings.get(ek, (8, False, True))
                bnum = nums.get("BODY", settings.get("BODY", (1, False, True))[0])
                out[ek] = (num, _ap_self_mask(num, sc, None if with_body else bnum))
            continue
        mask = [True] * 16        # 既定は全部「当てない」
        gi = max(0, min(15, num - 1))
        if ek == "BODY":
            # 体は布ぜんぶと当てる（布側が「体と衝突」を切っていれば布側で止まる）
            for other in entries:
                if other == "BODY" or other.startswith("GUARD"):
                    continue
                mask[max(0, min(15, nums[other] - 1))] = False
        elif ek.startswith("GUARD"):
            own = ek.split(":", 1)[1] if ":" in ek else ""
            if own and own in nums:
                mask[max(0, min(15, nums[own] - 1))] = False
        else:
            _n, self_col, with_body = settings.get(ek, (8, False, True))
            g = guards.get(ek)
            # ガードがあり「ガードだけに当てる」なら、体そのものには当てない
            only = bool(g) and bool(getattr(s, "ap_guard_only", False))
            if "BODY" in nums and with_body and not only:
                mask[max(0, min(15, nums["BODY"] - 1))] = False
            if g:
                mask[max(0, min(15, nums[g] - 1))] = False
            mask[gi] = not self_col
        out[ek] = (num, mask)
    return out


# ---------------------------------------------------------------------
# 腕の剛体と当てない
#   下ろした腕がスカートや裾の剛体を押して、布が暴れたり腕の中へ入ったりするのを防ぐ。
#   非衝突はグループ単位なので、布の側で「体のグループ」を外すと、足やお尻とも当たらなくなる。
#   そこで腕の剛体（ボーン追従）の側に、その布のグループを非衝突として足す。布のグループ番号とマスクは変えない。
#   ・布の剛体の目印 _AP_NOARM_KEY … 「腕と当てない」で作った
#   ・腕の剛体の目印 _AP_NOARM_GROUPS_KEY … この機能で足した非衝突グループ（1〜16 の並び）。外すときに戻すため
# ---------------------------------------------------------------------
_AP_NOARM_KEY = "mmd_pbe_no_arm"
_AP_NOARM_GROUPS_KEY = "mmd_pbe_noarm_groups"
_AP_ARM_KEYS = ("腕", "ひじ", "ヒジ", "肘", "手首")
_AP_ARM_KEYS_EN = ("upperarm", "upper_arm", "lowerarm", "lower_arm", "forearm", "elbow", "wrist")


def _ap_is_arm_bone(arm, name):
    """腕の範囲のボーンか。腕の範囲は 腕・ひじ・手首（ユーザーの指定、2026-11-22）。
    名前で見る（腕捩・手捩のような、その区間の捩りボーンは名前に 腕・手首 が入らないものもあるので、
    親が 腕・ひじ で、名前に「捩」が入るものも同じ区間として扱う）。肩・手・指は入れない。"""
    try:
        b = arm.data.bones.get(name)
    except Exception:
        b = None
    if b is None:
        return False

    def hit(nm):
        low = nm.lower()
        return any(k in nm for k in _AP_ARM_KEYS) or any(k in low for k in _AP_ARM_KEYS_EN)

    if hit(b.name):
        return True
    return "捩" in b.name and b.parent is not None and hit(b.parent.name)


def _ap_arm_rigids(root, arm):
    """腕のボーンに付いた、ボーン追従の剛体（体の基礎剛体と、モデルにもとからある剛体。布・ガードは除く）。"""
    out = []
    for o in _iter_descendants(root):
        if _mmd_type(o) != "RIGID_BODY" or o.mmd_rigid.type != "0":
            continue
        if _ap_tag_of(o) not in ("", "BODY") or _ap_is_balancer(o):
            continue
        if _ap_is_arm_bone(arm, o.mmd_rigid.bone):
            out.append(o)
    return out


def _ap_arm_nocol_sync(root, arm):
    """「腕と当てない」で作った布のグループを、腕の剛体の非衝突マスクへ足す（外した布のぶんは戻す）。
    戻り値 (腕の剛体の数, 当てないグループ番号の並び)。"""
    if root is None or arm is None:
        return 0, []
    groups = sorted({int(o.mmd_rigid.collision_group_number) + 1 for o in _iter_descendants(root)
                     if _mmd_type(o) == "RIGID_BODY" and o.get(_AP_NOARM_KEY)})
    arms = _ap_arm_rigids(root, arm)
    for o in arms:
        prev = [int(g) for g in (o.get(_AP_NOARM_GROUPS_KEY) or []) if 1 <= int(g) <= 16]
        if prev == groups:
            mask = list(o.mmd_rigid.collision_group_mask)
            if all(mask[g - 1] for g in groups):
                continue
        mask = list(o.mmd_rigid.collision_group_mask)
        for g in prev:
            if g not in groups:
                mask[g - 1] = False         # この機能で足したぶんだけ戻す
        for g in groups:
            mask[g - 1] = True
        o.mmd_rigid.collision_group_mask = mask
        if groups:
            o[_AP_NOARM_GROUPS_KEY] = groups
        elif _AP_NOARM_GROUPS_KEY in o:
            del o[_AP_NOARM_GROUPS_KEY]
    return len(arms), groups


def _ap_apply_group(o, num, mask):
    """剛体へ衝突グループ番号と非衝突マスクを設定する。"""
    mr = o.mmd_rigid
    try:
        mask = list(mask)
        # 「腕と当てない」で腕の剛体に足してある非衝突グループは残す
        for g in (o.get(_AP_NOARM_GROUPS_KEY) or []):
            if 1 <= int(g) <= 16:
                mask[int(g) - 1] = True
        # ほかの物理用の剛体に埋まっていて、個別に足してある非衝突グループは残す
        for g in (o.get(_AP_NOCOL_EXTRA_KEY) or []):
            if 1 <= int(g) <= 16:
                mask[int(g) - 1] = True
        mr.collision_group_number = max(0, min(15, int(num) - 1))
        mr.collision_group_mask = mask
    except Exception:
        return False
    # 番号を振り直した先のグループも PMXE のグループ色にする
    _pmxe_color_rigid_group(mr.collision_group_number)
    return True


# ---------------------------------------------------------------------
# 貫通回避（位置・サイズの自動調整）
# ---------------------------------------------------------------------

def _ap_pen_depth(va, vb, axis):
    """axis 方向に見たときの a と b のめり込み量。正なら重なっている。"""
    n = Vector(axis)
    if n.length_squared < 1e-12:
        return 0.0
    n = n.normalized()
    a_max = _gjk_support(va, n).dot(n)
    b_min = _gjk_support(vb, -n).dot(n)
    return a_max - b_min


def _ap_min_pen(oi, oj, vi, vj):
    """2つの剛体のおおよその最小押し出し (向き, 量) を返す。向きは oj を逃がす方向。

    中心を結ぶ向きだけで測ると、細長いカプセルが先端どうしで重なったときに
    めり込み量を大きく見積もりすぎて剛体を削りすぎる。
    各剛体のローカル軸も候補に入れ、一番小さく済む押し出しを採る
    （分離軸判定の簡易版）。"""
    axes = []
    d = oj.matrix_world.translation - oi.matrix_world.translation
    if d.length_squared > 1e-12:
        axes.append(d.normalized())
    for o in (oi, oj):
        m = o.matrix_world
        for k in range(3):
            v = m.col[k].to_3d()
            if v.length_squared > 1e-12:
                axes.append(v.normalized())
    best = None
    for n in axes:
        a_max = _gjk_support(vi, n).dot(n)
        a_min = _gjk_support(vi, -n).dot(n)
        b_max = _gjk_support(vj, n).dot(n)
        b_min = _gjk_support(vj, -n).dot(n)
        d1 = a_max - b_min      # oj を +n へ逃がす
        d2 = b_max - a_min      # oj を -n へ逃がす
        if d1 <= 0.0 or d2 <= 0.0:
            return (Vector((0.0, 0.0, 1.0)), 0.0)   # この軸で離れている
        cand = (n, d1) if d1 <= d2 else (-n, d2)
        if best is None or cand[1] < best[1]:
            best = cand
    if best is None:
        return (Vector((0.0, 0.0, 1.0)), 0.0)
    return best


def _ap_size_ref(o):
    """下限を決める基準の大きさ。貫通の調整で細らせる前の大きさを覚えてあればそれ、無ければ今の大きさ。

    「元の何割を残す」を今の大きさから計算すると、ボタンを押すたびに半分、また半分と
    細くなってしまう。最初に細らせる前の大きさを剛体に覚えさせ、いつもそこから計算する。
    覚えたあとに手で大きくされていたら、大きいほうを元とみなす。"""
    try:
        cur = [float(v) for v in o.mmd_rigid.size]
    except Exception:
        return [0.0, 0.0, 0.0]
    try:
        v = o.get(_AP_SIZE0_KEY)
        if v is not None and len(v) == 3:
            return [max(float(v[i]), cur[i]) for i in range(3)]
    except Exception:
        pass
    return cur


def _ap_size_remember(o, ref):
    """ref（細らせる前の大きさ）より小さくなっていたら、ref を剛体に覚えさせる。"""
    try:
        cur = [float(v) for v in o.mmd_rigid.size]
        if any(cur[i] < ref[i] - 1e-7 for i in range(3)):
            o[_AP_SIZE0_KEY] = [float(x) for x in ref]
    except Exception:
        pass


def _ap_seg_closest(p1, q1, p2, q2):
    """線分 p1-q1 と線分 p2-q2 の、いちばん近い点どうしを返す。"""
    d1 = q1 - p1
    d2 = q2 - p2
    r = p1 - p2
    a = d1.dot(d1)
    e = d2.dot(d2)
    f = d2.dot(r)
    eps = 1e-12
    if a <= eps and e <= eps:
        return p1.copy(), p2.copy()
    if a <= eps:
        s = 0.0
        t = max(0.0, min(1.0, f / e))
    else:
        c = d1.dot(r)
        if e <= eps:
            t = 0.0
            s = max(0.0, min(1.0, -c / a))
        else:
            b = d1.dot(d2)
            den = a * e - b * b
            s = max(0.0, min(1.0, (b * f - c * e) / den)) if den > eps else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t = 0.0
                s = max(0.0, min(1.0, -c / a))
            elif t > 1.0:
                t = 1.0
                s = max(0.0, min(1.0, (b - c) / a))
    return p1 + d1 * s, p2 + d2 * t


def _ap_round_seg(o, off=None):
    """球・カプセルの芯（線分の両端）と半径 (p0, p1, r) を返す。箱は None。
    off は、まだ matrix_world に反映されていない位置のずれ（ワールド）。"""
    try:
        mr = o.mmd_rigid
        shape = mr.shape
        if shape not in ("SPHERE", "CAPSULE"):
            return None
        m = o.matrix_world
        c = m.translation.copy()
        if off is not None:
            c += off
        r = float(mr.size[0])
        if shape == "SPHERE":
            return c, c.copy(), r
        z = m.col[2].to_3d()
        if z.length_squared < 1e-12:
            return c, c.copy(), r
        z = z.normalized() * (float(mr.size[1]) * 0.5)
        return c - z, c + z, r
    except Exception:
        return None


def _ap_pair_pen(oi, oj, vi, vj, off=None):
    """2つの剛体のめり込み (向き, 量, 式で測れたか) を返す。向きは oi から oj へ。

    球とカプセルどうしは、芯どうしの距離から式で正確に測る（＝ちょうど離れる最小の量）。
    箱が絡む組は _ap_min_pen の見積もりを使う。"""
    off = off or {}
    a = _ap_round_seg(oi, off.get(oi.name))
    b = _ap_round_seg(oj, off.get(oj.name))
    if a is not None and b is not None:
        ca, cb = _ap_seg_closest(a[0], a[1], b[0], b[1])
        d = cb - ca
        dist = d.length
        if dist > 1e-6:
            return d / dist, a[2] + b[2] - dist, True
        # 芯どうしが交わっている。向きは見積もりから借りる
        axis, _pen = _ap_min_pen(oi, oj, vi, vj)
        return axis, a[2] + b[2], True
    axis, pen = _ap_min_pen(oi, oj, vi, vj)
    return axis, pen, False


def _ap_world_delta_to_loc(o, delta):
    """ワールドでのずれ delta を、o.location に足す量へ直す（親やコンストレイントの回転ぶんを戻す）。"""
    try:
        m = (o.matrix_world @ o.matrix_basis.inverted()).to_3x3()
        return m.inverted() @ delta
    except Exception:
        return delta.copy()


def _ap_shrink_rigid(o, amount, min_size=0.004, floor=None, keep_length=True):
    """剛体を amount だけ細らせる。実際に縮んだ量を返す。

    floor には「元の大きさから最低これだけは残す」値（各成分）を渡せる。
    一度の調整で剛体が消えてしまわないようにするための歯止め。

    keep_length=True ならボーンに沿った長さ（箱のZ・カプセルの胴）は触らず、
    太さだけを削る。剛体の長さがボーン長からズレないようにするため。"""
    mr = o.mmd_rigid
    try:
        sz = list(mr.size)
    except Exception:
        return 0.0
    shape = mr.shape

    def lim(i):
        v = min_size
        if floor is not None:
            v = max(v, floor[i])
        return v

    done = 0.0
    if shape == "SPHERE":
        new = max(lim(0), sz[0] - amount)
        done = sz[0] - new
        sz[0] = new
    elif shape == "CAPSULE":
        if not keep_length:
            # まず胴の長さ、足りなければ半径を削る
            h = max(0.0 if floor is None else floor[1], sz[1] - amount * 2.0)
            done = (sz[1] - h) * 0.5
            sz[1] = h
        if done < amount - 1e-6:
            rest = amount - done
            new = max(lim(0), sz[0] - rest)
            done += sz[0] - new
            sz[0] = new
    else:  # BOX
        # 長さを守るときは厚み(Y)だけ削る。幅(X)は隣の列との間隔に合わせてあり、
        # 削ると列どうしに隙間ができるため。
        cand = [1] if keep_length else [0, 1, 2]
        i = max(cand, key=lambda k: sz[k])
        new = max(lim(i), sz[i] - amount)
        done = sz[i] - new
        sz[i] = new
    try:
        mr.size = sz
    except Exception:
        return 0.0
    return done


def _ap_jointed_pairs(root):
    """ジョイントでつながっている剛体の組（名前のfrozenset）の集合を返す。

    セットアップ済みモデルを測ると、連鎖の隣り合う剛体は
    「(半長a+半長b)/中心間距離」が 1.7〜1.9 になるくらい**わざと重ねて**ある
    （全長がボーン長の1.6倍、中心間隔が1.0倍）。布に隙間を作らないための
    作り方なので、つながっている組の食い込みは直してはいけない。"""
    pairs = set()
    for o in _iter_descendants(root):
        if _mmd_type(o) != "JOINT":
            continue
        rbc = getattr(o, "rigid_body_constraint", None)
        if rbc is None or rbc.object1 is None or rbc.object2 is None:
            continue
        pairs.add(frozenset((rbc.object1.name, rbc.object2.name)))
    return pairs


def _ap_point_in_rigid(o, p):
    """点 p（ワールド）が剛体 o の形の内側にあるか。球/カプセル/箱を式で判定する。"""
    try:
        lp = o.matrix_world.inverted() @ p
        sz = o.mmd_rigid.size
        shape = o.mmd_rigid.shape
    except Exception:
        return False
    if shape == "SPHERE":
        return lp.length <= sz[0]
    if shape == "CAPSULE":
        h = sz[1] * 0.5
        z = max(-h, min(h, lp.z))
        return (lp - Vector((0.0, 0.0, z))).length <= sz[0]
    return abs(lp.x) <= sz[0] and abs(lp.y) <= sz[1] and abs(lp.z) <= sz[2]


def _ap_inside_ratio(verts, o):
    """verts のうち剛体 o の中に入っている割合。"""
    if not verts:
        return 0.0
    n = sum(1 for v in verts if _ap_point_in_rigid(o, v))
    return n / len(verts)


def _ap_pen_ignore(oi, oj, skip_root_vs_static=True, jointed=None,
                   vi=None, vj=None, deep_ratio=0.5):
    """この組の食い込みは直さなくてよいか。

    ・ジョイントでつながっている物理剛体どうしは、元々重ねて作るものなので見逃す。
      ただし片方がボーン追従（体の基礎剛体など＝ぶら下げ先）なら見逃さない。
      MMD はジョイントでつないだ剛体どうしも衝突させるので、根元がぶら下げ先に
      埋まっていると、押し出す力とジョイントが引き戻す力がぶつかって震える
    ・連鎖の根元（段0）の剛体が体の基礎剛体へ浅くめり込んでいるのはMMDでは普通で、
      無理に出すと髪やスカートの付け根が浮いてしまうので見逃す。
      ただし根元が体にほぼ丸ごと埋まっている場合（スカーフのように体の前へ回り込む
      ものが胴の剛体に飲まれている等）は、物理が成立しないので見逃さない。
      判定は「根元の頂点のうち体の剛体の中にある割合」が deep_ratio 以上かどうか。"""
    if (jointed and frozenset((oi.name, oj.name)) in jointed
            and oi.mmd_rigid.type != "0" and oj.mmd_rigid.type != "0"):
        return True
    if not skip_root_vs_static:
        return False
    for a, b, bv in ((oi, oj, vj), (oj, oi, vi)):
        if a.mmd_rigid.type == "0" and (b.get(_AP_LEVEL_KEY) == 0):
            if bv and _ap_inside_ratio(bv, a) >= deep_ratio:
                return False        # ほぼ埋まっている＝直すべき食い込み
            return True
    return False


def _ap_body_mesh_points(context, meshes, arm, min_weight=0.25):
    """体側のボーンにウェイトが乗っているメッシュ頂点を numpy 配列でまとめて返す。

    肌やズボンなど「物理剛体が食い込んではいけない実形状」。
    剛体どうしの判定だけだと、体の剛体を細らせたあとに
    布の剛体がズボンのメッシュへ入り込んでいても気づけないため。"""
    try:
        import numpy as np
    except Exception:
        return None
    spec = [x[0] for x in _ap_resolve_body_bones(arm)]
    want = set()
    for nm in spec:
        want |= _ap_weight_aliases(arm, nm)
    if not want:
        return None
    d = _ap_collect_weighted(context, meshes, want, min_weight)
    pts = [v for vs in d.values() for v in vs]
    if not pts:
        return None
    return np.array([[v.x, v.y, v.z] for v in pts], dtype="f8")


def _ap_count_inside(o, P):
    """点群 P のうち剛体 o の中にある数。P はワールド座標の numpy 配列。"""
    try:
        import numpy as np
    except Exception:
        return 0
    M = o.matrix_world.inverted()
    R = np.array([[M[r][c] for c in range(3)] for r in range(3)], dtype="f8")
    t = np.array([M[0][3], M[1][3], M[2][3]], dtype="f8")
    L = P @ R.T + t
    sz = o.mmd_rigid.size
    shape = o.mmd_rigid.shape
    if shape == "SPHERE":
        return int((np.sqrt((L * L).sum(axis=1)) <= sz[0]).sum())
    if shape == "CAPSULE":
        h = sz[1] * 0.5
        z = np.clip(L[:, 2], -h, h)
        d2 = L[:, 0] ** 2 + L[:, 1] ** 2 + (L[:, 2] - z) ** 2
        return int((np.sqrt(d2) <= sz[0]).sum())
    return int(((np.abs(L[:, 0]) <= sz[0]) & (np.abs(L[:, 1]) <= sz[1])
                & (np.abs(L[:, 2]) <= sz[2])).sum())


def _ap_shrink_out_of_points(o, P, allow=0, min_size=0.004, floor=None):
    """剛体が点群 P をほとんど含まなくなるまで厚み（放射方向）を細らせる。

    箱はローカルY（外向きに揃えてあるので厚み方向）、球とカプセルは半径を詰める。
    幅と長さはボーンに合わせた値なので触らない。縮めた量を返す。"""
    try:
        sz = list(o.mmd_rigid.size)
    except Exception:
        return 0.0
    i = 1 if o.mmd_rigid.shape == "BOX" else 0
    lo = max(min_size, (floor[i] if floor else 0.0))
    hi = sz[i]
    if hi <= lo or _ap_count_inside(o, P) <= allow:
        return 0.0
    before = hi
    sz[i] = lo
    o.mmd_rigid.size = sz
    if _ap_count_inside(o, P) > allow:
        return before - lo          # これ以上は細らせない
    for _ in range(10):             # lo..hi の二分探索で最大の厚みを探す
        mid = (lo + hi) * 0.5
        sz[i] = mid
        o.mmd_rigid.size = sz
        if _ap_count_inside(o, P) <= allow:
            lo = mid
        else:
            hi = mid
    sz[i] = lo
    o.mmd_rigid.size = sz
    return before - lo


def _ap_move_out_of_points(o, P, allow=0, leash=None):
    """剛体を外へ動かして、点群 P（体のメッシュ）をほとんど含まなくする。大きさは変えない（厚みが無いほど貫通しやすいので）。
    向きは、箱はローカルY（厚みの向き）のうち中の点と反対側、球・カプセルは中の点の平均から離れる向き。
    動かせるのは leash まで。実際に動かした距離を返す（出しきれなければ leash まで動かす）。"""
    try:
        import numpy as np
    except Exception:
        return 0.0
    if _ap_count_inside(o, P) <= allow:
        return 0.0
    M = o.matrix_world
    c = M.translation
    Mi = M.inverted()
    R = np.array([[Mi[r][k] for k in range(3)] for r in range(3)], dtype="f8")
    t = np.array([Mi[0][3], Mi[1][3], Mi[2][3]], dtype="f8")
    L = P @ R.T + t
    sz = o.mmd_rigid.size
    if o.mmd_rigid.shape == "BOX":
        ins = (np.abs(L[:, 0]) <= sz[0]) & (np.abs(L[:, 1]) <= sz[1]) & (np.abs(L[:, 2]) <= sz[2])
        if not ins.any():
            return 0.0
        # 板のローカル +Y は外向きにそろえてある。中の点の平均で向きを決めると、体を突き抜けて反対側へ出ることがある
        # （2026-11-15、前垂れ_2_2_L が体の後ろへ 1.4 動いた）。いつも外向きにだけ動かす
        d = M.to_3x3().col[1].normalized()
    else:
        if o.mmd_rigid.shape == "CAPSULE":
            h = sz[1] * 0.5
            z = np.clip(L[:, 2], -h, h)
            dist = np.sqrt(L[:, 0] ** 2 + L[:, 1] ** 2 + (L[:, 2] - z) ** 2)
        else:
            dist = np.sqrt((L * L).sum(axis=1))
        ins = dist <= sz[0]
        if not ins.any():
            return 0.0
        v = c - Vector(P[ins].mean(axis=0))
        if v.length < 1e-9:
            return 0.0
        d = v.normalized()
    hi = leash if leash is not None else max(sz) * 4.0
    if hi <= 0.0:
        return 0.0
    D = np.array([d.x, d.y, d.z], dtype="f8")
    # 剛体を x だけ動かした状態の判定は、点を -x 動かして測るのと同じ
    if _ap_count_inside(o, P - D * hi) > allow:
        x = hi
    else:
        lo = 0.0
        for _ in range(12):
            mid = (lo + hi) * 0.5
            if _ap_count_inside(o, P - D * mid) <= allow:
                hi = mid
            else:
                lo = mid
        x = hi
    o.location = o.location + _ap_world_delta_to_loc(o, d * x)
    return x


def _ap_length_index(shape):
    """その形状で「ボーンに沿った長さ」を表す size の添字。揃えるときに触らない成分。"""
    if shape == "BOX":
        return 2          # ローカルZ＝ボーン方向
    if shape == "CAPSULE":
        return 1          # 胴の長さ
    return None           # 球は長さの概念が無い


def _ap_uniform_skip(shape):
    """大きさを揃えるときに触らない成分。

    ・ボーンに沿った長さ：ボーン長そのものなので変えない
    ・箱の幅（ローカルX＝円周方向）：隣の列との間隔に合わせてあるので、
      揃えてしまうと列どうしに隙間ができる"""
    if shape == "BOX":
        return {0, 2}
    if shape == "CAPSULE":
        return {1}
    return set()


def _ap_uniform_level_sizes(objs, mode="MIN"):
    """同じ段の剛体の大きさを揃える。幅・厚みが列ごとにばらつくのを防ぐ。

    ボーンに沿った長さは揃えない。長さはボーン長そのものなので、
    揃えるとボーンと剛体の長さがズレてしまう。
    mode="MIN" は各成分の最小へ、"MEDIAN" は中央値へ。
    食い込みを直したあとは MIN（大きいほうへ揃えると食い込みが戻るため）。"""
    import statistics as _st
    groups = {}
    for o in objs:
        lv = o.get(_AP_LEVEL_KEY)
        if lv is None:
            continue
        # 同じ段でも形が違うものは揃えない（列ごとに形を変えたとき）
        groups.setdefault((int(lv), o.mmd_rigid.shape), []).append(o)
    n = 0
    for _lv, lst in groups.items():
        if len(lst) < 2:
            continue
        skip = _ap_uniform_skip(lst[0].mmd_rigid.shape)
        for i in range(3):
            if i in skip:
                continue
            vals = [o.mmd_rigid.size[i] for o in lst]
            v = _st.median(vals) if mode == "MEDIAN" else min(vals)
            for o in lst:
                if abs(o.mmd_rigid.size[i] - v) > 1e-9:
                    sz = list(o.mmd_rigid.size)
                    sz[i] = v
                    try:
                        o.mmd_rigid.size = sz
                        n += 1
                    except Exception:
                        pass
    return n


def _ap_pen_pairs(context, objs, collide_only=True, skip_root_vs_static=True,
                  jointed=None, deep_ratio=0.5, focus=None):
    """貫通している剛体の組 [(objA, objB, vertsA, vertsB)] を返す。
    AABBで粗く絞り、実ポリゴンの凸交差(GJK)で詰める既存の手順と同じ。

    ・ボーン追従どうしの組は数えない（どちらも物理で動かないので、重なっていても何も起きない。
      連鎖の根元の小さな球が体の基礎剛体に入っているのを、貫通として体を削らないため）
    ・focus（剛体の集合）を渡すと、少なくとも片方が focus に入っている組だけを返す
      （選んだグループの貫通だけを直すため。相手側の剛体は objs に入れておく）"""
    objs = [o for o in objs if _mmd_type(o) == "RIGID_BODY" and o.data is not None]
    data = [(o, _world_aabb(o, o.matrix_world), _world_verts(o, o.matrix_world)) for o in objs]
    pairs = []
    n = len(data)
    for i in range(n):
        oi, ai, vi = data[i]
        if not vi:
            continue
        for j in range(i + 1, n):
            oj, aj, vj = data[j]
            if not vj:
                continue
            if focus is not None and oi not in focus and oj not in focus:
                continue
            if oi.mmd_rigid.type == "0" and oj.mmd_rigid.type == "0":
                continue        # ボーン追従どうしは物理的に何も起きない
            if collide_only and not _collides(oi, oj):
                continue        # 非衝突グループ同士は当たらないので見なくてよい
            if not _aabb_overlap(ai, aj):
                continue
            if _ap_pen_ignore(oi, oj, skip_root_vs_static, jointed, vi, vj,
                              deep_ratio):
                continue
            if _gjk_intersect(vi, vj):
                pairs.append((oi, oj, vi, vj))
    return pairs


_AP_SIDE_SUFFIX_RE = re.compile(r"[._\-\s]([LRlr])(?:[._]\d+)?$")


def _ap_side_split(name):
    """左右の付いた名前を (左右を除いた名前, "L" か "R") に分ける。左右が無ければ None。
    「左肩」「右肩」のような頭の印と、「肩_L」「肩.R」のような末尾の印の両方を見る。"""
    nm = str(name or "")
    if nm[:1] in ("左", "右"):
        return nm[1:], ("L" if nm[:1] == "左" else "R")
    m = _AP_SIDE_SUFFIX_RE.search(nm)
    if m:
        return nm[:m.start()], m.group(1).upper()
    return None


def _ap_symmetrize_body_sizes(root, only=None, before=None):
    """左右で対になっている体の剛体の大きさを揃える。

    貫通を直すと片側だけ細くなって左右非対称になることがあるので、
    小さいほうへ合わせ直す（大きいほうへ合わせると貫通が戻るため）。
    only（剛体名の集合）を渡すと、どちらかがその中にある組だけを揃える
    （今回の調整で細らせた剛体だけ。元から左右で違う作りの所は触らない）。
    before（剛体名 → 調整前の大きさ）を渡すと、どちらかが細くなった成分だけを揃える
    （太さを削ったのなら太さだけ。触っていない長さまで短いほうへ合わせない）。
    揃えた組数を返す。"""
    pairs = {}
    for o in _iter_descendants(root):
        if _mmd_type(o) != "RIGID_BODY" or o.mmd_rigid.type != "0":
            continue
        sp = _ap_side_split(o.mmd_rigid.name_j) or _ap_side_split(re.sub(r"^\d+_", "", o.name))
        if sp is None:
            continue
        pairs.setdefault(sp[0], {})[sp[1]] = o
    n = 0
    for _stem, d in pairs.items():
        a, b = d.get("L"), d.get("R")
        if a is None or b is None:
            continue
        if only is not None and a.name not in only and b.name not in only:
            continue
        if a.mmd_rigid.shape != b.mmd_rigid.shape:
            continue
        sa, sb = list(a.mmd_rigid.size), list(b.mmd_rigid.size)
        if sa == sb:
            continue
        if before is not None:
            ba, bb = before.get(a.name) or sa, before.get(b.name) or sb
            cut = [sa[i] < ba[i] - 1e-7 or sb[i] < bb[i] - 1e-7 for i in range(3)]
        else:
            cut = [True] * 3
        na = [min(sa[i], sb[i]) if cut[i] else sa[i] for i in range(3)]
        nb = [min(sa[i], sb[i]) if cut[i] else sb[i] for i in range(3)]
        if na == sa and nb == sb:
            continue
        ra, rb = _ap_size_ref(a), _ap_size_ref(b)
        try:
            a.mmd_rigid.size = na
            b.mmd_rigid.size = nb
            n += 1
        except Exception:
            pass
        _ap_size_remember(a, ra)
        _ap_size_remember(b, rb)
    return n


_AP_NOCOL_EXTRA_KEY = "mmd_pbe_nocol_extra"     # 作った剛体に付ける印: 個別に足した非衝突グループ（1〜16 の並び）


def _ap_foreign_release(context, objs, others, deep_ratio=0.5):
    """作ったばかりの剛体 objs が「ほかの物理のために置かれた」ボーン追従剛体に埋まっていたら、その剛体は相手と当てない。

    モデルによっては、髪用の大きな腰の剛体のように、特定の物理だけに当てるボーン追従剛体がある
    （その剛体の非衝突グループに、当てたくない物理のグループが入っている。スカートは無視する、など）。
    新しく作った物理は「自分のグループ以外の全部と当たる」設定なので、こういう剛体にも反応して、
    作った時点で外へ押し出されて浮く（ボーンから離れた所に剛体が置かれる）。

    対象にする組は、次の両方に当てはまるもの:
      ・相手が、非衝突グループに物理剛体のあるグループを入れているボーン追従剛体（＝当てる相手を選んである剛体）
      ・新しい剛体が、ボーンの位置のままで、中心か半分以上がその中に入っている（＝この剛体のための相手ではない）
    当てはまった新しい剛体だけ、非衝突グループに相手のグループを足す（押し出さない）。
    ただし、相手と同じグループの物理剛体がすぐそばにあるときは足さない（これまでどおり押し出す）。
    非衝突はグループ単位なので、足すとその物理剛体とも当たらなくなる
    （スカートの付け根の剛体がスカートと同じグループにあるモデルで、鎖がスカートをすり抜けてしまう）。
    モデルにもとからある剛体は書き換えない。埋まっていない剛体は、これまでどおりその相手と当たる
    （鎖の途中は、腰の大きな剛体に支えられたままになる。全部を当てなくすると、支えが無くなって足の剛体に蹴られた）。
    足したグループは剛体に控えて、グループの付け直し（_ap_apply_group）でも残す。
    戻り値: [(新しい剛体, 相手のボーン追従剛体)]"""
    objs = [o for o in objs if _mmd_type(o) == "RIGID_BODY" and o.data is not None and o.mmd_rigid.type != "0"]
    others = [o for o in others if _mmd_type(o) == "RIGID_BODY" and o.data is not None]
    if not objs or not others:
        return []
    # 4.98.0 は、もとからある剛体の側に非衝突グループを足していた。残っていたら元へ戻す
    for st in others:
        try:
            rec = [int(g) for g in (st.get("mmd_pbe_nocol_added") or [])]
            if rec:
                mask = list(st.mmd_rigid.collision_group_mask)
                for g in rec:
                    if 1 <= g <= 16:
                        mask[g - 1] = False
                st.mmd_rigid.collision_group_mask = mask
            if "mmd_pbe_nocol_added" in st:
                del st["mmd_pbe_nocol_added"]
        except Exception:
            pass
    dyn_groups = {int(o.mmd_rigid.collision_group_number) for o in others if o.mmd_rigid.type != "0"}
    # 当てる相手を選んである剛体だけを候補にする（何とでも当たる体の基礎剛体は、これまでどおり「外へ押し出す」）
    cands = []
    for st in others:
        if st.mmd_rigid.type != "0":
            continue
        m = st.mmd_rigid.collision_group_mask
        if any(m[g] for g in dyn_groups):
            cands.append(st)
    if not cands:
        return []
    context.view_layer.update()
    cdata = [(st, _world_aabb(st, st.matrix_world), _world_verts(st, st.matrix_world)) for st in cands]
    cand_groups = {int(st.mmd_rigid.collision_group_number) for st in cands}
    ddata = [(d, int(d.mmd_rigid.collision_group_number), _world_aabb(d, d.matrix_world))
             for d in others if d.mmd_rigid.type != "0" and int(d.mmd_rigid.collision_group_number) in cand_groups]
    out = []
    for o in objs:
        ov = _world_verts(o, o.matrix_world)
        if not ov:
            continue
        oa = _world_aabb(o, o.matrix_world)
        center = o.matrix_world.translation
        # 「すぐそば」の範囲: 自分の大きさの 1/4 だけ広げた箱
        pad = 0.25 * max(oa[1][i] - oa[0][i] for i in range(3))
        ob = (tuple(v - pad for v in oa[0]), tuple(v + pad for v in oa[1]))
        near_dyn = {dg for d, dg, da in ddata if _aabb_overlap(ob, da) and _collides(o, d)}
        add = []
        for st, sa, sv in cdata:
            sg = int(st.mmd_rigid.collision_group_number)
            if not sv or sg in add or sg in near_dyn:
                continue
            if not _collides(o, st) or not _aabb_overlap(oa, sa):
                continue
            if not _gjk_intersect(ov, sv):
                continue
            if not (_ap_point_in_rigid(st, center) or _ap_inside_ratio(ov, st) >= deep_ratio):
                continue            # 浅く触れているだけ: これまでどおり（押し出すか、根元ならそのまま）
            add.append(sg)
            out.append((o, st))
        if add:
            mask = list(o.mmd_rigid.collision_group_mask)
            for sg in add:
                mask[sg] = True
            o.mmd_rigid.collision_group_mask = mask
            o[_AP_NOCOL_EXTRA_KEY] = sorted(g + 1 for g in add)
    return out


def _ap_push_out_of_body(context, objs, body_objs, margin=0.0, max_pass=4,
                         collide_only=True, skip_root=True, deep_ratio=0.5,
                         max_move=0.25):
    """体の基礎剛体にめり込んでいる剛体を、外へ押し出す。

    裾・スカート・アクセサリーのように体と当たる設定の物理は、最初から体の中に
    埋まっていると当たり判定が破綻する。逆に体と当たらない設定のものは
    ボーンの位置のままでよいので、collide_only=True なら
    非衝突グループの組は動かさない（＝当たるか当たらないかで配置を変える）。

    動かした剛体の数を返す。体の基礎剛体は動かさない。"""
    objs = [o for o in objs if _mmd_type(o) == "RIGID_BODY" and o.data is not None
            and o.mmd_rigid.type != "0"]
    body_objs = [o for o in body_objs if _mmd_type(o) == "RIGID_BODY"
                 and o.data is not None]
    if not objs or not body_objs:
        return 0
    anchors = {o.name: o.location.copy() for o in objs}
    leashes = {o.name: _ap_bone_leash(o, max(0.0, max_move)) for o in objs}
    moved = set()
    for _p in range(max(1, max_pass)):
        context.view_layer.update()
        bdata = [(o, _world_aabb(o, o.matrix_world), _world_verts(o, o.matrix_world))
                 for o in body_objs]
        hit = False
        for o in objs:
            ob_a = _world_aabb(o, o.matrix_world)
            ov = _world_verts(o, o.matrix_world)
            if not ov:
                continue
            for bo, ba, bv in bdata:
                if bo is o or not bv:
                    continue
                if collide_only and not _collides(o, bo):
                    continue
                if not _aabb_overlap(ob_a, ba):
                    continue
                if not _gjk_intersect(ov, bv):
                    continue
                # 連鎖の根元(段0)が浅くめり込んでいるのは普通なので動かさない。
                # ほぼ丸ごと埋まっているものだけ押し出す。
                if (skip_root and o.get(_AP_LEVEL_KEY) == 0
                        and _ap_inside_ratio(ov, bo) < deep_ratio):
                    continue
                axis, pen = _ap_min_pen(bo, o, bv, ov)   # bo から o を逃がす向き
                if pen <= 0.0:
                    continue
                # ボーンから離れすぎないところまでで止める
                if _ap_move_clamped(o, axis * (pen + margin),
                                    anchors[o.name], leashes[o.name]) > 1e-6:
                    moved.add(o.name)
                    hit = True
                break
        if not hit:
            break
    context.view_layer.update()
    return len(moved)


_AP_LOC0_KEY = "mmd_pbe_loc0"      # 貫通回避で外へ出す前の位置（ボーンに合わせて置いた位置）


def _ap_loc0(o):
    """外へ出す前の位置（覚えていなければ None）。"""
    try:
        v = o.get(_AP_LOC0_KEY)
        if v is not None and len(v) == 3:
            return Vector((float(v[0]), float(v[1]), float(v[2])))
    except Exception:
        pass
    return None


def _ap_loc0_remember(o, loc):
    if o.get(_AP_LOC0_KEY) is None:
        o[_AP_LOC0_KEY] = [float(loc[0]), float(loc[1]), float(loc[2])]


def _ap_bone_leash(o, ratio):
    """剛体がボーンから離れてよい距離。ボーン長 × ratio（取れなければ自分の大きさ基準）。"""
    try:
        rel = o.constraints.get("mmd_tools_rigid_parent")
        arm = rel.target if rel else None
        bn = rel.subtarget if rel else ""
        if arm is not None and bn and bn in arm.pose.bones:
            pb = arm.pose.bones[bn]
            mw = arm.matrix_world
            L = ((mw @ pb.tail) - (mw @ pb.head)).length
            if L > 1e-5:
                return L * ratio
    except Exception:
        pass
    try:
        return max(o.mmd_rigid.size) * 2.0 * ratio
    except Exception:
        return 0.0


def _ap_move_clamped(o, delta, anchor, leash):
    """剛体を delta だけ動かす。ただし anchor から leash より遠くへは行かせない。
    ボーンから剛体が離れてしまうのを防ぐ。実際に動いた距離を返す。
    leash=0 なら一歩も動かさない。leash=None なら制限なし。"""
    before = o.location.copy()
    target = before + delta
    if leash is not None:
        if leash <= 0.0:
            return 0.0
        off = target - anchor
        if off.length > leash:
            target = anchor + off.normalized() * leash
    o.location = target
    return (target - before).length


def _ap_resolve_penetration(context, objs, margin=0.002, max_pass=8,
                            allow_move=True, allow_shrink=True, min_size=0.004,
                            collide_only=True, skip_root_vs_static=True,
                            keep_ratio=0.5, jointed=None, deep_ratio=0.5,
                            max_move=0.25, body_share=0.3, keep_length=True,
                            body_keep_ratio=None, focus=None, stats=None,
                            body_move=True, frozen=None, keep_depth=False, depth_leash=0.5,
                            push_out=False, push_leash=0.5):
    """剛体同士がポリゴン単位で重ならないよう、位置と大きさを少しずつ直す。

    重なっている組は接触軸方向に離すか細らせる。margin ぶんの隙間を残すので、
    接していても貫通しない。(直した回数, 残った組数) を返す。

    ・大きさは物理剛体と体の基礎剛体の両方を細らせる。体が受け持つ割合が body_share
      （0 なら体はいっさい触らない）。片方が下限に当たったら、残りはもう片方が受け持つ
    ・下限は「最初の大きさ」× keep_ratio（体の基礎剛体は body_keep_ratio）。それ以上は削らない。
      最初の大きさは剛体に覚えさせてあるので、何度実行しても下限は変わらない
    ・body_move=True なら、体の基礎剛体（球・カプセル）は細らせた分だけ位置を反対側へずらす。
      当たっている側の面だけが下がり、反対側の面は元の位置のまま。同じ食い込みを半分の細らせ方で
      直せる。ずらした後の形は必ず元の形の内側に収まるので、別の剛体へ新しく食い込むことはない
    ・球とカプセルどうしのめり込みは式で正確に測り、直す直前に測り直す。
      体の肩に髪が6本重なっていても、先に直した組で足りたぶんは削らない
    ・keep_length=True なら削るのは太さだけ。ボーンに沿った長さは変えない
    ・物理剛体の位置を動かす量は、元の位置から「ボーン長 × max_move」までに制限する
    ・focus を渡すと、少なくとも片方が focus に入っている組だけを直す
    ・frozen（剛体の集合）に入っているものは、大きさも位置も変えない
      （このアドオンで作っていない剛体を勝手に変えないため）
    ・stats（辞書）を渡すと、どれをどれだけ変えたかを入れて返す
    ・keep_depth=True なら、物理剛体は先に動かして直し（ボーン長 × max(max_move, depth_leash) まで）、
      厚み（大きさ）は減らさない。減らすのは、別のグループの剛体 2 つに反対側から挟まれている物理剛体だけ。
      厚みが無いほど貫通しやすいため（ユーザー指示 2026-11-15）
    ・push_out=True なら、物理剛体と体の基礎剛体の組は、物理剛体を体から離れる向きへ動かして直す
      （板は厚みの外向きだけ）。体の基礎剛体は細らせず、動かさない。動かせるのは、ボーンに合わせて置いた位置から
      ボーン長 × max(max_move, push_leash) まで。足りない分だけ物理剛体を細らせる
      （ユーザー指示 2026-11-27「物理を外側に出す」。上限はボーン長の半分）。
      置いた位置は剛体に覚えさせ（_AP_LOC0_KEY）、押すたびに遠くへ行かないようにする"""
    objs = [o for o in objs if _mmd_type(o) == "RIGID_BODY" and o.data is not None]
    if len(objs) < 2:
        return (0, 0)
    frozen = {o.name for o in (frozen or ())}
    size_in, size0 = {}, {}
    for o in objs:
        try:
            size_in[o.name] = list(o.mmd_rigid.size)
        except Exception:
            size_in[o.name] = [0.0, 0.0, 0.0]
        size0[o.name] = _ap_size_ref(o)
    # 最初の大きさの keep_ratio 倍は必ず残す（削りすぎて剛体が消えるのを防ぐ）
    floors = {}
    kr = max(0.0, min(1.0, keep_ratio))
    kb = kr if body_keep_ratio is None else max(0.0, min(1.0, body_keep_ratio))
    for o in objs:
        if o.name in frozen:
            floors[o.name] = list(size_in[o.name])      # 触らない
        else:
            k = kb if o.mmd_rigid.type == "0" else kr
            floors[o.name] = [v * k for v in size0[o.name]]
    # 動かす前の位置（＝ボーンに合わせて置いた位置）と、離れてよい距離
    anchors = {o.name: o.location.copy() for o in objs}
    leashes = {o.name: _ap_bone_leash(o, max(0.0, max_move)) for o in objs}
    if keep_depth:
        leashes = {o.name: _ap_bone_leash(o, max(max(0.0, max_move), depth_leash)) for o in objs}
    if push_out:
        for o in objs:
            if o.mmd_rigid.type == "0" or o.name in frozen:
                continue
            lim = _ap_bone_leash(o, max(max(0.0, max_move), push_leash))
            leashes[o.name] = max(leashes[o.name] or 0.0, lim)
            # 前に外へ出したことがあれば、そのときの元の位置から測る（押すたびに遠くへ行かない）。
            # 覚えた位置が綱より遠いなら、手で動かされたとみなして今の位置を元にする
            a0 = _ap_loc0(o)
            if a0 is not None and (a0 - o.location).length <= lim + 1e-6:
                anchors[o.name] = a0
    sandwiched = set()

    def _outward(o, v):
        # 板の剛体は、外向き（ローカル +Y）の成分だけ動かす。横や内側へは動かさない（ボーンから離れて、布と別の所に行くため）
        if o.mmd_rigid.shape != "BOX":
            return v
        y = o.matrix_world.to_3x3().col[1].normalized()
        k = v.dot(y)
        return y * k if k > 0.0 else Vector((0.0, 0.0, 0.0))
    loc_in = {o.name: o.location.copy() for o in objs}
    fixed = 0
    remain = None
    for _p in range(max(1, max_pass)):
        context.view_layer.update()
        pairs = _ap_pen_pairs(context, objs, collide_only, skip_root_vs_static,
                              jointed, deep_ratio, focus)
        if not pairs:
            remain = 0
            break
        # 深い組から先に直す。浅い組は、深い組で削ったぶんで足りることが多い
        work = []
        for oi, oj, vi, vj in pairs:
            axis, pen, exact = _ap_pair_pen(oi, oj, vi, vj)
            if exact and pen <= 0.0:
                # ポリゴンでは重なっているのに式では離れている（形が式どおりでない）ときは見積もりで直す
                axis, pen = _ap_min_pen(oi, oj, vi, vj)
                exact = False
            if pen > 0.0:
                work.append((pen, oi, oj, vi, vj, exact, axis))
        work.sort(key=lambda w: -w[0])
        if keep_depth:
            # 別のグループの剛体 2 つに、反対側から挟まれている物理剛体（動かしても逃げ場が無い）
            pushes = {}
            for _pen, oi, oj, _vi, _vj, _ex, ax in work:
                if int(oi.mmd_rigid.collision_group_number) == int(oj.mmd_rigid.collision_group_number):
                    continue
                pushes.setdefault(oi.name, []).append(-ax)
                pushes.setdefault(oj.name, []).append(ax)
            for n, axes in pushes.items():
                if any(a.dot(b) < -0.3 for k, a in enumerate(axes) for b in axes[k + 1:]):
                    sandwiched.add(n)
        cut = {}                # この回に、その剛体をすでに細らせた量
        off = {}                # この回に、その剛体を動かした量（ワールド）
        progressed = False

        def give(o, amount, away):
            """o の表面を away の向きへ amount だけ下げる。実際に下がった量を返す。"""
            if amount <= 1e-9 or o.name in frozen:
                return 0.0
            if keep_depth and o.mmd_rigid.type != "0" and o.name not in sandwiched:
                return 0.0          # 挟まれていない物理剛体は、厚みを減らさない（動かして直す）
            fl = floors.get(o.name)
            if (body_move and o.mmd_rigid.type == "0"
                    and o.mmd_rigid.shape in ("SPHERE", "CAPSULE")):
                # 体の基礎剛体: 半分だけ細らせ、同じ量だけ反対側へずらす
                d = _ap_shrink_rigid(o, amount * 0.5, min_size, fl, keep_length)
                if d <= 0.0:
                    return 0.0
                o.location = o.location + _ap_world_delta_to_loc(o, away * d)
                off[o.name] = off.get(o.name, Vector((0.0, 0.0, 0.0))) + away * d
                cut[o.name] = cut.get(o.name, 0.0) + d
                return d * 2.0
            d = _ap_shrink_rigid(o, amount, min_size, fl, keep_length)
            if d > 0.0:
                cut[o.name] = cut.get(o.name, 0.0) + d
            return d

        for _pen0, oi, oj, vi, vj, exact, axis in work:
            if exact:
                # いまの大きさと位置で測り直す（先に直した組のぶんが効いている）
                axis, pen, _e = _ap_pair_pen(oi, oj, vi, vj, off)
                depth = pen + margin
            else:
                depth = _pen0 + margin - cut.get(oi.name, 0.0) - cut.get(oj.name, 0.0)
            if depth <= 1e-6:
                continue        # ほかの組で直したぶんで、もう足りている
            done = 0.0
            mi = oi.mmd_rigid.type != "0"
            mj_ = oj.mmd_rigid.type != "0"
            if push_out and allow_move and mi != mj_:
                # 物理剛体と体の基礎剛体: 物理剛体だけを体から離れる向きへ出す。体は変えない
                o, sign = (oi, -1.0) if mi else (oj, 1.0)
                ob, vo, vb = (oj, vi, vj) if mi else (oi, vj, vi)
                pushed_now = 0.0
                need = depth
                if o.name not in frozen:
                    before = o.location.copy()
                    zero = Vector((0.0, 0.0, 0.0))
                    if o.mmd_rigid.shape == "BOX":
                        # 板は厚みの外向き（ローカル +Y）にだけ動かす。体の剛体より +Y 側へ出きるまで（隙間つき）。
                        # 体が板の外側（+Y 側）にあるときは、外へ出すと体を突き抜けるので動かさない（細らせて直す）
                        y = o.matrix_world.to_3x3().col[1].normalized()
                        oc = o.matrix_world.translation + off.get(o.name, zero)
                        bc = ob.matrix_world.translation + off.get(ob.name, zero)
                        if (bc - oc).dot(y) < 0.0:
                            a_min = _gjk_support(vo, -y).dot(y) + off.get(o.name, zero).dot(y)
                            b_max = _gjk_support(vb, y).dot(y) + off.get(ob.name, zero).dot(y)
                            need = b_max - a_min + margin
                            if need > 1e-6:
                                pushed_now = _ap_move_clamped(o, y * need, anchors[o.name], leashes[o.name])
                            else:
                                need = 0.0
                    else:
                        pushed_now = _ap_move_clamped(o, axis * (depth * sign), anchors[o.name], leashes[o.name])
                    if pushed_now > 1e-9:
                        _ap_loc0_remember(o, anchors[o.name])
                        off[o.name] = off.get(o.name, zero) + (o.location - before)
                if need <= 1e-6 or pushed_now >= need - 1e-6:
                    progressed = progressed or pushed_now > 1e-9
                    fixed += 1
                    continue
                if pushed_now > 1e-9:
                    progressed = True
                # 足りない分は、物理剛体を細らせる（体は細らせない）
                rest = depth if pushed_now <= 1e-9 else max(0.0, depth * (1.0 - pushed_now / need))
                g = give(o, rest, (-axis) if mi else axis) if allow_shrink else 0.0
                if g > 1e-7:
                    progressed = True
                fixed += 1
                continue
            if keep_depth and allow_move:
                # 先に物理剛体を動かして直す（厚みを保つ）
                share = depth * (0.5 if (mi and mj_) else 1.0)
                for o, sign, ok in ((oi, -1.0, mi), (oj, 1.0, mj_)):
                    if not ok or o.name in frozen:
                        continue
                    before = o.location.copy()
                    done += _ap_move_clamped(o, _outward(o, axis * (share * sign)), anchors[o.name], leashes[o.name])
                    off[o.name] = off.get(o.name, Vector((0.0, 0.0, 0.0))) + (o.location - before)
                if done >= depth - 1e-6:
                    progressed = True
                    fixed += 1
                    continue
                depth -= done
                moved_part = done
            else:
                moved_part = 0.0
            if allow_shrink:
                if mi == mj_:
                    si = sj = 0.5
                elif mi:
                    si, sj = 1.0 - body_share, body_share
                else:
                    si, sj = body_share, 1.0 - body_share
                if keep_depth and mi != mj_:
                    # 挟まれた物理剛体が先に全部を受け持つ。体は、物理剛体が下限に当たった残りだけ
                    # （体の基礎剛体を細くすると、足のメッシュが剛体の外へはみ出して布を突き抜けて見える）
                    si, sj = (1.0, 0.0) if mi else (0.0, 1.0)
                gi = give(oi, depth * si, -axis)
                gj = give(oj, depth * sj, axis)
                # 片方が下限で止まったら、残りをもう片方が受け持つ。
                # 体を調整しない設定（body_share=0）のときは、体へは回さない。
                if gi + gj < depth - 1e-6 and (mi == mj_ or body_share > 0.0):
                    gi += give(oi, depth - gi - gj, -axis)
                    if gi + gj < depth - 1e-6:
                        gj += give(oj, depth - gi - gj, axis)
                done = gi + gj
            # 残りは位置で稼ぐ。動かすのは物理剛体だけ、かつボーンの綱の範囲で。
            if allow_move and done < depth - 1e-6:
                rest = depth - done
                share = rest * (0.5 if (mi and mj_) else 1.0)
                for o, sign, ok in ((oi, -1.0, mi), (oj, 1.0, mj_)):
                    if not ok or o.name in frozen:
                        continue
                    before = o.location.copy()
                    done += _ap_move_clamped(o, axis * (share * sign),
                                             anchors[o.name], leashes[o.name])
                    off[o.name] = off.get(o.name, Vector((0.0, 0.0, 0.0))) + (o.location - before)
            done += moved_part
            if done > 1e-7:
                progressed = True
            fixed += 1
        if not progressed:
            break               # どれも下限まで来ていて、これ以上は直せない
    left = []
    if remain is None:
        context.view_layer.update()
        left = _ap_pen_pairs(context, objs, collide_only, skip_root_vs_static,
                             jointed, deep_ratio, focus)
        remain = len(left)
    for o in objs:
        _ap_size_remember(o, size0[o.name])
    if stats is not None:
        body, phys, moved = [], [], []
        for o in objs:
            try:
                s1 = list(o.mmd_rigid.size)
            except Exception:
                continue
            d = (o.location - loc_in[o.name]).length
            if d > 1e-6 and o.mmd_rigid.type == "0":
                moved.append((o.name, d))
            s0 = size_in.get(o.name) or s1
            ratios = [s1[i] / s0[i] for i in range(3) if s0[i] > 1e-9 and s1[i] < s0[i] - 1e-7]
            if not ratios:
                continue
            (body if o.mmd_rigid.type == "0" else phys).append((o.name, min(ratios)))
        stats["body"] = body
        stats["phys"] = phys
        stats["body_moved"] = moved
        stats["pushed"] = [(o.name, (o.location - loc_in[o.name]).length) for o in objs
                           if o.mmd_rigid.type != "0" and (o.location - loc_in[o.name]).length > 1e-6]
        stats["size0"] = size_in
        stats["left"] = [(a.name, b.name) for a, b, _va, _vb in left]
    return (fixed, remain)


# ---------------------------------------------------------------------
# 体の基礎剛体の型紙
#   (ボーン名候補, 形状, 太さ倍率)。{S} は 左/右 に差し替えて使う。
# ---------------------------------------------------------------------
# ---------------------------------------------------------------------
# 体の基礎剛体の型紙
#   (ボーン名候補, 形状, 太さ倍率, 長軸の向き)。{S} は 左/右 に差し替えて使う。
#   向き "BONE"=ボーンに沿わせる / "WORLD_X"=左右方向に寝かせる。
#
#   セットアップ済みモデル6体（剛体2156個）を測った結果に合わせてある:
#     ・BOX はほとんど使われない。胴体も含めてカプセルが基本
#       （上半身100% / 下半身95% / 首・ひじ・足・ひざ・足首100%がカプセル）
#     ・上半身2(10/19)・下半身(15/21) はカプセルを左右に寝かせる作りが多数派。
#       胴は縦に細長くないので、横向きの方が体型に沿う
#     ・頭は球が最多（残りは縦カプセル）
# ---------------------------------------------------------------------
#   太さ倍率・長さ倍率は、セットアップ済みモデルの剛体を
#   「同じ軸で測ったメッシュ半径p90 / メッシュの軸方向の広がり」と突き合わせた実測値。
#   部位ごとにかなり違う（頭0.41〜ひじ1.35）ので一律倍率では合わない。
# 胴まわりの作り方。手付けモデル（らぎーぶっち）の実測に合わせてある。
#   上半身2 … 横向きカプセル1本（胸の高さに1本だけ）
#   上半身  … ボーンに沿った左右ペア（胸〜腹を左右2本で覆う）
#   下半身  … 横向きカプセル2本を縦に積む（上がお尻、下がスカートの受け）
# 下の段ほど大きく（上の段の頂点も含めて）測る胴。下半身の下段は股の高さに
# なり、その輪切りだけだと太ももに挟まれた細い1本になる。手置きの腰は
# お尻ぜんたいを包む、上の段より大きな1本（r1.45・幅4.3、上段は r1.28・幅3.8）。
_AP_TORSO_GROW = {"下半身"}

_AP_TORSO_STYLE = {
    # ボーン名: (様式, 段数, ボーンのどこまで使うか)
    #   上半身2 … 胸の高さに横向きカプセル1本（ボーン全体を使うと半径が
    #             首まで届く大きさになり、胴の長さが0に潰れる）
    #   上半身  … ボーンに沿った左右ペア1組
    #   下半身  … 腰の上側だけに横向きカプセル2本。下の1本がスカートの受け。
    #             ボーン全体に広げると2本目が股の位置に落ちて、
    #             太ももに挟まれた細いカプセルになってしまう。
    #   参考（モデル C の手置き）: 腰 z11.7 r1.45 / 下半身 z12.6 r1.28 / 上半身 z13.8 r1.08 /
    #   上半身1 z15.8 r1.0 と、横向きカプセルを下から上へ積んである。
    #   太さはどれも体の奥行きの半分＋1割ほどで、幅は 胴の長さ＋2r が体の幅。
    #   上半身2 は高さ3.4（奥行き2.7より高い）なので2段。
    "上半身2": ("SIDEWAYS", 2, 0.80),
    "上半身２": ("SIDEWAYS", 2, 0.80),
    "上半身1": ("SIDEWAYS", 1, 1.0),
    "上半身１": ("SIDEWAYS", 1, 1.0),
    "上半身": ("SIDEWAYS", 1, 1.0),
    "下半身": ("SIDEWAYS", 2, 1.0),
}


def _ap_torso_style(name, default_rows=1):
    """ボーン名から胴の作り方 (様式, 段数, 使う範囲) を返す。既定は左右ペア。"""
    v = _AP_TORSO_STYLE.get(name)
    if v is not None:
        return v
    return ("PAIR", default_rows, 1.0)


def _ap_guard_rows(verts, ztop, zbot, hint=1.2, lo=1, hi=16):
    """ガードを何段に切るかを体の厚みから決める。

    横向きカプセルの断面は「円」なので、段が厚みより高いと段の上下の角が
    円からはみ出す。3段で身長の1/3を覆おうとすると体の4割が外に出た。
    段の高さを体の厚みと同じくらいにすれば、円でもほぼ覆える。"""
    rng = abs(ztop - zbot)
    if rng < 1e-6 or not verts:
        return lo
    ys = sorted(v.y for v in verts)
    cy = (ys[0] + ys[-1]) * 0.5
    depth = _ap_percentile(sorted(abs(v.y - cy) for v in verts), 0.9)
    step = max(1e-3, depth * hint)
    return max(lo, min(hi, int(rng / step + 0.999)))


def _ap_sideways_bands(verts, p0, p1, rows=1, radius_q=0.92, scale=1.0,
                       span=1.0, min_r=0.005, enclose=False, margin=0.0, q=1.0,
                       grow_down=False):
    """胴を縦に rows 段へ切り、段ごとに「横向きカプセル」の寸法を返す。

    [(中心, 半径, 胴の長さ)]。長さは左右方向＝体の幅、太さが体の厚みと高さ。
    span はボーンのどこまで使うか（0.48 なら頭側から 48% まで）。

    手付けモデルの下半身は、お尻の高さと その少し下に横向きカプセルが
    2本積んである。下の1本がスカートの受けで、これが無いと腰の段差が出ない。"""
    axis = Vector(p1) - Vector(p0)
    blen = axis.length
    if blen < 1e-6 or not verts:
        return []
    z = axis.normalized()
    o0 = Vector(p0)
    rows = max(1, int(rows))
    # ボーンが短くてもメッシュが下へ続いていることがある（参考のモデルの
    # 下半身はボーン長 0.64 なのに腰まわりは 2 以上ある）。
    # ボーン長とメッシュの広がりの大きいほうを基準にする。
    ts = sorted((v - o0).dot(z) for v in verts)
    # ただしボーン長の1.6倍まで。参考のモデルの下半身（ボーン0.64・メッシュ2以上）で
    # メッシュいっぱいに段を切ると、2段目が股の位置に落ちて太ももに挟まれた
    # 細いカプセルになる。モデル C（ボーン1.59・メッシュ1.56）では影響しない。
    reach = max(blen, min(_ap_percentile(ts, 0.95), blen * 1.6))
    use = reach * max(0.05, min(1.0, span))
    step = use / rows
    out = []
    for i in range(rows):
        lo, hi = step * i, step * (i + 1)
        cz = (lo + hi) * 0.5
        if grow_down:
            # その段より上の段の頂点も含める（ボーンの頭より上は含めない。
            # 下半身のウェイトは腰のベルトまで塗られていて、入れると幅が倍になる）
            sl = [v for v in verts if 0.0 <= (v - o0).dot(z) < hi]
        else:
            sl = [v for v in verts if lo <= (v - o0).dot(z) < hi]
        if len(sl) < 8:
            sl = [v for v in verts if (v - o0).dot(z) < use] or list(verts)
        c = o0 + z * cz
        # 断面の中心は左右0・前後はメッシュの真ん中に合わせる
        ys = sorted((v - c).dot(Vector((0.0, 1.0, 0.0))) for v in sl)
        cy = _ap_trim_mid(ys, q if enclose else 1.0) if ys else 0.0
        mid = Vector((0.0, c.y + cy, c.z))
        # 太さ＝左右軸まわりの距離、長さ＝左右方向の広がり
        if enclose:
            # ケージ：太さは「その段の奥行きの半分」＋余裕。
            # 段の高さまで含めた距離で測ると、段が高いほど前後へ膨らんで
            # 体から浮く（上半身2 を1段で測ると r1.85、奥行きの半分は1.35）。
            # 手置きの参考はどれも奥行きの半分＋1割。段の高さの半分は下限にして、
            # 少なくとも段の上下の中央線は円に入るようにする。
            # 丸い端のぶんを差し引かないと、x がいちばん外の頂点が球から外れる。
            # 包む割合 q（ケージの分位）。1.0 なら全頂点。モデル C の上半身は
            # ベルトの小物やコートの脇が胴のウェイトに乗っていて、全部包むと
            # 奥行き2.8・幅6.0 になる（手置きは 2.2・3.1 ＝ 9割分位の寸法）。
            dd = [((((v.y - mid.y) ** 2 + (v.z - mid.z) ** 2) ** 0.5),
                   abs(v.x - mid.x)) for v in sl]
            half_d = _ap_percentile([abs(v.y - mid.y) for v in sl], q)
            r = max(min_r, half_d * scale * (1.0 + margin),
                    (hi - lo) * 0.5 * scale)
            need = [max(0.0, x * scale - (max(0.0, r * r - d * d)) ** 0.5)
                    for d, x in dd]
            half = _ap_percentile(need, q)
            h = max(0.0, half * 2.0)
        else:
            rs = sorted(((v.y - mid.y) ** 2 + (v.z - mid.z) ** 2) ** 0.5
                        for v in sl)
            xs = sorted(abs(v.x - mid.x) for v in sl)
            r = max(min_r, _ap_percentile(rs, radius_q) * scale)
            half = _ap_percentile(xs, radius_q) * scale
            r, h = _ap_keep_cylinder(r, max(0.0, (half - r) * 2.0))
        out.append((mid, r, h))
    return out


# 物理候補から外す名前（ヘルパー・表情・指など、揺れ物理を付けないもの）
_AP_NONPHYS_RE = re.compile(
    r"(先$|ＩＫ|IK|捩|_dummy_|_shadow_|親$|センター|ｾﾝﾀｰ|グルーブ|全ての親|"
    r"キャンセル|[PC]_[LR]$|[PC]$|D_[LR]$|D$|\+_[LR]$|\+$|"
    r"指|舌|^腰$|目|眉|瞼|まぶた|口|歯|頬|顎|あご|つま先|足先|手先|操作中心|仮面)")


def _ap_phys_bone_segments(arm, body_alias, meshes=None, extra=()):
    """物理が付く（付きそうな）ボーンの区間 [(名前, head, tail)] を返す。

    体の基礎剛体を作るとき、これらのボーンを飲み込まないようにするための一覧。
    ・体の部位ボーンとその別名は除く
    ・IK/捩/キャンセル/肩P などのヘルパー、指・舌・表情ボーンは除く
    ・ウェイトの乗っていないボーンは除く（剛体を付けても意味が無い）
    ・extra（すでに物理剛体が付いているボーン名）は無条件で含める"""
    vg = set()
    for mo in meshes or ():
        try:
            vg |= {v.name for v in mo.vertex_groups}
        except Exception:
            pass
    extra = set(extra or ())
    amw = arm.matrix_world
    out = []
    for pb in arm.pose.bones:
        n = pb.name
        if getattr(pb, "is_mmd_shadow_bone", False) or n in body_alias:
            continue
        if n not in extra:
            if vg and n not in vg:
                continue
            if _AP_NONPHYS_RE.search(n):
                continue
        h, t = amw @ pb.head, amw @ pb.tail
        if (t - h).length < 1e-6:
            continue
        out.append((n, h, t))
    return out


def _ap_eval_mesh(mo):
    """メッシュオブジェクトの (評価済みメッシュ, ワールド行列) を返す。取れなければ元のメッシュ。

    体や布の頂点を読む所は、必ずこれを通す。ミラーモディファイアで反対側を作っているメッシュは、
    元メッシュに片側の頂点しか無い。元メッシュを読むと、基礎剛体の避け方や布ガードが片側にしか効かない
    （モデル H: 体メッシュがミラーで、右足に布ガードがひとつも当たらなかった。4.176.0）。
    アーマチュアも効いた状態＝ポーズ空間になるが、ボーン位置も PoseBone（ポーズ空間）で取るのでそろう。"""
    try:
        ev = mo.evaluated_get(bpy.context.evaluated_depsgraph_get())
        if ev is not None and getattr(ev, "data", None) is not None and hasattr(ev.data, "vertices"):
            return ev.data, ev.matrix_world
    except Exception:
        pass
    return mo.data, mo.matrix_world


def _ap_phys_mesh_points(arm, meshes, phys_names, min_weight=0.5, evaluated=True):
    """物理が設定されている（設定される）メッシュの頂点を、ワールド座標の numpy 配列で返す。
    物理ボーン（phys_names）のウェイトの合計が min_weight 以上の頂点。無ければ None。

    evaluated=True では評価済みメッシュ（モディファイア適用後）を見る。
    ミラーモディファイアで反対側を作っているメッシュは、元メッシュに片側の頂点しか無い。
    元メッシュだけを見ると、片側の足だけが「物理のあるメッシュに触れている」ことになり、
    左右で違う太さ・位置の基礎剛体ができる（モデル Hの靴ひも。左足だけ半分の太さになった）。
    基礎剛体の寸法を測る _ap_collect_weighted と同じ見方にそろえる。"""
    try:
        import numpy as np
    except Exception:
        return None
    phys_names = set(phys_names)
    deps = None
    if evaluated:
        try:
            deps = bpy.context.evaluated_depsgraph_get()
        except Exception:
            deps = None
    pts = []
    for mo in meshes or ():
        try:
            idx = {g.index for g in mo.vertex_groups if g.name in phys_names}
        except Exception:
            continue
        if not idx:
            continue
        me, M = mo.data, mo.matrix_world
        if deps is not None:
            try:
                ev = mo.evaluated_get(deps)
                if ev is not None and getattr(ev, "data", None) is not None \
                        and hasattr(ev.data, "vertices"):
                    me, M = ev.data, ev.matrix_world
            except Exception:
                pass
        for v in me.vertices:
            w = 0.0
            for g in v.groups:
                if g.group in idx:
                    w += g.weight
            if w >= min_weight:
                p = M @ v.co
                pts.append((p.x, p.y, p.z))
    if not pts:
        return None
    return np.array(pts, dtype="f8")


def _ap_body_avoid_phys(rigids, P, clear, keep=0.35):
    """体の基礎剛体（球・カプセル）を、物理のあるメッシュの頂点 P から clear 以上離れるように、細くして位置を寄せる。

    方針（ユーザー指示 2026-11-15）: 基礎剛体は、物理が設定されているメッシュに触れない配置にする。
    太ももに沿う前垂れのように、布が体のすぐ外にあるとき、体のメッシュを包む太さの基礎剛体は布の剛体と必ず重なる。
    一律に細くすると、布の無い側まで痩せて体がはみ出すので、布のある側の面だけが下がるように、
    軸と直角の向きへ中心を寄せながら、入れられるいちばん太い半径を探す（寄せた後の形は、元の形の内側に収まる）。
    長さと向きは変えない。半径は元の keep 倍より細くはしない（そこまで細くしても離せなければ、離せなかった数に入れる）。
    戻り値: dict(changed=変えた数, short=離しきれなかった数, min_ratio=いちばん細くした割合)"""
    res = dict(changed=0, short=0, min_ratio=1.0)
    if P is None or not len(P):
        return res
    try:
        import numpy as np
    except Exception:
        return res

    def seg_dist(c, z, h):
        # 点群 P から、中心 c・向き z・半分の長さ h の線分までの距離と、線分上のいちばん近い点
        rel = P - c
        t = np.clip(rel @ z, -h, h)
        near = c + t[:, None] * z
        d = np.linalg.norm(P - near, axis=1)
        return d, near

    for o in rigids:
        try:
            shape = o.mmd_rigid.shape
            if shape not in ("SPHERE", "CAPSULE"):
                continue
            sz = list(o.mmd_rigid.size)
            r0 = float(sz[0])
            h = float(sz[1]) * 0.5 if shape == "CAPSULE" else 0.0
            M = o.matrix_world
            c0 = np.array(M.translation, dtype="f8")
            zv = M.to_3x3().col[2].normalized()
            z = np.array(zv, dtype="f8")
        except Exception:
            continue
        if r0 <= 1e-6:
            continue
        d, near = seg_dist(c0, z, h)
        if float(d.min()) >= r0 + clear:
            continue                    # もう離れている
        # 関係のある点だけに絞る（元の形の外 clear の 3 倍より遠い点は、どう寄せても当たらない）
        sel = d < r0 + clear * 3.0 + 1e-9
        Pn = P[sel]

        def radius_at(off):
            rel = Pn - (c0 + off)
            t = np.clip(rel @ z, -h, h)
            nearp = (c0 + off) + t[:, None] * z
            vec = Pn - nearp
            dd = np.linalg.norm(vec, axis=1)
            k = int(dd.argmin())
            return min(r0 - float(np.linalg.norm(off)), float(dd[k]) - clear), vec[k], float(dd[k])
        off = np.zeros(3)
        r, vec, dmin = radius_at(off)
        step = r0 * 0.04
        for _ in range(60):
            if dmin < 1e-9:
                break
            # いちばん近い点から離れる向き（軸と直角）へ寄せる
            away = -vec / dmin
            away = away - z * float(away @ z)
            n = float(np.linalg.norm(away))
            if n < 1e-9:
                break
            cand = off + away / n * step
            if float(np.linalg.norm(cand)) > r0 * 0.6:
                step *= 0.5
                if step < r0 * 0.002:
                    break
                continue
            r2, vec2, dmin2 = radius_at(cand)
            if r2 > r + 1e-7:
                off, r, vec, dmin = cand, r2, vec2, dmin2
            else:
                step *= 0.5
                if step < r0 * 0.002:
                    break
        if r < r0 * keep:
            r = r0 * keep
            res["short"] += 1
        if r >= r0 - 1e-6 and float(np.linalg.norm(off)) < 1e-6:
            continue
        sz[0] = r
        try:
            o.mmd_rigid.size = sz
            if float(np.linalg.norm(off)) > 1e-9:
                o.location = o.location + _ap_world_delta_to_loc(o, Vector((off[0], off[1], off[2])))
            _ap_size_remember(o, list(sz))      # これを「最初の大きさ」にする（あとの調整の基準）
        except Exception:
            continue
        res["changed"] += 1
        res["min_ratio"] = min(res["min_ratio"], r / r0)
    return res


def _ap_rigid_surface_points(o, n=6):
    """剛体の表面の点（ワールド座標の numpy 配列）。箱は各面を n×n の格子で、球・カプセルは剛体メッシュの頂点。
    箱の角だけだと、丸い基礎剛体が面の真ん中に食い込んでいても見逃すため。"""
    import numpy as np
    M = o.matrix_world
    if o.mmd_rigid.shape == "BOX":
        sx, sy, sz = o.mmd_rigid.size
        g = np.linspace(-1.0, 1.0, n)
        a, b = np.meshgrid(g, g)
        a, b = a.ravel(), b.ravel()
        one = np.ones_like(a)
        loc = np.concatenate([
            np.stack([one * s, a, b], axis=1) for s in (-1.0, 1.0)] + [
            np.stack([a, one * s, b], axis=1) for s in (-1.0, 1.0)] + [
            np.stack([a, b, one * s], axis=1) for s in (-1.0, 1.0)]) * np.array([sx, sy, sz])
        R = np.array([[M[r][c] for c in range(3)] for r in range(3)], dtype="f8")
        t = np.array([M[0][3], M[1][3], M[2][3]], dtype="f8")
        return loc @ R.T + t
    return np.array([list(M @ v.co) for v in o.data.vertices], dtype="f8")


def _ap_gap_of_points(P, o, bases):
    """点群 P（剛体 o の表面）から、o と当たる設定の基礎剛体（球・カプセル）の表面までの、いちばん近い距離。無ければ None。"""
    import numpy as np
    go = int(o.mmd_rigid.collision_group_number)
    best = None
    for b in bases:
        if b is o or b.mmd_rigid.shape not in ("SPHERE", "CAPSULE"):
            continue
        gb = int(b.mmd_rigid.collision_group_number)
        if o.mmd_rigid.collision_group_mask[gb] or b.mmd_rigid.collision_group_mask[go]:
            continue
        M = b.matrix_world
        c = np.array(M.translation, dtype="f8")
        z = np.array(M.to_3x3().col[2].normalized(), dtype="f8")
        r = float(b.mmd_rigid.size[0])
        h = float(b.mmd_rigid.size[1]) * 0.5 if b.mmd_rigid.shape == "CAPSULE" else 0.0
        rel = P - c
        t = np.clip(rel @ z, -h, h)
        d = float(np.linalg.norm(rel - t[:, None] * z, axis=1).min()) - r
        if best is None or d < best:
            best = d
    return best


def _ap_rigid_sdf_fn(objs):
    """剛体（箱・球・カプセル）の集まりについて、点群 C（n×3）からいちばん近い剛体までの符号付き距離（中は負）を返す関数を作る。"""
    import numpy as np
    items = []
    for o in objs:
        M = o.matrix_world
        R = np.array([[M[r][c] for c in range(3)] for r in range(3)], dtype="f8")
        n = np.linalg.norm(R, axis=0)
        R = R / np.where(n > 1e-9, n, 1.0)
        t = np.array([M[0][3], M[1][3], M[2][3]], dtype="f8")
        items.append((o.mmd_rigid.shape, [float(v) for v in o.mmd_rigid.size], R, t))

    def sdf(C):
        C = np.atleast_2d(np.asarray(C, dtype="f8"))
        best = np.full(len(C), np.inf)
        for shp, sz, R, t in items:
            q = (C - t) @ R                     # 剛体のローカル座標
            if shp == "BOX":
                d = np.abs(q) - np.array(sz[:3])
                out = np.linalg.norm(np.maximum(d, 0.0), axis=1)
                ins = np.minimum(d.max(axis=1), 0.0)
                v = out + ins
            elif shp == "CAPSULE":
                h = sz[1] * 0.5
                z = np.clip(q[:, 2], -h, h)
                v = np.sqrt(q[:, 0] ** 2 + q[:, 1] ** 2 + (q[:, 2] - z) ** 2) - sz[0]
            else:
                v = np.linalg.norm(q, axis=1) - sz[0]
            best = np.minimum(best, v)
        return best
    return sdf


# 上限つきのとき、区間×向きの分け方をどう選ぶか（"K": 向きの数を優先、"N": 個数を優先）
_AP_COVER_CAP_POLICY = ["K"]


def _ap_guard_cover_bands(arm, meshes, body_alias, skip_names, cloth, reach, band_len, scale=1.0, sectors=4,
                          max_per_bone=0, far=0.0, body_rigids=None, body_tol=0.0):
    """布の当たる所を覆う布ガードの並び [(部位ボーン名, 中心, 基底, 半径, 胴の長さ)] を返す（布を避ける前の大きさ）。

    ユーザーの方針（2026-11-15）: 肌どうし・布どうしのメッシュが貫通しない、そのうえで剛体も重ならないように作る。
    体の基礎剛体はボーン 1 本に太いカプセル 1 本なので、布を避けて細くすると、布の近くの肌が剛体の外へはみ出し、
    剛体が当たる前に肌が布を突き抜ける。そこで、布の近くだけ、ボーンに沿った短い区間（band_len）ごとに、
    その区間の肌をぜんぶ包むカプセルを置く。布の剛体に当たる側だけを下げるのは、呼び出した側（_ap_body_avoid_phys）。
      ・肌は、体の部位ボーン（body_alias）のウェイトが 0.5 以上で、物理ボーン（skip_names）のウェイトが付いていない頂点
      ・区間は、布の剛体の面から reach 以内の肌がある区間だけ。区間の中の肌は（布から遠い側も）ぜんぶ包む
      ・太さは肌の外側ぴったり（scale 倍）。中心は断面の範囲の中央
      ・区間をさらに周りの向きで sectors 個に分け、向きごとに 1 本ずつ置く。1 本で包むと、布に当たる前側を下げたとき
        横や後ろまで一緒に細くなり、そこから肌が出る（モデル A の前垂れの横で 0.3）。向きごとなら、下がるのは布の側の 1 本だけ
      ・max_per_bone（数、または {部位ボーン名: 数}）が 1 以上なら、1 ボーンのガードをその数までにする（ユーザー指示 2026-11-16: 5 個まで）。
        布の近くの区間だけに範囲を絞り、その範囲を「区間の数 × 向きの数」が上限に収まるいちばん細かい分け方で区切る。
        向きの数を先に確保する（1 本で一周を包むと、布の側を下げたとき横や後ろまで細くなるため）
      ・far が 0 より大きければ、部位のボーン（根元〜先の線分）から far より遠い頂点は使わない。
        頭のウェイトだけで付いた三つ編みや髪飾りは、頭から遠く離れた腰の高さまで垂れていて、
        そこを「頭のガード」で包んでも体は守れない（モデル A: 頭から 11 離れた所に、後ろ裾ガード_頭1 ができた）
      ・body_rigids（体の基礎剛体）と body_tol（距離）があれば、その部位の基礎剛体の面から body_tol より外にある頂点は使わない。
        物理の無い小物（腰から下がる飾り、背中のリボン、三つ編み）は、体の部位ボーンに 100% で付いているので、
        ウェイトだけでは肌と見分けられない（モデル A: 腰の飾りを包んで、体の横 2.6 の所に長さ 10 の「後ろ裾ガード_下半身4」ができた。
        ユーザー指摘 2026-11-19「意味不明な位置に剛体を置かない。イメージは参考のモデル」）。
        参考のモデルのガードは、どれも体の基礎剛体に重なる位置（胴の中心線の上と、太ももの付け根）にある。
        基礎剛体の無い部位は、これまでどおり far だけで絞る"""
    import numpy as np
    if not cloth or not meshes:
        return []
    rev = {}
    for nm, al in body_alias.items():
        for a in al:
            rev.setdefault(a, nm)
    body_sdf = {}
    if body_rigids and body_tol > 0.0:
        _bb = {}
        for o in body_rigids:
            _nm = rev.get(o.mmd_rigid.bone, o.mmd_rigid.bone)
            _bb.setdefault(_nm, []).append(o)
        body_sdf = {k: _ap_rigid_sdf_fn(v) for k, v in _bb.items()}
    skip_names = set(skip_names)
    by = {}
    for mo in meshes:
        gb = {vg.index: rev[vg.name] for vg in mo.vertex_groups if vg.name in rev}
        gs = {vg.index for vg in mo.vertex_groups if vg.name in skip_names}
        if not gb:
            continue
        me, M = _ap_eval_mesh(mo)
        for v in me.vertices:
            w = {}
            bad = False
            for g in v.groups:
                if g.group in gs and g.weight > 0.01:
                    bad = True
                    break
                nm = gb.get(g.group)
                if nm is not None:
                    w[nm] = w.get(nm, 0.0) + g.weight
            if bad or not w:
                continue
            nm, wv = max(w.items(), key=lambda kv: kv[1])
            if wv < 0.5:
                continue
            p = M @ v.co
            by.setdefault(nm, []).append((p.x, p.y, p.z))
    sdf = _ap_rigid_sdf_fn(cloth)
    out = []
    for nm, pts in by.items():
        pb = arm.pose.bones.get(nm)
        if pb is None or len(pts) < 8:
            continue
        P = np.array(pts, dtype="f8")
        if nm in body_sdf:
            P = P[body_sdf[nm](P) <= body_tol]
            if len(P) < 8:
                continue
        D = sdf(P)
        if float(D.min()) > reach:
            continue
        a = np.array(arm.matrix_world @ pb.head, dtype="f8")
        b = np.array(_ap_bone_tail(arm, pb), dtype="f8")
        ax = b - a
        L = float(np.linalg.norm(ax))
        if L < 1e-6:
            continue
        z = ax / L
        basis = _ap_frame_from_dir(Vector((z[0], z[1], z[2])))
        xa = np.array(basis.col[0], dtype="f8")
        ya = np.array(basis.col[1], dtype="f8")
        if far > 0.0:
            _tt = np.clip((P - a) @ z, 0.0, L)
            _keep = np.linalg.norm(P - (a + np.outer(_tt, z)), axis=1) <= far
            P, D = P[_keep], D[_keep]
            if len(P) < 8 or float(D.min()) > reach:
                continue
        t = (P - a) @ z
        lo, hi = float(t.min()), float(t.max())
        n0 = max(1, int(round((hi - lo) / max(band_len, 1e-6))))
        k0 = max(1, int(sectors))

        _bs = body_sdf.get(nm)

        def cells(lo, hi, n, k):
            """[lo, hi] を n 区間 × k 向きに区切り、布の近くの肌がある所だけのガードを返す。"""
            res = []
            step = (hi - lo) / n
            for i in range(n):
                t0, t1 = lo + step * i, lo + step * (i + 1)
                m = (t >= t0 - 1e-9) & (t <= t1 + 1e-9)
                if int(m.sum()) < 8 or float(D[m].min()) > reach:
                    continue
                Q = P[m]
                Dm = D[m]
                u = (Q - a) @ xa
                w = (Q - a) @ ya
                cu0 = (float(u.min()) + float(u.max())) * 0.5
                cw0 = (float(w.min()) + float(w.max())) * 0.5
                ang = np.arctan2(w - cw0, u - cu0)
                tm = (t0 + t1) * 0.5
                for si in range(k):
                    if k > 1:
                        a0 = -np.pi + 2.0 * np.pi * si / k
                        # 隣の向きと少し重ねる（境目から肌が出ないように）
                        d = np.angle(np.exp(1j * (ang - (a0 + np.pi / k))))
                        ms = np.abs(d) <= (np.pi / k) * 1.25
                    else:
                        ms = np.ones(len(Q), dtype=bool)
                    if int(ms.sum()) < 4 or float(Dm[ms].min()) > reach:
                        continue
                    us, ws = u[ms], w[ms]
                    cu = (float(us.min()) + float(us.max())) * 0.5
                    cw = (float(ws.min()) + float(ws.max())) * 0.5
                    r = float(np.sqrt((us - cu) ** 2 + (ws - cw) ** 2).max()) * scale
                    if r < 1e-4:
                        continue
                    c = a + z * tm + xa * cu + ya * cw
                    # ガードは、体の基礎剛体に届いていること（中心が、自分の半径より外へ離れていたら作らない）。
                    # 体のすぐ後ろにあるリボンの結び目などは、近いので頂点としては残るが、体からは浮いている
                    if _bs is not None and float(_bs(c)[0]) > r:
                        continue
                    # 胴の長さは区間の長さ。丸い端は隣の区間と重なる（隙間から肌が出ないように）
                    res.append((nm, Vector((c[0], c[1], c[2])), basis, r, max(0.0, step), i))
            return res

        cap = max_per_bone.get(nm, 0) if isinstance(max_per_bone, dict) else int(max_per_bone or 0)
        if isinstance(max_per_bone, dict) and nm in max_per_bone and cap <= 0:
            continue        # このボーンの枠は、もう残っていない
        fine = cells(lo, hi, n0, k0)
        if cap <= 0 or len(fine) <= cap:
            out.extend(x[:5] for x in fine)
            continue
        # 上限つき: 布の近くの区間だけに範囲を絞ってから、上限に収まる分け方を探す
        st0 = (hi - lo) / n0
        act = sorted({x[5] for x in fine})
        lo2, hi2 = lo + st0 * act[0], lo + st0 * (act[-1] + 1)
        n2 = max(1, act[-1] - act[0] + 1)
        cands = []
        for k in range(min(k0, cap), 0, -1):
            for n in range(n2, 0, -1):
                cs = cells(lo2, hi2, n, k)
                if 0 < len(cs) <= cap:
                    cands.append((k, n, cs))
                    break
        if not cands:
            continue
        if _AP_COVER_CAP_POLICY[0] == "N":
            cands.sort(key=lambda x: (-len(x[2]), -x[0]))
        out.extend(x[:5] for x in cands[0][2])
    return out


def _ap_guard_wall_bands(arm, meshes, body_alias, skip_names, cloth, reach, radius_scale=2.5, r_cap=0.0,
                          max_per_bone=0, span_deg=100.0, end_trim=0.3):
    """布のある向きごとに置く「片側の壁」の布ガードの並び [(部位ボーン名, 中心, 基底, 半径, 胴の長さ)] を返す。

    参考（ユーザー指示 2026-11-16）: VRMSkirtTool（nalulululuna）の「貫通しないクソデカコライダー」。
      ・脚の中に小さなコライダーを並べると、布はコライダーを左右へ避けて、すき間から抜ける
      ・そこで、布のある向きごとに、その布にだけ当たる大きなコライダーを、外縁が脚の表面に接するように
        （反対側へはみ出す形で）置く。大きいので当たる面がほぼ平らになり、布が左右へ逃げない
    MMD への置き換え（私の解釈）: MMD の衝突はグループ単位で、布の列ごとには相手を分けられない。
    分けられるのは部位（前垂れ・後ろ裾）ごとなので、呼び出す側で部位に専用の番号を持たせ、
    ここでは 1 つの部位の布（cloth）について、体の部位ボーンごとに壁を決める。
      ・肌は _ap_guard_cover_bands と同じ（部位ボーンのウェイト 0.5 以上、物理ボーンのウェイト無し）
      ・布の剛体の面から reach 以内の肌がある範囲（ボーンに沿った区間と、周りの向き）だけに作る
      ・周りの向きの広がりが span_deg を超えるときは、向きを等分して複数の壁にする（max_per_bone まで）
      ・壁は半径 = 断面の太さ × radius_scale のカプセル。布の側の面が、その向きの肌の外側の線
        （上と下の太さを結んだ線）に接するように、軸を反対側へずらし、太さの変化に合わせて傾ける
      ・丸い端がボーンの先へ大きくはみ出さないよう、胴は両端を 半径 × end_trim ずつ短くする
    布の剛体に重なる分を下げるのは、呼び出した側（_ap_body_avoid_phys）。"""
    import numpy as np
    if not cloth or not meshes:
        return []
    rev = {}
    for nm, al in body_alias.items():
        for a in al:
            rev.setdefault(a, nm)
    skip_names = set(skip_names)
    by = {}
    for mo in meshes:
        gb = {vg.index: rev[vg.name] for vg in mo.vertex_groups if vg.name in rev}
        gs = {vg.index for vg in mo.vertex_groups if vg.name in skip_names}
        if not gb:
            continue
        me, M = _ap_eval_mesh(mo)
        for v in me.vertices:
            w = {}
            bad = False
            for g in v.groups:
                if g.group in gs and g.weight > 0.01:
                    bad = True
                    break
                nm = gb.get(g.group)
                if nm is not None:
                    w[nm] = w.get(nm, 0.0) + g.weight
            if bad or not w:
                continue
            nm, wv = max(w.items(), key=lambda kv: kv[1])
            if wv < 0.5:
                continue
            p = M @ v.co
            by.setdefault(nm, []).append((p.x, p.y, p.z))
    sdf = _ap_rigid_sdf_fn(cloth)
    out = []
    CC = np.array([tuple(o.matrix_world.translation) for o in cloth], dtype="f8")
    for nm, pts in by.items():
        pb = arm.pose.bones.get(nm)
        if pb is None or len(pts) < 8:
            continue
        cap = max_per_bone.get(nm, 0) if isinstance(max_per_bone, dict) else int(max_per_bone or 0)
        if isinstance(max_per_bone, dict) and nm in max_per_bone and cap <= 0:
            continue        # このボーンの枠は、もう残っていない
        P = np.array(pts, dtype="f8")
        D = sdf(P)
        near = D <= reach
        if int(near.sum()) < 4:
            continue
        a = np.array(arm.matrix_world @ pb.head, dtype="f8")
        b = np.array(_ap_bone_tail(arm, pb), dtype="f8")
        ax = b - a
        L = float(np.linalg.norm(ax))
        if L < 1e-6:
            continue
        z = ax / L
        basis = _ap_frame_from_dir(Vector((z[0], z[1], z[2])))
        xa = np.array(basis.col[0], dtype="f8")
        ya = np.array(basis.col[1], dtype="f8")
        t = (P - a) @ z
        t0, t1 = float(t[near].min()), float(t[near].max())
        m = (t >= t0 - 1e-9) & (t <= t1 + 1e-9)
        u = (P - a) @ xa
        w = (P - a) @ ya
        cu0 = (float(u[m].min()) + float(u[m].max())) * 0.5
        cw0 = (float(w[m].min()) + float(w[m].max())) * 0.5
        ang = np.arctan2(w - cw0, u - cu0)
        rad = np.sqrt((u - cu0) ** 2 + (w - cw0) ** 2)
        rho = float(np.quantile(rad[m], 0.9))
        if rho < 1e-4:
            continue
        # 布の近くの肌がある向きの広がり（10°刻みで埋まっている所。いちばん大きい空きの外側が広がり）
        nb = 36
        occ = np.zeros(nb, dtype=bool)
        # 向きは、布の剛体の中心がある向きで決める（近くの肌の向きで決めると、範囲が広いぶん周りじゅうに広がり、
        # 細い前垂れにも壁が 3〜4 枚できた）。近くに中心が無ければ、近くの肌の向きを使う
        tc = (CC - a) @ z
        uc = (CC - a) @ xa - cu0
        wc = (CC - a) @ ya - cw0
        mc = (tc >= t0 - 0.15 * (t1 - t0)) & (tc <= t1 + 0.15 * (t1 - t0)) & (np.sqrt(uc ** 2 + wc ** 2) <= rho + 2.0 * reach)
        if int(mc.sum()) >= 1:
            occ[((np.arctan2(wc[mc], uc[mc]) + np.pi) / (2.0 * np.pi) * nb).astype(int) % nb] = True
        else:
            occ[((ang[near] + np.pi) / (2.0 * np.pi) * nb).astype(int) % nb] = True
        if occ.all():
            start, span = -np.pi, 2.0 * np.pi
        else:
            best, bi, run, i0 = 0, 0, 0, 0
            for i in range(2 * nb):
                if not occ[i % nb]:
                    if run == 0:
                        i0 = i
                    run += 1
                    if run > best:
                        best, bi = run, i0
                else:
                    run = 0
            best = min(best, nb)
            span = 2.0 * np.pi * (nb - best) / nb
            start = -np.pi + 2.0 * np.pi * ((bi + best) % nb) / nb
        kw = max(1, int(np.ceil(np.degrees(span) / max(10.0, span_deg) - 1e-6)))
        if cap > 0:
            kw = min(kw, cap)
        R = rho * max(1.0, radius_scale)
        if r_cap > 0.0:
            R = min(R, max(r_cap, rho))
        half = max(span / (2.0 * kw), np.radians(35.0))
        dt = t1 - t0
        for i in range(kw):
            th = start + span * (i + 0.5) / kw
            d = np.abs(np.angle(np.exp(1j * (ang - th))))
            ms = m & (d <= half)
            if int(ms.sum()) < 4:
                continue
            s = (u[ms] - cu0) * np.cos(th) + (w[ms] - cw0) * np.sin(th)
            ts = t[ms]
            # 肌の外側の線: 上半分と下半分の、いちばん外の点を結ぶ。全部の点が線の内側に入るまで外へ出す
            tm = t0 + dt * 0.5
            up, lo = ts <= tm, ts > tm
            if dt > 1e-4 and int(up.sum()) >= 2 and int(lo.sum()) >= 2:
                s_a, s_b = float(s[up].max()), float(s[lo].max())
                q_a, q_b = t0 + dt * 0.25, t0 + dt * 0.75
                k = (s_b - s_a) / (q_b - q_a)
            else:
                s_a, q_a, k = float(s.max()), tm, 0.0
            line = s_a + k * (ts - q_a)
            off = float((s - line).max())

            def sv(tt):
                return s_a + k * (tt - q_a) + off

            # 丸い端のぶん、胴を短くする
            e = min(R * end_trim, dt * 0.5)
            ta, tb = t0 + e, t1 - e
            ct, st = np.cos(th), np.sin(th)
            A0 = a + z * ta + xa * (cu0 + ct * (sv(ta) - R)) + ya * (cw0 + st * (sv(ta) - R))
            A1 = a + z * tb + xa * (cu0 + ct * (sv(tb) - R)) + ya * (cw0 + st * (sv(tb) - R))
            dv = A1 - A0
            h = float(np.linalg.norm(dv))
            c = (A0 + A1) * 0.5
            bas = _ap_frame_from_dir(Vector((dv[0], dv[1], dv[2]))) if h > 1e-5 else basis
            out.append((nm, Vector((c[0], c[1], c[2])), bas, R, h))
    return out


def _ap_unit_own_group(root, cloth):
    """部位の布（cloth）に、ほかの動く剛体と重ならない専用の衝突グループ番号を持たせる。

    「片側の壁」のガードは、その部位の布にだけ当たる前提で、ほかの部位の布がある側へはみ出して置く。
    前垂れと後ろ裾が同じ番号だと、前垂れ用の壁が後ろ裾を押してしまうので、番号を分ける。
    これまでの当たり方は変えない: ほかの剛体は、元の番号への設定を新しい番号にも写す。
    ガードは新しい番号と当たらない設定にする（その部位用のガードは、このあと作り直す）。
    戻り値: 新しい番号（0 始まり）。もともと専用なら None、空きが無ければ -1。"""
    rig = [o for o in _iter_descendants(root) if _mmd_type(o) == "RIGID_BODY"]
    mine = set(cloth)
    nums = {int(o.mmd_rigid.collision_group_number) for o in cloth}
    if len(nums) != 1:
        return None
    g = nums.pop()
    if not any(int(o.mmd_rigid.collision_group_number) == g and o.mmd_rigid.type != "0"
               for o in rig if o not in mine):
        return None
    used = {int(o.mmd_rigid.collision_group_number) for o in rig}
    free = [n for n in range(15, -1, -1) if n not in used]
    if not free:
        return -1
    g2 = free[0]
    for o in rig:
        mk = o.mmd_rigid.collision_group_mask
        if o in mine:
            self_off = bool(mk[g])
            o.mmd_rigid.collision_group_number = g2
            mk[g2] = self_off
        elif _ap_tag_of(o) == "GUARD":
            mk[g2] = True
        else:
            mk[g2] = bool(mk[g])
    return g2


def _ap_guard_skin_spheres(arm, meshes, body_alias, skip_names, cloth, reach, spacing, margin, r_max):
    """布の近くの肌を覆う、小さな球のガードの並び [(部位ボーン名, 中心, 半径)] を返す。

    ユーザー指摘（2026-11-15）: 重なりが 0 でも、基礎剛体と布の剛体が当たる前に、肌が布を突き抜ける。
    体の基礎剛体はボーン 1 本に 1〜2 本の太いカプセルなので、布を避けて細くすると、布の近くの肌が剛体の外へ大きくはみ出す
    （モデル A の前垂れの近くで、中央 0.16・最大 0.6）。そこで布の近くだけ、肌の頂点に沿って球を並べる。
      ・球は肌の頂点から内向き（ボーンの軸へ向かう向き）に置き、表面がその頂点に届く大きさにする
      ・ただし布の剛体の面から margin 手前まで。布の剛体の内側面が肌より内にある所では、球はそこで止まる
        （その所では、肌が布に届くより先に、球と布の剛体が当たる）
      ・球はその頂点のウェイトがいちばん大きい部位ボーンに付ける（ウェイト 0.5 以上の頂点だけ）
      ・物理ボーン（skip_names）のウェイトが少しでも付いた頂点は使わない（布そのもの・揺れる物）
    reach: 布の剛体の面からこの距離までの肌を覆う。spacing: 球を置く頂点どうしの間隔。r_max: 球の半径の上限。"""
    import numpy as np
    from mathutils import kdtree
    if not cloth or not meshes:
        return []
    rev = {}
    for nm, al in body_alias.items():
        for a in al:
            rev.setdefault(a, nm)
    skip_names = set(skip_names)
    pts, owner = [], []
    for mo in meshes:
        gb = {vg.index: rev[vg.name] for vg in mo.vertex_groups if vg.name in rev}
        gs = {vg.index for vg in mo.vertex_groups if vg.name in skip_names}
        if not gb:
            continue
        me, M = _ap_eval_mesh(mo)
        for v in me.vertices:
            w = {}
            bad = False
            for g in v.groups:
                if g.group in gs and g.weight > 0.01:
                    bad = True
                    break
                nm = gb.get(g.group)
                if nm is not None:
                    w[nm] = w.get(nm, 0.0) + g.weight
            if bad or not w:
                continue
            nm, wv = max(w.items(), key=lambda kv: kv[1])
            if wv < 0.5:
                continue
            p = M @ v.co
            pts.append((p.x, p.y, p.z))
            owner.append(nm)
    if not pts:
        return []
    P = np.array(pts, dtype="f8")
    sdf = _ap_rigid_sdf_fn(cloth)
    D = sdf(P)
    keep = np.where(D < reach)[0]
    if not len(keep):
        return []
    # 布に近い頂点から順に、間隔 spacing で選ぶ
    order = keep[np.argsort(D[keep])]
    picked = []
    kd = kdtree.KDTree(len(order))
    for i in order:
        p = P[i]
        ok = True
        for q in picked:
            if np.linalg.norm(P[q] - p) < spacing:
                ok = False
                break
        if ok:
            picked.append(i)
    del kd
    out = []
    segs = {}
    for i in picked:
        nm = owner[i]
        if nm not in segs:
            pb = arm.pose.bones.get(nm)
            if pb is None:
                continue
            segs[nm] = (np.array(arm.matrix_world @ pb.head, dtype="f8"),
                        np.array(_ap_bone_tail(arm, pb), dtype="f8"))
        a, b = segs[nm]
        p = P[i]
        ab = b - a
        L2 = float(ab @ ab)
        t = 0.0 if L2 < 1e-12 else min(1.0, max(0.0, float((p - a) @ ab) / L2))
        n = p - (a + ab * t)
        nl = float(np.linalg.norm(n))
        if nl < 1e-6:
            continue
        n = n / nl
        best = None
        for depth in np.linspace(spacing * 0.5, min(r_max * 1.5, nl), 12):
            c = p - n * depth
            r = min(depth, r_max, float(sdf(c)[0]) - margin)
            if r < spacing * 0.25:
                continue
            deficit = depth - r
            if best is None or deficit < best[0] - 1e-6 or (abs(deficit - best[0]) <= 1e-6 and r > best[2]):
                best = (deficit, c, r)
        if best is not None:
            out.append((nm, Vector((best[1][0], best[1][1], best[1][2])), best[2]))
    return out


def _ap_shift_outward(rigids, bases, margin, n=12):
    """布の剛体が基礎剛体に重なっているとき、外向き（剛体のローカル +Y）へずらして、内側の面を基礎剛体の外へ出す。

    ユーザー指摘（2026-11-15）: 重なり 0 でも、基礎剛体と物理剛体が当たる前にメッシュが貫通することがある。
    基礎剛体を布から離すために細くしたり後ろへ寄せたりすると、肌が基礎剛体の外へはみ出し（モデル A の太ももで 0.27）、
    剛体が当たる前に肌が布を突き抜ける。そこで基礎剛体は肌に合わせたままにし、布の剛体のほうを、
    厚みを保ったまま外へ寄せる。ずらす量は厚みの半分まで（内側の面が、布＝ボーンの位置より外へは出ない）。
    戻り値: dict(moved=ずらした数, max_move=いちばんずらした量, left=ずらしきれず重なりが残った数)"""
    import numpy as np
    res = dict(moved=0, max_move=0.0, left=0)
    for o in rigids:
        if o.mmd_rigid.type == "0":
            continue
        P = _ap_rigid_surface_points(o, n)
        gap = _ap_gap_of_points(P, o, bases)
        if gap is None or gap >= margin:
            continue
        sz = o.mmd_rigid.size
        lim = float(sz[1] if o.mmd_rigid.shape == "BOX" else sz[0])
        y = np.array(o.matrix_world.to_3x3().col[1].normalized(), dtype="f8")
        tot = 0.0
        for _ in range(8):
            step = min(margin - gap, lim - tot)
            if step <= 1e-6:
                break
            tot += step
            gap = _ap_gap_of_points(P + y * tot, o, bases)
            if gap >= margin - 1e-6:
                break
        if tot > 1e-6:
            try:
                o.location = o.location + _ap_world_delta_to_loc(o, Vector((y[0] * tot, y[1] * tot, y[2] * tot)))
            except Exception:
                continue
            res["moved"] += 1
            res["max_move"] = max(res["max_move"], tot)
        if gap < margin - 1e-4:
            res["left"] += 1
    return res


def _ap_trim_inner(rigids, bases, margin, keep=0.3, n=10, inner_min=0.02):
    """布の剛体が bases（肌ぴったりのガードなど）に重なるとき、内側の面だけを外へ下げる。外側の面は動かさない。

    厚みを d 減らし、中心を外向き（ローカル +Y）へ d/2 動かす。外側の面の位置は変わらない。
    板の厚みのうち、肌の中に入っていた分だけが無くなる（基礎剛体とのすき間を埋めたときに、肌の内側まで厚くした分）。
    厚みは元の keep 倍までしか減らさない。球・カプセルは半径で同じことをする。
    内側の面は、剛体の中心（＝ボーン＝布の位置）より inner_min 以上内側に必ず残す。
    内側の面が布より外へ出ると、布が剛体の外に出て、肌が布に直に届く（試したら交差が増えた）。
    戻り値: dict(changed, max_trim=いちばん減らした厚み（半分の値）, max_move=中心のいちばん大きい移動, left=下げきれなかった数)"""
    import numpy as np
    res = dict(changed=0, max_trim=0.0, max_move=0.0, left=0)
    for o in rigids:
        if o.mmd_rigid.type == "0":
            continue
        P0 = _ap_rigid_surface_points(o, n)
        g0 = _ap_gap_of_points(P0, o, bases)
        if g0 is None or g0 >= margin:
            continue
        sz = list(o.mmd_rigid.size)
        k = 1 if o.mmd_rigid.shape == "BOX" else 0
        b0 = float(sz[k])
        M = o.matrix_world
        c = np.array(M.translation, dtype="f8")
        y = np.array(M.to_3x3().col[1].normalized(), dtype="f8")
        loc = (P0 - c)
        ly = loc @ y

        def gap_at(d):
            # 厚みの半分を d 減らし、中心を +Y へ d 動かす（外側の面 = 中心 + b はそのまま、内側の面が 2d 外へ）
            s = (b0 - d) / b0
            if o.mmd_rigid.shape == "BOX":
                Q = P0 + np.outer(ly * (s - 1.0) + d, y)
            else:
                Q = c + loc * s + y * d
            return _ap_gap_of_points(Q, o, bases)
        lo, hi = 0.0, max(0.0, min(b0 * (1.0 - keep), (b0 - inner_min) * 0.5))
        if hi <= 1e-6:
            res["left"] += 1
            continue
        if gap_at(hi) < margin:
            d = hi
            res["left"] += 1
        else:
            for _ in range(14):
                mid = (lo + hi) * 0.5
                if gap_at(mid) >= margin:
                    hi = mid
                else:
                    lo = mid
            d = hi
        if d <= 1e-5:
            continue
        sz[k] = b0 - d
        if o.mmd_rigid.shape == "CAPSULE":
            sz[1] = sz[1] + 2.0 * d          # 全長は変えない
        try:
            o.mmd_rigid.size = sz
            o.location = o.location + _ap_world_delta_to_loc(o, Vector((y[0] * d, y[1] * d, y[2] * d)))
        except Exception:
            continue
        res["changed"] += 1
        res["max_trim"] = max(res["max_trim"], d)
        res["max_move"] = max(res["max_move"], d)
    return res


def _ap_surface_gap(o, bases, n=12):
    """剛体 o の表面から、当たる設定の基礎剛体（球・カプセル）の表面までの、いちばん近い距離。
    重なっていれば負。当たる相手が無ければ None。"""
    import numpy as np
    go = int(o.mmd_rigid.collision_group_number)
    P = None
    best = None
    for b in bases:
        if b is o or b.mmd_rigid.shape not in ("SPHERE", "CAPSULE"):
            continue
        gb = int(b.mmd_rigid.collision_group_number)
        if o.mmd_rigid.collision_group_mask[gb] or b.mmd_rigid.collision_group_mask[go]:
            continue
        if P is None:
            P = _ap_rigid_surface_points(o, n)
        M = b.matrix_world
        c = np.array(M.translation, dtype="f8")
        z = np.array(M.to_3x3().col[2].normalized(), dtype="f8")
        r = float(b.mmd_rigid.size[0])
        h = float(b.mmd_rigid.size[1]) * 0.5 if b.mmd_rigid.shape == "CAPSULE" else 0.0
        rel = P - c
        t = np.clip(rel @ z, -h, h)
        d = float(np.linalg.norm(rel - t[:, None] * z, axis=1).min()) - r
        if best is None or d < best:
            best = d
    return best


def _ap_body_skin_points(arm, meshes, skip_names, own_names):
    """体の肌の頂点（ワールド座標、n×3 の配列）。布の剛体の厚みを肌の手前で止めるのに使う。

      ・体の部位ボーン（とその別名）のウェイトが合わせて 0.5 以上の頂点
      ・物理ボーン（skip_names）のウェイトが少しでも付いた頂点は使わない
      ・own_names（いま作っている布のボーン）のウェイトを持つメッシュは、まるごと使わない
        （同じ服の、物理の付かない部分が布の根元とつながっていて、そこを肌と見ると根元の剛体が紙になる）"""
    import numpy as np
    names = set()
    for nm, _sh, _sc, _ls, _ax in _ap_resolve_body_bones(arm):
        if arm.pose.bones.get(nm) is not None:
            names |= set(_ap_weight_aliases(arm, nm))
    skip_names = set(skip_names)
    own_names = set(own_names)
    pts = []
    for mo in meshes:
        vgn = {vg.index: vg.name for vg in mo.vertex_groups}
        if any(n in own_names for n in vgn.values()):
            continue
        gb = {i for i, n in vgn.items() if n in names}
        gs = {i for i, n in vgn.items() if n in skip_names}
        if not gb:
            continue
        me, M = _ap_eval_mesh(mo)
        for v in me.vertices:
            w = 0.0
            bad = False
            for g in v.groups:
                if g.group in gs and g.weight > 0.01:
                    bad = True
                    break
                if g.group in gb:
                    w += g.weight
            if bad or w < 0.5:
                continue
            p = M @ v.co
            pts.append((p.x, p.y, p.z))
    return np.array(pts, dtype="f8").reshape(-1, 3)


def _ap_cap_thickness_to_skin(rigids, P, margin, floor):
    """布の剛体（箱・カプセル・球）の厚みを、肌の頂点 P が中に入らない所まで薄くする。中心と向きは動かさない。

    調査（2026-11-16、モデル A）: 布の板の厚みの下限（ボーン長の 15〜55%）で、板の半分近くが肌の中へ最大 0.45 入っていた。
    体の基礎剛体と布ガードはそれを避けて肌の内側へ下がるので、腰と太ももの肌の半分が、どの剛体にも覆われていなかった。
    ビューアで止めただけで、前垂れの上端が体に入った（交差した面 322〜445）。
    板の中心は布の位置（ボーン）なので、厚みの半分が「布から肌までの距離」を超えなければ、肌には入らない。
      ・箱: 板の幅と長さの範囲にある肌のうち、板の面にいちばん近い物までの距離 − margin を、厚みの半分の上限にする
      ・カプセル・球: 中に入っている肌のうち、軸（中心）にいちばん近い物までの距離 − margin を、半径の上限にする
        （カプセルは全長を変えない）
      ・floor より薄くはしない（紙のような板は、足が間を抜ける）
    戻り値: dict(changed=薄くした数, max_cut=いちばん減らした量, floored=下限で止めた数)"""
    import numpy as np
    res = dict(changed=0, max_cut=0.0, floored=0)
    if P is None or not len(P):
        return res
    for o in rigids:
        mr = o.mmd_rigid
        if mr.type == "0":
            continue
        M = o.matrix_world
        R = np.array([[M[r][c] for c in range(3)] for r in range(3)], dtype="f8")
        n = np.linalg.norm(R, axis=0)
        R = R / np.where(n > 1e-9, n, 1.0)
        q = (P - np.array([M[0][3], M[1][3], M[2][3]], dtype="f8")) @ R
        sz = [float(v) for v in mr.size]
        shp = mr.shape
        if shp == "BOX":
            k = 1
            m = (np.abs(q[:, 0]) <= sz[0]) & (np.abs(q[:, 2]) <= sz[2]) & (np.abs(q[:, 1]) < sz[1])
            if not m.any():
                continue
            near = float(np.abs(q[m, 1]).min())
        else:
            k = 0
            h = sz[1] * 0.5 if shp == "CAPSULE" else 0.0
            z = np.clip(q[:, 2], -h, h)
            d = np.sqrt(q[:, 0] ** 2 + q[:, 1] ** 2 + (q[:, 2] - z) ** 2)
            m = d < sz[0]
            if not m.any():
                continue
            near = float(d[m].min())
        new = max(floor, near - margin)
        if new >= sz[k] - 1e-5:
            continue
        if new <= floor + 1e-9:
            res["floored"] += 1
        cut = sz[k] - new
        if shp == "CAPSULE":
            sz[1] = sz[1] + 2.0 * cut      # 全長は変えない
        sz[k] = new
        if not _ap_write_rigid_mesh(o, shp, tuple(sz)):
            mr.size = sz
        res["changed"] += 1
        res["max_cut"] = max(res["max_cut"], cut)
    return res


def _ap_fill_gap_thickness(rigids, bases, margin, caps):
    """布の剛体（箱・カプセル・球）を、基礎剛体とのすき間が margin になるまで厚くする。中心は動かさない。

    ユーザー指摘（2026-11-15）: 重なり 0 でも、基礎剛体と物理剛体が当たる前にメッシュが貫通することがある。
    基礎剛体は肌の少し内側、布の板は薄いと、剛体どうしのすき間が、布と肌のすき間より広くなる。
    足が布へ近づくと、剛体が当たる前に肌が布を突き抜ける。すき間を板の厚みで埋めておけば、
    肌が布に届く前に剛体が当たる。
    箱は厚み（ローカル Y）、カプセル・球は半径を増やす。厚くできる上限は caps[剛体名]（無ければ増やさない）。
    厚みを増やしても表面はその分しか近づかないので、重なることはない。
    戻り値: dict(changed=厚くした数, max_add=いちばん増やした量, left=上限に当たってすき間が残った数)"""
    res = dict(changed=0, max_add=0.0, left=0)
    for o in rigids:
        if o.mmd_rigid.type == "0":
            continue
        cap = caps.get(o.name)
        if cap is None:
            continue
        gap = _ap_surface_gap(o, bases)
        if gap is None or gap <= margin + 1e-5:
            continue
        sz = list(o.mmd_rigid.size)
        k = 1 if o.mmd_rigid.shape == "BOX" else 0
        add = min(gap - margin, cap - sz[k])
        if add <= 1e-5:
            res["left"] += 1
            continue
        if add < gap - margin - 1e-5:
            res["left"] += 1
        if o.mmd_rigid.shape == "CAPSULE":
            sz[1] = max(0.0, sz[1] - 2.0 * add)      # 全長は変えない
        sz[k] += add
        try:
            o.mmd_rigid.size = sz
        except Exception:
            continue
        res["changed"] += 1
        res["max_add"] = max(res["max_add"], add)
    return res


def _ap_body_avoid_rigids(objs, clear, frozen=None, keep=0.35, guards=False):
    """体の基礎剛体（球・カプセル）を、当たる設定の物理剛体の面から clear 以上離す。物理剛体は動かさない・削らない。
    基礎剛体は、当たっている側の面だけが下がるように、細くして反対側へ寄せる（_ap_body_avoid_phys と同じ求め方）。
    戻り値: dict(changed, short, min_ratio)"""
    import numpy as np
    total = dict(changed=0, short=0, min_ratio=1.0)
    frozen = set(frozen or ())
    base = [o for o in objs if o.mmd_rigid.type == "0" and o not in frozen and o.mmd_rigid.shape in ("SPHERE", "CAPSULE")
            and (guards or _ap_tag_of(o) != "GUARD")]
    dyn = [o for o in objs if o.mmd_rigid.type != "0"]
    if not base or not dyn:
        return total
    pts = {o.name: _ap_rigid_surface_points(o) for o in dyn}
    for b in base:
        gb = int(b.mmd_rigid.collision_group_number)
        P = [pts[d.name] for d in dyn
             if not (b.mmd_rigid.collision_group_mask[int(d.mmd_rigid.collision_group_number)]
                     or d.mmd_rigid.collision_group_mask[gb])]
        if not P:
            continue
        r = _ap_body_avoid_phys([b], np.concatenate(P), clear, keep)
        total["changed"] += r["changed"]
        total["short"] += r["short"]
        total["min_ratio"] = min(total["min_ratio"], r["min_ratio"])
    return total


def _ap_min_seg_dists(verts, segs, chunk=1500):
    """各頂点から、区間群 [(名前, head, tail)] までの最小距離を numpy で返す。

    純Pythonで総当たりすると 2万頂点×336区間＝850万回の呼び出しになり
    1回の体の生成で10秒かかっていた。頂点を1500個ずつに区切って
    (頂点, 区間, 3) の配列で一気に計算する。numpy が無ければ None。"""
    try:
        import numpy as np
    except Exception:
        return None
    if not segs or not verts:
        return None
    A = np.array([[a.x, a.y, a.z] for _n, a, _b in segs], dtype=np.float64)
    B = np.array([[b.x, b.y, b.z] for _n, _a, b in segs], dtype=np.float64)
    AB = B - A
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)
    P = np.array([[v.x, v.y, v.z] for v in verts], dtype=np.float64)
    out = np.empty(len(verts), dtype=np.float64)
    for i0 in range(0, len(verts), chunk):
        Pc = P[i0:i0 + chunk]                                   # (n,3)
        D = Pc[:, None, :] - A[None, :, :]                      # (n,m,3)
        t = (D * AB[None, :, :]).sum(axis=2) / L2[None, :]      # (n,m)
        t = np.clip(t, 0.0, 1.0)
        C = A[None, :, :] + t[:, :, None] * AB[None, :, :]      # (n,m,3)
        dd = Pc[:, None, :] - C
        out[i0:i0 + chunk] = np.sqrt((dd * dd).sum(axis=2)).min(axis=1)
    return out


# 胸（揺れもの）のボーン名。胴の採寸では、この縄張りだけ体の頂点から外す。
_AP_BREAST_RE = re.compile(r"胸|乳|おっぱい|バスト|bust|breast|oppai", re.I)


def _ap_grid_thin(verts, cell):
    """格子1マスにつき1点へ間引く。

    採寸は頂点の分位で行うので、頂点が極端に密な部品があると、それだけで結果が決まる。
    オリバーは上半身に鎖の飾り（1.4万頂点、体は数百頂点）が乗っていて、
    胴が「鎖の厚み」の棒になった。間引けば、広がりの大きさどおりに数えられる。"""
    if cell <= 0.0:
        return list(verts)
    seen = {}
    for v in verts:
        k = (int(math.floor(v.x / cell)), int(math.floor(v.y / cell)),
             int(math.floor(v.z / cell)))
        if k not in seen:
            seen[k] = v
    return list(seen.values())


def _ap_inner_shell(verts, p0, p1, tol=1.25, pad=0.0, sectors=16, slices=4,
                    low_q=0.15, cap=1.6):
    """ボーン軸のまわりを 方位×段 に区切り、マスごとに内側の層だけ残す。

    胴のウェイトは、肌・シャツのほかに羽織ったジャケットの上端のような
    「体から浮いた外側の層」にも乗っている（モデル G ：体は前後 -1.3〜0.8、
    ジャケットは -2.0〜2.5）。そのまま包むと胴が倍の太さになる。
    マスごとに軸からの距離の下位 low_q を内側の層の位置とみなし、
    その tol 倍（＋pad）より外の頂点を捨てる。体に沿った上着（1〜2割外）は残る。
    内側の層が無いマス（上着しか無い所）で外側だけが残らないよう、
    全体の中央値の cap 倍を上限にする。"""
    axis = Vector(p1) - Vector(p0)
    L = axis.length
    verts = list(verts)
    if L < 1e-6 or len(verts) < 30:
        return verts
    z = axis / L
    basis = _ap_frame_from_dir(z)
    xa = Vector(basis.col[0]).normalized()
    ya = Vector(basis.col[1]).normalized()
    o = Vector(p0)
    cells = {}
    rec = []
    two_pi = 2.0 * math.pi
    for v in verts:
        d = v - o
        u, w = d.dot(xa), d.dot(ya)
        rho = math.hypot(u, w)
        si = min(slices - 1, max(0, int(d.dot(z) / L * slices)))
        ai = int((math.atan2(w, u) + math.pi) / two_pi * sectors) % sectors
        cells.setdefault((si, ai), []).append(rho)
        rec.append((v, (si, ai), rho))
    rin = {k: _ap_percentile(vs, low_q) for k, vs in cells.items() if len(vs) >= 3}
    if not rin:
        return verts
    med = sorted(rin.values())[len(rin) // 2]
    out = [v for v, k, rho in rec
           if rho <= min(rin.get(k, med), med * cap) * tol + pad]
    return out if len(out) >= max(8, len(verts) // 5) else verts


def _ap_torso_core_verts(verts, p0, p1, phys_segs, body_segs, clear, height):
    """胴（上半身・上半身2・下半身など）の採寸に使う「体の芯」の頂点を返す。

    手足や頭と同じ「物理ボーンのほうが近い頂点は除く」を胴に使うと、
    ファスナー・スカーフ・上着の前のボーンが胸の表面に沿っているモデルで
    胸の前面が丸ごと落ち、胴が背中側だけの細いカプセルになる
    （らぎー：前 -1.03 まである胸が -0.27 までしか覆われなかった）。
    胴の表面はどこも軸から体の半径ぶん離れているので、表面に沿うボーンが
    1本あれば、その周りの広い範囲が「物理のほうが近い」になるため。
    胴では次の3つだけ行う。
      1. 格子で間引く（頂点の密な飾りに引きずられない）
      2. 胸ボーンの縄張りだけ除く（胸のふくらみは胸の物理に任せる）
      3. 外側に浮いた層を除く（羽織ったジャケットなど）"""
    cell = max(1e-4, float(height) * 0.006)
    v = _ap_grid_thin(verts, cell)
    bs = [sg for sg in (phys_segs or ()) if _AP_BREAST_RE.search(sg[0])]
    if bs:
        kept = _ap_drop_near_segments(v, bs, clear, body_segs)
        if len(kept) >= max(8, len(v) // 5):
            v = kept
    return _ap_inner_shell(v, p0, p1, pad=cell)


def _ap_drop_near_segments(verts, segs, clear, body_segs=None):
    """物理ボーンの担当になる頂点を除いて返す。ケージはこの残りに当てる。

    除く条件は2つ。
    ・物理ボーンの区間から clear 以内（付け根のすぐ周り）
    ・体のボーンより物理ボーンのほうが近い（頭皮の上に髪が這っている所など）
    後者が要点。髪は頭皮に沿って外へ垂れるので、距離だけだと頭のてっぺんが
    残って球が大きいまま。「どちらのボーンの縄張りか」で分けると、髪の下の
    頭皮は髪剛体に任せて頭球は顔側だけになる（参考モデルの頭球と同じ形）。"""
    if not segs:
        return list(verts)
    verts = list(verts)
    dp = _ap_min_seg_dists(verts, segs)
    if dp is not None:
        keep = dp >= clear
        if body_segs:
            db = _ap_min_seg_dists(verts, body_segs)
            if db is not None:
                keep &= dp >= db
        return [v for v, k in zip(verts, keep) if k]
    out = []
    for v in verts:
        d1 = min(_ap_seg_dist(v, a, b) for _n, a, b in segs)
        if d1 < clear:
            continue
        if body_segs:
            d2 = min(_ap_seg_dist(v, a, b) for _n, a, b in body_segs)
            if d1 < d2:
                continue
        out.append(v)
    return out


def _ap_shrink_to_clear(center, basis, shape, r, h, segs, clear, floor_ratio=0.6):
    """剛体の中に残った物理ボーンの中点・先端が外へ出るまで半径を削る。

    削るのは floor_ratio までが上限。それでも中に残るボーンは、体の
    メッシュの内側から生えている（耳飾りの根元など）ので剛体側では避けようがない。
    (新しい半径, 残った本数) を返す。"""
    pts = []
    for _n, a, b in segs:
        pts.append(((a + b) * 0.5))
        pts.append(b)
    if shape == "SPHERE":
        pa = pb = Vector(center)
    else:
        zc = Vector(basis.col[2]).normalized()
        pa, pb = Vector(center) - zc * (h * 0.5), Vector(center) + zc * (h * 0.5)
    floor = r * floor_ratio
    need = r
    for p in pts:
        d = _ap_seg_dist(p, pa, pb) - clear
        if d < need:
            need = d
    new_r = max(floor, need)
    left = sum(1 for p in pts if _ap_seg_dist(p, pa, pb) < new_r)
    return new_r, left


def _ap_head_core_sphere(verts, center, q=0.95, margin=0.03, min_r=0.005,
                         n_az=12, n_el=6, iters=2):
    """頭の球 (中心, 半径)。方向ごとに「いちばん内側の頂点」だけを集めて包む。

    頭ボーンのウェイトにはフード・帽子・静止した髪の外殻まで乗っている
    （モデル C はフードで r1.69、顔の面は中心から 0.8〜1.3）。髪が当たるのは
    顔と頭皮なので、方向ごとの最小距離＝内側の殻を包めばよい。
    方向は方位 n_az × 仰角 n_el のます目。ますの中に頂点が無ければ飛ばす。
    中心は内側の点の範囲の中央で2回求め直す（最初はボーンの 45% 位置）。"""
    if not verts:
        return None
    try:
        import numpy as np
    except Exception:
        np = None
    c = Vector(center)
    inner = []
    for _it in range(max(1, iters)):
        if np is not None:
            P = np.array([[v.x, v.y, v.z] for v in verts], dtype=np.float64)
            D = P - np.array([c.x, c.y, c.z])
            R = np.sqrt((D * D).sum(axis=1))
            ok = R > 1e-6
            az = np.arctan2(D[:, 0], -D[:, 1])
            el = np.arcsin(np.clip(D[:, 2] / np.maximum(R, 1e-9), -1.0, 1.0))
            ia = np.minimum(((az + np.pi) / (2 * np.pi) * n_az).astype(int), n_az - 1)
            ie = np.minimum(((el + np.pi / 2) / np.pi * n_el).astype(int), n_el - 1)
            key = ia * n_el + ie
            inner = []
            for k in np.unique(key[ok]):
                idx = np.where((key == k) & ok)[0]
                j = idx[np.argmin(R[idx])]
                inner.append(Vector((float(P[j, 0]), float(P[j, 1]), float(P[j, 2]))))
        else:
            best = {}
            for v in verts:
                d = v - c
                r = d.length
                if r < 1e-6:
                    continue
                az = math.atan2(d.x, -d.y)
                el = math.asin(max(-1.0, min(1.0, d.z / r)))
                ia = min(int((az + math.pi) / (2 * math.pi) * n_az), n_az - 1)
                ie = min(int((el + math.pi / 2) / math.pi * n_el), n_el - 1)
                k = (ia, ie)
                if k not in best or r < best[k][0]:
                    best[k] = (r, v)
            inner = [v for _r, v in best.values()]
        if len(inner) < 6:
            return None
        c = Vector((_ap_trim_mid([v.x for v in inner], q),
                    _ap_trim_mid([v.y for v in inner], q),
                    _ap_trim_mid([v.z for v in inner], q)))
    ds = [(v - c).length for v in inner]
    r = max(min_r, _ap_percentile(ds, q) * (1.0 + margin))
    return c, r


def _ap_cage_along_bands(verts, p0, p1, margin=0.03, q=1.0, pair=False, min_r=0.005,
                         length="verts", stretch=1.1):
    """胴をボーンに沿った縦向きカプセルで包む。[(中心, 半径, 胴の長さ, 左右オフセット)]。

    「胴は横向きカプセル」がオフのときの作り方。
    pair=False: 1本。太さは幅と奥行きの大きいほう（両方を包む）。
    pair=True （「胴は左右2つで覆う」）: 必ず左右2本。太さは奥行きの半分、
      左右に ±(幅/2 − 半径) ずらして外縁を幅に合わせる（左上半身2／右上半身2）。
      幅が奥行きより狭い体型でも、幅の1/4 はずらして2本が別々に動かせるようにする。
    長さ: length="verts" なら頂点の q 分位（_ap_cage_capsule と同じ）。
          length="bone" ならボーン区間（×stretch）。胴のウェイトは僧帽筋や首の付け根まで
          塗られていて、頂点で測ると上半身2が肩の上まで伸びる。手置きの参考は
          上半身2＝ボーン区間（16.6〜19.2）にほぼ一致。全長が 2r に満たなければ球になる。"""
    axis = Vector(p1) - Vector(p0)
    if axis.length < 1e-6 or not verts:
        return []
    z = axis.normalized()
    basis = _ap_frame_from_dir(z)
    xa = Vector(basis.col[0]).normalized()      # 左右（ほぼワールドX）
    ya = Vector(basis.col[1]).normalized()      # 前後
    o0 = Vector(p0)
    us = [(v - o0).dot(xa) for v in verts]
    ws = [(v - o0).dot(ya) for v in verts]
    cu, cw = _ap_trim_mid(us, q), _ap_trim_mid(ws, q)
    hw = _ap_percentile([abs(u - cu) for u in us], q)
    hd = _ap_percentile([abs(w - cw) for w in ws], q)
    if pair:
        r = max(min_r, hd * (1.0 + margin))
        d = max(hw - hd, 0.25 * hw)
    else:
        r = max(min_r, max(hw, hd) * (1.0 + margin))
        d = 0.0
    org = o0 + xa * cu + ya * cw
    ts = [(v - org).dot(z) for v in verts]
    if d > 1e-6:
        # 2本のうち近いほうの軸からの距離で端の余裕を見る
        ds = []
        for v, t in zip(verts, ts):
            rel = (v - org) - z * t
            uu = rel.dot(xa)
            vv = rel.dot(ya)
            ds.append(min(((uu - d) ** 2 + vv * vv) ** 0.5, ((uu + d) ** 2 + vv * vv) ** 0.5))
    else:
        ds = [((v - org) - z * t).length for v, t in zip(verts, ts)]
    if length == "bone":
        blen = axis.length
        tc = blen * 0.5
        half = max(0.0, (blen * stretch - 2.0 * r) * 0.5)
    else:
        tc = _ap_trim_mid(ts, q)
        need = [max(0.0, abs(t - tc) - (max(0.0, r * r - dd * dd)) ** 0.5) for t, dd in zip(ts, ds)]
        half = _ap_percentile(need, q)
    center = org + z * tc
    # 左右オフセットは量だけ返す（呼び出し側がワールドXの ± に置いて 左/右 と名付ける）
    return [(center, r, max(0.0, half * 2.0), abs(d))]


def _ap_torso_extents(verts, p0, p1, margin=0.03, q=1.0):
    """胴の断面の大きさ (軸の中点, 幅の半分, 奥行きの半分) を返す。margin 込み。

    _ap_cage_along_bands と同じ測り方（[1-q, q] 分位の中央を軸にして、そこからの q 分位）。
    前後にも分けた4本で作るときは、幅と奥行きを別々に合わせるので両方が要る。"""
    axis = Vector(p1) - Vector(p0)
    if axis.length < 1e-6 or not verts:
        return None
    z = axis.normalized()
    basis = _ap_frame_from_dir(z)
    xa = Vector(basis.col[0]).normalized()
    ya = Vector(basis.col[1]).normalized()
    o0 = Vector(p0)
    us = [(v - o0).dot(xa) for v in verts]
    ws = [(v - o0).dot(ya) for v in verts]
    cu, cw = _ap_trim_mid(us, q), _ap_trim_mid(ws, q)
    hw = _ap_percentile([abs(u - cu) for u in us], q)
    hd = _ap_percentile([abs(w - cw) for w in ws], q)
    c = o0 + xa * cu + ya * cw + z * (axis.length * 0.5)
    return (c, hw * (1.0 + margin), hd * (1.0 + margin))


def _ap_torso_chain_parts(fits, center_x=True, stretch=1.1, join_tol=0.35,
                          max_tilt=25.0, quad=None):
    """胴の段（上半身2・上半身・下半身…）を、境目に凹凸が出ないようにつなぎ直す。

    fits: {ボーン名: (head, end, 中心, 半径, 胴の長さ, 左右オフセット)}
          （_ap_cage_along_bands の結果。中心はボーンに平行な軸の中点）
    quad: {ボーン名: (幅の半分, 奥行きの半分)}。入っている段は前後にも分けた4本で作る。
    返り値: {ボーン名: [(名前の頭に付ける字, 中心, 半径, 胴の長さ, 基底)]}
            字は 左／右（2本）、左前／左後／右前／右後（4本）、空（1本）。

    段ごとに別々のカプセルを置くと、丸い端どうしが境目で出会ってくびれになり、
    正面から見て団子が3つ並ぶ。次の3つで境目を消す。
      1. 境目側は、円筒の端を関節の位置まで延ばす（丸い端は隣の段の中に埋まる）。
         端の段の外側（上半身2 の上・下半身 の下）は今までどおりボーン長×stretch で止める。
      2. 境目での外側の幅（左右オフセット＋半径）を、上下の段の平均にそろえる。
         段の上下で幅が違うぶんは、カプセルを少し傾けてつなぐ。
      3. 境目での中心線（前後・左右の位置）も上下の段の平均にそろえる。
    2本のときは半径＝奥行きの半分なので、前後の厚みは段ごとの実測のまま（段が残る）。
    4本のときは前後にもずらせるので、境目での奥行きも上下の平均にそろえる。
    半径は「自分の幅・奥行き」と「境目の幅・奥行き」に収まる最大にする
    （小さくしすぎると、4本の間の正面・側面に溝ができる）。
    傾きは max_tilt 度まで。ボーンが半径より短い段は円筒の部分がほとんど残らず、
    幅の差だけで軸が横倒しになる（モデル F の下半身）ので、傾きを抑えるか球にする。"""
    quad = quad or {}
    tan_max = math.tan(math.radians(max_tilt))
    xw = Vector((1.0, 0.0, 0.0))
    segs = {}
    for nm, (head, end, c, r, h, d) in fits.items():
        head, end, c = Vector(head), Vector(end), Vector(c)
        ax = end - head
        L = ax.length
        if L < 1e-6:
            continue
        z = ax / L
        if center_x:
            c = Vector((0.0, c.y, c.z))
        # 前後にずらす向き（軸と左右の両方に直交。＋が後ろ＝ワールド＋Y）
        yd = z.cross(xw)
        if yd.length < 1e-6:
            yd = Vector((0.0, 1.0, 0.0))
        yd.normalize()
        if yd.y < 0.0:
            yd = -yd
        sg = {"z": z, "L": L, "yd": yd, "quad": nm in quad,
              # 端ごとの (ボーンの端の点, 実測の軸がその端を通る点, 外向きの向き)
              "ends": {"head": (head, c - z * (L * 0.5), -z),
                       "tail": (end, c + z * (L * 0.5), z)},
              "join": {}}
        if sg["quad"]:
            sg["W"], sg["D"] = float(quad[nm][0]), float(quad[nm][1])
        else:
            sg["r"], sg["dx"], sg["dy"] = float(r), float(d), 0.0
            sg["W"], sg["D"] = float(d) + float(r), float(r)
        segs[nm] = sg
    names = list(segs)
    # 端どうしが近ければ境目とみなす（いちばん近い相手1つだけ）
    cand = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            tol = join_tol * min(segs[a]["L"], segs[b]["L"])
            for ea, (pa, _la, _oa) in segs[a]["ends"].items():
                for eb, (pb, _lb, _ob) in segs[b]["ends"].items():
                    dist = (pa - pb).length
                    if dist <= tol:
                        cand.append((dist, a, ea, b, eb))
    for _dist, a, ea, b, eb in sorted(cand, key=lambda t: t[0]):
        if ea in segs[a]["join"] or eb in segs[b]["join"]:
            continue
        cj = (segs[a]["ends"][ea][1] + segs[b]["ends"][eb][1]) * 0.5   # 境目での中心線
        segs[a]["join"][ea] = (cj, b)
        segs[b]["join"][eb] = (cj, a)
    # 4本の段の半径：自分と、境目（上下の平均）の幅・奥行きに収まる最大
    for nm, sg in segs.items():
        if not sg["quad"]:
            continue
        W, D = sg["W"], sg["D"]
        r = min(W, D)
        for _e, (_cj, other) in sg["join"].items():
            o = segs[other]
            r = min(r, (W + o["W"]) * 0.5, (D + o["D"]) * 0.5)
        # 細すぎると4本の間に溝ができるので、広いほうの 1/1.8 は確保する
        r = min(max(r, max(W, D) / 1.8), W, D)
        sg["r"], sg["dx"], sg["dy"] = r, W - r, D - r
    out = {}
    for nm, sg in segs.items():
        z, L, r, yd = sg["z"], sg["L"], sg["r"], sg["yd"]
        pts = {}
        for e, (_bp, lp, outward) in sg["ends"].items():
            j = sg["join"].get(e)
            if j is not None:
                cj, other = j
                o = segs[other]
                wj = (sg["W"] + o["W"]) * 0.5       # 境目での外側の幅
                dj = (sg["D"] + o["D"]) * 0.5       # 境目での奥行きの半分
                if sg["quad"]:
                    pts[e] = (cj, max(0.0, wj - r), max(0.0, dj - r))
                else:
                    # 左右2本のときだけ幅をそろえる。半径より狭くはできない
                    pts[e] = (cj, max(0.0, wj - r) if sg["dx"] > 1e-5 else 0.0, 0.0)
            else:
                # 外側の端：丸い端の先がボーンの端×stretch に来る位置で円筒を止める
                pts[e] = (lp + outward * ((stretch - 1.0) * 0.5 * L - r),
                          sg["dx"], sg["dy"])
        (c0, x0, y0), (c1, x1, y1) = pts["head"], pts["tail"]
        free = [e for e in ("head", "tail") if e not in sg["join"]]
        xs = (1, -1) if max(x0, x1) > 1e-5 else (0,)
        ys = (1, -1) if max(y0, y1) > 1e-5 else (0,)
        parts = []
        for sx in xs:
            for sy in ys:
                p0 = c0 + xw * (x0 * sx) + yd * (y0 * sy)
                p1 = c1 + xw * (x1 * sx) + yd * (y1 * sy)
                pre = (("左" if sx > 0 else "右" if sx < 0 else "")
                       + ("後" if sy > 0 else "前" if sy < 0 else ""))
                axis = p1 - p0
                axial = axis.dot(z)
                if axial <= 0.02 * L:
                    # ボーンが半径より短く、円筒の部分が残らない → 球にする。
                    # 片側だけ境目なら、外側の端の位置に置く
                    # （丸い端の先がボーンの端で止まる）。
                    if len(free) == 1:
                        pc = p0 if free[0] == "head" else p1
                    else:
                        pc = (p0 + p1) * 0.5
                    parts.append((pre, pc, r, 0.0, _ap_frame_from_dir(z)))
                    continue
                lat = axis - z * axial
                lim = axial * tan_max
                if lat.length > lim:
                    # 傾きすぎ：中点はそのまま、横へのずれだけ縮める
                    mid = (p0 + p1) * 0.5
                    axis = z * axial + lat * (lim / lat.length)
                    p0, p1 = mid - axis * 0.5, mid + axis * 0.5
                parts.append((pre, (p0 + p1) * 0.5, r, axis.length,
                              _ap_frame_from_dir(axis)))
        out[nm] = parts
    return out


def _ap_cage_sphere(verts, center, margin=0.03, min_r=0.005, q=1.0):
    """verts の q 分位までを内側に入れる球の半径。ケージ用に margin ぶんだけ外へ出す。"""
    if not verts:
        return min_r
    c = Vector(center)
    return max(min_r, _ap_percentile([(v - c).length for v in verts], q) * (1.0 + margin))


def _ap_cage_capsule(verts, p0, p1, margin=0.03, min_r=0.005, axis_dir=None,
                     q=1.0, center_mode="centroid"):
    """verts の q 分位までを内側に入れるカプセル (中心, 基底, 半径, 胴の長さ)。

    ケージとして使うので、margin ぶんだけ外へ膨らませる（ポリゴンから
    うっすら出ている状態）。q=1.0 なら全頂点を包む。
    胴の長さは「軸方向の端 − √(r²-d²)」の q 分位から出す。
    丸い端のぶんを差し引かないと、いちばん端の頂点が球から外れる。

    center_mode:
      "centroid" … 軸は頂点の重心を通す（ガード用。面に沿わせる）
      "midrange" … 軸は断面の「範囲の中央」を通す。太もものように内側に
                   頂点が密な部位は重心が内へ寄り、外側を包むために半径が
                   2割太った（モデル C: 重心軸 r1.34 ／ 中央軸 r1.1、手置き 1.09）。"""
    d0 = Vector(p1) - Vector(p0)
    if axis_dir is not None:
        d0 = Vector(axis_dir)
    if d0.length < 1e-6 or not verts:
        return None
    z = d0.normalized()
    basis = _ap_frame_from_dir(z)
    o0 = Vector(p0)
    if center_mode == "midrange":
        xa = Vector(basis.col[0]).normalized()
        ya = Vector(basis.col[1]).normalized()
        us = [(v - o0).dot(xa) for v in verts]
        ws = [(v - o0).dot(ya) for v in verts]
        org = o0 + xa * _ap_trim_mid(us, q) + ya * _ap_trim_mid(ws, q)
    else:
        pc = sum(verts, Vector((0.0, 0.0, 0.0))) / len(verts)
        org = o0 + ((pc - o0) - z * ((pc - o0).dot(z)))
    ts = [(v - org).dot(z) for v in verts]
    ds = [((v - org) - z * t).length for v, t in zip(verts, ts)]
    r = max(min_r, _ap_percentile(ds, q) * (1.0 + margin))
    tc = _ap_trim_mid(ts, q)
    need = [max(0.0, abs(t - tc) - (max(0.0, r * r - d * d)) ** 0.5)
            for t, d in zip(ts, ds)]
    half = _ap_percentile(need, q)
    return org + z * tc, basis, r, max(0.0, half * 2.0)


def _ap_point_line_dist(p, c, z):
    """点 p から、c を通り向き z の直線までの距離。"""
    d = Vector(p) - Vector(c)
    return (d - z * d.dot(z)).length


def _ap_guard_fit_inside(bands, zdir, axis_pt, cloth_info, gap, floor_ratio=0.5,
                         sphere=False):
    """ガードを布剛体の内側面より内側へ収める。

    bands: [(中心, 半径, 胴の長さ)]、zdir: 長軸の向き、axis_pt: 部位ボーン上の1点。
    cloth_info: [(布剛体の中心, 布剛体の厚み半分)]。

    布剛体は体の表面に貼り付いているので、表面を包んだガードは必ず布剛体と
    重なる。静止状態で重なると再生した瞬間に押し出されて布が震える。
    そこで各ガードについて、近くの布剛体の中心までの距離から（布の厚み＋gap）を
    引いた値を半径の上限にする。上限が小さすぎて floor を割るときは、半径を
    削る代わりに**ガードを部位ボーンの軸へ向けて沈める**（手付けの受け剛体が
    皮膚のやや内側に置いてあるのと同じ）。
    返り値 ([(中心, 半径, 胴の長さ)], 収めきれなかった本数)。"""
    z = Vector(zdir).normalized()
    out, stuck = [], 0
    for c, r, h in bands:
        c = Vector(c)
        r0 = r
        for _it in range(8):
            lim = None
            for cc, th in cloth_info:
                if sphere:
                    d = (cc - c).length
                else:
                    t = (cc - c).dot(z)
                    if abs(t) > h * 0.5 + r + th:
                        continue            # 軸方向に離れている布は関係ない
                    d = _ap_point_line_dist(cc, c, z)
                cand = d - th - gap
                if lim is None or cand < lim:
                    lim = cand
            if lim is None or lim >= r:
                break
            if lim >= r0 * floor_ratio:
                r = lim
                break
            # 沈める：中心から部位ボーン軸への向きへ (r - lim) だけ移動
            ap = Vector(axis_pt)
            radial = (c - ap) - z * ((c - ap).dot(z))
            if radial.length < 1e-4:
                r = max(r0 * floor_ratio, lim, 1e-3)
                if lim < r:
                    stuck += 1
                break
            step = min(radial.length, max(0.0, r - lim))
            c = c - radial.normalized() * step
            if step < 1e-5:
                r = max(r0 * floor_ratio, 1e-3)
                stuck += 1
                break
        out.append((c, max(1e-3, r), h))
    return out, stuck


_AP_GUARD_HUGE_KEY = "mmd_pbe_guard_huge"       # 大きく作ったガード（布のすぐ内側まで広げたもの）の目印


def _ap_guard_huge_bands(p0, p1, t_lo, t_hi, cloth_pts, gap, rows=0, side_fn=None, r_cap=None, min_r=0.02,
                         cross=0.0):
    """布のすぐ内側まで広げた、大きなガードのカプセルを返す。[(中心, 半径, 胴の長さ)]。向きはボーン方向。

    VRChat の「クソデカコライダー」（揺れ物を内側へ通さない大きな壁を、スカートのすぐ内側に置く）と同じ考え方。
    体の太さではなく、布までの空きで大きさを決める。布とは「つかず離れず」（gap だけ空ける）。
    MMD の衝突はグループ単位で、列ごとに別の壁は持てないので、部位（足・下半身など）ごとに、
    布に触れないいちばん大きいカプセルを置く。

    ・p0→p1 がボーン。t_lo〜t_hi（p0 からの距離）が、布がかぶっている範囲。rows 段に分ける（0 なら自動）
    ・cloth_pts は布剛体の頂点と中心（numpy 配列 N×3）。半径 = 軸の上の点から布までの最短距離 − gap
    ・中心は、広くなる向きへずらしてよい。ただしボーンがガードの中（半径の 7 割以内）に残る範囲まで
    ・side_fn(点) は、体の中心面からの距離（自分の側が正）。左右の部位は、中心面を越えるのを半径の cross 倍までにする
      （0 なら越えない、1 なら制限なし。越えすぎると、足を上げたとき反対側のスカートまで持ち上がる）
    ・r_cap は半径の上限"""
    import numpy as np
    p0, p1 = Vector(p0), Vector(p1)
    ax = p1 - p0
    if ax.length < 1e-6 or cloth_pts is None or len(cloth_pts) == 0:
        return []
    n = ax.normalized()
    na = np.array(n, dtype=np.float64)
    span = max(1e-4, t_hi - t_lo)
    # 軸に垂直な 8 方向
    u = n.orthogonal().normalized()
    w = n.cross(u).normalized()
    dirs = [(u * math.cos(k * math.pi / 4.0) + w * math.sin(k * math.pi / 4.0)) for k in range(8)]

    def clear(p):
        d = cloth_pts - np.array(p, dtype=np.float64)
        return float(np.sqrt((d * d).sum(axis=1).min()))

    def radius(c, hc):
        r = min(clear(c - n * hc), clear(c), clear(c + n * hc)) - gap
        if side_fn is not None and cross < 0.999:
            r = min(r, side_fn(c) / max(1e-3, 1.0 - cross))
        if r_cap is not None:
            r = min(r, r_cap)
        return r

    r_mid = radius(p0 + n * ((t_lo + t_hi) * 0.5), 0.0)
    if rows <= 0:
        rows = 1 if span <= max(r_mid, min_r) else max(2, min(5, int(round(span / max(r_mid, min_r)))))
    out = []
    for i in range(rows):
        ta = t_lo + span * i / rows
        tb = t_lo + span * (i + 1) / rows
        c0 = p0 + n * ((ta + tb) * 0.5)
        half = (tb - ta) * 0.5
        c, hc = c0.copy(), half
        r = radius(c, hc)
        # 広くなる向きへ中心をずらす。胴は「段の長さ − 丸い端のぶん」なので、半径が決まったら胴を短くして探し直す
        for _round in range(4):
            step = max(min_r, abs(r), half) * 0.5
            for _it in range(48):
                best = None
                for d in dirs:
                    c2 = c + d * step
                    r2 = radius(c2, hc)
                    if r2 <= r + 1e-5:
                        continue
                    if (c2 - c0).length > 0.7 * r2:
                        continue            # ボーンがガードの外へ出てしまう
                    if best is None or r2 > best[0]:
                        best = (r2, c2)
                if best is None:
                    step *= 0.5
                    if step < 0.005 * max(min_r, abs(r)):
                        break
                else:
                    r, c = best
            hc2 = max(0.0, half - 0.5 * max(r, 0.0))
            if abs(hc2 - hc) < 1e-4:
                break
            hc = hc2
            r = radius(c, hc)
        if r < min_r:
            continue
        out.append((c, r, 2.0 * hc))
    # 細すぎる段は作らない（足の付け根のように布がすぐそばにある所。そこは下半身のガードが受ける）
    if out:
        rmax = max(r for _c, r, _h in out)
        out = [b for b in out if b[1] >= 0.35 * rmax]
    return out


def _ap_enclose_capsule_bands(verts, p0, p1, rows=1, scale=1.0, min_r=0.005,
                              split_min=0.0, q=1.0, center_mode="centroid", bulge=0.08):
    """ボーン区間に沿って、頂点群を必ず内側に入れるカプセルを rows 本返す。

    [(中心, 半径, 胴の長さ)]。向きはボーン方向（長軸）。

    ・半径は軸からの距離の最大。分位で切らない。ガードは覆うのが仕事で、
      取り残した所から布が体へ入ってしまう。
    ・胴の長さは「軸方向の端 − その頂点の深さで許される端の余裕 √(r²-d²)」の
      最大から出す。丸い端のぶんを差し引かないと、いちばん端の頂点が
      球から外れる。
    ・rows>1 なら頂点の広がりを等分し、段ごとに同じやり方で包む。
      段を細かくするほど、ひとつの大きな筒ではなく
      「面に沿って並んだ小さいカプセルの列」になる。"""
    axis = Vector(p1) - Vector(p0)
    blen = axis.length
    if blen < 1e-6 or not verts:
        return []
    z = axis.normalized()
    o0 = Vector(p0)
    rows = max(1, int(rows))
    # 段に切る範囲は「頂点が実際に広がっている範囲」。ボーン長で切ると、
    # 下半身のように短いボーンでは区間外の頂点が端の段へ集まり、
    # そこだけ極端に太い1本になってしまう。
    ts_all = [(v - o0).dot(z) for v in verts]
    tmin, tmax = min(ts_all), max(ts_all)
    span = max(1e-6, tmax - tmin)
    step = span / rows
    buckets = [[] for _ in range(rows)]
    for v, t in zip(verts, ts_all):
        i = int((t - tmin) / step)
        buckets[min(rows - 1, max(0, i))].append(v)
    # 長軸に直交する2軸（断面を測る座標）
    basis = _ap_frame_from_dir(axis)
    xa = Vector(basis.col[0]).normalized()
    ya = Vector(basis.col[1]).normalized()

    def fit(keep):
        """keep を包むカプセル (中心, 半径, 胴の長さ)。
        軸はボーンと平行な直線で、keep の重心（centroid）か
        断面の範囲の中央（midrange）を通す。q は包む分位（1.0 で全部）。"""
        if center_mode == "midrange":
            us = [(v - o0).dot(xa) for v in keep]
            ws = [(v - o0).dot(ya) for v in keep]
            org = o0 + xa * _ap_trim_mid(us, q) + ya * _ap_trim_mid(ws, q)
        elif center_mode == "inward":
            # 体の片側の面だけを渡されたとき用。重心に軸を通すと、カプセルが面の上に乗って
            # 半径ぶん外へ出っ張る。軸を重心からボーンのほうへ寄せていき、外への出っ張りが
            # bulge（面までの距離に対する割合）以内に収まる最初の位置に置く。
            # これで外側の面は選んだ面に沿い、胴体は体の内側へ伸びる。
            pc = sum(keep, Vector((0.0, 0.0, 0.0))) / len(keep)
            rad = (pc - o0) - z * ((pc - o0).dot(z))
            dc = rad.length
            if dc > 1e-6:
                u = rad / dc
                pr = [((v - o0) - z * ((v - o0).dot(z))) for v in keep]
                ru = max(p.dot(u) for p in pr)
                best, best_p = dc, None
                for k in range(21):
                    d = dc * (1.0 - k / 20.0)
                    cc = u * d
                    rr = max((p - cc).length for p in pr)
                    over = d + rr - ru          # 選んだ面より外へ出る量
                    if best_p is None or over < best_p:
                        best, best_p = d, over
                    if over <= bulge * max(ru, 1e-6):
                        best = d
                        break
                org = o0 + u * best
            else:
                org = o0.copy()
        else:
            pc = sum(keep, Vector((0.0, 0.0, 0.0))) / len(keep)
            org = o0 + ((pc - o0) - z * ((pc - o0).dot(z)))
        ts = [(v - org).dot(z) for v in keep]
        ds = [((v - org) - z * t).length for v, t in zip(keep, ts)]
        r = max(min_r, _ap_percentile(ds, q) * scale)
        tc = _ap_trim_mid(ts, q)
        need = [max(0.0, abs(t - tc) - (max(0.0, r * r - d * d)) ** 0.5)
                for t, d in zip(ts, ds)]
        half = _ap_percentile(need, q)
        return org + z * tc, r, max(0.0, half * 2.0)

    out = []
    for sl in buckets:
        if len(sl) < 4:
            continue
        done = False
        if split_min > 0.0:
            # 断面が扁平な段は、広いほうの軸で2つに分けて面に沿わせる。
            # ブーツの張り出しのように片側へ広がった段を1本で包むと、
            # 半径がその張り出しぶん太って体から浮いてしまう。
            cx = sum((v - o0).dot(xa) for v in sl) / len(sl)
            cy = sum((v - o0).dot(ya) for v in sl) / len(sl)
            hx = max(abs((v - o0).dot(xa) - cx) for v in sl)
            hy = max(abs((v - o0).dot(ya) - cy) for v in sl)
            if hx >= hy:
                ax2, c2, wide, narrow = xa, cx, hx, hy
            else:
                ax2, c2, wide, narrow = ya, cy, hy, hx
            if wide > max(1e-6, narrow) * split_min:
                lo_s = [v for v in sl if (v - o0).dot(ax2) <= c2]
                hi_s = [v for v in sl if (v - o0).dot(ax2) > c2]
                if len(lo_s) >= 4 and len(hi_s) >= 4:
                    out.append(fit(lo_s))
                    out.append(fit(hi_s))
                    done = True
        if not done:
            out.append(fit(sl))
    return out


def _ap_capsule_cover(points, shapes, z):
    """points のうち、shapes [(中心, 半径, 胴の長さ)]（長軸の向き z）のどれかに入っている割合。"""
    if not points or not shapes:
        return 0.0
    try:
        import numpy as np
    except Exception:
        np = None
    if np is not None:
        P = np.array([[p.x, p.y, p.z] for p in points], dtype="f8")
        zz = np.array([z.x, z.y, z.z], dtype="f8")
        ok = np.zeros(len(P), dtype=bool)
        for c, r, h in shapes:
            D = P - np.array([c.x, c.y, c.z], dtype="f8")
            t = np.clip(D @ zz, -h * 0.5, h * 0.5)
            R = D - t[:, None] * zz[None, :]
            ok |= (R * R).sum(axis=1) <= (r + 1e-4) ** 2
        return float(ok.mean())
    n = 0
    for p in points:
        for c, r, h in shapes:
            d = p - c
            t = max(-h * 0.5, min(h * 0.5, d.dot(z)))
            if (d - z * t).length <= r + 1e-4:
                n += 1
                break
    return n / len(points)


def _ap_count_in_round_rigids(points, objs, slack=0.01):
    """points のうち、objs（球・カプセルの剛体）のどれかに入っている数。
    表面ちょうどの点が丸め誤差で外れないよう、半径に slack（割合）の余裕を持たせる。"""
    shapes = []
    for o in objs:
        seg = _ap_round_seg(o)
        if seg is not None:
            shapes.append(seg)
    n = 0
    for p in points:
        for a, b, r in shapes:
            ab = b - a
            d2 = ab.length_squared
            t = 0.0 if d2 < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / d2))
            if (p - (a + ab * t)).length <= r * (1.0 + slack) + 1e-4:
                n += 1
                break
    return n


def _ap_guard_patch_bands(verts, p0, p1, cloth_info, gap, floor_ratio=0.5, scale=1.0,
                          max_caps=12, max_eval=1200, tol=0.05, fit_final=True):
    """選んだ範囲の点（1つの部位ぶん）を覆うカプセルの組を返す。
    戻り値 ([(中心, 半径, 胴の長さ)], 布の内側へ収めきれなかった本数, 覆える割合)。

    1本で包むと、横に広い部位（腰まわりなど）では太い1本になる。太いほど布剛体に届きやすく、
    布の内側へ収めるときに全体が一律に細くされて、布から離れた端まで覆えなくなる。
    そこでボーンのまわりを角度で分け、それぞれを面に沿う細めのカプセルで包んでから布の内側へ収める。
    布に近いカプセルだけが細くなり、ほかは面まで届く。

    ・分け方（角度の数 × ボーン方向の段数 × 境目のずらし）をいくつか試し、
      布の内側へ収めたあとに覆える割合がいちばん高いものから tol 以内で、本数のいちばん少ないものを採る
    ・体の片側だけを選んだとき（角度に 120°以上の空きがある）は、ボーンを中心に、点のある範囲だけを分ける
    ・ぐるりと選んだときは、断面の中心（点の重心）を中心に 360°を分ける
    ・fit_final=False なら、分け方だけを上のやり方で決め、返すカプセルは布の内側へ沈めない（選んだ点を包んだままの形）。
      布の剛体が肌のすぐ外まで厚くしてあるモデルでは、布の内側へ沈めると肌より細くなり、選んだ範囲を覆えない
      （モデル Hのスカートで 54%）。呼び出す側が、作ったあとで布の側の面だけを下げる（4.177.0）"""
    import math
    axis = Vector(p1) - Vector(p0)
    if axis.length < 1e-6 or len(verts) < 4:
        return [], 0, 0.0
    z = axis.normalized()
    o0 = Vector(p0)
    basis = _ap_frame_from_dir(axis)
    xa = Vector(basis.col[0]).normalized()
    ya = Vector(basis.col[1]).normalized()

    def angles(center):
        out = []
        for v in verts:
            d = v - center
            out.append(math.atan2(d.dot(ya), d.dot(xa)) % (2.0 * math.pi))
        return out

    # 片側だけか、ぐるりとか（ボーンから見た角度の、いちばん大きい空き）
    ang = angles(o0)
    srt = sorted(ang)
    gap_a, gap_at = 0.0, 0.0
    for i in range(len(srt)):
        a = srt[i]
        b = srt[(i + 1) % len(srt)] + (2.0 * math.pi if i == len(srt) - 1 else 0.0)
        if b - a > gap_a:
            gap_a, gap_at = b - a, b % (2.0 * math.pi)
    one_sided = gap_a > math.radians(120.0)
    if one_sided:
        start, arc = gap_at, 2.0 * math.pi - gap_a
    else:
        pc = sum(verts, Vector((0.0, 0.0, 0.0))) / len(verts)
        ang = angles(o0 + ((pc - o0) - z * ((pc - o0).dot(z))))
        start, arc = 0.0, 2.0 * math.pi
    rel0 = [(a - start) % (2.0 * math.pi) for a in ang]

    # 試すときは点を間引く（数千点あると遅い）。最後は全部の点で作る
    step = max(1, len(verts) // max_eval)
    ev_idx = list(range(0, len(verts), step))

    def build(n, rows, shift, idx, fit=True):
        """角度を n 個・段を rows に分けて包み、布の内側へ収めたカプセルを返す（fit=False なら収めない）。"""
        w = arc / n
        pieces = [[] for _ in range(n)]
        for i in idx:
            r = rel0[i]
            if not one_sided:
                r = (r + shift * w) % (2.0 * math.pi)
            pieces[min(n - 1, int(r / w))].append(verts[i])
        shapes, stuck = [], 0
        for sv in pieces:
            if len(sv) < 4:
                continue
            bands = _ap_enclose_capsule_bands(sv, p0, p1, rows, scale, split_min=0.0,
                                              center_mode="inward")
            if not bands:
                continue
            if fit:
                bands, st = _ap_guard_fit_inside(bands, z, p0, cloth_info, gap, floor_ratio)
                stuck += st
            shapes += [(Vector(c), r, h) for c, r, h in bands]
        return shapes, stuck

    ev_pts = [verts[i] for i in ev_idx]
    cands = []
    for n in (1, 2, 3, 4, 6, 8):
        for rows in (1, 2, 3):
            if n * rows > max_caps:
                continue
            for shift in ((0.0,) if (one_sided or n == 1) else (0.0, 0.5)):
                shapes, _st = build(n, rows, shift, ev_idx)
                if not shapes:
                    continue
                cands.append((_ap_capsule_cover(ev_pts, shapes, z), len(shapes), n, rows, shift))
    if not cands:
        return [], 0, 0.0
    best = max(c[0] for c in cands)
    ok = [c for c in cands if c[0] >= best - tol]
    ok.sort(key=lambda c: (c[1], -c[0]))
    _cov, _k, n, rows, shift = ok[0]
    shapes, stuck = build(n, rows, shift, range(len(verts)), fit=fit_final)
    return shapes, stuck, _ap_capsule_cover(verts, shapes, z)


_AP_BODY_SPEC = [
    # ボーン名候補,          形状,      太さ倍率, 長さ倍率, 長軸の向き
    (("頭",),                "SPHERE",  0.33, 1.00, "BONE"),
    (("首",),                "CAPSULE", 0.78, 1.61, "BONE"),
    (("上半身2", "上半身２"), "CAPSULE", 0.38, 0.88, "WORLD_X"),
    (("上半身1", "上半身１"), "CAPSULE", 0.50, 1.00, "WORLD_X"),
    (("上半身",),            "CAPSULE", 0.58, 0.98, "WORLD_X"),
    (("下半身",),            "CAPSULE", 0.57, 0.86, "WORLD_X"),
    (("{S}肩",),             "CAPSULE", 0.60, 1.43, "BONE"),
    (("{S}腕",),             "CAPSULE", 0.72, 1.08, "BONE"),
    (("{S}ひじ", "{S}ヒジ"),  "CAPSULE", 1.35, 1.19, "BONE"),
    (("{S}手首",),           "CAPSULE", 1.10, 1.32, "BONE"),
    (("{S}足", "{S}脚"),      "CAPSULE", 0.96, 1.00, "BONE"),
    (("{S}ひざ", "{S}ヒザ"),  "CAPSULE", 0.98, 1.00, "BONE"),
    (("{S}足首",),           "CAPSULE", 0.39, 1.00, "BONE"),
]


def _ap_side_variants(template, side):
    """「{S}腕」と side="L" から、実際に試すボーン名候補を並べて返す。

    mmd_tools でPMXを読み込むと 左腕 は 腕_L になるなど、
    モデルによって左右の書き方が違うので候補を総当たりする。"""
    base = template.replace("{S}", "")
    if not side:
        return [base]
    jp = "左" if side == "L" else "右"
    return [jp + base, "%s_%s" % (base, side), "%s.%s" % (base, side),
            "%s_%s" % (base, side.lower()), "%s.%s" % (base, side.lower())]


def _ap_resolve_body_bones(arm):
    """型紙から、このアーマチュアに実在するボーンだけを拾って返す。
    [(ボーン名, 形状, 太さ倍率, 長さ倍率, 長軸の向き)]（型紙の並び＝上から下）。"""
    out = []
    seen = set()
    for cands, shape, scale, lscale, axis in _AP_BODY_SPEC:
        for c in cands:
            sides = ("L", "R") if "{S}" in c else ("",)
            for sd in sides:
                hit = None
                for nm in _ap_side_variants(c, sd):
                    if nm in seen:
                        hit = None
                        break
                    pb = arm.pose.bones.get(nm)
                    if pb is not None and not getattr(pb, "is_mmd_shadow_bone", False):
                        hit = nm
                        break
                if hit is None:
                    continue
                seen.add(hit)
                out.append((hit, shape, scale, lscale, axis))
    return out


def _ap_bone_tail(arm, pb):
    """ボーン自身の tail をワールド座標で返す。tail が潰れていれば子から推定。

    MMDの上半身2のように子ボーンが腕まで伸びているボーンでは、
    子の最遠点（_ap_bone_end）を使うと剛体が横へ広がってしまうため、
    体の基礎剛体ではこちらを使う。"""
    mw = arm.matrix_world
    head = mw @ pb.head
    t = mw @ pb.tail
    if (t - head).length > 1e-5:
        return t
    return _ap_bone_end(arm, pb)


def _ap_is_dummy_tip(pb):
    """PMX で先の位置が無い末端ボーンか（mmd_tools は、真上へ長さ 1 の仮の先を付ける。mmd_bone.is_tip）。
    仮の先の向きは形と関係が無いので、剛体の向きや長さに使わない。"""
    try:
        if not pb.mmd_bone.is_tip:
            return False
    except Exception:
        return False
    return not [c for c in pb.children if not getattr(c, "is_mmd_shadow_bone", False)]


def _ap_bone_end(arm, pb):
    """ボーンの「実質の終点」をワールド座標で返す。

    MMDの腕のように tail が短く切られているボーンでも剛体の長さが実形状に
    合うように、子ボーンがあればその head を終点として使う。
    先の位置の無い末端ボーン（_ap_is_dummy_tip）は、親の向きのまま、親と同じ長さだけ伸ばす
    （モデル B のジャケットの一番下の段が、仮の先＝真上の向きで作られ、ロールから最大 42° ずれていた。
    ユーザー指摘 2026-11-27「ボーンロールに対して剛体とジョイントが沿っていない」）。"""
    mw = arm.matrix_world
    head = mw @ pb.head
    kids = [c for c in pb.children if not getattr(c, "is_mmd_shadow_bone", False)]
    if kids:
        best = max(kids, key=lambda c: (c.head - pb.head).length)
        p = mw @ best.head
        if (p - head).length > 1e-5:
            return p
    par = pb.parent
    if par is not None and _ap_is_dummy_tip(pb):
        d = (mw @ pb.head) - (mw @ par.head)
        if d.length > 1e-5:
            return head + d
    t = mw @ pb.tail
    if (t - head).length < 1e-6:
        return head + Vector((0.0, 0.0, 0.05))
    return t


def _ap_descendant_bone_names(pb, limit=None):
    """pb とその子孫のボーン名集合（体の剛体を作るときに手指などを含めるため）。"""
    out = {pb.name}
    stack = list(pb.children)
    while stack:
        c = stack.pop()
        if getattr(c, "is_mmd_shadow_bone", False):
            continue
        if limit is not None and c.name in limit:
            continue
        out.add(c.name)
        stack.extend(c.children)
    return out
