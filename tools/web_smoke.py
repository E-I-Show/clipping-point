"""ブラウザ版の煙テスト。出荷するHTMLそのものを、ヘッドレスのChromiumで開く。

  python3 tools/web_smoke.py [--only shipped|probe|script|gamepad|storage_blocked|drive|replay|play|tab|swipe|options|r_stick] [--ticks N] [--timeout 秒]

開くのは、この道具が tools/export.py を回して作らせた dist/clipping_point.html そのもの（同じバイト列）。
煙テスト用に作り直したHTMLは開かない。ランタイムへの要求は、ランタイムの写し（.cache/pyxel_web/mirror/）へ差し替える。
筋書きは12本。回す順（run_scenarios()）：
  1. 処理時間と回数の線を見る3本（TIMED。probe、drive、replay）を、ほかと重ねずに、1本ずつ
  2. 線を見ない9本を、同時に2本ずつ（budgets の web_side_by_side）
  3. 毎秒の回数か、処理時間だけが外れた筋書きの、測り直し（ほかの筋書きを全部済ませてから、1本ずつ。環境の遅れは、同じ1分ほどの間に固まるので、
     間を空ける）
最後の1行の並びは、回した順によらず、SCENARIOS の順。どの筋書きでも、直読みの警告（cp_app/input_web.py の WARN_MARK の付いたコンソールの行）が0件であることを見る。
  shipped  何も渡さずに開く。見るもの：Pythonの例外が無い、エラー表示が無い、読み込みの失敗が無い、
           ランタイムの写しの外への要求が無い、開始のクリックの後の決めた秒数で、タイトルが出ている（背景と違う画素の数が、道具が、デスクトップ版の
           巡回の口で描いたタイトルの絵（見本データの、ふつうの値。知らせは無い）の画素の数の、拡大の分（9倍）と同じ。ほかの画面、知らせの出たタイトル、
           3Dの絵では、数が違う）。ふつうの起動の、走行の3Dの絵は、play で見る。
           保存：終わりの localStorage を、ブラウザの実行役に読ませ、このアプリの鍵（頭が clippingpoint/）が1つも無いことを見る。
           ふつうの起動は、何も操作しなければ、localStorage に何も残さない（試し書きの鍵は消えている。保存の往復は、
           検証の口のときだけ回す。設定は、読むだけで書かない）。読めていなければ、何も見ずに通さない。
  probe    ページを開く前に差し込むスクリプトで、回すtick数（window.CP_PROBE）を置いて開く。
           アプリがコンソールへ出す結果の1行と完了の合図を待つ。見るもの：上に加えて、回したtick、
           入力の出どころが入力アダプタで、入力アダプタと直読みを呼んだ回数が回したtickと同じ（時間の線が、入力を読んだ更新の値であること）、
           世界の要約がデスクトップ版と合う（項目ごとの比べ方。下の「世界の要約の突き合わせ」）、
           アプリの間引きの判断（下の「毎秒の回数の判定」）、更新と実描画の毎秒の回数、更新1回と実描画1回の時間（95%点）、
           ブラウザ版であること（sys.platform が emscripten）、Pythonの版。線は tools/budgets.json。
           保存：保存先の名が localstorage、保存の往復が通っている（知らせの1行は、見ない。走行の画面は、知らせを持たないので、いつも空。知らせが
           無いことは、shipped のタイトルの画素の数で見る）。道具が、ブラウザの localStorage の
           往復の鍵（clippingpoint/selfcheck.settings と clippingpoint/selfcheck.controls）の値を自分で読み（ブラウザの実行役が、結果に入れる）、
           base64 と封筒を開けて、往復の見本と比べる。ふつうの保存（名前空間 main）の鍵が、できていないことも見る。
           定義データ：結果の data の、表ごとの件数が、道具が定義データのファイルを自分で読んで数えた件数と同じ、警告が0件、
           試験用データを重ねていない（null）、設定を読んだ保存の口の名前空間が main。数え方と確かめは tools/data_reference.py。
           3Dの絵：結果の scene（アプリが、結果を出す直前に、判定用の実描画で数えた値）の確かめ9つ（view、backdrop、scene3d、mirror、palette、
           scene_same、back_ink、back_live、car_paint。判定の関数は tools/scene_reference.py。道具 run と同じ）と、場面の車とコースの id が、世界の
           ものと同じこと（scene_ids）。何も押さないので、車は、スタート位置のまま。
  script   window.CP_PROBE に、回すtick数、道具の台本（tools/input_script_smoke.json）、入力の跡の件数の上限を置いて開く。
           見るもの：ブラウザ版であること、回したtick、入力の出どころが台本で、入力アダプタも直読みも呼んでいない、
           世界の要約がデスクトップ版（同じ台本を渡して回した）と合い、参照（tools/input_reference.py の flow_reference。画面の状態を通す）とも合う
           （項目ごとの比べ方）、入力の跡が打ち切られていない、入力の跡が、台本を入力フレームへ直して量子化した列と、全tickで同じ。
           台本は、10個のボタンの全部を押すので、途中で視点がバンパーになり、ポーズが開き、コース中央へ戻して、走行へ戻る。終わりの画面、世界を
           進めなかった更新の数、世界のtick、戻した回数、視点を、道具の側に書いた数（SCRIPT_END）でも見る（ポーズが、世界を止めること）。
           3Dの絵は、見ない。
           デスクトップ版は、同じ台本で2度回し、2回の世界の要約が、完全に同じことも見る（確かめの名は sim_repeat。同じ環境の中では、
           同じ入力から、同じ結果が出る。世界が、実時間や標準の乱数を読むと、ここで落ちる。段1 区切り6までは、ブラウザ版を2度開いていた）。
  gamepad  偽のコントローラー（tools/web/fake_gamepad.js）を差し込んで開く。台本は渡さない。予定と、判定に使う値は PAD_STAGES。
           見るもの：ブラウザ版であること、回したtick、入力の出どころが入力アダプタで、入力アダプタと直読みを呼んだ回数が回したtickと同じ、
           偽のコントローラーが予定の区間を境目のtickで通った、入力の跡が打ち切られていない、
           入力の跡から計算し直した入力の要約値が世界の要約と同じ（アプリが読んだ入力フレームが、そのまま世界へ渡っている）、
           予定の区間ごとに、頭の判定しないtickを除いた全tickで、入力の跡から戻した値が PAD_STAGES のとおり、押した瞬間の立ち方。
  storage_blocked  差し込むスクリプト（tools/web/block_storage.js）で、localStorage に触れると例外になるようにして開く。
           開始の指定を渡さないので、タイトルのまま終わる。見るもの：ブラウザ版であること、回したtick、入力の出どころ、終わりの画面がタイトルで、
           世界が無いこと、保存先の名が memory（試し書きが通らず、切り替えた）、
           知らせの1行が、メモリへ切り替えた文と同じ（空でない）、メモリの上での保存の往復が通っている。
  drive    走行の場面（アプリが走るコース）。window.CP_PROBE に、運転役の台本（指紋の筋書き akane_2400 の、頭の947 tick。シロガネ、
           アカネ・ショート。tools/scripted.py が、その場で作る）と、慣らしを置いて開く。入力の跡は、取らない。見るもの：ブラウザ版であること、
           回したtick、入力の出どころが台本、世界の要約がデスクトップ版（同じ台本を渡して回した）と合い、参照とも合う（項目ごとの比べ方）、
           走行の下限（切った長さ用。DRIVE_FLOORS）、アプリの間引きの判断、更新と実描画の毎秒の回数、更新1回と実描画1回の時間（95%点）、
           3Dの絵の確かめ9つと scene_ids（車が、T2の入口まで走った所。向きは約−1.36 rad、z は約−144 m。向きの符号の誤りと、反転の付け忘れを拾う）。
           画面の絵は out/web_smoke/drive.png（目で見る）。
  replay   リプレイの場面。window.CP_PROBE に、drive と同じ組の頭の900 tick に、ポーズ → FINISH → REPLAY → 等速の再生 → HUDを出す → 等速の再生、を続けた台本
           （replay_script()）と、慣らしを置いて開く。見るもの：ブラウザ版であること、回したtick、入力の出どころが台本、終わりの画面がリプレイで、世界が無いこと、
           開いているリプレイの要約（結果の replay）が、デスクトップ版（同じ台本を渡して回した）と同じ（回分の数、再生位置、速さ、止まっていない、カメラ、HUD、
           車、コースは完全一致、車の位置と、前へ動いた距離は許容差つき。回分のバイト列の要約値 content_crc は、比べない）で、道具の側に書いた数（REPLAY_END）
           とも同じ、等速で進んだ再生のtick（結果の replay_ticks。REPLAY_TICKS）、録った走りの車が、実際に走っている（前へ動いた距離の下限）、
           アプリの間引きの判断、更新と実描画の毎秒の回数、リプレイの画面の間の、更新1回と実描画1回の時間（95%点）、
           3Dの絵の確かめ9つと scene_ids（場面の車とコースが、再生しているものと同じ。カメラは、開いたときの後方追従のまま）。
           画面の絵は out/web_smoke/replay.png（目で見る）。
  play     何も渡さずに開き、実物のキーで、タイトル → 選択（車を2つ右）→ 走行と進め、アクセルを数秒踏み、終えて、走った分を観返して、抜ける（手の並びは
           PLAY_STEPS）。ふつうの起動（検証の口が無い）で、キーから走行とリプレイまで進む、ただ1つの筋書き。見るもの：shipped と同じ、エラーと要求、アプリが
           始まっていること。途中で撮る10枚（タイトル、選択を開いた直後、右のキーを1度押すたび、踏む前の走行、踏んだ後の走行、F2 を押した後、観返している間の
           2枚、抜けた後）が、全部撮れている。右のキーを
           1度押すたびに、選択の画面の、車の行の字（PLAY_REGIONS の car）が替わっている（確かめの名は picked。1度の取りこぼしも、通さない）。
           踏んだ後の絵の、色の数が下限以上（3Dの絵が載っている）。
           踏む前と後の2枚の、画面の左の帯（PLAY_REGIONS の side。3Dの絵だけが写り、ポーズの囲みが掛からない所）の違う画素が、下限以上
           （車が進んでいる）。空の帯（sky。走っても変わらず、ポーズの囲みが掛かる所）の違う画素が、上限以下（ポーズが、重なったまま終わっていない）。
           続けて F2 を押して、HUDを、開発用の表示 debug に差し替える。その前と後の2枚の、HUDのタイムの囲みの中（panel）の違う画素が、下限以上
           （確かめの名は debug。アプリが debug を作って描く道を、実物で通すのは、ここだけ。例外が出れば、エラー表示で落ちる）。
           HUDへ戻し、ポーズ → FINISH → REPLAY と進める。観返している間の2枚の、色の数が、どちらも下限以上（replay_colors）で、2枚の左の帯（side）の違う画素が、
           下限以上（replay_moved）。X で抜けた後の絵の、色の数が、上限以下（replay_left。3Dの絵が残っていないことだけを見る。
           リザルトへ戻ったことは、tests/test_replay_screen.py が見る）。
           絵は out/web_smoke/play_title.png、play_select_1.png〜play_select_3.png、play_start.png、play_race.png、play_debug.png、play_replay_1.png、
           play_replay_2.png、play_result.png（目で見る）。
           保存は、見ない。
  tab      走行中に、タブが隠れて、戻る。window.CP_PROBE に、アクセルを踏み続ける台本を置き、出音の大きさを控えるスクリプト（tools/web/capture_audio.js）と、
           隠れた形を作るスクリプト（tools/web/hide_tab.js。hidden を差し替え、合図を2つ投げ、画面の更新を 0.5 秒止めて、戻す）を差し込んで開く。
           見るもの：ブラウザ版であること、回したtick、入力の出どころが台本、隠している間に更新が進んでいない（隠れた形を作れている）、世界が、隠れた時のtickで
           止まり、終わりの画面がポーズ（戻っても、勝手に再開しない）、2つの合図のどちらでも音を止めた、隠れている間（止めた直後の 0.3 秒を除く）が無音。
           隠れる前の音が録れていなければ、無音は何も示さないので、2（incomplete=tab.no_sound_recorded）。
           本物のタブではない（ヘッドレスのブラウザでは、隠せない）。本物は、人の試走で見る。
  swipe    スマホの形（指で触れる端末、横向きの画面）で開く。Pyxelの画面上パッドが出る。走行中に、本物の指の出来事（ブラウザが作るもの）で、Aを押したまま、
           画面の左半分をなぞる（手の並びは swipe_steps()）。見るもの：舵のアナログ値が、動かした量のとおり（半分、行き過ぎ、戻し始めたらすぐ戻る、離すと0、
           別の所から逆へ）、十字の絵の上の指が、十字キーの押しとして届いていない（なぞる間、短くたたいた後、2本のうち1本を離した後）、アクセルの指が
           離れない、世界の入力の要約値が入力の跡と同じ、離した後の実舵角が0、右へ寄った、ポーズを開いた後は、なぞっても舵にならない、走行中だけ、
           十字の絵の代わりに、舵のガイドが、同じ所に出る。
           実機の指、端の扱い（前のページへ戻る、など）、手触りは、人の試走で見る。
  options  操作設定を替えて、保存が、次の起動に効く。1度目は、何も渡さずに開き、実物のキーで、タイトルから OPTIONS を開いて、扱いを DIGITAL へ切り替え、STEER SPEED と
           SFX VOLUME を1つずつ替えて閉じる（手の並びは OPTIONS_STEPS）。同じ文脈（localStorage が残る）で読み直し、2度目にだけ、window.CP_PROBE に、回す
           tick数と、決定を2度押す台本（tools/input_script_menu.json）を置いて、走行まで進める。開始の指定は、渡さない（渡すと、保存した操作設定を使わない）。
           見るもの：2度目の世界が使った走らせ方（結果の start）と、鳴らす側が使っている音量（結果の sfx_volume）が、替えた値（OPTIONS_WANT、
           OPTIONS_SFX_VOLUME。道具の側に書いた数）と同じ、2度目が走行で終わっている、保存先の名が localstorage で、保存の往復が通っている。
           1度目の終わりの localStorage の中身も、道具が自分で開けて見る（確かめの名は stored。書けていないのか、読んで使っていないのかを分けるため。
           それだけでは、合格にしない）。
  r_stick  開始の指定で、ペダルの割り当てを R-STICK にして開き、偽のコントローラーの右スティックを、上へ1、下へ1倒す（予定は STICK_STAGES。長さは
           budgets の web_stick_ の値）。見るもの：直読みを1度も呼んでいない（回数が0。割り当てが trigger のときだけの口）、予定の区間を境目のtickで
           通った、入力の跡で、上の区間はアクセルのアナログ値だけが、下の区間はブレーキのアナログ値だけが 1000、世界の入力の要約値が入力の跡と同じ、
           車の速さが、上で付き（最高速）、下で落ちた（最高速 − 終わりの速さ）、後退に入っていない。
script、gamepad、storage_blocked、tab、swipe、options、r_stick は、処理時間と回数の線を見ない（見るのは probe、drive、replay。この3本だけ、窓が小さい。
理由は TIMED_WINDOW の注）。慣らしは0。
開始の指定（車、コース、走らせ方）：probe、script、gamepad、drive、replay、tab、swipe、r_stick は、window.CP_PROBE の start で渡し、世界が実際に使った値（結果の
start）が、渡した値と同じことを見る（確かめの名は sim_ids。replay は、世界の無い画面で終わるので、車とコースを、開いているリプレイの要約で見る）。
options は、渡さずに、保存した値で走ることを、同じ確かめで見る。storage_blocked は、渡さずに開くので、世界が無く、見ない（アプリの既定を照らすのは、
デスクトップ版の手順 run-default。既定を作るのは、どちらの版でも、同じ cp_core の関数）。
shipped と play は、検証の口が無いので、見ない。
毎秒の回数の判定（probe、drive、replay。中身は tools/frame_rate.py）：
  コンテナのブラウザは、画面の更新を抜かすことがあり（環境の抜け）、その分だけ、実描画の回数が減る。アプリが draw() の呼び出しごとに残した
  値（結果の perf の cycles）から、アプリの間引きの判断が決まりと1回も違わないこと（gate_mismatch）、間引きへ渡した時刻が正しいこと
  （gate_clock）を見て、抜けを、環境の抜けと、アプリの抜けに分ける。
  毎秒の回数の線（更新59回、実描画29回）だけが外れ、判断の食い違いが無く、アプリの抜けが少なく、環境の抜けがあるときだけ、測り直す
  （1回目を合わせて web_rate_attempts_max 回まで。すぐには続けず、線を見ない筋書きを済ませてから。結果のファイルは <筋書き>_2.json など）。
  全部の確かめが合う回が、1回でもあれば合格。
  上限まで測っても、全部の線に届く回が無ければ、2（reason=slow_environment）。ほかの確かめ（処理時間のほか）が1つでも外れたら、その場で1。
処理時間の判定（更新1回と実描画1回の、95%点）：線だけが外れたら、毎秒の回数と同じ道で、合わせて同じ回数まで測り直す。環境の揺れは、
  遅くなる向きにしか効かないため（定義データの読み込みの時間を、最小で見るのと、同じ考え方）。2本のうち、どの回でも外れた線があれば、1（環境のせいとは、言い切れない）。
  replay の線は、リプレイの画面の間だけの値（結果の perf の by_screen）で見る。確かめの名は、同じ（timed_on()）。走行とメニューの混ざった全体の値は、出すだけ。
定義データの読み込みの時間（確かめの名は load.data_ms。結果の scene_stats の data_ms）：
  結果を出すページの全部（shipped と play のほか）の値を控え、最後に、いちばん小さい値が、budgets の web_data_ms_max 以内であることを見る。
  起動ごとに1度だけの値で、環境の揺れも、同時に開くことも、遅くなる向きにしか効かないため。どのページも線を超えていたら、ほかと重ねずに、
  短いページを開いて、測り足す（web_load_extra_pages 回まで。add_quiet_loads()）。最後の1行の data_ms_min= が最小、data_ms_all= が、
  結果が読めた順の全部。
毎秒の回数の、最後の1行：
  最後の1行の probe_attempts=、drive_attempts=、replay_attempts= は、測った回数。gate_mismatch=、env_skips=、app_skips=、rates=（更新:実描画の毎秒の回数）は、
  probe の、回ごとの値（回どうしは「/」で並べる）。測り直したときは、times=（更新1回:実描画1回の時間の95%点）も並べる。drive の値は、頭に drive_、replay の
  値は、頭に replay_ が付く。
世界の要約の突き合わせ（デスクトップ版とブラウザ版。probe の sim、script の sim と sim_reference、drive の sim と sim_reference の
5つとも、同じ関数 summary_check で比べる）：
  浮動小数の結果は、デスクトップ版とブラウザ版で一致しない前提。項目ごとの比べ方は、世界（cp_core/sim.py の SUMMARY_FIELDS）から引く。
  完全一致（tick、入力の要約値、種、乱数の流れの状態、車とコースの id、ギア、路面の種類、回数の項目、周の数と門）、
  許容差つき（位置、速度、ヨーレート、実舵角、回転数、横のずれ、走った距離、最高速、進行距離、ラップ。量子化の刻みで、tools/budgets.json の
  web_summary_tolerance まで）、折り返した差（向きと、コースに沿った距離。1周で折り返した差が、同じ許容差まで）。
  比べ方の表に無い項目が、要約にあれば、見ずに通さない（2。incomplete=<筋書き>.summary_field_without_rule）。
  最後の1行の probe_gap=、script_gap=、drive_gap= は、量子化する項目の、デスクトップ版との差の最大（許容差の余裕を見るための値）。
終了コード：0＝合格、1＝問題あり、2＝回り切れない（ランタイムの写しが無い・照合が合わない、node が無い、
ビルドできない、デスクトップ版の参照が取れない、道具の参照の世界を作れない、ブラウザの実行役の結果が無い、完了の合図が出ない、
台本が読めない、回すtick数が台本の合計より短い、偽のコントローラーの予定の区間に判定するtickが無い、
偽のコントローラーのスクリプトが読めない、保存先に触れると例外にするスクリプトが読めない、タブが隠れた形を作るスクリプトが読めない、
隠れた形を作れていない、隠れる前の音が録れていない、世界の要約に、比べ方の表に無い項目がある、
測り直しの上限まで測っても、環境の抜けで、毎秒の回数の線に届かない）。
2を合格にしない。
ページが返らない（Pythonが主スレッドを握ったまま。失敗の種類 unresponsive）は、1にする。
線の判定に使うのは、慣らし（頭の測らないtick）を除いた値。慣らしを入れた値は、最後の1行の with_warmup= に
「更新の毎秒の回数/実描画の毎秒の回数/更新1回のms/実描画1回のms」の順で出す（判定には使わない）。
最後の1行の drive_ の付いた値は、走行の場面の筋書きの値（判定には使わないものを含む）：drive_update_ms= と drive_render_ms= は
「平均/95%点/最大」、drive_cycles_over_tick= は、実描画のある周期が、1 tickの長さを超えた回数、drive_gap= は、デスクトップ版との差の最大、
drive_picture= は、判定用の3枚目の画素の要約値が、デスクトップ版の参照（同じ台本を、同じtick数で回したアプリ）と同じか（same か differs。
合否には、使わない）、drive_triangles= などは、場面の数と、起動にかかった時間（ms）。
replay_end= は、録った回分の数/再生位置/等速で進んだ再生のtick、replay_rolled= は、車が前へ動いた距離（mm）。replay_race_update_ms= と replay_race_render_ms= は、
走行の画面の間の、replay_replay_update_ms= と replay_replay_render_ms= は、リプレイの画面の間の、処理時間（平均/95%点/最大。リプレイを開いた更新の時間は、
リプレイの更新の最大に出る）。replay_whole_… は、全部の画面を混ぜた値。
最後の1行の script_changes= は、台本の筋書きの入力の跡の件数。pad_lag= は、偽のコントローラーの筋書きで、
見えるはずの値が、予定の区間の境目から何tick遅れて見えたかの最大（判定しないtick数の余裕を見るための値）。
tab_tick= は、隠れた時の更新の数、tab_sound= は、隠れる前の出音の大きさの平均、tab_hidden_peak= は、隠れている間の出音の山（どちらも、16ビットの値の単位）。
swipe_ticks= は、スワイプの舵の値を使った更新の数、swipe_last_step= は、最後の手を行った更新の数と、回す更新の数（余裕を見るための値）。
options_volume= は、読み直した後の音量、stick_top= と stick_slowed= は、右スティックで踏んだときの、最高速と、そこから落ちた速さ（mm/s）。
結果は out/web_smoke/ に書く。前回の結果は、回す前に消す。
言葉：偽のコントローラーの予定の、同じ値が続くひと続きは「予定の区間」と呼ぶ（番号を付けるときは「区間3」。1始まり）。
英語の名前（PAD_STAGES、PadStage、stage_ticks、判定の名 pad_stage_N、コンソールの行の stage=）は、この予定の区間のこと。
"""
import argparse
import base64
import dataclasses
import hashlib
import json
import math
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import data_reference
import fingerprint
import frame_rate
import input_reference
import scene_reference
import scripted
from _common import APP, DIST, FAIL, INCOMPLETE, OK, OUT, TOOLS, child_env, finish, load_budgets, run, show_tail

# fetch_runtime（ランタイムの写しの置き場と照合）と、cp_app の、pyxel を読み込まないモジュール（外から渡す値の名前、
# 結果の行の頭、直読みの警告の印、入力の跡の戻し方、保存先の名、localStorage での鍵の頭）を読む。
# 後ろに足す（標準ライブラリの名前を隠さないように）。
for extra_path in (str(TOOLS / "web"), str(APP)):
    if extra_path not in sys.path:
        sys.path.append(extra_path)

import fetch_runtime  # noqa: E402
from cp_app import input_touch, input_trace, input_web, storage_select, storage_web, web_bridge  # noqa: E402
from cp_app.input_pyxel import CROSS_BUTTONS  # noqa: E402
from cp_core import camera, controls, input_script, profile, storage  # noqa: E402
from cp_core.input_frame import BUTTONS, QUANTIZED_FIELDS, button_bits  # noqa: E402
from cp_core.options import PEDALS_R_STICK, PEDALS_TRIGGER  # noqa: E402

WORK = OUT / "web_smoke"
HTML = DIST / f"{APP.name}.html"
WEBRUN = TOOLS / "web" / "webrun.js"
FAKE_PAD_JS = TOOLS / "web" / "fake_gamepad.js"
BLOCK_STORAGE_JS = TOOLS / "web" / "block_storage.js"  # localStorage に触れると例外になるようにする、差し込むスクリプト
CAPTURE_AUDIO_JS = TOOLS / "web" / "capture_audio.js"  # 出音の大きさを控える、差し込むスクリプト
HIDE_TAB_JS = TOOLS / "web" / "hide_tab.js"  # タブが隠れた形を作る、差し込むスクリプト
SCENARIOS = ("shipped", "probe", "script", "gamepad", "storage_blocked", "drive", "replay", "play", "tab", "swipe", "options", "r_stick")
TIMED = ("probe", "drive", "replay")  # 処理時間と回数の線を見る筋書き。先に、ほかと重ねずに、1本ずつ回す
# 走行の場面の筋書き（drive）。アプリが走るコースの、指紋の筋書き（tools/fingerprint.py）の台本を、頭の DRIVE_TICKS で切って回す（全部を回すと
# 約32秒かかる）。切った長さ用の、走行の下限を、別に持つ。走る距離が違うので、指紋の筋書きの下限は、そのままでは掛からない。
DRIVE_SCENARIO = "akane_2400"
# 終わりのtickは、T2の入口まで走った所。向きと z が0から離れていて、向きの符号の誤りと、反転の付け忘れが、絵に出る。段1 区切り6で、絵の変わり方の
# 小さい所を選んだ（いまの確かめ back_live は、絵の変わり方に頼らないので、その縛りは無い）。グリップを上げたとき（2回目の試走の後）、同じ所に着く tick へ、
# 1,034 から替えた。
DRIVE_TICKS = 947
# 仮の値：およそ9割（いまの値：348.4 m、毎秒31.7 m。T2の入口）。指紋の筋書きの下限と、同じ時に置き直す。
DRIVE_FLOORS = (("odometer_mm", ">=", 316_000), ("top_speed_mm_s", ">=", 28_500), *fingerprint.NO_ACCIDENT)
DRIVE_SCRIPT_FILE = "drive_script.json"  # その筋書きの台本を、デスクトップ版へ渡すために書く、置き場（WORK）の中のファイルの名
# リプレイの場面の筋書き（replay）。走行の場面と同じ組の、頭の REPLAY_DRIVE_TICKS を走った後に、下の区間を続ける：ポーズ → 下を4回 → FINISH → リザルト → 下 → REPLAY
# → 等速で300 tick → HUDを出す → 等速のまま終わる。再生は、走った長さより短くする（端に着くと止まり、止まった絵の軽い更新が、測りに混ざる）。
REPLAY_DRIVE_TICKS = 900
REPLAY_SEGMENTS = (
    {"ticks": 3, "held": ["pause"]}, {"ticks": 7}, *({"ticks": 2, "held": ["down"]}, {"ticks": 4}) * 4, {"ticks": 3, "held": ["confirm"]}, {"ticks": 12},
    {"ticks": 2, "held": ["down"]}, {"ticks": 4}, {"ticks": 3, "held": ["confirm"]}, {"ticks": 297}, {"ticks": 3, "held": ["shift_up"]}, {"ticks": 307},
)
REPLAY_TICKS = 609  # 等速で進む、再生のtick。REPLAY を決めた更新では進まず、その次（決定の残りの2 tick）から、終わりまで
# 筋書きの終わりの、開いているリプレイの値（結果の replay）。デスクトップ版の同じ回とも照らすが、同じコードで作るので、数でも持つ。回分の数は、900 tick ÷ 3 ＋ 1。
# 再生位置は、REPLAY_TICKS × 4（1 tickに進む量）。区間を変えたら、数え直す。
REPLAY_END = {"count": 301, "pos": 2436, "end": 3600, "speed": 4, "paused": False, "camera": camera.CHASE, "hud": True}
# 結果の replay のうち、デスクトップ版と、許容差つきで比べる項目と、比べない項目（回分のバイト列の要約値。浮動小数の結果は、版で一致しない前提）。ほかは、完全一致。
REPLAY_NEAR, REPLAY_NOT_COMPARED = ("x_mm", "z_mm", "rolled_mm"), ("content_crc",)
REPLAY_SCRIPT_FILE = "replay_script.json"  # 台本を、デスクトップ版へ渡すために書く、置き場（WORK）の中のファイルの名
# 保存の往復が残す値の、localStorage での鍵の頭（clippingpoint/selfcheck.。後ろは settings と controls）と、ふつうの保存の鍵の頭（clippingpoint/main.）。
SELFCHECK_STORAGE_PREFIX = f"{storage_web.PREFIX}{profile.SELFCHECK_NAMESPACE}{storage.NAMESPACE_SEPARATOR}"
MAIN_STORAGE_PREFIX = f"{storage_web.PREFIX}{storage.DEFAULT_NAMESPACE}{storage.NAMESPACE_SEPARATOR}"
# 開始の指定（車、コース、走らせ方）。検証の口を通す筋書きは、これを渡して開く（drive は、指紋の筋書きの値、r_stick は、割り当てだけを替えた値）。渡さないのは、
# shipped、play、storage_blocked、options。
START = input_reference.tool_start()
# 筋書き script の終わりの値。参照も同じ Flow で作るので、数でも持つ（1つずつ動かして確かめた：tick 48 で視点がバンパーになり、56 でポーズが開き、73 で
# RETURN TO TRACK を選んで、走行へ戻る。進めなかった更新は、56〜73 の18回）。台本（tools/input_script_smoke.json）を変えたら、数え直す。
SCRIPT_END = {"screen": "race", "held_ticks": 18, "recoveries": 1, "view": camera.BUMPER}
CANVAS_SCALE = 3  # ブラウザの実行役が開くページの、画面の拡大（960×720。整数倍）。画素の数は、その2乗になる
# 処理時間と回数の線を見る筋書き（TIMED）だけは、窓を小さくして、拡大を2倍（640×480）にする。検証環境にはGPUが無く、拡大した絵を窓へ出す所まで、ブラウザが
# CPUで描く。その時間は窓の広さに比例し、アプリの処理時間には出ないのに、次の画面の更新を抜かす（段1 区切り11の実測。960×720では、実描画1回に約16 msで、
# 毎秒25.8〜28.5回。640×480では、同じHTML、同じ機械で、29.97回、抜け0回。何も描かない空のページは、960×720でも、抜け0回）。線は、変えない。
# 3Dの絵は、窓の大きさによらず320×240で描くので、アプリの重さは、同じだけ測りに入る。ふつうの大きさの窓での毎秒の回数は、GPUのある実機で見る（debug の PER SEC）。
TIMED_WINDOW = ("--window", "640x480")
# タイトルの画素の数の、デスクトップ版の絵の9倍との、許す差。実測は、0（97,380画素。段1 区切り7）。拡大は整数倍で、色も混ざらないので、0のまま置く。
TITLE_INK_TOLERANCE = 0
# 筋書き play の、手の並び（形は tools/web/webrun.js の --steps）。at は、開始のクリックからの時間（ms）。shot は、撮る絵の名（下の PLAY_SHOTS の順）。
# タイトルを待つ3.5秒と、キーを90 ms押して、次の手まで200 ms以上空ける形は、段1 区切り7の実測（配布物を、キーだけで、リザルトまで進めた）で、
# 取りこぼしが無かった値。撮るのに100〜200 msかかるので、撮った後の手は、200 ms以上空ける。踏む時間は2.5秒（z は、アクセルのキー。決定にも重なるが、
# 走行では、決定は使わない）。F2 は、走行の画面を、HUDから debug に差し替えるキー（もう1度で、戻る）。
# その後は、走った分を観返す。キーを90 ms押して、330 ms空ける形（2026-12-27 に、同じ道を手で通して、取りこぼしが無かった）。録るのは、走行へ入ってから
# （5.6秒）、ポーズを開くまで（10.5秒）の約4.9秒で、車が動き出すのは、約1.1秒から。観返す絵の2枚は、REPLAY を決めてから、約2.6秒と3.4秒（動いている所で、
# 端に着いて止まる前）。抜けるのも、端に着く前。
PLAY_STEPS = (
    {"at": 3500, "shot": "play_title"},
    {"at": 3750, "key": "Enter", "hold": 90},  # 選択へ
    {"at": 4150, "shot": "play_select_1"},
    {"at": 4400, "key": "ArrowRight", "hold": 90},  # 2台目
    {"at": 4750, "shot": "play_select_2"},
    {"at": 5000, "key": "ArrowRight", "hold": 90},  # 3台目（シロガネ）
    {"at": 5350, "shot": "play_select_3"},
    {"at": 5600, "key": "Enter", "hold": 90},  # 走行へ
    {"at": 6400, "shot": "play_start"},
    {"at": 6650, "key": "z", "hold": 2500},
    {"at": 9200, "shot": "play_race"},
    {"at": 9450, "key": "F2", "hold": 90},  # HUDの代わりに、debug を出す
    {"at": 9800, "shot": "play_debug"},
    {"at": 10050, "key": "F2", "hold": 90},  # HUDへ戻す
    {"at": 10470, "key": "Enter", "hold": 90},  # ポーズ
    *({"at": 10890 + 420 * index, "key": "ArrowDown", "hold": 90} for index in range(4)),  # FINISH まで
    {"at": 12570, "key": "Enter", "hold": 90},  # FINISH
    {"at": 12990, "key": "ArrowDown", "hold": 90},
    {"at": 13410, "key": "Enter", "hold": 90},  # REPLAY
    {"at": 16000, "shot": "play_replay_1"},
    {"at": 16800, "shot": "play_replay_2"},
    {"at": 17100, "key": "x", "hold": 90},  # 抜ける
    {"at": 17520, "shot": "play_result"},
)
PLAY_SHOTS = tuple(step["shot"] for step in PLAY_STEPS if "shot" in step)
PLAY_PICKED = ("play_select_2", "play_select_3")  # 右のキーを1度押すたびの絵。どちらも、1つ前の絵と、車の行が違うはず
PLAY_RACE, PLAY_DEBUG = "play_race", "play_debug"  # アクセルを踏んだ後の絵と、F2 を押した後の絵
PLAY_REPLAY, PLAY_RESULT = ("play_replay_1", "play_replay_2"), "play_result"  # 観返している間の2枚（続けて撮る）と、抜けた後の、リザルトの絵
# play の、1つ前の絵と比べる範囲。[x, y, 幅, 高さ]（画面の画素。ブラウザの実行役へは、拡大の分を掛けて渡す）。
# car は、選択の画面の、車の行の、車名（14字まで）と、何台目かの字（「2/4」など）が入る所。左の印（2台目から出る）と、ほかの行は、入らない。
# side と sky は、踏む前と後の絵で見る（side は、観返している間の2枚でも。再生の帯にも掛からない）。どちらも、HUDの4つの囲みが無い所。
# ポーズの囲みは x が96〜224、y が52〜169。逆向きの知らせ（WRONG WAY）は、sky に掛かる（前へ走る筋書きなので、出ないはず。出れば、違う画素が上限を超えて落ちる）。
# panel は、F2 の前と後の絵で見る。HUDのタイムの囲みの中（黒地に、時刻の大きい字）で、debug では、題の帯の中（紺の1色）。3Dの絵は、F2 が効かなくても
# 動く（車は、アクセルを離しても進み続ける）ので、暗い矩形を敷く所で見る。
PLAY_REGIONS = {"car": (124, 82, 88, 11), "side": (0, 44, 96, 126), "sky": (100, 53, 120, 19), "panel": (240, 2, 78, 10)}
# 筋書き tab。予定の値と、コンソールの行の頭の名は、hide_tab.js と同じ。
TAB_PLAN_NAME, TAB_MARK = "CP_HIDE_TAB", "CP_HIDDEN_TAB"
TAB_SIGNALS = 2  # hide_tab.js が、隠すときに投げる合図の数（visibilitychange と pagehide）。アプリは、どちらでも音を止める
TAB_TRACE_MAX = 10  # 入力の跡の件数の上限。跡は見ない（1以上で、アプリが tick の印を置く。hide_tab.js が、それを見る）
# 隠れてから、音の山を見始めるまで（ms）。止めた直後は、波の途中から0へ、約0.25秒かけて、ならされながら戻る（tools/budgets.json の audio_silent_peak_max の注）。
TAB_QUIET_FROM_MS = 300
TAB_QUIET_MIN = 3  # その後に、控えが、これだけは要る（1回が約23 ms。隠している 500 ms なら、8回ほど）
# 筋書き swipe。スマホの形の画面（幅、高さ。横向き）、画面上パッドの絵の大きさ（画面の長いほうに対する割合。Pyxelの pyxel.css の --min-width-ratio）、
# 見えているかを控える要素（十字の絵、舵のガイド）と、控える時の名（走行中、ポーズ）。
SWIPE_PHONE, PAD_SIZE_SHARE = (844, 390), 0.2
SWIPE_ELEMENTS, SWIPE_LOOKS = (input_touch.CROSS_ID, input_touch.GUIDE_ID), ("race", "pause")
SWIPE_GAS, SWIPE_LIFTED_AFTER = 1, 5  # アクセルの指の番号と、舵の指を離した手から、舵が0になっているかを見るまでの更新の数（次の手は、10より後）
# 筋書き options。1度目（何も渡さずに開く）に、押すキーの並び。タイトルで1つ下の OPTIONS を開き、CONTROL を DIGITAL へ、STEER SPEED を1つ右、SFX VOLUME を
# 1つ左、DRIFT CAM を OFF（1つ右）へ替えて、X（戻る）で閉じる。待つ長さと、押す長さ、間は、筋書き play の、取りこぼしが無かった形にそろえる（90 ms 押して、
# 次の手まで 200 ms 以上）。
OPTIONS_KEYS = (
    "ArrowDown", "Enter", "ArrowDown", "ArrowRight", "ArrowDown", "ArrowDown", "ArrowRight", *("ArrowDown",) * 5, "ArrowLeft",
    "ArrowDown", "ArrowDown", "ArrowRight", "x",
)
OPTIONS_FIRST_AT_MS, OPTIONS_KEY_STEP_MS, OPTIONS_KEY_HOLD_MS = 3500, 300, 90
OPTIONS_STEPS = tuple(
    {"at": OPTIONS_FIRST_AT_MS + OPTIONS_KEY_STEP_MS * index, "key": key, "hold": OPTIONS_KEY_HOLD_MS} for index, key in enumerate(OPTIONS_KEYS)
)
OPTIONS_WATCH_MS = OPTIONS_FIRST_AT_MS + OPTIONS_KEY_STEP_MS * len(OPTIONS_KEYS) + 300  # 1度目に見続ける長さ（最後のキーの後、閉じて、書き終わるまで）
# 2度目の世界が、使っているはずの値と、鳴らす側が使っているはずの音量。替えた分は、数で書く（デジタルの組の STEER SPEED が、既定の3から4、音量が8から7）。
OPTIONS_WANT = dataclasses.replace(
    input_reference.app_start(), options=dataclasses.replace(input_reference.app_start().options, digital_levels=(4, 4, 4, 3, 3, 3, 3, 3)),
)
OPTIONS_SFX_VOLUME = 7
# 1度目の終わりに、localStorage にあるはずの、このアプリの鍵の全部と、(形式バージョン, 本体のJSONを読んだ値)。
OPTIONS_STORED = {
    "settings": (2, {"sfx_volume": 7, "bgm_volume": 8, "transmission": "AT", "assist": True, "view": "chase", "race_serial": 0, "drift_camera": False}),
    "controls": (1, {"analog_levels": [3, 3, 3, 3, 2, 2, 3, 3], "digital_levels": [4, 4, 4, 3, 3, 3, 3, 3], "pedals": "trigger"}),
}
LOAD_TICKS = 10  # 読み込みの時間だけを測り足すページで、回すtick数（読み込みは、起動のときに済んでいる）
MIN_MEASURED_TICKS = 60  # 慣らしの後に測るtick数の下限。これより短いと、毎秒の回数が1回の揺れで線を外れる
PAD_PLAN_NAME = "CP_FAKE_PAD_PLAN"  # 偽のコントローラーの予定を置く、window の値の名前（fake_gamepad.js と同じ）
PAD_LOG = re.compile(r"CP_FAKE_PAD stage=(\d+) tick=(\d+)")  # 偽のコントローラーが、予定の区間へ入るたびにコンソールへ出す行
STANDARD, NOT_STANDARD = "standard", ""  # Gamepad API の mapping。標準の並びと、標準でない並び
# 左スティックを、先にわずかに動かしておく値。ブラウザ版のランタイム（SDL）は、接続の後の最初の軸の変化を、その軸の
# 始まりの値として覚えるだけで、Pyxelへは届けない（実測。試作も、値を動かす前に、軸を0.01にする手順を挟んでいた）。
# 0からいきなり −1 へ動かすだけだと、Pyxel経由の値は0のままになる。この値そのものは、Pyxel経由では見えない。
AXIS_NUDGE = 0.01


@dataclass(frozen=True)
class PadStage:
    """偽のコントローラーの予定の区間の1つと、その区間で見えるはずの値。"""

    name: str
    pad: object  # 区間の頭で、偽のコントローラーが見せる状態（fake_pad() の辞書）。None は未接続（コントローラーの枠が全部空）
    expect: dict  # 入力の跡から戻した値（QUANTIZED_FIELDS の名: 値）。書いていない名は0


def fake_pad(mapping: str, axes: tuple = (0, 0, 0, 0), buttons: dict | None = None) -> dict:
    """偽のコントローラーの状態。buttons は、0でないボタンの「番号: 値」（標準の並びで、6が左トリガー、7が右トリガー）。"""
    return {"mapping": mapping, "axes": list(axes), "buttons": {str(index): value for index, value in (buttons or {}).items()}}


# 偽のコントローラーの予定（区間1〜9）と、判定に使う値。ここ1か所に持つ。
# 予定の区間の長さと、区間の頭で判定しないtick数は tools/budgets.json。
# 接続するときは、全部0で接続し、値は次の区間で変える（試作と同じ手順）。
# expect は、この環境での実測を元に置いた。区間6と区間9（押したまま切断）は、Pyxel経由の値も全部0へ戻る。
# 区間8（標準でない並び）は、直読みをせず、Pyxel経由の2値のトリガーをデジタル値へ入れる。
PAD_STAGES = (
    PadStage("unplugged", None, {}),
    PadStage("standard", fake_pad(STANDARD), {}),
    PadStage("right_trigger_0.3", fake_pad(STANDARD, (AXIS_NUDGE, 0, 0, 0), {7: 0.3}), {"throttle_analog": 300}),
    PadStage("triggers_1.0_and_0.6", fake_pad(STANDARD, (AXIS_NUDGE, 0, 0, 0), {7: 1.0, 6: 0.6}), {"throttle_analog": 1000, "brake_analog": 600}),
    PadStage(
        # トリガーは0。左スティックを左いっぱい（軸0が −1）、Aボタン（ボタン0）、十字キーの上（ボタン12）。
        "stick_left_a_up",
        fake_pad(STANDARD, (-1.0, 0, 0, 0), {0: 1.0, 12: 1.0}),
        {"steer_analog": 1000, "throttle_digital": 1, "held": button_bits(("up", "confirm"))},
    ),
    PadStage("unplugged_while_held", None, {}),
    PadStage("not_standard", fake_pad(NOT_STANDARD), {}),
    PadStage("not_standard_triggers", fake_pad(NOT_STANDARD, buttons={6: 0.6, 7: 1.0}), {"throttle_digital": 1, "brake_digital": 1}),
    PadStage("unplugged_again", None, {}),
)
# 筋書き r_stick の、偽のコントローラーの予定。(区間, 長さの、budgets の鍵)。上の PAD_STAGES とは別に持つ（速さが付くまで踏むので、区間の長さが違う）。右スティックの
# 上下は、軸3（下が正）。先に、わずかに動かしておく（最初の変化は、Pyxelへ届かない。AXIS_NUDGE の注）。
# 未接続の区間からは、始めない。この割り当てでは、アプリが直読みを呼ばないので、コントローラーがつながるまで、だれも getGamepads を呼ばず、予定が進まない（実測）。
STICK_LEAD, STICK_UP, STICK_DOWN = "web_stick_lead_ticks", "web_stick_up_ticks", "web_stick_down_ticks"
STICK_STAGES = (
    (PadStage("standard", fake_pad(STANDARD), {}), STICK_LEAD),
    (PadStage("nudged", fake_pad(STANDARD, (0, 0, 0, AXIS_NUDGE)), {}), STICK_LEAD),
    (PadStage("stick_up", fake_pad(STANDARD, (0, 0, 0, -1.0)), {"throttle_analog": 1000}), STICK_UP),
    (PadStage("stick_down", fake_pad(STANDARD, (0, 0, 0, 1.0)), {"brake_analog": 1000}), STICK_DOWN),
)
STICK_START = dataclasses.replace(START, options=dataclasses.replace(START.options, pedals=PEDALS_R_STICK))  # 割り当てだけを、R-STICK にした、道具の走らせ方
PAD_QUIET_STAGES = (1, 2, 3)  # 区間2〜4（ここは0始まりの番号）。どのtickでも、押した瞬間は空
PAD_PRESS_STAGE = 4  # 区間5（ここは0始まりの番号）。頭の、判定しないtickの中の1 tickだけ、押した瞬間に PAD_PRESS_BUTTON が立つ
PAD_PRESS_BUTTON = "confirm"
PRESSED_AT = QUANTIZED_FIELDS.index("pressed")
NO_TRACE = "入力の跡が使えないので、見られない"
# tools/web/webrun.js が集める失敗の種類と、その読み方。並びは、最後の1行の failed= に出す順。
FAILURE_KINDS = {
    "no_start_prompt": "開始の表示が出ない（ランタイムが読み込めていない）",
    "unresponsive": "ページが返らない（Pythonが主スレッドを握ったまま、など）",
    "error_overlay": "Pyxelのエラー表示がある（Pythonの例外）",
    "fatal_error": "ランタイムが致命的なエラーを記した",
    "console_error": "コンソールにエラーの行がある",
    "page_error": "ページの中で、捕まえられなかった例外がある",
    "outside_mirror": "ランタイムの写しの外への要求がある",
    "not_in_mirror": "ランタイムの写しに無いファイルへの要求がある",
    "request_failed": "読み込みの失敗がある",
    "http_status": "400以上の応答がある",
}
TIMING_CHECKS = (*frame_rate.RATE_CHECKS, *frame_rate.TIME_CHECKS)  # 線の確かめの名。外れたのが、この中だけなら、測り直しの対象
SLOW_ENVIRONMENT = "slow_environment"  # 測り直しの上限まで測っても、環境が遅くて、全部の線に届く回が無い（回り切れない）


def is_number(value) -> bool:
    return type(value) in (int, float)


def page_checks(page: dict, html_sha256: str) -> list:
    """どの筋書きでも見ること。返すのは [(名前, 合っているか, 合わないときの文)]。"""
    failures = page.get("failures") or []
    checks = []
    for kind, text in FAILURE_KINDS.items():
        hits = [f for f in failures if f.get("kind") == kind]
        detail = str(hits[0].get("detail", "")).strip().splitlines()[-1:] if hits else []
        checks.append((kind, not hits, f"{text}（{len(hits)}件）：{' '.join(detail)[:300]}"))
    other = sorted({str(f.get("kind")) for f in failures} - set(FAILURE_KINDS))
    checks.append(("other_failure", not other, f"知らない種類の失敗がある：{other}"))
    checks.append(("html_bytes", page.get("htmlSha256") == html_sha256, "開いたHTMLが、export が作ったHTMLと同じバイト列でない"))
    # 直読みは、読めないときに例外を捕まえて「未接続」と同じ値を返す。読み方の誤りを、警告の行で拾う。
    warns = [str(c.get("text", "")) for c in page.get("console") or [] if input_web.WARN_MARK in str(c.get("text", ""))]
    checks.append(("input_warn", not warns, f"直読みの警告がある（{len(warns)}件）：{' '.join(warns[:1])[:300]}"))
    return checks


def judge_shipped(page: dict, html_sha256: str, title_ink: int) -> list:
    """何も渡さずに開く筋書きの確かめ。

    ふつうの起動（検証の口が無い）で、タイトルが出ること（title_ink）：背景（いちばん多い色）と違う画素の数が、title_ink（デスクトップ版の巡回の口で描いた、
    タイトルの絵の画素の数。1以上）の、拡大の分（CANVAS_SCALE の2乗）との差が、TITLE_INK_TOLERANCE 以内。1つ以上あること、だけを見る形では、
    別の画面が出ていても通る。
    """
    state = page.get("state") or {}
    canvas = page.get("canvas") or {}
    ink, want = canvas.get("ink"), title_ink * CANVAS_SCALE ** 2
    return page_checks(page, html_sha256) + [
        ("started", page.get("clickedAt") is not None and state.get("initialized") is True, "アプリが始まっていない"),
        (
            "title_ink", type(ink) is int and want > 0 and abs(ink - want) <= TITLE_INK_TOLERANCE,
            f"タイトルが出ていない（背景と違う画素が {ink}。{want} のはず。デスクトップ版のタイトルの絵の {title_ink} の {CANVAS_SCALE ** 2} 倍）",
        ),
        nothing_stored_check(page),
    ]


def changed_px(shot: dict, region: str):
    """途中の絵の、その範囲の、1つ前の絵と違う画素の数。数えていなければ None。"""
    changed = shot.get("changed")
    return changed.get(region) if isinstance(changed, dict) else None


def play_shots(page: dict) -> tuple:
    """筋書き play の、途中の絵。返すのは (絵の一覧, 右のキーを押すたびの、車の行の違う画素の数の一覧, アクセルを踏んだ後の絵, F2 を押した後の絵,
    観返している間の2枚の並び, 抜けた後の絵)。絵は、名で引く（並びの場所で引くと、後ろに手を足したときに、別の絵を見る）。無ければ、空の辞書。"""
    shots = [shot for shot in page.get("shots") or [] if isinstance(shot, dict)]
    by_name = {shot.get("name"): shot for shot in shots}
    return (
        shots, [changed_px(by_name.get(name, {}), "car") for name in PLAY_PICKED], by_name.get(PLAY_RACE, {}), by_name.get(PLAY_DEBUG, {}),
        [by_name.get(name, {}) for name in PLAY_REPLAY], by_name.get(PLAY_RESULT, {}),
    )


def judge_play(page: dict, html_sha256: str, budgets: dict) -> list:
    """何も渡さずに開き、キーで走行まで進んで、アクセルを踏み、F2 で debug へ替え、走った分を観返して、抜ける筋書きの確かめ。数えるのは、ブラウザの実行役
    （結果の shots。tools/web/webrun.js の頭の注）。絵が全部は撮れていなければ、残りの8つも、合格にしない。
    """
    shots, picked, race, debug, replays, left = play_shots(page)
    names = tuple(shot.get("name") for shot in shots)
    whole = names == PLAY_SHOTS
    colors, side, sky, panel = race.get("colors"), changed_px(race, "side"), changed_px(race, "sky"), changed_px(debug, "panel")
    colors_min, side_min, sky_max = budgets["web_play_colors_min"], budgets["web_play_moved_min_px"], budgets["web_play_sky_max_px"]
    panel_min = budgets["web_play_debug_min_px"]
    # 観返している間の2枚の色と、2枚目の、1枚目（すぐ前の絵）との違い。抜けた後の絵の色。
    watched, passed, menu = [shot.get("colors") for shot in replays], changed_px(replays[-1], "side"), left.get("colors")
    watched_min, passed_min, menu_max = budgets["web_play_replay_colors_min"], budgets["web_play_replay_moved_min_px"], budgets["web_play_result_colors_max"]
    # 車の行。右のキーを1度押すたびに、車名の字が替わる。範囲の半分より多く違えば、字ではなく、画面か、行の下に敷く帯が替わっている（車を選んだことにしない）。
    car_min, car_max = budgets["web_play_car_min_px"], PLAY_REGIONS["car"][2] * PLAY_REGIONS["car"][3] * CANVAS_SCALE ** 2 // 2
    return page_checks(page, html_sha256) + [
        ("started", page.get("clickedAt") is not None and (page.get("state") or {}).get("initialized") is True, "アプリが始まっていない"),
        ("shots", whole, f"途中の絵が、全部は撮れていない（{names}。{PLAY_SHOTS} のはず）"),
        (
            "picked", whole and all(type(car) is int and car_min <= car <= car_max for car in picked),
            f"右のキーを1度押すたびの、車の行の違う画素が {picked}（どちらも {car_min}〜{car_max} のはず）。キーが届いていないか、選択の画面が開いていない",
        ),
        ("colors", whole and type(colors) is int and colors >= colors_min, f"走行の絵の色が {colors} 色（{colors_min} 以上のはず）。3Dの絵が載っていないか、走行の画面まで進んでいない"),
        ("moved", whole and type(side) is int and side >= side_min, f"アクセルを踏む前と後で、左の帯の違う画素が {side}（{side_min} 以上のはず）。車が進んでいない"),
        ("no_overlay", whole and type(sky) is int and sky <= sky_max, f"アクセルを踏む前と後で、空の帯の違う画素が {sky}（{sky_max} 以下のはず）。ポーズが重なっているか、別の画面が出ている"),
        ("debug", whole and type(panel) is int and panel >= panel_min, f"F2 を押す前と後で、HUDのタイムの囲みの中の違う画素が {panel}（{panel_min} 以上のはず）。開発用の表示 debug に替わっていない"),
        (
            "replay_colors", whole and all(type(count) is int and count >= watched_min for count in watched),
            f"観返している間の絵の色が {watched} 色（どちらも {watched_min} 以上のはず）。リプレイが開いていないか、3Dの絵が載っていない",
        ),
        (
            "replay_moved", whole and type(passed) is int and passed >= passed_min,
            f"観返している間の2枚で、左の帯の違う画素が {passed}（{passed_min} 以上のはず）。再生が進んでいないか、キーが届かず、別の画面が出ている",
        ),
        ("replay_left", whole and type(menu) is int and menu <= menu_max, f"観返すのを抜けた後の絵の色が {menu} 色（{menu_max} 以下のはず）。リザルトへ戻らず、3Dの絵が残っている"),
    ]


def nothing_stored_check(page: dict) -> tuple:
    """ふつうの起動（何も渡さず、何も操作しない）の後の localStorage に、このアプリの鍵が1つも無いことの確かめ。読むのは、ブラウザの実行役。

    試し書きの鍵は消えていて、保存の往復の鍵（検証の口のときだけ回す）も、ふつうの保存の鍵も無いはず。
    ブラウザの実行役が読めていない（頼んでいない、触れると例外、読んだ鍵の頭が違う）ときは、何も見ずに通さない。
    """
    seen = page.get("localStorage") if isinstance(page.get("localStorage"), dict) else {}
    entries = seen.get("entries")
    if not isinstance(entries, dict) or seen.get("prefix") != storage_web.PREFIX:
        unread = f"ブラウザの実行役が、localStorage の、頭が {storage_web.PREFIX!r} の鍵を読めていない（読んだ頭 {seen.get('prefix')!r}、理由 {seen.get('error')!r}）"
        return "storage_empty", False, unread
    keys = sorted(str(key) for key in entries if str(key).startswith(storage_web.PREFIX))
    return (
        "storage_empty",
        not keys,
        f"何も操作していないのに、localStorage に、このアプリの鍵が残っている：{keys}（ふつうの起動は、試し書きの鍵を消し、保存の往復を回さず、設定を書かない）",
    )


def read_probe_result(page: dict):
    """コンソールの行から、アプリが出した結果を読む。返すのは (結果の辞書, 理由)。読めなければ結果は None。"""
    head = web_bridge.RESULT_MARK + " "
    lines = [c.get("text", "") for c in page.get("console") or [] if str(c.get("text", "")).startswith(head)]
    if page.get("untilAt") is None:
        return None, "no_done_signal"
    if len(lines) != 1:
        return None, "result_line_count"
    try:
        data = json.loads(lines[0][len(head):])
    except ValueError:
        data = None
    return (data, "") if isinstance(data, dict) else (None, "result_unreadable")


def summary_check(name: str, got, want, tolerance: int, periods: dict, label: str) -> tuple:
    """デスクトップ版とブラウザ版の、世界の要約の突き合わせ。返すのは (名前, 合っているか, 合わないときの文)。

    got は、ブラウザ版の世界の要約。want は、比べる相手（デスクトップ版のアプリの要約か、道具の参照）。label は、相手の呼び名。
    比べ方は、項目ごと（tools/input_reference.py の summary_differences。完全一致、許容差つき、折り返した差）。
    5つの突き合わせ（probe の sim、script の sim と sim_reference、drive の sim と sim_reference）は、どれも、この関数で比べる。
    相手が取れていない（None）、比べ方の表に無い項目がある、は合っていない（表に無い項目は、筋書きの側が、先に2にする）。
    """
    if want is None:
        return name, False, f"世界の要約を比べる相手（{label}）が、取れていない"
    try:
        lines = input_reference.summary_differences(got, want, tolerance, periods)
    except ValueError as exc:
        return name, False, f"世界の要約を、{label}と比べられない：{exc}"
    return name, not lines, f"世界の要約が{label}と違う（ブラウザ版 {got}、{label} {want}）：{'。'.join(lines)}"


def start_check(result: dict, want) -> tuple:
    """世界が実際に使った車、コース、走らせ方（結果の start）が、期待する値と同じか。want は、渡した開始の指定（options では、渡さずに、保存した値で走るはずの値）。"""
    problem = input_reference.start_problem(result, want)
    return "sim_ids", not problem, problem


def summary_fields_without_rule(*summaries) -> list:
    """世界の要約の項目のうち、比べ方の表（cp_core/sim.py）に無い名。あれば、筋書きは、見ずに通さず、回り切れない（2）にする。"""
    return input_reference.unknown_summary_fields(*summaries)


def scene_checks(result: dict, budgets: dict, car_id: str, want_palette, palette_why: str = "", source: str = "start") -> list:
    """3Dの絵の確かめ9つ（結果の scene。判定の関数は tools/scene_reference.py）と、場面の車とコースの id の確かめ（scene_ids）。probe、drive、replay が、
    同じ関数で見る。視点の期待は、いつも後方追従。car_id は、期待する車（渡した開始の指定のもの）。source は、場面の id を照らす、結果の値の名（世界なら
    start、リプレイなら replay）。

    want_palette は、道具が定義データのファイルを自分で読んだ32色（読めなかったら None。palette_why は、その理由）。車体の色も、ここで、道具が自分で読む。
    """
    return [
        *scene_reference.scene_checks(
            result, camera.CHASE, budgets, want_palette, f"（読めなかった：{palette_why}）" if palette_why else "",
            car=(car_id, scene_reference.expected_paints()[0]), stale_max=budgets[scene_reference.BUDGET_STALE],
        ),
        ("scene_ids", *scene_reference.check_scene_ids(result, source)),
    ]


def by_screen(result: dict, screen: str) -> dict:
    """結果の perf の by_screen の、画面 screen の間の、更新と実描画の回数と時間。無ければ、空の辞書。"""
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    screens = perf.get("by_screen") if isinstance(perf.get("by_screen"), dict) else {}
    return screens.get(screen) if isinstance(screens.get(screen), dict) else {}


def timed_on(result: dict, screen: str) -> dict:
    """処理時間の線で見る値（更新1回と実描画1回の95%点）を、画面 screen の間だけの値に差し替えた、結果の写し。その画面の値が無ければ None（測れていない）。

    確かめの名（update_ms_p95、render_ms_p95）は、変えない。毎秒の回数の判定（tools/frame_rate.py）は、決まった名の確かめだけが外れたときに、測り直すので、
    新しい名で足すと、環境の遅れだけで落ちる。差し替えた結果を、確かめ、測り直しの判断、値の並びの、全部に渡す（どれも、同じ値で見る）。
    """
    perf, seen = result.get("perf") if isinstance(result.get("perf"), dict) else {}, by_screen(result, screen)
    return {**result, "perf": {**perf, **{name: seen.get(name) for name in frame_rate.TIME_CHECKS}}}


def timing_checks(result: dict, budgets: dict) -> list:
    """アプリの間引きの判断、実描画の回数の一致、処理時間と回数の4本の線の確かめ。probe、drive、replay が、同じ関数で見る。線は tools/budgets.json。

    間引きの判断（gate_mismatch、gate_clock）は、tools/frame_rate.py が、アプリの残した cycles から見る。実描画の回数そのものに幅は置かない
    （環境の抜けで揺れる。アプリの判断が1回も違わず、毎秒の回数が線の上なら、回数は合っている）。
    """
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    whole = perf.get("with_warmup") if isinstance(perf.get("with_warmup"), dict) else {}
    reading = frame_rate.read(result)
    renders, timed_renders, measured_renders = result.get("renders"), whole.get("renders"), perf.get("renders")
    ups, rps = perf.get("updates_per_s"), perf.get("renders_per_s")
    update_ms, render_ms = perf.get("update_ms_p95"), perf.get("render_ms_p95")
    ups_min, rps_min = budgets["web_updates_per_s_min"], budgets["web_renders_per_s_min"]
    update_max, render_max = budgets["web_update_ms_p95_max"], budgets["web_render_ms_p95_max"]
    return [
        *frame_rate.gate_checks(reading, budgets),
        (
            # 時間を測る所が、実描画のたびに1度だけ呼ばれていること（数える所の付け間違いを拾う）。全部の回数と、慣らしを除いた回数の両方。
            "perf_renders",
            type(renders) is int and renders == timed_renders and type(measured_renders) is int and measured_renders == reading.renders,
            f"実描画の回数と、時間を測った回数が違う（全部で、実描画 {renders} 回、測った回数 {timed_renders} 回。"
            f"慣らしを除いて、実描画した呼び出し {reading.renders} 回、測った回数 {measured_renders} 回）",
        ),
        ("updates_per_s", is_number(ups) and ups >= ups_min, f"更新が毎秒 {ups} 回（{ups_min} 回以上のはず）"),
        ("renders_per_s", is_number(rps) and rps >= rps_min, f"実描画が毎秒 {rps} 回（{rps_min} 回以上のはず）"),
        ("update_ms_p95", is_number(update_ms) and update_ms <= update_max, f"更新1回が {update_ms} ms（95%点。{update_max} ms以内のはず）"),
        ("render_ms_p95", is_number(render_ms) and render_ms <= render_max, f"実描画1回が {render_ms} ms（95%点。{render_max} ms以内のはず）"),
    ]


def judge_probe(
    page: dict, html_sha256: str, result: dict, desktop_sim, ticks: int, warmup_ticks: int, budgets: dict, data_tables, data_why: str = "", periods=None,
    want_palette=None, palette_why: str = "",
) -> list:
    """回すtick数を渡して開く筋書きの確かめ。result は、アプリがコンソールへ出した結果。

    data_tables は、道具が定義データのファイルを自分で読んで数えた、表ごとの項目の数（数えられなかったら None。data_why は、その理由）。
    periods は、折り返して比べる項目の、1周の長さ（無ければ、道具の既定の世界から引く）。
    want_palette は、道具が定義データのファイルを自分で読んだ32色（読めなかったら None。合格にしない。palette_why は、その理由）。
    """
    periods = input_reference.summary_periods() if periods is None else periods
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    python = str(result.get("python", ""))
    return page_checks(page, html_sha256) + [
        ("platform", result.get("platform") == web_bridge.WEB_PLATFORM, f"ブラウザ版でない（sys.platform が {result.get('platform')!r}）"),
        ("python", python.startswith(fetch_runtime.WEB_PYTHON + "."), f"Pythonの版が {python!r}（{fetch_runtime.WEB_PYTHON} のはず）"),
        ("ticks", result.get("ticks") == ticks, f"回したtickが {result.get('ticks')}（{ticks} のはず）"),
        # 時間の線が、入力を読んだ更新の値であること。入力アダプタと直読みを呼ばない更新で測っても、ほかの確かめは通ってしまう。
        *source_checks(result, ticks, "adapter"),
        (
            "measured_ticks",
            perf.get("updates") == ticks - warmup_ticks,
            f"測ったtickが {perf.get('updates')}（慣らしの {warmup_ticks} を除いて {ticks - warmup_ticks} のはず）",
        ),
        start_check(result, START),
        summary_check("sim", result.get("sim"), desktop_sim, budgets["web_summary_tolerance"], periods, "デスクトップ版"),
        # 保存。アプリの申告（保存先の名、往復が通ったか）と、道具が自分で読んだ localStorage の値。
        *storage_checks(result, storage_select.BACKEND_WEB),
        *stored_value_checks(page),
        # 定義データ。ブラウザ版は、試験用データを重ねない（名は null、保存の名前空間は main）。
        *data_reference.data_checks(result, data_tables, None, f"（数えられなかった：{data_why}）" if data_why else ""),
        # 3Dの絵。何も押さないので、車は、スタート位置のまま（向きの符号の誤りを拾うのは、走行の場面の筋書き drive）。
        *scene_checks(result, budgets, START.car, want_palette, palette_why),
        *timing_checks(result, budgets),
    ]


def note_load(context: dict, page_name: str, result: dict) -> None:
    """開いたページの、定義データを読んで検査するのにかかった時間（結果の scene_stats の data_ms）を、context の loads に控える。

    結果が読めたページの全部で呼ぶ（筋書きの関数が、open_with_probe() の後に呼ぶ）。
    """
    stats = result.get("scene_stats") if isinstance(result.get("scene_stats"), dict) else {}
    context.setdefault("loads", {})[page_name] = stats.get("data_ms")


def load_time_check(loads: dict, budgets: dict) -> tuple:
    """定義データを読んで検査するのにかかった時間の、線の確かめ。loads は {ページの名: ms}（note_load() が控えたもの）。

    起動ごとに1度だけの値で、環境の揺れが大きい（同じ回の中で、98.7〜229.3 ms の実測）。揺れは、遅くなる向きにしか効かないので、開いたページの
    全部の、最小で見る。データか検査が重くなれば、どのページも遅くなり、最小も線を超える。1つでも測れていなければ、合格にしない。
    """
    data_max = budgets["web_data_ms_max"]
    ok = bool(loads) and all(is_number(value) for value in loads.values()) and min(loads.values()) <= data_max
    return "data_ms", ok, f"定義データの読み込みが、いちばん速いページでも遅いか、測れていないページがある（{loads} ms。最小が {data_max} ms以内のはず）"


def add_quiet_loads(args, budgets: dict, html_sha256: str, context: dict) -> None:
    """控えた読み込みの時間が、どれも線を超えていたら、ほかと重ねずに、短いページを開いて、測り足す（budgets の web_load_extra_pages まで。線の内になれば、止める）。

    見たいのは、データと検査の重さ。環境の揺れも、同時に開くことも、遅くなる向きにしか効かないので、静かに開いた1回が線の内なら、重くなっていない。
    本当に重くなっていれば、何度開いても、線を超える。測れていないページがあるときは、足さない（そのまま、不合格）。
    """
    data_max = budgets["web_data_ms_max"]
    for number in range(1, budgets["web_load_extra_pages"] + 1):
        loads = context.get("loads", {})
        if not loads or not all(is_number(value) for value in loads.values()) or min(loads.values()) <= data_max:
            return
        print(f"  web_smoke: [load] 読み込みの時間が、どのページも {data_max} ms を超えた（{loads}）。ほかと重ねずに、もう1度開いて測る")
        _, result, _, _ = open_with_probe(f"load_{number}", args.timeout, probe_script({"ticks": LOAD_TICKS}), html_sha256)
        if result is None:
            return
        note_load(context, f"load_{number}", result)


def judge_drive(
    page: dict, html_sha256: str, result: dict, desktop_sim, script, scenario, warmup_ticks: int, budgets: dict, periods=None,
    want_palette=None, palette_why: str = "",
) -> list:
    """走行の場面の筋書きの確かめ。result は、アプリがコンソールへ出した結果。

    script は、検査済みの、運転役の台本。scenario は、走行の場面の筋書き（drive_scenario()。回すtick数と、走行の下限を持つ）。
    desktop_sim は、同じ台本を渡したデスクトップ版の世界の要約。periods は、折り返して比べる項目の、1周の長さ（筋書きのコースのもの）。
    want_palette は、道具が定義データのファイルを自分で読んだ32色（読めなかったら None。合格にしない）。
    """
    periods = input_reference.summary_periods(scenario.start) if periods is None else periods
    ticks, tolerance = scenario.ticks, budgets["web_summary_tolerance"]
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    sim = result.get("sim")
    below = fingerprint.floor_problems(scenario, sim)
    return page_checks(page, html_sha256) + input_checks(result, ticks, "script") + [
        (
            "measured_ticks",
            perf.get("updates") == ticks - warmup_ticks,
            f"測ったtickが {perf.get('updates')}（慣らしの {warmup_ticks} を除いて {ticks - warmup_ticks} のはず）",
        ),
        start_check(result, scenario.start),
        summary_check("sim", sim, desktop_sim, tolerance, periods, "デスクトップ版"),
        summary_check("sim_reference", sim, input_reference.sim_summary(script, ticks, start=scenario.start), tolerance, periods, "参照"),
        # 走行の下限。車が、実際に走っていること（台本が渡っていない、世界へ届いていない、を拾う）。
        ("floor", not below, "。".join(below)),
        # 3Dの絵。車は、T2の入口まで走っている（向きが、0、±π/2、π のどれとも違い、z が0でない）。
        *scene_checks(result, budgets, scenario.start.car, want_palette, palette_why),
        *timing_checks(result, budgets),
    ]


def replay_differences(got, want, tolerance: int) -> list:
    """開いているリプレイの要約（結果の replay）の、ブラウザ版 got と、デスクトップ版 want の違いの、文の一覧（同じなら空）。辞書でなければ、違い。

    位置と、前へ動いた距離（REPLAY_NEAR）は、どちらも整数で、差が tolerance 以下。REPLAY_NOT_COMPARED は、両方にあることだけを見る。ほかは、値と型が同じ。
    片方にしか無い項目は、違い。
    """
    if not isinstance(got, dict) or not isinstance(want, dict):
        return [f"開いているリプレイの要約が、辞書でない（{type(got).__name__} と {type(want).__name__}）"]
    lines = []
    for name in sorted(set(got) | set(want)):
        a, b = got.get(name), want.get(name)
        if name not in got or name not in want:
            lines.append(f"{name}: 片方にしか無い（{a!r} と {b!r}）")
        elif name in REPLAY_NEAR:
            if not (type(a) is type(b) is int and abs(a - b) <= tolerance):
                lines.append(f"{name}: {a!r} と {b!r}（どちらも整数で、差が {tolerance} 以下のはず）")
        elif name not in REPLAY_NOT_COMPARED and (type(a) is not type(b) or a != b):
            lines.append(f"{name}: {a!r} と {b!r}（完全一致のはず）")
    return lines


def judge_replay(
    page: dict, html_sha256: str, result: dict, desktop_replay, start, ticks: int, warmup_ticks: int, budgets: dict, want_palette=None, palette_why: str = "",
) -> list:
    """リプレイの場面の筋書きの確かめ。result は、アプリがコンソールへ出した結果。

    desktop_replay は、同じ台本を渡したデスクトップ版の、開いているリプレイの要約。start は、渡した開始の指定、ticks は、回すtick数（台本の合計）。
    世界の無い画面で終わるので、世界の要約は無い。車が走ったことと、版の違いは、再生位置での車の位置と、前へ動いた距離で見る。
    処理時間の線は、リプレイの画面の間だけの値で見る（timed_on()。走行とメニューの混ざった、全体の95%点は、線にしない）。
    """
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    shown = result.get("replay") if isinstance(result.get("replay"), dict) else {}
    lines = replay_differences(result.get("replay"), desktop_replay, budgets["web_summary_tolerance"])
    want = {"car": start.car, "track": start.track, **REPLAY_END}
    wrong = [name for name, value in want.items() if type(shown.get(name)) is not type(value) or shown[name] != value]
    rolled, rolled_min, watched = shown.get("rolled_mm"), budgets["web_replay_rolled_min_mm"], by_screen(result, "replay").get("updates")
    return page_checks(page, html_sha256) + input_checks(result, ticks, "script") + [
        (
            "measured_ticks",
            perf.get("updates") == ticks - warmup_ticks,
            f"測ったtickが {perf.get('updates')}（慣らしの {warmup_ticks} を除いて {ticks - warmup_ticks} のはず）",
        ),
        ("screen", result.get("screen") == "replay", f"終わりの画面が {result.get('screen')!r}（'replay' のはず）"),
        (
            "no_world", all(name in result and result[name] is None for name in ("sim", "start", "recoveries")),
            f"リプレイで終わったのに、世界がある（世界の要約 {result.get('sim')!r}。sim、start、recoveries は、どれも null のはず）",
        ),
        ("replay", not lines, f"開いているリプレイの要約が、デスクトップ版と違う：{'。'.join(lines)}"),
        ("replay_end", not wrong, f"開いているリプレイの要約が {result.get('replay')!r}（道具の側の数は {want}。違う項目は {wrong}）"),
        (
            "replay_ticks", type(result.get("replay_ticks")) is int and result["replay_ticks"] == REPLAY_TICKS,
            f"再生の音の値を、鳴らす側へ渡した更新の数が {result.get('replay_ticks')!r}（{REPLAY_TICKS} のはず。等速で1 tick進んだ再生の更新だけ）",
        ),
        # 録った走りの車が、実際に走っていること（止まった車を観返しても、回分の数と再生位置は、同じになる）。
        ("rolled", type(rolled) is int and rolled >= rolled_min, f"終わりの再生位置までに、車が前へ動いた距離が {rolled!r} mm（{rolled_min} 以上のはず）"),
        *scene_checks(result, budgets, start.car, want_palette, palette_why, "replay"),
        # 画面ごとの分けが、合っていること。リプレイを開いた更新と、その後の全部が、リプレイに入る（線で見る値が、別の画面の値でないこと）。
        ("by_screen", watched == REPLAY_TICKS + 1, f"リプレイの画面の間の、時間を測った更新の数が {watched!r}（{REPLAY_TICKS + 1} のはず）"),
        *timing_checks(timed_on(result, "replay"), budgets),
    ]


def storage_checks(result: dict, backend: str) -> list:
    """保存についての、アプリの申告の確かめ。backend は、保存先の名（こうなっているはずの値）。"""
    saved = result.get("storage") if isinstance(result.get("storage"), dict) else {}
    return [
        ("storage_backend", saved.get("backend") == backend, f"保存先の名が {saved.get('backend')!r}（{backend!r} のはず）"),
        ("storage_ok", saved.get("ok") is True, f"保存の往復が通っていない（通ったか {saved.get('ok')!r}、理由 {saved.get('detail')!r}）"),
    ]


def read_stored_round_trip(entries) -> tuple:
    """ブラウザの localStorage の中身（{鍵: 値}）から、保存の往復が残した値を、道具が自分で読む。返すのは (合っているか, 合わないときの文)。

    見るのは、全部の鍵（設定と操作設定）。値は base64 の文字列。開けて、封筒を開けて、形式バージョンと本体を、往復の見本と比べる。
    """
    for key, sample in profile.SELFCHECK_SAMPLES:
        name = SELFCHECK_STORAGE_PREFIX + key.name
        value = entries.get(name) if isinstance(entries, dict) else None
        if not isinstance(value, str):
            return False, f"localStorage に、保存の往復の鍵（{name}）が無い"
        try:
            version, payload = storage.unwrap(base64.b64decode(value, validate=True))
        except (ValueError, storage.CorruptError) as exc:
            return False, f"localStorage の、保存の往復の値（{name}）が読めない（{type(exc).__name__}: {exc}）：{value[:80]!r}"
        if (version, payload) != (key.version, profile.encode(sample)):
            return False, f"localStorage の、保存の往復の値（{name}）が、往復の見本と違う（形式バージョン {version}、本体 {payload[:120]!r}）"
    return True, ""


def stored_value_checks(page: dict) -> list:
    """道具が、ブラウザの localStorage を自分で読んで照らす確かめ（アプリの申告だけに頼らない）。読むのは、ブラウザの実行役。"""
    seen = page.get("localStorage") if isinstance(page.get("localStorage"), dict) else {}
    entries = seen.get("entries")
    if not isinstance(entries, dict):
        unread = f"ブラウザの実行役が、localStorage を読めていない（{seen.get('error')!r}）"
        return [("storage_value", False, unread), ("storage_main", False, unread)]
    ok, message = read_stored_round_trip(entries)
    main_keys = sorted(str(key) for key in entries if str(key).startswith(MAIN_STORAGE_PREFIX))
    return [
        ("storage_value", ok, message),
        (
            "storage_main",
            not main_keys,
            f"ふつうの保存（名前空間 {storage.DEFAULT_NAMESPACE}）の鍵ができている：{main_keys}（保存の往復は、名前空間 {profile.SELFCHECK_NAMESPACE} で回す）",
        ),
    ]


def judge_storage_blocked(page: dict, html_sha256: str, result: dict, ticks: int) -> list:
    """localStorage に触れると例外になるようにして開く筋書きの確かめ。保存先は、メモリへ切り替わっているはず。

    開始の指定を渡さず、何も押さないので、タイトルのまま、世界は無い。知らせの1行は、描いたタイトルの、表示用の値から取った値（見るのは、この筋書きだけ）。
    """
    saved, notice = result.get("storage") if isinstance(result.get("storage"), dict) else {}, storage.NOTICE_MEMORY_FALLBACK
    return page_checks(page, html_sha256) + input_checks(result, ticks, "adapter") + [
        ("screen", result.get("screen") == "title", f"終わりの画面が {result.get('screen')!r}（'title' のはず）"),
        ("no_world", "sim" in result and result["sim"] is None, f"タイトルなのに、世界がある（世界の要約 {result.get('sim')!r}。null のはず）"),
        *storage_checks(result, storage_select.BACKEND_MEMORY),
        ("storage_notice", saved.get("notice") == notice, f"知らせの1行が {saved.get('notice')!r}（{notice!r} のはず。描いた画面の、表示用の値から取った値）"),
    ]


def source_checks(result: dict, ticks: int, source: str, pedals: str = PEDALS_TRIGGER) -> list:
    """入力の出どころと、読んだ回数の確かめ。source は "script" か "adapter"。回したtickの確かめ（ticks）の後ろに置く。

    入力アダプタと直読みは、台本なら呼ばない（0回）。入力アダプタから読むなら、1 tickに1度（回したtickと同じ）。ただし、直読みは、ペダルの割り当て
    （pedals）が trigger のときだけで、ほかの割り当てでは呼ばない（0回）。
    """
    adapter_reads, direct_reads = result.get("adapter_reads"), result.get("direct_reads")
    want_reads = ticks if source == "adapter" else 0
    want_direct = want_reads if pedals == PEDALS_TRIGGER else 0
    return [
        ("input_source", result.get("input_source") == source, f"入力の出どころが {result.get('input_source')!r}（{source!r} のはず）"),
        ("adapter_reads", adapter_reads == want_reads, f"入力アダプタを呼んだ回数が {adapter_reads}（{want_reads} のはず）"),
        ("direct_reads", direct_reads == want_direct, f"直読みを呼んだ回数が {direct_reads}（{want_direct} のはず）"),
    ]


def input_checks(result: dict, ticks: int, source: str, pedals: str = PEDALS_TRIGGER) -> list:
    """入力に関わる筋書き（script、gamepad など）で、どれでも見ること。source は "script" か "adapter"。pedals は、世界のペダルの割り当て。"""
    return [
        ("platform", result.get("platform") == web_bridge.WEB_PLATFORM, f"ブラウザ版でない（sys.platform が {result.get('platform')!r}）"),
        ("ticks", result.get("ticks") == ticks, f"回したtickが {result.get('ticks')}（{ticks} のはず）"),
        *source_checks(result, ticks, source, pedals),
    ]


def read_trace(result: dict, ticks: int) -> tuple:
    """結果の入力の跡を、tickごとの値の組の列に戻す。返すのは (列, 理由)。戻せなければ（打ち切り、形の違い）列は None。"""
    try:
        return input_trace.expand(result.get("inputs"), ticks), ""
    except ValueError as exc:
        return None, str(exc)


def first_difference(rows: list, want_rows: list):
    """2つの列が最初に違うtick。同じなら None。長さが違えば、短いほうの次のtick。"""
    for tick, (row, want) in enumerate(zip(rows, want_rows)):
        if row != want:
            return tick
    return None if len(rows) == len(want_rows) else min(len(rows), len(want_rows))


def repeat_check(sim, again_sim) -> tuple:
    """デスクトップ版を、同じ台本で、もう1度回したときの、世界の要約が、1回目と完全に同じことの確かめ（同じ環境の中では、同じ入力から、同じ結果）。"""
    same = isinstance(sim, dict) and isinstance(again_sim, dict) and sim == again_sim
    names = sorted(set(sim) | set(again_sim)) if isinstance(sim, dict) and isinstance(again_sim, dict) else []
    differing = [name for name in names if sim.get(name) != again_sim.get(name)]
    return (
        "sim_repeat", same,
        f"デスクトップ版で、同じ台本を、もう1度回した世界の要約が、1回目と違う（違う項目 {differing}。1回目 {sim}、2回目 {again_sim}）。"
        "世界が、入力のほか（実時間、標準の乱数、集合を回した順）を読んでいる",
    )


def script_end_checks(result: dict, ticks: int) -> list:
    """筋書き script の終わりの、画面の状態の確かめ。道具の側に書いた数（SCRIPT_END）と照らす。視点は、判定用の実描画が受けた視点の名（結果の scene の view）。"""
    scene, sim = (result.get(key) if isinstance(result.get(key), dict) else {} for key in ("scene", "sim"))
    seen = {**{key: result.get(key) for key in ("screen", "held_ticks", "recoveries")}, "view": scene.get("view")}
    want_tick = ticks - SCRIPT_END["held_ticks"]
    return [
        *(
            (f"end_{key}", type(seen[key]) is type(want) and seen[key] == want, f"台本の終わりの {key} が {seen[key]!r}（{want!r} のはず）")
            for key, want in SCRIPT_END.items()
        ),
        ("end_sim_tick", sim.get("tick") == want_tick, f"台本の終わりの、世界のtickが {sim.get('tick')!r}（{want_tick} のはず。ポーズの間は、進まない）"),
    ]


def judge_script(page: dict, html_sha256: str, result: dict, desktop_sim, script, ticks: int, tolerance: int, again_sim, periods=None) -> list:
    """台本を渡して開く筋書きの確かめ。script は検査済みの台本。desktop_sim は、同じ台本を渡したデスクトップ版の世界の要約。

    tolerance は、許容差つきの項目の、量子化の刻みで数えた差の上限。again_sim は、デスクトップ版を、同じ台本で、もう1度回したときの、世界の要約。
    periods は、折り返して比べる項目の、1周の長さ（無ければ、道具の既定の世界から引く）。
    参照は、画面の状態（アプリと同じ Flow）を通して作る（台本が、途中でポーズを開き、コース中央へ戻すため）。
    """
    periods = input_reference.summary_periods() if periods is None else periods
    want_sim, want_rows = input_reference.flow_reference(script, ticks, START)["sim"], input_reference.quantized_rows(script, ticks)
    rows, why = read_trace(result, ticks)
    bad_tick = None if rows is None else first_difference(rows, want_rows)
    detail = "" if rows is None or bad_tick is None else f"tick {bad_tick} が {rows[bad_tick]}（台本は {want_rows[bad_tick]}。並びは {QUANTIZED_FIELDS}）"
    sim = result.get("sim")
    return page_checks(page, html_sha256) + input_checks(result, ticks, "script") + [
        start_check(result, START),
        *script_end_checks(result, ticks),
        summary_check("sim", sim, desktop_sim, tolerance, periods, "デスクトップ版"),
        summary_check("sim_reference", sim, want_sim, tolerance, periods, "参照"),
        repeat_check(desktop_sim, again_sim),
        ("trace_complete", rows is not None, f"入力の跡が使えない（{why}）"),
        ("trace", rows is not None and bad_tick is None, f"入力の跡が台本と違う：{detail or '入力の跡が使えない'}"),
    ]


def pad_spans(lengths: list) -> list:
    """予定の区間の、並び。lengths は (区間, 長さ（tick）) の並び。返すのは [(区間, 始めのtick, 終わりのtick（入らない）), …]。"""
    spans, start = [], 0
    for stage, ticks in lengths:
        spans.append((stage, start, start + ticks))
        start += ticks
    return spans


def plan_of(spans: list) -> list:
    """偽のコントローラーへ渡す予定。形は tools/web/fake_gamepad.js の頭の注。"""
    return [{"until": end, "pad": stage.pad} for stage, _, end in spans]


def pad_plan(stage_ticks: int) -> list:
    """筋書き gamepad の予定。どの区間も、同じ長さ。"""
    return plan_of(gamepad_spans(stage_ticks))


def gamepad_spans(stage_ticks: int) -> list:
    return pad_spans([(stage, stage_ticks) for stage in PAD_STAGES])


def stick_spans(budgets: dict) -> list:
    """筋書き r_stick の予定。区間の長さは、budgets の値。"""
    return pad_spans([(stage, budgets[key]) for stage, key in STICK_STAGES])


def pad_ticks(stage_ticks: int) -> int:
    """偽のコントローラーの筋書きで回すtick数。予定の最後の区間の終わりまで。"""
    return stage_ticks * len(PAD_STAGES)


def pad_expected_row(stage: PadStage) -> tuple:
    unknown = sorted(set(stage.expect) - set(QUANTIZED_FIELDS))
    if unknown:
        raise ValueError(f"PAD_STAGES の {stage.name} に、知らない名がある：{unknown}")
    return tuple(stage.expect.get(name, 0) for name in QUANTIZED_FIELDS)


def read_pad_log(page: dict) -> list:
    """偽のコントローラーが予定の区間へ入った跡。[(区間の番号（1始まり）, そのときの tick の印), …]"""
    hits = (PAD_LOG.fullmatch(str(c.get("text", ""))) for c in page.get("console") or [])
    return [(int(hit.group(1)), int(hit.group(2))) for hit in hits if hit]


def pad_lag(rows: list, stage_ticks: int):
    """見えるはずの値が、予定の区間の境目から何tick遅れて見えたかの、全部の区間での最大。どこかの区間で1度も見えなければ None。

    押した瞬間は比べない（見えた最初のtickにだけ立つので、入れると、その区間がいつも1 tick遅れに見える）。
    """
    worst = 0
    for index, stage in enumerate(PAD_STAGES):
        want, start = pad_expected_row(stage)[:PRESSED_AT], index * stage_ticks
        seen = [offset for offset, row in enumerate(rows[start:start + stage_ticks]) if row[:PRESSED_AT] == want]
        if not seen:
            return None
        worst = max(worst, seen[0])
    return worst


def judge_pad(page: dict, html_sha256: str, result: dict, spans: list, settle_ticks: int, start) -> tuple:
    """偽のコントローラーを差し込んで開く筋書き（gamepad と r_stick）で、どちらでも見ること。返すのは (確かめ, 入力の跡（使えなければ None）)。

    spans は、予定の区間（pad_spans()）。settle_ticks は、予定の区間の頭で判定しないtick数。start は、渡した開始の指定。
    """
    ticks = spans[-1][2]
    rows, why = read_trace(result, ticks)
    no_trace = NO_TRACE
    want_log = [(index + 1, first) for index, (_, first, _) in enumerate(spans)]
    log = read_pad_log(page)
    # 世界の要約からは、tick と入力の要約値の2項目だけを比べる。要約の形を、ここで手で組まない
    # （Sim.summary() に項目が足されても、この確かめが落ちないように）。
    sim = result.get("sim")
    sim_tick, sim_digest = (sim.get("tick"), sim.get("input_digest")) if isinstance(sim, dict) else (None, None)
    want_digest = None if rows is None else input_reference.digest_of(rows)
    checks = page_checks(page, html_sha256) + input_checks(result, ticks, "adapter", start.options.pedals) + [
        start_check(result, start),
        ("pad_plan", log == want_log, f"偽のコントローラーが、予定の区間を境目のtickで通っていない（通った跡 {log}。tick の印が置かれていない、など）"),
        ("trace_complete", rows is not None, f"入力の跡が使えない（{why}）"),
        (
            "sim_from_trace",
            rows is not None and sim_tick == ticks and sim_digest == want_digest,
            (
                f"世界の要約の tick と入力の要約値が、入力の跡から計算し直した値と違う"
                f"（世界は tick {sim_tick}、入力の要約値 {sim_digest}。入力の跡からは tick {ticks}、入力の要約値 {want_digest}）"
            ) if rows is not None else no_trace,
        ),
    ]
    for index, (stage, first, end) in enumerate(spans):
        name = f"pad_stage_{index + 1}"
        if rows is None:
            checks.append((name, False, no_trace))
            continue
        want = pad_expected_row(stage)
        bad = [tick for tick in range(first + settle_ticks, end) if rows[tick] != want]
        seen = rows[bad[0]] if bad else want
        checks.append((
            name, not bad,
            f"区間{index + 1}（{stage.name}）の tick {bad[0] if bad else '-'} が {seen}（{want} のはず。並びは {QUANTIZED_FIELDS}。違うtickが {len(bad)} 個）",
        ))
    return checks, rows


def judge_gamepad(page: dict, html_sha256: str, result: dict, stage_ticks: int, settle_ticks: int) -> list:
    """偽のコントローラーを差し込んで開く筋書きの確かめ。settle_ticks は、予定の区間の頭で判定しないtick数。"""
    checks, rows = judge_pad(page, html_sha256, result, gamepad_spans(stage_ticks), settle_ticks, START)
    if rows is None:
        return checks + [("pad_pressed_quiet", False, NO_TRACE), ("pad_pressed_once", False, NO_TRACE)]
    quiet = [tick for index in PAD_QUIET_STAGES for tick in range(index * stage_ticks, (index + 1) * stage_ticks) if rows[tick][PRESSED_AT] != 0]
    press_start, bit = PAD_PRESS_STAGE * stage_ticks, 1 << BUTTONS.index(PAD_PRESS_BUTTON)
    presses = [tick for tick in range(press_start, press_start + stage_ticks) if rows[tick][PRESSED_AT] & bit]
    return checks + [
        ("pad_pressed_quiet", not quiet, f"区間2〜4で、押した瞬間が立っている（tick {quiet[:5]}）"),
        (
            "pad_pressed_once",
            len(presses) == 1 and presses[0] < press_start + settle_ticks,
            f"区間5で、押した瞬間の {PAD_PRESS_BUTTON} が立ったtickが {presses}（区間の頭の {settle_ticks} tickの中の、1 tickだけのはず）",
        ),
    ]


def stick_speeds(result: dict) -> tuple:
    """筋書き r_stick の、最高速と、そこから終わりまでに落ちた速さ（どちらも mm/s の整数）。要約から読めなければ (None, None)。"""
    sim = result.get("sim") if isinstance(result.get("sim"), dict) else {}
    values = [sim.get(name) for name in ("top_speed_mm_s", "vx_mm_s", "vz_mm_s")]
    if not all(type(value) is int for value in values):
        return None, None
    return values[0], values[0] - round(math.hypot(*values[1:]))


def judge_stick(page: dict, html_sha256: str, result: dict, budgets: dict) -> list:
    """割り当てを R-STICK にして、偽のコントローラーの右スティックを、上へ、下へ倒す筋書きの確かめ。

    入力の跡（上でアクセル、下でブレーキのアナログ値だけ）と、直読みを1度も呼んでいないこと（judge_pad）に、車の速さを足す：上へ倒す間に付き（最高速）、
    下へ倒す間に落ち（最高速 − 終わりの速さ）、止まって後退へ入っていない。
    """
    checks, _ = judge_pad(page, html_sha256, result, stick_spans(budgets), budgets["web_pad_settle_ticks"], STICK_START)
    top, slowed = stick_speeds(result)
    top_min, slowed_min = budgets["web_stick_top_speed_min_mm_s"], budgets["web_stick_slowed_min_mm_s"]
    reversed_count = (result.get("sim") or {}).get("reverse_count") if isinstance(result.get("sim"), dict) else None
    return checks + [
        ("speeds_up", top is not None and top >= top_min, f"右スティックを上へ倒したのに、最高速が {top} mm/s（{top_min} 以上のはず）"),
        ("slows_down", slowed is not None and slowed >= slowed_min, f"右スティックを下へ倒したのに、最高速から落ちた速さが {slowed} mm/s（{slowed_min} 以上のはず）"),
        ("no_reverse", type(reversed_count) is int and reversed_count == 0, f"後退に入った回数が {reversed_count!r}（0 のはず。止まる前に、終わる長さにする）"),
    ]


def options_words(menu_script: dict, ticks: int) -> list:
    """ブラウザの実行役へ渡す、筋書き options の引数。1度目は、キーの並びだけで、何も渡さない。2度目にだけ、検証の口を渡す。

    開始の指定は、渡さない（渡すと、その値で走り、保存した操作設定を使わない）。走行へは、決定を2度押す台本で進む。
    """
    return [
        "--steps", json.dumps(OPTIONS_STEPS), "--watch-ms", OPTIONS_WATCH_MS, "--local-storage", storage_web.PREFIX,
        "--reload-init-script", probe_script({"ticks": ticks, "script": menu_script}),
    ]


def read_app_storage(seen) -> tuple:
    """ブラウザの実行役が読んだ localStorage（{prefix, entries, error}）の、このアプリの鍵の全部を、道具が自分で開ける。返すのは ({鍵: (形式バージョン, 値)}, 理由)。

    鍵は、ふつうの保存の頭（clippingpoint/main.）を外した名（ほかの鍵は、そのまま）。読めなければ None。
    """
    entries = seen.get("entries") if isinstance(seen, dict) else None
    if not isinstance(entries, dict):
        return None, f"ブラウザの実行役が、localStorage を読めていない（{seen.get('error') if isinstance(seen, dict) else seen!r}）"
    opened = {}
    for key, value in entries.items():
        try:
            version, payload = storage.unwrap(base64.b64decode(value, validate=True))
            opened[str(key).removeprefix(MAIN_STORAGE_PREFIX)] = (version, json.loads(payload))
        except (ValueError, TypeError, storage.CorruptError) as exc:
            return None, f"localStorage の値（{key}）が読めない（{type(exc).__name__}: {exc}）"
    return opened, ""


def judge_options(page: dict, html_sha256: str, result: dict, ticks: int) -> list:
    """キーで操作設定を替えて閉じ、同じ文脈で読み直して、走行まで進める筋書きの確かめ。result は、2度目のアプリの結果。

    合格は、2度目の世界が使った値と、鳴らす側が使っている音量が、替えた値（道具の側に書いた数）と同じこと。localStorage の中身（1度目の終わり）は、書けていない
    のか、読んで使っていないのかを分けるために、別の確かめで見る（それだけでは、合格にしない）。
    """
    first = page.get("first") if isinstance(page.get("first"), dict) else {}
    stored, why = read_app_storage(first.get("localStorage"))
    held, sim = result.get("held_ticks"), result.get("sim") if isinstance(result.get("sim"), dict) else {}
    want_tick = ticks - input_reference.MENU_TICKS
    return page_checks(page, html_sha256) + input_checks(result, ticks, "script") + [
        (
            "first_started", first.get("clickedAt") is not None and (first.get("state") or {}).get("initialized") is True,
            "1度目（読み直す前）のアプリが始まっていない",
        ),
        ("stored", stored == OPTIONS_STORED, why or f"1度目の終わりの localStorage が {stored}（{OPTIONS_STORED} のはず。書けていないか、キーを取りこぼした）"),
        start_check(result, OPTIONS_WANT),
        (
            "sfx_volume", type(result.get("sfx_volume")) is int and result["sfx_volume"] == OPTIONS_SFX_VOLUME,
            f"読み直した後の、鳴らす側が使っている音量が {result.get('sfx_volume')!r}（{OPTIONS_SFX_VOLUME} のはず。保存した設定を、使っていない）",
        ),
        *storage_checks(result, storage_select.BACKEND_WEB),
        (
            "screen", result.get("screen") == "race" and held == input_reference.MENU_TICKS and sim.get("tick") == want_tick,
            f"2度目の終わりの画面が {result.get('screen')!r}、進めなかった更新が {held!r}、世界のtickが {sim.get('tick')!r}"
            f"（'race'、{input_reference.MENU_TICKS}、{want_tick} のはず）",
        ),
    ]


def probe_script(value: dict) -> str:
    """外から渡す値（window.CP_PROBE）を置く、差し込むスクリプトの1行。"""
    return f"window.{web_bridge.PROBE_NAME} = {json.dumps(value)};"


def pad_init_script(stage_ticks: int, trace_max: int) -> str:
    """筋書き gamepad で差し込むスクリプト。"""
    return fake_pad_script(gamepad_spans(stage_ticks), trace_max, START)


def fake_pad_script(spans: list, trace_max: int, start) -> str:
    """偽のコントローラーの筋書きで差し込むスクリプト。予定を置く1行、fake_gamepad.js の中身、外から渡す値を置く1行。"""
    plan_line = f"window.{PAD_PLAN_NAME} = {json.dumps(plan_of(spans))};"
    probe_line = probe_script({"ticks": spans[-1][2], "trace_max": trace_max, "start": start.as_value()})
    return "\n".join([plan_line, FAKE_PAD_JS.read_text(encoding="utf-8"), probe_line])


def blocked_init_script(ticks: int) -> str:
    """保存先に触れると例外になる筋書きで差し込むスクリプト。block_storage.js の中身と、外から渡す値を置く1行（開始の指定は、渡さない）。"""
    return "\n".join([BLOCK_STORAGE_JS.read_text(encoding="utf-8"), probe_script({"ticks": ticks})])


def open_page(name: str, timeout_s: float, extra: list):
    """ブラウザの実行役（webrun.js）を1本回し、結果のJSONを読む。読めなければ None。"""
    json_path = WORK / f"{name}.json"
    cmd = [
        "node", WEBRUN, "--html", HTML, "--mirror", fetch_runtime.MIRROR, "--json", json_path,
        "--shot", WORK / f"{name}.png", "--timeout-ms", int(timeout_s * 1000), *extra,
    ]
    code, out, err = run(cmd, timeout=timeout_s + 60)
    try:
        page = json.loads(json_path.read_text(encoding="utf-8")) if code == 0 else None
    except (OSError, ValueError):
        page = None
    if not isinstance(page, dict):
        show_tail(out, err)
        print(f"  web_smoke: [{name}] ブラウザの実行役の結果が無い（終了コード {code}）")
        return None
    return page


def open_with_probe(name: str, timeout_s: float, init_script: str, html_sha256: str, extra: tuple = ()) -> tuple:
    """外から値を渡して開き、アプリがコンソールへ出した結果を読む。返すのは (ページ, 結果, 確かめ, 回り切れない理由)。

    結果が読めたら、確かめは None（呼ぶ側が、筋書きの判定の関数で作る）。
    結果が読めないとき、失敗の合図があれば問題あり（確かめを返す）、何も無ければ回り切れていない（理由を返す）。
    extra は、ブラウザの実行役へ足す引数（localStorage の中身を読ませる、など）。
    """
    page = open_page(name, timeout_s, ["--init-script", init_script, "--until", f"^{web_bridge.DONE_MARK}$", *extra])
    if page is None:
        return None, None, None, "no_runner_result"
    result, reason = read_probe_result(page)
    if result is not None:
        return page, result, None, ""
    checks = page_checks(page, html_sha256)
    if all(ok for _, ok, _ in checks):
        print(f"  web_smoke: [{name}] 結果が読めない（{reason}）。失敗の合図も無い。時間切れ {timeout_s:g} 秒")
        return page, None, None, reason
    return page, None, checks + [(reason, False, "アプリの結果が読めない")], ""


def desktop_reference(name: str, ticks: int, script_path=None):
    """デスクトップ版を同じtick数だけ画面なしで回し、世界の要約を返す。取れなければ None。script_path があれば、その台本を渡す。"""
    data = desktop_result(name, ticks, script_path)
    return None if data is None else data["sim"]


def ended_right(data: dict, in_replay: bool) -> bool:
    """デスクトップ版の結果が、参照に使える終わり方か。ふつうは、世界の要約がある。リプレイで終わるはずの回（in_replay）は、世界の要約が null で、開いているリプレイの要約がある。"""
    if in_replay:
        return "sim" in data and data["sim"] is None and isinstance(data.get("replay"), dict)
    return isinstance(data.get("sim"), dict)


def desktop_result(name: str, ticks: int, script_path=None, start=START, in_replay: bool = False):
    """デスクトップ版を、同じ開始の指定と、同じtick数で、画面なしで回し、結果の全部（辞書）を返す。取れなければ None。script_path があれば、その台本を渡す。
    in_replay は、リプレイの画面で終わるはずの回か（ended_right()）。"""
    result_path = WORK / f"desktop_{name}.json"
    env = child_env(CP_SMOKE=result_path, CP_SMOKE_TICKS=ticks, CP_SMOKE_DRIVER="flip", CP_SMOKE_START=json.dumps(start.as_value()))
    if script_path is not None:
        env["CP_SMOKE_SCRIPT"] = str(script_path)
    code, out, err = run([sys.executable, APP / "main.py"], timeout=60 + ticks / 20, env=env, cwd=WORK)
    try:
        data = json.loads(result_path.read_text(encoding="utf-8")) if code == 0 else None
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or data.get("ticks") != ticks or not ended_right(data, in_replay):
        show_tail(out, err)
        return None
    return data


def desktop_title_ink():
    """デスクトップ版の巡回の口（clipping_point/cp_app/tour.py）で描いた、タイトルの絵（見本データの、ふつうの値）の、背景と違う画素の数。取れなければ None。"""
    result_path = WORK / "desktop_title.json"
    env = child_env(CP_TOUR=result_path, CP_TOUR_DIR=WORK, CP_TOUR_ONLY="title")
    code, out, err = run([sys.executable, APP / "main.py"], timeout=60, env=env, cwd=WORK)
    try:
        shots = json.loads(result_path.read_text(encoding="utf-8"))["shots"] if code == 0 else []
        ink = next(shot["screen_ink"] for shot in shots if (shot["screen"], shot["variant"]) == ("title", "typical"))
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        ink = None
    if type(ink) is not int or ink < 1:
        show_tail(out, err)
        return None
    return ink


def scenario_shipped(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """何も渡さずに開く。返すのは (確かめ, 最後の1行に出す値, 回り切れない理由)。回り切れなければ、確かめは None。"""
    title_ink = desktop_title_ink()
    if title_ink is None:
        return None, [], "no_desktop_title"
    # 終わりの localStorage の中身（鍵の頭が合うもの）を、ブラウザの実行役に読ませる。何も残っていないことを、道具が自分で見る。
    extra = ["--watch-ms", int(budgets["web_shipped_watch_s"] * 1000), "--local-storage", storage_web.PREFIX]
    page = open_page("shipped", args.timeout, extra)
    if page is None:
        return None, [], "no_runner_result"
    canvas = page.get("canvas") or {}
    facts = [f"canvas_ink={canvas.get('ink')}", f"title_ink={title_ink}", f"canvas_colors={canvas.get('colors')}"]
    return judge_shipped(page, html_sha256, title_ink), facts, ""


def play_words() -> list:
    """ブラウザの実行役へ渡す、筋書き play の引数（手の並び、絵の置き場、比べる範囲。範囲には、画面の拡大の分を掛ける）。"""
    regions = {name: [CANVAS_SCALE * value for value in box] for name, box in PLAY_REGIONS.items()}
    return ["--steps", json.dumps(PLAY_STEPS), "--shot-dir", WORK, "--regions", json.dumps(regions)]


def scenario_play(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """何も渡さずに開き、実物のキーで、タイトルから走行まで進めて、アクセルを踏み、終えて、観返して、抜ける。"""
    page = open_page("play", args.timeout, play_words())
    if page is None:
        return None, [], "no_runner_result"
    _, picked, race, debug, replays, left = play_shots(page)
    facts = [
        f"play_picked={'/'.join(str(car) for car in picked)}", f"play_colors={race.get('colors')}",
        f"play_moved={changed_px(race, 'side')}", f"play_sky={changed_px(race, 'sky')}", f"play_debug={changed_px(debug, 'panel')}",
        f"play_replay_colors={'/'.join(str(shot.get('colors')) for shot in replays)}", f"play_replay_moved={changed_px(replays[-1], 'side')}",
        f"play_result_colors={left.get('colors')}",
    ]
    return judge_play(page, html_sha256, budgets), facts, ""


class Measurement:
    """処理時間と回数の線を見る筋書き1本の、測り直しの控え。毎秒の回数（環境の抜けで）か、処理時間だけが外れたら、上限（budgets の web_rate_attempts_max）まで測る。

    続けては測らない：1度測るごとに、呼んだ側へ戻る（間に、ほかの筋書きを回すため。run_scenarios()）。
    """

    def __init__(self, name: str, budgets: dict, open_once, prefix: str = "") -> None:
        """open_once は、ページの名（結果のファイルの名になる。2回目からは <名>_2、<名>_3）を受けて1度開き、(確かめ, 結果, 値の並び, 回り切れない理由)
        を返す関数。prefix は、最後の1行に出す値の名の頭。"""
        self.name, self.budgets, self.open_once, self.prefix = name, budgets, open_once, prefix
        self.tries = []  # 測った回の (結果, 読み)
        self.missed = []  # 測った回の、外れた確かめの名の並び

    def measure(self):
        """1度開いて、確かめる。決まったら、筋書きの関数と同じ (確かめ, 最後の1行に出す値, 回り切れない理由)。もう1度測るなら、自分を返す。

        1回でも、全部の確かめが合えば合格。測り直してよい条件（tools/frame_rate.py の頭の注）に当たらない外れ方なら、その場で、その回の確かめを返す
        （問題あり）。上限まで測っても、全部が合う回が無ければ、処理時間の線のどれかが、どの回でも外れていれば、問題あり、ほかは、回り切れない
        （slow_environment）。最後の回だけでは決めない（回ごとに、違う線が外れることがある）。値の頭に、測った回数と、全部の回の値を足す。
        """
        name, limit, tries = self.name, self.budgets[frame_rate.BUDGET_ATTEMPTS], self.tries
        attempt = len(tries) + 1
        checks, result, facts, reason = self.open_once(name if attempt == 1 else f"{name}_{attempt}")
        if checks is None or result is None:
            return checks, [self.words(at_least=1)] if tries else [], reason  # 前の回の値の並びは、もう無いので、処理時間も、ここに出す
        reading = frame_rate.read(result)
        failed = [check for check, ok, _ in checks if not ok]
        tries.append((result, reading))
        self.missed.append(failed)
        facts = [self.words(), *facts]
        why_not = frame_rate.why_not_again(failed, result, reading, self.budgets)
        if why_not:
            if failed and set(failed) <= set(TIMING_CHECKS):
                print(f"  web_smoke: [{name}] 外れたのは処理時間と回数の線だけ。測り直してよい条件に当たらないので、失敗とする（{why_not}）。")
            return checks, facts, ""
        for check, ok, message in checks:
            if not ok:
                print(f"  web_smoke: [{name}] {attempt} 回目：{message}。環境の抜けが {reading.env_skips} 回、アプリの抜けが {reading.app_skips} 回")
        if attempt < limit:
            print(f"  web_smoke: [{name}] 後で測り直す（{attempt + 1} 回目。{limit} 回まで）")
            return self
        by_try = " / ".join(",".join(names) for names in self.missed)
        always = frame_rate.times_always_missed(self.missed)
        if always:
            print(f"  web_smoke: [{name}] {limit} 回とも、処理時間の線（{', '.join(always)}）に届かない。環境のせいとは言い切れないので、失敗とする（回ごとに外れた線：{by_try}）。")
            return checks, facts, ""
        print(f"  web_smoke: [{name}] {limit} 回測っても、全部の線に届いた回が無い。環境が遅くて、測れない。機械が空いているときに、もう1度回す（回ごとに外れた線：{by_try}）。")
        return None, facts, SLOW_ENVIRONMENT

    def words(self, at_least: int = 2) -> str:
        """最後の1行に出す、測った回数と、全部の回の値。処理時間は、at_least 回から出す。"""
        times = frame_rate.time_words(self.tries, self.prefix, at_least)
        return frame_rate.attempt_words(self.name, self.tries, self.prefix) + (f" {times}" if times else "")


def run_scenarios(names: list, run_one, side_by_side: int) -> dict:
    """筋書きを全部回す。返すのは {名: (確かめ, 最後の1行に出す値, 回り切れない理由)}（並びは names の順）。

    run_one は、名を受けて、その組を返す関数。線を見る筋書き（TIMED）は、まだ決まらない Measurement を返してよい。
    順は、線を見る筋書きを1本ずつ → 残りを、同時に side_by_side 本ずつ → まだ決まらない筋書きの測り直しを、1回ずつ、決まるまで。
    """
    done = {name: run_one(name) for name in names if name in TIMED}
    others = [name for name in names if name not in TIMED]
    if others:
        with ThreadPoolExecutor(max_workers=side_by_side) as pool:
            done.update(zip(others, pool.map(run_one, others)))
    while waiting := [name for name in names if isinstance(done[name], Measurement)]:
        for name in waiting:
            done[name] = done[name].measure()
    return {name: done[name] for name in names}


def scenario_probe(args, budgets: dict, html_sha256: str, context: dict):
    """回すtick数を渡して開く。処理時間と回数の線を見る。毎秒の回数（環境の抜けで）か、処理時間だけが外れたら、測り直しの控えを返す（Measurement）。"""
    desktop_sim = desktop_reference("probe", args.ticks)
    if desktop_sim is None:
        return None, [], "no_desktop_reference"
    return Measurement("probe", budgets, lambda page_name: open_probe(page_name, args, budgets, html_sha256, context, desktop_sim)).measure()


def open_probe(page_name: str, args, budgets: dict, html_sha256: str, context: dict, desktop_sim: dict) -> tuple:
    """筋書き probe を1度開いて確かめる。返すのは (確かめ, 結果, 値の並び, 回り切れない理由)。"""
    warmup_ticks = budgets["web_probe_warmup_ticks"]
    init_script = probe_script({"ticks": args.ticks, "warmup_ticks": warmup_ticks, "start": START.as_value()})
    # 終わった後の localStorage の中身（鍵の頭が合うもの）を、ブラウザの実行役に読ませる。道具が、保存の往復の値を自分で照らす。
    page, result, checks, reason = open_with_probe(page_name, args.timeout, init_script, html_sha256, ("--local-storage", storage_web.PREFIX, *TIMED_WINDOW))
    if result is None:
        return checks, None, [], reason
    note_load(context, page_name, result)
    # 世界の要約に、比べ方の表に無い項目があれば、見ずに通さない（回り切れない）。
    strange = summary_fields_without_rule(result.get("sim"), desktop_sim)
    if strange:
        print(f"  web_smoke: [probe] 世界の要約に、比べ方の表（cp_core/sim.py の SUMMARY_FIELDS）に無い項目がある：{strange}")
        return None, None, [], "summary_field_without_rule"
    periods = context["periods"]
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    whole = perf.get("with_warmup") if isinstance(perf.get("with_warmup"), dict) else {}
    saved = result.get("storage") if isinstance(result.get("storage"), dict) else {}
    fact = (
        f"ticks={result.get('ticks')} renders={result.get('renders')} "
        + " ".join(f"{key}={perf.get(key)}" for key in TIMING_CHECKS)
        + " with_warmup=" + "/".join(str(whole.get(key)) for key in TIMING_CHECKS)
        + f" python={result.get('python')} save={saved.get('backend')}"
        + f" probe_gap={input_reference.summary_gap(result.get('sim'), desktop_sim, periods)}"
    )
    # 定義データの、表ごとの項目の数。道具が、ソースの木のファイルを自分で読んで数える（出荷物の中身がソースと同じことは export が見る）。
    data_tables, data_why = data_reference.expected_tables()
    print(f"  web_smoke: [probe] ブラウザ版 {scene_reference.scene_words(result)} probes={scene_reference.probe_words(result)} {scene_reference.stats_words(result)}")
    # パレットの32色。道具が、定義データのファイルを自分で読む（ブラウザ版は、試験用データを重ねない）。
    want_palette, palette_why = scene_reference.expected_palette()
    checks = judge_probe(page, html_sha256, result, desktop_sim, args.ticks, warmup_ticks, budgets, data_tables, data_why, periods, want_palette, palette_why)
    return checks, result, [fact], ""


def scenario_script(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """台本を渡して開く。台本は、main() が先に読んで検査したもの。"""
    ticks, script_value, script = budgets["web_script_ticks"], context["script_value"], context["script"]
    # デスクトップ版を、同じ台本で2度回す。2回の世界の要約が、完全に同じことを見る（設計の「同じ台本を2回回して一致」）。
    desktop_sim, again_sim = (desktop_reference(name, ticks, input_reference.SMOKE_SCRIPT) for name in ("script", "script_again"))
    if desktop_sim is None or again_sim is None:
        return None, [], "no_desktop_reference"
    init_script = probe_script({"ticks": ticks, "script": script_value, "trace_max": budgets["web_input_trace_max"], "start": START.as_value()})
    page, result, checks, reason = open_with_probe("script", args.timeout, init_script, html_sha256)
    if result is None:
        return checks, [], reason
    note_load(context, "script", result)
    # 世界の要約に、比べ方の表に無い項目があれば、見ずに通さない（回り切れない）。
    strange = summary_fields_without_rule(result.get("sim"), desktop_sim, again_sim)
    if strange:
        print(f"  web_smoke: [script] 世界の要約に、比べ方の表（cp_core/sim.py の SUMMARY_FIELDS）に無い項目がある：{strange}")
        return None, [], "summary_field_without_rule"
    periods = context["periods"]
    inputs = result.get("inputs") if isinstance(result.get("inputs"), dict) else {}
    changes = inputs.get("changes")
    fact = (
        f"script_end={result.get('screen')}/{result.get('held_ticks')}/{result.get('recoveries')}"
        f" script_changes={len(changes) if isinstance(changes, list) else None}"
        f" script_gap={input_reference.summary_gap(result.get('sim'), desktop_sim, periods)}"
    )
    checks = judge_script(page, html_sha256, result, desktop_sim, script, ticks, budgets["web_summary_tolerance"], again_sim, periods)
    return checks, [fact], ""


def scenario_gamepad(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """偽のコントローラーを差し込んで開く。差し込むスクリプトは、main() が先に組んだもの。"""
    stage_ticks, settle_ticks = budgets["web_pad_stage_ticks"], budgets["web_pad_settle_ticks"]
    page, result, checks, reason = open_with_probe("gamepad", args.timeout, context["pad_init_script"], html_sha256)
    if result is None:
        return checks, [], reason
    note_load(context, "gamepad", result)
    rows, _ = read_trace(result, pad_ticks(stage_ticks))
    fact = f"pad_lag={None if rows is None else pad_lag(rows, stage_ticks)}"
    return judge_gamepad(page, html_sha256, result, stage_ticks, settle_ticks), [fact], ""


def scenario_storage_blocked(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """localStorage に触れると例外になるようにして開く。差し込むスクリプトは、main() が先に組んだもの。"""
    page, result, checks, reason = open_with_probe("storage_blocked", args.timeout, context["blocked_init_script"], html_sha256)
    if result is None:
        return checks, [], reason
    note_load(context, "storage_blocked", result)
    saved = result.get("storage") if isinstance(result.get("storage"), dict) else {}
    fact = f"blocked_save={saved.get('backend')}"
    return judge_storage_blocked(page, html_sha256, result, budgets["web_blocked_ticks"]), [fact], ""


def tab_init_script(ticks: int, tick: int, hidden_ms: int) -> str:
    """タブが隠れる筋書きで差し込むスクリプト。予定を置く1行、capture_audio.js と hide_tab.js の中身、外から渡す値を置く1行（開始の指定と、アクセルを踏み続ける台本）。"""
    plan_line = f"window.{TAB_PLAN_NAME} = {json.dumps({'tick': tick, 'ms': hidden_ms})};"
    script = {"segments": [{"ticks": ticks, "throttle_digital": 1}]}
    scripts = [path.read_text(encoding="utf-8") for path in (CAPTURE_AUDIO_JS, HIDE_TAB_JS)]
    return "\n".join([plan_line, *scripts, probe_script({"ticks": ticks, "script": script, "trace_max": TAB_TRACE_MAX, "start": START.as_value()})])


def read_hidden_tab(page: dict):
    """hide_tab.js が、戻すときにコンソールへ出した1行の値（形は、そのファイルの頭の注）。ちょうど1行でないか、読めなければ None。"""
    lines = [text for text in (str(entry.get("text", "")) for entry in page.get("console") or []) if text.startswith(TAB_MARK + " ")]
    try:
        data = json.loads(lines[0][len(TAB_MARK) + 1:]) if len(lines) == 1 else None
    except ValueError:
        data = None
    good = isinstance(data, dict) and isinstance(data.get("levels"), list) and all(isinstance(row, list) and len(row) == 3 and all(map(is_number, row)) for row in data["levels"])
    return data if good else None


def tab_sound(hidden: dict) -> tuple:
    """隠れる前の、出音の大きさの平均（控えが無ければ0）と、隠れてから TAB_QUIET_FROM_MS の後の、山の並び。"""
    before = [rms for at, rms, _ in hidden["levels"] if at < 0]
    return sum(before) / len(before) if before else 0.0, [peak for at, _, peak in hidden["levels"] if at >= TAB_QUIET_FROM_MS]


def judge_tab(page: dict, html_sha256: str, result: dict, hidden: dict, ticks: int, budgets: dict) -> list:
    """走行中にタブが隠れて、戻る筋書きの確かめ。hidden は、read_hidden_tab() の値（隠れる前の音が録れていることは、呼ぶ側が、先に見る）。

    世界は、隠れた時の更新で止まり、戻った後は、ポーズのまま進まない。音は、隠れてすぐ止まる。
    """
    sim, audio = (result.get(key) if isinstance(result.get(key), dict) else {} for key in ("sim", "audio"))
    hide_tick, show_tick, kept = (hidden.get(key) for key in ("hide_tick", "show_tick", "kept"))
    quiet, peak_max = tab_sound(hidden)[1], budgets["audio_silent_peak_max"]
    want_held = ticks - hide_tick if type(hide_tick) is int else None
    return page_checks(page, html_sha256) + input_checks(result, ticks, "script") + [
        start_check(result, START),
        (
            "frozen", type(hide_tick) is int and hide_tick == show_tick and type(kept) is int and kept >= 1,
            f"隠している間に、画面の更新を止められていない（tick の印が {hide_tick} から {show_tick}、溜めた更新が {kept}。同じ印で、1つ以上のはず）。"
            "止めないと、Pyxelが、自分で音を止めるので、アプリが止め忘れても、無音になる",
        ),
        ("screen", result.get("screen") == "pause", f"終わりの画面が {result.get('screen')!r}（'pause' のはず。戻っても、勝手に再開しない）"),
        (
            "stopped", type(hide_tick) is int and sim.get("tick") == hide_tick and result.get("held_ticks") == want_held,
            f"世界のtickが {sim.get('tick')!r}（隠れた時の {hide_tick} のまま、のはず）、進めなかった更新が {result.get('held_ticks')!r}（{want_held} のはず）",
        ),
        ("audio_stops", audio.get("stops") == TAB_SIGNALS, f"隠れた合図で音を止めた回数が {audio.get('stops')!r}（投げた合図の数の {TAB_SIGNALS} のはず）"),
        (
            "silent", len(quiet) >= TAB_QUIET_MIN and max(quiet) <= peak_max,
            f"隠れている間の、出音の山が {quiet}（隠れてから {TAB_QUIET_FROM_MS} ms の後に、{TAB_QUIET_MIN} 回以上控えて、どれも {peak_max} 以下のはず）",
        ),
    ]


def scenario_tab(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """走行中に、タブが隠れた形を作り、戻す。差し込むスクリプトは、main() が先に組んだもの。"""
    page, result, checks, reason = open_with_probe("tab", args.timeout, context["tab_init_script"], html_sha256)
    if result is None:
        return checks, [], reason
    note_load(context, "tab", result)
    hidden = read_hidden_tab(page)
    if hidden is None:
        print("  web_smoke: [tab] タブが隠れた形を作れていない（hide_tab.js の行が、コンソールに無いか、読めない）")
        return None, [], "tab_not_hidden"
    before, quiet = tab_sound(hidden)
    facts = [f"tab_tick={hidden.get('hide_tick')} tab_sound={before:.0f} tab_hidden_peak={max(quiet, default=None)}"]
    if before < budgets["web_tab_sound_min"]:
        # 隠れる前の音が録れていなければ、隠れている間の無音は、何も示さない。
        print(f"  web_smoke: [tab] 隠れる前の音が録れていない（大きさの平均が {before:.0f}。{budgets['web_tab_sound_min']} 以上のはず）")
        return None, facts, "no_sound_recorded"
    return judge_tab(page, html_sha256, result, hidden, budgets["web_tab_ticks"], budgets), facts, ""


def swipe_places() -> dict:
    """スマホの形の画面で、指を置く所（ページの画素）。画面上パッドの置き方（Pyxelの pyxel.css と pyxel.js）から、数で書いた。

    A はAのボタン、arm は十字の左の腕の上、start はSTARTのボタン、other は画面の左半分の、絵の無い所。
    """
    width, height = SWIPE_PHONE
    size = PAD_SIZE_SHARE * max(width, height)
    top, menu_height = height * 0.95 - size, size * 26 / 92
    return {
        "A": (width * 0.99 - size * 0.5, top + size * 0.8), "arm": (width * 0.01 + size * 0.2, top + size * 0.5),
        "start": (width * 0.5 + size * 0.25, height * 0.99 - menu_height * 0.5), "other": (width * 0.3, height * 0.3),
    }


def swipe_steps(full_px: float) -> list:
    """指の手の並び（形は tools/web/webrun.js の --steps）。full_px は、舵がいっぱいになる、指の横の動き（定義データの値）。右へ動かすと、舵は負。

    アクセル（A）は、ポーズを開いた後まで、別の指で押したまま。舵の指は、十字の左の腕の上から始める（十字キーの押しとして、舵へ届けば、すぐ左いっぱいに切れる）。
    """
    places, half = swipe_places(), full_px / 2
    gas = [SWIPE_GAS, *places["A"]]

    def hand(wait: int, *fingers) -> dict:
        return {"wait": wait, "touch": [gas, *fingers]}

    def finger(number: int, place: str, moved: float = 0.0) -> list:
        x, y = places[place]
        return [number, x + moved, y]

    return [
        hand(20), hand(20, finger(2, "arm")),
        hand(20, finger(2, "arm", half)), hand(20, finger(2, "arm", 2 * full_px)), hand(20, finger(2, "arm", 2 * full_px - half)),  # 右へ半分、行き過ぎ、半分だけ戻す
        hand(20),  # 離す
        hand(20, finger(3, "other")), hand(10, finger(3, "other", -half)), {"wait": 20, "look": SWIPE_LOOKS[0]},  # 左半分の別の所から、左へ半分
        hand(10),  # 離す
        *({"wait": 10, "tap": finger(6, "arm")} for _ in range(3)),  # 十字の左の腕を、短くたたく（まだ読まれていない押しを、Pyxelが、離した後に届ける）
        hand(10, finger(7, "arm")), hand(10, finger(7, "arm"), finger(8, "other")), hand(10, finger(7, "arm")),  # 腕の上に1本を残して、後から触れた指を離す
        hand(20), hand(10, finger(4, "start")), hand(10),  # 離して、STARTでポーズを開く
        hand(10, finger(5, "other")), hand(10, finger(5, "other", -half)), {"wait": 10, "look": SWIPE_LOOKS[1]},  # ポーズの間は、なぞっても、舵にならない
        {"wait": 5, "touch": []},
    ]


SWIPE_RUNS = [0, -500, -1000, -500, 0, 500, 0]  # 上の手で見えるはずの、舵のアナログ値（千分率）の、同じ値の続きをまとめた並び


def judge_swipe(page: dict, html_sha256: str, result: dict, ticks: int) -> list:
    """スマホの形で開き、走行中に、画面の左半分をなぞって舵を切る筋書きの確かめ。"""
    rows, why = read_trace(result, ticks)
    no_trace = f"入力の跡が使えない（{why}）"
    sim = result.get("sim") if isinstance(result.get("sim"), dict) else {}
    steps = [step for step in page.get("steps") or [] if isinstance(step, dict)]
    last = steps[-1].get("tick") if steps else None
    rows = rows or []
    steer, digital, throttle, held, pressed = (QUANTIZED_FIELDS.index(name) for name in ("steer_analog", "steer_digital", "throttle_digital", "held", "pressed"))
    runs = [row[steer] for index, row in enumerate(rows) if index == 0 or row[steer] != rows[index - 1][steer]]
    cross = button_bits(CROSS_BUTTONS)
    leaked = [tick for tick, row in enumerate(rows) if row[digital] or (row[held] | row[pressed]) & cross]
    coasting = [tick for tick, row in enumerate(rows) if row[steer] and not row[throttle]]
    lifted = [step["tick"] + SWIPE_LIFTED_AFTER for step in steps if [finger[0] for finger in step.get("touch") or []] == [SWIPE_GAS]]  # アクセルの指だけになった手の後
    stuck = [tick for tick in lifted if tick < len(rows) and rows[tick][steer]]
    moved = sim.get("tick")
    fed = input_reference.digest_of(rows[:moved]) if rows and type(moved) is int else None
    looks = {look.get("name"): look.get("elements") or {} for look in page.get("looks") or [] if isinstance(look, dict)}
    race, pause = ([(looks.get(name) or {}).get(element) or {} for element in SWIPE_ELEMENTS] for name in SWIPE_LOOKS)

    def shown(elements: list) -> list:
        return [element.get("visible") for element in elements]

    return page_checks(page, html_sha256) + input_checks(result, ticks, "adapter") + [
        start_check(result, START),
        (
            "steps", len(steps) == len(swipe_steps(1.0)) and type(last) is int and last < ticks,
            f"指の手が、回し終わるまでに、全部は済んでいない（{len(steps)} 手、最後は tick {last}。{ticks} tickの内に {len(swipe_steps(1.0))} 手のはず）",
        ),
        ("trace_complete", bool(rows), no_trace),
        ("steer", runs == SWIPE_RUNS, f"舵のアナログ値の並びが {runs}（{SWIPE_RUNS} のはず。千分率で、左が正）"),
        # 上の並びだけでは見えない：離しても残った舵が、次に触れた時の0（触れた所が中心）に隠れて、同じ並びになる。
        ("lets_go", bool(rows and lifted) and not stuck, f"舵の指を離したのに、舵が残っている（tick {stuck[:5]}。離した手は {len(lifted)} 回）"),
        ("cross_is_dropped", bool(rows) and not leaked, f"舵の指が、十字キーの押しとしても届いている（tick {leaked[:5]}）"),
        ("other_finger", bool(rows) and not coasting, f"舵を切っている間に、アクセルの指が離れた扱いになっている（tick {coasting[:5]}）"),
        ("sim_from_trace", fed is not None and sim.get("input_digest") == fed, f"世界の入力の要約値が {sim.get('input_digest')}（入力の跡からは {fed}）"),
        ("centered", sim.get("steer_e5") == 0, f"指を離した後の実舵角が {sim.get('steer_e5')}（0 のはず）"),
        ("turned", type(sim.get("lateral_mm")) is int and sim["lateral_mm"] < 0, f"右へなぞったのに、右へ寄っていない（横のずれ {sim.get('lateral_mm')} mm。左が正）"),
        (
            "screen", result.get("screen") == "pause" and type(moved) is int and moved + (result.get("held_ticks") or 0) == ticks,
            f"終わりの画面が {result.get('screen')!r}（'pause' のはず）、世界のtickが {moved!r}、進めなかった更新が {result.get('held_ticks')!r}",
        ),
        ("guide", shown(race) == [False, True] and shown(pause) == [True, False], f"十字の絵とガイドの出方が、走行中 {shown(race)}、ポーズ {shown(pause)}（走行中だけガイドのはず）"),
        (
            "guide_place", guide_is_on_the_cross(*race) and race[1].get("child") == "translateX(-100%)",
            f"ガイドが、十字の絵の上に無いか、つまみが、舵の値（左へ半分）の所に無い（絵 {race[0].get('box')}、ガイド {race[1].get('box')}、つまみ {race[1].get('child')}）",
        ),
    ]


def guide_is_on_the_cross(cross: dict, guide: dict) -> bool:
    """ガイドが、十字の絵と、左端と幅が同じで、縦の真ん中もそろっているか（1画素まで許す）。絵の大きさは、画面の長いほうの2割（読み込まれる前の大きさで置いていないこと）。"""
    boxes = [element.get("box") for element in (cross, guide)]
    if not all(isinstance(box, list) and len(box) == 4 and all(map(is_number, box)) for box in boxes):
        return False
    (left, top, width, height), (guide_left, guide_top, guide_width, guide_height) = boxes
    gaps = (left - guide_left, width - guide_width, top + height / 2 - guide_top - guide_height / 2, width - PAD_SIZE_SHARE * max(SWIPE_PHONE))
    return all(abs(gap) <= 1.0 for gap in gaps)


def scenario_swipe(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """スマホの形で開き、走行中に、画面の左半分をなぞる。手の並びは、main() が先に作ったもの。"""
    ticks = budgets["web_swipe_ticks"]
    init_script = probe_script({"ticks": ticks, "trace_max": budgets["web_input_trace_max"], "start": START.as_value()})
    width, height = SWIPE_PHONE
    words = ("--phone", f"{width}x{height}", "--steps", json.dumps(context["swipe_steps"]), "--look", json.dumps(SWIPE_ELEMENTS))
    page, result, checks, reason = open_with_probe("swipe", args.timeout, init_script, html_sha256, words)
    if result is None:
        return checks, [], reason
    note_load(context, "swipe", result)
    steps = page.get("steps") or []
    fact = f"swipe_ticks={result.get('swipe_ticks')} swipe_last_step={steps[-1].get('tick') if steps else None}/{ticks}"
    return judge_swipe(page, html_sha256, result, ticks), [fact], ""


def scenario_options(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """何も渡さずに開き、キーで操作設定を替えて閉じ、同じ文脈で読み直して、走行まで進める。決定を2度押す台本は、main() が先に読んだもの。"""
    ticks = budgets["web_options_ticks"]
    # 1度目に何も差し込まないので、open_with_probe() の「差し込むスクリプト」は空。
    page, result, checks, reason = open_with_probe("options", args.timeout, "", html_sha256, options_words(context["menu_script_value"], ticks))
    if result is None:
        return checks, [], reason
    note_load(context, "options", result)
    fact = f"options_volume={result.get('sfx_volume')}"
    return judge_options(page, html_sha256, result, ticks), [fact], ""


def scenario_stick(args, budgets: dict, html_sha256: str, context: dict) -> tuple:
    """割り当てを R-STICK にして開き、偽のコントローラーの右スティックで、踏んで、止める。差し込むスクリプトは、main() が先に組んだもの。"""
    page, result, checks, reason = open_with_probe("r_stick", args.timeout, context["stick_init_script"], html_sha256)
    if result is None:
        return checks, [], reason
    note_load(context, "r_stick", result)
    top, slowed = stick_speeds(result)
    return judge_stick(page, html_sha256, result, budgets), [f"stick_top={top} stick_slowed={slowed}"], ""


def picture_word(result: dict, desktop: dict) -> str:
    """判定用の3枚目の画素の要約値が、デスクトップ版の参照と同じか（same か differs。読めなければ unknown）。合否には、使わない。"""
    seen = (result.get("scene") or {}).get("digest") if isinstance(result.get("scene"), dict) else None
    want = (desktop.get("scene") or {}).get("digest") if isinstance(desktop.get("scene"), dict) else None
    if type(seen) is not int or type(want) is not int:
        return "unknown"
    return "same" if seen == want else "differs"


def drive_scenario():
    """走行の場面の筋書き。指紋の筋書き DRIVE_SCENARIO の、頭の DRIVE_TICKS と、その長さ用の下限。無い名か、切れない筋書きなら None。

    運転役は、毎tick、世界を見て決めるので、同じ組を短く回した台本は、長い台本の頭と同じ（tests/test_web_smoke.py が見る）。
    """
    whole = fingerprint.scenario_named(DRIVE_SCENARIO)
    if whole is None or type(whole.recipe) is not scripted.DriveRecipe or whole.ticks < DRIVE_TICKS:
        return None
    return dataclasses.replace(whole, recipe=dataclasses.replace(whole.recipe, ticks=DRIVE_TICKS), floors=DRIVE_FLOORS)


def scenario_drive(args, budgets: dict, html_sha256: str, context: dict):
    """走行の場面。運転役の台本を渡して開き、処理時間と回数の線と、3Dの絵を見る。台本と筋書きは、main() が先に作って検査したもの。
    毎秒の回数（環境の抜けで）か、処理時間だけが外れたら、測り直しの控えを返す（Measurement）。"""
    scenario = context["drive_scenario"]
    script_path = WORK / DRIVE_SCRIPT_FILE  # デスクトップ版へは、ファイルで渡す（置き場は、main() が作り直してある）
    script_path.write_text(json.dumps(context["drive_script_value"]), encoding="utf-8")
    desktop = desktop_result("drive", scenario.ticks, script_path, scenario.start)
    if desktop is None:
        return None, [], "no_desktop_reference"
    return Measurement("drive", budgets, lambda page_name: open_drive(page_name, args, budgets, html_sha256, context, desktop), "drive_").measure()


def open_drive(page_name: str, args, budgets: dict, html_sha256: str, context: dict, desktop: dict) -> tuple:
    """筋書き drive を1度開いて確かめる。返すのは (確かめ, 結果, 値の並び, 回り切れない理由)。"""
    scenario, script_value, script = context["drive_scenario"], context["drive_script_value"], context["drive_script"]
    warmup_ticks = budgets["web_probe_warmup_ticks"]
    init_script = probe_script({"ticks": scenario.ticks, "warmup_ticks": warmup_ticks, "script": script_value, "start": scenario.start.as_value()})
    page, result, checks, reason = open_with_probe(page_name, args.timeout, init_script, html_sha256, TIMED_WINDOW)
    if result is None:
        return checks, None, [], reason
    note_load(context, page_name, result)
    # 世界の要約に、比べ方の表に無い項目があれば、見ずに通さない（回り切れない）。
    strange = summary_fields_without_rule(result.get("sim"), desktop["sim"])
    if strange:
        print(f"  web_smoke: [drive] 世界の要約に、比べ方の表（cp_core/sim.py の SUMMARY_FIELDS）に無い項目がある：{strange}")
        return None, None, [], "summary_field_without_rule"
    periods = context["drive_periods"]
    perf = result.get("perf") if isinstance(result.get("perf"), dict) else {}
    whole = perf.get("with_warmup") if isinstance(perf.get("with_warmup"), dict) else {}
    print(f"  web_smoke: [drive] ブラウザ版 {scene_reference.scene_words(result)} probes={scene_reference.probe_words(result)}")
    print(f"  web_smoke: [drive] デスクトップ版 {scene_reference.scene_words(desktop)} probes={scene_reference.probe_words(desktop)} {scene_reference.perf_words(desktop)}")
    fact = (
        f"drive_ticks={result.get('ticks')} drive_renders={result.get('renders')} "
        + " ".join(f"drive_{key}={perf.get(key)}" for key in TIMING_CHECKS)
        + " drive_with_warmup=" + "/".join(str(whole.get(key)) for key in TIMING_CHECKS)
        + " " + " ".join("drive_" + word for word in scene_reference.perf_words(result).split())
        + " " + " ".join("drive_" + word for word in scene_reference.stats_words(result).split())
        + f" drive_gap={input_reference.summary_gap(result.get('sim'), desktop['sim'], periods)}"
        + f" drive_picture={picture_word(result, desktop)}"
    )
    want_palette, palette_why = scene_reference.expected_palette()
    checks = judge_drive(page, html_sha256, result, desktop["sim"], script, scenario, warmup_ticks, budgets, periods, want_palette, palette_why)
    return checks, result, [fact], ""


def replay_script() -> tuple:
    """リプレイの場面の、(開始の指定, 台本の辞書, 検査済みの台本)。走行の場面と同じ組の、頭の REPLAY_DRIVE_TICKS に、REPLAY_SEGMENTS を続けたもの。台本が作れなければ ValueError。"""
    whole = drive_scenario()
    if whole is None:
        raise ValueError(f"no scenario {DRIVE_SCENARIO!r} to cut")
    value, _ = fingerprint.script_of(dataclasses.replace(whole, recipe=dataclasses.replace(whole.recipe, ticks=REPLAY_DRIVE_TICKS)))
    value = {**value, "segments": [*value["segments"], *REPLAY_SEGMENTS]}
    return whole.start, value, input_script.parse(value)


def screen_times(result: dict, screen: str) -> str:
    """最後の1行に出す、画面 screen の間の処理時間。「平均/95%点/最大」（ms）。"""
    seen = by_screen(result, screen)
    return " ".join(f"replay_{screen}_{what}_ms=" + "/".join(str(seen.get(f"{what}_ms_{part}")) for part in ("mean", "p95", "max")) for what in ("update", "render"))


def scenario_replay(args, budgets: dict, html_sha256: str, context: dict):
    """リプレイの場面。走って、終えて、観返す台本を渡して開き、リプレイの間の処理時間と、毎秒の回数の線と、3Dの絵を見る。台本は、main() が先に作って検査したもの。
    毎秒の回数（環境の抜けで）か、処理時間だけが外れたら、測り直しの控えを返す（Measurement）。"""
    start, script_value, script = context["replay_script"]
    script_path = WORK / REPLAY_SCRIPT_FILE  # デスクトップ版へは、ファイルで渡す（置き場は、main() が作り直してある）
    script_path.write_text(json.dumps(script_value), encoding="utf-8")
    desktop = desktop_result("replay", script.total_ticks, script_path, start, in_replay=True)
    if desktop is None:
        return None, [], "no_desktop_reference"
    return Measurement("replay", budgets, lambda page_name: open_replay(page_name, args, budgets, html_sha256, context, desktop), "replay_").measure()


def open_replay(page_name: str, args, budgets: dict, html_sha256: str, context: dict, desktop: dict) -> tuple:
    """筋書き replay を1度開いて確かめる。返すのは (確かめ, 結果, 値の並び, 回り切れない理由)。結果は、処理時間の線で見る値を、リプレイの間のものに差し替えたもの
    （測り直しの判断と、測った回ごとの値の並びも、線と同じ値で見るため）。"""
    start, script_value, script = context["replay_script"]
    ticks, warmup_ticks = script.total_ticks, budgets["web_probe_warmup_ticks"]
    given = {"ticks": ticks, "warmup_ticks": warmup_ticks, "script": script_value, "start": start.as_value()}
    page, result, checks, reason = open_with_probe(page_name, args.timeout, probe_script(given), html_sha256, TIMED_WINDOW)
    if result is None:
        return checks, None, [], reason
    note_load(context, page_name, result)
    shown = result.get("replay") if isinstance(result.get("replay"), dict) else {}
    print(f"  web_smoke: [replay] ブラウザ版 {scene_reference.scene_words(result)} probes={scene_reference.probe_words(result)} replay={result.get('replay')}")
    print(f"  web_smoke: [replay] デスクトップ版 {scene_reference.scene_words(desktop)} probes={scene_reference.probe_words(desktop)} {screen_times(desktop, 'race')} {screen_times(desktop, 'replay')}")
    fact = (
        f"replay_end={shown.get('count')}/{shown.get('pos')}/{result.get('replay_ticks')} replay_rolled={shown.get('rolled_mm')} "
        f"{screen_times(result, 'race')} {screen_times(result, 'replay')} "
        + " ".join("replay_whole_" + word for word in scene_reference.perf_words(result).split())
        + f" replay_picture={picture_word(result, desktop)}"
    )
    want_palette, palette_why = scene_reference.expected_palette()
    checks = judge_replay(page, html_sha256, result, desktop["replay"], start, ticks, warmup_ticks, budgets, want_palette, palette_why)
    return checks, timed_on(result, "replay"), [fact], ""


RUNNERS = {
    "shipped": scenario_shipped, "probe": scenario_probe, "script": scenario_script, "gamepad": scenario_gamepad,
    "storage_blocked": scenario_storage_blocked, "drive": scenario_drive, "replay": scenario_replay, "play": scenario_play, "tab": scenario_tab,
    "swipe": scenario_swipe, "options": scenario_options, "r_stick": scenario_stick,
}


def main() -> int:
    budgets = load_budgets()
    ap = argparse.ArgumentParser(description="ブラウザ版の煙テスト")
    ap.add_argument("--only", choices=SCENARIOS, help="この筋書きだけ回す")
    ap.add_argument("--ticks", type=int, default=budgets["web_probe_ticks"], help="probe で回すtick数（慣らしを含む）")
    ap.add_argument("--timeout", type=float, default=budgets["web_timeout_s"], help="筋書き1本の時間切れ（秒）")
    args = ap.parse_args()
    names = [args.only] if args.only else list(SCENARIOS)
    warmup_ticks = budgets["web_probe_warmup_ticks"]
    min_ticks = warmup_ticks + MIN_MEASURED_TICKS
    if "probe" in names and args.ticks < min_ticks:
        return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=too_few_ticks min={min_ticks}")
    context = {}
    if set(names) & set(TIMED):
        # 3Dの絵の判定に要る、下限と余裕（道具の値）。無ければ、判定できない（黙って、外さない）。
        missing_budgets = scene_reference.missing_budgets(budgets)
        if missing_budgets:
            print(f"  web_smoke: 3Dの絵の判定の下限と余裕が、道具の値（tools/budgets.json）に無い：{missing_budgets}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_scene_budgets")
        # 毎秒の回数の判定に要る、測り直しの回数と上限。無ければ、判定できない。
        missing_budgets = frame_rate.missing_budgets(budgets)
        if missing_budgets:
            print(f"  web_smoke: 毎秒の回数の判定の値が、道具の値（tools/budgets.json）に無い：{missing_budgets}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_rate_budgets")
    if "probe" in names or "script" in names:
        # 世界の要約を、デスクトップ版と突き合わせる筋書きのうち、道具の既定で回すもの。折り返して比べる項目の、1周の長さを、同じ世界から引く
        # （定義データを、アプリと同じ読み方で読む。読めなければ、回り切れない）。
        try:
            context["periods"] = input_reference.summary_periods()
        except ValueError as exc:
            print(f"  web_smoke: 参照の世界を作れない（定義データが読めない）：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_reference")
    if "script" in names:
        try:
            context["script_value"], context["script"] = input_reference.load_script(input_reference.SMOKE_SCRIPT)
        except ValueError as exc:
            print(f"  web_smoke: 台本が読めない：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=script_unreadable")
        # 台本の終わりまで回さないと、台本の後ろの入力が世界へ届いたことを見られない。
        script_ticks, total = budgets["web_script_ticks"], context["script"].total_ticks
        if script_ticks < total:
            return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=ticks_shorter_than_script ticks={script_ticks} script_ticks={total}")
    if "drive" in names:
        # 走行の場面。車、コース、走らせ方と、台本は、指紋の筋書き（tools/fingerprint.py）から引く。
        scenario = drive_scenario()
        if scenario is None:
            return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=no_drive_scenario name={DRIVE_SCENARIO}")
        # 1周の長さも、筋書きの開始の指定から引く（コースを替えると、長さが変わる。道具の既定のコースの長さで折り返さない）。
        try:
            context["drive_periods"] = input_reference.summary_periods(scenario.start)
        except ValueError as exc:
            print(f"  web_smoke: 参照の世界を作れない（定義データか、筋書きの開始の指定が使えない）：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_reference")
        try:
            context["drive_script_value"], context["drive_script"] = fingerprint.script_of(scenario)
        except ValueError as exc:
            print(f"  web_smoke: 運転役の台本が作れない：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=script_unreadable")
        context["drive_scenario"] = scenario
        # 台本の終わりまで回す。慣らしの後に、測るtickが、下限より多く残ること。
        total = context["drive_script"].total_ticks
        if scenario.ticks < total or scenario.ticks < min_ticks:
            return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=ticks_shorter_than_script ticks={scenario.ticks} script_ticks={total} min={min_ticks}")
    if "replay" in names:
        # リプレイの場面。車、コース、走らせ方と、走る分の台本は、走行の場面と同じ所から引く。回すtick数は、台本の合計。
        try:
            context["replay_script"] = replay_script()
        except ValueError as exc:
            print(f"  web_smoke: 観返す台本が作れない：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=script_unreadable")
    if "gamepad" in names:
        # 予定のどの区間にも、判定するtickが1個以上あること。無ければ、何も見ずに合格になる。
        stage_ticks, settle_ticks = budgets["web_pad_stage_ticks"], budgets["web_pad_settle_ticks"]
        if not 0 <= settle_ticks < stage_ticks:
            return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=pad_stage_too_short stage_ticks={stage_ticks} settle_ticks={settle_ticks}")
        # 差し込むスクリプトを、先に組む。偽のコントローラーのスクリプトが読めなければ、回り切れない（例外で終わらせない）。
        try:
            context["pad_init_script"] = pad_init_script(stage_ticks, budgets["web_input_trace_max"])
        except (OSError, ValueError) as exc:  # 無い、読めない、UTF-8でない
            print(f"  web_smoke: 偽のコントローラーのスクリプト（{FAKE_PAD_JS.name}）が読めない：{type(exc).__name__}: {exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_fake_gamepad")
    if "r_stick" in names:
        # 上と同じ。区間の長さは、判定しないtick数より長いこと（読めないときと、短いときは、回り切れない）。
        settle_ticks, spans = budgets["web_pad_settle_ticks"], stick_spans(budgets)
        shortest = min(end - first for _, first, end in spans)
        if not 0 <= settle_ticks < shortest:
            return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=stick_stage_too_short stage_ticks={shortest} settle_ticks={settle_ticks}")
        try:
            context["stick_init_script"] = fake_pad_script(spans, budgets["web_input_trace_max"], STICK_START)
        except (OSError, ValueError) as exc:  # 無い、読めない、UTF-8でない
            print(f"  web_smoke: 偽のコントローラーのスクリプト（{FAKE_PAD_JS.name}）が読めない：{type(exc).__name__}: {exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_fake_gamepad")
    if "options" in names:
        # 2度目に渡す、決定を2度押す台本。読めなければ、回り切れない。台本の終わりまで回さないと、走行まで進まない。
        try:
            context["menu_script_value"], menu_script = input_reference.load_script(input_reference.MENU_SCRIPT)
        except ValueError as exc:
            print(f"  web_smoke: 台本が読めない：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=script_unreadable")
        if budgets["web_options_ticks"] < menu_script.total_ticks:
            return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=ticks_shorter_than_script ticks={budgets['web_options_ticks']} script_ticks={menu_script.total_ticks}")
    if "storage_blocked" in names:
        # 差し込むスクリプトを、先に組む。読めなければ、回り切れない（保存先を止めずに開いて、別の理由で落とさない）。
        try:
            context["blocked_init_script"] = blocked_init_script(budgets["web_blocked_ticks"])
        except (OSError, ValueError) as exc:  # 無い、読めない、UTF-8でない
            print(f"  web_smoke: 保存先に触れると例外にするスクリプト（{BLOCK_STORAGE_JS.name}）が読めない：{type(exc).__name__}: {exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_block_storage")
    if "tab" in names:
        # 差し込むスクリプトを、先に組む。読めなければ、回り切れない（隠さずに開いて、別の理由で落とさない）。
        try:
            context["tab_init_script"] = tab_init_script(budgets["web_tab_ticks"], budgets["web_tab_hide_tick"], budgets["web_tab_hidden_ms"])
        except (OSError, ValueError) as exc:  # 無い、読めない、UTF-8でない
            print(f"  web_smoke: タブが隠れた形を作るスクリプト（{CAPTURE_AUDIO_JS.name}、{HIDE_TAB_JS.name}）が読めない：{type(exc).__name__}: {exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_hide_tab")
    if "swipe" in names:
        # 指を動かす量を、定義データの値（舵がいっぱいになる動き）から作る（値を合わせても、筋書きは変えなくてよい）。
        try:
            touch = input_reference.load_data().entry("assists", controls.DEFAULT_SET)["touch"]
        except ValueError as exc:
            print(f"  web_smoke: 指の手を作れない（定義データが読めない）：{exc}")
            return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_reference")
        context["swipe_steps"] = swipe_steps(touch["full_px"])
    if not shutil.which("node"):
        return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_node")
    try:
        missing, mismatched = fetch_runtime.check_mirror(fetch_runtime.read_sums())
    except (OSError, ValueError) as exc:
        print(f"  web_smoke: {exc}")
        return finish("web_smoke", INCOMPLETE, "scenarios=0 reason=no_sums")
    if missing or mismatched:
        print("  web_smoke: ランタイムの写しが使えない。python3 tools/web/fetch_runtime.py で取得して照合する。")
        reason = "runtime_mirror_mismatch" if mismatched else "no_runtime_mirror"
        return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason={reason} missing={len(missing)} mismatched={len(mismatched)}")

    shutil.rmtree(WORK, ignore_errors=True)  # 前回の結果を読んで合格にしない
    WORK.mkdir(parents=True)
    code, out, err = run([sys.executable, TOOLS / "export.py"])
    if code != 0 or not HTML.is_file():
        show_tail(out, err)
        return finish("web_smoke", INCOMPLETE, f"scenarios=0 reason=export_failed export_exit={code}")
    html_sha256 = hashlib.sha256(HTML.read_bytes()).hexdigest()

    states, failed, incomplete, facts = {}, [], [], []
    checks_total = problems_total = 0
    outcomes = run_scenarios(names, lambda name: RUNNERS[name](args, budgets, html_sha256, context), budgets["web_side_by_side"])
    add_quiet_loads(args, budgets, html_sha256, context)
    for name, (checks, scenario_facts, reason) in outcomes.items():
        facts += scenario_facts
        if checks is None:
            states[name] = INCOMPLETE
            incomplete.append(f"{name}.{reason}")
            continue
        bad = [(check, message) for check, ok, message in checks if not ok]
        for check, message in bad:
            print(f"  web_smoke: [{name}] {message}")
        checks_total += len(checks)
        problems_total += len(bad)
        failed += [f"{name}.{check}" for check, _ in bad]
        states[name] = FAIL if bad else OK
    # 定義データの読み込みの時間。結果を出すページの全部の、最小で見る。検証の口を通す筋書きが1つでも回り切ったのに、控えが無ければ、不合格。
    loads = context.get("loads", {})
    if loads or any(state != INCOMPLETE for name, state in states.items() if name not in ("shipped", "play")):
        check, ok, message = load_time_check(loads, budgets)
        checks_total += 1
        facts.append(f"{check}_min={min(filter(is_number, loads.values()), default=None)} {check}_all={'/'.join(str(value) for value in loads.values())}")
        if not ok:
            print(f"  web_smoke: [load] {message}")
            problems_total += 1
            failed.append(f"load.{check}")

    word = {OK: "ok", FAIL: "failed", INCOMPLETE: "incomplete"}
    summary = f"scenarios={len(names)} " + " ".join(f"{name}={word[states[name]]}" for name in names)
    if facts:
        summary += " " + " ".join(facts)
    summary += f" checks={checks_total} problems={problems_total}"
    if failed:
        summary += " failed=" + ",".join(failed)
    if incomplete:
        summary += " incomplete=" + ",".join(incomplete)
        if not failed and any(entry.endswith("." + SLOW_ENVIRONMENT) for entry in incomplete):
            summary += f" reason={SLOW_ENVIRONMENT}"
    (WORK / "summary.json").write_text(json.dumps({"states": {n: word[s] for n, s in states.items()}, "failed": failed, "incomplete": incomplete, "html_sha256": html_sha256}, indent=1) + "\n", encoding="utf-8")
    # 問題のある筋書きが1つでもあれば、問題あり（1）。回り切れない筋書き（2）が並んでも、「環境が遅い」のせいに読ませない。
    return finish("web_smoke", FAIL if failed else max(states.values()), summary)


if __name__ == "__main__":
    sys.exit(main())
