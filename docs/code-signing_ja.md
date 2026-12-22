---
layout: default
title: コード署名（日本語）
description: The installer is unsigned - what you will see, and how to handle it
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/code-signing.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/code-signing_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/code-signing.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# インストーラーはまだコード署名されていません

MSI と、それがインストールする実行ファイルには、現時点で **Authenticode 署名がありません**。
オープンソースプロジェクト向けのコード署名プログラムを通じた証明書の取得を予定しており、
それが整えば以下に述べる警告は表示されなくなります。それまでの間、何が表示され、どう安全に
対処すればよいかをこのページで説明します。

Authenticode 署名は 2 つのことを保証します。ファイルが名前の分かる発行元から来たこと、
そしてその後バイト列が改変されていないことです。このプロジェクトは 2 つ目に対して、
すべてのリリース成果物の **SHA-256 を公開する**ことで答えています。1 つ目は、証明書が
整ったときに満たされます。

---

## 1. 実際に表示されるもの

| 場面 | 表示されるもの | 対処 |
|---|---|---|
| ブラウザーでのダウンロード | Edge や Chrome が「一般的にダウンロードされていない」と警告することがあります | ファイルを保持し、SHA-256 を検証してください（§2）|
| MSI をダブルクリック | Microsoft Defender SmartScreen の *「Windows によって PC が保護されました」* | ハッシュが一致していることを確認したうえで、**詳細情報 → 実行** |
| UAC の昇格プロンプト | 発行元が **不明** と表示され、青の検証済みバナーではなく黄色のバナーになります | 想定どおりです。いま検証したファイルに対して昇格していることを確認してください |
| 管理者コンソールからの `msiexec /qn` | 何も起きません。SmartScreen は対話的な起動だけを捕捉します | 対処不要 |
| GPO によるソフトウェア配布 | 何も起きません。インストールは対話セッションなしに SYSTEM として実行されます | 対処不要。MSI は社内共有に置いてください（§3）|
| WDAC または AppLocker が強制されている環境 | **ブロックされます。** 署名の無いファイルに一致する発行元規則は作れません | ハッシュ規則を追加する（§4）か、自分で署名する（§6）|
| Microsoft Defender | PyInstaller の出力はヒューリスティックによる誤検知の履歴があります | 隔離された場合は検体を提出し、除外を追加してください（§6）|

これらはいずれもインストーラーの不具合ではありません。誰が作ったファイルなのか Windows には
判別できない、という事実を Windows が正しく報告しているだけです。

---

## 2. ダウンロードの検証 — ここが重要な手順です

このハッシュは、署名があればインストール時に得られたはずの完全性チェックにあたります。
すべてのリリースには、MSI と並んで `<msi-name>.sha256` が添付されています。

```powershell
# CLI - run in the folder containing both files
Get-FileHash .\jt-snmpd-1.1.4-x64.msi -Algorithm SHA256
Get-Content  .\jt-snmpd-1.1.4-x64.msi.sha256
```

2 つの値は、大文字小文字の違いを除いて一致しなければなりません。**一致しない場合は中止して
ください。** インストールせず、リリースページから再ダウンロードしてください。

`.sha256` ファイルは、ミラーや誰かから転送されたコピーではなく、GitHub のリリースそのものから
取得してください。守るべきファイルと一緒に運ばれてきたハッシュは、何も証明しません。

---

## 3. Mark of the Web を解除する

ブラウザー経由でダウンロードしたファイルは、代替データストリームにゾーンの印を持っており、
SmartScreen を発動させるのはこの印です。ハッシュを検証したうえで、これを取り除きます。

```powershell
# CLI
Unblock-File .\jt-snmpd-1.1.4-x64.msi
```

GUI での操作は、右クリック → **プロパティ** → 全般タブ下部の **許可する** にチェックです。

MSI を社内のファイル共有にコピーしてそこからインストールすれば、この印はそもそも付きません。
GPO による配布でこの問題が起きないのはそのためです。

---

## 4. インストーラーを手動で信頼する

署名の無いファイルには信頼すべき証明書がありません。したがって「手動で信頼する」とは実質的に、
1 台の端末で通すか、ドメイン全体で一度に片を付けるか、のどちらかを意味します。

### 1 台の端末で

| 妨げているもの | 通す方法 |
|---|---|
| SmartScreen の「Windows によって PC が保護されました」 | **詳細情報** をクリックし、**実行** |
| ファイルの Mark of the Web | 右クリック → **プロパティ** → **許可する** にチェック、または `Unblock-File` を実行 |
| Defender によるファイルの隔離 | **Windows セキュリティ** → **ウイルスと脅威の防止** → **保護の履歴** から該当の項目を開き、**デバイスで許可** を選択 |

いずれも SHA-256 を確認してから（§2）行ってください。順序に意味があります。まず正しいファイルだと
確かめ、それから通すかどうかを決めます。逆の順序は、何があるか分からないまま扉を開けることです。

### ドメイン全体で

数百台のそれぞれで「実行」をクリックするのは手順とは呼べません。実際に機能する方法は 2 つです。

**その 1: 社内のファイル共有から配布する。** Mark of the Web が付くのはブラウザー経由で
ダウンロードしたファイルだけです。MSI をドメインのファイル共有に置き、GPO のソフトウェア配布で
インストールすれば、SmartScreen も解除の手順もそもそも登場しません。インストールが対話セッション
なしに SYSTEM として実行されるからです。このページに書かれているどの方法よりも手間がかかりません。

**その 2: 自組織の証明書で署名し、信頼された発行元として配布する。** 社内 PKI を運用している
のであれば、MSI に署名し（§6）、グループポリシーでその証明書をクライアントの**信頼された発行元**
ストアに配置します。

```
Computer Configuration → Windows Settings → Security Settings → Public Key Policies
  → Trusted Publishers               <- import your code-signing certificate
  → Trusted Root Certification Authorities   <- also import, if an internal CA issued it
```

これが行き渡れば、UAC のプロンプトは発行元不明ではなく自組織の名前を表示し、SmartScreen は
介入せず、既存の WDAC と AppLocker の発行元規則がそのまま適用されます。この 1 つの方法で、
このページの他のすべてが片付きます。

> これを「解決」するために、jt-snmpd を SmartScreen や Defender のグローバルな除外リストに
> 追加しないでください。除外はファイルではなくパスに対して適用され、いつまでも残り、そして
> 後からそのディレクトリに置かれたものまで一緒に検査対象外になります。

---

## 5. WDAC と AppLocker: ハッシュ規則を追加する

Windows Defender Application Control または AppLocker を強制している環境では、署名の無い
ファイルを発行元で許可することはできません。発行元が存在しないからです。**ファイルハッシュ規則**が
サポートされている代替手段であり、これは実のところ非常に厳格です。承認したバイト列だけを許可し、
それ以外は一切許可しません。

対象にすべきファイルは 2 つです。MSI 本体と、それがインストールするサービスの実行ファイルです。

```powershell
# CLI - the paths a rule has to cover
.\jt-snmpd-1.1.4-x64.msi
C:\Program Files\jt-snmpd\jt-snmpd.exe
```

WDAC の場合は、インストール先フォルダーからポリシーの断片を生成し、既存のポリシーにマージします。

```powershell
# CLI
New-CIPolicy -Level Hash -FilePath .\jt-snmpd.xml `
  -ScanPath 'C:\Program Files\jt-snmpd' -UserPEs
Merge-CIPolicy -PolicyPaths .\existing.xml,.\jt-snmpd.xml -OutputFilePath .\merged.xml
```

この規則はハッシュに紐づいているため、**アップグレードのたびに再生成が必要です**。これは後回しに
してよい作業ではなく、アップグレード手順の一部として扱ってください。前のバージョンを指したままの
マージ済みポリシーは、新しいサービスの起動をブロックします。

---

## 6. 自分で署名する

コード署名テンプレートを持つ社内 PKI を運用しているのであれば（官公庁や病院ではよくあることです）、
自組織の証明書で MSI に署名するほうが、公開署名よりも有用です。パッケージ内のサービス実行ファイルも
署名されるようにソースからビルドする手順を含めた全体は、
[自分でビルドして署名する](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign_ja.html)
にまとめてあります。この方法なら、すでに運用している WDAC と AppLocker の発行元規則にファイルが
一致するようになりますし、UAC のプロンプトに自組織の名前が出ます。現場の担当者にとっては、
第三者の名前よりも意味のある表示です。

```powershell
# CLI
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 `
  /f your-code-signing.pfx /p <password> `
  .\jt-snmpd-1.1.4-x64.msi

signtool verify /pa /v .\jt-snmpd-1.1.4-x64.msi
```

署名する**前に**、公開されている値と SHA-256 を照合してください。署名はファイルを書き換えるため、
その後は公開されているハッシュは当てはまらなくなります。署名後の成果物のハッシュは、自組織の
記録として別途控えておいてください。

---

## 7. Defender がファイルを隔離した場合

PyInstaller が生成した実行ファイルは、定義ファイルの一致ではなくヒューリスティックによって
ときどき検知されます。その場合は次のようにします。

1. まず SHA-256 を検証し、擁護しようとしているのが意図したファイルであることを確かめます。
2. [Microsoft Security Intelligence](https://www.microsoft.com/en-us/wdsi/filesubmission)
   に誤検知の疑いとして提出します。提出は通常数日で処理され、修正はすべての Defender に
   行き渡ります。
3. 暫定措置として `C:\Program Files\jt-snmpd\` にパスの除外を追加します。提出が処理されたら
   除外は削除してください。ディレクトリに対する恒久的な除外は、それ自体が弱点だからです。

回避策としてリアルタイム保護を無効にしないでください。

---

## 8. これを受け入れられるかどうかの判断

受け入れられないという結論もあり得ますし、それは正当な判断です。検討の材料をいくつか挙げます。

- **ソースは公開されており、そこからビルドを再現できます。** リリースはタグ付けされたコミットから
  GitHub Actions がビルドしており、各成果物を生成したワークフローは Actions のログで確認できます。
  ただしビルドはバイト単位で再現可能ではありません。PyInstaller は生成する実行ファイルにビルド時刻を
  埋め込むため、手元でビルドしたものは公開されているハッシュと一致しません。
- **ハッシュの連鎖は完結しています。** リリースページからインストール済みのファイルまで、
  ハッシュをリリースページから取得する限りは追跡できます。
- **欠けているのは発行元の身元であり**、ハッシュをいくら重ねてもそれは得られません。名前の分かる、
  証明書に裏付けられた発行元が統制上必要であれば、それを満たす方法は §6 です。
- **ソースからのビルドはサポートされています。** バイナリを一切信頼したくないのであれば、
  `packaging/build-exe.ps1` と `packaging/build-msi.ps1` が同じソースから手元の端末で
  インストーラーを生成します。
  [自分でビルドして署名する](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign_ja.html)
  を参照してください。

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [自分でビルドして署名する](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [セキュリティ検査のツールチェーン](https://jasoncheng7115.github.io/jt-snmpd/security-scanning_ja.html)
