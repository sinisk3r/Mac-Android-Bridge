from flask import Flask, jsonify, request, send_file
import subprocess, os, tempfile, re, mimetypes
from pathlib import Path

app = Flask(__name__, static_folder='.', static_url_path='')

ADB   = os.path.expanduser('~/Library/Android/sdk/platform-tools/adb')
PORT  = 7247


def adb(*args, serial=None):
    cmd = [ADB]
    if serial:
        cmd += ['-s', serial]
    cmd += list(args)
    return subprocess.run(cmd, capture_output=True, text=True)


def parse_ls(output, base_path):
    items = []
    for line in output.strip().split('\n'):
        line = line.strip()
        if not line or line.startswith('total'):
            continue
        m = re.match(
            r'^([dlrwx\-@]{10})\s+\d+\s+\S+\s+\S+\s+(\d+)\s+'
            r'(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+(.+)$',
            line
        )
        if not m:
            continue
        perms, size, date, name_field = m.groups()
        is_dir = perms[0] in ('d', 'l')
        name   = name_field.split(' -> ')[0].strip() if ' -> ' in name_field else name_field.strip()
        if name in ('.', '..'):
            continue
        items.append({
            'name':   name,
            'is_dir': is_dir,
            'size':   int(size) if not is_dir else 0,
            'date':   date.strip(),
            'path':   base_path.rstrip('/') + '/' + name,
        })
    items.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
    return items


# ── Device endpoints ───────────────────────────────────────────────────────

@app.route('/api/devices')
def devices():
    r = adb('devices', '-l')
    result = []
    for line in r.stdout.strip().split('\n')[1:]:
        if not line.strip() or 'offline' in line:
            continue
        parts = line.split()
        if len(parts) < 2 or parts[1] != 'device':
            continue
        serial = parts[0]
        attrs  = dict(kv.split(':', 1) for kv in parts[2:] if ':' in kv)
        model  = adb('shell', 'getprop', 'ro.product.model', serial=serial).stdout.strip()
        brand  = adb('shell', 'getprop', 'ro.product.brand', serial=serial).stdout.strip()
        ver    = adb('shell', 'getprop', 'ro.build.version.release', serial=serial).stdout.strip()
        result.append({
            'serial':  serial,
            'model':   model or attrs.get('model', serial),
            'brand':   brand.capitalize() if brand else '',
            'android': ver,
            'product': attrs.get('product', ''),
        })
    return jsonify(result)


@app.route('/api/phone/ls')
def phone_ls():
    serial = request.args.get('serial')
    path   = request.args.get('path', '/sdcard')
    # trailing slash forces ls to follow symlinks (e.g. /sdcard → /storage/self/primary)
    r = adb('shell', 'ls', '-la', path.rstrip('/') + '/', serial=serial)
    return jsonify(parse_ls(r.stdout, path))


@app.route('/api/phone/storage')
def phone_storage():
    serial = request.args.get('serial')
    r = adb('shell', 'df', '/sdcard', serial=serial)
    for line in r.stdout.strip().split('\n')[1:]:
        parts = line.split()
        if len(parts) >= 4:
            try:
                total = int(parts[1]) * 1024
                used  = int(parts[2]) * 1024
                return jsonify({'total': total, 'used': used, 'free': total - used})
            except:
                pass
    return jsonify({'total': 0, 'used': 0, 'free': 0})


@app.route('/api/phone/pull')
def phone_pull():
    serial   = request.args.get('serial')
    path     = request.args.get('path')
    filename = os.path.basename(path)
    tmp      = tempfile.mktemp(suffix='_' + filename)
    r = adb('pull', path, tmp, serial=serial)
    if r.returncode != 0 or not os.path.exists(tmp):
        return jsonify({'error': r.stderr}), 500
    return send_file(tmp, as_attachment=True, download_name=filename)


@app.route('/api/phone/preview')
def phone_preview():
    serial   = request.args.get('serial')
    path     = request.args.get('path')
    filename = os.path.basename(path)
    tmp      = tempfile.mktemp(suffix='_' + filename)
    r = adb('pull', path, tmp, serial=serial)
    if r.returncode != 0 or not os.path.exists(tmp):
        return jsonify({'error': r.stderr}), 500
    mime, _ = mimetypes.guess_type(filename)
    mime = mime or 'application/octet-stream'
    return send_file(tmp, mimetype=mime, as_attachment=False, download_name=filename)


@app.route('/api/phone/push', methods=['POST'])
def phone_push():
    serial = request.form.get('serial')
    dest   = request.form.get('dest', '/sdcard/Download')
    file   = request.files['file']
    tmp    = tempfile.mktemp(suffix='_' + file.filename)
    file.save(tmp)
    r = adb('push', tmp, dest + '/' + file.filename, serial=serial)
    try:
        os.unlink(tmp)
    except:
        pass
    return jsonify({'ok': r.returncode == 0, 'msg': (r.stderr or r.stdout).strip()})


@app.route('/api/phone/push-local', methods=['POST'])
def phone_push_local():
    data      = request.json
    serial    = data.get('serial')
    mac_path  = data.get('mac_path', '')
    phone_dest = data.get('phone_dest', '/sdcard/Download')
    if not os.path.isfile(mac_path):
        return jsonify({'error': 'Not a file'}), 400
    filename = os.path.basename(mac_path)
    r = adb('push', mac_path, phone_dest + '/' + filename, serial=serial)
    return jsonify({'ok': r.returncode == 0, 'msg': (r.stderr or r.stdout).strip()})


@app.route('/api/phone/mkdir', methods=['POST'])
def phone_mkdir():
    data   = request.json
    serial = data.get('serial')
    path   = data.get('path', '').strip()
    if not path:
        return jsonify({'error': 'No path'}), 400
    r = adb('shell', 'mkdir', '-p', path, serial=serial)
    return jsonify({'ok': r.returncode == 0})


@app.route('/api/phone/delete', methods=['POST'])
def phone_delete():
    data   = request.json
    serial = data.get('serial')
    path   = data.get('path', '').strip()
    if not path or path in ('/', '/sdcard', '/sdcard/'):
        return jsonify({'error': 'Refusing to delete root'}), 400
    r = adb('shell', 'rm', '-rf', path, serial=serial)
    return jsonify({'ok': r.returncode == 0})


@app.route('/api/phone/rename', methods=['POST'])
def phone_rename():
    data   = request.json
    serial = data.get('serial')
    src    = data.get('src', '').strip()
    name   = data.get('name', '').strip()
    if not src or not name or '/' in name:
        return jsonify({'error': 'Invalid'}), 400
    parent = '/'.join(src.rstrip('/').split('/')[:-1])
    dest   = parent + '/' + name
    r = adb('shell', 'mv', src, dest, serial=serial)
    return jsonify({'ok': r.returncode == 0})


@app.route('/api/mac/ls')
def mac_ls():
    path = request.args.get('path', str(Path.home() / 'Downloads'))
    path = os.path.expanduser(path)
    if not os.path.isdir(path):
        return jsonify({'error': 'Not a directory'}), 400
    try:
        items = []
        with os.scandir(path) as it:
            for entry in it:
                if entry.name.startswith('.'):
                    continue
                try:
                    stat = entry.stat()
                    items.append({
                        'name':   entry.name,
                        'is_dir': entry.is_dir(),
                        'size':   stat.st_size if not entry.is_dir() else 0,
                        'path':   entry.path,
                    })
                except:
                    pass
        items.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
        return jsonify({'items': items, 'path': path})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/')
def index():
    return send_file('index.html')


if __name__ == '__main__':
    print(f'\n  Bridge  →  http://localhost:{PORT}\n')
    app.run(port=PORT, debug=False, threaded=True)
