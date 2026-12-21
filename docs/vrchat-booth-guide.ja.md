# VRChat & BOOTH アバター移行クックブック（日本語版）

[English (vrchat-booth-guide.md)](vrchat-booth-guide.md) | **日本語**

**VRChat** や **BOOTH** のアバター（**lilToon 1.x/2.x**、**Poiyomi 9.3/10.x**、**UTS2/UTS3**、**Silent's Cel Shading (SCSS)**、**Mochie Uber/Standard**、**Unity Standard / URP Lit**）を、**CrossShade-UE5** と **Blender 4.x / 5.2.3 LTS** を使って **Unreal Engine 5 (5.0–5.9)** へ綺麗に移植するための実践ガイドです。

> **権利・クリーンルームに関する注意:** CrossShade-UE5 には第三者の 3D モデル、テクスチャ、商用シェーダーのソースコードは一切含まれていません（ショーケース画像はレンダリング結果のみ）。ご自身で購入・取得された BOOTH / VRChat アバターを UE5 へ移行する際は、必ず元のクリエイターの利用規約（個人利用限定・再配布禁止など）を遵守してください。

![CrossShade-UE5 Live UE 5.4 Character Showcase](images/ue5-character-demo.png)

*CC0 1.0 パブリックドメインの検証用モデル 3 体（`Sendagaya Shino`・`Cool Tiger`・`Psichonaut`）を CrossShade-UE5 のみで実機レンダリングした Unreal Engine 5.4.4 (`PCD3D_SM5`) キャプチャです。*

---

## 1. 無料で試せるオープンソース検証用アバター（外部リンクのみ）

有償アバターを触る前にパイプライン全体を試したい場合は、以下の公開 CC0 モデルを配布元から直接ダウンロードして検証できます（本リポジトリには同梱していません）：

| タイプ | 検証できる機能 | 外部リンク | ライセンスと注意点 |
|---|---|---|---|
| **BOOTH アニメ調** | `lilToon` 1.x/2.x + まつ毛カットアウト + ベース色乗算アウトライン | pixiv 旧 **VRoid β サンプルモデル**: [千駄ヶ谷 篠 (Sendagaya Shino)](https://hub.vroid.com/characters/6912965120285194650/models/4553255150821595180)（[VRM ミラー](https://github.com/madjin/vrm-samples/blob/master/vroid/beta/Sendagaya_Shino.vrm)） / [桜田 フミリヤ（標準制服 Ver.）](https://hub.vroid.com/characters/6912965120285194650/models/2261505926203110716) | 旧 VRoid β モデルのみ **CC0 1.0**。**注意:** 新しい VRoid Studio `AvatarSample_A–Z` は VRoid Hub 利用規約対象であり CC0 ではありません。またユニティちゃん（UCL）を OSS テスト素材に同梱しないでください。 |
| **VRChat ケモノ系** | `Poiyomi` 9.3/10.x + 溶接ブラックアウトライン | **Cool Tiger**（`100Avatars R3` #283, Polygonal Mind / [Open Source Avatars](https://www.opensourceavatars.com) · [`ToxSam/open-source-avatars`](https://github.com/ToxSam/open-source-avatars)） | **CC0 1.0**（2K Albedo・Normal・MaskMap PNG 付きで `pack_mro.py` の検証にも最適）。 |
| **サイバー／メカ／PBR** | `Mochie` / Standard PBR + バイザー MatCap | **Psichonaut**（`100Avatars R3` #210 — メタリックスーツ＋半透明ガラスヘルメット）ほか [Open Source Avatars](https://www.opensourceavatars.com) | **CC0 1.0** VRM ライブラリ（4,200 体以上）。非 VRM の PBR リファレンスには [Blender Studio Characters](https://studio.blender.org/characters/) (CC-BY) も有用です。 |

---

## 2. すぐ使える 3 タイプのテンプレート（[`ue5/examples/vrchat_booth/`](../ue5/examples/vrchat_booth/)）

よく使われる 3 構成の JSON テンプレートを同梱しています。一番近いテンプレートをコピーし、`"material_dir"`・`"texture_dir"`・テクスチャ名を合わせて `python ue5/build_materials.py --config <preset.json> --dry-run` で検証してください：

### A. BOOTH アニメ調（`lilToon` 1.x / 2.x）
- **UE5 プリセット:** [`preset_booth_anime_liltoon.json`](../ue5/examples/vrchat_booth/preset_booth_anime_liltoon.json)
  - 顔・体（温かみのある影色＋境界リフト）、髪（2段階影＋方向性リム＋ハイライト MatCap）、まつ毛（`M_CrossShade_Masked`, `AlphaCutoff=0.45`）、スカート／リボン（`M_CrossShade_Masked`, `AlphaCutoff=0.0` で両面不透明表示）、金属パーツ（`UseMRO=1.0`, `MetallicPBRBoost=0.40`）、眼鏡（`M_CrossShade_Visor`）、ベース色乗算アウトライン（`OutlineTintMix=0.75`, `OutlineTintDarken=0.35`）。
- **Blender アウトライン設定:** [`outline_config_booth_anime.json`](../ue5/examples/vrchat_booth/outline_config_booth_anime.json)
  - BOOTH メートル単位 FBX 対応（`"width_unit": "m"`, `"weld_tolerance": 0.0001`）。まつ毛・瞳・眼鏡・ハイライトを除外し、英語・ローマ字・日本語の顔ボーンプレフィックス（`Eyelid`, `Lip`, `Mabuta`, `Mayu`, `Kuchi`, `Shita`, `まぶた`, `眉`, `目`, `口`, `歯`, `舌`, `唇`）を自動マスクします。

### B. VRChat ケモノ系（`Poiyomi` 9.3 / 10.x）
- **UE5 プリセット:** [`preset_vrchat_furry_poiyomi.json`](../ue5/examples/vrchat_booth/preset_vrchat_furry_poiyomi.json)（マルチレイヤー毛並み、Wrapped ふわふわ襟毛、金属パーツ、バイザー、ブラックコミックインク）。
- **Blender アウトライン設定:** [`outline_config_vrchat_furry.json`](../ue5/examples/vrchat_booth/outline_config_vrchat_furry.json)（UE5 cm 単位リグ向け、`0.15–0.21 cm`）。

### C. サイバー／アーマー／メカ（`Mochie` + `Standard PBR`）
- **UE5 プリセット:** [`preset_vrchat_cyber_pbr.json`](../ue5/examples/vrchat_booth/preset_vrchat_cyber_pbr.json)（`ShadingMode=6` ネイティブ Deferred PBR 装甲、クローム、ネオン発光、シアン半透明バイザー MatCap）。

---

## 3. コピペで使える `tools/pack_mro.py` チャンネル変換レシピ

CrossShade-UE5 は Metallic / Roughness / AO を 1 枚のリニア 8-bit RGB **`MRO`** テクスチャ（`R=Metallic`, `G=Roughness`, `B=AO`）にまとめ、`UseMRO = 1.0` で読み込みます。

### lilToon / Unity Standard の `_MetallicGlossMap`（`R=Metal`, `A=Smoothness`）＋ `_OcclusionMap`（`G=AO`）

```bash
python tools/pack_mro.py \
  --metallic MetallicGloss.png --metallic-channel r \
  --smoothness MetallicGloss.png --smoothness-channel a \
  --ao Occlusion.png --ao-channel g \
  --output T_Char_MRO.png
```

*（`--smoothness` は自動的に `1.0 - Smoothness` へ反転して UE5 の Roughness に変換します。）*

### Mochie Standard の `_PackedMap`（`R=AO`, `G=Roughness`, `B=Metallic` → `R ↔ B` 入れ替え）

```bash
python tools/pack_mro.py \
  --metallic PackedMap.png --metallic-channel b \
  --roughness PackedMap.png --roughness-channel g \
  --ao PackedMap.png --ao-channel r \
  --output T_Cyber_MRO.png
```

### Poiyomi の `_ShadowBorderMask`（AO のみ使用する場合）

```bash
python tools/pack_mro.py \
  --metallic-default 0.0 \
  --roughness-default 0.6 \
  --ao ShadowBorderMask.png --ao-channel r \
  --output T_Body_MRO.png
```

### Unity OpenGL (`+Y`) 法線マップ → UE5 DirectX (`-Y`) 変換

以下の **どちらか一方のみ** を行ってください（両方行うと緑チャンネルが二重反転します）：

- **事前に PNG を変換する:**
  ```bash
  python tools/pack_mro.py --flip-normal-y Normal_GL.png --normal-output T_Char_N.png
  ```
- **UE5 インポート時に非破壊で反転する:** 元の PNG は触らず、プリセット JSON の `"textures_to_import"` 項目に `"flip_green_channel": true` を追加します。

---

## 4. `.mat` ファイルの入手と日本語マテリアル名の扱い

- **VCC (VRChat Creator Companion) プロジェクトから直接抽出:** `--unity-project` を渡すと `.meta` のテクスチャ GUID を解決しつつ `textures_to_import` と法線マップの自動反転（`"flip_green_channel": true`）も自動で生成します。さらに `--pack-textures-dir` で MRO／Mochie `_PackedMap`／Albedo アルファ Smoothness の自動パック、`--per-slot-outlines` で部位別アウトライン MI 生成まで一括で行えます：
  ```bash
  python tools/extract_unity_mat_preset.py \
    "path/to/VCCProject/Assets/MyAvatar/Materials/*.mat" \
    --shader auto \
    --unity-project "path/to/VCCProject" \
    --pack-textures-dir packed_mro \
    --per-slot-outlines \
    --material-dir /Game/Characters/MyAvatar/Materials \
    --texture-dir /Game/Characters/MyAvatar/Textures \
    --prefix MI_MyAvatar_ \
    --outline-units m \
    --output my_avatar_preset.json \
    --outline-output my_avatar_outline.json
  ```
- **日本語の `.mat` 名・テクスチャ名（例：`顔.mat`, `髪.mat`, `服.mat`）:** UE5 のアセットパスには ASCII 識別子が必要なため、`extract_unity_mat_preset.py` が自動的に一意のハッシュ付き ASCII 名（例：`MI_MyAvatar_Material_e9a194`）へ安全変換し、`conversion_warnings` に対応表を出力します（別々の日本語マテリアルが上書き衝突することはありません）。
- **Unity を起動せずに `.unitypackage` を展開する:** `.unitypackage` の実体は gzip 圧縮 tar アーカイブ（`tar -xzf Avatar.unitypackage -C extracted/`）です。各 GUID フォルダ内の `pathname`（`Assets/...` パス）に従って `asset` と `asset.meta` を復元すれば、`--unity-project` でそのまま読み込めます。
- **ロック済み（Locked / Optimized）の Poiyomi・lilToon `.mat`:** ロック済みマテリアルでもシリアライズ済みの主要プロパティ（`_MainTex`, `_ShadowColor`, `_OutlineWidth`, `_Cutoff` 等）は保持されるため、`--shader auto`（または `--shader liltoon` / `--shader poiyomi` 明示指定）で変換可能です。

---

## 5. Blender シーンスケール早見表（`m` vs `cm`）

アウトライン幅は JSON 内で **cm 単位**（例：`0.12` ＝ `1.2 mm`）として記述され、`width_unit` に応じてスケーリングされます。Blender 上のアバター身長に合わせて必ず以下を揃えてください：

| Blender リグのスケール | Blender 上の身長目安 | `extract_unity_mat_preset.py` | `outline_config.json` | Blender CLI 引数 |
|---|---|---|---|---|
| **BOOTH / VRChat 標準（メートル単位）** | `1.5 – 1.8` 単位 (`m`) | `--outline-units m` | `"width_unit": "m"`, `"weld_tolerance": 0.0001` | `--width-unit m --fbx-scale 1.0` |
| **UE5 センチメートル単位リグ** | `150 – 180` 単位 (`cm`) | `--outline-units cm` | `"width_unit": "cm"`, `"weld_tolerance": 0.01` | `--width-unit cm --fbx-scale 0.01` |

*（アウトラインが 100 倍に膨らんだり見えなくなったりする場合は、まずこの表を確認してください。）*

---

## 6. VRChat ビゼーム（`vrc.v_*`）と ARKit シェイプキーの保持

[`blender/build_inverted_hull_outline.py`](../blender/build_inverted_hull_outline.py) は、デフォルト（`"preserve_shape_keys": true`）で **すべての Blender シェイプキー（リップシンク `vrc.v_aa` 等・瞬き・ARKit 52 表情）をネイティブに保持・転送** します（Blender 5.2.3 LTS + FBX 7400 ラウンドトリップ検証済み）：

- **ベースメッシュの完全保持:** 元の全シェイプキー（頂点座標・並び順・`relative_key` 参照・`value`・スライダー範囲・`mute`・`vertex_group` マスク・`use_relative`）をベースメッシュ頂点上にそのまま復元します。
- **アウトライン側へのモーフ差分自動転送:** 押し出されたアウトライン頂点には `orig_key[src_vi] + 押し出しオフセット` が割り当てられるため、相対モーフ差分（`key - ref_key`）がベース面と完全一致し、表情・リップシンク再生時も UV シームでアウトラインが割れません。

**UE5 へ綺麗に取り込むためのチェックリスト:**
1. `outline_config.json` はデフォルトの `"preserve_shape_keys": true` のまま、`Body` / `Face` メッシュに直接 `build_inverted_hull_outline.py` を実行します。
2. まぶた・口・歯・舌などの繊細な箇所は `mask_bone_prefixes`（[`outline_config_booth_anime.json`](../ue5/examples/vrchat_booth/outline_config_booth_anime.json) には日本語ボーン名も収録済み）と `exclude_slots`（目・まつ毛・口内）で除外すると、大きく表情を動かしても黒ゴミが出ません。
3. UE5 の **FBX Import Options** で **Import Morph Targets** にチェックを入れてインポートします（CrossShade は `use_mesh_modifiers=False` で書き出すため FBX 内にシェイプキーがそのまま残ります）。
4. 意図的にシェイプキーを削除したい場合のみ `"preserve_shape_keys": false` を指定してください。

---

## 7. BOOTH 風の馴染む色付きインク vs コミック調の黒インク

`M_CrossShade_Outline` は静的スイッチを増やさずに、アニメ調の色付きアウトラインと力強い黒インクをパラメータだけで切り替えられます：

| スタイル | 参考テンプレート | `OutlineTintMix` | `OutlineTintDarken` | `OutlineColor` | スロット幅目安 (`cm`) |
|---|---|---|---|---|---|
| **BOOTH アニメ調（ベース色乗算）** | [`preset_booth_anime_liltoon.json`](../ue5/examples/vrchat_booth/preset_booth_anime_liltoon.json) | `0.75`（`Bc` 接続） | `0.35` | 暗めプラム `[0.06, 0.04, 0.08, 1.0]` | `0.08 – 0.12` |
| **コミック／ケモノ調（黒インク）** | [`preset_vrchat_furry_poiyomi.json`](../ue5/examples/vrchat_booth/preset_vrchat_furry_poiyomi.json) | `0.0` | `0.35` *(未使用)* | 純黒 `[0.0, 0.0, 0.0, 1.0]` | `0.15 – 0.21` |
| **サイバー／ネオン発光ライン** | 任意の `MI_*_Outline` | `0.0` または `0.5` | `0.5` | アクセント色 + `OutlineEmission = 1.5..3.0` | `0.10 – 0.18` |

---

## 次のステップ

- Unreal Engine 5 (5.0–5.9、従来モード／Substrate 両対応) への適用手順（GUI / CLI）：[`README.ja.md`](../README.ja.md)
- `PCD3D_SM5` インラインクック＆検証手順（英語）：[`docs/sm5-inline-cooking.md`](sm5-inline-cooking.md)
- よくあるエラーと解決策（英語）：[`docs/troubleshooting.md`](troubleshooting.md)
