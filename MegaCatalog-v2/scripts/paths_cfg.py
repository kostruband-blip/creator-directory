import os, pathlib
def mc_root() -> pathlib.Path:
    v = (os.environ.get('MC_ROOT') or '').strip()
    return pathlib.Path(v) if v else pathlib.Path(r'C:\MegaCatalog-v2')
def mc_data() -> pathlib.Path:
    v = (os.environ.get('MC_DATA') or '').strip()
    if v:
        return pathlib.Path(v)
    la = (os.environ.get('LOCALAPPDATA') or '').strip()
    return (pathlib.Path(la) / 'MegaCatalog-v2') if la else (pathlib.Path.home() / '.local' / 'share' / 'MegaCatalog-v2')
