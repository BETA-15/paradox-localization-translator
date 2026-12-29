# 訳先ごとの用語集を正しく選ぶ修正と次版の変更

[日本語](#日本語) · [English](#english) · [Deutsch](#deutsch) · [Français](#français) · [Español](#español) · [Português do Brasil](#português-do-brasil) · [Polski](#polski) · [Русский](#русский) · [Türkçe](#türkçe) · [한국어](#한국어) · [简体中文](#简体中文)

## 日本語

**訳先ごとの用語集を正しく選ぶ修正**

- **更新だけでは送信されません。再開前に用語集のファイル名と中身を確かめてください。**
- 日本語以外では、訳先用のファイルがないと自作の語が使われません。韓国語なら、韓国語の用語集を空いている名前（例 `my_korean.json`）で複製し、そのコピーを選び直してください。
- 日本語に訳すときも、別言語用の辞書は使われません。使われる辞書が変わると、再開時に翻訳済みの行も送り直し、全行分の料金がかかることがあります。

元のファイルを残し、既存のファイルは上書きしないでください。注記・別表記と表記規則のファイルがあれば、同じフォルダにそれぞれ `my_korean_variants.json`、`my_korean_notation_rules.json` として複製します。

統合候補で手直しを取り戻すには、処理を止め、バックアップ復元 → バックアップ一覧を再読込 → ファイル名で検索 → 日時・Mod・パスが合う「ファイル別の控え」を選ぶ → 変更行を見る → 選択バックアップを復元。表示は当時の変更前後です。「保存未確認の案」も復元できます。「未完了（復元不可）」は容量を確認して選択削除だけできます。復元時も今の内容を控えるため、空きが必要です。

### 用語集の選び方

中身の言語は自動判定しません。`team.ko.json` は日本語用の基準名です。韓国語では同じ場所の `team.ko_korean.json` を探します。編集や取り込みでも、ファイル名の言語が違えば書き込みを止めます。既存の語は消しません。未対応の末尾の例は `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt` です。手動QAでも訳先と異なる言語名の用語集を除外します。空欄にして適用すると次の処理から自動QAを含めて用語と付属情報を外します。

### 次版の変更

- 外側の閉じ引用符の欠けなどを検出した場合に、ファイルと行番号を知らせて出力を保留します。訳の生成に失敗した行があるファイルは既存の訳を残し、成功行はキャッシュだけに保存します。別のファイルも含め、全行成功したファイルでは手直しも置き換わります。旧キャッシュに要確認の訳が残ると、同じ記録で再開しても自動修復されず、新しい成功行もそのファイルに反映されません。
- 番号付きの行が抜けた場合、その訳が空白の場合、変数が欠落・重複した場合は、同じ実行中の同じ条件での再送を抑えます。応答全体が空なら通信処理が再試行します。語順に合わせた変数の移動と意図的な空欄を尊重し、保存できたファイルだけ差分の基準を更新します。
- 出力先の重複や中国語原文の破損を知らせ、予約ファイルと区別します。未解決と判定した項目は上書き対象から除きます。認証付きHTTPエラーにはサーバーの理由文を使わず、番号と定型の説明を記録します。診断修復では原文や訳に読めない行があれば削除と統合を保留します。
- 引用符の対応が疑わしい行は別に保存し、一括では承認できません。原文記録のない通常の既訳も自動更新します。出力・Modの訳を変更する前と復元前に控えを取り、失敗時はそのファイルを変更しません。「バックアップ復元」で差分と容量を確認でき、選んで削除するまで残ります。

### v0.13.15 をお使いの方へ

- 引用符の位置や数が疑わしいときは、原文と訳を確認するまで診断修復や上書きを控えてください。同じ場所へ再翻訳すると、途中で一部の行が失敗しても手直しした訳が置き換わる場合があります。再翻訳やModへの上書きの前に、訳とModを別の場所にコピーしてください。完了と出ても、特に中断後は原文と見比べ、抜けや変数の崩れがあれば上書きしないでください。
- モデルの変更や新しい全翻訳では全行分の料金がかかる場合があります。サービスが認証付きHTTPエラーの理由文に認証情報を含めると記録に残る可能性があります。実際の鍵の漏えいは確認していません。記録を共有する前に内容をご確認ください。
- 次版では、不良な訳を受け取った後、同じ実行内で原文と翻訳条件が同じなら、別のModや別の項目名でも再送を保留します。モデル・接続先・追加指示などの変更や、ご自身での再開によって再送され、料金が増える場合があります。再送の保留は、不良な訳が判明した時点でまだ送っていない分に限ります。
- 日本語以外の通常翻訳に日本語の用語が含まれたり、空欄にしても以前の用語が残ったりする場合があります。送信先の変更前に処理を止めて設定をご確認ください。

### 再開の試験例

4行中1行を訳したところで中断し、代役で再開しました。用語集が空欄のまま、または訳先に合うファイルを直接指定したままなら、11言語とも残り3行だけを送りました。韓国語用を選んだまま日本語を再開すると、全4行を送りました。実際の請求額は確認していません。

## English

**Selecting the correct glossary for each target language**

- **Updating alone sends nothing. Before resuming, check the glossary’s filename and contents.**
- For non-Japanese targets, custom terms need a matching file. For Korean, copy your Korean glossary to an unused name like `my_korean.json` and select the copy.
- Japanese translation skips glossaries tagged for other languages. If the glossary changes, resuming may resend completed lines and incur charges for every line.

Keep originals. Without overwriting files, copy notes and variants to `my_korean_variants.json` and notation rules to `my_korean_notation_rules.json` in the same folder.

Recovery in the combined candidate. Stop processing. Backups → Reload backups → search by filename → choose a matching File backup by date, mod and path → View changes → Restore selected backup. The comparison shows the original change. You can also restore “Write unconfirmed”. “Incomplete (cannot restore)” only supports removal. Allow space for a copy of the current file.

### File selection

Language follows the filename. Japanese uses `team.ko.json`. Korean looks for `team.ko_korean.json`. Mismatches block edits and imports, preserving existing terms. Unsupported suffixes include `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. Manual QA skips mismatched glossaries. Applying a blank field excludes terms and notes from later batches and automatic QA.

### Candidate changes

- When the app detects a malformed entry, such as a missing closing quote, it reports the file and line and holds back that file. If translation fails for any line, the previous file stays in place and successful lines go only to the cache. Files that succeed in full, including other files in the job, replace manual edits. Resuming cannot automatically fix flagged entries in an old cache. They keep new lines out of that file too.
- A missing numbered row, a blank translation in a numbered row or a missing or duplicated variable prevents automatic resubmission of the same text with the same settings during that run. A completely empty response still triggers network retries. The app accepts reordered arguments and intentional blanks, updates comparisons for saved files, flags output conflicts and damaged Chinese sources, and distinguishes reserved files.
- Items identified as unresolved are excluded from overwrite. Authenticated HTTP errors use the status code and standard text without the server’s reason phrase. Diagnostic repair suspends deletion and consolidation if a source or translation line cannot be read.
- Rows with uncertain quotes are saved separately and require individual approval. Normal translations update even without source history. Before changing or restoring an existing output or mod translation, the app saves a copy. If this fails, that file stays unchanged. View changes and size under Backups. Copies remain until you delete them.

### For v0.13.15 users

- If quotation marks look wrong, avoid diagnostic repair and overwriting until you have checked both the source and the translation. Retranslating to the same location can replace manual edits even if some lines fail. Copy both the translations and the mod elsewhere before retranslating or overwriting. Even after a completion message, check for missing lines and damaged variables, especially after resuming. Stop before overwriting if anything is wrong.
- Changing models or starting a fresh full translation may incur charges for every line. If a service echoes credentials in the reason phrase of an authenticated HTTP error, they could appear in logs. We have no confirmation of any actual key exposure. Review logs before sharing them.
- In the next version, after an invalid translation, the app holds further requests for the same text and translation settings within that run, even across mods or entry names. Changing the model, endpoint or instructions, or explicitly resuming, may resend text and incur additional charges. The hold applies only to requests still unsent when an invalid translation is detected.
- Normal translation may send Japanese terms for other languages or retain old terms after clearing the field. Stop and check settings before changing endpoints.

### Simulated restart

After 1 of 4 lines, resuming with no glossary or a directly selected matching file sent 3 lines in all 11 languages. Japanese with a Korean file sent all 4. Charges were not measured.

## Deutsch

**Das richtige Glossar für jede Zielsprache**

- **Das Update allein sendet nichts. Prüfen Sie vor dem Fortsetzen den Dateinamen und den Inhalt des Glossars.**
- Für alle Zielsprachen außer Japanisch werden Ihre eigenen Begriffe nur mit einer passenden Sprachdatei verwendet. Für Koreanisch kopieren Sie Ihr koreanisches Glossar unter einem freien Namen wie `my_korean.json` und wählen dann die Kopie aus.
- Auch für Japanisch werden anderssprachig gekennzeichnete Glossare ausgeschlossen. Ändert sich das verwendete Glossar, können beim Fortsetzen bereits übersetzte Zeilen erneut gesendet und alle Zeilen berechnet werden.

Behalten Sie die Originale und überschreiben Sie keine Dateien. Kopieren Sie gegebenenfalls die Datei mit Anmerkungen und Varianten als `my_korean_variants.json` und die mit Schreibregeln als `my_korean_notation_rules.json` in denselben Ordner.

Wiederherstellung im Gesamtkandidaten. Vorgang stoppen. Sicherungen → Sicherungen neu laden → nach Dateinamen suchen → Dateisicherung nach Datum, Mod und Pfad auswählen → Änderungen → Ausgewählte Sicherung wiederherstellen. Angezeigt wird die damalige Änderung. „Speichern unbestätigt“ ist wiederherstellbar. „Unvollständig (nicht wiederherstellbar)“ lässt sich nur löschen. Platz für die aktuelle Kopie freihalten.

### Auswahl des Glossars

Die Sprache des Inhalts wird nicht automatisch erkannt. Die App behandelt `team.ko.json` als japanische Basisdatei und sucht für Koreanisch im selben Ordner nach `team.ko_korean.json`. Eine abweichende Sprachkennung sperrt Bearbeitung und Import. Vorhandene Einträge bleiben erhalten. Nicht unterstützte Endungen sind etwa `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. Auch die manuelle Prüfung schließt Glossare mit einer anderen Sprachkennung aus. Ein leeres Feld entfernt nach Übernahme Begriffe und Hinweise für folgende Aufträge und automatische Prüfungen.

### Änderungen im Entwurf

- Wenn die App einen beschädigten Eintrag erkennt, meldet sie Datei und Zeile und hält die Ausgabe zurück. Scheitert die Übersetzung einer Zeile, bleibt die bisherige Datei erhalten. Erfolgreiche Zeilen landen nur im Cache. Jede vollständig übersetzte Datei ersetzt auch manuelle Änderungen. Markierte Fehler im alten Cache bleiben beim Fortsetzen bestehen und verhindern, dass neue Zeilen in diese Datei gelangen.
- Fehlt eine nummerierte Zeile, ist ihre Übersetzung leer oder fehlen Variablen bzw. sind sie doppelt, wird derselbe Text bei gleichen Einstellungen im laufenden Vorgang zurückgestellt. Bei völlig leerer Antwort erfolgen weitere Verbindungsversuche. Geänderte Argumentreihenfolgen und absichtliche Leerstellen sind zulässig. Nur gespeicherte Dateien aktualisieren den Vergleichsstand.
- Die App meldet gleiche Ausgabeziele und beschädigte chinesische Quellen, erkennt reservierte Dateien und schließt als offen erkannte Einträge vom Überschreiben aus. Bei authentifizierten HTTP-Fehlern ersetzt der Standardtext zum Statuscode den Fehlergrund des Servers. Bei unlesbaren Zeilen im Original oder in der Übersetzung setzt die Diagnose das Löschen und Zusammenführen aus.
- Bei unklaren Anführungszeichen werden Vorschläge separat gespeichert und einzeln bestätigt. Normale Übersetzungen werden auch ohne Quellverlauf aktualisiert. Vor Änderungen und Wiederherstellungen sichert die App vorhandene Ausgabe- und Mod-Dateien. Misslingt die Sicherung, bleibt die Datei unverändert. Unter Sicherung und Wiederherstellung sehen Sie Änderungen und Größe. Kopien bleiben bis zum manuellen Löschen erhalten.

### Hinweis zu v0.13.15

- Bei zweifelhaften Anführungszeichen prüfen Sie zuerst Original und Übersetzung. Verzichten Sie bis dahin auf die Reparatur über die Diagnose und auf das Überschreiben. Bei erneuter Übersetzung ins gleiche Verzeichnis können manuelle Änderungen trotz einzelner Fehler verloren gehen. Sichern Sie Übersetzung und Mod vor der Neuübersetzung oder dem Überschreiben an einem anderen Ort. Prüfen Sie auch nach einer Erfolgsmeldung, besonders nach einer Unterbrechung, ob Zeilen fehlen oder Variablen beschädigt sind. Überschreiben Sie dann nichts.
- Ein Modellwechsel oder eine neue Gesamtübersetzung kann Kosten für alle Zeilen verursachen. Gibt ein Dienst im Begründungstext eines HTTP-Fehlers bei einer authentifizierten Anfrage Zugangsdaten zurück, könnten diese im Protokoll stehen. Ein tatsächliches Offenlegen eines Schlüssels ist nicht bestätigt. Prüfen Sie Protokolle vor der Weitergabe.
- In der nächsten Version werden nach einer fehlerhaften Übersetzung weitere Anfragen für denselben Text mit denselben Einstellungen im selben Durchlauf zurückgehalten, auch bei anderen Mods oder Schlüsseln. Ein Wechsel des Modells, des Endpunkts oder der Anweisungen sowie das manuelle Fortsetzen können erneute Anfragen und zusätzliche Kosten verursachen. Zurückgehalten werden nur Anfragen, die beim Erkennen des Fehlers noch nicht gesendet wurden.
- Bei anderen Zielsprachen können japanische Begriffe mitgesendet werden. Alte Begriffe können trotz leerem Feld bleiben. Vor dem Wechsel des Dienstes anhalten und Einstellungen prüfen.

### Beispiel aus einem simulierten Test

Nach 1 von 4 Zeilen wurde pausiert. Bei leerem Feld oder direkt gewählter passender Datei wurden in allen 11 Sprachen nur die restlichen 3 Zeilen gesendet. Bei Japanisch mit ausgewähltem koreanischem Glossar waren es alle 4. Tatsächliche Kosten wurden nicht ermittelt.

## Français

**Choix du bon glossaire pour chaque langue cible**

- **La mise à jour seule n’envoie rien. Avant de reprendre, vérifiez le nom et le contenu du fichier du glossaire.**
- Pour toute langue cible autre que le japonais, vos termes personnels ne seront utilisés que si un fichier existe pour cette langue. Pour le coréen, copiez votre glossaire coréen sous un nom libre comme `my_korean.json`, puis sélectionnez la copie.
- La traduction en japonais exclut aussi les glossaires marqués pour une autre langue. Si le glossaire utilisé change, la reprise peut renvoyer les lignes déjà traduites et entraîner la facturation de toutes les lignes.

Gardez les originaux et n’écrasez aucun fichier. Le cas échéant, copiez dans le même dossier le fichier de notes et variantes sous le nom `my_korean_variants.json` et celui des règles d’écriture sous le nom `my_korean_notation_rules.json`.

Récupération dans la version candidate complète. Arrêtez le traitement. Sauvegardes → Recharger les sauvegardes → recherchez le nom du fichier → sélectionnez « Copie de fichier » selon la date, le mod et le chemin → Voir les changements → Restaurer la sauvegarde sélectionnée. La comparaison porte sur la modification passée. « Écriture non confirmée » est récupérable. « Incomplet (restauration impossible) » peut seulement être supprimé. Prévoyez de la place pour la copie du fichier actuel.

### Choix du glossaire

L’application ne détecte pas la langue du contenu. Elle traite `team.ko.json` comme fichier de base japonais et cherche `team.ko_korean.json` dans le même dossier pour le coréen. Une autre langue indiquée dans le nom bloque les modifications et l’importation. Les entrées existantes sont conservées. Exemples de suffixes non pris en charge : `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. Le contrôle manuel exclut aussi les glossaires identifiés pour une autre langue. Appliquer le champ vide retire les termes et notes des prochains lots et du contrôle automatique.

### Modifications proposées

- Lorsqu’elle détecte une ligne endommagée, l’application indique le fichier et la ligne et suspend l’écriture. Si la traduction d’une ligne échoue, le fichier existant est conservé et les lignes réussies restent uniquement en cache. Chaque fichier entièrement traduit remplace aussi les corrections manuelles. Les erreurs signalées dans un ancien cache persistent à la reprise et empêchent l’écriture des nouvelles lignes du fichier.
- En cas de ligne numérotée absente, de traduction vide sur cette ligne ou de variable manquante ou répétée, le même texte est mis en attente pour cette exécution à réglages identiques. Une réponse entièrement vide entraîne de nouvelles tentatives de connexion. L’ordre des arguments peut changer et les champs volontairement vides sont préservés. Seuls les fichiers enregistrés actualisent la référence de comparaison.
- L’application signale les conflits de destination et les sources chinoises endommagées, distingue les fichiers réservés et exclut du remplacement les éléments identifiés comme non résolus. Pour les erreurs HTTP authentifiées, elle conserve le code et son libellé standard sans reprendre le motif fourni par le serveur. La réparation par diagnostic suspend la suppression et la fusion si une ligne source ou traduite est illisible.
- Les lignes aux guillemets incertains sont conservées à part et demandent une validation individuelle. Les traductions ordinaires sont mises à jour même sans historique. Avant chaque modification ou restauration, une copie du fichier de sortie ou du mod est créée. En cas d’échec, le fichier reste intact. Consultez les différences et la taille dans Sauvegarde et restauration. Vous seul supprimez les copies.

### Avis aux utilisateurs de la v0.13.15

- En cas de doute sur les guillemets, évitez la réparation par diagnostic et tout écrasement avant de vérifier le texte source et la traduction. Retraduire au même endroit peut effacer des corrections manuelles même si certaines lignes échouent. Copiez les traductions et le mod ailleurs avant de retraduire ou de remplacer les fichiers. Même si la tâche est annoncée comme terminée, vérifiez les lignes et les variables, surtout après une reprise. En cas d’anomalie, ne remplacez rien.
- Changer de modèle ou relancer une traduction complète peut entraîner la facturation de toutes les lignes. Si un service renvoie des identifiants dans le motif d’une erreur HTTP lors d’une requête authentifiée, ils peuvent figurer dans les journaux. Aucune divulgation réelle de clé n’a été confirmée. Vérifiez les journaux avant de les partager.
- Dans la prochaine version, après une traduction invalide, les nouveaux envois du même texte avec les mêmes paramètres seront suspendus pour le reste du traitement, même pour un autre mod ou une autre clé. Changer de modèle, de point de connexion ou de consignes, ou reprendre manuellement le traitement, peut entraîner de nouveaux envois et des frais supplémentaires. Seules les demandes encore en attente d’envoi à la détection du problème sont suspendues.
- Des termes japonais peuvent être envoyés pour d’autres langues et des termes anciens persister après effacement. Arrêtez la tâche et vérifiez les réglages avant de changer de service.

### Exemple de reprise simulée

Nous avons interrompu la traduction après 1 ligne sur 4. Avec un champ resté vide ou le bon fichier sélectionné directement, seules les 3 lignes restantes ont été envoyées pour les 11 langues. En reprenant en japonais avec un glossaire coréen, les 4 lignes ont été envoyées. Nous n’avons pas vérifié les frais réels.

## Español

**Selección del glosario correcto para cada idioma de destino**

- **La actualización por sí sola no envía nada. Antes de reanudar, comprueba el nombre y el contenido del archivo del glosario.**
- Para cualquier idioma de destino distinto del japonés, tus términos solo se usarán si hay un archivo para ese idioma. Para el coreano, copia tu glosario coreano con un nombre que esté libre, como `my_korean.json`, y selecciona la copia.
- Al traducir al japonés también se excluyen los glosarios marcados para otros idiomas. Si cambia el glosario utilizado, al reanudar se pueden reenviar las líneas ya traducidas y cobrar todas las líneas.

Conserva los originales y no sobrescribas archivos. Si los tienes, copia en la misma carpeta el archivo de notas y variantes como `my_korean_variants.json` y el de reglas de escritura como `my_korean_notation_rules.json`.

Recuperación en la versión candidata completa. Detén el proceso. Respaldos → Recargar copias de seguridad → busca el nombre del archivo → elige «Copia de archivo» por fecha, mod y ruta → Ver cambios → Restaurar copia de seguridad seleccionada. Se muestra el cambio de aquel momento. «Escritura sin confirmar» también se puede restaurar. «Incompleta (no se puede restaurar)» solo permite eliminar. Deja espacio para la copia del archivo actual.

### Cómo se elige el glosario

La aplicación no detecta el idioma del contenido. Trata `team.ko.json` como archivo base para japonés y busca `team.ko_korean.json` en la misma carpeta para coreano. Si la etiqueta de idioma no coincide, bloquea la edición y la importación. Conserva las entradas existentes. Algunos sufijos no admitidos son `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. El control manual también excluye glosarios marcados para otro idioma. Aplicar el campo vacío elimina términos y notas de los siguientes lotes y del control automático.

### Cambios propuestos

- Si se detecta una entrada dañada, se indican el archivo y la línea y se suspende la escritura. Si falla la traducción de una línea, se conserva el archivo anterior y las líneas correctas solo se guardan en caché. Cada archivo que se traduce por completo sustituye también las correcciones manuales. Al reanudar, los errores detectados en la caché antigua siguen pendientes e impiden escribir las líneas nuevas en ese archivo.
- Si falta una línea numerada, su traducción está vacía o faltan o se duplican variables, se retiene el mismo texto con los mismos ajustes durante esa ejecución. Si toda la respuesta está vacía, se reintenta la conexión. Se admiten cambios de orden de los argumentos y se respetan los campos vacíos intencionados. Solo los archivos guardados actualizan la referencia.
- Se avisa de destinos duplicados y fuentes chinas dañadas, se distinguen los archivos reservados y se excluyen de la sobrescritura los elementos identificados como pendientes. En errores HTTP con autenticación se usa el código y su descripción estándar sin el motivo enviado por el servidor. La reparación mediante diagnóstico suspende la eliminación y la fusión si no se puede leer alguna línea del original o de la traducción.
- Las líneas con comillas dudosas se guardan aparte y se aprueban una por una. Las traducciones normales se actualizan incluso sin historial. Antes de modificar o restaurar un archivo de salida o del mod se guarda una copia. Si falla, el archivo queda intacto. Consulta los cambios y el tamaño en Copias y restauración. Las copias se conservan hasta que las borres.

### Aviso para quienes usan v0.13.15

- Si las comillas parecen incorrectas, evite la reparación mediante diagnóstico y la sobrescritura hasta revisar el original y la traducción. Volver a traducir en la misma ubicación puede borrar correcciones manuales aunque fallen algunas líneas. Antes de retraducir o sobrescribir, copia las traducciones y el mod en otro lugar. Aunque la tarea figure como completada, sobre todo tras reanudarla, comprueba que no falten líneas ni se hayan alterado variables. Si hay errores, no sobrescribas.
- Cambiar de modelo o iniciar otra traducción completa puede generar cargos por todas las líneas. Si el servicio devuelve credenciales en el motivo de un error HTTP en una solicitud autenticada, podrían quedar en los registros. No se ha confirmado ninguna filtración real de claves. Revisa los registros antes de compartirlos.
- En la próxima versión, tras recibir una traducción no válida, se suspenderán los reenvíos del mismo texto con los mismos ajustes durante esa ejecución, incluso para otros mods o claves. Cambiar el modelo, el punto de conexión o las instrucciones, o reanudar manualmente la tarea, puede dar lugar a nuevos envíos y cargos adicionales. Solo se suspenden las solicitudes aún sin enviar cuando se detecta el problema.
- Pueden enviarse términos japoneses para otros idiomas o persistir términos anteriores tras vaciar el campo. Detén la tarea y revisa la configuración antes de cambiar de servicio.

### Ejemplo de reanudación simulada

Pausamos la traducción tras 1 de 4 líneas. Con el campo vacío o el archivo correcto seleccionado directamente, solo se enviaron las 3 líneas restantes en los 11 idiomas. Al reanudar en japonés con un glosario coreano seleccionado se enviaron las 4. No comprobamos los cargos reales.

## Português do Brasil

**Seleção do glossário correto para cada idioma de destino**

- **A atualização por si só não envia nada. Antes de retomar, confira o nome e o conteúdo do arquivo do glossário.**
- Para qualquer idioma de destino além do japonês, seus termos só serão usados se houver um arquivo para esse idioma. Para coreano, copie o glossário em coreano com um nome ainda disponível, como `my_korean.json`, e selecione a cópia.
- A tradução para japonês também exclui glossários marcados para outros idiomas. Se o glossário usado mudar, a retomada pode reenviar linhas já traduzidas e gerar cobrança por todas as linhas.

Mantenha os originais e não sobrescreva arquivos. Se houver arquivos de notas e variantes e de regras de escrita, copie-os para a mesma pasta como `my_korean_variants.json` e `my_korean_notation_rules.json`, respectivamente.

Recuperação na versão candidata completa. Pare o processo. Backups → Atualizar lista de backups → busque pelo nome do arquivo → selecione “Cópia de arquivo” por data, mod e caminho → Ver alterações → Restaurar backup selecionado. A comparação mostra a alteração da época. Também é possível restaurar uma cópia com o status “Gravação não confirmada”. “Incompleto (não pode ser restaurado)” só permite exclusão. Reserve espaço para a cópia atual.

### Como o glossário é escolhido

O aplicativo não detecta o idioma do conteúdo. Ele trata `team.ko.json` como arquivo base para japonês e procura `team.ko_korean.json` na mesma pasta para coreano. Se o idioma indicado não corresponder ao destino, a edição e a importação são bloqueadas. Os termos existentes são mantidos. Alguns sufixos incompatíveis são `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. A revisão manual também exclui glossários identificados para outro idioma. Aplicar o campo vazio remove termos e notas dos próximos lotes e da revisão automática.

### Mudanças propostas

- Se detectar uma entrada danificada, o aplicativo indica o arquivo e a linha e suspende a gravação. Se a tradução de uma linha falhar, o arquivo anterior será mantido e as linhas traduzidas ficarão apenas no cache. Cada arquivo traduzido por completo substitui também os ajustes manuais. Ao retomar, as falhas identificadas no cache antigo permanecem e impedem a gravação das novas linhas nesse arquivo.
- Se faltar uma linha numerada, a tradução dela estiver em branco ou houver variáveis ausentes ou repetidas, o mesmo texto com as mesmas configurações fica pendente nessa execução. Uma resposta totalmente vazia ainda gera novas tentativas de conexão. A ordem dos argumentos pode mudar e os campos vazios intencionais são preservados. Só os arquivos salvos atualizam a referência.
- O aplicativo avisa sobre destinos duplicados e fontes em chinês danificadas, distingue arquivos reservados e exclui da sobrescrita os itens identificados como pendentes. Em erros HTTP de solicitações autenticadas, usa o código e a descrição padrão sem o motivo enviado pelo servidor. O reparo pelo diagnóstico suspende a exclusão e a mesclagem se alguma linha do original ou da tradução estiver ilegível.
- Linhas com aspas duvidosas ficam separadas para aprovação individual. Traduções normais são atualizadas mesmo sem histórico. Antes de alterar ou restaurar um arquivo de saída ou do mod, o aplicativo salva uma cópia. Se falhar, o arquivo fica intacto. Veja as alterações e o tamanho em Backup e restauração. As cópias ficam até você excluí-las.

### Aviso para quem usa a v0.13.15

- Se houver dúvidas sobre as aspas, evite o reparo pelo diagnóstico e a substituição de arquivos até conferir o original e a tradução. Traduzir novamente no mesmo local pode apagar ajustes manuais mesmo quando algumas linhas falham. Copie as traduções e o mod para outro local antes de traduzir novamente ou sobrescrever arquivos. Mesmo que a tarefa apareça como concluída, confira as linhas e as variáveis, especialmente após retomar o trabalho. Se houver erros, não sobrescreva.
- Mudar de modelo ou iniciar outra tradução completa pode gerar cobrança por todas as linhas. Se o serviço devolver credenciais no motivo de um erro HTTP em uma solicitação autenticada, elas podem aparecer nos registros. Não há confirmação de vazamento real de chaves. Revise os registros antes de compartilhá-los.
- Na próxima versão, após uma tradução inválida, o aplicativo suspenderá os reenvios do mesmo texto com as mesmas configurações durante a execução, mesmo em outros mods ou chaves. Alterar o modelo, o endereço do serviço ou as instruções, ou retomar a tarefa manualmente, pode gerar novos envios e custos adicionais. A suspensão só vale para solicitações ainda não enviadas quando o problema é detectado.
- Termos japoneses podem ser enviados para outros idiomas e termos antigos podem continuar após limpar o campo. Pare e confira os ajustes antes de mudar de serviço.

### Exemplo de retomada simulada

Pausamos após traduzir 1 de 4 linhas. Com o campo vazio ou o arquivo correto selecionado diretamente, só as 3 linhas restantes foram enviadas nos 11 idiomas. Ao retomar em japonês com um glossário coreano selecionado, foram enviadas as 4. Não verificamos valores cobrados.

## Polski

**Wybór właściwego glosariusza dla każdego języka docelowego**

- **Sama aktualizacja niczego nie wysyła. Przed wznowieniem sprawdź nazwę i zawartość pliku glosariusza.**
- Dla każdego języka docelowego poza japońskim własne terminy będą używane tylko wtedy, gdy istnieje plik dla tego języka. Dla koreańskiego skopiuj koreański glosariusz pod wolną nazwą, np. `my_korean.json`, i wybierz kopię.
- Tłumaczenie na japoński również pomija glosariusze oznaczone innym językiem. Jeśli używany glosariusz się zmieni, wznowienie może spowodować ponowne wysłanie już przetłumaczonych wierszy i naliczenie opłaty za wszystkie wiersze.

Zachowaj oryginały i nie nadpisuj plików. Jeśli masz plik uwag i wariantów oraz plik reguł zapisu, skopiuj je do tego samego folderu odpowiednio jako `my_korean_variants.json` i `my_korean_notation_rules.json`.

Odzyskiwanie w pełnej wersji testowej. Zatrzymaj zadanie. Kopie zapasowe → Wczytaj kopie zapasowe ponownie → wyszukaj nazwę pliku → wybierz „Kopia pliku” według daty, moda i ścieżki → Pokaż zmiany → Przywróć wybraną kopię zapasową. Porównanie pokazuje ówczesną zmianę. Można też przywrócić „Zapis niepotwierdzony”. Kopię oznaczoną jako „Niepełna (nie można przywrócić)” można tylko usunąć. Zostaw miejsce na kopię bieżącego pliku.

### Wybór glosariusza

Program nie rozpoznaje automatycznie języka treści. Traktuje `team.ko.json` jako plik bazowy dla japońskiego, a dla koreańskiego szuka w tym samym folderze pliku `team.ko_korean.json`. Niezgodne oznaczenie języka blokuje edycję i import. Istniejące wpisy zostają zachowane. Przykłady nieobsługiwanych końcówek to `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. Kontrola ręczna również pomija glosariusze oznaczone innym językiem. Zastosowanie pustego pola usuwa terminy i uwagi z kolejnych partii i kontroli automatycznej.

### Proponowane zmiany

- Gdy program wykryje uszkodzony wiersz, podaje plik i numer wiersza i wstrzymuje zapis. Jeśli tłumaczenie choć jednego wiersza się nie powiedzie, poprzedni plik pozostaje bez zmian, a poprawne tłumaczenia trafiają tylko do pamięci podręcznej. Każdy w pełni przetłumaczony plik zastępuje też ręczne poprawki. Wznowienie nie naprawia wykrytych błędów w starej pamięci podręcznej, które blokują zapis nowych wierszy w tym pliku.
- Gdy brakuje numerowanego wiersza, jego tłumaczenie jest puste albo brakuje zmiennej lub się ona powtarza, program wstrzymuje ponowne wysyłanie tego tekstu przy tych samych ustawieniach w bieżącym zadaniu. Całkowicie pusta odpowiedź nadal powoduje ponawianie prób połączenia. Można zmieniać kolejność argumentów i zostawiać celowo puste pola. Tylko zapisane pliki aktualizują dane do porównania.
- Program zgłasza konflikty plików docelowych i uszkodzone chińskie źródła, rozpoznaje pliki zarezerwowane i wyklucza z nadpisywania pozycje oznaczone jako nierozwiązane. Przy błędach HTTP uwierzytelnionych żądań zapisuje kod ze standardowym opisem bez tekstu przyczyny z serwera. Gdy nie można odczytać wiersza oryginału lub tłumaczenia, diagnostyka wstrzymuje usuwanie i scalanie.
- Wiersze z niejasnymi cudzysłowami są zapisywane osobno i wymagają oddzielnej akceptacji. Zwykłe tłumaczenia aktualizują się także bez historii. Przed zmianą lub przywróceniem pliku wyjściowego albo pliku moda powstaje kopia. Jeśli się to nie uda, plik pozostaje bez zmian. Zmiany i rozmiar widać w sekcji kopii zapasowych. Kopie pozostają do ręcznego usunięcia.

### Informacja dla użytkowników v0.13.15

- W razie wątpliwości dotyczących cudzysłowów wstrzymaj się z naprawą w diagnostyce i nadpisywaniem plików do czasu sprawdzenia oryginału i tłumaczenia. Ponowne tłumaczenie w tej samej lokalizacji może usunąć ręczne poprawki nawet wtedy, gdy części wierszy nie uda się przetłumaczyć. Przed ponownym tłumaczeniem lub nadpisaniem skopiuj tłumaczenia i mod w inne miejsce. Nawet po komunikacie o zakończeniu sprawdź kompletność wierszy i poprawność zmiennych, szczególnie po wznowieniu. Jeśli są błędy, nie nadpisuj plików.
- Zmiana modelu lub nowe pełne tłumaczenie może oznaczać opłaty za wszystkie wiersze. Jeśli usługa zwróci dane uwierzytelniające w opisie błędu HTTP uwierzytelnionego żądania, mogą się one znaleźć w dzienniku. Nie potwierdzono rzeczywistego ujawnienia klucza. Sprawdź dzienniki przed ich udostępnieniem.
- W następnej wersji po otrzymaniu nieprawidłowego tłumaczenia program wstrzyma ponowne wysyłanie tego samego tekstu przy tych samych ustawieniach w ramach bieżącego zadania, także w innych modach lub pod innymi kluczami. Zmiana modelu, adresu usługi lub instrukcji albo ręczne wznowienie zadania może spowodować ponowne wysłanie tekstu i dodatkowe opłaty. Wstrzymywane są tylko żądania niewysłane w chwili wykrycia błędu.
- Terminy japońskie mogą trafiać do innych języków, a stare terminy pozostać po wyczyszczeniu pola. Przed zmianą usługi zatrzymaj zadanie i sprawdź ustawienia.

### Przykład z symulacji wznowienia

Przerwaliśmy po przetłumaczeniu 1 z 4 wierszy. Przy pustym polu lub bezpośrednim wyborze właściwego pliku dla wszystkich 11 języków wysłano tylko 3 pozostałe wiersze. Po wznowieniu tłumaczenia na japoński z wybranym koreańskim glosariuszem wysłano wszystkie 4. Nie sprawdzaliśmy rzeczywistych opłat.

## Русский

**Выбор правильного глоссария для каждого языка перевода**

- **Само обновление ничего не отправляет. Перед возобновлением проверьте имя и содержимое файла глоссария.**
- При переводе на любой язык, кроме японского, ваши термины используются только при наличии файла для этого языка. Для корейского скопируйте корейский глоссарий под свободным именем, например `my_korean.json`, и выберите копию.
- При переводе на японский глоссарии с пометкой другого языка тоже исключаются. Если используемый глоссарий изменится, при возобновлении уже переведённые строки могут отправиться повторно, а плата может взиматься за все строки.

Сохраните оригиналы и не перезаписывайте существующие файлы. Если есть файл примечаний и вариантов и файл правил написания, скопируйте их в ту же папку под именами `my_korean_variants.json` и `my_korean_notation_rules.json` соответственно.

Восстановление в полной тестовой версии. Остановите обработку. Копии → Обновить список резервных копий → поиск по имени файла → выберите «Копия файла» по дате, моду и пути → Изменения → Восстановить выбранную резервную копию. Сравнение показывает изменения на тот момент. Копию «Запись не подтверждена» можно восстановить, а «Неполная копия (восстановление невозможно)» — только удалить. Оставьте место для копии текущего файла.

### Выбор глоссария

Приложение не определяет язык содержимого. Оно считает `team.ko.json` базовым файлом для японского, а для корейского ищет в той же папке `team.ko_korean.json`. Если язык в имени не совпадает с выбранным, редактирование и импорт блокируются. Существующие записи сохраняются. Примеры неподдерживаемых суффиксов — `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`. Ручная проверка также исключает глоссарии с меткой другого языка. Применение пустого поля убирает термины и примечания из следующих запросов и автоматической проверки.

### Предлагаемые изменения

- Если программа обнаруживает повреждённую строку, она указывает файл и номер строки и приостанавливает запись. При сбое перевода хотя бы одной строки прежний файл сохраняется, а переведённые строки остаются только в кеше. Каждый полностью переведённый файл заменяет и ручные правки. При возобновлении ошибки, обнаруженные в старом кеше, сохраняются и мешают записи новых строк в этот файл.
- Если нумерованная строка пропущена, её перевод пуст или переменная потеряна либо повторена, программа приостанавливает повторную отправку этого текста с теми же настройками в текущем задании. При полностью пустом ответе попытки подключения повторяются. Аргументы можно переставлять, намеренно пустые поля сохраняются. Данные для сравнения обновляются только для сохранённых файлов.
- Программа сообщает о совпадении путей вывода и повреждённых китайских источниках, отличает зарезервированные файлы и исключает из перезаписи задачи, отмеченные как нерешённые. При ошибках HTTP в запросах с авторизацией записываются код и стандартное описание без текста причины от сервера. Если строка оригинала или перевода не читается, при диагностике приостанавливаются удаление и объединение.
- Строки со спорными кавычками сохраняются отдельно и требуют подтверждения по одной. Обычные переводы обновляются и без истории. Перед изменением или восстановлением файла перевода в папке вывода или в моде создаётся копия. При ошибке файл не меняется. Размер и изменения видны в разделе резервных копий. Копии хранятся до удаления вручную.

### Для пользователей v0.13.15

- Если кавычки вызывают сомнения, не запускайте исправление при диагностике и не перезаписывайте файлы, пока не проверите оригинал и перевод. Повторный перевод в ту же папку может затереть ручные правки даже при сбое на отдельных строках. Перед повторным переводом или перезаписью скопируйте переводы и мод в другое место. Даже если программа сообщила о завершении, проверьте строки и переменные, особенно после возобновления работы. При ошибках не перезаписывайте файлы.
- Смена модели или новый полный перевод могут привести к оплате всех строк. Если сервис вернёт данные авторизации в описании причины ошибки HTTP при запросе с авторизацией, они могут попасть в журнал. Реальных случаев раскрытия ключей не подтверждено. Проверяйте журналы перед отправкой.
- В следующей версии после некорректного перевода программа приостановит повторную отправку того же текста с теми же настройками до конца текущего запуска, даже в других модах или под другими ключами. Изменение модели, адреса сервиса или инструкций, а также ручное возобновление работы могут привести к повторной отправке текста и дополнительным расходам. Приостанавливаются только запросы, которые ещё не были отправлены на момент обнаружения ошибки.
- Для других языков могут отправляться японские термины, а старые термины могут остаться после очистки поля. Перед сменой сервиса остановите задачу и проверьте настройки.

### Пример имитации возобновления

Мы прервали перевод после 1 из 4 строк. При пустом поле или прямом выборе подходящего файла на всех 11 языках отправились только оставшиеся 3 строки. При возобновлении перевода на японский с выбранным корейским глоссарием отправились все 4. Фактические расходы не проверялись.

## Türkçe

**Her hedef dil için doğru terim listesinin seçilmesi**

- **Güncelleme tek başına veri göndermez. Devam etmeden önce terim listesinin dosya adını ve içeriğini kontrol edin.**
- Japonca dışındaki tüm hedef dillerde kendi terimleriniz yalnızca o dile ait bir dosya varsa kullanılır. Korece için Korece terim listenizi `my_korean.json` gibi kullanılmayan bir adla kopyalayıp kopyayı seçin.
- Japoncaya çeviride de başka bir dile ait olduğu belirtilen listeler kullanılmaz. Kullanılan liste değişirse devam ettiğinizde çevrilmiş satırlar yeniden gönderilebilir ve tüm satırlar için ücret alınabilir.

Asıl dosyaları saklayın, mevcut dosyaların üzerine yazmayın. Varsa notlar ve farklı yazımlar dosyasını `my_korean_variants.json`, yazım kuralları dosyasını da `my_korean_notation_rules.json` adıyla aynı klasöre kopyalayın.

Birleşik aday sürümde geri yükleme. İşlemi durdurun. Yedekler → Yedekleri yeniden yükle → dosya adını arayın → tarih, mod ve yola göre “Dosya yedeği” seçin → Farkları göster → Seçilen yedeği geri yükle. Karşılaştırma o zamanki değişikliği gösterir. “Yazma doğrulanmadı” geri yüklenebilir. “Eksik (geri yüklenemez)” yalnızca silinebilir. Güncel dosyanın kopyası için yer ayırın.

### Terim listesinin seçimi

Uygulama içeriğin dilini otomatik olarak algılamaz. `team.ko.json` dosyasını Japonca için temel dosya sayar ve Korece için aynı klasörde `team.ko_korean.json` dosyasını arar. Dil etiketi uyuşmazsa düzenleme ve içe aktarma engellenir. Mevcut terimler korunur. Desteklenmeyen eklere örnek olarak `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt` verilebilir. Elle denetim de başka bir dil için işaretlenen sözlükleri dışarıda bırakır. Boş alanı uygulamak sonraki gruplardan ve otomatik denetimden terimleri ve notları kaldırır.

### Önerilen değişiklikler

- Bozuk bir satır algılandığında dosya adı ve satır numarası gösterilir ve dosyanın yazılması durdurulur. Bir satır çevrilemezse eski dosya korunur ve başarılı satırlar yalnızca önbellekte tutulur. Tamamı çevrilen her dosyada elle yapılan düzeltmeler de değiştirilir. Eski önbellekte işaretlenen hatalar devam edildiğinde otomatik olarak düzelmez ve yeni satırların o dosyaya yazılmasını engeller.
- Numaralı bir satır eksikse, çevirisi boşsa veya bir değişken eksik ya da yinelenmişse aynı metnin aynı ayarlarla o işlem sırasında yeniden gönderilmesi engellenir. Yanıtın tamamı boşsa bağlantı yeniden denenir. Bağımsız değişkenlerin sırası değişebilir ve bilerek boş bırakılan alanlar korunur. Yalnız kaydedilen dosyalar karşılaştırma verilerini günceller.
- Uygulama çakışan çıktı yollarını ve bozuk Çince kaynakları bildirir, ayrılmış dosyaları ayırt eder ve çözülmemiş olarak işaretlenen öğeleri üzerine yazma işleminden çıkarır. Kimlik doğrulamalı HTTP hatalarında sunucunun gerekçesi yerine durum kodu ve standart açıklama kaydedilir. Kaynakta veya çeviride okunamayan bir satır varsa tanılama sırasında silme ve birleştirme durdurulur.
- Tırnakları belirsiz satırlar ayrı kaydedilir ve tek tek onaylanır. Normal çeviriler geçmiş olmasa da güncellenir. Çıktı veya mod dosyası değiştirilmeden ya da geri yüklenmeden önce yedeklenir. Yedekleme başarısız olursa dosya değişmez. Değişiklikleri ve boyutu Yedekleme ve geri yükleme bölümünde görebilirsiniz. Siz silene kadar yedekler saklanır.

### v0.13.15 kullanıcılarına

- Tırnak işaretleri şüpheliyse kaynak metni ve çeviriyi kontrol edene kadar tanılama ile onarım yapmayın ve dosyaların üzerine yazmayın. Aynı konuma yeniden çeviri yaparken bazı satırlar çevrilemese bile elle yapılan düzeltmeler kaybolabilir. Yeniden çevirmeden veya üzerine yazmadan önce çevirileri ve modu başka bir yere kopyalayın. İşlem tamamlandı görünse bile özellikle kaldığınız yerden devam ettiğinizde eksik satır veya bozuk değişken olup olmadığını kontrol edin. Sorun varsa dosyaların üzerine yazmayın.
- Modeli değiştirmek veya yeni bir tam çeviri başlatmak tüm satırlar için ücret doğurabilir. Hizmet, kimlik doğrulamalı bir istekte HTTP hatasının gerekçesinde kimlik doğrulama bilgilerini döndürürse bunlar günlüklere girebilir. Gerçek bir anahtar sızıntısı doğrulanmadı. Günlükleri paylaşmadan önce kontrol edin.
- Sonraki sürümde geçersiz bir çeviri alınırsa aynı çalıştırma sırasında aynı metnin aynı ayarlarla yeniden gönderilmesi, farklı modlarda veya farklı anahtarlarla bile durdurulur. Modeli, hizmet adresini veya talimatları değiştirmek ya da işlemi elle sürdürmek metnin yeniden gönderilmesine ve ek ücretlere yol açabilir. Yalnızca sorun saptandığında henüz gönderilmemiş istekler bekletilir.
- Diğer diller için Japonca terimler gönderilebilir ve alan temizlense bile eski terimler kalabilir. Hizmeti değiştirmeden önce işlemi durdurup ayarları kontrol edin.

### Örnek devam denemesi

Denemede 4 satırdan 1 satırı çevirdikten sonra durduk. Alan boş kaldığında veya doğru dosya doğrudan seçildiğinde 11 dilin hepsinde yalnızca kalan 3 satır gönderildi. Korece terim listesi seçiliyken Japonca çeviriye devam edildiğinde 4 satırın tümü gönderildi. Gerçek ücretler ölçülmedi.

## 한국어

**번역 대상 언어에 맞는 용어집 선택**

- **업데이트만으로는 전송되지 않습니다. 다시 시작하기 전에 용어집 파일 이름과 내용을 확인하세요.**
- 일본어 이외의 언어로 번역할 때는 해당 언어용 파일이 있어야 직접 등록한 용어가 적용됩니다. 한국어로 번역하려면 한국어 용어집을 `my_korean.json`처럼 아직 쓰지 않는 이름으로 복사한 뒤 그 사본을 선택하세요.
- 일본어로 번역할 때도 다른 언어로 표시된 용어집은 제외됩니다. 적용되는 용어집이 달라지면 재개할 때 이미 번역한 줄도 다시 전송되어 전체 줄에 대한 요금이 부과될 수 있습니다.

원본을 보관하고 기존 파일을 덮어쓰지 마세요. 메모와 다른 표기 파일은 `my_korean_variants.json`, 표기 규칙 파일은 `my_korean_notation_rules.json`이라는 이름으로 같은 폴더에 복사하세요. 있는 파일만 복사하면 됩니다.

통합 후보판에서 복원하려면 작업을 중지하세요. 백업 복원 → 백업 다시 불러오기 → 파일 이름 검색 → 날짜, 모드, 경로를 확인해 ‘파일 백업’ 선택 → 변경 내용 보기 → 선택한 백업 복원. 비교 화면은 당시의 변경 전후를 보여 줍니다. ‘저장 미확인’도 복원할 수 있습니다. ‘미완료(복원 불가)’는 삭제만 가능합니다. 현재 파일을 백업할 공간이 필요합니다.

### 용어집 선택 방식

파일 내용의 언어는 자동으로 판별하지 않습니다. `team.ko.json`은 일본어 기본 파일로 취급하며 한국어로 번역할 때는 같은 폴더에서 `team.ko_korean.json`을 찾습니다. 파일 이름에 표시된 언어가 다르면 편집과 가져오기를 차단하고 기존 용어를 유지합니다. 지원하지 않는 파일 이름의 예로 .json 앞에 `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`가 붙는 경우가 있습니다. 수동 검사에서도 다른 언어로 표시된 용어집은 제외합니다. 빈칸으로 적용하면 다음 작업과 자동 검사에서 용어와 메모가 빠집니다.

### 다음 버전의 변경안

- 손상된 항목을 감지하면 파일과 행 번호를 알리고 출력을 보류합니다. 한 행이라도 번역 생성에 실패하면 기존 파일을 유지하고 성공한 행은 캐시에만 저장합니다. 다른 파일을 포함해 모든 행의 번역에 성공한 파일은 직접 수정한 내용도 교체됩니다. 이전 캐시에서 확인이 필요한 항목은 재개해도 자동으로 복구되지 않으며 해당 파일의 새 번역도 반영되지 않습니다.
- 번호가 매겨진 행이 누락되거나 그 번역이 비어 있거나 변수가 빠지거나 중복되면 같은 작업에서 같은 설정으로 같은 문장을 다시 보내지 않습니다. 응답 전체가 비어 있으면 통신을 재시도합니다. 어순에 따른 변수 이동을 허용하고 의도적으로 비워 둔 칸을 유지합니다. 저장한 파일만 비교 기준을 갱신합니다.
- 출력 경로가 겹치거나 중국어 원본이 손상되면 알리고 예약 파일을 구분합니다. 미해결로 판정한 항목은 덮어쓰기 대상에서 제외합니다. 인증된 HTTP 요청 오류에는 서버가 보낸 사유 대신 상태 코드와 표준 설명을 기록합니다. 원문이나 번역에 읽을 수 없는 행이 있으면 진단 복구 시 삭제와 통합을 보류합니다.
- 따옴표가 불분명한 줄은 따로 저장하며 개별 승인이 필요합니다. 정상 번역은 원문 기록이 없어도 갱신됩니다. 출력이나 모드 번역 파일을 변경하거나 복원하기 전에 사본을 저장합니다. 실패하면 파일을 그대로 둡니다. 백업 및 복원에서 변경 내용과 용량을 확인할 수 있으며 직접 삭제할 때까지 보관합니다.

### v0.13.15 사용자께

- 따옴표가 의심스러우면 원문과 번역을 확인할 때까지 진단 복구와 덮어쓰기를 피하세요. 같은 위치에 다시 번역하면 일부 행의 번역에 실패해도 직접 수정한 내용이 사라질 수 있습니다. 다시 번역하거나 덮어쓰기 전에 번역 파일과 모드를 다른 위치에 복사해 두세요. 완료로 표시되어도 특히 중단 후 재개했다면 빠진 행이나 깨진 변수가 있는지 확인하고, 문제가 있으면 덮어쓰지 마세요.
- 모델을 변경하거나 전체 번역을 새로 시작하면 모든 행에 요금이 부과될 수 있습니다. 서비스가 인증된 HTTP 요청의 오류 사유에 인증 정보를 포함해 보내면 로그에 남을 수 있습니다. 실제 키 유출은 확인되지 않았습니다. 로그를 공유하기 전에 내용을 확인하세요.
- 다음 버전에서는 잘못된 번역을 받은 뒤 같은 작업에서 원문과 번역 설정이 같으면 다른 모드나 다른 항목명이라도 재전송을 보류합니다. 모델, 서비스 주소, 추가 지침 등을 바꾸거나 직접 작업을 재개하면 원문이 다시 전송되어 추가 요금이 발생할 수 있습니다. 문제가 확인된 시점에 아직 전송하지 않은 요청만 보류합니다.
- 다른 언어를 번역할 때 일본어 용어가 전송되거나 칸을 비워도 이전 용어가 남을 수 있습니다. 전송 대상을 바꾸기 전에 중단하고 설정을 확인하세요.

### 모의 재개 시험 예시

4줄 중 1줄을 번역한 뒤 중단했습니다. 빈칸을 유지하거나 대상 언어에 맞는 파일을 직접 선택한 경우 11개 언어 모두 남은 3줄만 전송됐습니다. 한국어 용어집을 선택한 채 일본어 번역을 재개하자 4줄 모두 전송됐습니다. 실제 요금은 확인하지 않았습니다.

## 简体中文

**为每种目标语言选择正确的术语表**

- **仅更新不会发送任何内容。继续任务前，请检查术语表的文件名和内容。**
- 翻译成日语以外的语言时，只有备好目标语言的文件，才能使用自定义术语。例如，翻译成韩语时，请用尚未占用的名称（如 `my_korean.json`）复制韩语术语表，再选择这份副本。
- 翻译成日语时也会排除标有其他语言的术语表。如果实际使用的术语表发生变化，继续任务时可能重新发送已译行，并按全部行数收费。

请保留原件，不要覆盖已有文件。如有备注和其他写法文件、书写规则文件，请将它们分别复制到同一文件夹，命名为 `my_korean_variants.json` 和 `my_korean_notation_rules.json`。

在整合候选版中恢复时，请先停止任务。恢复备份 → 重新加载备份列表 → 搜索文件名 → 按日期、模组和路径选择“单文件备份” → 查看更改 → 恢复所选备份。显示的是当时更改前后的差异。“写入未确认”也可恢复。“未完成（无法恢复）”只能删除。恢复前需留出空间备份当前文件。

### 术语表的选择方式

程序不会自动识别内容的语言。`team.ko.json` 会被视为日语基础文件。翻译成韩语时，程序会在同一文件夹中查找 `team.ko_korean.json`。文件名中的语言与目标语言不符时，程序会阻止编辑和导入，并保留已有术语。不支持的文件名后缀包括 `_trad_chinese`, `_zh_tw`, `_portuguese`, `_pt_pt`。手动检查也会排除标为其他语言的术语表。将该栏清空并应用，后续批次和自动检查将不再使用原有术语和备注。

### 下一版的改动草案

- 检测到翻译行损坏时，提示文件和行号并暂停写入。只要有一行生成译文失败，就保留该文件的旧译文，成功的行只写入缓存。所有行都成功的文件仍会替换手动修改的内容，包括同一任务中的其他文件。继续翻译不会自动修复旧缓存中标为待查的译文，这些问题也会阻止新译文写入该文件。
- 编号行缺失、某个编号行的译文为空或变量缺失、重复时，本次运行会暂停按相同设置重发相同原文。如果整个回复为空，通信层仍会重试。允许按语序调整变量顺序，保留有意留空的译文。只更新已保存文件的比较基准。
- 程序会提示输出路径冲突和中文源文件损坏，区分预留文件，并将判定为未解决的项目排除在覆盖操作之外。带身份验证的 HTTP 请求出错时，记录状态码和标准说明，不记录服务器提供的原因短语。原文或译文有无法读取的行时，诊断修复会暂停删除和合并。
- 引号存疑的行会单独保存，须逐行确认。即使没有原文记录，正常译文也会自动更新。更改或恢复输出目录或模组中的译文文件前会先备份，失败时保留原文件。可在备份与恢复中查看差异和大小，备份会保留至手动删除。

### 致 v0.13.15 用户

- 如果引号有疑问，请先核对原文和译文，暂时不要执行诊断修复或覆盖文件。在同一位置重新翻译时，即使部分行翻译失败，手动修改的译文也可能被替换。请在重新翻译或覆盖之前，将译文和模组复制到其他位置。即使显示已完成，也请检查是否漏行、变量是否损坏，尤其是在中断后继续翻译时。如有问题，请勿覆盖。
- 更换模型或重新开始全文翻译可能导致所有行重新计费。如果服务在带身份验证的 HTTP 请求的错误原因中返回身份验证信息，这些信息可能写入日志。目前未证实有实际密钥泄露。请在分享日志前检查内容。
- 下一版收到无效译文后，在同一次运行中，只要原文和翻译设置相同，即使模组或条目名称不同，也会暂停重发。更换模型、服务地址或附加指令，或手动恢复任务，都可能导致重新发送并产生额外费用。仅暂停在发现问题时尚未发送的请求。
- 翻译成其他语言时可能发送日语术语，清空后也可能保留旧术语。切换服务前请先停止任务并检查设置。

### 模拟续译示例

共4行，译完1行后暂停。保持空白或直接选择对应文件时，11种语言都只发送了剩余3行。选用韩语术语表继续翻译成日语时，程序发送了全部4行。未核实实际收费金额。

---

**JSON**

| 言語 / Language | JSON |
|---|---|
| 日本語 | `my_japanese.json` |
| English | `my_english.json` |
| Deutsch | `my_german.json` |
| Français | `my_french.json` |
| Español | `my_spanish.json` |
| Português do Brasil | `my_braz_por.json` |
| Polski | `my_polish.json` |
| Русский | `my_russian.json` |
| Türkçe | `my_turkish.json` |
| 한국어 | `my_korean.json` |
| 简体中文 | `my_simp_chinese.json` |
