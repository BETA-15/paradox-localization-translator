# 不変条件とテストの対応表

README.md と CHANGELOG.md に書かれた約束ごと（利用者に約束している動き）を一覧にし、それを確かめる pytest があるかを表にしたものです。main.py を分ける前の安全網として使います。

- 作成：2026-10-06（v0.11.77 時点、main `a6e431e`）
- 「テスト」欄はテスト関数名です。新しく足したテストの docstring には、この表の番号（INV-NN）を書いています。
- 「状態」欄：**あり**＝確かめるテストがある／**一部**＝一部だけ確かめている／**なし**＝テストがない。「追加前」は今回の追加より前の状態です。
- 約束ごとを変えたときは、この表とテストを一緒に直してください。

## 集計

| | 項目数 | あり | 一部 | なし |
|---|---|---|---|---|
| 追加前 | 57 | 28 | 2 | 27 |
| 追加後 | 57 | 50 | 1 | 6 |
| v0.11.78 | 57 | 51 | 0 | 6 |

「テストなし」（なし＋一部）は 29 件（51%）から 7 件（12%）になりました。v0.11.78 で INV-03 の不具合を直し、6 件（11%）です。

## 翻訳と構文の保護

| 番号 | 約束ごと（出典） | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-01 | 翻訳中はゲーム構文をプレースホルダに置き換えて保護し、あとで元に戻す（README「Paradoxゲーム構文を保護」） | `test_translator_core.py::test_placeholder_round_trip` | あり | あり |
| INV-02 | README に挙げた構文（`[...]`、`$...$`、`£...£`、`@...!`、`§Y…§!`、`#tooltip;…#!`、`\n`）をすべて保護する（同上） | `test_invariants_core.py::test_all_documented_syntax_forms_are_protected_and_restored` | なし | あり |
| INV-03 | LLM が記号を多少崩しても復元する救済処理がある（同上） | `test_restore_rescues_placeholder_with_broken_suffix`、`test_unknown_placeholder_index_is_left_visible_for_qa`、`test_restore_rescue_keeps_following_text` | なし | あり（v0.11.78 で修正。下の「見つかった不具合」） |
| INV-04 | 訳文中の `"` はエスケープして YAML を壊さない | `test_written_values_escape_quotes_without_double_escaping` | なし | あり |
| INV-05 | 日本語 YAML に残った英語を未翻訳として検出する（README「未翻訳箇所の自動修復」） | `test_english_left_in_japanese_output_is_untranslated` | 一部 | あり |
| INV-06 | 「翻訳成功」として誤ってキャッシュされた英語原文を不良キャッシュとして再翻訳する（同上） | `test_cached_english_source_is_rejected_as_bad_cache` | なし | あり |
| INV-07 | 出力を変える設定（プロバイダ・モデル・用語集・翻訳モードなど）が違えばキャッシュを分ける | `test_cache_key_changes_with_settings_that_change_output` | なし | あり |
| INV-08 | Mod 更新後、新規・変更・削除されたキーと新規ファイルを判定する（README「Mod更新時の差分翻訳」） | `test_source_manifest_diff_reports_added_changed_removed_and_new_files` | なし | あり |
| INV-09 | 日本語出力に無いキーだけを欠落とし、別の日本語ファイルにあるキーは欠落にしない | `test_missing_translation_keys_use_all_japanese_files` | なし | あり |
| INV-10 | 生成した日本語 YAML は english・simp_chinese のフォルダや localization 直下に置かない | `test_generated_japanese_files_never_share_source_language_folder` | なし | あり |
| INV-11 | 状態の JSON は一時ファイル経由で置き換え、壊れていれば既定値で読む | `test_broken_json_falls_back_and_save_leaves_no_temp_file` | なし | あり |
| INV-52 | Mod ごと・翻訳ジョブごとにキャッシュを分け、混ざらない（README「翻訳ごとの独立キャッシュ」） | `test_main_state.py::test_each_mod_and_translation_job_gets_isolated_cache_without_mixing` | なし | あり |
| INV-55 | 差分翻訳では追加・変更された箇所だけを LLM へ送り、ほかはキャッシュを使う（README「Mod更新時の差分翻訳」） | `test_translator_core.py::test_differential_translation_sends_only_added_and_changed_entries` | なし | あり |

## QA と自動修復（v0.11.70〜0.11.73）

| 番号 | 約束ごと（出典） | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-12 | 修復前にバックアップと復元用マニフェストを作り、修復後に再 QA する（v0.11.70） | `test_translator_core.py::test_auto_qa_repair_backs_up_retranslates_and_adds_missing_key` | あり | あり |
| INV-13 | 注意・警告は自動で変えず、修復可能なエラーだけを直す（v0.11.71、v0.11.73） | `test_auto_repair_never_changes_warnings_or_notices`、`test_manual_auto_repair_counts_proper_name_as_notice_not_warning` | 一部 | あり |
| INV-14 | 機械修復は、挿入位置が一意に決まる端の変数・タグだけを直す | `test_mechanical_token_repair_only_restores_unambiguous_edge_tokens` | なし | あり |
| INV-15 | LLM の再翻訳結果は、変数・タグの一致と未翻訳でないことを確かめてから書き込む | `test_auto_repair_rejects_llm_output_that_breaks_tokens` | なし | あり |
| INV-16 | エラーが減らなかったら修復前へ差し戻す。新しく作った出力なら消す（v0.11.70） | `test_auto_repair_rolls_back_when_errors_do_not_decrease`、`test_manual_auto_repair_removes_created_output_when_it_did_not_help` | なし | あり |
| INV-17 | ファイル単位の失敗はスキップして残りを続ける（v0.11.71） | `test_manual_auto_repair_continues_after_file_failure` | あり | あり |
| INV-18 | 修復可能なエラーが無いときや処理中は自動修復ボタンをグレーアウトする（v0.11.71） | `test_qa_auto_repair_button_gate_requires_repairable_error` | あり | あり |
| INV-19 | QA 修正は専用コントローラーで止められ、通常翻訳の停止が優先される（v0.11.72） | `test_manual_auto_repair_honors_dedicated_stop_controller`、`test_translation_stop_keeps_priority_over_qa_repair_controller`、`test_translation_stop_routes_to_dedicated_qa_controller_when_qa_is_active` | あり | あり |
| INV-20 | QA 修正の段階（バックアップ・機械修復・再翻訳・再 QA など）を表示する（v0.11.72） | `test_manual_auto_repair_reports_file_and_stage_progress` | あり | あり |
| INV-21 | 中国語原文と同じ人物名・王朝名は未翻訳エラーではなく「注意」にする（v0.11.70、v0.11.73） | `test_qa_downgrades_unchanged_chinese_proper_name_to_notice`、`test_qa_keeps_unchanged_chinese_sentence_as_repairable_error`、`test_qa_severity_group_keeps_notice_separate_from_warning` | あり | あり |
| INV-22 | QA ログに原文・日本語本文を保存しない（v0.11.68） | `test_qa_log_payload_has_diagnostics_without_localization_text`、`test_qa_log_payload_counts_notice_separately`、`test_qa_log_payload_includes_auto_repair_diagnostics` | あり | あり |
| INV-23 | QA ログはボタン操作のときだけ書き出し、QA 前はボタンをグレーアウトする（v0.11.68） | `test_qa_log_is_written_only_by_export_action`、`test_qa_log_button_is_disabled_without_results_and_enabled_with_results` | あり | あり |
| INV-51 | 用語集の訳語が訳文に無ければ警告にする（自動修復はしない） | `test_glossary_term_missing_from_translation_is_a_warning_not_an_error` | なし | あり |

## バックアップと復元

| 番号 | 約束ごと（出典） | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-24 | Mod へ書き込む前に localization 全体をマニフェスト付きで保存する。localization が無い Mod でもその旨を記録する（v0.11.75、README「Steam Workshop Modへの直接上書き」） | `test_overwrite_snapshot_copies_whole_localization_with_manifest_and_generation`、`test_snapshot_of_mod_without_localization_records_that_it_did_not_exist` | なし | あり |
| INV-25 | 上書きバックアップは対象 Mod ごとに第N回と数える | `test_overwrite_snapshot_copies_whole_localization_with_manifest_and_generation` | なし | あり |
| INV-26 | 復元の前に今の localization 全体を「復元前退避」へ保存する。確認で「いいえ」なら何も変えない | `test_exact_restore_saves_current_state_first_then_replaces_localization`、`test_restore_is_cancelled_without_touching_files` | なし | あり |
| INV-27 | 完全バックアップの復元は localization をそっくり当時に戻す（後から足したファイルは消える） | `test_exact_restore_saves_current_state_first_then_replaces_localization` | なし | あり |
| INV-28 | 旧形式の部分バックアップは保存済みのファイルだけを戻し、後から作ったファイルは消さない | `test_legacy_partial_restore_only_puts_back_saved_files` | なし | あり |

## 日本語化 Mod と元 Mod への上書き

| 番号 | 約束ごと（出典） | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-29 | 後順位の日本語化 Mod を選んだら、隠している側のファイルへ完成済み翻訳を反映し、判定キャッシュを無効にする（v0.11.75） | `test_effective_stale_same_path_translation_is_preferred_for_overwrite`、`test_full_stale_translation_overwrite_replaces_masking_file_and_invalidates_cache` | あり | あり |
| INV-30 | 日本語化 Mod へは差分キーだけを書き、既存の日本語訳は維持する。差分が無ければ何も書かない（README「7. Modへ反映」） | `test_external_gap_overwrite_writes_only_gap_keys_and_backs_up_first`、`test_external_gap_overwrite_refuses_without_gap_keys` | なし | あり |
| INV-31 | 日本語化 Mod に無いキーは専用の追加ファイルへ足す | `test_external_gap_overwrite_writes_only_gap_keys_and_backs_up_first` | なし | あり |
| INV-32 | 元 Mod へ直接上書きするときは、置き換える既存ファイルを先にバックアップする | `test_source_mod_overwrite_backs_up_existing_files_before_replacing` | なし | あり |
| INV-33 | 書き込む前に、後順位 Mod の同じパスで隠されないかを確かめる（v0.11.75） | `test_later_stale_translation_with_same_virtual_path_is_detected`、`test_same_path_in_earlier_mod_does_not_mask_source` | あり | あり |

## 日本語化 Mod の判定（v0.11.60〜0.11.62）

| 番号 | 約束ごと | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-34 | 有効キー100件以上は有効共通200件以上かつ双方向40%、100件未満は元 Mod 側20%（README「自動調査の判定について」） | `test_large_partial_translation_passes_candidate_side_40_percent`、`test_large_relation_requires_200_effective_keys`、`test_small_source_keeps_20_percent_gate`、`test_translation_shape_20_and_80_percent_boundaries`、`test_multi_translation_*` | あり | あり |
| INV-35 | ゲーム本体の未変更キーと、原文が食い違うキーは関連の根拠にしない。Mod 名やフォルダ名だけで関連付けない | `test_ercf_ditn_vanilla_carryover_is_not_relationship_evidence`、`test_candidate_source_text_mismatch_removes_shared_keys`、`test_base_translation_is_not_linked_by_folder_name_alone`、`test_self_localized_mod_is_not_external_translation_without_explicit_evidence` ほか | あり | あり |
| INV-36 | `l_english` に日本語を書く旧式の日本語化を警告し、中国語を日本語と取り違えない | `test_legacy_japanese_in_l_english_is_reported_as_warning`、`test_chinese_text_is_not_mistaken_for_legacy_japanese`、`test_normal_english_mod_has_no_translation_warning`、`test_outdated_native_japanese_candidate_gets_unresolved_source_warning`、`test_warning_status_is_restored_after_later_status_refinement` | あり | あり |
| INV-47 | 判定方式を変えたら古い判定キャッシュを使わない。保存は軽量形式で世代を記録する（v0.11.61、v0.11.65） | `test_relation_algorithm_change_invalidates_old_status_cache_generation`、`test_compact_translation_status_result_keeps_gap_identity_without_source_text`、`test_translation_status_save_writes_current_generation_and_compact_rows`、`test_translation_status_save_schedule_coalesces_rapid_updates` | あり | あり |

## 読み込み・キュー・状態

| 番号 | 約束ごと | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-37 | Victoria 3 の `.metadata/metadata.json` から Mod 名を取り、壊れた JSON でも名前を回収する（v0.11.64） | `test_detect_mod_name_*`（4件） | あり | あり |
| INV-38 | 重なった BOM を直し、出力を UTF-8 BOM にそろえる（v0.11.63） | `test_decode_mixed_utf8_and_utf16le_bom`、`test_run_translation_recovers_mixed_bom_and_normalizes_output` | あり | あり |
| INV-39 | 読めないファイルはスキップして残りを続ける（v0.11.63、v0.11.67） | `test_run_translation_skips_unreadable_file_and_continues` | あり | あり |
| INV-40 | 接続障害で全キーを1件ずつ再試行せず、一巡後に失敗項目だけを再試行する（v0.11.63） | `test_provider_failure_defers_remaining_jobs_without_retrying_every_key`、`test_queue_continues_then_retries_only_failed_item` | あり | あり |
| INV-41 | 壊れたアプリの重要 JSON は `*.corrupt_日時` へ退避する（v0.11.59） | `test_malformed_persistent_json_is_quarantined` | あり | あり |
| INV-42 | キュー項目は安定 ID で扱い、並べ替えに左右されない（v0.11.59） | `test_queue_item_ids_survive_reordering` | あり | あり |
| INV-43 | GUI イベントは1回あたり最大200件・約12ms で区切る（v0.11.59） | `test_event_budget_stops_by_count`、`test_event_budget_stops_by_elapsed_time` | あり | あり |
| INV-44 | 処理中は競合するキュー操作をグレーアウトする（v0.11.59） | `test_normal_queue_locks_while_translation_is_running` ほか3件、`test_busy_ui_greys_out_conflicting_normal_controls` | あり | あり |
| INV-45 | 終了時は保存してから正常終了を記録し、強制終了では記録しない（v0.11.59） | `test_clean_exit_saves_then_writes_clean_marker`、`test_forced_exit_does_not_write_clean_marker` | あり | あり |
| INV-46 | ログを種類別フォルダへ移し、同名は上書きせず連番を付ける。診断 ZIP は過去の ZIP を入れない（v0.11.69） | `test_log_category_mapping_covers_each_global_log_type`、`test_existing_logs_are_moved_by_category_without_overwrite`、`test_diagnostics_collects_category_logs_but_not_previous_diagnostic_zips` | あり | あり |
| INV-57 | 翻訳・診断・復元・上書き中は保存場所の変更をグレーアウトする（v0.11.59） | `test_main_state.py::test_data_root_change_is_disabled_during_active_operations_and_reenabled_when_idle` | なし | あり |
| INV-53 | 翻訳中の設定変更は、次の安全なバッチ境界から反映する（README「複数Mod翻訳キュー」） | `test_main_state.py::test_runtime_setting_changes_apply_from_next_safe_batch_boundary` | なし | あり |
| INV-56 | 翻訳状況の検索語は再起動・復元・新規調査で引き継がない（v0.11.66） | `test_main_state.py::test_mod_status_search_is_not_inherited_across_restart_restore_and_new_scan` | なし | あり |
| INV-54 | 「セーブして中断」と次回起動時のセッション復元（README「複数Mod翻訳キュー」） | `test_main_state.py::test_save_and_stop_and_exit_restore_interrupted_work_via_workspace`、`test_main_state.py::test_session_fallback_respects_saved_at_ns_and_declining_prevents_reoffer` | なし | あり |
| INV-59 | `checkpoint` の `runtime_settings` は 6 キー許可リスト（`provider`, `model`, `preset`, `dual_source`, `batch_size`, `workers`）のみを保存し、`api_key`・`url`・`glossary`・`term_meta` を含めない。`session.json`・`resume_state.json` は保存直前と起動時 1 回の掃除で秘密キーのみ再帰除去する（秘密キーが無いファイルは書き換えず、通常の `settings.url` は変えない）。診断 ZIP の 2 JSON では秘密キー除去に加え、URL 欄（スキーム省略を含む）および URL 文字列についてスキーム・ホスト・ポート・パスを残し、ユーザー情報と fragment は落とし、問い合わせ引数は許可リスト（`model`・`api-version`／`api_version`、小文字・ハイフン／アンダースコア同一視）以外の値を `REDACTED` に伏せ、解析不能な URL は固定伏せ字（`[REDACTED_URL]`）にする（URL 以外の普通の文字列は変えない）。さらに、環境変数・画面入力を問わず制御文字を含む API キーやユーザー情報（`user:pass@`）を含む接続先 URL は値を含まない固定文の `ValueError` で拒否し、`record_error` 書き込み直前・`translation_error_report.json`（過去 `attempts` を含む再保存時）・診断 ZIP のログ・QA 等テキスト同梱（元のログファイル自体は書き換えない）では共通の伏せ関数（`redact_sensitive_text`）で `Bearer` の後の値・キー用ヘッダー値・URL の `user:pass@` を `[REDACTED]` に伏せる。接続先 URL の検査は通信層（`urllib.request.Request`）が % を復号して使う接続先の形で行い、`%40`・`%3A`・空白・制御文字を含む接続先も同じ固定文で拒否する（Basic 認証の URL は非対応）。伏せは行内に限り、`authorization`・`api_key` 等の一般語はヘッダーの形（行頭・クォートした名前・詰めた `Name=value`・`Bearer`／`Basic` が続く形）だけを伏せ、説明文・Mod パス・値が空のヘッダー行の次行は変えない（行の途中の `Name: value` は、値が 16 字以上で数字・`-`・`_` を含む鍵らしい形のときだけ伏せる。伏せ済みの値は二度伏せない）。`http.client` の値入り例外ラベル（`Invalid header value`・`URL can't contain control characters.`・`Tunnel host can't contain control characters`）の直後に引用された値は、ヘッダー名や `Bearer` が無くても行内で丸ごと伏せる（旧版が書いたログ・`attempts` 向け）。閉じ引用符は「開きと同じ数のバックスラッシュが付いた最初の同じ引用符」とし、そう読めない（値の中のエスケープされた引用符かもしれない・閉じ引用符が無い）ときは論理行末（CRLF・CR・LF）まで伏せる。この走査は反復で行い、再帰の深さは入力に依らない。URL の認証部（`scheme://…@`、方式なしの `user:pass@host:port`・`user:pass@host/…`）は、名前の長さに上限を置かない左から右への走査（`_redact_userinfo`）で伏せ、区切りの無い長い行や `@` が大量の行でも時間が長さにほぼ比例する（判定の規則は元の正規表現と同じ）。ZIP 内のログはテキスト扱いで、境界不明の行は後続も伏せるため、その行を構造化 JSON として読めない場合がある。伏せ処理が失敗したログは元の内容を入れず `skipped_logs` に `redaction_failed` を記録して続け、`translation_error_report.json` の再保存では伏せに失敗した文字列値を固定の `[REDACTED]` に置き換えて保存を完了する。診断 ZIP のログ同梱は 1 ファイルずつ上限（`DIAGNOSTIC_LOG_MAX_BYTES`＝5 MB）+1 バイトまで読み、UTF-8／BOM 付き UTF-8・UTF-16・UTF-32 を復号して伏せ、NUL を含む・復号できない・上限超過・読めないファイルは中身を入れず `diagnostics.json` の `skipped_logs`（パスと理由 `binary`／`undecodable`／`too_large`／`unreadable`）へ記録し、ZIP 全体は止めない。POSIX 環境では新規作成するログファイルと診断 ZIP、および移行・保存先変更でコピーしたログ（`ログ/` 配下のログ・診断 ZIP・クラッシュ報告の写し、内容と mtime は保持）も `0600` とし、既存ファイルへの追記時権限や移行元ファイル・ログ以外のコピー・フォルダ権限は変えない（Windows 等では何もしない）。また、翻訳中のファイル例外を `checkpoint` へ載せる際も保存前に `redact_sensitive_text` を通し（画面通知と同じ伏せ済み文を使う）、診断 ZIP の `session_sanitized.json`・`resume_state_sanitized.json` では既知欄だけでなく全文字列値へ `redact_sensitive_text` を適用する（秘密を含まない例外文は読める形で残す）。さらに、`core.redact_sensitive_text` 自体で例外値・ヘッダー・`Bearer`・userinfo の伏せを全文へ先に行ったうえで 1 パス区間分割により文中 URL（英字始まり `scheme://` から空白・引用符・囲み記号直前まで、authority 先頭の IPv6 等 `[...]` と既伏せ `[REDACTED]@` 直後の `[...]` は含め、末尾 `, ; .` 除外）を切り出し、先に `#` 以降の断片を捨てたうえでクエリ値も `core.SAFE_DIAGNOSTIC_URL_QUERY_KEYS`（`model`・`api_version`、`main._is_safe_diagnostic_query_param` から共通参照）以外を `REDACTED` に伏せ、`checkpoint`・`record_error`・ログ・診断 ZIP で規則を一貫させる（番兵なし・線形時間）。方式なし接続先で認証部がある形（`user:pass@host?…` やポート・パス＋`?…`）も認証部を伏せ、`?` 以降は URL 区間と同じ `#` 断片除去＋クエリ許可リストで処理する。さらに、方式も認証部も無い接続先のうち具体的なホスト形（FQDN〔末尾ラベル英字 2 字以上または `xn--` Punycode、末尾ドット可〕・IPv4・IPv6 `[...]`〔IPv4 射影を含む〕・`localhost`・英字を含む単一ホスト名＋有効ポート、任意で先頭 `//`・ラベル前置 `name:`・パス内 `@` や `:` 付き）に ASCII 印字文字始まりの `?query` または `?#fragment` が続く形も、`scheme://` と同じ単一 1 パス線形走査（`_split_url_spans`）で先に始まる側の URL 区間として丸ごと切り出し、同じ `#` 断片除去＋クエリ許可リスト＋安全項目名/値規則へ通す（クエリ値に `https://…` 等が続く形も含め 1 回目で伏せて二重適用も冪等、`?#…` は `#` 以降を落とす。単一語 `host?key=x`・authority に `@` を含むメールアドレス `someone@example.com?…`・バージョン番号 `v0.13.8?…`・時刻 `12:34?56`・非 ASCII 質問文・`?!`／`??` のみ・単一 `/` 始まりのファイルパス等は変えない）。URL 区間の許可クエリ（`model`・`api_version`）も安全な文字集合（`[A-Za-z0-9._~%+/:-]*`）だけの値に限り残し、境界不明な値は `REDACTED` にする。またクエリ項目名（`=` の左）が安全な文字集合（`[A-Za-z0-9._~%+-]*`）でない場合は項目全体を `REDACTED` にして名前も出さない | `test_main_state.py::test_process_file_checkpoint_excludes_api_key_and_term_meta`、`test_main_state.py::test_collect_error_logs_sanitizes_nested_secrets_in_session_and_resume_zip`、`test_main_state.py::test_collect_error_logs_redacts_schemeless_fragment_and_unparseable_urls`、`test_main_state.py::test_collect_error_logs_url_query_uses_allowlist`、`test_main_state.py::test_startup_scrub_removes_persisted_secrets_without_touching_clean_files`、`test_main_state.py::test_startup_scrub_and_session_save_preserve_harmless_hyphenated_keys`、`test_log_redaction.py::test_control_char_api_key_preflight_and_translation_never_leak_secret`、`test_log_redaction.py::test_control_char_api_key_same_fixed_error_from_env_and_ui_input`、`test_log_redaction.py::test_normal_api_key_still_works_normally`、`test_log_redaction.py::test_record_error_and_diagnostic_zip_redact_secrets_in_logs`、`test_log_redaction.py::test_save_error_report_redacts_legacy_attempts_on_resave`、`test_log_redaction.py::test_portless_userinfo_url_never_leaks_password`、`test_log_redaction.py::test_diagnostic_zip_decodes_or_skips_logs_per_file`、`test_log_redaction.py::test_base_url_rejects_authority_as_transport_decodes_it`、`test_log_redaction.py::test_base_url_keeps_ordinary_urls`、`test_log_redaction.py::test_redaction_keeps_harmless_text_and_stays_within_line`、`test_log_redaction.py::test_redaction_still_hides_header_shaped_secrets`、`test_log_redaction.py::test_redaction_is_idempotent`、`test_log_redaction.py::test_redaction_hides_token_like_values_after_general_names_mid_line`、`test_log_redaction.py::test_redaction_hides_whole_value_after_http_client_exception_labels`、`test_log_redaction.py::test_redaction_of_exception_value_keeps_harmless_text`、`test_log_redaction.py::test_legacy_header_value_exceptions_hidden_in_zip_and_report_resave`、`test_log_redaction.py::test_exception_value_hidden_at_any_quoting_depth`、`test_log_redaction.py::test_exception_value_boundaries_and_logical_line_ends`、`test_log_redaction.py::test_legacy_exception_values_hidden_in_zip_and_report_for_any_line_ending`、`test_log_redaction.py::test_many_exception_labels_on_one_line_do_not_depend_on_recursion_depth`、`test_log_redaction.py::test_many_exception_labels_in_zip_and_report_resave`、`test_log_redaction.py::test_redaction_failure_skips_log_and_replaces_report_value`、`test_log_redaction.py::test_redaction_time_stays_linear_on_long_unbroken_lines`、`test_log_redaction.py::test_bounded_userinfo_patterns_still_redact`、`test_log_redaction.py::test_long_schemeless_user_name_is_still_redacted`、`test_log_redaction.py::test_long_url_scheme_is_still_redacted`、`test_log_redaction.py::test_userinfo_scan_time_stays_linear_with_many_at_signs`、`test_log_redaction.py::test_userinfo_scan_matches_original_unbounded_patterns`、`test_log_permissions.py::test_new_logs_and_diagnostic_zip_are_created_0600_under_umask_022`、`test_log_permissions.py::test_appending_to_existing_logs_preserves_existing_permissions`、`test_log_permissions.py::test_non_posix_platform_uses_standard_open_without_posix_chmod`、`test_log_permissions.py::test_legacy_migration_and_data_root_relocation_copy_logs_as_0600_without_touching_others`、`test_log_permissions.py::test_copy_private_log_rejects_samefile_and_special_file_without_modifying_source`、`test_log_permissions.py::test_copy_private_log_failure_leaves_existing_destination_intact_and_cleans_temp`、`test_log_permissions.py::test_data_root_relocation_does_not_chmod_symlink_outside_log_dir_pointing_to_log`、`test_log_permissions.py::test_data_root_relocation_non_posix_skips_resolve_and_private_copy`、`test_log_permissions.py::test_copy_private_log_handles_255_byte_filename_and_closes_fd_on_src_open_error`、`test_log_permissions.py::test_native_crash_import_uses_private_copy_and_preserves_samefile_source`、`test_log_redaction.py::test_checkpoint_file_error_redacts_secrets_and_keeps_plain_error`、`test_log_redaction.py::test_diagnostic_zip_redacts_all_string_values_in_legacy_session_and_resume`、`test_log_redaction.py::test_inline_url_query_redacted_across_checkpoint_zip_and_record_error`、`test_log_redaction.py::test_url_span_boundaries_and_fragments_redacted_cleanly`、`test_log_redaction.py::test_url_span_redaction_stays_linear_on_200kb_adversarial_inputs`、`test_log_redaction.py::test_ipv6_url_authority_and_header_before_url_redaction`、`test_log_redaction.py::test_header_value_ipv6_url_redacted_as_whole_while_plain_token_delimiter_preserved`、`test_log_redaction.py::test_scheme_userinfo_stays_within_authority_before_query_and_fragment`、`test_log_redaction.py::test_schemeless_userinfo_with_query_redacts_userinfo_and_query_preserving_plain_text`、`test_log_redaction.py::test_schemeless_enclosed_repeated_urls_stay_linear_and_redacted`、`test_log_redaction.py::test_allowlisted_query_values_require_safe_characters`、`test_log_redaction.py::test_unsafe_query_param_names_are_redacted_as_whole`、`test_log_redaction.py::test_schemeless_host_without_userinfo_redacts_query_preserving_plain_text`、`test_log_redaction.py::test_schemeless_host_query_redaction_stays_linear_on_long_inputs`、`test_log_redaction.py::test_schemeless_redaction_stop_fixes_idempotency_fragment_prefix_at_ipv4mapped_and_extras` | なし | あり |
| INV-60 | `workspace_state.json` の復元で通常・中国語キューの位置は `bool` 以外の `int` と整数文字列の非負値だけを受け付け、`0` は `0` のまま戻し、`None`・欠損・`1.5`・`1e309`・負の数・不正値は `-1` として後の復元処理を継続する | `test_main_state.py::test_workspace_restore_preserves_zero_queue_index_and_defaults_missing_to_minus_one`、`test_main_state.py::test_workspace_restore_rejects_invalid_queue_index_values_and_continues` | なし | あり |
| INV-61 | URL 欄（翻訳・監視、プロバイダーごとのベース URL・カスタム URL を含む）は、①入力の入口（URL 欄の FocusOut・Enter〔FocusIn 時の値を記憶し未編集なら検査せず、編集後の拒否時は FocusIn 時の値へ戻す〕、設定の適用、プロフィール保存〔新規・別名・上書き〕、翻訳開始、事前確認〔翻訳開始・事前確認の拒否では欄・メモリを書き換えず案内して止めるだけ〕）で `core.validate_endpoint_url_for_save`（先頭 `^[A-Za-z][A-Za-z0-9+.-]*://` 判定と `//` 除去を `_parse_endpoint_url_parts` へ一元化し、`_base_url_for_provider` の userinfo 判定と `core.is_safe_diagnostic_query_param` を再利用）によりユーザー情報（`user:pass@` 等、`%40`・`%3A` 復号後を含む）や `model`・`api_version` 以外のクエリを拒否し、値を表示せず「認証情報は URL に入れず、API キー欄へ」と案内（11 言語）して欄を直前の有効値へ戻す（`?model=…&api_version=…` だけの URL は保存できる）。②すべての保存（15 秒の `workspace_state.json` 自動保存、モデル取得後の設定保存、復元辞退の再保存、プロフィール一括再保存、`session.json`・`resume_state.json`・設定保存）の直前にも URL を検査し、不正ならその URL は書かず、書き込み先ファイルにディスク上で既にある URL 欄の値（プロフィールは項目ごと）をそのまま残し、無ければ既定 URL にする（ほかの欄は普通に書き、メモリと画面の値は変えない。これにより既存ファイルの値を書き換えず、別ファイルへの転記や新規ファイルへの不正 URL 書き込みも起きない）。③データ保存先の切替時はメモリ上の URL が不正なら新しい保存先へ書く前にそのプロバイダーの既定 URL へ戻し、旧保存先のファイルは触らない。④不正 URL を含む旧プロフィールの適用はプロフィールを丸ごと拒否し、値を出さずに案内して現在の接続設定一式とプロフィールファイルをそのまま保つ（パス内の秘密は対象外） | `test_url_field_validation.py::test_core_validate_endpoint_url_for_save_rules`、`test_url_field_validation.py::test_all_five_persistence_paths_reject_bad_url_and_keep_previous_valid_value`、`test_url_field_validation.py::test_allowlisted_query_url_is_saved_across_all_paths`、`test_url_field_validation.py::test_existing_files_with_secret_url_are_not_modified_on_startup_or_load`、`test_url_field_validation.py::test_scheme_detection_uses_leading_scheme_only`、`test_url_field_validation.py::test_legacy_loaded_urls_survive_autosave_and_model_fetch_while_new_edits_and_start_reject`、`test_url_field_validation.py::test_legacy_resume_decline_and_profile_bulk_resave_preserve_legacy_urls`、`test_url_field_validation.py::test_legacy_profile_with_bad_url_is_rejected_whole_without_mixing_settings`、`test_url_field_validation.py::test_data_root_switch_without_copy_does_not_leak_legacy_urls_to_new_root`、`test_url_field_validation.py::test_workspace_legacy_url_does_not_bleed_into_preferences_and_keeps_both_files`、`test_url_field_validation.py::test_newly_created_files_and_unsaved_edits_never_write_rejected_url`、`test_url_field_validation.py::test_unmodified_focus_and_start_rejection_preserve_legacy_url_and_edits_restore_focus_in` | なし | あり |

## LLM への接続（v0.11.74〜0.11.77）

| 番号 | 約束ごと | テスト | 追加前 | 追加後 |
|---|---|---|---|---|
| INV-48 | ローカル・LAN の LLM へはプロキシを通さず、`http://` 省略や `/v1` 付き URL も扱う（v0.11.76） | `test_local_model_list_bypasses_system_proxy`、`test_local_llm_call_bypasses_system_proxy`、`test_local_url_without_scheme_or_with_openai_suffix_is_normalized`、`test_remote_hosts_keep_using_configured_proxy` | あり | あり |
| INV-49 | 思考過程を取り除いて訳だけを読み、切り替えられるモデルは思考をオフにする（v0.11.77） | `test_reasoning_is_stripped_from_thinking_model_output`、`test_ollama_disables_thinking_and_explains_thinking_only_models` | あり | あり |
| INV-50 | 接続確認に成功してから処理を始め、接続エラーの種類ごとに案内を分ける（v0.11.74） | `test_normal_translation_waits_for_preflight_before_creating_output`、`test_successful_preflight_runs_original_operation_on_gui_queue`、`test_lm_studio_connection_refused_uses_large_local_startup_warning` ほか3件 | あり | あり |
| INV-58 | 追加の翻訳指示はジョブを始めたときに決め、翻訳中の設定変更（INV-53）では変えない。中断して再開しても同じ指示を使う。「セーブして中断」の後、再開前に利用者が全体の欄を書き換えた場合は、編集後の指示を使う。これは利用者による変更なので INV-58 の対象外。キャッシュのキーが異なるため該当行は訳し直され、以前の指示の訳とは混ざらない。 | `test_job_rules_survive_runtime_changes_and_single_retry`、`test_settings_snapshot_frozen` | なし | あり |

## まだテストがないもの

なし（全項目にテストあり）。

## 見つかった不具合・気づき

- **INV-03：崩れたプレースホルダの救済で、直後の訳文が最大2文字消えていた（v0.11.78 で修正）。** 救済用の正規表現 `PLACEHOLDER_FALLBACK_RE` が `@@(\d+)\D{0,2}` で、崩れた閉じ記号だけでなく後ろの普通の文字まで飲み込んでいました（例：`こんにちは @@0 さん` → `こんにちは $NAME$ん`）。`@@(\d+)@?` に直し、消すのは閉じ記号の残りの `@` だけにしました。`test_restore_rescue_keeps_following_text` が `@@0`・`@@0@` と空白の有無の4つの形を確かめます。
- **INV-54（気づき）：v0.11.25（`d201640`）以降、通常は `workspace_state.json` から自動復元する。`workspace_state.json` が読めない場合や、クラッシュ時に有効な新しい候補が残った場合は、セッション経路（`session.json`／`resume_state.json`）から通常キューの予備復元を提示することがある。なおセッション経路で復元すると設定だけでなく通常キューと位置も差し替えられ、書き込み前の停止やキャッシュ欠損時は無損失とは言えない（据え置き＋説明の明文化で確定）。**
