---
layout: default
title: 自分でビルドして署名する（日本語）
description: Build the MSI from source on your own machine and sign it with your own certificate
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# 自分でビルドして署名する

公開されている MSI は署名されておらず、WDAC や AppLocker を強制している環境では、これは
不便というより壁になります。発行元の無いファイルに一致する発行元規則は存在し得ないからです。
[コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html)
ではハッシュ規則による方法を説明しています。これは機能しますが、アップグレードのたびにやり直す
必要があります。

このページでは、もう 1 つの方法を説明します。すでに社内 PKI を運用しているのであれば、こちらの
ほうが優れています。公開されているソースからインストーラーを自分でビルドし、自組織のコード署名
証明書で署名し、自組織が発行したファイルとして配布する方法です。ここから 2 つのことが得られます。
既存の発行元規則がバージョンごとの作業なしにそのまま適用されること、そして他人がコンパイルした
バイナリを信頼する必要がなくなることです。信頼する対象は、自分で読めるソースと、自分で実行した
ビルドになります。

---

## 1. ビルド用の端末に必要なもの

**インストーラー**は自己完結しており、ネットワークに接続せずにインストールできます。
**ビルド**はそうではありません。Python パッケージと WiX ツールセットをダウンロードします。
ビルドは PyPI と NuGet に到達できる端末、または社内ミラーを参照するよう設定した端末で行い、
完成した MSI を配布先に移してください。

| 要件 | バージョン | 備考 |
|---|---|---|
| Windows x64 | 10 / 11 / Server 2019+ | 公開版の MSI をビルドしている環境（`windows-latest`）と同じです |
| Python | **3.12** | リリースに使用しているバージョンです。他の 3.x でもビルドはできますが、その場合に組み込まれる PyInstaller のランタイムは、テスト済みの組み合わせとは別のものになります |
| Python パッケージ | `pysnmp==7.1.29`、`pywin32`、`pyinstaller` | pysnmp のバージョンは `pyproject.toml` で固定されており、偶然ではありません。このプロジェクトが事前計算する BER エンコーディングは、pyasn1 の実際の出力と突き合わせてあります |
| .NET SDK | 8 以降 | WiX v5 は dotnet のグローバルツールとして動作します |
| WiX | **5.x**、Util と UI の拡張機能は **5.0.2** | 固定しないと `wix extension add` は 7.x を解決し、`WIX6101` で失敗します |
| `signtool.exe` | Windows SDK | Windows SDK の署名用コンポーネントに含まれています。Visual Studio のビルドツールにも入っています |
| Git | 任意 | 省略可能です。`BUILDINFO.txt` にコミットを記録するためだけに使います |

```powershell
# CLI - one-time setup on the build machine
python -m pip install --upgrade pip
python -m pip install pysnmp==7.1.29 pywin32 pyinstaller pytest

dotnet tool install --global wix --version 5.*
$env:PATH = "$env:USERPROFILE\.dotnet\tools;$env:PATH"
wix extension add -g WixToolset.Util.wixext/5.0.2
wix extension add -g WixToolset.UI.wixext/5.0.2
wix extension list -g
```

---

## 2. タグを指定してソースを取得する

ブランチの先端ではなく、タグからビルドしてください。リリースはタグからビルドされており、
ファイル名のバージョン番号が指しているのもタグです。

```powershell
# CLI
git clone https://github.com/jasoncheng7115/jt-snmpd.git
cd jt-snmpd
git checkout v1.1.4
```

`deploy/version.py` は編集しないでください。バージョンはこのファイルから、実行ファイル、
MSI の `ProductVersion`、ファイル名、そして `jtAgentVersion` OID によって読み取られます。
この OID の目的は「数百台をアップグレードしたが、どの端末が反映されなかったか」に答えることです。
報告されるバージョンが元のファイルと一致しないビルドでは、この問いに答えられなくなります。

### まずテストを実行する

所要時間は約 20 秒で、リリースゲートが実行するものと同じテスト一式です。環境に何か問題があれば、
顧客の端末上ではなく、ここで表に出ます。

```powershell
# CLI
python -m pytest tests\ -q
```

---

## 3. 実行ファイルをビルドする

```powershell
# CLI - from the repository root
$py = (Get-Command python).Source
.\packaging\build-exe.ps1 -Python $py -Source deploy\jt_agent.py
```

これにより `build\jt-snmpd\jt-snmpd.exe` と、PyInstaller の one-folder ランタイムである
`_internal\` が生成されます。スクリプトは PyInstaller が終了コード 0 で終わったことを
そのまま信用するわけではありません。実行ファイルが**ソースより新しい**ことを確認し、
`jt-snmpd.exe --selftest` を実行して、それが成功することを要求します。この 2 つのゲートが
あるのは、このプロジェクトでこれまでに 3 回、前のバージョンのコードを新しいバージョン番号で
出荷する、成功表示のビルドが生まれたからです。

---

## 4. 実行ファイルに署名する — パッケージ化の後ではなく前に

**順序が重要です。** MSI は、ビルドした時点で `build\jt-snmpd\` にあるものをそのまま
パッケージ化します。パッケージ化の後に署名すると、署名済みの MSI の中に署名の無いサービス
実行ファイルが入ることになります。そしてそれこそが、サービスの起動時に WDAC が検査するファイルです。

```powershell
# CLI - certificate from the machine store, selected by subject name
signtool sign /n "Your Organisation" /fd SHA256 `
  /tr http://timestamp.digicert.com /td SHA256 `
  .\build\jt-snmpd\jt-snmpd.exe
```

PFX ファイルを使う場合は、`/n "Your Organisation"` を
`/f your-code-signing.pfx /p <password>` に置き換えます。ディスク上の PFX と、PowerShell の
履歴に残るコマンドライン上のパスワードよりも、コンピューターの証明書ストア、あるいは HSM や
スマートカードに格納した証明書を優先してください。

### WDAC が DLL の規則を強制している場合

WDAC の既定の構成では、実行ファイルだけでなく DLL も検査されます。そして `_internal\` には、
CPython のランタイムと、pysnmp および pywin32 の拡張モジュールが `.dll` と `.pyd` の
ファイルとして入っています。発行元によってすでに署名された状態で届くもの（CPython のランタイムは
Python Software Foundation が署名しています）もあれば、そうでないもの（特に pywin32 の拡張
モジュール）もあります。どれがどちらかに結果が左右されないよう、ツリー全体に署名してください。

```powershell
# CLI
Get-ChildItem .\build\jt-snmpd -Recurse -Include *.exe,*.dll,*.pyd |
  ForEach-Object { signtool sign /n "Your Organisation" /fd SHA256 `
      /tr http://timestamp.digicert.com /td SHA256 $_.FullName }
```

すでに有効な署名を持つファイルに再署名すると、その署名は置き換えられますが、ここでは害は
ありません。

### 署名すべきスクリプトはありません

上記のツリーへの署名で、インストーラーが実行するものはすべてカバーされます。インストーラーの
設定処理、つまりサービスを登録し、設定を書き出し、ファイアウォールの規則を追加する部分は
`jt-snmpd.exe configure` であり、いま署名したばかりの実行ファイルそのものです。MSI は
PowerShell を一切起動せず、スクリプトも一切インストールしません。

1.1.3 までは、この処理は PowerShell スクリプト `msi-configure.ps1` で、
`-ExecutionPolicy Bypass` 付きで起動されていました。グループポリシーで `AllSigned` を強制している
ドメインでは別途署名する必要があり、また振る舞いで判定するウイルス対策ソフトがこれをブロックする
ことがありました。インストーラーから Bypass 付きで起動され、Windows のサービスを停止し、
ディレクトリのアクセス許可を変更し、ファイアウォールを開く。これは悪意のあるインストーラーが行う
ことでもあるからです。1.1.3 以前をいまもビルドしている場合は、MSI をビルドする前に
`Set-AuthenticodeSignature` でこのスクリプトに署名してください。

### タイムスタンプについて

`/tr` は署名に信頼できる時刻の副署名を付けます。証明書の有効期限が切れた後も署名を有効に保つのは
この副署名です。これが無いと、署名したすべてのファイルは証明書が失効したその日に検証できなく
なります。その時点で、保守契約の何年目かに入っている端末の上で、です。ビルド用の端末から公開の
タイムスタンプサービスに到達できない場合は、副署名を省くのではなく、自組織の RFC 3161 サーバーを
使用してください。

---

## 5. MSI をビルドする

```powershell
# CLI
$env:PATH = "$env:USERPROFILE\.dotnet\tools;$env:PATH"
.\packaging\build-msi.ps1
```

バージョンは `deploy\version.py` から取得されるため、渡す引数はありません。結果として
`dist\jt-snmpd-1.1.4-x64.msi` とその `.sha256`、そして `dist\releases\1.1.4\` の下に
`BUILDINFO.txt` と並んでバージョンごとのコピーが生成されます。

```
product   jt-snmpd
version   1.1.4
built     <date and time of this build>
builder   <machine> / <account>
commit    <short commit of the tag you built>
sha256    <the MSI's hash>
files     <file count>
size      <size>

-- source fingerprints (first 16 hex of SHA-256) --
configure <first 16 hex of the SHA-256 of deploy\installcfg.py>
wxs       <first 16 hex of the SHA-256 of packaging\wix\jt-snmpd.wxs>
agent     <first 16 hex of the SHA-256 of deploy\jt_agent.py>
```

このファイルは保管しておいてください。18 か月後に、ある拠点が持っている MSI の中にどの
バージョンの設定処理が入っているのかに答えてくれるのは、このファイルです。この問いはすでに
一度ここで実際に問われました。1 台の端末に設定スクリプトのコピーが 2 つあり、ビルドが誰も
編集していないほうを黙って使っていたときのことです。

---

## 6. MSI に署名する

```powershell
# CLI
signtool sign /n "Your Organisation" /fd SHA256 `
  /tr http://timestamp.digicert.com /td SHA256 `
  .\dist\jt-snmpd-1.1.4-x64.msi
```

署名はファイルを書き換えるため、§5 で生成された `.sha256` はもうそのファイルを表していません。
再生成し、リリースページが自身のハッシュを配布しているのと同じやり方で、その値を社内に配布して
ください。

```powershell
# CLI
$msi = ".\dist\jt-snmpd-1.1.4-x64.msi"
"$((Get-FileHash $msi -Algorithm SHA256).Hash.ToLower())  $(Split-Path $msi -Leaf)" |
  Set-Content "$msi.sha256" -Encoding ascii
```

---

## 7. ビルドしたものを検証する

```powershell
# CLI
signtool verify /pa /v .\dist\jt-snmpd-1.1.4-x64.msi
Get-AuthenticodeSignature .\build\jt-snmpd\jt-snmpd.exe | Format-List Status, SignerCertificate
```

`Status` は `Valid` でなければなりません。§4 の後なのに実行ファイルが `NotSigned` である場合、
たいていは署名の手順より前に MSI がビルドされ、署名の無いコピーがパッケージ化されたことを
意味します。

ビルドしたものが、途中で紛れ込んだ何かではなく、自分が読んだソースから作られたことを確認するには、
`BUILDINFO.txt` のフィンガープリントをチェックアウトしたツリーと照合します。

```powershell
# CLI
(Get-FileHash .\deploy\installcfg.py          -Algorithm SHA256).Hash.Substring(0,16)
(Get-FileHash .\packaging\wix\jt-snmpd.wxs    -Algorithm SHA256).Hash.Substring(0,16)
(Get-FileHash .\deploy\jt_agent.py            -Algorithm SHA256).Hash.Substring(0,16)
```

3 行すべてが一致しなければなりません。これらはソースファイルのフィンガープリントであり、
署名によって変わることはありません。

---

## 8. 証明書を配布し、発行元規則を使う

署名が役に立つのは、クライアントがその証明書を信頼してからです。グループポリシーで配布します。

```
Computer Configuration → Windows Settings → Security Settings → Public Key Policies
  → Trusted Publishers                        <- your code-signing certificate
  → Trusted Root Certification Authorities    <- your internal CA, if it issued it
  → Intermediate Certification Authorities    <- any issuing CA in the chain
```

これが行き渡ると、次のようになります。

- UAC のプロンプトは、黄色のバナーで発行元不明と表示する代わりに、検証済みのバナーで自組織の
  名前を表示します。
- SmartScreen は介入しません。
- **WDAC と AppLocker の発行元規則が適用されます。** 重要なのはこの点です。発行元規則は
  アップグレードをまたいで機能し続けます。それに置き換わるハッシュ規則は新しいバージョンごとに
  再生成する必要があり、前のバージョンを指したままのマージ済みポリシーは、新しいサービスの起動を
  ブロックします。

```powershell
# CLI - a WDAC rule by publisher rather than by hash
New-CIPolicy -Level Publisher -FilePath .\jt-snmpd.xml `
  -ScanPath 'C:\Program Files\jt-snmpd' -UserPEs
Merge-CIPolicy -PolicyPaths .\existing.xml,.\jt-snmpd.xml -OutputFilePath .\merged.xml
```

---

## 9. 再現できないものを率直に述べる

**自分でビルドした MSI は公開版とバイト単位で一致せず、その SHA-256 も公開されている値とは
一致しません。** これはツールチェーンの性質であり、何かがおかしいという兆候ではありません。

- PyInstaller は生成する PE ヘッダーにビルド時のタイムスタンプを書き込むため、同一のソースから
  ビルドしても 2 つの結果は異なります。
- Windows Installer はビルドのたびに新しいパッケージコードを付与し、プロダクトコードは
  書き留められたものではなく WiX によって生成されます。
- 署名は、定義上、実行ファイルと MSI の両方を書き換えます。

したがって、公開版とのハッシュ比較という手段は使えず、それができるかのように示唆すべきでも
ありません。検証できるのは出力ではなく入力です。ソースは公開されていてタグが付いており、
テストはリリースゲートそのものであり、`BUILDINFO.txt` はパッケージが実際に何をするかを決める
3 つのファイルのフィンガープリントを記録しています。バイト単位の再現性が自組織の環境で要件と
なっている場合は、それを解決済みの事項ではなく未解決の事項として扱ってください。

---

## 10. 上流のリリースとの共存

自分でビルドしたものと公式版は同じ **UpgradeCode** を共有しています。これは意図的です。
どちらも相手をその場でアップグレードでき、その際に `%ProgramData%\jt-snmpd\` がそのまま
引き継がれることを意味します。これには `state\index-map.json` も含まれます。このファイルを
失うと、LibreNMS はすべてのポートを削除して再検出し、過去のグラフも一緒に失われます。

その帰結は述べておく価値があります。自組織で署名したビルドが動いている端末に、誰かが公式の
署名の無い MSI をインストールすると、アップグレードは問題なく完了し、署名済みのインストールが
署名の無いものに黙って置き換わります。これを防ぐ習慣は 2 つです。

1. **採用するバージョンごとに、再ビルドと再署名を行う。** リリースを追跡し、タグをビルドし、
   署名して、自組織の共有に公開します。1 回でも飛ばした瞬間に「今回だけ公式の MSI を使おう」
   という圧力が生まれ、それがこれまでの作業を台無しにします。
2. **上流のバージョン番号を維持する。** 自分のビルドに独自の番号を振らないでください。
   それは `jtAgentVersion` が報告する値であり、全端末に対する 1 回の SNMP ウォークで
   どの端末がどのバージョンなのかが分かることは、独自の採番体系よりも価値があります。

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html)
- [名称とパス](https://jasoncheng7115.github.io/jt-snmpd/naming-and-paths_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [リリースと公開のチェックリスト](https://jasoncheng7115.github.io/jt-snmpd/release-checklist_ja.html)
