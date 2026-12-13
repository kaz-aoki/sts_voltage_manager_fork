# 2025.03.31 Note by R. Yamada
1. git clone

2. Vch_name.txt
Vch_name.txtを同じdirに用意する. 以下命名規則.
```
・HV: [module]_[P/N]_HV
・LV: [module]_[P/N][2.5/2.3]
・GBT/RP: [GBT/RP]_[module]
・設定していないchは000とする.
```
ある程度は./make_Vch_name.pyで作ることが可能.

3. ./sts_voltage_manager.py or ./sts_voltage_manager_scl.py
```
display_nrow = 3
display_ncol = 1
window_width = 900
window_height = 600

d_sens = {0:'test', 1:'GBT', 2:'RP', 3:'RP', 4:'106', 5:'107', 6:'109', 7:'RP', 8:'GBT', 9:'RP'}

```
などと好きなように編集して配置を整える.


初めて書いたものなので、全てがベタ書きになっている.開発しにくい.

<重要事項!!!>
・バグった時は、
```
snmpset -v 2c -m +WIENER-CRATE-MIB -c guru 192.168.48.46 sysMainSwitch.0 i 0
```
で強制シャットダウン.電圧を変えたりして触ると変に高電圧がかかる可能性あり.


・最大出力端子電圧を変えたい場合、
```
ex)
snmpset -v 2c -m +WIENER-CRATE-MIB -c guru 192.168.48.46 outputSupervisionMaxTerminalVoltage.u407 F 4.1
```
などとする。これをGUI化していないのは安全のため.

## 外部操作（sts_voltage_manager_scl.py）

e16evb09 の e16daq で以下のディレクトリに移動して使う。
```bash
cd /e16/u/e16daq/Run1a/sts/sts_voltage_manager_fork
```

導入前の GUI は操作・Ramp が終わってから再起動する。チェック状態は起動時に CSV から読み直されるため status で確認する。全体版と分割版の同時操作は避ける。別プロセス間の電源操作は排他されない。

| GUI 起動 | CLI 指定 | 対象 |
|---|---|---|
| ./sts_voltage_manager_scl.py | -w full（省略可） | 全10モジュール |
| ./sts_voltage_manager_scl.py 1 | -w 1 | 101 102 103 104 106 107 |
| ./sts_voltage_manager_scl.py 2 | -w 2 | 108 109 206 207 |

同じホスト・UID の Unix ドメインソケット /run/user/<UID>/sts-voltage-{full,1,2}.sock を使用。TCP 待受なし。同一モードが複数ある場合は最初のリスナーのみ操作可能。

以下は読み取りとプレビュー。all は指定した画面の現在のチェック対象のみ（stop も同様）。分割時に両方を操作する場合は各画面に個別に要求する。個別指定はチェックに依存せず、チェックを変更しない。RP、GBT は対象外。
```bash
./sts_voltage_ctl.py -w 1 status
./sts_voltage_ctl.py -w 1 hv up all
./sts_voltage_ctl.py -w 1 hv down all
./sts_voltage_ctl.py -w 1 hv stop all
./sts_voltage_ctl.py -w 1 lv on all
./sts_voltage_ctl.py -w 1 lv off all
./sts_voltage_ctl.py -w 1 hv on 104
./sts_voltage_ctl.py -w 1 hv off 104
./sts_voltage_ctl.py -w 1 hv stop 104
./sts_voltage_ctl.py -w 1 lv on 104 P
./sts_voltage_ctl.py -w 1 lv off 104 N
./sts_voltage_ctl.py -w 2 lv on 206 PN
```

実行要求には --apply を付ける。例は ./sts_voltage_ctl.py -w 1 --apply lv on 104 P 。再起動後の外部操作では LV・HV ともに --apply で Yes/No を表示せず実行する。GUI ボタンの確認は従来どおり。実行中の書き込みステップは終了まで待つ。対象を含む外部 HV 要求が実行待ちなら、その要求全体も取り消す。チェックを外したモジュールの停止には個別指定を使う。

HV は常に P/N 同時。on/up は 75 V まで 5 V 刻み、15 秒間隔。off/down は 0 V まで 10 V 刻み、10 秒間隔。直近の読取が古い場合、P/N 設定値不一致、スイッチと設定値の不整合等では要求を拒否する。LV は P/N/PN を指定し各側の 1.8 V と 1.2 V を操作する。

JSON 応答の queued は実行待ち。旧 GUI から awaiting_GUI が返ったら確認待ちなので再送しない。status の last_request、ramps、ramp_results、lv_busy、lv_result、sample_age_s と channels（電流は A）で追跡する。dispatched は処理開始、writes complete は書き込み完了。実測値と異常は別途確認する。通信失敗時も再送前に状態を確認する。HV 安定時の絶対電流が 15 µA 超なら警告、20 µA 超なら Ramp 停止と警告を行う。これは運用者の監視が必要。LV 異常時は再投入しない。

オフライン試験は python3 -B check_voltage_ctl.py を引数なし、1、2 で実行。テスト専用ソケットと模擬書き込みを使用。

## チェック状態の照合・反映・保存

電圧管理 GUI を更新後に再起動する。下部の「checkbox」欄は表示中のモジュールだけが対象。全体版では10台、分割版では窓1が6台、窓2が4台。HV は P/N 共通、P と N は各側の LV。いずれの機能も電源への書き込みは行わない。チェックの変更は次の All 操作（HV stop を含む）の対象に影響する。

- 「Default CSVと照合」は毎回 checkbox_defaults.csv を読み直し、一致または差分（現在 → CSV、1 はチェックあり）を表示する。
- 「Default CSVを反映」は同ファイルを読み直してチェックを変更する。未チェックへの変更も含む。ファイル欠損、表示モジュールの行不足、重複、形式エラー、電源操作中の場合は反映しない。
- 「名前を付けて保存…」は未チェックも含め sensor,HV,P,N 形式で保存する。分割版の保存内容には別窓の行を含めない。共通の checkbox_defaults.csv を更新する場合は全体版で保存し、上書き確認を行う。

CLI の例（分割版2）。--apply を省略すると反映・保存はプレビューとなる。保存先は CLI 実行側のパスで、既存ファイルには上書きしない。
```bash
./sts_voltage_ctl.py -w 2 checks check
./sts_voltage_ctl.py -w 2 --apply checks save "before load 2.csv"
./sts_voltage_ctl.py -w 2 --apply checks load
```
照合結果の matches は一致の有無、differences は項目別の差分。反映後の differences には変更した項目が入る。

### SNMP 読み取りの共有

同一ホスト・ユーザー・電源 IP の GUI で読み取り担当を 1 つにする。
読み取りには Net-SNMP の `snmpbulkwalk -Cr20`（SNMP v2c）を使う。
各項目を最大 20 件ずつ取得する。チャンネル間や項目間で測定時刻は異なり得る。
切り替え後は両窓の status で sample_reader が `snmpbulkwalk -Cr20` であることを確認する。
担当は /run/user/<uid>/sts-readings-<IP>.lock を flock し、全項目を順に取得して
同じ場所の .json を一括置換する。取得後 1 秒待って繰り返す。
担当終了時は残った GUI が引き継ぐ。書き込みの排他や自動停止の機能は増えない。
導入時は操作・Ramp の終了後、旧 GUI を全て再起動する。両窓の status で
sample_pid が一致し、sample_time_unix が更新されること、チェック状態を確認する。

- status と HV グラフは追加の SNMP 通信を行わない。電流は status では A、グラフでは µA。
  グラフは最新の有効な点を 0 秒とし、同じ取得結果を重ねて描かない。
- sample_time_unix は一連の取得の開始時刻。各項目の実測時刻にはずれがある。
  sample_duration_s は取得所要秒数。sample_age_s は開始からの経過秒数。
  10 秒超または未取得の場合は sample_fresh が false になり、測定値は null になる。
- sample_ok は新しく電源全体の取得に欠損・エラーがない場合に true。
  電源状態の良否は別途確認する。sample_errors は項目別の失敗理由、
  sample_missing は項目別の欠測チャンネル。未使用の 000 と HV の
  outputUserConfig・outputSupervisionMaxTerminalVoltage は欠測集計から除外する。
  欠測は前回値で補わない。channels の outputStatus は BITS の文字列。
- 通信なしで確認するには python3 -B check_voltage_cache.py と
  python3 -B check_voltage_ctl.py（引数なし、1、2）を実行する。

### Ramp 後の Plot を閉じる

```bash
./sts_voltage_ctl.py -w 1 plot close all
./sts_voltage_ctl.py -w 1 --apply plot close all
./sts_voltage_ctl.py -w 2 --apply plot close 207
```

最初の例は対象確認のみ。status の plots_ready には OK が出た完了・中断画面が並ぶ。
--apply で同じ OK ボタンを実行し、中断時は関連する通知も閉じる。
all は指定窓内の全対象に適用し、チェック状態は問わない。同じモジュールの過去の
結果が複数残っていればすべて閉じる。Ramp 中のグラフ、完了直後の OK 表示待ち、
単独の電流グラフ、エラー画面は残る。closed は処理した OK の数。対象がなければ
state は nothing_to_close。電源操作や Ramp 停止は行わない。
