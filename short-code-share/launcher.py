"""中文一键启动、关闭。服务进程隐藏；只管理此项目自己的实例。"""
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONTROL = BASE / 'data' / 'control'
CONTROL.mkdir(parents=True, exist_ok=True)
RECORD = CONTROL / 'server.json'


def read_status(url):
    with urllib.request.urlopen(url + '/api/status', timeout=1) as response:
        return json.load(response)


def open_app_window(url):
    """使用独立浏览器应用窗口，避免沿用用户已经最大化的浏览器。"""
    candidates = [
        Path(os.getenv('PROGRAMFILES(X86)', r'C:\Program Files (x86)'))/'Microsoft/Edge/Application/msedge.exe',
        Path(os.getenv('PROGRAMFILES', r'C:\Program Files'))/'Microsoft/Edge/Application/msedge.exe',
        Path(os.getenv('PROGRAMFILES', r'C:\Program Files'))/'Google/Chrome/Application/chrome.exe',
        Path(os.getenv('LOCALAPPDATA', ''))/'Google/Chrome/Application/chrome.exe',
    ]
    browser = next((path for path in candidates if path.is_file()), None)
    if browser:
        subprocess.Popen([
            str(browser), '--app='+url, '--new-window', '--window-size=900,680',
            '--window-position=80,60', '--user-data-dir='+str(BASE/'data'/'app-browser'),
            '--no-first-run', '--no-default-browser-check',
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print('已打开小茶灵独立小窗口，可拖动和调整大小。')
    else:
        webbrowser.open(url)
        print('未找到 Edge 或 Chrome，已用默认浏览器打开；首页仍使用紧凑布局。')


def start(open_browser=True):
    if RECORD.exists():
        record = json.loads(RECORD.read_text('utf-8'))
        try:
            status = read_status(record['url'])
            if status['instance'] == record['instance']:
                print('小茶灵已经在运行：' + record['url'])
                if open_browser:
                    open_app_window(record['url'])
                return
        except (OSError, urllib.error.URLError, KeyError):
            pass
    port = None
    for candidate in range(8765, 8776):
        probe = socket.socket()
        try:
            probe.bind(('127.0.0.1', candidate))
            port = candidate
            break
        except OSError:
            pass
        finally:
            probe.close()
    if port is None:
        raise RuntimeError('8765 至 8775 端口均被占用，请关闭之前的小茶灵测试窗口后重试。')
    env = os.environ.copy()
    stop_token = secrets.token_urlsafe(32)
    env.update(XCT_MODE='local-test', XCT_DATA=str(BASE/'data'/'local-test'), XCT_PORT=str(port),
               XCT_STOP_TOKEN=stop_token, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    log = CONTROL / '服务日志.txt'
    with log.open('ab') as output:
        process = subprocess.Popen([sys.executable, '-u', str(BASE/'app.py')], cwd=BASE, env=env,
                                   stdout=output, stderr=output,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    url = f'http://127.0.0.1:{port}'
    for _ in range(60):
        if process.poll() is not None:
            raise RuntimeError('启动失败，请查看 data/control/服务日志.txt。')
        try:
            state = read_status(url)
            if state['mode'] == 'local-test':
                RECORD.write_text(json.dumps({'pid':process.pid,'url':url,'instance':state['instance'],'stop_token':stop_token}),encoding='utf-8')
                print('小茶灵工具集已启动：' + url)
                if state['initialized']:
                    print('原账号、号码和资料已保留；请使用原账号登录。')
                else:
                    print('首次使用请点「上传资源」，建立你自己的管理员账号。')
                print('关闭此窗口不会关闭网站；退出时双击 stop.cmd。')
                if open_browser:
                    open_app_window(url)
                return
        except (OSError, urllib.error.URLError, KeyError):
            time.sleep(.2)
    raise RuntimeError('启动等待超时，请查看服务日志。')


def stop():
    if not RECORD.exists():
        print('没有由本项目一键启动的服务。')
        return
    record = json.loads(RECORD.read_text('utf-8'))
    try:
        if read_status(record['url'])['instance'] != record['instance']:
            raise RuntimeError('此地址现在由其他实例使用，未执行关闭。')
        request = urllib.request.Request(record['url']+'/api/local-stop', data=b'{}', method='POST',
                                        headers={'Content-Type':'application/json','X-XCT-Stop':record['stop_token']})
        with urllib.request.urlopen(request, timeout=3) as response:
            response.read()
    except (OSError, urllib.error.URLError):
        print('服务已经关闭或无法连接；未终止任何其他进程。')
        return
    for _ in range(30):
        try:
            read_status(record['url'])
            time.sleep(.2)
        except (OSError, urllib.error.URLError):
            print('小茶灵已安全关闭。数据库和文件均保留。')
            return
    print('已发送安全关闭请求，请稍后检查。')


if __name__ == '__main__':
    # 锁定此项目的一键控制，避免两次双击争抢端口或覆盖关闭令牌。
    with (CONTROL/'launcher.lock').open('a+b') as lock:
        try:
            if os.name=='nt':
                import msvcrt
                if lock.tell()==0:
                    lock.write(b'0')
                    lock.flush()
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            action=sys.argv[1] if len(sys.argv)>1 else 'start'
            if action=='stop':
                stop()
            else:
                start(open_browser='--no-browser' not in sys.argv)
        except Exception as exc:
            print('操作未完成：'+str(exc))
            sys.exit(1)
