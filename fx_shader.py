# -*- coding: utf-8 -*-
"""見た目の設定（look.txt）から、MME のエフェクト（.fx）を作る。

ビューア（MMD Setup Studio Viewer）の「シェーダー」カードで調整した値は、モデルの隣の
<モデル名>.look.txt に書かれる。ここではそれを読み、MMD＋MME で同じ見た目になる .fx を
1 本作る。bpy は使わない（ビューア側のテストからも読み込むため）。

外から使うのは次の 5 つ。
    parse_look(text)            look.txt の中身 → 設定（dict）
    format_look(look)           設定 → look.txt の中身（ビューアと同じ文字列）
    build_fx(look, materials)   設定 → .fx の中身（str。保存は cp932 で）
    subset_text(indices)        材質の番号の並び → MME の Subset の書き方
    build_files(look, stem)     設定 → 配る形のファイル一式（モデルの隣の .emd と、fx フォルダの .fx）

設定の形:
    {"enabled": bool,
     "groups": [{"name": str, "shade_pos": float, ...}, ...],   先頭が既定のグループ
     "materials": {材質の番号: グループの番号}}                  無い材質は既定（0）

look.txt の決まり（ビューアの viewer/shader_look.cpp と同じ。変えるときは両方）:
    1 行 1 つの「名前=値」。[group] でグループが始まり、[materials] のあとは「材質=グループ」。
    数値は小数 3 桁、色は「r,g,b」。知らない行は飛ばし、範囲の外は丸める。
"""

import os
import re
import shutil

try:
    from . import fx_surface
except ImportError:  # アドオンの外（テスト）から読み込むとき
    import fx_surface

# (名前, 種類, 既定, 最小, 最大)。種類: f 数値 / c 色 / b 入切 / i 番号 / s 文字。
# 並びは look.txt に書く順。ビューアの kLookFields と同じにすること。
_BASE_FIELDS = (
    ("shade_pos", "f", 0.5, 0.0, 1.0),        # 明暗の境目の位置
    ("shade_soft", "f", 0.05, 0.0, 1.0),      # 境目のやわらかさ
    ("shadow_strength", "f", 1.0, 0.0, 1.0),  # 影の濃さ
    ("shadow_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),  # 影に掛ける色
    ("shadow_self", "f", 0.0, 0.0, 1.0),      # 影に元の色をもう一度掛ける強さ
    ("toon_mix", "f", 1.0, 0.0, 1.0),         # 材質のトゥーンの色を影に掛ける強さ
    ("sss_strength", "f", 0.0, 0.0, 1.0),     # 影の縁の色の強さ（表面下散乱・白飛び。0 で切）
    ("sss_color", "c", (1.0, 0.7, 0.6), 0.0, 1.0),  # 影の縁に掛ける色
    ("sss_width", "f", 0.06, 0.005, 0.5),     # 影の縁の線の幅（明暗の 0〜1 の中での幅）
    ("sss_vivid", "f", 0.0, 0.0, 1.0),        # 色を掛けるかわりに、元の色の彩度を上げる割合（白飛び）
    ("sss_bleed", "f", 0.5, 0.0, 1.0),        # 影の中へにじむ（0 は縁の線だけ、1 は影の奥まで広がる）
    ("selfshadow", "f", 1.0, 0.0, 1.0),       # セルフシャドウの濃さ（0 で受けない）
    ("spec_scale", "f", 1.0, 0.0, 4.0),       # スペキュラの倍率
    ("spec_power", "f", 1.0, 0.1, 8.0),       # スペキュラの鋭さの倍率
    ("spec_toon", "f", 0.0, 0.0, 1.0),        # スペキュラをくっきりさせる
    ("spec_own", "b", False, 0, 1),           # スペキュラの色を自分で決める（材質のスペキュラが 0 でも出る）
    ("spec_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),  # その色
    ("sphere_scale", "f", 1.0, 0.0, 4.0),     # スフィアの倍率
    ("rim_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    ("rim_strength", "f", 0.0, 0.0, 2.0),
    ("rim_width", "f", 0.3, 0.01, 1.0),
    ("fill_strength", "f", 0.0, 0.0, 1.0),    # 視線の向きのフィルライト
    ("edge_own", "b", False, 0, 1),           # 輪郭線を fx で描く（MMD の輪郭線は消す）
    ("edge_width", "f", 1.0, 0.0, 5.0),
    ("edge_color", "c", (0.0, 0.0, 0.0), 0.0, 1.0),
    ("edge_trace", "f", 0.0, 0.0, 1.0),       # 輪郭線に材質の色を混ぜる（色トレス）
    ("normal_follow", "f", 0.0, 0.0, 1.0),    # 法線を光の向きへ寄せる（顔向け）
    ("through_show", "b", False, 0, 1),       # 髪ごしに見せる（眉・目のグループに入れる）
    ("through_hair", "f", 0.0, 0.0, 1.0),     # 髪として透かす強さ（髪のグループに入れる。0 で切）
    ("fake_cast", "b", False, 0, 1),          # 落とす影: 影を落とす側（髪など）
    ("fake_strength", "f", 0.0, 0.0, 1.0),    # 受ける側の、影の濃さ（顔・目・眉など。0 で切）
    ("fake_offset", "f", 0.6, -3.0, 3.0),     # 下へずらす量（MMD の長さ。負で上）。影を落とす側のグループの値
    ("fake_x", "f", 0.0, -3.0, 3.0),          # 横へずらす量（正面から見て右が正）。影を落とす側のグループの値
    ("fake_soft", "f", 0.2, 0.0, 1.0),        # ふちのぼかし
    ("fake_gap", "f", 0.05, 0.0, 2.0),        # これより手前にある物だけを影にする（MMD の長さ。自分自身の影を防ぐ）
    ("fake_hide", "b", False, 0, 1),          # 見せない（落とす影の形だけに使う。これだけで影を落とす側になる）
    ("fake_alpha", "f", 0.01, 0.0, 1.0),      # 見せない材質の形: 画像のアルファがこれより薄い所は、影にしない
    ("fake_light", "b", False, 0, 1),         # 影を落とす材質が照明を受ける（自分のグループの明暗で光の当たる所は、影にしない）
    ("fake_light_shift", "f", 0.0, -0.5, 0.5), # 照明を受けるときの、影の出やすさ（影の範囲に足す。正で影が広く出る）
    ("fake_light_mode", "i", 0, 0, 1),        # 照明の決め方: 0 グループの明暗（SDF）/ 1 光の角度（左右）
    ("fake_light_angle", "f", 10.0, 0.0, 80.0), # 光の角度で決めるとき、影を出し始める角度（度。正面から横へ）
    ("fake_front", "f", 0.0, 0.0, 1.0),       # 受ける側: 顔の横を向いた面で影を消す量（こめかみ・耳で影が引き伸びるのを防ぐ）
    ("plane_shadow", "b", False, 0, 1),       # 影の板として重ねる（乗算）。板の形のまま、下の色に影色を掛ける
)
# 質感の項目（fx_surface.py）を足し、文字の項目を最後に置く。
FIELDS = _BASE_FIELDS + fx_surface.FIELDS + (
    ("hint_texture", "s", "", 0, 0),          # 明暗のヒント画像（.fx から見た場所）
    ("shadow_texture", "s", "", 0, 0),        # 影の色の画像
) + tuple((key, "s", "", 0, 0) for key, _address in fx_surface.TEXTS)

LOOK_SUFFIX = ".look.txt"


def default_group(name="既定"):
    group = {"name": name}
    for key, _kind, default, _lo, _hi in FIELDS:
        group[key] = default
    return group


def _clamp(value, lo, hi):
    return lo if value < lo else (hi if value > hi else value)


def _read_value(kind, text, lo, hi):
    """読めなければ None。数値は小数 3 桁に丸める（書く桁と同じにして、往復で変わらないように）。"""
    try:
        if kind == "f":
            return round(_clamp(float(text), lo, hi), 3)
        if kind == "c":
            parts = [round(_clamp(float(p), lo, hi), 3) for p in text.split(",")]
            return tuple(parts) if len(parts) == 3 else None
        if kind == "b":
            return int(text) != 0
        if kind == "i":
            return int(_clamp(int(text), lo, hi))
    except ValueError:
        return None
    return text


def parse_look(text):
    look = {"enabled": False, "groups": [], "materials": {}}
    fields = {key: (kind, lo, hi) for key, kind, _d, lo, hi in FIELDS}
    section = ""
    pairs = []
    for line in text.replace("\r", "").split("\n"):
        line = line.strip()
        if line == "[group]":
            section = "group"
            look["groups"].append(default_group("グループ %d" % len(look["groups"])))
            continue
        if line == "[materials]":
            section = "materials"
            continue
        key, equals, value = line.partition("=")
        if not equals:
            continue
        key, value = key.strip(), value.strip()
        if section == "":
            if key == "enabled":
                look["enabled"] = _read_value("b", value, 0, 1) is True
        elif section == "group":
            group = look["groups"][-1]
            if key == "name":
                if value:
                    group["name"] = value
            elif key in fields:
                kind, lo, hi = fields[key]
                read = _read_value(kind, value, lo, hi)
                if read is not None:
                    group[key] = read
        else:
            try:
                pairs.append((int(key), int(value)))
            except ValueError:
                pass
    if not look["groups"]:
        look["groups"].append(default_group())
    for material, group in pairs:
        # 既定（0）は書かなくても同じなので持たない。無いグループも捨てる。
        if material >= 0 and 0 < group < len(look["groups"]):
            look["materials"][material] = group
    return look


def _write_value(kind, value):
    if kind == "f":
        return "%.3f" % value
    if kind == "c":
        return "%.3f,%.3f,%.3f" % tuple(value)
    if kind == "b":
        return "1" if value else "0"
    if kind == "i":
        return "%d" % value
    return value


def format_look(look):
    lines = ["mds_look=1", "enabled=%d" % (1 if look["enabled"] else 0)]
    for group in look["groups"]:
        lines.append("[group]")
        lines.append("name=" + group["name"])
        for key, kind, _d, _lo, _hi in FIELDS:
            lines.append("%s=%s" % (key, _write_value(kind, group[key])))
    lines.append("[materials]")
    for material in sorted(look["materials"]):
        lines.append("%d=%d" % (material, look["materials"][material]))
    return "\n".join(lines) + "\n"


def subset_text(indices):
    """[0,1,2,5,7,8] → "0-2,5,7-8"（MME のテクニックの Subset の書き方）。"""
    parts = []
    run = []
    for index in sorted(set(indices)) + [None]:
        if run and index is not None and index == run[-1] + 1:
            run.append(index)
            continue
        if run:
            parts.append(str(run[0]) if len(run) == 1 else "%d-%d" % (run[0], run[-1]))
        run = [index]
    return ",".join(parts)


# ---- .fx の部品 ---------------------------------------------------------------
# MME が値を入れてくれる変数（セマンティクスと、決まった名前の bool）と、共通の頂点シェーダー。
_HEADER = """\
// ------------------------------------------------------------
//  MMD Setup Studio が書き出したエフェクト（MME 用）
//  ビューア（MMD Setup Studio Viewer）の「シェーダー」カードで調整した値から作っている。
//  値を変えるときは、ビューアで調整して書き出し直すか、下の G0_〜 の数値を直す。
// ------------------------------------------------------------
float4x4 WorldViewProjMatrix : WORLDVIEWPROJECTION;
float4x4 WorldMatrix : WORLD;
float4x4 ViewMatrix : VIEW;
float4x4 ViewProjMatrix : VIEWPROJECTION;
float4x4 LightWorldViewProjMatrix : WORLDVIEWPROJECTION < string Object = "Light"; >;

float3 LightDirection : DIRECTION < string Object = "Light"; >;
float3 CameraPosition : POSITION < string Object = "Camera"; >;

float4 MaterialDiffuse : DIFFUSE < string Object = "Geometry"; >;
float3 MaterialAmbient : AMBIENT < string Object = "Geometry"; >;
float3 MaterialEmmisive : EMISSIVE < string Object = "Geometry"; >;
float3 MaterialSpecular : SPECULAR < string Object = "Geometry"; >;
float SpecularPower : SPECULARPOWER < string Object = "Geometry"; >;
float3 MaterialToon : TOONCOLOR;
float4 EdgeColor : EDGECOLOR;
float4 GroundShadowColor : GROUNDSHADOWCOLOR;
float3 LightAmbient : AMBIENT < string Object = "Light"; >;
float3 LightSpecular : SPECULAR < string Object = "Light"; >;

// 影の無いところの色（材質の色 × 照明）。MMD の標準の描き方と同じ。
static float3 BaseColor = saturate(MaterialAmbient * LightAmbient + MaterialEmmisive);
static float3 SpecularColor = MaterialSpecular * LightSpecular;

// MME が材質ごとに入れる旗（名前が決まっている）。
bool use_texture;
bool use_subtexture;
bool use_spheremap;
bool use_toon;
bool parthf;
bool transp;
bool spadd;

texture ObjectTexture : MATERIALTEXTURE;
sampler ObjTexSampler = sampler_state {
    texture = <ObjectTexture>;
    MINFILTER = ANISOTROPIC; MAGFILTER = LINEAR; MIPFILTER = LINEAR; MAXANISOTROPY = 8;
    ADDRESSU = WRAP; ADDRESSV = WRAP;
};
texture ObjectSphereMap : MATERIALSPHEREMAP;
sampler ObjSphereSampler = sampler_state {
    texture = <ObjectSphereMap>;
    MINFILTER = LINEAR; MAGFILTER = LINEAR; MIPFILTER = LINEAR;
    ADDRESSU = WRAP; ADDRESSV = WRAP;
};
// セルフシャドウ用の奥行き（MMD が 0 番に入れる）。
sampler ShadowBufSampler : register(s0);

// MMD のセルフシャドウと同じ濃さの決め方（mode1 は一定、mode2 は遠いほど強く）。
#define SHADOW_GAIN_MODE1 1500
#define SHADOW_GAIN_MODE2 8000

struct VS_OUTPUT {
    float4 Pos : POSITION;
    float4 ZCalcTex : TEXCOORD0; // 光から見た位置
    float2 Tex : TEXCOORD1;
    float2 SubTex : TEXCOORD2;   // 追加 UV 1（サブテクスチャ用）
    float3 Normal : TEXCOORD3;
    float3 Eye : TEXCOORD4;      // 頂点からカメラへ
    float2 SpTex : TEXCOORD5;    // スフィア用（カメラから見た法線）
    float4 ScreenPos : TEXCOORD6; // 画面の位置（髪ごしのマスクを引く）
};

VS_OUTPUT MainVS(float4 Pos : POSITION, float3 Normal : NORMAL, float2 Tex : TEXCOORD0,
                 float2 Tex1 : TEXCOORD1) {
    VS_OUTPUT Out = (VS_OUTPUT)0;
    Out.Pos = mul(Pos, WorldViewProjMatrix);
    Out.ScreenPos = Out.Pos;
    Out.ZCalcTex = mul(Pos, LightWorldViewProjMatrix);
    Out.Tex = Tex;
    Out.SubTex = Tex1;
    Out.Normal = normalize(mul(Normal, (float3x3)WorldMatrix));
    Out.Eye = CameraPosition - mul(Pos, WorldMatrix).xyz;
    float2 seen = mul(Out.Normal, (float3x3)ViewMatrix).xy;
    Out.SpTex = seen * float2(0.5, -0.5) + 0.5;
    return Out;
}

// 光から見て、手前に物があるほど 0（影）、無ければ 1。
float ShadowTerm(float4 z) {
    z /= z.w;
    float2 at = float2(1.0 + z.x, 1.0 - z.y) * 0.5;
    float behind = max(z.z - tex2D(ShadowBufSampler, at).r, 0.0);
    float gain = parthf ? SHADOW_GAIN_MODE2 * at.y : SHADOW_GAIN_MODE1;
    float open = 1.0 - saturate(behind * gain - 0.3);
    return any(saturate(at) != at) ? 1.0 : open;
}

// 影のふちの帯: x（0 影〜1 光）が peak の所でいちばん強く、0 と 1 で消える。
float LookEdgeBand(float x, float peak) {
    float t = x < peak ? x / peak : (1.0 - x) / (1.0 - peak);
    return smoothstep(0.0, 1.0, saturate(t));
}

// 面の傾き: 画像の中の場所（at）が 1 動くと、奥行き（z）がどれだけ変わるか。画面の隣の画素との差から出す。
// まわりの点を読むとき、この分だけ比べる奥行きを直す（直さないと、傾いた面・へこんだ所で、まだらになる）。
float2 LookSlope(float2 at, float z) {
    float2 ax = ddx(at), ay = ddy(at);
    float zx = ddx(z), zy = ddy(z);
    float det = ax.x * ay.y - ax.y * ay.x;
    float2 slope = float2(zx * ay.y - ax.y * zy, ax.x * zy - ay.x * zx);
    return abs(det) > 1e-14 ? slope / det : float2(0.0, 0.0);
}

// 落ち影を、決まった広さ（reach）でぼかして読む。影のふちに色を付けるときの、ふちの場所に使う。
static const float2 LookWideSpots[24] = {
    float2(0.144, 0.000), float2(-0.184, 0.169), float2(0.028, -0.322), float2(0.232, 0.303),
    float2(-0.426, -0.075), float2(0.404, -0.257), float2(-0.135, 0.503), float2(-0.258, -0.496),
    float2(0.559, 0.204), float2(-0.582, 0.240), float2(0.280, -0.599), float2(0.207, 0.660),
    float2(-0.624, -0.362), float2(0.733, -0.161), float2(-0.447, 0.636), float2(-0.103, -0.797),
    float2(0.634, 0.534), float2(-0.853, 0.035), float2(0.622, -0.619), float2(-0.042, 0.900),
    float2(-0.592, -0.710), float2(0.938, 0.126), float2(-0.795, 0.553), float2(0.217, -0.965) };

float ShadowWide(float4 z, float reach, float2 slope) {
    z /= z.w;
    float2 at = float2(1.0 + z.x, 1.0 - z.y) * 0.5;
    float gain = parthf ? SHADOW_GAIN_MODE2 * at.y : SHADOW_GAIN_MODE1;
    float open = 0.0;
    for (int i = 0; i < 24; i++) {
        float2 off = LookWideSpots[i] * reach;
        float mine = z.z + clamp(dot(off, slope), -0.004, 0.004); // その場所での、自分の奥行き
        open += 1.0 - saturate(max(mine - tex2D(ShadowBufSampler, at + off).r, 0.0) * gain - 0.3);
    }
    return any(saturate(at) != at) ? 1.0 : open / 24.0;
}

// 自前の輪郭線: 法線の向きに膨らませて、裏側の面だけを描く。太さはカメラからの距離に比例。
struct EDGE_OUTPUT {
    float4 Pos : POSITION;
    float2 Tex : TEXCOORD0;
};

EDGE_OUTPUT OwnEdgeVS(float4 Pos : POSITION, float3 Normal : NORMAL, float2 Tex : TEXCOORD0,
                      uniform float width) {
    EDGE_OUTPUT Out = (EDGE_OUTPUT)0;
    float3 at = mul(Pos, WorldMatrix).xyz;
    float3 out_dir = normalize(mul(Normal, (float3x3)WorldMatrix));
    at += out_dir * (width * 0.0004 * distance(at, CameraPosition));
    Out.Pos = mul(float4(at, 1.0), ViewProjMatrix);
    Out.Tex = Tex;
    return Out;
}
"""

# ExcellentShadow（そぼろ氏の影のエフェクト）との連携。読み込まれているときだけ、その影を使う。
# 受け取るのは、影をぼかし終えた画面の画像（1 が光、0 が影）と、ExShadowSSAO の陰の画像。
# 共有する画像の名前と形式は、向こうの決まりどおりでなければならない。
_EXCELLENT = """\
// ---- ExcellentShadow を読み込んでいるときは、その影を使う（無ければ MMD のセルフシャドウ）----
shared texture2D ScreenShadowMapProcessed : RENDERCOLORTARGET <
    float2 ViewPortRatio = { 1.0, 1.0 };
    int MipLevels = 1;
    string Format = "D3DFMT_R16F";
>;
sampler ExShadowSampler = sampler_state {
    texture = <ScreenShadowMapProcessed>;
    MINFILTER = LINEAR; MAGFILTER = LINEAR; MIPFILTER = NONE;
    ADDRESSU = CLAMP; ADDRESSV = CLAMP;
};
shared texture2D ExShadowSSAOMapOut : RENDERCOLORTARGET <
    float2 ViewPortRatio = { 1.0, 1.0 };
    int MipLevels = 1;
    string Format = "R16F";
>;
sampler ExShadowAoSampler = sampler_state {
    texture = <ExShadowSSAOMapOut>;
    MINFILTER = LINEAR; MAGFILTER = LINEAR; MIPFILTER = NONE;
    ADDRESSU = CLAMP; ADDRESSV = CLAMP;
};
bool Exist_ExcellentShadow : CONTROLOBJECT < string name = "ExcellentShadow.x"; >;
bool Exist_ExShadowSSAO : CONTROLOBJECT < string name = "ExShadowSSAO.x"; >;
float ExShadowTr : CONTROLOBJECT < string name = "ExcellentShadow.x"; string item = "Tr"; >;
float2 ExShadowViewport : VIEWPORTPIXELSIZE;

// 画面の中の、自分の場所。
float2 ExShadowAt(float4 screen) {
    return screen.xy / screen.w * float2(0.5, -0.5) + 0.5 + 0.5 / ExShadowViewport;
}
// 影の外なら 1。画像には、落ち影と一緒に「面の向きの影」（N・L × 3）も入っている。
// ownSide が 1（SDF で面の影を自分で決める顔）なら、その分を引いて落ち影だけにする。
float ExShadowTerm(VS_OUTPUT IN, float3 L, float ownSide) {
    float seen = tex2Dlod(ExShadowSampler, float4(ExShadowAt(IN.ScreenPos), 0.0, 0.0)).r;
    float side = use_toon ? saturate(dot(IN.Normal, L) * 3.0) : 1.0;
    return saturate(seen + (1.0 - side) * ownSide);
}
// ExShadowSSAO の陰（0 なし）。
float ExShadowAo(float4 screen) {
    return Exist_ExShadowSSAO ? tex2Dlod(ExShadowAoSampler, float4(ExShadowAt(screen), 0.0, 0.0)).r : 0.0;
}
"""
_OPEN_MMD = """\
        open = lerp(1.0, ShadowTerm(IN.ZCalcTex), @G@_SelfShadow);
"""
_OPEN_EXCELLENT = """\
        open = lerp(1.0, Exist_ExcellentShadow ? ExShadowTerm(IN, L, @OWN@) : ShadowTerm(IN.ZCalcTex), @G@_SelfShadow);
"""
# ExcellentShadow.x の Tr（小さいほど影が濃い）と、SSAO。効き方は向こうの full_ES.fx に合わせる。
_SHADE_EXCELLENT = """\
    if (selfShadow && Exist_ExcellentShadow) {
        dark *= 1.0 - (1.0 - ExShadowTr) * (use_toon ? 0.2 : 1.0);
@AO@    }
"""
_AO_EXCELLENT = """\
        float exAo = ExShadowAo(IN.ScreenPos);
        float3 exDeep = max(dark - (albedo.rgb - dark + 0.3) * (exAo * 0.2), 0.0);
        albedo.rgb = lerp(albedo.rgb, dark, saturate(exAo * 0.4));
        dark = exDeep;
"""

# グループごとの値と、ピクセルシェーダー。@G@ はグループの頭の名前（G0 など）。
_GROUP_VALUES = """\
// ---- @TITLE@ ----
static const float @G@_ShadePos = @shade_pos@;        // 明暗の境目の位置（0〜1）
static const float @G@_ShadeSoft = @shade_soft@;       // 境目のやわらかさ
static const float @G@_ShadowStrength = @shadow_strength@;  // 影の濃さ
static const float3 @G@_ShadowColor = @shadow_color@;  // 影に掛ける色
static const float @G@_ShadowSelf = @shadow_self@;      // 影に元の色をもう一度掛ける強さ
static const float @G@_ToonMix = @toon_mix@;         // 材質のトゥーンの色を影に掛ける強さ
static const float @G@_SssStrength = @sss_strength@;     // 影の縁の色の強さ
static const float3 @G@_SssColor = @sss_color@;  // 影の縁に掛ける色
static const float @G@_SssWidth = @sss_width@;        // 影の縁の幅
static const float @G@_SssVivid = @sss_vivid@;        // 元の色の彩度を上げる割合
static const float @G@_SssBleed = @sss_bleed@;        // 影の中へにじむ割合
static const float @G@_SelfShadow = @selfshadow@;      // セルフシャドウの濃さ
static const float @G@_SpecScale = @spec_scale@;       // スペキュラの倍率
static const float @G@_SpecPower = @spec_power@;       // スペキュラの鋭さの倍率
static const float3 @G@_SpecOwn = @spec_color@;      // 自分で決めたスペキュラの色（使うときだけ）
static const float @G@_SpecToon = @spec_toon@;        // スペキュラをくっきりさせる
static const float @G@_SphereScale = @sphere_scale@;     // スフィアの倍率
static const float3 @G@_RimColor = @rim_color@;
static const float @G@_RimStrength = @rim_strength@;
static const float @G@_RimWidth = @rim_width@;
static const float @G@_Fill = @fill_strength@;            // 視線の向きのフィルライト
static const float @G@_EdgeWidth = @edge_width@;
static const float3 @G@_EdgeColor = @edge_color@;
static const float @G@_EdgeTrace = @edge_trace@;       // 輪郭線に材質の色を混ぜる
static const float @G@_NormalFollow = @normal_follow@;    // 法線を光の向きへ寄せる
"""

_TEXTURE = """\
texture @G@_@KIND@Texture < string ResourceName = "@FILE@";@MIPS@ >;
sampler @G@_@KIND@Sampler = sampler_state {
    texture = <@G@_@KIND@Texture>;
    MINFILTER = LINEAR; MAGFILTER = LINEAR; MIPFILTER = @MIP@;
    ADDRESSU = @ADDRESS@; ADDRESSV = @ADDRESS@;
};
"""

_GROUP_PS = """\
float4 @G@_PS(VS_OUTPUT IN, uniform bool selfShadow) : COLOR0 {
@HIDE@    float3 L = normalize(-LightDirection);
    float3 N = normalize(IN.Normal);
    float3 V = normalize(IN.Eye);
    float3 P = CameraPosition - IN.Eye;
    float2 uv = IN.Tex;
@M_UV@@MASKS@@M_NORMAL@    N = normalize(lerp(N, L, @G@_NormalFollow));
    float toward = saturate(dot(N, V));
    float2 seenN = mul(N, (float3x3)ViewMatrix).xy;

    // 影の無いところの色: 材質の色 × テクスチャ × スフィア。
    float4 albedo = float4(BaseColor, MaterialDiffuse.a);
    float4 texColor = tex2D(ObjTexSampler, uv);
    if (use_texture)
        albedo *= texColor;
    float4 sphere = tex2D(ObjSphereSampler, use_subtexture ? IN.SubTex : IN.SpTex);
    if (use_subtexture) {
        albedo *= sphere;
    } else if (use_spheremap) {
        if (spadd)
            albedo.rgb += sphere.rgb * @G@_SphereScale;
        else
            albedo.rgb *= lerp(float3(1.0, 1.0, 1.0), sphere.rgb, saturate(@G@_SphereScale));
    }

@M_ALBEDO@    // 明暗: 光の向きと法線から 0（影）〜1（光）。
    float facing = dot(N, L) * 0.5 + 0.5;
    float sdfAmount = 0.0; // SDF が明暗を決めている割合（顔の SDF 影が書く）
@M_FACING@    float softAt = @G@_ShadeSoft; // 境目のやわらかさ
    float edgeAt = 0.0;
    float edgeCut = 1.0; // 影の縁の色を残す割合（「縁の途切れ」が書き換える）
@M_SOFT@@LIT@
    float litRaw = lit; // 描いた影などを重ねる前の明暗
@M_LITMASK@    float open = 1.0; // 落ち影の外なら 1
    float openWide = 1.0; // 落ち影を、影の縁の幅でぼかして読んだもの
    if (selfShadow)
@OPEN@@M_CAST@@OPEN_WIDE@    float litOwn = lit; // 面の向きで決まる明暗（落ち影を重ねる前）
    float fakeLit = 1.0, fakeWide = 1.0, fakeAmount = 0.0; // 落とす影: 光の当たる割合、縁の幅でぼかしたもの、濃さ
    lit = min(lit, open);
@FAKE@
    // 影の色。
    float3 tint = lerp(@G@_ShadowColor, @G@_ShadowColor * albedo.rgb, @G@_ShadowSelf);
    if (use_toon)
        tint *= lerp(float3(1.0, 1.0, 1.0), MaterialToon, @G@_ToonMix);
@DARK@
@M_DARK@@EXCELLENT@    float3 color = lerp(dark, albedo.rgb, lit);
@M_LIT@@SSS@
    // フィルライト: カメラを向いた影の面を少し持ち上げる。
    color += albedo.rgb * (@G@_Fill * toward * toward * (1.0 - lit));

    // スペキュラ。
    float3 specColor = @SPEC_COLOR@;
    float specPower = @SPEC_POWER@;
    float shine = pow(max(dot(N, normalize(L + V)), 0.0), max(specPower * @G@_SpecPower, 0.01));
    shine = lerp(shine, smoothstep(0.45, 0.55, shine), @G@_SpecToon);
    // 顔の SDF 影が明暗を決める所では、影の側のハイライトを消す（SDF の割合の分だけ。SDF の無いグループは今までどおり）。
    color += specColor * (shine * @G@_SpecScale * lerp(1.0, lit, sdfAmount));
@M_GLOSS@
    // リムライト: 輪郭に近いところを光らせる（影の側は半分）。
    float rim = smoothstep(1.0 - @G@_RimWidth, 1.0, 1.0 - toward);
    color += @G@_RimColor * (rim * @G@_RimStrength * (0.5 + 0.5 * lit));

@THROUGH@    return float4(color, albedo.a);
}
"""

_LIT_NUMBER = """\
    float lit = saturate((facing - @G@_ShadePos) / (softAt + 0.001) + 0.5);
    lit = lit * lit * (3.0 - 2.0 * lit);"""
_OPEN_WIDE = """\
    float2 openAt = float2(1.0 + IN.ZCalcTex.x / IN.ZCalcTex.w, 1.0 - IN.ZCalcTex.y / IN.ZCalcTex.w) * 0.5;
    float2 openSlope = LookSlope(openAt, IN.ZCalcTex.z / IN.ZCalcTex.w);
    if (selfShadow@NOT_EXCELLENT@)
        openWide = ShadowWide(IN.ZCalcTex, 0.02 * @G@_SssWidth * (1.0 + 14.0 * @G@_SssBleed) + 0.003 * @cast_soft@, openSlope);
"""
_SSS_MIX = """\
    // 影の縁の色: 影の縁（影の側）に、彩度の高い色の線を置く（表面下散乱・白飛び）。光の側には出さない。
    // 「影の中へにじむ」を上げると、線が影の内側へ向かって、なだらかに広がる。
    // 面の向きの影・落ち影・落とす影を合わせた影の、縁からの深さ（0 縁〜1 届く端）で決める。
    // ほかの影の中に隠れた縁には出さない（いちばん深いものを取る）。
    // sssEdge は明暗の境目の場所、sssSoft は境目のやわらかさ。
@EDGE@    float sssReach = @G@_SssWidth * (1.0 + 14.0 * @G@_SssBleed);
    // ぼかした境目では、境目のまん中をいちばん濃くして、両側へなだらかに消す（sssBlur はくっきりした影では 0）。
    float sssBlur = max(sssSoft - 0.03, 0.0);
    // 途切れは細い線だけに効かせる（広くにじむ縁を途切れさせると、まだら模様になる）。
    float sssThin = saturate(0.08 / (sssReach + sssBlur));
    edgeCut = lerp(1.0, edgeCut, sssThin * sssThin);
    // にじみが影の奥より先まで届くと、影の全体が同じ色になるので、影の深さまでにする。
    float sssOwnReach = min(sssReach, max(sssEdge, 0.05));
    float sssSpan = sssOwnReach * lerp(0.35, 1.0, edgeCut) + sssBlur * 0.5;
    float sssOwn = saturate((sssEdge - facing + (sssSoft - sssBlur) * 0.5) / sssSpan);
    float sssCast = saturate(1.0 - 2.0 * openWide) * step(0.001, @G@_SelfShadow);
    float sssFake = saturate(1.0 - 2.0 * fakeWide) * step(0.001, fakeAmount);
    // にじみ 0 なら、幅いっぱいまで同じ濃さの線。上げると、縁がいちばん濃く、そこからすぐ薄れていく
    //（同じ濃さの所を残すと、内側に帯の端が見える）。
    float sssSolid = 0.9 * pow(1.0 - @G@_SssBleed, 4.0) / (1.0 + 14.0 * @G@_SssBleed) * (sssReach / (sssReach + sssBlur));
    // 影のまん中より暗い所では、色をそのまま出す（影の濃さを下げた落ち影では、その分だけ薄くする）。
    // ぼかした境目は、明るい色、縁の色、影の色の順に、なめらかにつながるように混ぜる。
    float sssLitOwn = saturate((max(litRaw, litOwn) - sssFloor) / max(sssTop - sssFloor, 0.05));
    float sssDarkOwn = saturate(1.5 - 1.5 * sssLitOwn);
    sssDarkOwn *= sssDarkOwn * (3.0 - 2.0 * sssDarkOwn);
    // 落ち影・落とす影の縁にも付けるか（「落ち影・落とす影にも付ける」。細い前髪の影では、両側の縁の線で影が 2 重に見えるので、下げられる）。
    float sssDark = max(sssDarkOwn, min(@G@_SelfShadow, (1.0 + @cast_soft@) * (1.0 - open)) * @sss_cast@);
    sssDark = max(sssDark, fakeAmount * saturate(2.0 - 2.0 * fakeLit) * @sss_cast@);
    float3 sssFade = 1.0 - saturate((float3(sssOwn, sssCast, sssFake) - sssSolid) / (1.0 - sssSolid));
    sssFade = lerp(sssFade * sqrt(sssFade), sssFade * sssFade * (3.0 - 2.0 * sssFade), sssBlur / (sssReach + sssBlur));
    float sssGlow = min(max(sssFade.x, smoothstep(0.0, 1.0, saturate(3.0 * sssLitOwn))), min(sssFade.y, sssFade.z));
    float sssPaint = edgeAt * (1.0 - lit);
    float sssBand = max(sssGlow * sssDark, sssPaint);
    float3 sssUnder = max(color - (albedo.rgb - dark) * (max(min(lit, max(litRaw, litOwn)) - sssFloor, 0.0) * sssDarkOwn), min(color, dark));
    float sssGray = dot(albedo.rgb, float3(0.299, 0.587, 0.114));
    float3 sssVivid = saturate(sssGray + (albedo.rgb - sssGray) * 2.2);
    color = lerp(color, lerp(sssUnder, lerp(albedo.rgb * @G@_SssColor, sssVivid, @G@_SssVivid), sssBand), @G@_SssStrength * edgeCut);
"""
_EDGE_NUMBER = """\
    float sssEdge = @G@_ShadePos, sssSoft = softAt, sssFloor = 0.0, sssTop = 1.0;
"""
_EDGE_HINT = """\
    // ヒント画像の、明るさが変わる所を探す（暗い端と明るい端の中ほど）。
    float sssLow = tex2Dlod(@G@_HintSampler, float4(0.0, 0.5, 0.0, 0.0)).r;
    float sssRise = tex2Dlod(@G@_HintSampler, float4(1.0, 0.5, 0.0, 0.0)).r - sssLow;
    float sssEdge = 0.0;
    float sssStep = 0.5;
    for (int sssI = 0; sssI < 9; sssI++) {
        sssEdge += tex2Dlod(@G@_HintSampler, float4(sssEdge + sssStep, 0.5, 0.0, 0.0)).r < sssLow + sssRise * 0.55 ? sssStep : 0.0;
        sssStep *= 0.5;
    }
    float sssSlope = tex2Dlod(@G@_HintSampler, float4(sssEdge + 0.03, 0.5, 0.0, 0.0)).r - tex2Dlod(@G@_HintSampler, float4(sssEdge - 0.03, 0.5, 0.0, 0.0)).r;
    float sssSoft = clamp(0.09 * sssRise / max(sssSlope, 0.001) - 0.07, 0.02, 1.0);
    // 境目のすぐ下の段の明るさ（段のあるヒント画像では、影の色はここまで）。
    float sssFloor = tex2Dlod(@G@_HintSampler, float4(max(sssEdge - sssSoft * 0.5, 0.0), 0.5, 0.0, 0.0)).r;
    float sssTop = sssLow + sssRise;
"""
_LIT_HINT = """\
    float lit = tex2D(@G@_HintSampler, float2(saturate(facing), 0.5)).r;"""
_DARK_NUMBER = """\
    float3 dark = albedo.rgb * lerp(float3(1.0, 1.0, 1.0), tint, @G@_ShadowStrength);"""
_DARK_TEXTURE = """\
    float3 drawn = tex2D(@G@_ShadowSampler, uv).rgb * BaseColor;
    float3 dark = lerp(albedo.rgb, drawn * tint, @G@_ShadowStrength);"""

_GROUP_EDGE_PS = """\
float4 @G@_EdgePS(EDGE_OUTPUT IN) : COLOR0 {
    float4 texColor = tex2D(ObjTexSampler, IN.Tex);
    float3 traced = BaseColor * 0.5;
    float alpha = MaterialDiffuse.a;
    if (use_texture) {
        traced *= texColor.rgb;
        alpha *= texColor.a; // 抜きのある材質では、抜いた所に線を出さない
    }
    return float4(lerp(@G@_EdgeColor, traced, @G@_EdgeTrace), alpha);
}
"""

_TECHNIQUE = """\
technique @G@_Main@SS@ < string MMDPass = "@PASS@";@SUBSET@ > {
@PASSES@}
"""

_MAIN_PASS = """\
    pass DrawObject {
@STATE@        VertexShader = compile vs_3_0 MainVS();
        PixelShader = compile ps_3_0 @G@_PS(@SSFLAG@);
    }
"""

# ---- 髪ごしに眉・目を見せる（前髪が透けて、眉・目が見える表現）----
# MME の描く先ではステンシルが使えない（MMD 9.32＋MME で試すと、書いても 0 のまま）。
# かわりに、眉・目（見せる側）だけを別の画像（マスク）に描いておき、髪のシェーダーがそれを混ぜる。
#   マスクには、見せる側の色をアルファつきで描く。髪は描かない。ほかの材質（顔・手など）は、
#   手前に来た所のマスクを消す（隠すだけ）。だから横や後ろから見ても、顔の向こうの目は透けない。
# 材質の並び順に左右されず、髪の毛束が何枚重なっても同じ濃さになる。
MASK_STEM = "through_mask"

# 髪の .fx に足す: マスクを作らせる指定。
_THROUGH_TARGET = """\
// ---- 髪ごしに眉・目を見せる（マスクは @MASK@ が描く）----
texture ThroughRT : OFFSCREENRENDERTARGET <
    string Description = "Eyes and brows seen through hair";
    float2 ViewPortRatio = { 1.0, 1.0 };
    float4 ClearColor = { 0.0, 0.0, 0.0, 0.0 };
    float ClearDepth = 1.0;
    bool AntiAlias = true;
    string Format = "D3DFMT_A8R8G8B8";
    string DefaultEffect =
        "self = @MASK@;"
        "* = hide;";
>;
sampler ThroughSampler = sampler_state {
    texture = <ThroughRT>;
    MINFILTER = LINEAR; MAGFILTER = LINEAR; MIPFILTER = NONE;
    ADDRESSU = CLAMP; ADDRESSV = CLAMP;
};
float2 ViewportSize : VIEWPORTPIXELSIZE;
static const float @G@_Through = @through_hair@;      // 眉・目を透かす強さ
"""

_THROUGH_MIX = """\
    // 眉・目のマスクを混ぜる（マスクの色はアルファを掛けてある）。
    float2 seenAt = IN.ScreenPos.xy / IN.ScreenPos.w * float2(0.5, -0.5) + 0.5 + 0.5 / ViewportSize;
    float4 seen = tex2D(ThroughSampler, seenAt);
    color = saturate(color) * (1.0 - seen.a * @G@_Through) + seen.rgb * @G@_Through;
"""

# ---- 髪の落とす影----
# 影を落とす側（髪）を、顔の下・横へ少しずらして、奥行きだけを別の画像に描いておく。
# 受ける側（顔）は、自分の画面の位置でその画像を読み、「ずらした髪が自分より手前にある」所を影にする。
#   影は、受ける側の明暗（lit）に入れる。だから色は、そのグループの影の色のまま。
#   ずらす向きは、顔の面に沿わせる（頭のボーンの前後の成分を除く）。カメラを回しても、影は顔に貼り付いたまま。
#   奥行きは、ずらす前の「カメラからの距離」を描く。後ろ髪は顔より奥なので、顔には落ちない。
#   受ける側は、fake_gap より手前にある物だけを影にする。だから、同じ材質が落とす側と受ける側の両方でも
#   （顔があごの影を首へ落とす、服が体へ落とす、など）、自分自身の影では汚れない。
#   画像に入れる値は 1 - 0.25 / 距離（遠いほど 1 に近い。何も無い所は 1）。
# ずらす量は、受ける側のうち、番号のいちばん小さいグループのものを使う（画像は 1 枚なので）。
FAKE_STEM = "fake_mask"
FAKE_RANGE = 3.0   # 落とす影の画像に入る広さ: 頭のボーンのまわり ±この長さ（MMD の長さ）
FAKE_SIZE = 4096   # その画像の一辺（画素）

# 受ける側の .fx に足す: 画像を作らせる指定（1 本の .fx に 1 つ）。
_FAKE_TARGET = """\
// ---- 落とす影（影を落とす側の形は @MASK@ が描く）----
// 影の画像は、顔の正面から見た絵（頭のボーンのまわり ±FAKE_RANGE。カメラには関係しない）。
#define FAKE_RANGE @FAKE_RANGE@
#define FAKE_SIZE @FAKE_SIZE@
texture FakeRT : OFFSCREENRENDERTARGET <
    string Description = "Dropped shadow seen from the front of the face";
    int Width = FAKE_SIZE;
    int Height = FAKE_SIZE;
    float4 ClearColor = { 1.0, 1.0, 1.0, 1.0 };
    float ClearDepth = 1.0;
    bool AntiAlias = false;
    string Format = "D3DFMT_R32F";
    string DefaultEffect =
        "self = @MASK@;"
        "* = hide;";
>;
sampler FakeSampler = sampler_state {
    texture = <FakeRT>;
    MINFILTER = POINT; MAGFILTER = POINT; MIPFILTER = NONE;
    ADDRESSU = CLAMP; ADDRESSV = CLAMP;
};
// 頭のボーンから、顔の前・上・キャラの右（MMD のモデルは -Z を向いている）。
float4x4 FakeHead : CONTROLOBJECT < string name = "(self)"; string item = "@fake_bone@"; >;
static bool FakeFound = dot(FakeHead[2].xyz, FakeHead[2].xyz) > 0.1;
static float3 FakeFront = FakeFound ? -normalize(FakeHead[2].xyz) : float3(0.0, 0.0, -1.0);
static float3 FakeUp = FakeFound ? normalize(FakeHead[1].xyz) : float3(0.0, 1.0, 0.0);
static float3 FakeRight = FakeFound ? -normalize(FakeHead[0].xyz) : float3(-1.0, 0.0, 0.0);
static float3 FakeCenter = FakeFound ? FakeHead[3].xyz : float3(0.0, 0.0, 0.0);
// ずらした物が、自分（奥行き mine）より手前にあるか。隣の 4 画素をならして読む（縁のぎざぎざを減らす）。
float FakeHit(float2 at, float mine) {
    float2 spot = at * FAKE_SIZE - 0.5;
    float2 cell = floor(spot);
    float2 f = spot - cell;
    float2 low = (cell + 0.5) / FAKE_SIZE;
    float one = 1.0 / FAKE_SIZE;
    float a = tex2Dlod(FakeSampler, float4(low, 0.0, 0.0)).r < mine ? 1.0 : 0.0;
    float b = tex2Dlod(FakeSampler, float4(low + float2(one, 0.0), 0.0, 0.0)).r < mine ? 1.0 : 0.0;
    float c = tex2Dlod(FakeSampler, float4(low + float2(0.0, one), 0.0, 0.0)).r < mine ? 1.0 : 0.0;
    float d = tex2Dlod(FakeSampler, float4(low + float2(one, one), 0.0, 0.0)).r < mine ? 1.0 : 0.0;
    return lerp(lerp(a, b, f.x), lerp(c, d, f.x), f.y);
}

// ずらした物が、自分より手前にある割合（0〜1）。まん中と、まわりの 12 点を見る（reach が 0 ならくっきり）。
// slope は面の傾き。まわりの点では、その場所での自分の奥行きと比べる。
float FakeCover(float2 at, float mine, float2 reach, float2 slope) {
    static const float2 spots[12] = {
        float2(0.0, 0.35), float2(0.303, -0.175), float2(-0.303, -0.175), float2(0.6, 0.0), float2(0.185, 0.571),
        float2(-0.485, 0.353), float2(-0.485, -0.353), float2(0.185, -0.571), float2(0.707, 0.707),
        float2(-0.966, 0.259), float2(-0.259, -0.966), float2(0.966, -0.259) };
    float hit = FakeHit(at, mine);
    for (int i = 0; i < 12; i++) {
        float2 off = spots[i] * reach;
        hit += FakeHit(at + off, mine + dot(off, slope));
    }
    return hit / 13.0;
}

// 同じものを、広い幅で読む（影の縁の色の、ふちの場所に使う）。段が見えにくいよう、24 点を見る。
float FakeCoverWide(float2 at, float mine, float2 reach, float2 slope) {
    float hit = 0.0;
    for (int i = 0; i < 24; i++) {
        float2 off = LookWideSpots[i] * reach;
        hit += FakeHit(at + off, mine + dot(off, slope));
    }
    return hit / 24.0;
}
"""

_FAKE_VALUES = """\
static const float @G@_FakeStrength = @fake_strength@;  // 髪の落とす影の濃さ
static const float @G@_FakeSoft = @fake_soft@;      // ふちのぼかし
static const float @G@_FakeGap = @fake_gap@;       // これより手前にある物だけを影にする
static const float @G@_FakeFrontOnly = @fake_front@; // 顔の横を向いた面で影を消す量
"""

_FAKE_MIX = """\
    {   // 落とす影: 顔の正面から見て、ずらした物が自分より決めた距離以上手前にあれば影。13 点を見て、ふちをなじませる。
        float3 fakeP = CameraPosition - IN.Eye - FakeCenter; // 頭のボーンから見た場所
        float2 fakeAt = float2(dot(fakeP, FakeRight), -dot(fakeP, FakeUp)) / (2.0 * FAKE_RANGE) + 0.5;
        float fakeMine = 0.5 - (dot(fakeP, FakeFront) + @G@_FakeGap) / (2.0 * FAKE_RANGE);
        // 顔の正面を向いていない面（後ろ頭など）には落とさない。画像の外にも落とさない。
        // 影は顔の正面から写すので、正面に対して寝た面では、形が奥行きの向きに引き伸ばされる。そこでは影を消す。
        float fakeFacing = smoothstep(lerp(-0.1, 0.45, @G@_FakeFrontOnly), lerp(0.2, 0.8, @G@_FakeFrontOnly), dot(normalize(IN.Normal), FakeFront));
        float2 fakeSlope = clamp(LookSlope(fakeAt, fakeMine), -4.0, 4.0); // 面の傾き（まわりの点を読むときに使う）
        if (any(saturate(fakeAt) != fakeAt))
            fakeFacing = 0.0;
        fakeAt += 0.5 / FAKE_SIZE;
        fakeLit = 1.0 - FakeCover(fakeAt, fakeMine, (@G@_FakeSoft * 24.0) / 2048.0, fakeSlope);
        fakeAmount = @G@_FakeStrength * fakeFacing;
@FAKE_WIDE@        lit = min(lit, 1.0 - (1.0 - fakeLit) * fakeAmount);
    }
"""
_FAKE_WIDE = """\
        fakeWide = 1.0 - FakeCoverWide(fakeAt, fakeMine, (@G@_FakeSoft * 24.0 + @G@_SssWidth * 120.0 * (1.0 + 14.0 * @G@_SssBleed)) / 2048.0, fakeSlope);
"""

# 影を落とす側の形を描く .fx の部品。
_FAKE_MASK = """\
// ---- 落とす影: 影を落とす材質を、顔の正面から見た絵に、下・横へずらして描く ----
// カメラと照明は使わない。頭のボーンのまわり ±FAKE_RANGE を、顔の正面から平行に見る。値は、顔の前後の位置
//（0 がいちばん手前、1 がいちばん奥。何も無い所は 1）。ずらす前のものを書く。
#define FAKE_RANGE @FAKE_RANGE@
float4x4 FakeHead : CONTROLOBJECT < string name = "(self)"; string item = "@fake_bone@"; >;
static bool FakeFound = dot(FakeHead[2].xyz, FakeHead[2].xyz) > 0.1;
static float3 FakeFront = FakeFound ? -normalize(FakeHead[2].xyz) : float3(0.0, 0.0, -1.0);
static float3 FakeUp = FakeFound ? normalize(FakeHead[1].xyz) : float3(0.0, 1.0, 0.0);
static float3 FakeRight = FakeFound ? -normalize(FakeHead[0].xyz) : float3(-1.0, 0.0, 0.0);
static float3 FakeCenter = FakeFound ? FakeHead[3].xyz : float3(0.0, 0.0, 0.0);

struct FAKE_OUTPUT {
    float4 Pos : POSITION;
    float2 Tex : TEXCOORD0;
    float Depth : TEXCOORD1;
    float3 Normal : TEXCOORD2; // 照明を受ける影の板だけが使う（世界の向き・位置）
    float3 At : TEXCOORD3;
};

// shift は、ずらす量（x: 顔の横。正面から見て右が正、y: 顔の下）。
// part が負なら「引き伸ばす」: ずらす向きを向いた頂点だけを動かす。もとの形と、ずらした先の間が埋まるので、
// 生え際のように、もとの形のすぐ隣にも影がつながる。0〜1 なら、その割合だけ全体をずらす。
// near は、手前に置く長さ（見せない材質だけ。顔のすぐ前にある影の板が、受ける側の「手前とみなす距離」で消えないように）。
FAKE_OUTPUT FakeVS(float4 Pos : POSITION, float3 Normal : NORMAL, float2 Tex : TEXCOORD0, uniform float part,
                   uniform float2 shift, uniform float near) {
    FAKE_OUTPUT Out = (FAKE_OUTPUT)0;
    float3 at = mul(Pos, WorldMatrix).xyz - FakeCenter;
    float3 way = -FakeRight * shift.x - FakeUp * shift.y;
    float amount = part < 0.0 ? (dot(mul(Normal, (float3x3)WorldMatrix), way) > 0.0 ? 1.0 : 0.0) : part;
    Out.Depth = 0.5 - (dot(at, FakeFront) + near) / (2.0 * FAKE_RANGE);
    Out.Pos = float4((float2(dot(at, FakeRight), dot(at, FakeUp)) - shift * amount) / FAKE_RANGE, Out.Depth, 1.0);
    Out.Tex = Tex;
    Out.Normal = mul(Normal, (float3x3)WorldMatrix);
    Out.At = mul(Pos, WorldMatrix).xyz;
    return Out;
}

// 抜きのある所（アルファが limit より小さい所）は、影を落とさない。見せない材質（影の板）は薄いので、limit を小さくする。
// 見せない材質は、画像のアルファが shape より薄い所も落とさない（アルファで形を描いた板の、ぼけたふちを切る）。
float4 FakePS(FAKE_OUTPUT IN, uniform float limit, uniform float shape) : COLOR0 {
    float alpha = MaterialDiffuse.a;
    float4 texColor = tex2D(ObjTexSampler, IN.Tex);
    if (use_texture) {
        alpha *= texColor.a;
        clip(texColor.a - shape);
    }
    clip(alpha - limit);
    return float4(IN.Depth, 0.0, 0.0, 1.0);
}
"""

# 形は 3 回描く: 引き伸ばしたもの、全体をずらしたもの、半分だけずらしたもの（板 1 枚の髪は引き伸ばせないので）。
# 引き伸ばすと面の表裏が入れ替わる所があるので、いつも両面を描く。
_FAKE_PASS = """\
    pass DrawFakeStretch {
        AlphaBlendEnable = FALSE; AlphaTestEnable = FALSE; CullMode = NONE;
        VertexShader = compile vs_3_0 FakeVS(-1.0, float2(@fake_x@, @fake_offset@), @fake_near@);
        PixelShader = compile ps_3_0 @fake_ps@(@fake_limit@, @fake_shape@);
    }
    pass DrawFakeFull {
        AlphaBlendEnable = FALSE; AlphaTestEnable = FALSE; CullMode = NONE;
        VertexShader = compile vs_3_0 FakeVS(1.0, float2(@fake_x@, @fake_offset@), @fake_near@);
        PixelShader = compile ps_3_0 @fake_ps@(@fake_limit@, @fake_shape@);
    }
    pass DrawFakeHalf {
        AlphaBlendEnable = FALSE; AlphaTestEnable = FALSE; CullMode = NONE;
        VertexShader = compile vs_3_0 FakeVS(0.5, float2(@fake_x@, @fake_offset@), @fake_near@);
        PixelShader = compile ps_3_0 @fake_ps@(@fake_limit@, @fake_shape@);
    }
"""
# 照明を受ける影の板: 板のグループの明暗で影になる所だけを、影の形にする（板ごとに 1 つ）。
_FAKE_LIGHT = """\
@SDF_TEXTURE@float4x4 @G@_PlateHead : CONTROLOBJECT < string name = "(self)"; string item = "@sdf_bone@"; >;
// 照明を受ける影の板: 板が、自分のグループの明暗（影の範囲と SDF）で光の当たる所は、影の形に入れない。
float4 @G@_FakeLightPS(FAKE_OUTPUT IN, uniform float limit, uniform float shape) : COLOR0 {
    bool found = dot(@G@_PlateHead[2].xyz, @G@_PlateHead[2].xyz) > 0.1;
    float3 front = found ? -normalize(@G@_PlateHead[2].xyz) : float3(0.0, 0.0, -1.0);
    float3 up = found ? normalize(@G@_PlateHead[1].xyz) : float3(0.0, 1.0, 0.0);
    float3 right = found ? -normalize(@G@_PlateHead[0].xyz) : float3(-1.0, 0.0, 0.0);
    float4 sdfH = @SDF_HERE@;
    float4 sdfT = @SDF_THERE@;
    clip(0.5 - lookPlateDark(normalize(IN.Normal), normalize(-LightDirection), IN.At, @HAS_SDF@, sdfH, sdfT, front, up, right,
                             @G@_PlateHead[3].xyz, float4(@sdf_mode@, @sdf_value@, @sdf_flip@, @sdf_side@),
                             float4(@sdf_offset@, @sdf_strength@, @sdf_blank@, @shade_pos@), float2(@fake_light_mode@, @fake_light_angle@)));
    return FakePS(IN, limit, shape);
}
"""


# マスクを描く .fx の部品。
_MASK_SHOWN_PS = """\
float4 @G@_ShownPS(VS_OUTPUT IN, uniform bool selfShadow) : COLOR0 {
    float4 color = saturate(@G@_PS(IN, selfShadow));
    clip(color.a - 0.02);
    return float4(color.rgb * color.a, color.a); // アルファを掛けて重ねる
}
"""

_MASK_SHOWN_PASS = """\
    pass DrawShown {
        // 表の面だけ（後ろから見たときに、頭の向こうの目を描かないように）。
        CullMode = CCW;
        AlphaBlendEnable = TRUE; SrcBlend = ONE; DestBlend = INVSRCALPHA;
        VertexShader = compile vs_3_0 MainVS();
        PixelShader = compile ps_3_0 @G@_ShownPS(@SSFLAG@);
    }
"""

_MASK_OCCLUDER = """\
// 隠すだけの材質: 手前に来た所のマスクを消す。抜きのある所は隠さない。
float4 OccluderPS(VS_OUTPUT IN) : COLOR0 {
    float alpha = MaterialDiffuse.a;
    float4 texColor = tex2D(ObjTexSampler, IN.Tex);
    if (use_texture)
        alpha *= texColor.a;
    clip(alpha - 0.3);
    return float4(0.0, 0.0, 0.0, 0.0);
}
"""

_MASK_OCCLUDER_PASS = """\
    pass DrawOccluder {
        AlphaBlendEnable = FALSE; AlphaTestEnable = FALSE; // アルファテストが入ったままだと、0 を書けない
        VertexShader = compile vs_3_0 MainVS();
        PixelShader = compile ps_3_0 OccluderPS();
    }
"""

_MASK_FOOTER = """\
// 輪郭線・地面の影・セルフシャドウ用の奥行きは、マスクには描かない。
technique EdgeTec < string MMDPass = "edge"; > { }
technique ShadowTec < string MMDPass = "shadow"; > { }
technique ZplotTec < string MMDPass = "zplot"; > { }
"""

_EDGE_PASS = """\
    pass DrawOwnEdge {
        CullMode = CW;
        VertexShader = compile vs_3_0 OwnEdgeVS(@G@_EdgeWidth);
        PixelShader = compile ps_3_0 @G@_EdgePS();
    }
"""

# 自前の輪郭線を描くグループでは、MMD の輪郭線を描かない（中身の無いテクニック）。
_EDGE_OFF = """\
technique @G@_NoEdge < string MMDPass = "edge";@SUBSET@ > { }
"""

# 見せない材質では、輪郭線のほか、地面の影とセルフシャドウ用の奥行きも描かない。
_HIDE_OFF = _EDGE_OFF + """\
technique @G@_NoShadow < string MMDPass = "shadow";@SUBSET@ > { }
technique @G@_NoZplot < string MMDPass = "zplot";@SUBSET@ > { }
"""

# 残りの描き方（MMD の輪郭線・地面の影・セルフシャドウ用の奥行き）は標準と同じ。
_FOOTER = """\
// ---- 残りの描き方は MMD の標準と同じ ----
float4 PlainVS(float4 Pos : POSITION) : POSITION {
    return mul(Pos, WorldViewProjMatrix);
}
float4 EdgePS() : COLOR0 {
    return EdgeColor;
}
float4 GroundShadowPS() : COLOR0 {
    return GroundShadowColor;
}
technique EdgeTec < string MMDPass = "edge"; > {
    pass DrawEdge {
        VertexShader = compile vs_3_0 PlainVS();
        PixelShader = compile ps_3_0 EdgePS();
    }
}
technique ShadowTec < string MMDPass = "shadow"; > {
    pass DrawShadow {
        VertexShader = compile vs_3_0 PlainVS();
        PixelShader = compile ps_3_0 GroundShadowPS();
    }
}

struct Z_OUTPUT {
    float4 Pos : POSITION;
    float4 Depth : TEXCOORD0;
};
Z_OUTPUT ZplotVS(float4 Pos : POSITION) {
    Z_OUTPUT Out = (Z_OUTPUT)0;
    Out.Pos = mul(Pos, LightWorldViewProjMatrix);
    Out.Depth = Out.Pos;
    return Out;
}
float4 ZplotPS(float4 Depth : TEXCOORD0) : COLOR0 {
    return float4(Depth.z / Depth.w, 0.0, 0.0, 1.0);
}
technique ZplotTec < string MMDPass = "zplot"; > {
    pass ZValuePlot {
        AlphaBlendEnable = FALSE;
        VertexShader = compile vs_3_0 ZplotVS();
        PixelShader = compile ps_3_0 ZplotPS();
    }
}
"""


def _fill(template, values):
    for key, value in values.items():
        template = template.replace("@%s@" % key, value)
    return template


def _number(value):
    return "%.3f" % value


def _in_string(text):
    """.fx の "…" の中に書く形。Shift_JIS の 2 バイト目が円記号になる字のあとに、円記号を足す。"""
    out = ""
    for c in text.replace('"', ""):
        try:
            raw = c.encode("cp932")
        except UnicodeEncodeError:
            raw = b""
        out += c + (chr(0x5C) if len(raw) == 2 and raw[1] == 0x5C else "")
    return out


def mme_can_open(path):
    """MME が開ける場所か（Shift_JIS に無い字があると開けない）。"""
    try:
        path.encode("cp932")
    except UnicodeEncodeError:
        return False
    return True


def readable_images(look, folder):
    """MME が開けない場所の画像（中国語の字など）を、.fx の隣へ、開ける名前で写す（look の場所も直す）。
    1 枚でも開けないと .fx ごと読めないため。folder はモデルのフォルダ。報告に足す知らせを返す。"""
    fx_folder = os.path.join(folder, "fx")
    names, taken, failed, missing = {}, set(), [], []
    for group in look["groups"]:
        for key in ("hint_texture", "shadow_texture") + tuple(k for k, address in fx_surface.TEXTS if address):
            image = group[key]
            if not image:
                continue
            source = os.path.normpath(os.path.join(fx_folder, image.replace(chr(0x5C), "/")))
            if mme_can_open(image):
                # 無い画像が 1 枚でもあると、MME ではその .fx ごと読めない。
                if not os.path.isfile(source) and image not in missing:
                    missing.append(image)
                continue
            if source not in names:
                name = "img_" + "".join(c if mme_can_open(c) else "_" for c in os.path.basename(source))
                stem, tail = os.path.splitext(name)
                n = 2
                while name in taken:
                    name, n = "%s_%d%s" % (stem, n, tail), n + 1
                if os.path.isfile(source):
                    os.makedirs(fx_folder, exist_ok=True)
                    shutil.copyfile(source, os.path.join(fx_folder, name))
                    taken.add(name)
                else:
                    failed.append(image)
                    name = ""
                names[source] = name
            group[key] = names[source]
    note = ""
    if taken:
        note += "。MME が読めない場所の画像 %d 枚を fx フォルダに写しました" % len(taken)
    if missing:
        note += "。画像が見つかりません（MMD では、その画像を使う .fx が読めません）: " + "、".join(missing)
    if failed:
        note += "。画像が見つからないので外しました: " + "、".join(failed)
    return note


def _resource(path):
    # .fx の中では \ がエスケープになるので / にする。" は入れられない。
    return _in_string(path.replace("\\", "/"))


# 質感の関数。使うグループがある .fx にだけ入れる。lookTime は MMD のフレームの時刻（秒）。
fx_library = "float LookTime : TIME < bool SyncInEditMode = true; >;\n" + fx_surface.LIBRARY


def _casts(group):
    """落とす影を落とす側か。見せない材質は、影の形だけに使うので、いつも落とす側。"""
    return bool(group["fake_cast"] or group["fake_hide"])


def _members(look):
    """材質の割り当てのあるグループ → その材質の番号の並び（既定の 0 は入らない）。"""
    members = {}
    for material, group in look["materials"].items():
        if material >= 0 and 0 < group < len(look["groups"]):
            members.setdefault(group, []).append(material)
    return members


def _role(group):
    """髪ごしに見せる働きでの役。両方入れたグループは髪として扱う。"""
    if group["through_hair"] > 0.0:
        return "hair"
    return "shown" if group["through_show"] else "occluder"


def _uses_through(look):
    """髪と見せる側の両方に材質があるか。"""
    roles = {_role(look["groups"][index]) for index in [0] + list(_members(look))}
    return "hair" in roles and "shown" in roles


def _fake_source(look):
    """落とす影を受けるグループのうち、番号のいちばん小さいもの。無ければ None（落とす影を使わない）。

    影を落とす側と受ける側の両方に材質があるときだけ、番号を返す。
    """
    used = [0] + sorted(_members(look))
    if not any(_casts(look["groups"][index]) for index in used):
        return None
    for index in used:
        if look["groups"][index]["fake_strength"] > 0.0:
            return index
    return None


# 1 つの材質で読める画像は 16 枚まで（ps_3_0）。超えるときに外す順番（絵への影響が小さいものから）。
DROP_ORDER = ("detail_texture", "soft_texture", "hint_texture", "matcap2_texture", "mask2_texture")


def _image_keys(group):
    """このグループの .fx が読む画像の項目。"""
    blocks = [block for block in fx_surface.BLOCKS if fx_surface.enabled(block, group)]
    text = "".join(block.text for block in blocks)
    keys = [key for key in ("hint_texture", "shadow_texture") if group[key]]
    for key, address in fx_surface.TEXTS:
        if not address or not group[key] or key == "metal_texture" and group[key] == group["rough_texture"]:
            continue
        if key.startswith("mask") and blocks or "@T_%s@" % key in text:
            keys.append(key)
    return keys


def _fit_images(group, through, fake):
    """画像が多すぎれば、外したグループと、外した項目を返す。主・スフィア・影の 3 枚と、髪ごし・落とす影の画像も数える。"""
    group, dropped = dict(group), []
    for key in DROP_ORDER:
        keys = _image_keys(group)
        if len(keys) + 3 + bool(through) + bool(fake) <= 16:
            break
        if key in keys:
            group[key] = ""
            dropped.append(key)
    return group, dropped


def _group_code(group, index, through="", excellent=True, fake=False):
    """1 グループの値と、ピクセルシェーダーの文。返すのは (文, 差し込み用の値)。

    excellent は、ExcellentShadow の画面の影を使うか（髪の向こうを描くマスクでは、手前の髪の影に
    なってしまうので使わない）。fake は、髪の落とす影を受けるか。
    """
    group, dropped = _fit_images(group, through, fake)
    values = {"G": "G%d" % index, "TITLE": "グループ %d: %s" % (index, group["name"])}
    if dropped:
        values["TITLE"] += "（画像が多すぎるので外したもの（MME は 1 つの材質で 16 枚まで）: %s）" % ", ".join(dropped)
    for key, kind, _d, _lo, _hi in FIELDS:
        if kind == "f":
            values[key] = _number(group[key])
        elif kind == "c":
            values[key] = "float3(%s)" % ", ".join(_number(v) for v in group[key])
        elif kind in "bi":
            values[key] = "%d.0" % group[key]
    values["blush_morph"] = _in_string(group["blush_morph"].replace(chr(0x5C), ""))
    values["NOT_EXCELLENT"] = " && !Exist_ExcellentShadow" if excellent else ""
    values["sdf_bone"] = _in_string((group["sdf_bone"] or fx_surface.SDF_BONE).replace(chr(0x5C), ""))
    blocks = [block for block in fx_surface.BLOCKS if fx_surface.enabled(block, group)]
    out = [_fill(_GROUP_VALUES, values)]
    if fake:
        out.append(_fill(_FAKE_VALUES, values))
    edged = group["sss_strength"] > 0.0   # 影の縁の色を使うか（使うときだけ、ふちの場所を読む）
    values["FAKE_WIDE"] = _fill(_FAKE_WIDE, values) if edged else ""
    values["FAKE"] = _fill(_FAKE_MIX, values) if fake else ""
    values["OPEN_WIDE"] = _fill(_OPEN_WIDE, values) if edged else ""
    # 質感: 使う計算式の値と画像だけを書く。
    used = set(re.findall("@G@_([a-z0-9_]+)", "".join(block.text + block.declare for block in blocks)))
    lines = ["static const float%s @G@_%s = @%s@;\n" % ("3" if kind == "c" else "", key, key)
             for key, kind, _d, _lo, _hi in fx_surface.FIELDS if key in used]
    lines += [block.declare for block in blocks]
    if lines:
        out.append(_fill("".join(lines), values))
    for key, address in fx_surface.TEXTS:
        # 粗さと金属度が同じ画像なら、粗さの方の 1 枚を読む（画像の枠を節約する）。
        shared = key == "metal_texture" and group[key] and group[key] == group["rough_texture"]
        values["TG_" + key] = "tex2Dgrad(%s_%sSampler," % (values["G"], key)
        values["T_" + key] = "tex2D(@G@_%sSampler,".replace("@G@", values["G"]) % ("rough_texture" if shared else key)
        if address and group[key] and not shared and (key.startswith("mask") and blocks or "@T_%s@" % key in "".join(b.text for b in blocks)):
            mips = key == "sdf_texture"  # SDF は、ぼかすときに縮小版を読む
            out.append(_fill(_TEXTURE, dict(values, KIND=key, FILE=_resource(group[key]), ADDRESS=address,
                                            MIPS=" int MipLevels = 0;" if mips else "", MIP="LINEAR" if mips else "NONE")))
    masks = ""
    if blocks:
        for name, key in (("maskA", "mask_texture"), ("maskB", "mask2_texture")):
            masks += "    float4 %s = %s;\n" % (name, "tex2D(@G@_%sSampler, uv)" % key if group[key]
                                              else "float4(1.0, 1.0, 1.0, 1.0)")
    values["MASKS"] = _fill(masks, values)
    for marker in fx_surface.MARKERS:
        values["M_" + marker] = _fill("".join(
            "    {   // %s\n%s    }\n" % (block.name, block.text) for block in blocks if block.marker == marker), values)
    hint = _resource(group["hint_texture"])
    drawn = _resource(group["shadow_texture"])
    if hint:
        out.append(_fill(_TEXTURE, dict(values, KIND="Hint", FILE=hint, ADDRESS="CLAMP", MIPS="", MIP="NONE")))
    if drawn:
        out.append(_fill(_TEXTURE, dict(values, KIND="Shadow", FILE=drawn, ADDRESS="WRAP", MIPS="", MIP="NONE")))
    if blocks:
        values["M_UV"] = "    float lookTime = LookTime;\n" + values["M_UV"]
    values["LIT"] = _fill(_LIT_HINT if hint else _LIT_NUMBER, values)
    values["DARK"] = _fill(_DARK_TEXTURE if drawn else _DARK_NUMBER, values)
    values["THROUGH"] = _fill(through, values)
    values["SPEC_COLOR"] = values["G"] + "_SpecOwn * LightSpecular" if group["spec_own"] else "SpecularColor"
    values["SPEC_POWER"] = "20.0" if group["spec_own"] else "SpecularPower"
    values["HIDE"] = "    clip(-1.0); // 見せない（落とす影の形だけに使う）\n" if group["fake_hide"] else (
        _fill("    {   // 影の板: 板の形のまま、下の色に影色を掛ける（テクニックで乗算にしてある）\n        float planeAmount = @G@_ShadowStrength * (use_texture ? tex2D(ObjTexSampler, IN.Tex).a : 1.0);\n        return float4(lerp(float3(1.0, 1.0, 1.0), @G@_ShadowColor, planeAmount), 1.0);\n    }\n", values) if group["plane_shadow"] else "")
    values["STATE"] = "        AlphaBlendEnable = TRUE; SrcBlend = DESTCOLOR; DestBlend = ZERO; ZWriteEnable = FALSE; // 乗算で重ねる（影の板）\n" if group["plane_shadow"] and not group["fake_hide"] else ""
    values["EDGE"] = _fill(_EDGE_HINT if hint else _EDGE_NUMBER, values)
    values["SSS"] = _fill(_SSS_MIX, values) if group["sss_strength"] > 0.0 else ""
    # 画像の枠は 16（主テクスチャ・スフィア・MMD の影の画像と、髪ごしのマスク・髪の落とす影）。足りなければ SSAO、影の順に外す。
    room = 16 - 3 - sum(part.startswith("texture ") for part in out) - (1 if through else 0) - (1 if fake else 0) if excellent else 0
    values["OWN"] = "1.0" if group["sdf_texture"] and group["sdf_strength"] > 0.0 else "0.0"
    values["OPEN"] = _fill(_OPEN_EXCELLENT if room > 0 else _OPEN_MMD, values)
    values["EXCELLENT"] = _fill(_SHADE_EXCELLENT, {"AO": _AO_EXCELLENT if room > 1 else ""}) if room > 0 else ""
    out.append(_fill(_GROUP_PS, values))
    values["USES"] = "1" if blocks else ""
    return "\n".join(out), values


def _subset(members, index):
    return ' string Subset = "%s";' % subset_text(members[index]) if index else ""


_PACK_NOTE = "// 値は 4 つずつまとめて渡す（定数で書くと、MME のコンパイラが組み合わせによって失敗する）。"
_PACK_LINE = re.compile(r"^static const float(3?) (G[0-9]+_\w+) = (?:float3\(([-0-9., ]+)\)|([-0-9.]+));(.*)$")


# まとめる数の上限。グループ（＝ピクセルシェーダー 1 本）ごとに数える（ps_3_0 の定数の枠 224 は、シェーダー 1 本ごと）。
# 超える分の数値は、定数のまま書く。32・28 では fuzz で定数の枠が溢れる組み合わせがあった。.fx 1 本の合計で数えていたときは、
# グループの多い .fx（髪ごしのマスクなど）で定数のままの値が増え、コンパイラが値の組み合わせで落ちた。
PACK_LIMIT = 26


def pack_values(text):
    """「static const float Gn_X = 0.5;」の値を、4 つずつのパラメーターにまとめる。

    定数で書くと、MME のコンパイラ（D3DCompiler_43）の定数の畳み込みが、値の組み合わせによって失敗する
    （エラーになるか、コンパイラごと落ちて MMD も落ちる。例: 色の成分がちょうど 0）。パラメーターなら、値に左右されない。
    """
    lines = text.split("\n")
    hits = [(i, m) for i, m in ((i, _PACK_LINE.match(line)) for i, line in enumerate(lines)) if m]
    if not hits:
        return text
    owner = lambda m: m.group(2).split("_", 1)[0]  # "G3" など
    owners = list(dict.fromkeys(owner(m) for _i, m in hits))
    packs, place, chosen = [], {}, set()
    for group in owners:
        mine = [m for _i, m in hits if owner(m) == group]
        room = max(PACK_LIMIT - sum(1 for m in mine if m.group(1)), 0) * 4
        scalars = [m for m in mine if not m.group(1)][:room]
        chosen.update(m.group(2) for m in scalars)
        for at in range(0, len(scalars), 4):
            part = scalars[at:at + 4]
            for k, m in enumerate(part):
                place[m.group(2)] = "LookPack%d.%s" % (len(packs), "xyzw"[k])
            values = [m.group(4) for m in part] + ["0.000"] * (4 - len(part))
            packs.append("float4 LookPack%d = float4(%s); // %s" % (len(packs), ", ".join(values), ", ".join(m.group(2) for m in part)))
    hits = [(i, m) for i, m in hits if m.group(1) or m.group(2) in chosen]
    for _i, m in hits:
        if m.group(1):
            place[m.group(2)] = "LookPack%d.xyz" % len(packs)
            packs.append("float4 LookPack%d = float4(%s, 0.000); // %s" % (len(packs), m.group(3), m.group(2)))
    for i, m in hits:
        lines[i] = "static float%s %s = %s;%s" % (m.group(1), m.group(2), place[m.group(2)], m.group(5))
    first = hits[0][0]
    lines[first:first] = [_PACK_NOTE] + packs
    return "\n".join(lines)


def build_fx(look, material_count, mask_file="", fake_file="", fake_frame=None):
    """設定から .fx の中身を作る。material_count はモデルの材質の数。

    mask_file は、髪ごしのマスクを描く .fx の名前（build_files が渡す）。空なら、髪ごしの働きは
    入らない（別の .fx が要るので、1 本だけの .fx では使えない）。
    fake_file は、髪の落とす影の形を描く .fx の名前。空なら、その影は入らない（同じ理由）。

    材質の割り当てがあるグループを先に（Subset つきで）書き、最後に既定のグループを
    Subset なしで書く。MME は上から順に合うテクニックを探すので、残りの材質が既定になる。
    """
    members = {index: [m for m in materials if m < material_count]
               for index, materials in _members(look).items()}
    members = {index: materials for index, materials in members.items() if materials}

    out = [_HEADER, _EXCELLENT]
    techniques = []
    for index in sorted(members) + [0]:
        group = look["groups"][index]
        hair = bool(mask_file) and _role(group) == "hair"
        fake = bool(fake_file) and group["fake_strength"] > 0.0
        code, values = _group_code(group, index, _THROUGH_MIX if hair else "", fake=fake)
        if values["USES"] and fx_library not in out:
            out.insert(1, fx_library)
        if hair:
            out.append(_fill(_THROUGH_TARGET, dict(values, MASK=mask_file)))
        target = _fill(_FAKE_TARGET, dict(fake_frame or _fake_frame(look), MASK=fake_file))
        if fake and target not in out:
            out.append(target)
        out.append(code)
        own_edge = bool(group["edge_own"]) and not group["fake_hide"]
        if own_edge:
            out.append(_fill(_GROUP_EDGE_PS, values))
        subset = _subset(members, index)
        passes = _MAIN_PASS + (_EDGE_PASS if own_edge else "")
        for mmd_pass, suffix, flag in (("object", "", "false"), ("object_ss", "SS", "true")):
            techniques.append(_fill(_TECHNIQUE, dict(values, PASS=mmd_pass, SS=suffix, SUBSET=subset,
                                                     PASSES=_fill(passes, dict(values, SSFLAG=flag)))))
        if own_edge or group["fake_hide"]:
            techniques.append(_fill(_HIDE_OFF if group["fake_hide"] else _EDGE_OFF, dict(values, SUBSET=subset)))
    out.append("// ---- テクニック（上から順に、合うものが使われる）----\n")
    out.extend(techniques)
    out.append(_FOOTER)
    return pack_values("\n".join(out))


def build_mask_fx(look):
    """髪ごしのマスクを描く .fx の中身。見せる側は色を、ほかは隠すだけ、髪は描かない。"""
    members = _members(look)
    out = [_HEADER, _MASK_OCCLUDER]
    techniques = []
    # 割り当てのあるグループは Subset で、既定のグループは最後に「残り全部」として書く。
    for index in sorted(members) + [0]:
        group = look["groups"][index]
        role = _role(group)
        subset = _subset(members, index)
        values = {"G": "G%d" % index}
        if role == "shown":
            code, values = _group_code(group, index, excellent=False)
            if values["USES"] and fx_library not in out:
                out.insert(1, fx_library)
            out.append(code)
            out.append(_fill(_MASK_SHOWN_PS, values))
        for mmd_pass, suffix, flag in (("object", "", "false"), ("object_ss", "SS", "true")):
            head = ' < string MMDPass = "%s";%s >' % (mmd_pass, subset)
            if role == "hair" or group["fake_hide"]:
                techniques.append("technique G%d_Skip%s%s { }\n" % (index, suffix, head))
                continue
            name = ("OccludeTec%s" if index == 0 and role == "occluder" else "G%d_Mask%%s" % index) % suffix
            body = _MASK_SHOWN_PASS if role == "shown" else _MASK_OCCLUDER_PASS
            techniques.append("technique %s%s {\n%s}\n" % (name, head, _fill(body, dict(values, SSFLAG=flag))))
    out.extend(techniques)
    out.append(_MASK_FOOTER)
    return pack_values("\n".join(out))


def _fake_bone(look):
    """落とす影の基準にするボーンの名前: 影を落とすグループのうち、番号のいちばん小さいもの（既定は最後）のもの。"""
    for index in sorted(_members(look)) + [0]:
        group = look["groups"][index]
        if _casts(group):
            return (group["sdf_bone"] or fx_surface.SDF_BONE).replace(chr(0x5C), "")
    return fx_surface.SDF_BONE


def _fake_frame(look):
    """落とす影の画像の決まりごと（.fx の部品に入れる値）。"""
    return {"FAKE_RANGE": "%.1f" % FAKE_RANGE, "FAKE_SIZE": "%d" % FAKE_SIZE, "fake_bone": _in_string(_fake_bone(look))}


def _fake_light(group, name):
    """照明を受ける影の板の、ピクセルシェーダー（とその SDF の画像）。"""
    sdf = bool(group["sdf_texture"]) and group["sdf_strength"] > 0.0
    values = {"G": name, "sdf_bone": _in_string((group["sdf_bone"] or fx_surface.SDF_BONE).replace(chr(0x5C), "")),
              "HAS_SDF": "1.0" if sdf else "0.0",
              "SDF_TEXTURE": _fill(_TEXTURE, {"G": name, "KIND": "Plate", "FILE": _resource(group["sdf_texture"]), "MIPS": "",
                                              "MIP": "NONE", "ADDRESS": "WRAP"}) if sdf else "",
              "SDF_HERE": "tex2D(%s_PlateSampler, IN.Tex)" % name if sdf else "float4(0.0, 0.0, 0.0, 0.0)",
              "SDF_THERE": "tex2D(%s_PlateSampler, float2(1.0 - IN.Tex.x, IN.Tex.y))" % name if sdf else "float4(0.0, 0.0, 0.0, 0.0)"}
    for key in ("sdf_mode", "sdf_value", "sdf_side", "sdf_offset", "sdf_strength"):
        values[key] = _number(float(group[key]))
    values["shade_pos"] = _number(group["shade_pos"] + group["fake_light_shift"])  # 照明の影の出やすさは、ここにだけ効く
    values["fake_light_mode"] = _number(float(group["fake_light_mode"]))
    values["fake_light_angle"] = _number(group["fake_light_angle"])
    for key in ("sdf_flip", "sdf_blank"):
        values[key] = _number(1.0 if group[key] else 0.0)
    return _fill(_FAKE_LIGHT, values)


def build_fake_fx(look):
    """落とす影の形を描く .fx の中身。影を落とす側だけを、そのグループのずらす量で、顔の正面から見た絵に描く。"""
    members = _members(look)
    out = [_HEADER, _fill(_FAKE_MASK, _fake_frame(look))]
    if any(_casts(look["groups"][index]) and look["groups"][index]["fake_light"] for index in sorted(members) + [0]):
        out.insert(1, fx_library)
    for index in sorted(members) + [0]:
        group = look["groups"][index]
        cast = _casts(group)
        name = "G%d" % index
        lighted = cast and group["fake_light"]
        if lighted:
            out.append(_fake_light(group, name))
        values = {"fake_ps": name + "_FakeLightPS" if lighted else "FakePS","fake_offset": _number(group["fake_offset"]), "fake_x": _number(group["fake_x"]),
                  "fake_near": _number(0.1 if group["fake_hide"] else 0.0), "fake_limit": _number(0.01 if group["fake_hide"] else 0.3),
                  "fake_shape": _number(group["fake_alpha"] if group["fake_hide"] else 0.0)}
        for mmd_pass, suffix, _flag in (("object", "", "false"), ("object_ss", "SS", "true")):
            head = ' < string MMDPass = "%s";%s >' % (mmd_pass, _subset(members, index))
            if cast:
                out.append("technique %s_Fake%s%s {\n%s}\n" % (name, suffix, head, _fill(_FAKE_PASS, values)))
            else:
                out.append("technique %s_FakeSkip%s%s { }\n" % (name, suffix, head))
    out.append(_MASK_FOOTER)
    return "\n".join(out)


# ---- 配る形: モデルの隣に <モデル名>.emd、fx フォルダにグループごとの .fx ----
FX_FOLDER = "fx"
_BAD_NAME_CHARS = '\\/:*?"<>|'
_BACKSLASH = 0x5C


def _file_stem(name, index, taken):
    """グループの名前から .fx のファイル名（拡張子なし）を作る。

    MME は .fx と .emd を Shift_JIS で読む。Shift_JIS に無い字と、2 バイト目が円記号（0x5C）に
    なる字（「表」「ソ」など。パスの区切りと取り違えられる）を含む名前は使わず、group<番号> にする。
    """
    stem = "".join("_" if (c in _BAD_NAME_CHARS or ord(c) < 32) else c for c in name).strip(" .")
    try:
        # 往復で別の字になるもの（U+301C の波線など）も、emd から見つけられなくなるので使わない。
        risky = any(c.encode("cp932").decode("cp932") != c or
                    (len(c.encode("cp932")) == 2 and c.encode("cp932")[1] == _BACKSLASH) for c in stem)
    except UnicodeEncodeError:
        risky = True
    if not stem or risky:
        stem = "group%d" % index
    if stem.lower() in taken:
        stem = "%s_%d" % (stem, index)
    taken.add(stem.lower())
    return stem


def build_files(look, stem):
    """設定から、配る形のファイル一式を作る。返すのは {モデルのフォルダから見た場所: 中身}。

    stem はモデルのファイル名から拡張子を取ったもの。<stem>.emd は MME がモデルと一緒に読む
    「エフェクト割当」で、材質ごとにどの .fx を当てるかを持つ。.fx はグループごとに 1 本で、
    割り当ての無い材質には既定のグループの .fx が当たる（emd の「Obj =」）。
    髪ごしに眉・目を見せるときは、マスクを描く through_mask.fx も出る（髪の .fx が呼ぶ）。
    髪の落とす影を使うときは、その形を描く fake_mask.fx も出る（受ける側の .fx が呼ぶ）。
    中身の改行は LF。保存するときは cp932・CRLF にする。
    """
    members = _members(look)
    taken = {MASK_STEM, FAKE_STEM}  # マスクの .fx の名前は、グループに使わせない
    stems = {}
    files = {}
    mask_file = MASK_STEM + ".fx" if _uses_through(look) else ""
    if mask_file:
        files["%s/%s" % (FX_FOLDER, mask_file)] = build_mask_fx(look)
    fake_file = FAKE_STEM + ".fx" if _fake_source(look) is not None else ""
    if fake_file:
        files["%s/%s" % (FX_FOLDER, fake_file)] = build_fake_fx(look)
    for index in [0] + sorted(members):
        stems[index] = _file_stem(look["groups"][index]["name"], index, taken)
        one = {"enabled": True, "groups": [look["groups"][index]], "materials": {}}
        files["%s/%s.fx" % (FX_FOLDER, stems[index])] = build_fx(one, 0, mask_file, fake_file, _fake_frame(look))
    sep = chr(_BACKSLASH)  # emd の中のパスの区切りは円記号
    lines = ["[Info]", "Version = 3", "", "[Effect]",
             "Obj = " + FX_FOLDER + sep + stems[0] + ".fx", "Obj.show = true"]
    for material in sorted(look["materials"]):
        group = look["materials"][material]
        if group in stems and group != 0:
            lines.append("Obj[%d] = " % material + FX_FOLDER + sep + stems[group] + ".fx")
    return dict(files, **{stem + ".emd": chr(10).join(lines) + chr(10)})
