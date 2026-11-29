# -*- coding: utf-8 -*-
"""質感（肌・髪・瞳・布・金属など）の項目と、その計算式。

fx_shader.py が .fx に組み込み、ビューアは tools/gen_fx_templates.py がここから作る
（項目の表・D3D12 用のシェーダー・Mac 用のシェーダー）。計算式はこの 1 か所だけに書く。

計算式（BLOCKS の文）の約束:
  - HLSL（シェーダーモデル 3 と 6）と Metal の両方で通る書き方だけを使う。
    ベクトルの pow・max・smoothstep、スカラーからベクトルへの代入（float3 x = 0.5）は使わない。
  - 値は @G@_項目名、画像は「@T_項目名@ 座標)」と書く（括弧は閉じるほうだけ）。
  - 使ってよい変数: L（光へ）, V（カメラへ）, N（法線）, P（位置）, uv, albedo（rgba）, facing, lit, open,
    dark, color, softAt（境目のやわらかさ）, edgeAt（影の縁の色を足す所）, edgeCut（影の縁の色を残す割合。1 そのまま、0 消す）, toward（N と V の内積）, sdfAmount（SDF が明暗を決めている割合。顔の SDF 影の割合が書く）, seenN（カメラから見た法線の横と縦）, maskA, maskB, specColor, lookTime。
    どれを書き換えてよいかは、入る場所（marker）で決まる。
  - 1 つの文は { } で囲まれる。中で作った変数は外へ出ない。
"""

# (名前, 種類, 既定, 最小, 最大)。種類: f 数値 / c 色 / b 入切 / i 番号（選ぶもの）。
FIELDS = (
    # 2 段目の影・影の色
    ("shade2_strength", "f", 0.0, 0.0, 1.0),
    ("shade2_pos", "f", 0.3, 0.0, 1.0),
    ("shade2_soft", "f", 0.05, 0.0, 1.0),
    ("shade2_color", "c", (0.8, 0.7, 0.8), 0.0, 1.0),
    ("shadow_hue", "f", 0.0, -0.5, 0.5),
    ("shadow_sat", "f", 1.0, 0.0, 2.0),
    # 影へ広がる境界の色（境目のぼかしを影の側へだけ広げた所に、色を混ぜる）
    ("border_strength", "f", 0.0, 0.0, 1.0),
    ("border_color", "c", (1.0, 0.1, 0.0), 0.0, 1.0),
    ("border_range", "f", 0.08, 0.0, 1.0),
    ("bounce_strength", "f", 0.0, 0.0, 1.0),
    ("bounce_color", "c", (0.6, 0.75, 1.0), 0.0, 1.0),
    ("ramp_strength", "f", 1.0, 0.0, 1.0),
    # 影のぼかし分け
    ("soft_max", "f", 0.35, 0.0, 1.0),
    ("soft_vary", "f", 0.0, 0.0, 1.0),
    ("soft_vary_scale", "f", 6.0, 1.0, 60.0),
    ("sss_break", "f", 0.0, 0.0, 1.0),        # 影の縁の色を、所どころ途切れさせる量
    ("sss_break_scale", "f", 4.0, 0.5, 40.0), # 途切れの細かさ（画像の中で何回くり返すか）
    ("soft_curve", "f", 0.0, 0.0, 1.0),
    ("fade_strength", "f", 0.0, 0.0, 1.0),
    ("fade_mode", "i", 0, 0, 1),
    ("fade_width", "f", 0.3, 0.02, 1.0),
    ("paint_strength", "f", 1.0, 0.0, 1.0),
    ("cast_soft", "f", 0.0, 0.0, 1.0),
    ("sss_cast", "f", 1.0, 0.0, 1.0),        # 影の縁の色を、落ち影・落とす影の縁にも付ける量（0 で顔の明暗の境目だけ）
    # 凹凸
    ("normal_strength", "f", 1.0, 0.0, 2.0),
    ("normal_flip", "b", False, 0, 1),
    ("detail_strength", "f", 0.5, 0.0, 2.0),
    ("detail_tile", "f", 8.0, 1.0, 64.0),
    ("weave_strength", "f", 0.0, 0.0, 1.0),
    ("weave_scale", "f", 80.0, 10.0, 400.0),
    ("ao_strength", "f", 1.0, 0.0, 1.0),
    ("ao_dark", "f", 1.0, 0.0, 1.0),          # 凹みで色も暗くする割合（0 なら、影になりやすくするだけ）
    # 金属とつや
    ("pbr_strength", "f", 0.0, 0.0, 2.0),
    ("pbr_metal", "f", 0.0, 0.0, 1.0),
    ("pbr_rough", "f", 0.4, 0.05, 1.0),
    ("metal_channel", "i", 0, 0, 3),          # 金属度のマップの、金属度が入っている色（0 R、1 G、2 B、3 A）
    ("rough_channel", "i", 0, 0, 3),          # 粗さのマップの、粗さが入っている色（0 R、1 G、2 B、3 A）
    ("rough_invert", "b", False, 0, 1),       # 粗さのマップを、滑らかさ（白でつるつる）として読む
    ("pbr_toon", "f", 0.0, 0.0, 1.0),
    ("env_strength", "f", 0.0, 0.0, 2.0),
    ("env_sky", "c", (0.75, 0.85, 1.0), 0.0, 1.0),
    ("env_ground", "c", (0.35, 0.3, 0.28), 0.0, 1.0),
    ("coat_strength", "f", 0.0, 0.0, 1.0),
    ("coat_rough", "f", 0.15, 0.05, 1.0),
    # MatCap
    ("matcap1_strength", "f", 0.0, 0.0, 2.0),
    ("matcap1_mode", "i", 0, 0, 3),
    ("matcap1_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    ("matcap2_strength", "f", 0.0, 0.0, 2.0),
    ("matcap2_mode", "i", 0, 0, 3),
    ("matcap2_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    # 髪
    ("ring_strength", "f", 0.0, 0.0, 2.0),
    ("ring_color", "c", (1.0, 0.95, 0.9), 0.0, 1.0),
    ("ring_pos", "f", 0.0, -1.0, 1.0),
    ("ring_width", "f", 0.12, 0.02, 1.0),
    ("ring_follow", "f", 0.5, 0.0, 1.0),
    ("ring_jag", "f", 0.3, 0.0, 1.0),
    ("ring_jag_scale", "f", 60.0, 4.0, 300.0),
    ("ring_uv", "b", False, 0, 1),
    ("ring2_strength", "f", 0.0, 0.0, 2.0),
    ("ring2_color", "c", (1.0, 0.8, 0.7), 0.0, 1.0),
    ("ring2_pos", "f", -0.15, -1.0, 1.0),
    # 色のグラデーション（毛先、足元など）
    ("grad_strength", "f", 0.0, 0.0, 1.0),
    ("grad_mode", "i", 0, 0, 1),
    ("grad_from", "f", 0.0, -5.0, 30.0),
    ("grad_to", "f", 1.0, -5.0, 30.0),
    ("grad_start", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    ("grad_end", "c", (1.0, 0.8, 0.9), 0.0, 1.0),
    # 肌・透け
    ("trans_strength", "f", 0.0, 0.0, 2.0),
    ("trans_color", "c", (1.0, 0.45, 0.35), 0.0, 1.0),
    ("trans_power", "f", 3.0, 0.5, 12.0),
    ("thin_strength", "f", 0.0, 0.0, 1.0),
    ("thin_color", "c", (1.0, 0.95, 0.9), 0.0, 1.0),
    ("wet_strength", "f", 0.0, 0.0, 1.0),
    ("wet_drops", "f", 0.0, 0.0, 1.0),
    ("blush_strength", "f", 0.0, 0.0, 1.0),
    ("blush_color", "c", (1.0, 0.6, 0.6), 0.0, 1.0),
    # 布
    ("sheen_strength", "f", 0.0, 0.0, 2.0),
    ("sheen_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    ("sheen_power", "f", 3.0, 0.5, 10.0),
    ("satin_strength", "f", 0.0, 0.0, 2.0),
    ("satin_width", "f", 0.5, 0.02, 1.0),
    ("satin_turn", "b", False, 0, 1),
    ("stock_strength", "f", 0.0, 0.0, 1.0),
    ("stock_color", "c", (0.12, 0.1, 0.12), 0.0, 1.0),
    ("stock_power", "f", 1.5, 0.2, 6.0),
    # きらめき
    ("glitter_strength", "f", 0.0, 0.0, 4.0),
    ("glitter_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    ("glitter_scale", "f", 120.0, 10.0, 600.0),
    ("glitter_amount", "f", 0.4, 0.0, 1.0),
    ("film_strength", "f", 0.0, 0.0, 1.0),
    ("film_scale", "f", 1.2, 0.2, 5.0),
    ("gem_strength", "f", 0.0, 0.0, 2.0),
    ("gem_color", "c", (1.0, 0.9, 1.0), 0.0, 1.0),
    ("gem_facets", "f", 5.0, 2.0, 20.0),
    # 瞳
    ("eye_parallax", "f", 0.0, 0.0, 0.2),
    ("eye_wobble", "f", 0.0, 0.0, 1.0),
    ("eye_wobble_speed", "f", 1.0, 0.1, 6.0),
    ("eye_caustic", "f", 0.0, 0.0, 2.0),
    ("eye_caustic_color", "c", (1.0, 1.0, 1.0), 0.0, 1.0),
    ("eye_lid", "f", 0.0, 0.0, 1.0),
    ("eye_lid_color", "c", (0.55, 0.45, 0.55), 0.0, 1.0),
    ("eye_u", "f", 0.5, 0.0, 1.0),
    ("eye_v", "f", 0.5, 0.0, 1.0),
    ("eye_radius", "f", 0.32, 0.01, 1.0),
    ("eye_mirror", "i", 0, 0, 2),  # 瞳の数: 0 1 つ / 1 2 つ（画像の中央で左右対称） / 2 2 つ（中心を 2 つ書く）
    ("eye2_u", "f", 0.5, 0.0, 1.0),
    ("eye2_v", "f", 0.5, 0.0, 1.0),
    # 顔の SDF 影（sdf_texture を入れると効く）
    ("sdf_strength", "f", 1.0, 0.0, 1.0),
    ("sdf_mode", "i", 0, 0, 5),
    ("sdf_value", "i", 0, 0, 2),
    ("sdf_flip", "b", False, 0, 1),
    ("sdf_offset", "f", 0.0, -0.25, 0.25),
    ("sdf_side", "f", 0.06, 0.005, 0.5),
    ("sdf_vert", "f", 0.0, 0.0, 1.0),
    ("sdf_blank", "b", False, 0, 1),
    ("sdf_normal", "f", 0.0, 0.0, 1.0),       # SDF が明暗を決める所で、法線から決まる境目の柔らかさを無視する量
    ("sdf_smooth", "f", 0.0, 0.0, 1.0),       # SDF をならす量（0 で画像をそのまま読む。8 ビットの段が縞に見える画像だけ上げる）
)

# 画像と文字の項目。(名前, ADDRESS。空なら画像ではない文字)
TEXTS = (
    ("paint_texture", "WRAP"),    # 描いた影（白いほど影）
    ("soft_texture", "WRAP"),     # 境目のぼかし（白いほどぼかす）
    ("ramp_texture", "CLAMP"),    # 明暗のランプ画像（左が影、右が光。色を掛ける）
    ("normal_texture", "WRAP"),
    ("detail_texture", "WRAP"),
    ("matcap1_texture", "CLAMP"),
    ("matcap2_texture", "CLAMP"),
    ("mask_texture", "WRAP"),     # R つや / G 金属 / B 凹みの影(AO) / A 厚み（透け）
    ("mask2_texture", "WRAP"),    # R MatCap1 / G MatCap2 / B 赤み / A ラメ・薄膜・宝石
    ("rough_texture", "WRAP"),    # 粗さのマップ（白いほど粗い。「粗さ」は、その倍率。読む色と、滑らかさとして読むかを選べる）
    ("metal_texture", "WRAP"),    # 金属度のマップ（白いほど金属。「金属度」は、その倍率。粗さと同じ画像なら、.fx では 1 枚として読む）
    ("blush_morph", ""),          # 赤みを動かすモーフの名前（.fx だけ）
    ("sdf_texture", "WRAP"),      # 顔の SDF マップ（画像はこれで 12 枚。ps_3_0 の 16 枚を使い切る）
    ("sdf_bone", ""),             # 顔の向きを読むボーン（空なら「頭」）
)

LIBRARY = """\
// ---- 質感の部品（Blender アドオンの fx_surface.py と同じ式）----
// 整数の計算だけで作る（sin を使うと、D3D9 と D3D12 で精度が違って別の模様になる）。p は 0.1 きざみ。
float lookMod289(float x) {
    return x - floor((x + 0.5) / 289.0) * 289.0;
}
float lookMix289(float x) {
    return lookMod289((34.0 * x + 1.0) * x);
}
float lookHash(float2 p) {
    float x = lookMod289(floor(p.x * 10.0 + 0.5));
    float y = lookMod289(floor(p.y * 10.0 + 0.5));
    return lookMix289(lookMod289(lookMix289(lookMod289(lookMix289(x) + y)) + x)) / 289.0;
}
// 0〜1 のなめらかな雑音（1 方向）。
float lookNoise(float x) {
    float cell = floor(x);
    float f = x - cell;
    return lerp(lookHash(float2(cell, 7.3)), lookHash(float2(cell + 1.0, 7.3)), f * f * (3.0 - 2.0 * f));
}
// 0〜1 のなめらかな雑音（2 方向）。
float lookNoise2(float2 p) {
    float2 cell = floor(p);
    float2 f = p - cell;
    f = f * f * (float2(3.0, 3.0) - 2.0 * f);
    float low = lerp(lookHash(cell), lookHash(cell + float2(1.0, 0.0)), f.x);
    float high = lerp(lookHash(cell + float2(0.0, 1.0)), lookHash(cell + float2(1.0, 1.0)), f.x);
    return lerp(low, high, f.y);
}
// 色相（1 で 1 周）と彩度を変える。
float3 lookHue(float3 c, float hue, float sat) {
    float angle = hue * 6.2831853;
    float3 k = float3(0.57735, 0.57735, 0.57735);
    float3 turned = c * cos(angle) + cross(k, c) * sin(angle) + k * (dot(k, c) * (1.0 - cos(angle)));
    float gray = dot(turned, float3(0.299, 0.587, 0.114));
    return saturate(lerp(float3(gray, gray, gray), turned, sat));
}
// 画像の横（u の増える向き）と縦（v の増える向き）が、表面のどちらを向くか。
float3 lookTangent(float3 N, float3 P, float2 uv, float alongV) {
    float3 dp1 = ddx(P);
    float3 dp2 = ddy(P);
    float2 d1 = ddx(uv);
    float2 d2 = ddy(uv);
    float side = dot(N, cross(dp1, dp2)) < 0.0 ? -1.0 : 1.0;
    float3 a = cross(dp2, N);
    float3 b = cross(N, dp1);
    float3 t = alongV > 0.5 ? a * d1.y + b * d2.y : a * d1.x + b * d2.x;
    return t * (side / sqrt(dot(t, t) + 0.000000000001));
}
// 接線の向きの凹凸 m（x 右、y 上、z 手前）で、法線を曲げる。
float3 lookBend(float3 N, float3 P, float2 uv, float3 m) {
    float3 t = lookTangent(N, P, uv, 0.0);
    float3 b = lookTangent(N, P, uv, 1.0);
    return normalize(t * m.x - b * m.y + N * m.z);
}
// 丸いハイライト（GGX）。rough が小さいほど鋭い。
// 画像の、決めた色を読む（0 R、1 G、2 B、3 A）。
float lookPick(float4 image, float channel) {
    return channel > 2.5 ? image.a : (channel > 1.5 ? image.b : (channel > 0.5 ? image.g : image.r));
}
// 粗さのマップから、粗さを出す。invert: 滑らかさの画像なら 1。scale: 「粗さ」のつまみ（倍率）。
float lookRough(float4 image, float channel, float invert, float scale) {
    float v = lookPick(image, channel);
    if (invert > 0.5)
        v = 1.0 - v;
    return clamp(v * scale, 0.05, 1.0);
}
float lookGgx(float3 N, float3 L, float3 V, float rough) {
    float3 H = normalize(L + V);
    float nh = saturate(dot(N, H));
    float lh = saturate(dot(L, H));
    float a = rough * rough;
    float d = nh * nh * (a * a - 1.0) + 1.0001;
    return min(a * a / (d * d * max(0.1, lh * lh) * (a * 4.0 + 2.0)), 24.0);
}
// 帯のつや（異方性）。T は毛や糸の流れ。shift で帯の位置をずらす。
float lookBand(float3 N, float3 V, float3 T, float3 from, float shift, float width) {
    float3 t = normalize(T + N * shift);
    float d = dot(t, normalize(V + from));
    float s = sqrt(saturate(1.0 - d * d));
    return pow(s, 6.0 / (width * width * 0.9 + 0.004)) * smoothstep(-1.0, 0.0, d);
}
// まわりの映り込み（空と地面の 2 色と、地平の明るい帯）。
float3 lookEnv(float3 R, float rough, float3 sky, float3 ground) {
    float soft = 0.06 + rough * 0.6;
    float3 c = lerp(ground, sky, saturate(R.y / (soft * 2.0) + 0.5)); // smoothstep だと、クリアコートと一緒のとき MME のコンパイラが落ちる
    float band = (R.y - 0.12) / (0.1 + rough * 0.5);
    return c + sky * (exp(-band * band) * 0.6 * (1.0 - rough * 0.7));
}
// 重ね方: 0 加算、1 乗算、2 スクリーン、3 置き換え。
float3 lookBlend(float3 base, float3 top, float mode, float amount) {
    float3 result = base + top;
    if (mode > 2.5)
        result = top;
    else if (mode > 1.5)
        result = base + top - base * top;
    else if (mode > 0.5)
        result = base * top;
    return lerp(base, result, amount);
}
// 画像が無いときの MatCap（左上からの柔らかい照り）。
float3 lookBall(float2 n) {
    float2 d = n - float2(-0.35, 0.45);
    float core = saturate(1.0 - dot(d, d) * 2.6);
    float glow = core * core * 0.9 + saturate(n.y * 0.5 + 0.2) * 0.15;
    return float3(glow, glow, glow);
}
// 顔の SDF の値を「影に入る角度（0 正面の光でも影、1 真後ろの光でも影にならない）」に直す。
// kind: 0 角度に比例（黒がいつも影）、1 余弦（黒がいつも影）、2 余弦（白がいつも影）。
// 両端は、境目のぼかしの中に残らないように少し外へ出す。
float lookSdfValue(float v, float kind) {
    float s = v;
    if (kind > 1.5)
        s = acos(clamp(2.0 * v - 1.0, -1.0, 1.0)) / 3.14159265;
    else if (kind > 0.5)
        s = acos(clamp(1.0 - 2.0 * v, -1.0, 1.0)) / 3.14159265;
    return s + 0.5 * saturate(s * 40.0 - 39.0) - 0.5 * saturate(1.0 - s * 40.0);
}
// 画像のぼかしに使う、読む細かさ（1 辺 g の升目）。
#ifndef LOOK_GRAD
#define LOOK_GRAD(g) float2(g, 0.0), float2(0.0, g)
#endif
// 光の向き H が、正面 F から何度ずれているか（0 正面、1 真後ろ）。向きが決まらないほど 0 に寄せる。
float lookSdfAngle(float3 F, float3 H) {
    float size = length(H);
    return acos(clamp(dot(H, F) / max(size, 0.0001), -1.0, 1.0)) / 3.14159265 * saturate(size * 20.0);
}
// 影の板の「照明を受ける」: 板が、自分のグループの明暗で影になる所なら 1、光の当たる所なら 0。
// 明暗は法線と光の向き、SDF の画像があれば顔の SDF 影と同じ式（ならし・上下の光・平らな所のぼかしは使わない）。
// sdfH・sdfT は、その場所と左右を返した場所の SDF の画像の値。F・U・R・C は顔の前・上・キャラの右・頭の位置。
// a は (入れ方, 値の種類, 左右を入れ替える, 正面のなじませ)、b は (影の来る早さ, 強度, 真っ黒な所は普通の影, 影の範囲)。
// c は (決め方, 出し始める角度)。決め方 1 は「光の角度（左右）」: 顔の中心から見てキャラの右にある所は、光が左から
// 角度より大きく回り込んだときだけ影（左にある所は、その逆）。SDF の画像も法線も使わない。
float lookPlateDark(float3 N, float3 L, float3 P, float hasSdf, float4 sdfH, float4 sdfT, float3 F, float3 U, float3 R, float3 C,
                    float4 a, float4 b, float2 c) {
    // 横から回り込んだ量は、光の向きそのままで測る（真上・真下の光は横へ回っていないので、左右とも影にしない）。
    float3 flatLight = L - U * dot(L, U);
    if (c.x > 0.5) {
        float plateSide = dot(P - C, R) >= 0.0 ? 1.0 : -1.0;
        return plateSide * dot(flatLight, R) < -sin(radians(c.y)) ? 1.0 : 0.0;
    }
    // グループの明暗で決めるときも、真上・真下から 10 度までの光では影にしない（左右の判定が決まらず、両側に出る）。
    if (length(flatLight) < 0.17)
        return 0.0;
    float facing = dot(N, L) * 0.5 + 0.5;
    if (hasSdf > 0.5) {
        float k = saturate(dot(L, R) / a.w * 0.5 + 0.5);
        if (a.z > 0.5)
            k = 1.0 - k;
        float fromLeft = sdfH.r;
        float fromRight = sdfH.g;
        float seen = max(sdfH.r, sdfH.g);
        if (a.x > 4.5) {
            fromLeft = (sdfH.r + sdfH.g) * 0.5;
            fromRight = (sdfT.r + sdfT.g) * 0.5;
            seen = max(max(sdfH.r, sdfH.g), max(sdfT.r, sdfT.g));
        } else if (a.x > 3.5) {
            fromLeft = sdfH.a;
            fromRight = sdfT.a;
            seen = max(sdfH.a, sdfT.a);
        } else if (a.x > 2.5) {
            float across = saturate(dot(P - C, R) * 20.0 + 0.5);
            fromLeft = lerp(sdfH.r, sdfH.g, across);
            fromRight = lerp(sdfH.g, sdfH.r, across);
        } else if (a.x > 0.5 && a.x < 1.5) {
            fromRight = sdfT.r;
            seen = max(sdfH.r, sdfT.r);
        }
        float side = lerp(lookSdfValue(fromLeft, a.y), lookSdfValue(fromRight, a.y), k);
        float plateSign = side - lookSdfAngle(F, L - U * dot(L, U)) - b.x;
        float use = b.y;
        if (b.z > 0.5)
            use *= saturate(seen * 40.0);
        facing = lerp(facing, 0.5 + plateSign, use);
    }
    return facing < b.w ? 1.0 : 0.0;
}
// 瞳の中心から見た位置（半径 1）。瞳が 2 つあるときは、近いほうの中心を使う。
// mode: 0 1 つ、1 2 つ（u = 0.5 で左右対称）、2 2 つ（2 つ目の中心は u2, v2）。
float2 lookEye(float2 uv, float u, float v, float radius, float mode, float u2, float v2) {
    float2 a = uv - float2(u, v);
    float2 b = uv - (mode > 1.5 ? float2(u2, v2) : float2(1.0 - u, v));
    return (mode > 0.5 && dot(b, b) < dot(a, a) ? b : a) / radius;
}
"""


class Block:
    """計算式 1 つ。marker の場所に、conditions がそろったときだけ入る。

    conditions は (項目, 判定)。判定は ">0"（数値が 0 より大きい）、"set"（画像・文字がある）、
    "unset"（無い）、"hue"（影の色相・彩度のどちらかが既定と違う）。
    """

    def __init__(self, name, marker, conditions, text, declare=""):
        self.name, self.marker, self.conditions = name, marker, conditions
        self.text, self.declare = text, declare


BLOCKS = (
    # ---- UV（画像を引く前）: uv を書き換える ----
    Block("瞳の視差", "UV", (("eye_parallax", ">0"),), """\
    float2 eyeAt = lookEye(uv, @G@_eye_u, @G@_eye_v, @G@_eye_radius, @G@_eye_mirror, @G@_eye2_u, @G@_eye2_v);
    float eyeIn = saturate(1.0 - dot(eyeAt, eyeAt)); // 縁では動かさない
    // 顔の正面から見たときは絵を動かさない（瞳の面は外を向いているので、V をそのまま使うと寄り目になる）。
    float3 eyeGaze = V - @G@_eyeFront;
    float2 eyeSee = float2(dot(eyeGaze, lookTangent(N, P, uv, 0.0)), dot(eyeGaze, lookTangent(N, P, uv, 1.0)));
    // 動く量は半径の半分まで。縁で 0 になるので、瞳の絵の外は拾わない。
    float2 eyeMove = eyeSee * (@G@_eye_parallax * 4.0 / max(dot(N, V), 0.35));
    eyeMove *= min(1.0, 0.5 / max(length(eyeMove), 0.0001));
    uv -= eyeMove * (@G@_eye_radius * eyeIn);
""", """\
// 頭のボーンから、顔の前。
float4x4 @G@_eyeHead : CONTROLOBJECT < string name = "(self)"; string item = "@sdf_bone@"; >;
static float3 @G@_eyeFront = dot(@G@_eyeHead[2].xyz, @G@_eyeHead[2].xyz) > 0.1 ? -normalize(@G@_eyeHead[2].xyz) : float3(0.0, 0.0, -1.0);
"""),
    Block("ハイライトのゆれ", "UV", (("eye_wobble", ">0"),), """\
    float wobbleAt = lookTime * 6.2831853 * @G@_eye_wobble_speed;
    uv += float2(sin(wobbleAt + uv.y * 9.0), cos(wobbleAt * 1.37 + uv.x * 7.0)) * (0.02 * @G@_eye_wobble * @G@_eye_radius);
"""),
    # ---- NORMAL: N を書き換える ----
    Block("ノーマルマップ", "NORMAL", (("normal_texture", "set"), ("normal_strength", ">0")), """\
    float3 bump = (@T_normal_texture@ uv).xyz * 2.0 - 1.0) * float3(@G@_normal_strength, @G@_normal_strength, 1.0);
    if (@G@_normal_flip > 0.5)
        bump.y = -bump.y;
    N = lookBend(N, P, uv, float3(bump.x, bump.y, max(bump.z, 0.05)));
"""),
    Block("細部ノーマル", "NORMAL", (("detail_texture", "set"), ("detail_strength", ">0")), """\
    float3 fine = (@T_detail_texture@ uv * @G@_detail_tile).xyz * 2.0 - 1.0) * float3(@G@_detail_strength, @G@_detail_strength, 1.0);
    if (@G@_normal_flip > 0.5)
        fine.y = -fine.y;
    N = lookBend(N, P, uv, float3(fine.x, fine.y, max(fine.z, 0.05)));
"""),
    # ---- ALBEDO: albedo を書き換える ----
    Block("色のグラデーション", "ALBEDO", (("grad_strength", ">0"),), """\
    float gradAt = @G@_grad_mode > 0.5 ? P.y : uv.y;
    float gradT = saturate((gradAt - @G@_grad_from) / (abs(@G@_grad_to - @G@_grad_from) < 0.001 ? 0.001 : @G@_grad_to - @G@_grad_from));
    albedo.rgb *= lerp(float3(1.0, 1.0, 1.0), lerp(@G@_grad_start, @G@_grad_end, gradT * gradT * (3.0 - 2.0 * gradT)), @G@_grad_strength);
"""),
    Block("織り目", "ALBEDO", (("weave_strength", ">0"),), """\
    float2 weave = uv * @G@_weave_scale;
    float weaveFade = saturate(1.6 - 2.0 * max(fwidth(weave.x), fwidth(weave.y)));
    float2 cross2 = frac(weave) - float2(0.5, 0.5);
    float over = frac((floor(weave.x) + floor(weave.y)) * 0.5) < 0.25 ? 1.0 : 0.0;
    float thread = lerp(cos(cross2.x * 3.14159) * (0.7 + 0.3 * cos(cross2.y * 3.14159)), cos(cross2.y * 3.14159) * (0.7 + 0.3 * cos(cross2.x * 3.14159)), over);
    float grain = lookHash(floor(weave)) * 0.25;
    albedo.rgb *= 1.0 - (0.55 - 0.45 * thread + grain * 0.4) * 0.5 * @G@_weave_strength * weaveFade;
"""),
    Block("赤み", "ALBEDO", (("blush_strength", ">0"), ("blush_morph", "unset")), """\
    albedo.rgb *= lerp(float3(1.0, 1.0, 1.0), @G@_blush_color, @G@_blush_strength * maskB.b);
"""),
    Block("赤み（モーフで動かす）", "ALBEDO", (("blush_strength", ">0"), ("blush_morph", "set")), """\
    albedo.rgb *= lerp(float3(1.0, 1.0, 1.0), @G@_blush_color, @G@_blush_strength * maskB.b * @G@_blushAmount);
""", """\
float @G@_blushAmount : CONTROLOBJECT < string name = "(self)"; string item = "@blush_morph@"; >;
"""),
    Block("ストッキング", "ALBEDO", (("stock_strength", ">0"),), """\
    float stockSheer = pow(toward + 0.0001, @G@_stock_power);
    albedo.rgb = lerp(albedo.rgb, lerp(@G@_stock_color, albedo.rgb * (@G@_stock_color * 0.45 + float3(0.55, 0.55, 0.55)), stockSheer * 0.8), @G@_stock_strength);
"""),
    Block("濡れ（色）", "ALBEDO", (("wet_strength", ">0"),), """\
    albedo.rgb *= lerp(float3(1.0, 1.0, 1.0), float3(0.86, 0.83, 0.82), @G@_wet_strength * maskA.r);
"""),
    # ---- FACING: facing を書き換える ----
    Block("顔の SDF 影の割合", "FACING", (("sdf_texture", "set"), ("sdf_strength", ">0")), """    // SDF が明暗を決める割合だけを先に出す（平らな所ほどぼかすが使う。SDF の影そのものは、境目の柔らかさが決まったあとで出す）。
    float4 sdfSeenH = @T_sdf_texture@ uv);
    float4 sdfSeenT = @T_sdf_texture@ float2(1.0 - uv.x, uv.y));
    float sdfSeen0 = max(sdfSeenH.r, sdfSeenH.g);
    if (@G@_sdf_mode > 4.5)
        sdfSeen0 = max(max(sdfSeenH.r, sdfSeenH.g), max(sdfSeenT.r, sdfSeenT.g));
    else if (@G@_sdf_mode > 3.5)
        sdfSeen0 = max(sdfSeenH.a, sdfSeenT.a);
    else if (@G@_sdf_mode > 0.5 && @G@_sdf_mode < 1.5)
        sdfSeen0 = max(sdfSeenH.r, sdfSeenT.r);
    sdfAmount = @G@_sdf_strength;
    if (@G@_sdf_blank > 0.5)
        sdfAmount *= saturate(sdfSeen0 * 40.0);
"""),
    # ---- SOFT: softAt（境目のやわらかさ）を書き換える ----
    Block("平らな所ほどぼかす", "SOFT", (("soft_curve", ">0"),), """\
    float bend = length(fwidth(N)) / max(length(fwidth(P)), 0.00001);
    // SDF が明暗を決める所では、法線の曲がり具合を「法線を無視する量」だけ使わない
    //（法線を平らにした顔では、顔じゅうが「平ら」になって、SDF の影がぼけて薄れる）。
    float bendUse = 1.0 - sdfAmount * @G@_sdf_normal;
    softAt = lerp(softAt, @G@_soft_max, saturate(1.1 - bend * 0.3) * @G@_soft_curve * bendUse);
"""),
    Block("縁の途切れ", "SOFT", (("sss_break", ">0"),), """\
    float cut1 = lookNoise2(uv * @G@_sss_break_scale + float2(3.1, 7.7)) * 0.65 + lookNoise2(uv * @G@_sss_break_scale * 2.7 + float2(5.3, 2.9)) * 0.35;
    edgeCut = lerp(1.0, smoothstep(0.0, 1.0, saturate((cut1 - @G@_sss_break * 0.58) * 4.0 + 0.5)), saturate(@G@_sss_break * 4.0));
"""),
    Block("ぼかしのむら", "SOFT", (("soft_vary", ">0"),), """\
    float patch1 = lookNoise2(uv * @G@_soft_vary_scale) * 0.7 + lookNoise2(uv * @G@_soft_vary_scale * 2.3 + float2(5.2, 1.3)) * 0.3;
    softAt = lerp(softAt, @G@_soft_max, saturate((patch1 - 0.36) * 3.6) * @G@_soft_vary);
"""),
    Block("ぼかしの画像", "SOFT", (("soft_texture", "set"),), """\
    softAt = lerp(softAt, @G@_soft_max, (@T_soft_texture@ uv).r));
"""),
    Block("顔の SDF 影", "SOFT", (("sdf_texture", "set"), ("sdf_strength", ">0")), """\
    float3 sdfF = @G@_sdfFront;
    float3 sdfU = @G@_sdfUp;
    float3 sdfR = @G@_sdfRight;
    float4 sdfHere = @T_sdf_texture@ uv);
    float4 sdfThere = @T_sdf_texture@ float2(1.0 - uv.x, uv.y));
    float sdfSeen = max(sdfHere.r, sdfHere.g);
    float4 sdfRawH = sdfHere, sdfRawT = sdfThere;
    // 「SDF をならす」（既定は切）。切ると、画像をそのまま読む（境目は、画像の値どおりになめらか）。
    // 入れると、まわりの値の近い所をならす（8 ビットの段が縞に見える画像向け）。ならす量はこの値を掛ける。
    if (@G@_sdf_smooth > 0.0) {
        // 画像の値の段（1/255 刻み）が、ぼかした影では縞に見える。まわりの 40 か所の、値の近い所をならす。
        // 影の境目をぼかすほど、広く、値の離れた所までならすので、影の形（鼻・まぶた・顔の中央の線）も一緒にぼける。
        // 境目の柔らかさは、ぼかしのむら・ぼかしの画像・平らな所ほどぼかすを入れたあとの、この場所の値（softAt）を使う
        //（グループの値だけを見ると、むらでぼかした所の SDF がならされず、値の細かい凸凹が筋になって見える）。
        float sdfBlur = softAt * 0.5;
        float sdfReach = min(0.03 + 0.35 * sdfBlur, 0.1);
        float sdfRange = 1.0 / (0.012 + 0.3 * sdfBlur + 40.0 * sdfBlur * sdfBlur);
        float4 sdfSumH = sdfHere * 0.001, sdfSumT = sdfThere * 0.001;
        float4 sdfAllH = float4(0.001, 0.001, 0.001, 0.001), sdfAllT = sdfAllH;
        // この場所（H）と、左右を返した場所（T）は、別々の回し方でならす（一緒に回すと、ほかの質感と重ねたときに
        // ps_3_0 の一時レジスタが足りなくなる）。真っ黒な所（顔の外）は混ぜない。
        for (int sdfI = 0; sdfI < 40; sdfI++) {
            float sdfPart = (float(sdfI) + 0.5) / 40.0;
            float sdfTurn = float(sdfI) * 2.39996;
            float4 sdfA = @TG_sdf_texture@ uv + float2(cos(sdfTurn), sin(sdfTurn)) * (sqrt(sdfPart) * sdfReach), LOOK_GRAD(sdfReach * 0.095));
            float4 sdfDa = (sdfA - sdfHere) * sdfRange;
            float4 sdfWa = saturate(1.0 - sdfDa * sdfDa * 0.25);
            float sdfMa = saturate((@G@_sdf_mode > 3.5 && @G@_sdf_mode < 4.5 ? sdfA.a : max(max(sdfA.r, sdfA.g), sdfA.b)) * 40.0);
            sdfWa *= sdfWa * (exp(-2.0 * sdfPart) * sdfMa);
            sdfSumH += sdfA * sdfWa;
            sdfAllH += sdfWa;
        }
        for (int sdfJ = 0; sdfJ < 40; sdfJ++) {
            float sdfPart = (float(sdfJ) + 0.5) / 40.0;
            float sdfTurn = float(sdfJ) * 2.39996;
            float4 sdfB = @TG_sdf_texture@ float2(1.0 - uv.x, uv.y) + float2(cos(sdfTurn), sin(sdfTurn)) * (sqrt(sdfPart) * sdfReach), LOOK_GRAD(sdfReach * 0.095));
            float4 sdfDb = (sdfB - sdfThere) * sdfRange;
            float4 sdfWb = saturate(1.0 - sdfDb * sdfDb * 0.25);
            float sdfMb = saturate((@G@_sdf_mode > 3.5 && @G@_sdf_mode < 4.5 ? sdfB.a : max(max(sdfB.r, sdfB.g), sdfB.b)) * 40.0);
            sdfWb *= sdfWb * (exp(-2.0 * sdfPart) * sdfMb);
            sdfSumT += sdfB * sdfWb;
            sdfAllT += sdfWb;
        }
        // ならして動かすのは、くっきりした影では段 1.5 つ分まで。値の急に変わる所（頬の三角・顔の中央の線）では、
        // 混ぜる点の組が画素ごとに入れ替わって値が揺れ、境目がギザギザになる。ぼかすほど、今までどおり大きく動かす。
        float sdfLimit = (0.006 + 400.0 * sdfBlur * sdfBlur * sdfBlur) * @G@_sdf_smooth;
        float4 sdfLimit4 = float4(sdfLimit, sdfLimit, sdfLimit, sdfLimit);
        sdfHere = sdfRawH + clamp(sdfSumH / sdfAllH - sdfRawH, -sdfLimit4, sdfLimit4);
        sdfThere = sdfRawT + clamp(sdfSumT / sdfAllT - sdfRawT, -sdfLimit4, sdfLimit4);
    }
    float lightUp = dot(L, sdfU);
    float lightRight = dot(L, sdfR);
    float sdfK = saturate(lightRight / @G@_sdf_side * 0.5 + 0.5);
    if (@G@_sdf_flip > 0.5)
        sdfK = 1.0 - sdfK;
    float sdfFromLeft = sdfHere.r;
    float sdfFromRight = sdfHere.g;
    if (@G@_sdf_mode > 4.5) {
        // 値を 2 つに分けて入れた 1 枚（R が明るい半分、G が暗い半分。細かい段が出にくい）。
        sdfFromLeft = (sdfHere.r + sdfHere.g) * 0.5;
        sdfFromRight = (sdfThere.r + sdfThere.g) * 0.5;
        sdfSeen = max(max(sdfRawH.r, sdfRawH.g), max(sdfRawT.r, sdfRawT.g));
    } else if (@G@_sdf_mode > 3.5) {
        sdfFromLeft = sdfHere.a;
        sdfFromRight = sdfThere.a;
        sdfSeen = max(sdfRawH.a, sdfRawT.a);
    } else if (@G@_sdf_mode > 2.5) {
        float sdfHalf = saturate(dot(P - @G@_sdfCenter, sdfR) * 20.0 + 0.5);
        sdfFromLeft = lerp(sdfHere.r, sdfHere.g, sdfHalf);
        sdfFromRight = lerp(sdfHere.g, sdfHere.r, sdfHalf);
    } else if (@G@_sdf_mode > 0.5 && @G@_sdf_mode < 1.5) {
        sdfFromRight = sdfThere.r;
        sdfSeen = max(sdfRawH.r, sdfRawT.r);
    }
    float sdfSide = lerp(lookSdfValue(sdfFromLeft, @G@_sdf_value), lookSdfValue(sdfFromRight, @G@_sdf_value), sdfK);
    float sdfSign = sdfSide - lookSdfAngle(sdfF, L - sdfU * lightUp) - @G@_sdf_offset;
    if (@G@_sdf_vert > 0.0) {
        float sdfFour = @G@_sdf_mode > 1.5 && @G@_sdf_mode < 2.5 ? 1.0 : 0.0;
        float sdfKv = lerp(1.0, saturate(lightUp / @G@_sdf_side * 0.5 + 0.5), sdfFour);
        float sdfTall = lerp(lookSdfValue(sdfHere.a, @G@_sdf_value), lookSdfValue(sdfHere.b, @G@_sdf_value), sdfKv)
            - lookSdfAngle(sdfF, L - sdfR * lightRight) - @G@_sdf_offset;
        float sdfKeep = lerp(saturate(lightUp), 1.0, sdfFour) * saturate(1.0 - abs(lightRight));
        sdfSign = lerp(sdfSign, min(sdfSign, sdfTall), sdfKeep * @G@_sdf_vert);
    }
    float sdfUse = @G@_sdf_strength;
    if (@G@_sdf_blank > 0.5)
        sdfUse *= saturate(sdfSeen * 40.0);
    // 真上・真下に近い光では、左右のどちらの影かが決まらない（横向きの成分が小さく、向きが揺れる）。
    // SDF を薄めて、ふつうの明暗に戻す（真上・真下から約 14 度で SDF が消え始め、約 6 度で無くなる）。
    sdfUse *= saturate((length(L - sdfU * lightUp) - 0.1) * 6.6667);
    facing = lerp(facing, 0.5 + sdfSign, sdfUse);
""", """\
// 頭のボーンから、顔の前・上・キャラの右（MMD のモデルは -Z を向いている）。
float4x4 @G@_sdfHead : CONTROLOBJECT < string name = "(self)"; string item = "@sdf_bone@"; >;
static bool @G@_sdfFound = dot(@G@_sdfHead[2].xyz, @G@_sdfHead[2].xyz) > 0.1;
static float3 @G@_sdfFront = @G@_sdfFound ? -normalize(@G@_sdfHead[2].xyz) : float3(0.0, 0.0, -1.0);
static float3 @G@_sdfUp = @G@_sdfFound ? normalize(@G@_sdfHead[1].xyz) : float3(0.0, 1.0, 0.0);
static float3 @G@_sdfRight = @G@_sdfFound ? -normalize(@G@_sdfHead[0].xyz) : float3(-1.0, 0.0, 0.0);
static float3 @G@_sdfCenter = @G@_sdfHead[3].xyz;
"""),
    Block("凹みの影", "SOFT", (("mask_texture", "set"), ("ao_strength", ">0")), """\
    facing -= (1.0 - maskA.b) * 0.6 * @G@_ao_strength;
    albedo.rgb *= lerp(1.0, 0.5 + 0.5 * maskA.b, @G@_ao_strength * @G@_ao_dark);
"""),
    # ---- LITMASK: lit を書き換える（落ち影を重ねる前）----
    Block("片ぼかし", "LITMASK", (("fade_strength", ">0"),), """\
    float fadeAt = @G@_fade_mode > 0.5 ? (facing - @G@_ShadePos) / @G@_fade_width : (@G@_ShadePos - facing) / @G@_fade_width;
    float fadeT = saturate(fadeAt);
    fadeT = fadeT * fadeT * (3.0 - 2.0 * fadeT);
    lit = @G@_fade_mode > 0.5 ? lit * lerp(1.0, fadeT, @G@_fade_strength) : max(lit, fadeT * @G@_fade_strength);
"""),
    Block("描いた影", "LITMASK", (("paint_texture", "set"), ("paint_strength", ">0")), """\
    float painted = (@T_paint_texture@ uv).r) * @G@_paint_strength;
    lit = min(lit, 1.0 - painted);
    edgeAt = 1.6 * painted * (1.0 - painted);
"""),
    # ---- CAST: open（落ち影）を書き換える。.fx だけ（ビューアは model.frag.hlsl の ShadowTerm に同じ式がある）----
    Block("落ち影のぼかし", "CAST", (("cast_soft", ">0"),), """\
    if (selfShadow@NOT_EXCELLENT@)
        open = lerp(1.0, @G@_ShadowSoft(IN.ZCalcTex), @G@_SelfShadow);
""", """\
// 落ち影を、影を落とす物から遠いほどぼかす（近くはくっきり）。
float @G@_ShadowSoft(float4 z) {
    z /= z.w;
    float2 at = float2(1.0 + z.x, 1.0 - z.y) * 0.5;
    float gain = parthf ? SHADOW_GAIN_MODE2 * at.y : SHADOW_GAIN_MODE1;
    static const float2 spots[12] = {
        float2(0.0, 0.35), float2(0.303, -0.175), float2(-0.303, -0.175), float2(0.6, 0.0), float2(0.185, 0.571),
        float2(-0.485, 0.353), float2(-0.485, -0.353), float2(0.185, -0.571), float2(0.707, 0.707),
        float2(-0.966, 0.259), float2(-0.259, -0.966), float2(0.966, -0.259) };
    float gap = 0.0;
    float hits = 0.0;
    for (int i = 0; i < 12; i++) {
        float behind = z.z - tex2D(ShadowBufSampler, at + spots[i] * (0.006 * @G@_cast_soft)).r;
        float hit = behind * gain > 0.3 ? 1.0 : 0.0;
        gap += behind * hit;
        hits += hit;
    }
    float reach = saturate(gap / max(hits, 1.0) * 120.0) * 0.006 * @G@_cast_soft + 0.00025;
    float open = 0.0;
    for (int j = 0; j < 12; j++) {
        float behind = max(z.z - tex2D(ShadowBufSampler, at + spots[j] * reach).r, 0.0);
        open += 1.0 - saturate(behind * gain - 0.3);
    }
    return any(saturate(at) != at) ? 1.0 : open / 12.0;
}
"""),
    # ---- DARK: dark（影の色）を書き換える ----
    Block("2 段目の影", "DARK", (("shade2_strength", ">0"),), """\
    float lit2 = smoothstep(@G@_shade2_pos - @G@_shade2_soft * 0.5 - 0.0005, @G@_shade2_pos + @G@_shade2_soft * 0.5 + 0.0005, facing);
    dark *= lerp(float3(1.0, 1.0, 1.0), lerp(@G@_shade2_color, float3(1.0, 1.0, 1.0), lit2), @G@_shade2_strength);
"""),
    Block("影の色相と彩度", "DARK", (("shadow_hue", "hue"),), """\
    dark = lookHue(dark, @G@_shadow_hue, @G@_shadow_sat);
"""),
    Block("影へ広がる境界の色", "DARK", (("border_strength", ">0"),), """\
    // 境目のぼかしを、影の側へだけ「広がる幅」だけ広げる（光の側の端はそのまま）。
    // 広げた所では、影の色を光の色へ「広がる色」の分だけ寄せる。影の外側ほど遅れて暗くなる。
    // 落ち影の中では広げない（明暗に落ち影を掛けてから測る）。影そのものの境目は変えない。
    float borderMin = @G@_ShadePos - softAt * 0.5 - @G@_border_range;
    float borderW = saturate((facing * open - borderMin) / (softAt + @G@_border_range + 0.001));
    dark = lerp(dark, albedo.rgb, borderW * @G@_border_color * @G@_border_strength);
"""),
    # ---- LIT: color（明暗を混ぜたあと）を書き換える ----
    Block("ランプ画像", "LIT", (("ramp_texture", "set"), ("ramp_strength", ">0")), """\
    float rampAt = min(saturate(facing), 0.02 + 0.96 * max(open, saturate(facing) * 0.4));
    color = lerp(color, albedo.rgb * (@T_ramp_texture@ float2(rampAt, 0.5)).rgb), @G@_ramp_strength);
"""),
    Block("影の照り返し", "LIT", (("bounce_strength", ">0"),), """\
    color += albedo.rgb * @G@_bounce_color * ((0.35 + 0.65 * saturate(0.5 - 0.5 * N.y)) * (1.0 - lit) * @G@_bounce_strength * 0.6);
"""),
    Block("薄い布の透け", "LIT", (("thin_strength", ">0"),), """\
    color = lerp(color, albedo.rgb * @G@_thin_color, saturate(-dot(N, L)) * @G@_thin_strength * maskA.a);
"""),
    # ---- GLOSS: color（つやの前後）を書き換える ----
    Block("厚みの透け", "GLOSS", (("trans_strength", ">0"),), """\
    float through = pow(saturate(dot(V, normalize(N * 0.35 - L))) + 0.0001, @G@_trans_power);
    color += (albedo.rgb * 0.6 + float3(0.4, 0.4, 0.4)) * @G@_trans_color * (through * @G@_trans_strength * maskA.a * (0.12 + 0.88 * (1.0 - toward)));
"""),
    Block("金属とつや", "GLOSS", (("pbr_strength", ">0"), ("metal_texture", "unset"), ("rough_texture", "unset")), """\
    float metal = @G@_pbr_metal * maskA.g;
    float gloss = lookGgx(N, L, V, @G@_pbr_rough) * saturate(dot(N, L) * 2.0) * (0.15 + 0.85 * open);
    gloss = lerp(gloss, smoothstep(0.7, 0.95, gloss) * 1.6, @G@_pbr_toon);
    color = color * (1.0 - metal * 0.55 * saturate(@G@_pbr_strength)) + lerp(float3(0.22, 0.22, 0.22), albedo.rgb, metal) * (gloss * @G@_pbr_strength * maskA.r);
"""),
    Block("金属とつや（粗さのマップ）", "GLOSS", (("pbr_strength", ">0"), ("metal_texture", "unset"), ("rough_texture", "set")), """\
    float metal = @G@_pbr_metal * maskA.g;
    float rough = lookRough(@T_rough_texture@ uv), @G@_rough_channel, @G@_rough_invert, @G@_pbr_rough);
    float gloss = lookGgx(N, L, V, rough) * saturate(dot(N, L) * 2.0) * (0.15 + 0.85 * open);
    gloss = lerp(gloss, smoothstep(0.7, 0.95, gloss) * 1.6, @G@_pbr_toon);
    color = color * (1.0 - metal * 0.55 * saturate(@G@_pbr_strength)) + lerp(float3(0.22, 0.22, 0.22), albedo.rgb, metal) * (gloss * @G@_pbr_strength * maskA.r);
"""),
    Block("金属とつや（金属度のマップ）", "GLOSS", (("pbr_strength", ">0"), ("metal_texture", "set"), ("rough_texture", "unset")), """\
    float metal = @G@_pbr_metal * maskA.g * lookPick(@T_metal_texture@ uv), @G@_metal_channel);
    float gloss = lookGgx(N, L, V, @G@_pbr_rough) * saturate(dot(N, L) * 2.0) * (0.15 + 0.85 * open);
    gloss = lerp(gloss, smoothstep(0.7, 0.95, gloss) * 1.6, @G@_pbr_toon);
    color = color * (1.0 - metal * 0.55 * saturate(@G@_pbr_strength)) + lerp(float3(0.22, 0.22, 0.22), albedo.rgb, metal) * (gloss * @G@_pbr_strength * maskA.r);
"""),
    Block("金属とつや（金属度・粗さのマップ）", "GLOSS", (("pbr_strength", ">0"), ("metal_texture", "set"), ("rough_texture", "set")), """\
    float metal = @G@_pbr_metal * maskA.g * lookPick(@T_metal_texture@ uv), @G@_metal_channel);
    float rough = lookRough(@T_rough_texture@ uv), @G@_rough_channel, @G@_rough_invert, @G@_pbr_rough);
    float gloss = lookGgx(N, L, V, rough) * saturate(dot(N, L) * 2.0) * (0.15 + 0.85 * open);
    gloss = lerp(gloss, smoothstep(0.7, 0.95, gloss) * 1.6, @G@_pbr_toon);
    color = color * (1.0 - metal * 0.55 * saturate(@G@_pbr_strength)) + lerp(float3(0.22, 0.22, 0.22), albedo.rgb, metal) * (gloss * @G@_pbr_strength * maskA.r);
"""),
    Block("映り込み", "GLOSS", (("env_strength", ">0"), ("metal_texture", "unset"), ("rough_texture", "unset")), """\
    float metal = @G@_pbr_metal * maskA.g;
    float edge = pow(1.0 - toward + 0.0001, 5.0);
    float3 tone = lerp(float3(0.04, 0.04, 0.04), albedo.rgb, metal);
    color += lookEnv(reflect(-V, N), @G@_pbr_rough, @G@_env_sky, @G@_env_ground) * (tone + (float3(1.0, 1.0, 1.0) - tone) * (edge * (1.0 - @G@_pbr_rough))) * (@G@_env_strength * maskA.r);
"""),
    Block("映り込み（粗さのマップ）", "GLOSS", (("env_strength", ">0"), ("metal_texture", "unset"), ("rough_texture", "set")), """\
    float metal = @G@_pbr_metal * maskA.g;
    float rough = lookRough(@T_rough_texture@ uv), @G@_rough_channel, @G@_rough_invert, @G@_pbr_rough);
    float edge = pow(1.0 - toward + 0.0001, 5.0);
    float3 tone = lerp(float3(0.04, 0.04, 0.04), albedo.rgb, metal);
    color += lookEnv(reflect(-V, N), rough, @G@_env_sky, @G@_env_ground) * (tone + (float3(1.0, 1.0, 1.0) - tone) * (edge * (1.0 - rough))) * (@G@_env_strength * maskA.r);
"""),
    Block("映り込み（金属度のマップ）", "GLOSS", (("env_strength", ">0"), ("metal_texture", "set"), ("rough_texture", "unset")), """\
    float metal = @G@_pbr_metal * maskA.g * lookPick(@T_metal_texture@ uv), @G@_metal_channel);
    float edge = pow(1.0 - toward + 0.0001, 5.0);
    float3 tone = lerp(float3(0.04, 0.04, 0.04), albedo.rgb, metal);
    color += lookEnv(reflect(-V, N), @G@_pbr_rough, @G@_env_sky, @G@_env_ground) * (tone + (float3(1.0, 1.0, 1.0) - tone) * (edge * (1.0 - @G@_pbr_rough))) * (@G@_env_strength * maskA.r);
"""),
    Block("映り込み（金属度・粗さのマップ）", "GLOSS", (("env_strength", ">0"), ("metal_texture", "set"), ("rough_texture", "set")), """\
    float metal = @G@_pbr_metal * maskA.g * lookPick(@T_metal_texture@ uv), @G@_metal_channel);
    float rough = lookRough(@T_rough_texture@ uv), @G@_rough_channel, @G@_rough_invert, @G@_pbr_rough);
    float edge = pow(1.0 - toward + 0.0001, 5.0);
    float3 tone = lerp(float3(0.04, 0.04, 0.04), albedo.rgb, metal);
    color += lookEnv(reflect(-V, N), rough, @G@_env_sky, @G@_env_ground) * (tone + (float3(1.0, 1.0, 1.0) - tone) * (edge * (1.0 - rough))) * (@G@_env_strength * maskA.r);
"""),
    Block("帯のつや（天使の輪）", "GLOSS", (("ring_strength", ">0"),), """\
    float3 flow = float3(0.0, 1.0, 0.0) - N * N.y;
    flow = @G@_ring_uv > 0.5 ? lookTangent(N, P, uv, 1.0) : flow / sqrt(dot(flow, flow) + 0.0001);
    float jag = (lookNoise(uv.x * @G@_ring_jag_scale) - 0.5) * @G@_ring_jag * 0.5;
    float3 from = lerp(L, float3(0.0, 0.35, 0.0), @G@_ring_follow);
    color += @G@_ring_color * (lookBand(N, V, flow, from, jag - @G@_ring_pos, @G@_ring_width) * @G@_ring_strength * maskA.r * (0.35 + 0.65 * lit));
"""),
    Block("帯のつや 2 本目", "GLOSS", (("ring2_strength", ">0"),), """\
    float3 flow = float3(0.0, 1.0, 0.0) - N * N.y;
    flow = @G@_ring_uv > 0.5 ? lookTangent(N, P, uv, 1.0) : flow / sqrt(dot(flow, flow) + 0.0001);
    float jag = (lookNoise(uv.x * @G@_ring_jag_scale + 17.0) - 0.5) * @G@_ring_jag * 0.5;
    float3 from = lerp(L, float3(0.0, 0.35, 0.0), @G@_ring_follow);
    color += albedo.rgb * @G@_ring2_color * (lookBand(N, V, flow, from, jag - @G@_ring2_pos, saturate(@G@_ring_width * 1.6)) * @G@_ring2_strength * maskA.r * (0.35 + 0.65 * lit));
"""),
    Block("ベルベットのつや", "GLOSS", (("sheen_strength", ">0"),), """\
    color += @G@_sheen_color * (pow(1.0 - toward + 0.0001, @G@_sheen_power) * @G@_sheen_strength * maskA.r * (0.35 + 0.65 * lit));
"""),
    Block("サテンのつや", "GLOSS", (("satin_strength", ">0"),), """\
    float3 thread = lookTangent(N, P, uv, @G@_satin_turn > 0.5 ? 0.0 : 1.0);
    color += (albedo.rgb * 0.7 + float3(0.15, 0.15, 0.15)) * (lookBand(N, V, thread, L, 0.0, @G@_satin_width) * @G@_satin_strength * maskA.r * (0.25 + 0.75 * lit));
"""),
    Block("MatCap 1（画像）", "GLOSS", (("matcap1_strength", ">0"), ("matcap1_texture", "set")), """\
    float3 cap = (@T_matcap1_texture@ seenN * float2(0.49, -0.49) + float2(0.5, 0.5)).rgb) * @G@_matcap1_color;
    color = lookBlend(color, cap, @G@_matcap1_mode, @G@_matcap1_strength * maskB.r);
"""),
    Block("MatCap 1（画像なし）", "GLOSS", (("matcap1_strength", ">0"), ("matcap1_texture", "unset")), """\
    color = lookBlend(color, lookBall(seenN) * @G@_matcap1_color, @G@_matcap1_mode, @G@_matcap1_strength * maskB.r);
"""),
    Block("MatCap 2（画像）", "GLOSS", (("matcap2_strength", ">0"), ("matcap2_texture", "set")), """\
    float3 cap = (@T_matcap2_texture@ seenN * float2(0.49, -0.49) + float2(0.5, 0.5)).rgb) * @G@_matcap2_color;
    color = lookBlend(color, cap, @G@_matcap2_mode, @G@_matcap2_strength * maskB.g);
"""),
    Block("MatCap 2（画像なし）", "GLOSS", (("matcap2_strength", ">0"), ("matcap2_texture", "unset")), """\
    color = lookBlend(color, lookBall(seenN) * @G@_matcap2_color, @G@_matcap2_mode, @G@_matcap2_strength * maskB.g);
"""),
    Block("薄膜の虹色", "GLOSS", (("film_strength", ">0"),), """\
    float filmAt = @G@_film_scale * (1.0 - toward) * 6.2831853;
    float3 film = float3(0.5, 0.5, 0.5) + 0.5 * cos(float3(filmAt, filmAt + 2.0944, filmAt + 4.18879));
    color += film * (@G@_film_strength * maskB.a * (0.15 + 0.85 * (1.0 - toward)) * (0.4 + 0.6 * lit));
"""),
    Block("クリアコート", "GLOSS", (("coat_strength", ">0"),), """\
    float coatEdge = 0.04 + 0.96 * pow(1.0 - toward + 0.0001, 5.0);
    float coatSpot = lookGgx(N, L, V, @G@_coat_rough) * saturate(dot(N, L) * 2.0) * (0.15 + 0.85 * open) * 0.3;
    color = color * (1.0 - coatEdge * 0.5 * @G@_coat_strength) + (float3(coatSpot, coatSpot, coatSpot) + lookEnv(reflect(-V, N), @G@_coat_rough, @G@_env_sky, @G@_env_ground) * coatEdge) * (@G@_coat_strength * maskA.r);
"""),
    Block("濡れ（つや）", "GLOSS", (("wet_strength", ">0"),), """\
    float wetSpot = lookGgx(N, L, V, 0.28) * saturate(dot(N, L) * 2.0) * 0.25 + pow(1.0 - toward + 0.0001, 4.0) * 0.35;
    float2 dropGrid = float2(uv.x * 34.0 + uv.y * 11.0, uv.y * 34.0 - uv.x * 11.0);
    float2 dropCell = floor(dropGrid);
    float dropSize = 0.06 + 0.16 * lookHash(dropCell + float2(8.8, 3.4));
    float2 dropAt = frac(dropGrid) - float2(0.25 + 0.5 * lookHash(dropCell), 0.25 + 0.5 * lookHash(dropCell + float2(5.1, 9.2)));
    float drop = lookHash(dropCell + float2(2.7, 1.3)) < @G@_wet_drops * 0.45 ? saturate(1.0 - length(dropAt) / dropSize) : 0.0;
    drop = drop * 0.35 + smoothstep(0.35, 0.6, drop) * saturate(1.0 - length(dropAt - float2(-0.03, -0.04)) / (dropSize * 0.5));
    color += float3(1.0, 1.0, 1.0) * ((wetSpot + drop * (0.35 + 0.65 * lit)) * @G@_wet_strength * maskA.r);
"""),
    Block("ラメ", "GLOSS", (("glitter_strength", ">0"),), """\
    float2 gridAt = uv * @G@_glitter_scale;
    float2 grid = floor(gridAt);
    float3 tilt = float3(lookHash(grid), lookHash(grid + float2(3.1, 8.7)), lookHash(grid + float2(7.7, 1.9))) * 2.0 - float3(1.0, 1.0, 1.0);
    float2 spot = frac(gridAt) - float2(0.35 + 0.3 * lookHash(grid + float2(1.7, 6.1)), 0.35 + 0.3 * lookHash(grid + float2(9.2, 2.3)));
    float seed = lookHash(grid + float2(11.3, 4.2)) < @G@_glitter_amount ? 1.0 : 0.0;
    float flash = pow(saturate(dot(normalize(N + tilt * 0.45), normalize(L + V))) + 0.0001, 60.0) + 0.08 * pow(saturate(dot(normalize(tilt + V * 0.4), V)) + 0.0001, 24.0);
    float fade = saturate(1.5 - max(fwidth(gridAt.x), fwidth(gridAt.y)));
    color += @G@_glitter_color * (flash * seed * saturate(1.0 - dot(spot, spot) * 9.0) * fade * @G@_glitter_strength * maskB.a);
"""),
    Block("宝石・爪", "GLOSS", (("gem_strength", ">0"),), """\
    float3 ray = reflect(-V, N) * @G@_gem_facets;
    float3 facet = floor(ray + float3(0.5, 0.5, 0.5));
    float bright = lookHash(facet.xy + float2(facet.z * 3.7, facet.z * 1.9));
    float inner = pow(bright, 5.0) * 1.4 + pow(1.0 - toward + 0.0001, 3.0) * 0.6;
    float gemSpot = lookGgx(N, L, V, 0.12) * saturate(dot(N, L) * 2.0) * 0.12;
    color += (@G@_gem_color * (albedo.rgb * 0.7 + float3(0.3, 0.3, 0.3)) * inner + float3(gemSpot, gemSpot, gemSpot)) * (@G@_gem_strength * maskB.a * (0.45 + 0.55 * lit));
"""),
    Block("虹彩の集光", "GLOSS", (("eye_caustic", ">0"),), """\
    float2 eyeAt = lookEye(uv, @G@_eye_u, @G@_eye_v, @G@_eye_radius, @G@_eye_mirror, @G@_eye2_u, @G@_eye2_v);
    float2 glance = float2(dot(L, lookTangent(N, P, uv, 0.0)), dot(L, lookTangent(N, P, uv, 1.0)));
    float away = length(eyeAt);
    float against = saturate(-dot(eyeAt, glance) / (away * length(glance) + 0.001));
    color += albedo.rgb * @G@_eye_caustic_color * (against * against * smoothstep(0.15, 0.6, away) * (1.0 - smoothstep(0.8, 1.05, away)) * @G@_eye_caustic * 1.5);
"""),
    Block("まぶたの影", "GLOSS", (("eye_lid", ">0"),), """\
    float2 eyeAt = lookEye(uv, @G@_eye_u, @G@_eye_v, @G@_eye_radius, @G@_eye_mirror, @G@_eye2_u, @G@_eye2_v);
    color *= lerp(float3(1.0, 1.0, 1.0), @G@_eye_lid_color, smoothstep(0.05, 0.75, -eyeAt.y + 0.1 * eyeAt.x * eyeAt.x) * @G@_eye_lid);
"""),
)

MARKERS = ("UV", "NORMAL", "ALBEDO", "FACING", "SOFT", "LITMASK", "CAST", "DARK", "LIT", "GLOSS")
SDF_BONE = "頭"  # 顔の向きを読むボーン（空のとき）
FX_ONLY = ("CAST",)  # ビューアへは写さない場所（影の画像の読み方が違うので、手で書いてある）


def enabled(block, group):
    """この計算式を、この値の組で使うか。"""
    for key, test in block.conditions:
        if test == ">0" and not group[key] > 0.0:
            return False
        if test == "set" and not group[key]:
            return False
        if test == "unset" and group[key]:
            return False
        if test == "hue" and group["shadow_hue"] == 0.0 and group["shadow_sat"] == 1.0:
            return False
    return True
