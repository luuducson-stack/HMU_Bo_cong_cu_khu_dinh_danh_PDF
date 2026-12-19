"""Workspace routes: create the Desktop workspace, read its config, open its folders, pick a folder."""

from pathlib import Path

from hmu import system
from hmu.delivery import get_workspace_config, init_desktop_workspace


def _open_explorer(app, target_key):
    ws_cfg = get_workspace_config(app.root)
    if not ws_cfg:
        raise ValueError('Chưa khởi tạo workspace')
    t_path = (
        Path(ws_cfg['data_root'])
        if target_key == 'data_root'
        else (Path(ws_cfg['data_deidentified']) if target_key == 'data_deidentified' else Path(ws_cfg['workspace_dir']))
    )
    system.open_in_explorer(t_path)
    return {'status': 'ok', 'opened': str(t_path)}


def state(app, request):
    return get_workspace_config(app.root) or {}


def open_explorer_get(app, request):
    return _open_explorer(app, request.q('target', 'workspace'))


def open_explorer_post(app, request):
    req = request.json()
    return _open_explorer(app, req.get('target', 'workspace'))


def init(app, request):
    req = request.json()
    ws_name = req.get('workspace_name', '')
    d_base = req.get('desktop_base')
    return init_desktop_workspace(ws_name, internal_root=app.root, desktop_base=d_base)


def pick_folder(app, request):
    req = request.json()
    initial_dir = req.get('initial_dir') if isinstance(req, dict) else None
    target_field = req.get('target') if isinstance(req, dict) else None
    with app.unlocked():
        chosen = system.pick_folder_dialog(initial_dir)
    if chosen:
        if target_field in {None, 'localPath'}:
            app.save_session(selected_path=chosen)
        elif target_field == 'folderDestination':
            app.save_session(destination=chosen)
        return {'path': chosen}
    return {'path': None, 'cancelled': True}
