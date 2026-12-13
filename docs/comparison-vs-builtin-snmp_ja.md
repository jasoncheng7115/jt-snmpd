---
layout: default
title: 詳細な比較（日本語）
description: Compared with the built-in SNMP Service, table by table
---

[← ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/) ·
[English](https://jasoncheng7115.github.io/jt-snmpd/comparison-vs-builtin-snmp.html) | [繁體中文](https://jasoncheng7115.github.io/jt-snmpd/comparison-vs-builtin-snmp_zh-TW.html) | **日本語**

> **この日本語版は翻訳であり、母語話者の校閲を受けていません。** 記述が食い違う場合は
> [英語版](https://jasoncheng7115.github.io/jt-snmpd/comparison-vs-builtin-snmp.html)を正とします。
> 誤りにお気づきの場合は [Issue](https://github.com/jasoncheng7115/jt-snmpd/issues)
> でお知らせいただけると助かります。

# jt-snmpd と Windows 標準の SNMP サービスの比較

> **代わりに Net-SNMP を Windows 向けに作り直さないのはなぜか。** その選択肢は検討済みです。
> 結論とその理由は、Net-SNMP 自身が公表している障害の履歴も含めて
> [ADR-0001](https://jasoncheng7115.github.io/jt-snmpd/adr/0001-why-not-net-snmp.html)
> にまとめてあります。

| 計測項目 | 値 |
|---|---|
| 日付 | 2026-08-24 |
| ポーラー | LibreNMS 26.8.1。LibreNMS 側には一切手を加えていません |
| 対照 | Windows 10 22H2、**Windows 標準の SNMP サービス** |
| 対象 | Windows 10 22H2、**jt-snmpd** |

> アドレスには RFC 5737 の文書用アドレス範囲（`192.0.2.0/24`）を使っています。変更したのは
> アドレスとシリアル番号だけで、件数は計測したとおりです。

---

## LibreNMS に表示される内容

運用担当者が実際に目にする違いです。

| LibreNMS のテーブル | 標準 SNMP | **jt-snmpd** | 備考 |
|---|---:|---:|---|
| **entPhysical**（インベントリ） | **0** | **5** | 標準サービスにはインベントリが一切ありません。こちらは SMBIOS からシャーシ、マザーボード、CPU、DIMM、ディスクを解析しています |
| **ucd_diskio**（ディスク I/O） | **0** | **2** | 標準サービスにはディスク I/O がありません。こちらは `IOCTL_DISK_PERFORMANCE` から提供しています |
| **sensors**（温度） | **0** | **2** | 標準サービスにはセンサーが一切ありません。こちらはディスク温度と ACPI サーマルゾーンを提供します（実機で摂氏 33 度 / 25 度を計測） |
| **applications**（SMART） | **0** | **1** | 標準サービスでは利用できません。こちらは LibreNMS の `smart` アプリケーションを NET-SNMP-EXTEND-MIB 経由で提供します（`discovery_modules.applications` が必要） |
| **mempools**（メモリ） | 2 | **4** | 標準サービスにあるのは物理メモリと仮想メモリだけです。こちらはキャッシュとスワップを加えています |
| **System グラフ** | 3 | **8** | 標準サービスで得られるのは Processes、Users、Uptime だけです。この 3 つは HOST-RESOURCES から来ているためです。残りの 5 つは Linux では UCD-SNMP-MIB から来ており、Windows の標準サービスはこの MIB を実装していません |
| storage（ディスク使用量） | 2 | 2 | 行数は同じですが説明が異なります。こちらは実際のボリュームラベルとシリアル番号を、ASCII 以外のラベルも含めて読み取ります |
| processors | 8 | 6 | それぞれの端末の実際のコア数です。動作上の違いはありません |
| ipv4_addresses | 2 | 2 | 同じです |
| **ports** | 9 | **1** | **意図的に異なります。** 下記を参照してください |
| **hrDevice** | 68 | 9 | **意図的に異なります。** 下記を参照してください |

## システムグラフ: Windows にはもともと 3 つしかなかった

LibreNMS の System グラフ群は、Linux の装置では 8 つ、Windows では 3 つのグラフを表示します。
これは LibreNMS の Windows 対応が弱いからではありません。残りの 5 つは
**UCD-SNMP-MIB の `systemStats`** から描かれており、これは net-snmp のエンタープライズ MIB で、
Windows 標準の SNMP サービスは実装していないのです。

| グラフ | 情報源 | 標準 SNMP | jt-snmpd |
|---|---|---|---|
| Processes | HOST-RESOURCES `hrSystemProcesses` | ✅ | ✅ |
| Users | HOST-RESOURCES `hrSystemNumUsers` | ✅ | ✅ |
| Uptime | `sysUpTime` | ✅ | ✅ |
| Detailed Processor Usage | UCD `ssCpuRawUser/Nice/System/Idle` | ❌ | ✅ |
| Context Switches | UCD `ssRawContexts` | ❌ | ✅ |
| Interrupts | UCD `ssRawInterrupts` | ❌ | ✅ |
| I/O | UCD `ssIORawSent` / `ssIORawReceived` | ❌ | ✅ |
| Swap I/O | UCD `ssRawSwapIn` / `ssRawSwapOut` | ❌ | ✅ |

データは `NtQuerySystemInformation`（`SystemPerformanceInformation` と CPU ごとの時間）から
取得しています。WMI もサブプロセスも使いません。

Windows では計測できないフィールド（`ssCpuRawWait`、`ssCpuRawSteal`、`ssCpuRawSoftIRQ`、
`ssCpuRawGuest`）は、ゼロで埋めるのではなく**出力しません**。ゼロを返すと LibreNMS は
グラフを作成してゼロの位置に平らな線を描きます。それは「計測した結果ゼロだった」と読めますが、
実際には「そもそも計測できない」のです。

例外は `ssCpuRawNice` です。Windows に nice はありませんが、ゼロを出力します。「Windows には
nice の時間が一切ない」というのは事実だからです。さらに LibreNMS の ucd-mib ポーラーは、
Detailed Processor Usage グラフを作成する前に user、nice、system、idle の **4 つすべてが
揃っている**ことを要求します。1 つでも欠けると、グラフ全体が表示されません。

## ボリュームラベルのエンコーディング

`hrStorageDescr` にはボリュームラベルが入り、現場ではそのラベルが ASCII 以外であることが
よくあります。ここは実際に壊れる箇所です。pysnmp の `rfc1902.OctetString(str)` は ASCII 以外の
入力に対して `PyAsn1UnicodeEncodeError` を送出し、スナップショットの構築が失敗して、エージェントは
「起動しているのにデータが無い」状態になります。

対策として、すべての OCTET STRING は pysnmp にエンコーディングを推測させるのではなく、
pysnmp に渡す前に UTF-8 のバイト列にエンコードします。この規則はボリュームラベル、
インターフェイスの説明、`sysContact` と `sysLocation`、そして SMBIOS から解析した文字列に
適用されます。

計測結果: 乙太網路 というラベルのボリュームが LibreNMS の Disk Usage ページに正しく表示され、
文字化けも疑問符もありません。これはエンコーディングの単体テストだけでなく、端から端まで
検証しています。

## ポートと hrDevice が大幅に少ない理由

標準サービスは、NDIS フィルタードライバーの 1 つ 1 つを別々のインターフェイスとして公開します。
対照の端末で計測した `ports` の一覧は次のとおりです。

```
ethernet_32777    ethernet_32770    ppp_32768 (down)
ethernet_8   ethernet_9   ethernet_11   ethernet_12   ethernet_13   ethernet_15
```

どれも自動で付けられた名前で、それが何なのかを何も語っていません。`ppp_32768` はダウンしている
WAN Miniport です。68 行ある `hrDevice` のうち **51 行が `hrDeviceNetwork`** で、これもまた
WFP フィルタードライバー、QoS スケジューラー、トンネルインターフェイスです。

Hyper-V ホストでは、この数は 40 から 80 程度のインターフェイスにまで増えます。その 1 つ 1 つが
LibreNMS ではポートと一連の RRD になり、しかも仮想インターフェイスは現れては消えます。消えた
ときには、その RRD がどこからも参照されない状態で取り残されます。

jt-snmpd が公開するのは、`HardwareInterface = TRUE` で `FilterInterface` が設定されていない
インターフェイスだけで、ループバックと NIC チーミングのメンバーは除外します。同じ端末では、
11 個のインターフェイスの中から物理アダプターをちょうど 1 つだけ選び出し、WFP フィルター
ドライバー 3 つ、VPN の仮想アダプター 2 つ（PANGP と F5）、Kernel Debug、Loopback、
そして Teredo / IP-HTTPS / 6to4 を正しく除外しました。

**これは設計上の判断であり、見落としではありません。** 完全な一覧が必要な場合は
`interface_filter.mode` を `all` に設定してください。

## OID の総数: 7,582 対 767

差はいくつかのテーブルに集中しています。それぞれについて以下で説明します。

### 意図的に提供していないもの（情報漏えい対策）

| サブツリー | 標準 | jt-snmpd | 提供しない理由 |
|---|---:|---:|---|
| `hrSWInstalled` | 660 | 0 | 全パッケージの正確なバージョン = そのまま使える CVE の一覧 |
| `hrSWRun` | 1,449 | 0 | どの EDR がどこで動いているか = それに合わせた回避策 |
| `hrSWRunPerf` | 414 | 0 | 同上 |
| `tcpConnTable` | 1,230 | 0 | 接続の完全な一覧 |
| `udpTable` | 50 | 0 | サービスの一覧 |
| `ipNetToMedia`（ARP） | 196 | 0 | 内部の ARP テーブル = 水平展開のための標的一覧 |

合計で **3,999 OID** となり、差の半分を大きく上回ります。これらの件数はテスト環境の端末で
取得したもので、端末によって変わります。インストールされているソフトウェアの量、動いている
プロセスの数、開いている接続の数が、どれもそのまま標準サービスの総数に反映されるからです。

これらはいずれも**実装済みか、実装可能**です。既定で無効にしているだけです。脅威モデルでは、
主な攻撃者を既にネットワークの内側にいる者と想定しています。そうしなければ、認証のない
読み取り専用のウォーク 1 回で、LocalSystem として動作するプロセスから、完全な脆弱性評価と
内部ネットワークの地図が得られてしまいます。

### 提供していない OID を公開すると実際に何が得られるか

「意図的に提供していない」という言い方には、公開すれば役に立つという含みがあります。
LibreNMS 26.8.1 のソースと照らし合わせると、4 つの分類のうち 3 つは **LibreNMS の中に利用者が
まったく存在しません**。公開しても、ページもグラフもテーブルの行も生まれません。

| サブツリー | OID 数 | LibreNMS での利用箇所 | 公開して得られるもの |
|---|---:|---|---|
| `hrSWInstalled` | 407 | `LibreNMS/OS/Junos.php` のみ。JUNOS のバージョン文字列を解析するために特定の 2 つのインスタンスを読みます | ソフトウェアインベントリのページは存在しません。Windows では何も得られません |
| `hrSWRun` / `hrSWRunPerf` | 1,792 | `LibreNMS/OS/Edgeos.php` と `Edgeosolt.php` のみ | LibreNMS にはプロセスのモジュールがありません。何も得られません |
| `tcpConnTable` / `udpTable` | 528 | **なし。** ソースツリー全体で参照はゼロです | 何も得られません |
| `ipNetToMedia` / `ipNetToPhysical` | 448 | **あり**: `LibreNMS/Modules/ArpTable.php` が両方をウォークし、`ipv4_mac` に保存します | ARP 検索、FDB 検索、ポートごとの隣接機器の情報 |

はっきり言えば、そのうち 2,727 の OID は、脆弱性の一覧と接続状態のテーブルを明かす見返りに
**LibreNMS の機能を何一つもたらしません**。これはセキュリティと機能の兼ね合いですらなく、
公開する理由が単に存在しないのです。

本当に役に立つのは ARP だけで、これは**既に実装済み**で既定では無効です。有効にするには
`C:\ProgramData\jt-snmpd\config.json` を編集します。

```json
{
  "enable_arp_table": true
}
```

保存してサービスを再起動すると（`Restart-Service jt-snmpd`）、次回の検出で表示されます。

有効にする前によく検討してください。ARP テーブルはこのホストの隣接機器の一覧であり、既に
ネットワークの内側にいる攻撃者にとっては水平展開のための標的一覧です。Windows の端末では
たいてい同じサブネットの数件だけで、LibreNMS にとっての価値は主に MAC アドレスから IP
アドレスへの解決ですが、これはルーターやスイッチのほうがはるかに効果を発揮します。

### その後に補ったもの（当初は本当に欠けていたもの）

最初の比較で、本当に持っていなかったテーブルが 3 つ見つかりました。これらは 0.1.2 で
追加しました。

| サブツリー | 標準 | jt-snmpd 0.1.2 | 情報源 |
|---|---:|---:|---|
| `hrFSTable` | 27 | **18** | `GetVolumeInformationW`、マウントポイント `C:` と `D:`、種類 NTFS |
| `hrPartitionTable` | 20 | **10** | 同上 |
| `ipRouteTable` | 130 | **42** | `GetIpForwardTable2`。デフォルトゲートウェイと直結ネットワークを含みます |

件数が標準サービスより少ないのは、標準サービスがすべての仮想インターフェイスの経路を列挙する
のに対し、こちらは物理インターフェイスに対応する経路だけを列挙するためです。

### jt-snmpd にしかないもの

| サブツリー | 標準 | jt-snmpd | 内容 |
|---|---:|---:|---|
| `entPhysicalTable` | 0 | 80 | SMBIOS から解析: シャーシ、マザーボード、CPU、DIMM（型番と速度付き）、ディスク |
| `entPhySensorTable` | 0 | 24 | ディスク温度、ACPI サーマルゾーン、CPU 周波数 |
| `diskIOEntry`（UCD） | 0 | 20 | 読み書きしたバイト数と操作回数。64 ビット版を含みます |
| JT の自己診断 OID | 0 | 65 | バージョン、RSS、スナップショットの経過時間、コレクターごとの健全性テーブル |
| `ipAddressTable`（IPv6） | 0 | 24 | 標準サービスにあるのは IPv4 の `ipAddrTable` だけです |

### SMART が entPhySensorTable に入っていない理由

最初のバージョンは NVMe の耐久度と予備領域の残量を `entPhySensorType = other(1)` として
公開していましたが、そのどれも LibreNMS に表示されませんでした。
`includes/discovery/sensors/entity-sensor.inc.php` の対応表が認識する種類は 9 つです。

    voltsDC voltsAC amperes watts hertz percentRH rpm celsius dBm

`other` はその中に含まれていないため、行全体がメッセージもなく破棄されます。エージェントは
動作しており、`snmpwalk` は値を返し、LibreNMS はただそれを取り込まなかった。どちらの側も
間違っておらず、何もエラーを報告しない、この種の食い違いが最も見つけにくいものです。

そのため、カウンター型の SMART の指標は **NET-SNMP-EXTEND-MIB** を通して提供します。これは
LibreNMS が実際に SMART を読み取る経路であり、すべて SNMP の上で完結します。他のプラット
フォームでは、この経路にはホスト上の補助スクリプトが smartmontools を呼び出してデータを
供給しますが、ここではエージェント自身が `IOCTL_STORAGE_QUERY_PROPERTY` を通して属性を
読み取るため、インストールするのは jt-snmpd だけで済みます。

ついでに、LibreNMS 上流の不具合を 1 つ記録しておきます。`entity-sensor.inc.php:47` は
`hertz` をクラス `freq` に対応付けていますが、`LibreNMS/Enum/Sensor.php:24` で定義されている
有効なクラスは `frequency` です。そのため `hertz` として報告されたセンサーはすべて破棄されます。
同じパターンは `cisco-entity-sensor.inc.php:56` と `openbsd.inc.php:28` にも見られ、影響は
このプロジェクトの範囲をはるかに超えています。

## 実機で計測したインベントリ

Windows 10 22H2 を実行している Dell Latitude E5270 の Inventory ページです。すべて SMBIOS の
解析によるもので、**標準サービスはこのどれも提供しません**。

```
Latitude E5270 (DESKTOP-9PNNQ34)        Serial ****
└── 0DV5YH (Mainboard)                  Dell Inc.
    ├── Intel(R) Core(TM) i5-6300U @ 2.40GHz (U3E1)   2 cores, 2400 MHz
    └── HMA82GS6AFR8N-UH (DIMM A)        16384 MB 2133 MT/s   Serial ****
└── SAMSUNG SSD PM871b M.2 2280 256GB    238 GB (RAID)   Serial ****
    └── PhysicalDrive0 Temp              34 °C
```

> このドキュメントではシリアル番号を `****` に置き換えています。エージェント自体は実際の
> シリアル番号を**報告します**。現場でどのディスクやどのメモリモジュールを交換するかを判断する
> とき、それを特定できるのはシリアル番号であり、そのデータは顧客自身の監視システムの中に
> とどまります。ここで伏せているのは、このドキュメントが公開されているからにすぎません。

## 動作の違い

| 観点 | 標準 SNMP | jt-snmpd |
|---|---|---|
| 開発状況 | Microsoft により非推奨とされ、積極的な開発は行われていない | 保守されている |
| SNMP のバージョン | v1 / v2c / v3 | v2c（v3 は開発中） |
| 書き込み | SET に対応 | **読み取り専用** |
| トラップ | 対応 | 非対応（v1.0 の範囲外） |
| 送信元のアクセス制御 | `PermittedManagers`。解析の後に適用 | 解析前のゲート。BER デコーダーの**手前**で適用 |
| レート制限 | なし | 送信元ごとのトークンバケット |
| 応答サイズの制御 | なし | 1400 バイトが上限で、断片化しない |
| インターフェイスの絞り込み | なし。すべてを公開 | 物理アダプターのみ |
| ifIndex の安定性 | Windows 本来のインデックスで、**再起動をまたいで安定する保証はない** | NET_LUID に対応付けて維持 |
| `sysUpTime` | **SNMP サービス**が起動してからの時間 | **端末**が起動してからの時間 |
| エージェントの再起動 | LibreNMS からは端末の再起動に見える（下記参照） | 報告される稼働時間に影響しない |
| 自己診断の監視 | なし | 専用の OID サブツリー |
| 展開方法 | Windows の機能（DISM / Add-WindowsCapability） | MSI（GPO / Intune / SCCM） |

> **非推奨はサポート対象外と同じではありません。** Microsoft 自身の定義では、非推奨とは
> その機能の積極的な開発が終了し、将来のリリースで削除される可能性があることを意味します。
> 非推奨のコンポーネントは引き続き同梱され、**本番環境での展開がサポートされ**、製品の
> ライフサイクルの間はセキュリティと品質の更新も受け続けます。したがって置き換えは計画的に
> 進めるものであり、緊急事態ではありません。置き換える理由は、それが報告する情報の少なさで
> あって（このドキュメントの残りの部分がそれです）、サポートが突然打ち切られることではありません。

`ifIndex` の行には特に注意が必要です。ドライバーの入れ替え、アダプターの取り外しと再装着、
vSwitch の作り直しは、いずれも Windows に番号を振り直させる可能性があり、LibreNMS はポートを
ifIndex で照合します。番号が変わると、古いポートは削除済みとされて新しいポートが作成され、
過去の RRD はどこからも参照されない状態で取り残されます。jt-snmpd は割り当てを NET_LUID に
基づいて行い、それを維持します。インターフェイスは最初に見つかったときに ifIndex を与えられ、
その後は決して変わりません。

### 標準サービスを再起動すると、端末の再起動として扱われる

同じ端末で数分の間隔を置き、それぞれのエージェントで順に計測した値です。

| OID | Windows 標準 SNMP サービス | jt-snmpd |
|---|---|---|
| `sysUpTime.0` | **19 秒** | 179 日 |
| `hrSystemUptime.0` | 179 日 | 179 日 |
| `snmpEngineTime.0` | 提供しない | 179 日 |

標準サービスは RFC 3418 を文字どおりに実装しています。`sysUpTime` はネットワーク管理部分が
最後に再初期化されてからの時間、つまり SNMP サービス自体が起動してからの時間です。jt-snmpd は
`GetTickCount64` からホストの稼働時間を報告します。

LibreNMS は `sysUpTime`、`snmpEngineTime`、`hrSystemUptime` のうち最大のものを採用しますが、
`windows.yaml` が `bad_hrSystemUptime: true` を設定しており、標準サービスは `snmpEngineTime` を
提供しません。そのため標準サービスではその最大値が 19 秒となり、前回のポーリングで記録された
稼働時間より小さくなるので、LibreNMS は半年間動き続けている端末に対して **Device rebooted** を
発報します。SNMP サービスの再起動であれば何でもこれを引き起こします。Windows Update でも、
サービスの回復動作でも、アンインストールでもです。

jt-snmpd はこれを二重に回避しています。サービスが再起動しても `sysUpTime` は最初からやり直しに
ならず、さらに `snmpEngineTime` が LibreNMS に安定した第 2 の情報源を与えます。これは誤報の
防止以上の意味があります。`sysUpTime` は TimeTicks 型のカウンターであり、型の定義上 497 日で
一周しますが、`snmpEngineTime` は秒単位で、一周することはありません。


## 移行時の動作

インストール時に、標準サービスのレジストリから次のものを引き継ぎます。

| 移行元 | 移行先 | 扱い |
|---|---|---|
| `ValidCommunities` の権限 4（読み取り専用） | コミュニティ | そのまま取り込む |
| `ValidCommunities` の権限 8 / 16（書き込み可） | コミュニティ | 警告を出したうえで**読み取り専用に格下げ** |
| `ValidCommunities` の権限 1 / 2 | — | 取り込まない（読み取り専用のエージェントには意味がない） |
| `PermittedManagers` | 送信元 ACL とファイアウォールの範囲 | ホスト名はアドレスに解決し、失敗したものは警告として列挙 |
| `PermittedManagers` が空 | — | **インストールを中止する。** Any/Any として移行することは決してない |
| `RFC1156Agent\sysContact` | `sysContact` | そのまま引き継ぐ |
| `RFC1156Agent\sysLocation` | `sysLocation` | そのまま引き継ぐ |
| `RFC1156Agent\sysServices` | — | 取り込まない（76 に固定）。異なる値であればレポートに記載 |
| `TrapConfiguration` | — | 取り込まない。**すべてを列挙し、トラップが停止する旨を警告** |
| `ExtensionAgents` | — | 取り込まない。名前を列挙し、それらの OID が利用できなくなる旨を警告 |

標準サービスを無効化する際には、元のスタートアップの種類と状態を記録し、アンインストール時に
元に戻します。

## この比較を再現する

```bash
# On the LibreNMS host
for oid in 1.3.6.1.2.1.25.4 1.3.6.1.2.1.25.6 1.3.6.1.2.1.47.1.1.1.1 \
           1.3.6.1.2.1.4.21 1.3.6.1.2.1.25.3.8; do
  echo -n "$oid  "
  echo -n "built-in=$(snmpbulkwalk -v2c -c COMMUNITY -On -Cr20 <builtin-host> $oid 2>/dev/null | wc -l)  "
  echo    "jt-snmpd=$(snmpbulkwalk -v2c -c COMMUNITY -On -Cr20 <jt-host> $oid 2>/dev/null | wc -l)"
done
```

LibreNMS 側の行数は次のとおりです。

```sql
SELECT 'ports', COUNT(*) FROM ports WHERE device_id=? AND deleted=0
UNION ALL SELECT 'entPhysical', COUNT(*) FROM entPhysical WHERE device_id=?
UNION ALL SELECT 'sensors', COUNT(*) FROM sensors WHERE device_id=?
UNION ALL SELECT 'mempools', COUNT(*) FROM mempools WHERE device_id=?
UNION ALL SELECT 'ucd_diskio', COUNT(*) FROM ucd_diskio WHERE device_id=?;
```

---

## 関連ドキュメント

- [ドキュメント一覧](https://jasoncheng7115.github.io/jt-snmpd/)
- [セキュリティ評価](https://jasoncheng7115.github.io/jt-snmpd/attack-surface_ja.html)
- [コード署名](https://jasoncheng7115.github.io/jt-snmpd/code-signing_ja.html)
- [リリースチェックリスト](https://jasoncheng7115.github.io/jt-snmpd/release-checklist_ja.html)
