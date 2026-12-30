from zipfile import ZipFile

import pytest

from tools.check_bundled_notices import MAC_RESOURCES, NOTICES, ROOT, check_notices


@pytest.mark.parametrize("missing", [None, *NOTICES])
def test_macos_notices(tmp_path, missing):
    path = tmp_path / "macOS.zip"
    with ZipFile(path, "w") as archive:
        for name in NOTICES:
            # A copy outside the app must not satisfy the check.
            prefix = "" if name == missing else MAC_RESOURCES
            archive.write(ROOT / name, prefix + name)
    if missing:
        with pytest.raises(KeyError, match=missing):
            check_notices(path)
    else:
        check_notices(path)


@pytest.mark.parametrize("suffix, missing", [(".exe", "LICENSE"), ("", "THIRD_PARTY_NOTICES.txt")])
def test_onefile_notices(tmp_path, suffix, missing):
    writer = pytest.importorskip("PyInstaller.archive.writers").CArchiveWriter
    path = tmp_path / ("ParadoxLocalizationTranslator" + suffix)
    entries = [(name, str(ROOT / name), True, "x") for name in NOTICES]
    writer(str(path), entries, "python")
    check_notices(path)

    incomplete = tmp_path / "incomplete"
    writer(str(incomplete), [e for e in entries if e[0] != missing], "python")
    with pytest.raises(KeyError, match=missing):
        check_notices(incomplete)

    wrong = tmp_path / "incorrect"
    writer(str(wrong), [(name, str(ROOT / "VERSION"), True, "x") for name in NOTICES], "python")
    with pytest.raises(ValueError, match="LICENSE"):
        check_notices(wrong)
