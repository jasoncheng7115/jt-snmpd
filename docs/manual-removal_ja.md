---
layout: default
title: 手動での削除（日本語）
description: What to do when the installer cannot install, upgrade or uninstall
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/manual-removal.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/manual-removal_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/manual-removal.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# インストーラーが完了できない場合

MSI はインストール、アップグレード、アンインストールを単独で処理するように作られており、
ライフサイクルテストではそのとおりに動作します。このページは、そうならなかった場合のためのものです。
ロールバックされたインストール、サービスが動いたままなのに成功と報告するアンインストール、
「アプリと機能」から製品が消えているのに UDP/161 がまだ応答している端末、といった状況です。

以下はすべて、インストーラーが行う手順を手作業で置き換えたものです。**管理者権限の
PowerShell** から実行してください。

> 何かを削除する前に [§5](#5-windows-標準の-snmp-サービスを元に戻す) を読んでください。
> Windows 標準の SNMP サービスを元に戻す方法を記録したファイルはデータディレクトリの中に
> あるため、そのディレクトリを先に削除すると唯一の記録を捨てることになります。

---

## 1. 実際に何が残っているかを確認する

```powershell
# CLI
Get-Service jt-snmpd -ErrorAction SilentlyContinue
Get-CimInstance Win32_Service -Filter "Name='jt-snmpd'" | Select-Object Name, State, StartMode, PathName
Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' |
  Where-Object DisplayName -like '*JT SNMP*' |
  Select-Object DisplayName, DisplayVersion, PSChildName
Get-NetFirewallRule -DisplayName 'jt-snmpd*' -ErrorAction SilentlyContinue |
  Select-Object DisplayName, Enabled
Test-Path 'C:\Program Files\jt-snmpd'
Test-Path 'C:\ProgramData\jt-snmpd'
Get-NetUDPEndpoint -LocalPort 161 -ErrorAction SilentlyContinue
```

3 番目のコマンドの `PSChildName` が **ProductCode** です。`msiexec` が必要とする、波括弧で
囲まれた GUID です。これはバージョンごとに変わります。

## 2. まず正規のアンインストールを試す

```powershell
# CLI
msiexec /x '{PUT-THE-PRODUCTCODE-HERE}' /qn /l*v "$env:TEMP\jt-uninstall.log"
```

失敗した場合、`$env:TEMP\jt-uninstall.log` に失敗したアクションの名前が記録されます。
`Return value 3` を検索してください。その直前の行が原因です。あわせて
`C:\ProgramData\jt-snmpd\logs\` も確認してください。設定処理は独自のログを英語でそこに書き出しており、
たいていは何ができなかったかがそのまま書かれています。

正規のアンインストールが完了しない場合にのみ、この先に進んでください。

## 3. サービスを停止して削除する

```powershell
# CLI
Stop-Service jt-snmpd -Force -ErrorAction SilentlyContinue

# If it will not stop, end the process directly
$svc = Get-CimInstance Win32_Service -Filter "Name='jt-snmpd'"
if ($svc.ProcessId) { Stop-Process -Id $svc.ProcessId -Force }

sc.exe delete jt-snmpd
```

`sc.exe delete` はサービスを削除対象として記録します。エントリが残る場合は、まだ何かがハンドルを
保持しています。たいていは開いたままのサービス管理コンソールかイベントビューアーです。これらを
閉じるか再起動してください。削除は次回の起動時に完了します。

## 4. ファイアウォールの規則を削除する

```powershell
# CLI
Get-NetFirewallRule -DisplayName 'jt-snmpd*' | Remove-NetFirewallRule
```

作成される規則は 2 つです。`jt-snmpd (UDP 161)` と `jt-snmpd (ICMPv4)` です。サービスが
無くなっていれば残しておいてもセキュリティ上の問題にはなりませんが、次回のインストールで置き換え
られるので、ここで削除しておくほうがすっきりします。

## 5. Windows 標準の SNMP サービスを元に戻す

**ここが最も正確に行う価値のある手順です。** インストーラーは Windows 標準の SNMP サービスを
削除するのではなく無効化し、元の状態を記録しておくことで、アンインストール時に戻せるようにして
います。その記録は次の場所にあります。

```
C:\ProgramData\jt-snmpd\state\ms-snmp-restore.json
```

データディレクトリを削除する前に読んでください。

```powershell
# CLI
Get-Content 'C:\ProgramData\jt-snmpd\state\ms-snmp-restore.json' -Raw | ConvertFrom-Json
```

このファイルには、こちらが操作する前の標準サービスのスタートアップの種類と状態が記録されています。
それを戻します。

```powershell
# CLI - substitute the values from the record
Set-Service -Name SNMP -StartupType Automatic
Start-Service SNMP
```

記録が無い、または読めない場合は、その端末が jt-snmpd のインストール前に Windows 標準の
SNMP サービスを動かしていたかどうかを、自組織の記録から判断する必要があります。
**推測しないでください。** 無効のままにしておくほうが安全側の誤りです。監視されなくなるのは
目に見えます。もともと有効でなかったものを有効にすると、その拠点が意図的に止めていたサービスを
開けてしまうことになります。

### LibreNMS で「装置が再起動しました」という誤報が 1 回出ます

UDP 161 を標準サービスに戻すと、たいてい次のポーリングで誤った再起動アラートが発生します。
端末は再起動していません。2 つのエージェントが `sysUpTime` を異なる時計から答えているだけです。

同じ端末で同じ日に、数分の間隔で実測した値です。

| OID | Windows 標準 SNMP サービス | jt-snmpd |
|---|---|---|
| `sysUpTime.0` | **19 秒** | 179 日 |
| `hrSystemUptime.0` | 179 日 | 179 日 |
| `snmpEngineTime.0` | 提供しない | 179 日 |

標準サービスは RFC 3418 を文字どおりに実装しています。`sysUpTime` は*ネットワーク管理部分*が
最後に再初期化されてからの時間、つまり SNMP サービスが起動してからの時間です。jt-snmpd は
代わりに `GetTickCount64` から端末自体の稼働時間を報告します。

LibreNMS は `sysUpTime`、`snmpEngineTime`、`hrSystemUptime` のうち最大のものを採用します。
ただし `windows.yaml` が `bad_hrSystemUptime: true` を設定しているため hrSystemUptime は
破棄され、標準サービスは snmpEngineTime を提供しません。その結果、手元に残る値は 19 秒だけとなり、
これは以前に記録された稼働時間より小さいため、LibreNMS は装置が再起動したと判断します。

対処は不要です。アラートは自然に解消し、サービスがしばらく動いた後の次のポーリングでは正常に
報告されます。ここから 2 つのことが言えます。

- **多数の端末から jt-snmpd を一斉に削除する場合は、先にそのアラート規則を抑止してください。**
  そうしないと、すべての端末が起きてもいない再起動を報告します。
- 同じことは、アンインストール時に限らず標準 SNMP サービスの**あらゆる**再起動で起こります。
  それを再起動させる Windows Update でも起こります。これは標準サービスの性質であり、jt-snmpd が
  端末の稼働時間を報告し、安定した第 2 の情報源として `snmpEngineTime` を提供している理由の
  1 つでもあります。

アップグレードではこれは起こりません。jt-snmpd は応答を続けますし、その `sysUpTime` は
サービスが再起動しても最初からやり直しにはなりません。


## 6. ファイルを削除する

```powershell
# CLI
Remove-Item 'C:\Program Files\jt-snmpd' -Recurse -Force
Remove-Item 'C:\ProgramData\jt-snmpd' -Recurse -Force
# On a machine upgraded from 0.9.5 or earlier, the pre-rename directory may
# still be present if a migration was interrupted:
Remove-Item 'C:\ProgramData\JT-SNMP' -Recurse -Force -ErrorAction SilentlyContinue
```

`C:\ProgramData\jt-snmpd` には設定、ログ、SNMP エンジンの識別情報、インターフェイスの
インデックスマップが入っています。通常のアンインストールがこのディレクトリを残すのは意図的な
仕様です。管理者は切り分けのためにアンインストールと再インストールを行うことがよくあり、
インデックスマップを捨てると LibreNMS がすべてのポートを再検出してしまい、過去の RRD が
どこからも参照されない状態で取り残されるからです。エージェントを恒久的に削除するときにだけ
削除してください。

ファイルがロックされている場合は、まだ何かが動いています。§3 をもう一度確認してください。

## 7. 残ってしまった Windows Installer の登録を消す

まれに、ファイルもサービスも無くなっているのに Windows が製品はインストール済みだと考えたままで、
新しい MSI が「この製品の別のバージョンが既にインストールされています」と言って拒否することが
あります。

```powershell
# CLI - ask Windows Installer what it thinks is registered
Get-Package -ProviderName msi | Where-Object Name -like '*JT SNMP*'
Get-Package -ProviderName msi -Name 'jt-snmpd' | Uninstall-Package
```

これも失敗する場合は、レジストリから登録を直接削除できます。**これは最終手段です。** Windows
Installer 自身の管理情報を迂回する操作なので、§3 から §6 が完了した後にのみ行ってください。

```powershell
# CLI - inspect first, delete second
Remove-Item "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{PRODUCTCODE}" -Recurse
```

削除する前に `reg export` でキーをバックアップしてください。この作業の後は、端末が直ったと
判断する前に、新規インストールが成功することを確認してください。

## 8. 端末がきれいになったことを確認する

```powershell
# CLI - every one of these should come back empty or false
Get-Service jt-snmpd -ErrorAction SilentlyContinue
Get-NetFirewallRule -DisplayName 'jt-snmpd*' -ErrorAction SilentlyContinue
Test-Path 'C:\Program Files\jt-snmpd'
Test-Path 'C:\ProgramData\jt-snmpd'
Get-NetUDPEndpoint -LocalPort 161 -ErrorAction SilentlyContinue
Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' |
  Where-Object DisplayName -like '*JT SNMP*'
```

`Get-NetUDPEndpoint -LocalPort 161` がまだ何かを返す場合は、こちらのものだと決めつける前に、
どのプロセスが保持しているかを確認してください。

```powershell
# CLI
Get-NetUDPEndpoint -LocalPort 161 | ForEach-Object {
  Get-Process -Id $_.OwningProcess | Select-Object Id, ProcessName, Path
}
```

§5 で元に戻した Windows 標準の SNMP サービスかもしれません。その場合は正しい結果です。あるいは、
最初からそこにあったサードパーティ製のエージェントかもしれません。

---

## インストールのほうが失敗する場合

| 症状 | 考えられる原因 | 対処 |
|---|---|---|
| MSI が 1603 で終了しロールバックする | 設定処理が失敗した。ロールバックなので端末は元のままです | `C:\ProgramData\jt-snmpd\logs\` を読み、次に MSI の詳細ログを読む |
| 「no community could be determined」 | `COMMUNITY` を指定せずサイレントインストールし、標準サービスにも引き継げる値が無かった | コマンドラインで `COMMUNITY=` を指定するか、グラフィカルインストールを使う |
| UDP/161 が使用中だとしてインストールが中断する | サードパーティ製のエージェントがポートを保持している | 意図的な動作です。他社のエージェントを勝手に停止することはありません。どちらがポートを持つべきかを判断してください |
| サービスが起動してすぐ停止する | ヘルスチェックで、エージェントがループバックに応答していないことが判明した | 理由は `C:\ProgramData\jt-snmpd\logs\` に記録されます。設定ファイルの誤りが通常の原因です |
| 製品は既にインストール済みだと Windows が言う | 以前の登録が残っている | §7 |

インストールの切り分けには詳細ログを採取します。

```powershell
# CLI
msiexec /i jt-snmpd-1.1.4-x64.msi /qn /l*v "$env:TEMP\jt-install.log" `
  MANAGEMENTNETWORKS=10.0.0.0/24 COMMUNITY=your-community
```

---

## 報告のお願い

このページに書かれた手作業をインストーラーが行えなかったのであれば、それは直すべき端末が 1 台
あるというだけでなく、報告に値する不具合です。MSI の詳細ログと
`C:\ProgramData\jt-snmpd\logs\` の内容を添えて、コミュニティ文字列は取り除いたうえで
Issue を作成してください。

<https://github.com/jasoncheng7115/jt-snmpd/issues>

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
