"""Generate same-build Windows launcher variants without touching the PyInstaller archive."""
import json
from pathlib import Path
import shutil
import sys

import pefile
from PyInstaller.utils.win32.icon import CopyIcons_FromIco
from PyInstaller.utils.win32.winutils import update_exe_pe_checksum

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ddm.app_icon import DEFAULT_STYLE, ICON_FILES
from ddm.windows_exe_icons import MANIFEST, VARIANT_FILES, digest


def build_variants(executable):
    executable = Path(executable).resolve()
    package = executable.parent
    with pefile.PE(str(executable), fast_load=True) as pe:
        offset = pe.get_overlay_data_start_offset()
        if not offset or pe.OPTIONAL_HEADER.DATA_DIRECTORY[4].Size:
            raise ValueError('Expected an unsigned PyInstaller executable with an attached archive.')
    image = executable.read_bytes()
    hashes = {}
    for style, relative in VARIANT_FILES.items():
        variant = package / relative
        variant.parent.mkdir(parents=True, exist_ok=True)
        if style == DEFAULT_STYLE:
            shutil.copyfile(executable, variant)
        else:
            variant.write_bytes(image[:offset])
            CopyIcons_FromIco(str(variant), [str(package / 'assets' / ICON_FILES[style])])
            with variant.open('ab') as output:
                output.write(image[offset:])
            update_exe_pe_checksum(str(variant))
        hashes[style] = digest(variant)
    if len(set(hashes.values())) != len(ICON_FILES):
        raise ValueError('EXE icon variants must be distinct.')
    (package / MANIFEST).write_text(json.dumps(hashes), encoding='utf-8')


if __name__ == '__main__':
    build_variants(sys.argv[1])
