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
def mc_exports() -> pathlib.Path:
    # Exports (dataset + site-live) отводится в отдельную папку, чтобы несколько
    # каталогов на одной машине не перезаписывали витрину друг друга.
    # Дефолт ${MC_EXPORTS_DIR:-$MC_ROOT/data/exports} защищает текущий каталог.
    v = (os.environ.get('MC_EXPORTS_DIR') or '').strip()
    return pathlib.Path(v) if v else mc_root() / 'data' / 'exports'
def mc_site() -> pathlib.Path:
    return mc_exports() / 'site-live'
def mc_dataset() -> pathlib.Path:
    return mc_exports() / 'auto-approved-dataset.json'
def mc_profile() -> str:
    return (os.environ.get('MC_PROFILE') or 'saas').strip() or 'saas'
