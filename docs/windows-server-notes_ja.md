---
layout: default
title: Windows Server への展開（日本語）
description: What differs between Server 2016, 2019, 2022 and 2025, and which of those differences reach this agent
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/windows-server-notes.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/windows-server-notes_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/windows-server-notes.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# Windows Server への展開

**Windows Server 2016 Standard、ビルド 14393、ドメインコントローラー**で実測しました。
40 項目のインストールライフサイクル検査に合格し、Windows 標準の SNMP サービスからの移行が
動作し、エージェントはドメインコントローラー用の `sysObjectID` ブランチを報告します。以下で
*実測* と記したものは、すべてこの端末で得たものです。*文書記載* と記したものは Microsoft の
文書によるもので、ここでは再現して**いません**。Server 2022 は下の表のとおり、別のスタンドアロンサーバーで実測しています。2019 と 2025 はテストしていません。

---

## 1. 要点

| リリース | 動作する見込み | 注意点 |
|---|---|---|
| 2016 | **実測済み。** 40/40 のライフサイクル、移行、DC ブランチ | — |
| 2019 | はい | 設定を移行したい場合の、標準サービスのインストール |
| 2022 | **実測済み。** 適用対象のライフサイクル検査 33/33、サーバー用 `sysObjectID` ブランチ、LibreNMS は `Server 2022 (21H2)` と認識 | サービス一覧に SNMP Trap しか表示されないという、Microsoft の既知の問題 |
| 2025 | はい | Credential Guard と VBS が既定で有効。SMB 署名が既定で必須 |

2019、2022、2025 のいずれも、このエージェントが依存するインターフェースを削除していません。
違いはその周囲の環境にあります。

---

## 2. Windows 標準の SNMP サービスはリリースごとにインストール方法が異なります

これが問題になるのは、インストーラーに**既存の設定を引き継がせたい**場合だけです。jt-snmpd は
標準サービスが存在しなくても動作します。

| リリース | 標準サービスの追加方法 |
|---|---|
| Server 2016 | `Install-WindowsFeature SNMP-Service`。Windows の機能（Windows Feature）です。*実測: `Get-WindowsFeature SNMP-Service` は `Installed` を返しました。* |
| Server 2022 | `SNMP-Service` という機能名はまだ存在します。*実測: クリーンな 2022 では `Get-WindowsFeature SNMP-Service` は `Available` を返しました。存在はするものの、インストールされていない状態です。* Microsoft は最近のリリース向けに `SNMP.Client~~~~0.0.1.0` という capability も文書化しています |
| Server 2019 / 2025 | ここでは実測していません。Microsoft は capability による方法を文書化しています。2022 と同様に、機能名がまだ存在している可能性があります |
| Windows 10 / 11 | 同じ capability です。`dism /online /enable-feature /featureName:SNMP` は `0x800f080c` で失敗します。**この機能が非推奨になったためです** |

展開にとっての帰結は 2 つあります。

- **オンデマンド機能（Feature on Demand）にはソースが必要です。** インターネットに接続されて
  いない端末（このプロジェクトが想定している環境そのものです）では、FoD の ISO や WSUS／ローカル
  のソースを指定しない限り、`Add-WindowsCapability` は失敗します。jt-snmpd にコミュニティを
  移行させるためだけに標準サービスをインストールしようと考えていたのであれば、やめてください。
  **代わりにインストーラーに `COMMUNITY=` を指定してください。** プロパティ 1 つで済み、
  ネットワークからは何も必要としません。
- **Server 2022 ではサービス一覧が誤って見えることがあります。** Microsoft は、SNMP と
  WMI SNMP Provider を追加した後に `services.msc` に *SNMP Trap* しか表示されないという問題を
  記録しています。移行すべき標準サービスが見つからなかったとインストーラーが報告した場合は、
  コンソールではなく `Get-Service SNMP` で確認してください。

標準サービスも `COMMUNITY=` も無い場合、インストーラーはコミュニティをでっち上げたりせず、
**停止してその旨を伝えます**。これは、標準サービスがコミュニティ未設定のまま動作していた
Server 2016 のドメインコントローラーで確認済みです。msiexec は 1603 を返し、トランザクションは
ロールバックされ、何も残らず、標準サービスには手が加えられません。

---

## 3. Windows Server 2025: 既定値が変わりました

**Credential Guard が既定で有効です。** 対象はハードウェア要件を満たすドメイン参加済みの端末で、
これを有効にすると仮想化ベースのセキュリティ（VBS）も併せて有効になります。Microsoft によれば、
これは**ドメインコントローラー以外**のシステムに適用されます。2025 へのアップグレードでは、
明示的に無効にしない限り有効なまま維持されます。

多くの監視エージェントにとっては、ここが問題の始まりです。CPU 温度や電圧を読み取るには
カーネルドライバーを読み込む必要があり、そのためによく使われるドライバーは Microsoft の
脆弱なドライバーのブロックリストに載っているからです。**このエージェントにはカーネルモードの
コンポーネントが一切ありません。** どのコレクターも ctypes を通じて Win32 を呼び出すだけなので、
VBS、HVCI、Credential Guard がブロックするものは私たちの側に何もありません。これは後から対応した
ものではなく当初からの設計規則であり、2025 でその効果が表れます。

これは、エージェントが CPU コア温度を報告しない理由でもあります。正直な立場は
[セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
にまとめてあります。ドライバーなしでは読み取れない値は、一切報告しません。

**すべての送信接続で SMB 署名が既定で必須になりました。** エージェントは SMB に一切触れません。
影響が及ぶのは MSI をファイル共有から展開する場合（グループポリシーによるソフトウェアの
インストールや手動でのコピー）だけで、サポート対象の Windows はどのリリースも署名できるため、
最近の共有には影響しません。確認が必要なのは、MSI を置いている NAS やアプライアンスが署名に
対応していない場合です。

**2025 で削除されたもの（ここではいずれも使っていません）:** Windows PowerShell 2.0
（インストーラーが使うのは 5.1 で、こちらは残ります）、SMTP サーバー機能、ワードパッド。
**WMIC** は 2025 ではオンデマンド機能となっており、Microsoft は今後削除するとしています。
このエージェントは `wmic.exe` を呼び出したことが一度もなく、データ経路でサブプロセスを起動する
こともないため、この削除によって利用者に移行作業が生じることはありません。

---

## 4. ドメインコントローラー

**稼働中の DC で実測しました。** エージェントは `DsRoleGetPrimaryDomainInformation` によって
役割を検出し、`sysObjectID` のドメインコントローラー用ブランチを報告します。

```
sysObjectID = 1.3.6.1.4.1.311.1.1.3.1.3
```

これは LibreNMS 側で重要です。`Windows.php` はこのブランチを使って datacenter のバージョン
文字列を選ぶため、通常のサーバーとして報告された DC には別の、つまり誤ったバージョンが付きます。
クライアント、サーバー、ドメインコントローラーが 3 つの別々のブランチになっているのはそのため
です。

読み取り専用ドメインコントローラーはテストしていません。

---

## 5. `sysServices` では、どちらのエージェントが応答したかは分かりません

Server 2016 のドメインコントローラーでは、どちらも **76** を報告します。標準サービスの値は
レジストリの `RFC1156Agent\sysServices` から来ており、これは管理者がサービスのプロパティの
「エージェント」タブで設定するものです。この値が表しているのは端末であって、ソフトウェアでは
ありません。両者を見分けるには、`sysDescr` を読むか、プライベートサブツリーの `jtAgentVersion`
を要求してください。標準サービスには、これを返す手段がありません。

この注記があるのは、このプロジェクトが「76 か 79 か」で判別する規則を内部で何か月も使っていて、
Server での実測によって初めて、それが規則として成り立たないと分かったからです。

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [標準サービスとの比較](https://jasoncheng7115.github.io/jt-snmpd/comparison-vs-builtin-snmp_ja.html)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [自分でビルドして署名する](https://jasoncheng7115.github.io/jt-snmpd/build-and-sign_ja.html)

**Microsoft の資料:**
[Windows Server で削除された機能、または開発が終了した機能](https://learn.microsoft.com/en-us/windows-server/get-started/removed-deprecated-features-windows-server) ·
[SNMP および WMI SNMP Provider の機能をインストールできない](https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/cannot-install-snmp-wmisnmpprovider) ·
[Credential Guard の概要](https://learn.microsoft.com/en-us/windows/security/identity-protection/credential-guard/) ·
[Windows Server 2025 における SMB のセキュリティ強化](https://learn.microsoft.com/en-us/windows-server/storage/file-server/smb-security-hardening)
