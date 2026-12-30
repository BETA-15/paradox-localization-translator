"""Independent reproduction fixtures adapted from broad, unsafe, layered, whole and exchange."""
import threading
from itertools import combinations
from pathlib import Path
from unittest.mock import Mock

import pytest
import main as m
import translator_core as c


def write(p, data):
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_bytes(data)
    return p


def blob(text="手直し", lang="japanese", n=4):
    return (f'l_{lang}:\r\n' + '\r\n'.join(f' row{i}:0 "{text} {i}"' for i in range(n))).encode('utf-8-sig')


def tree(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(m, 'BACKUP_ROOT', tmp_path / 'backups')
    a = object.__new__(m.App)
    a.tk = a.preset_var = None
    a._invalidate_mod_status_cache_paths = Mock()
    a.mod = tmp_path / 'mod'
    a.loc = a.mod / 'localization'
    a.out = tmp_path / 'output'
    a.rel = Path('japanese/map_l_japanese.yml')
    a.live = write(a.loc / a.rel, blob())
    a.dest = write(a.out / a.rel, blob('新訳'))
    a.item = dict(input=str(a.loc), output=str(a.out), mod_root=str(a.mod),
                  mod_name='Harbor', mod_localization=str(a.loc), target_lang='japanese', status='完了')
    a.save = lambda: a._create_full_localization_snapshot(a.mod, 'test')[0]
    a.safety = lambda: a._create_full_localization_snapshot(a.mod, 'test', category='復元前退避')[0]
    return a


def bad(kind):
    return {'empty': b'', 'header': b'l_japanese:\n', 'short': blob(n=2),
            'bytes': blob()+b'\n a:0 "\xff"', 'dup': blob()+b'\n row1:0 "x"',
            'quote': blob()+b'\n b:0 "open', 'invalid': blob()+b'\n bad row'}[kind]


@pytest.mark.parametrize('linked', [True, False])
@pytest.mark.parametrize('kind', ['empty','header','short','quote','dup','bytes','collision','bad_live'])
def test_all_files_checked_before_first_write(app, linked, kind):
    z = write(app.dest.with_name('z_l_japanese.yml'), blob('新訳'))
    old = write(app.live.with_name(z.name), blob())
    if kind == 'collision':
        write(app.out / app.dest.name, blob('別訳'))
    elif kind == 'bad_live':
        old.write_bytes(bad('quote'))
    else:
        z.write_bytes(bad(kind))
    before = tree(app.loc)
    if linked:
        ok, _ = app._perform_full_translation_mod_overwrite(app.item, dict(path=str(app.mod),
                    localization=str(app.loc)), confirm=False, notify=False)
    else:
        ok, _ = app._perform_source_mod_overwrite(app.item, confirm=False, notify=False)
    assert not ok and tree(app.loc) == before


@pytest.mark.parametrize('zh',[True,False])
@pytest.mark.parametrize('kind',['empty','header','short','quote','invalid','dup','bytes','collision','unreadable'])
def test_existing_output_without_installed_translation(app, monkeypatch, zh, kind):
    app.live.unlink()
    lang = 'simp_chinese' if zh else 'english'
    src = write(app.loc/lang/f'map_l_{lang}.yml', blob('Harbor',lang,2 if kind=='short' else 4))
    collision = kind in ('collision','unreadable')
    if collision:
        write(app.loc/src.name, blob('Another',lang))
        if kind=='unreadable':
            src.write_bytes(b'\xef\xbb\xbf\xff')
    elif kind!='short':
        app.dest.write_bytes(bad(kind))
    before = app.dest.read_bytes()
    calls = Mock(side_effect=lambda url,model,jobs,*a,**kw: ['新訳']*len(jobs))
    monkeypatch.setattr(c,'translate_batch',calls)
    run = c.run_chinese_basis_translation if zh else c.run_translation
    result = run(app.loc,app.out,auto_qa=False)
    assert app.dest.read_bytes()==before
    assert result.get('skipped') or result.get('quote_reviews') or result.get('failed')
    if collision:
        calls.assert_not_called()


@pytest.mark.parametrize('phase',[1,2,3])
def test_broad(app,monkeypatch,phase):
    snap=app.save()/'localization'
    for j in range(7):
        write(app.loc/f'japanese/extra{j}.yml',blob(str(j)))
    before=tree(app.loc)
    safety=app.safety()
    prepare=c._prepare_translation
    saved=[]
    def observe(path,*args):
        if len(saved)==phase:
            write(saved[0],blob('加筆'))
            write(app.loc/'added.yml',blob('追加'))
        result=prepare(path,*args)
        if result:
            saved.append(path)
        return result
    monkeypatch.setattr(c,'_prepare_translation',observe)
    with pytest.raises(OSError):
        m._restore_snapshot(snap,app.mod,app.loc,True,safety)
    assert tree(safety/'localization')==before
    assert saved[0].read_bytes()==blob('加筆') and (app.loc/'added.yml').exists()


@pytest.mark.parametrize('kind',['changed','missing','added'])
def test_snapshot_integrity(app,kind):
    snap=app.save()/'localization'
    p=snap/app.rel
    if kind=='missing':
        p.unlink()
    else:
        write(p if kind=='changed' else snap/'extra', b'\xff')
    app.live.write_bytes(blob('今'))
    with pytest.raises(OSError):
        m._restore_snapshot(snap,app.mod,app.loc,True,app.safety())
    assert app.live.read_bytes()==blob('今')


@pytest.mark.parametrize('undo',[True,False])
def test_at_last_check(app,monkeypatch,undo):
    c._replace_translation(app.live,payload=blob('途中'))
    row,=c.file_backups()
    prepare=c._prepare_translation
    def edit(path,*args):
        result=prepare(path,*args)
        write(path,blob('加筆'))
        return result
    monkeypatch.setattr(c,'_prepare_translation',edit)
    with pytest.raises(OSError):
        if undo:
            c.restore_file_backup(row)
        else:
            c._replace_translation(app.live,payload=blob('新'))
    assert app.live.read_bytes()==blob('加筆')


def test_editor_keeps_unsaved_text(app,monkeypatch):
    entered,release=threading.Event(),threading.Event()
    def hold():
        with c._TRANSLATION_LOCK:
            entered.set()
            release.wait(2)
    worker=threading.Thread(target=hold)
    worker.start()
    assert entered.wait(2)
    app._selected_review_key=lambda:'row0'
    app.dst_text=Mock()
    app.dst_text.get.return_value='未保存'
    app.review_dst_var=Mock()
    app.review_dst_var.get.return_value=str(app.live)
    app.review_target_entries={}
    app.run_review_qa=Mock()
    error=Mock()
    monkeypatch.setattr(m.messagebox,'showerror',error)
    try:
        app.save_review_value()
    finally:
        release.set()
        worker.join()
    error.assert_called_once()
    app.dst_text.delete.assert_not_called()
    app.run_review_qa.assert_not_called()
    assert app.live.read_bytes()==blob()


def test_interrupted_restore_offered(app,monkeypatch):
    snap=app.save()/'localization'
    app.live.write_bytes(blob('今'))
    safety=app.safety()
    rename=Path.rename
    def cut(p,dst):
        if p.name=='new':
            raise SystemExit()
        return rename(p,dst)
    with monkeypatch.context() as ctx:
        ctx.setattr(Path,'rename',cut)
        with pytest.raises(SystemExit):
            m._restore_snapshot(snap,app.mod,app.loc,True,safety)
    old,=app.mod.glob('.plt-restore-*/old-0')
    assert (old/app.rel).read_bytes()==blob('今')
    ask=Mock(return_value=True)
    monkeypatch.setattr(m.messagebox,'askyesno',ask)
    app._offer_interrupted_restore()
    ask.assert_called_once()
    assert app.live.read_bytes()==blob('今')


@pytest.mark.parametrize('phase', ['moved','installed'])
def test_external_change_in_retired_tree_is_preserved(app, monkeypatch, phase):
    snap=app.save()/'localization'
    app.live.write_bytes(blob('現在'))
    safety=app.safety()
    rename=Path.rename
    def edit(p,to):
        result=rename(p,to)
        if p==app.loc and phase=='moved' or p.name=='new' and phase=='installed':
            old,=app.mod.glob('.plt-restore-*/old-0')
            write(old/'late.yml', blob('新規'))
        return result
    monkeypatch.setattr(Path,'rename',edit)
    with pytest.raises(OSError):
        m._restore_snapshot(snap,app.mod,app.loc,True,safety)
    extra,=app.mod.glob('.plt-restore-*/old-0/late.yml')
    assert extra.read_bytes()==blob('新規')


def test_legacy_requires_explicit_consent(app,monkeypatch):
    snap=app.save()/'localization'
    c.save_json(snap.parent/'backup_manifest.json',{'schema_version':2})
    app.backup_restore_operation_thread=None
    app.backup_restore_tree=Mock()
    app.backup_restore_tree.selection.return_value=['item']
    app.backup_restore_entry_map={'item':dict(target_root=app.mod,snapshot=snap,exact=True,
                                             mod='test',kind='test',state='test')}
    ask=Mock(return_value=False)
    monkeypatch.setattr(m.messagebox,'askyesno',ask)
    app._restore_selected_backup()
    assert m.i18n.t('u7.guard.legacy') in ask.call_args.args[1]
    assert app.backup_restore_operation_thread is None


@pytest.mark.parametrize("kind", ["empty", "header", "quote", "dup", "bytes", "collision"])
def test_gap_guard_before_other_updates(app, kind):
    patch = app.live.with_name('paradox_localization_translator_missing_l_japanese.yml')
    if kind == 'collision':
        write(app.out / app.dest.name, blob('別訳'))
    else:
        write(patch, bad(kind))
    before = tree(app.loc)
    ok, _ = app._merge_missing_only_output(app.item, app.loc, app.mod, False, False)
    assert not ok and tree(app.loc) == before


def test_duplicate_in_proposal_never_replaces_good_file(app):
    app.live.unlink()
    src = write(app.loc/'english/map_l_english.yml', blob('Harbor','english'))
    rows = c.scan_localization_lines(c.localization_lines(c.read_localization_text(src))).rows
    assert c._stage_review(src, app.dest, 'japanese', rows, bad('dup').decode('utf-8-sig'),
                           {}, False, c._fingerprint(src))
    assert c.read_review(app.dest)['blocked']


def test_retry_after_fixing_broken_destination(app, monkeypatch):
    app.live.unlink()
    write(app.loc/'english/map_l_english.yml', blob('Harbor','english'))
    monkeypatch.setattr(c, 'translate_batch', lambda url,model,jobs,*a,**kw: ['新訳']*len(jobs))
    app.dest.write_bytes(bad('quote'))
    c.run_translation(app.loc, app.out, auto_qa=False)
    assert c.read_review(app.dest)['blocked']
    app.dest.write_bytes(blob())
    c.run_translation(app.loc, app.out, auto_qa=False)
    assert not c.read_review(app.dest)
    assert '新訳' in c.read_localization_text(app.dest)


@pytest.mark.parametrize('exact', [True, False])
def test_legacy_without_manifest_warns_and_restores(app, monkeypatch, exact):
    from queue import Queue
    d = m.BACKUP_ROOT / ('総合診断/20261230_113001/mod/localization' if exact else '20261230_110000_mod')
    write(d/app.rel, blob('旧'))
    app._translation_status_rows_for_restore = Mock(return_value=[])
    app._known_mod_roots_for_restore = Mock(return_value=[app.mod])
    app._refresh_operation_states = Mock()
    app.events = Queue()
    app.backup_restore_btn = Mock()
    app.backup_restore_summary_var = Mock()
    app.backup_restore_operation_thread = None
    app.backup_restore_tree = Mock()
    app.backup_restore_tree.selection.return_value = ['row']
    entry, = [e for e in app._collect_backup_restore_entries_background() if e.get('snapshot') == d]
    app.backup_restore_entry_map = {'row':entry}
    ask = Mock(return_value=True)
    monkeypatch.setattr(m.messagebox, 'askyesno', ask)
    app._restore_selected_backup()
    app.backup_restore_operation_thread.join(4)
    assert m.i18n.t('u7.guard.legacy') in ask.call_args.args[1]
    assert app.events.get_nowait()[0]=='backup_restore_done'
    assert app.live.read_bytes()==blob('旧')


@pytest.mark.parametrize('linked', [True,False])
@pytest.mark.parametrize('at', [0,1,2])
def test_partial_progress(app, monkeypatch, linked, at):
    import shutil
    files = [app.live]
    for name in ('y','z'):
        files.append(write(app.live.with_name(name+'_l_japanese.yml'),blob()))
        write(app.dest.with_name(files[-1].name),blob('新訳'))
    cp=shutil.copy2
    def fail(p,q,*a,**kw):
        if p==files[at] and Path(q).is_relative_to(c._history_root()):
            raise OSError(28,'full')
        return cp(p,q,*a,**kw)
    monkeypatch.setattr(shutil,'copy2',fail)
    if linked:
        result=app._perform_full_translation_mod_overwrite(app.item,dict(path=str(app.mod),
                    localization=str(app.loc)),confirm=False,notify=False)
    else:
        result=app._perform_source_mod_overwrite(app.item,confirm=False,notify=False)
    assert not result[0]
    app._closing=False
    app.progress_text=Mock()
    app._refresh_backup_restore_entries=Mock()
    app.tab_backup_restore=Mock()
    info=Mock()
    monkeypatch.setattr(m.messagebox,'showinfo',info)
    app._apply_single_overwrite_done(app.item,*result,'test')
    app._refresh_backup_restore_entries.assert_called_once()
    msg=info.call_args.args[1]
    manifest,=m.BACKUP_ROOT.rglob('backup_manifest.json')
    if at:
        assert str(manifest.parent) in msg and all(f.name in msg for f in files[:at])
        app.tab_backup_restore.master.select.assert_called_once_with(app.tab_backup_restore)
    assert all(p.read_bytes()==blob() for p in files[at:])


@pytest.mark.parametrize('extra', [('german',),('french',),('simp_chinese',),('simp_chinese','korean')])
def test_language_precedence(app, extra, monkeypatch):
    app.live.unlink()
    for lang in ('english',*extra):
        write(app.loc/lang/f'map_l_{lang}.yml',blob('Map',lang))
    write(app.loc/'english/west_l_english.yml',blob('West','english',2))
    calls=Mock(side_effect=lambda u,m,j,*a,**kw:['訳']*len(j))
    monkeypatch.setattr(c,'translate_batch',calls)
    r=c.run_translation(app.loc,app.out,auto_qa=False,dual_source=False)
    assert r['processed']==2 and sum(len(call.args[2]) for call in calls.call_args_list)==6
    assert app.dest.with_name('west_l_japanese.yml').exists()


@pytest.mark.parametrize('zh',[True,False])
def test_only_conflicting_origin_is_held(app,zh,monkeypatch):
    lang='simp_chinese' if zh else 'english'
    for folder in (app.loc,app.loc/lang):
        write(folder/f'map_l_{lang}.yml',blob('Map',lang))
    write(app.loc/lang/f'west_l_{lang}.yml',blob('West',lang,2))
    monkeypatch.setattr(c,'translate_batch',lambda u,m,j,*a,**kw:['訳']*len(j))
    run=c.run_chinese_basis_translation if zh else c.run_translation
    r=run(app.loc,app.out,auto_qa=False)
    assert r['skipped']==2 and app.dest.read_bytes()==blob('新訳')
    assert app.dest.with_name('west_l_japanese.yml').exists()


@pytest.mark.parametrize('operation',['existing','new','delete'])
@pytest.mark.parametrize('atomic',[True,False])
def test_outside_save_before_final_check(app,monkeypatch,operation,atomic):
    p=app.live
    if operation=='new':
        p.unlink()
    check=c._check_before_replace
    latest=blob('外部編集')
    def edit(path,expected):
        if atomic:
            write(app.mod/'other.tmp',latest).replace(path)
        else:
            write(path,latest)
        check(path,expected)
    monkeypatch.setattr(c,'_check_before_replace',edit)
    try:
        if operation=='delete':
            c._delete_translation(p)
        else:
            c._replace_translation(p,payload=blob('新'))
    except OSError:
        pass
    assert p.read_bytes()==latest


@pytest.mark.parametrize('whole',[True,False])
def test_late_open_handle(app,whole):
    snap=app.save()/'localization'
    write(app.live,blob('途中'))
    with app.live.open('r+b') as held:
        if whole:
            m._restore_snapshot(snap,app.mod,app.loc,True,app.safety())
        else:
            c._replace_translation(app.live,payload=blob('新'))
        held.write(blob('遅延'))
        held.truncate()
    assert blob('遅延') in tree(m.BACKUP_ROOT if whole else c._history_root()).values()


@pytest.mark.parametrize('operation',['overwrite','delete'])
def test_file_cut_and_recovery(app,monkeypatch,operation):
    # Reopen an interrupted single-file recovery record from the earlier candidate.
    saved=c._prepare_translation(app.live,blob("新") if operation=="overwrite" else None)
    c.save_json(c._pending_file(saved),{"file":str(saved)})
    app.live.rename(saved/"original")
    monkeypatch.setattr(c.os,"link",Mock(side_effect=PermissionError()))
    assert not app.live.exists()
    ask=Mock(side_effect=[False,True])
    monkeypatch.setattr(m.messagebox,'askyesno',ask)
    app._offer_interrupted_restore()
    assert not app.live.exists()
    app._offer_interrupted_restore()
    app._offer_interrupted_restore()
    assert app.live.read_bytes()==blob() and ask.call_count==2


@pytest.mark.parametrize("after", [True,False])
def test_no_gap_on_interruption(app,monkeypatch,after):
    replace=Path.replace
    def cut(src,dst):
        if dst==app.live:
            assert src.parent==dst.parent and dst.read_bytes()==blob()
            if after:
                replace(src,dst)
            raise SystemExit()
        return replace(src,dst)
    monkeypatch.setattr(Path,"replace",cut)
    with pytest.raises(SystemExit):
        c._replace_translation(app.live,payload=blob("新"))
    assert app.live.read_bytes()==(blob("新") if after else blob())
    assert blob() in tree(c._history_root()).values()


def test_retired_visible_and_user_deleted(app):
    with app.live.open('r+b') as held:
        c._replace_translation(app.live,payload=blob('新'))
        held.write(blob('遅延'))
        held.truncate()
    row,=c.file_backups()
    assert '遅延' in c.file_changes(row)
    assert row['size'] >= len(blob())+len(blob('遅延'))
    c.delete_file_backup(row)
    assert not row['entry_root'].exists() and app.live.read_bytes()==blob('新')


def test_unsupported_links_keep_verified_copy(app,monkeypatch):
    import os
    monkeypatch.setattr(os, 'link', Mock(side_effect=OSError('no links')))
    c._replace_translation(app.live,payload=blob('新'))
    assert app.live.read_bytes()==blob('新')
    assert blob() in tree(c._history_root()).values()
    assert not list(c._history_root().rglob('original'))


def test_late_save_invalidates_delete_selection(app):
    with app.live.open('r+b') as held:
        c._replace_translation(app.live,payload=blob('新'))
        row,=c.file_backups()
        held.write(blob('遅れて保存'))
        held.truncate()
    with pytest.raises(ValueError):
        c.delete_file_backup(row)
    assert (row['entry_root']/'original').read_bytes()==blob('遅れて保存')


def test_batch_does_not_truncate_recovery_notice(app,monkeypatch):
    app._closing=False
    app.queue_items=[]
    app.tab_backup_restore=Mock()
    app.progress_text=Mock()
    app._refresh_backup_restore_entries=Mock()
    app._refresh_queue_tree=app._refresh_chinese_queue_tree=app._save_workspace_state=Mock()
    info=Mock()
    monkeypatch.setattr(m.messagebox,'showinfo',info)
    app._apply_bulk_overwrite_done(0,0,14,['other']*13+[m._PartialOverwrite('recovery-path')],'normal')
    assert 'recovery-path' in info.call_args.args[1]
    app.tab_backup_restore.master.select.assert_called_once_with(app.tab_backup_restore)


@pytest.mark.parametrize('external',[True, False])
def test_patch_failure_keeps_error_and_history(app,monkeypatch,external):
    update=c.update_localization_value
    seen=[]
    def change(path,key,value):
        if seen:
            raise OSError('patch-full')
        seen.append(key)
        return update(path,key,value)
    monkeypatch.setattr(c,'update_localization_value',change)
    if external:
        app.item.update(external_translation_path=str(app.mod),
                        external_translation_localization=str(app.loc),external_gap_keys=['row0','row1'])
        ok,reason=app._perform_external_gap_overwrite(app.item,False,False)
    else:
        ok,reason=app._merge_missing_only_output(app.item,app.loc,app.mod,False,False)
    assert not ok and 'patch-full' in reason and app.live.name in reason
    assert isinstance(reason,m._PartialOverwrite)


@pytest.mark.parametrize("langs", list(combinations(
    ("english","simp_chinese","french","german","russian","korean"), 2)) + [
    ("french","russian","german"), ("english","german","french"), ("simp_chinese","german","korean")])
def test_multilingual_release_counts(app, langs, monkeypatch):
    app.live.unlink()
    for lang in langs:
        write(app.loc/lang/f"map_l_{lang}.yml",blob(lang,lang))
    write(app.loc/"english/port_l_english.yml",blob("Port","english",2))
    calls=Mock(side_effect=lambda u,m,j,*a,**kw:["訳"]*len(j))
    monkeypatch.setattr(c,"translate_batch",calls)
    r=c.run_translation(app.loc,app.out,auto_qa=False)
    assert r["processed"]==2 and sum(len(x.args[2]) for x in calls.call_args_list)==6
    assert sum(len(c.parse_localization_file(p)[1]) for p in app.out.rglob("*.yml"))==6
    expected=min(langs,key=lambda lang:(c.source_language_priority(lang,"japanese"),lang))
    assert [x.args[3] for x in calls.call_args_list if len(x.args[2])==4]==[expected]


@pytest.mark.parametrize("all_links", [True,False])
def test_link_refusal_preserves_active_name(app, monkeypatch, all_links):
    import os
    link=os.link
    def deny(src,dst):
        if all_links or app.mod in dst.parents:
            raise PermissionError()
        return link(src,dst)
    monkeypatch.setattr(os,"link",deny)
    c._replace_translation(app.live,payload=blob("新"))
    assert app.live.read_bytes()==blob("新")
    row,=c.file_backups()
    assert Path(row["backup"]).read_bytes()==blob()
    c.restore_file_backup(row)
    assert app.live.read_bytes()==blob()
    c._replace_translation(app.live.with_name("new.yml"),payload=blob())
    snap=write(app.out/"legacy"/app.rel,blob("過去"))
    m._restore_snapshot(snap.parents[1],app.mod,app.loc,False,app.safety())
    assert app.live.read_bytes()==blob("過去")


def test_only_appledouble_metadata_is_ignored(app):
    magic=bytes.fromhex("00051607")
    meta=write(app.out/"._file_l_japanese.yml",magic+b"data")
    valid=write(app.out/"._other_l_japanese.yml",blob())
    raw=write(app.out/"other_l_japanese.yml",magic)
    unknown=write(app.out/"._odd_l_japanese.yml",b"bad")
    expected={valid,raw,unknown,app.dest}
    assert set(c.gather_yml_files(app.out))==expected
    assert c.gather_yml_files(meta)==[]
    assert set(m._generated_language_files(app.out,"japanese"))==expected


@pytest.mark.parametrize("name", ["Café", "パラドックス"])
def test_snapshot_compares_canonical_names_only(app, name):
    import unicodedata
    path = write(app.loc / (name + ".txt"), b"user")
    original = m._inventory(app.loc)
    assert path.name in original
    equivalent = {unicodedata.normalize("NFD", k): v for k,v in original.items()}
    m._require_match(app.loc, equivalent, backup=True)
    path.write_bytes(b"changed")
    with pytest.raises(OSError):
        m._require_match(app.loc, equivalent, backup=True)


@pytest.mark.parametrize("legacy", [True, False])
def test_snapshot_restores_unlisted_dot_underscore_files(app, legacy):
    write(app.loc / "._user", b"real hidden file")
    snap = app.save() / "localization"
    if legacy:
        (snap.parent / "backup_manifest.json").unlink()
    write(snap / "._japanese", bytes.fromhex("0005160700020000"))
    write(snap / "japanese/._map_l_japanese.yml", bytes.fromhex("00051607"))
    app.live.write_bytes(blob("新"))
    m._restore_snapshot(snap,app.mod,app.loc,True,app.safety())
    assert tree(app.loc) == tree(snap)


@pytest.mark.parametrize("kind", ["missing","changed","extra","disguised"])
def test_snapshot_checks_dot_underscore_files(app,kind):
    write(app.loc/"._user",b"owned")
    snap = app.save()/"localization"
    if kind == "missing":
        (snap/"._user").unlink()
    elif kind == "extra":
        write(snap/"._extra", b"unrecorded")
    else:
        write(snap/"._user", b"bad" if kind=="changed" else bytes.fromhex("00051607"))
    app.live.write_bytes(blob("新"))
    with pytest.raises(OSError):
        m._restore_snapshot(snap,app.mod,app.loc,True,app.safety())
    assert app.live.read_bytes()==blob("新")


def test_snapshot_rejects_ambiguous_names(app):
    path = write(app.loc/"Café",b"user")
    expected = m._inventory(app.loc)
    expected["Cafe\u0301"] = c._fingerprint(path)
    with pytest.raises(OSError,match=m.i18n.t("u7.guard.collision").split()[0]):
        m._require_match(app.loc,expected,backup=True)


def test_manifest_can_explicitly_cover_appledouble_bytes(app):
    payload=bytes.fromhex("00051607")+b"user"
    path=write(app.loc/"._recorded",payload)
    expected=m._inventory(app.loc)
    expected[path.name]=c._fingerprint(path)
    m._require_match(app.loc,expected)
    path.write_bytes(payload+b"changed")
    with pytest.raises(OSError):
        m._require_match(app.loc,expected)


def test_recorded_magic_file_is_restored_with_snapshot(app):
    snap = app.save() / "localization"
    manifest = snap.parent / "backup_manifest.json"
    data = c.load_json(manifest,{})
    payload = bytes.fromhex("00051607") + b"explicit"
    user = write(snap/"._recorded",payload)
    data["file_hashes"][user.name] = c._fingerprint(user)
    c.save_json(manifest,data)
    m._restore_snapshot(snap,app.mod,app.loc,True,app.safety())
    assert (app.loc/user.name).read_bytes()==payload


def test_snapshot_rejects_normalized_aliases_before_copy(app,monkeypatch):
    snap=app.save()/"localization"
    manifest=snap.parent/"backup_manifest.json"
    data=c.load_json(manifest,{})
    data["file_hashes"].update({"Café": "a"*64, "Cafe\u0301": "b"*64})
    c.save_json(manifest,data)
    app.live.write_bytes(blob("現状"))
    safety=app.safety()
    copy=Mock(side_effect=AssertionError("copy must not start"))
    monkeypatch.setattr(m.shutil,"copytree",copy)
    with pytest.raises(OSError) as exc:
        m._restore_snapshot(snap,app.mod,app.loc,True,safety)
    assert m.i18n.t("u7.guard.collision") in str(exc.value)
    assert app.live.read_bytes()==blob("現状")
    copy.assert_not_called()


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("payload", [b"", b"personal memo", b"\0\x02\0\0draft"])
def test_full_restore_keeps_every_preexisting_byte(app, paired, payload):
    snapshot = app.save() / "localization"
    app.live.write_bytes(blob("更新"))
    if paired:
        write(app.loc / "memo.bin", b"ordinary")
    write(app.loc / "._memo.bin", bytes.fromhex("00051607") + payload)
    before = tree(app.loc)
    safety = app.safety()
    m._restore_snapshot(snapshot, app.mod, app.loc, True, safety)
    assert tree(safety / "localization") == before
    m._restore_snapshot(safety / "localization", app.mod, app.loc, True, app.safety())
    assert tree(app.loc) == before


def test_restore_reports_extra_bytes_in_retired_folder(app, monkeypatch):
    snapshot = app.save() / "localization"
    app.live.write_bytes(blob("現在"))
    safety = app.safety()
    rename = Path.rename
    def race(path, dst):
        result = rename(path, dst)
        if path == app.loc:
            write(dst / "._late", bytes.fromhex("00051607") + b"late")
        return result
    monkeypatch.setattr(Path, "rename", race)
    saved = m._restore_snapshot(snapshot, app.mod, app.loc, True, safety)
    assert saved and (saved / "._late").read_bytes().endswith(b"late")
    assert app.live.read_bytes() == blob()
    assert not list((m.BACKUP_ROOT/"restore-pending").glob("*.json"))


def test_late_dot_underscore_change_kept_and_reported(app):
    snapshot = app.save() / "localization"
    write(app.loc / "._mine", b"before")
    safety = app.safety()
    write(app.loc / "._mine", b"late")
    retained = m._restore_snapshot(snapshot, app.mod, app.loc, True, safety)
    assert (safety / "localization/._mine").read_bytes() == b"before"
    assert (retained / "._mine").read_bytes() == b"late"
    locations = m._restore_locations(safety, snapshot, retained)
    assert all(str(path) in locations for path in (safety,snapshot,retained))


@pytest.mark.parametrize("lang", ["english", "simp_chinese"])
@pytest.mark.parametrize("branch", ["old-0", "new"])
def test_restore_stage_is_never_a_translation_source(app, lang, branch):
    active = write(app.loc / lang / "live.yml", blob("Active", lang, 1))
    custom = write(app.mod / ".my_mod" / "extra.yml", blob("Custom", lang, 1))
    similar = write(app.mod / ".plt-restore-notes" / "mine.yml", blob("Mine", lang, 1))
    expected = {active, custom, similar}
    view = c.ApprovedSource(app.mod, "japanese")
    for n in range(3):
        stale = write(app.mod / f".plt-restore-a_12345{n}" / branch / lang / "draft.yml",
                      blob("Old", lang, 1))
    saved = write(app.mod / "retained-.plt-restore-fgh_2345/old-0/draft.yml",
                  blob("Retained", lang, 1))
    assert c.gather_yml_files(saved) == []
    assert not view.has_new_rows()
    for _ in range(2):
        view = c.ApprovedSource(app.mod, "japanese")
        assert set(view.files) == expected
        with c.approved_source(view):
            assert set(c.gather_yml_files(app.mod, "japanese")) == expected
    assert c.gather_yml_files(stale.parent) == c.gather_yml_files(stale) == []
    assert c.collect_translation_qa_pairs(stale, app.out) == []
    assert stale.read_bytes() == blob("Old", lang, 1)


def test_recovery_skips_appledouble_marker(app, monkeypatch):
    sidecar = write(m.BACKUP_ROOT / "restore-pending/._.plt-restore-a_123456.json",
                    bytes.fromhex("00051607"))
    error = Mock()
    monkeypatch.setattr(m.messagebox, "showerror", error)
    app._offer_interrupted_restore()
    error.assert_not_called()
    assert sidecar.exists()


@pytest.mark.parametrize("lang", ["english", "simp_chinese"])
@pytest.mark.parametrize("name", [".work", ".plt-restore-archive", ".plt-restore-20261230",
                                  ".plt-restore-original", "retained-.plt-restore-personal",
                                  ".plt-restore-İstanbul"])
def test_restore_lookalike_without_staged_contents_is_user_input(app, lang, name):
    base = write(app.loc / lang / "base.yml", blob("Base", lang, 1))
    custom = write(base.parent / name / "extra.yml", blob("Own", lang, 1))
    assert set(c.ApprovedSource(app.mod, "japanese").files) == {base, custom}
    assert c.gather_yml_files(custom) == [custom]
    assert c.gather_yml_files(custom.parent) == [custom]


@pytest.mark.parametrize("mode", ["normal", "chinese"])
def test_skipped_stage_logged_once_per_folder(app, mode):
    stage = app.mod / ".plt-restore-1234_abc"
    stale = write(stage / "old-1/english/draft.yml", blob("Private", "english"))
    other = write(app.mod / ".plt-restore-20261230/english/live.yml", blob("Active", "english"))
    events = Mock()
    with m._restore_skip_log(events, mode):
        assert c.gather_yml_files(stale) == []
        assert set(c.gather_yml_files(app.mod)) == {app.live, other}
        assert c.gather_yml_files(stage) == []
    events.put.assert_called_once()
    channel, line = events.put.call_args.args[0]
    assert channel == mode + "_log"
    assert str(stage) in line and "Private" not in line and len(line.splitlines()) == 1
