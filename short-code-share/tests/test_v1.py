import io
import json
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from app import create_app, MAX_FILE
from database import DAY, MB, status

PASSWORD = 'Testing-password-2026'


def captcha(client):
    data = client.get('/api/challenge').json()
    values = list(map(int, re.findall(r'\d+', data['question'])))
    return {'challenge_id': data['id'], 'answer': str(sum(values))}


def authenticate(client, name, action='register'):
    route = '/api/setup' if action == 'setup' else '/api/auth/' + action
    response = client.post(route, json={'username': name, 'password': PASSWORD, **captcha(client)})
    assert response.status_code == 200, response.text
    client.headers['X-CSRF-Token'] = response.json()['csrf']
    return response.json()['user']


@pytest.fixture
def env(tmp_path):
    app = create_app(tmp_path / 'data', 'local-test')
    with TestClient(app) as admin, TestClient(app) as owner, TestClient(app) as visitor:
        a = authenticate(admin, '管理测试员', 'setup')
        u = authenticate(owner, '车位测试员')
        space = owner.post('/api/spaces/claim/free', json={}).json()
        yield app, admin, owner, visitor, space, a, u


def text_resource(owner, code, body='一份测试教程'):
    res = owner.post(f'/api/spaces/{code}/resources', json={'kind':'text','title':'测试教程','body':body})
    assert res.status_code == 200, res.text
    return res.json()['id']


def file_resource(owner, code, payload=b'hello', filename='readme.txt', mime='text/plain'):
    response = owner.post(f'/api/spaces/{code}/files', files={'file':(filename,payload,mime)})
    assert response.status_code == 200, response.text
    return response.json()['id']


def approve(admin, rid):
    res = admin.post('/api/admin/resources/'+rid, json={'action':'approve','reason':'人工检查通过'})
    assert res.status_code == 200, res.text


def expiry(app, space, value):
    with app.state.db.transaction() as conn:
        conn.execute('UPDATE spaces SET expires=? WHERE id=?', (value, space['id']))


def test_official_reserved_and_unique(env):
    app, admin, owner, visitor, space, *_ = env
    assert space['code'] not in (10000,11111,66666,88888)
    for code in (10000,11111,66666,88888):
        assert visitor.get('/api/spaces/'+str(code)).status_code == 200
        assert owner.post('/api/spaces/claim/permanent',json={'code':code,'password':PASSWORD}).status_code == 409
    with pytest.raises(Exception):
        with app.state.db.transaction() as conn:
            conn.execute("INSERT INTO spaces(id,code,owner_id,kind,title,created) VALUES ('bad',11111,?,'monthly','bad',0)",(space['owner_id'],))
    assert admin.get('/api/admin/dashboard').json()['remaining_codes'] == 89995


def test_first_free_30_days_and_idempotent_claim(env):
    app, admin, owner, visitor, space, *_ = env
    assert abs(space['expires'] - int(time.time()) - 30*DAY) < 5
    assert space['quota'] == 50*MB
    assert owner.post('/api/spaces/claim/free',json={}).json()['id'] == space['id']


def test_register_login_logout_and_hashes(env):
    app, admin, owner, visitor, space, a, u = env
    saved = app.state.db.one('SELECT * FROM users WHERE id=?',(u['id'],))
    assert saved['password_hash'].startswith('scrypt$') and PASSWORD not in saved['password_hash']
    assert owner.post('/api/auth/logout',json={}).status_code == 200
    assert owner.get('/api/auth/me').json()['user'] is None
    authenticate(owner,'车位测试员','login')
    assert owner.get('/api/my/spaces').json()[0]['code'] == space['code']
    record=app.state.db.one('SELECT * FROM sessions WHERE user_id=?',(u['id'],))
    token=owner.cookies.get(app.state.session_cookie_name)
    assert token and record['token_hash'] != token


def test_captcha_single_use_wrong_password(env):
    app, admin, owner, visitor, space, *_ = env
    c=captcha(visitor)
    bad=visitor.post('/api/auth/login',json={'username':'车位测试员','password':'wrong-password',**c})
    assert bad.status_code==401
    reused=visitor.post('/api/auth/login',json={'username':'车位测试员','password':PASSWORD,**c})
    assert reused.status_code==400


def test_auth_csrf_idor_and_origin(env):
    app, admin, owner, visitor, space, *_ = env
    assert visitor.post('/api/spaces/claim/free',json={}).status_code == 401
    token=owner.headers.pop('X-CSRF-Token')
    assert owner.post('/api/spaces/claim/free',json={}).status_code==403
    owner.headers['X-CSRF-Token']=token
    assert owner.post('/api/spaces/claim/free',json={},headers={'Origin':'https://bad.example'}).status_code==403
    authenticate(visitor,'另一测试员')
    assert visitor.put('/api/spaces/'+str(space['code']),json={'title':'夺取主页'}).status_code==403
    assert visitor.get('/api/admin/dashboard').status_code==403
    assert visitor.get('/api/spaces/'+str(space['code'])+'/export').status_code==403


def test_multi_resources_edit_pending_and_public(env):
    app, admin, owner, visitor, space, *_ = env
    code=space['code']
    rid=text_resource(owner,code)
    link=owner.post(f'/api/spaces/{code}/resources',json={'kind':'link','title':'项目地址','url':'https://github.com/vastsa/FileCodeBox'}).json()['id']
    file=file_resource(owner,code)
    assert len(visitor.get('/api/spaces/'+str(code)).json()['resources'])==0
    for r in (rid,link,file):approve(admin,r)
    data=visitor.get('/api/spaces/'+str(code)).json()
    assert len(data['resources'])==3
    assert all('blob' not in r and 'sha256' not in r for r in data['resources'])
    assert owner.put('/api/resources/'+rid,json={'kind':'text','title':'更新教程','body':'新版本教程'}).status_code==200
    assert len(visitor.get('/api/spaces/'+str(code)).json()['resources'])==2
    assert owner.put('/api/spaces/'+str(code),json={'title':'我的工具箱','description':'更新介绍'}).status_code==200
    assert visitor.get('/api/spaces/'+str(code)).json()['title']=='我的工具箱'


def test_public_download_is_attachment_and_pending_isolated(env):
    app, admin, owner, visitor, space, *_ = env
    rid=file_resource(owner,space['code'],b'actual-file-content')
    url='/api/resources/'+rid+'/download'
    assert visitor.get(url).status_code==403
    assert owner.get(url).content==b'actual-file-content'
    approve(admin,rid)
    res=visitor.get(url)
    assert res.content==b'actual-file-content'
    assert 'attachment' in res.headers['content-disposition']
    assert res.headers['x-content-type-options']=='nosniff'
    assert visitor.get('/uploads/objects/'+rid).status_code==404


def test_private_password_and_admin_audit(env):
    app, admin, owner, visitor, space, *_ = env
    rid=file_resource(owner,space['code'])
    approve(admin,rid)
    path='/api/spaces/'+str(space['code'])
    owner.put(path,json={'title':'私密车位','password':'secret-123'})
    assert visitor.get(path).status_code==401
    assert visitor.get('/api/resources/'+rid+'/download').status_code==401
    assert visitor.post(path+'/unlock',json={'password':'secret-123'}).status_code==200
    assert visitor.get('/api/resources/'+rid+'/download').status_code==200
    assert admin.get(path).status_code==200
    assert admin.get('/api/resources/'+rid+'/download').status_code==200
    logs=app.state.db.all("SELECT * FROM audit WHERE action='下载原始资源审核'")
    assert len(logs)==1
    owner.put(path,json={'title':'私密车位','password':'changed-123'})
    assert visitor.get(path).status_code==401


@pytest.mark.parametrize('name,payload,mime',[
    ('video.mp4',b'\x00\x00\x00\x20ftyp','video/mp4'),
    ('evil.exe',b'MZ'+b'0'*100,'application/octet-stream'),
    ('fake.png',b'not-a-png','image/png'),
    ('fake.txt',b'MZ'+b'0'*100,'text/plain'),
    ('attack.svg',b'<svg onload=alert(1)>','image/svg+xml'),
    ('attack.html',b'<script>alert(1)</script>','text/html'),
    ('fake.txt',b'\x00binary','text/plain'),
])
def test_forbidden_and_forged_files(env,name,payload,mime):
    app, admin, owner, visitor, space, *_ = env
    res=owner.post(f"/api/spaces/{space['code']}/files",files={'file':(name,payload,mime)})
    assert res.status_code==403
    assert app.state.db.one('SELECT COUNT(*) AS n FROM resources')['n']==0


def test_size_quota_budget_and_delete_capacity(env):
    app, admin, owner, visitor, space, *_ = env
    path=f"/api/spaces/{space['code']}/files"
    assert owner.post(path,files={'file':('large.txt',b'a'*(MAX_FILE+1),'text/plain')}).status_code==413
    with app.state.db.transaction() as conn:
        conn.execute('UPDATE spaces SET quota=5 WHERE id=?',(space['id'],))
    assert owner.post(path,files={'file':('small.txt',b'123456','text/plain')}).status_code==413
    rid=file_resource(owner,space['code'],b'12345')
    assert owner.delete('/api/resources/'+rid).status_code==200
    assert app.state.db.one("SELECT SUM(size) AS n FROM resources WHERE status!='deleted'")['n'] is None
    with app.state.db.transaction() as conn:
        conn.execute('UPDATE config SET value=? WHERE key=?',(json.dumps(5),'budget'))
    assert owner.post(path,files={'file':('small.txt',b'12345','text/plain')}).status_code==507


def test_zip_traversal_scripts_and_bombs(env):
    app, admin, owner, visitor, space, *_ = env
    for filename,payload in [('../secret.txt',b'x'),('evil.ps1',b'x'),('nested.zip',b'x'),('large.txt',b'a'*(101*MB))]:
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:z.writestr(filename,payload)
        res=owner.post(f"/api/spaces/{space['code']}/files",files={'file':('pack.zip',buffer.getvalue(),'application/zip')})
        assert res.status_code==403


def test_expiry_boundaries_and_recovery(env):
    app, admin, owner, visitor, space, *_ = env
    now=int(time.time())
    assert status({**space,'expires':now+1},now)=='active'
    assert status({**space,'expires':now},now)=='grace'
    assert status({**space,'expires':now-30*DAY+1},now)=='grace'
    assert status({**space,'expires':now-30*DAY},now)=='frozen'
    rid=file_resource(owner,space['code']);approve(admin,rid)
    expiry(app,space,now-10*DAY)
    assert visitor.get('/api/resources/'+rid+'/download').status_code==200
    assert owner.post(f"/api/spaces/{space['code']}/files",files={'file':('a.txt',b'x','text/plain')}).status_code==423
    expiry(app,space,now-31*DAY)
    assert visitor.get('/api/resources/'+rid+'/download').status_code==423
    assert owner.get(f"/api/spaces/{space['code']}").status_code==200
    export=owner.get(f"/api/spaces/{space['code']}/export")
    assert export.status_code==200
    assert len(zipfile.ZipFile(io.BytesIO(export.content)).namelist())==2
    event=owner.post(f"/api/spaces/{space['code']}/renewal",json={}).json()
    done=owner.post('/api/rewards/'+event['id']+'/simulate',json={'outcome':'success'}).json()
    assert abs(done['expires']-now-30*DAY)<5
    assert visitor.get('/api/resources/'+rid+'/download').status_code==200
    assert owner.post('/api/spaces/claim/free',json={}).json()['code']==space['code']


def test_reward_early_delayed_failed_unique_and_idempotent(env):
    app, admin, owner, visitor, space, *_ = env
    path=f"/api/spaces/{space['code']}/renewal"
    assert owner.post(path,json={}).status_code==409
    end=int(time.time())+6*DAY
    expiry(app,space,end)
    event=owner.post(path,json={}).json()
    assert owner.post(path,json={}).json()['id']==event['id']
    target='/api/rewards/'+event['id']+'/simulate'
    assert owner.post(target,json={'outcome':'waiting'}).json()['state']=='pending'
    assert app.state.db.one('SELECT expires FROM spaces WHERE id=?',(space['id'],))['expires']==end
    assert owner.post(target,json={'outcome':'nofill'}).json()['state']=='failed'
    event=owner.post(path,json={}).json()
    target='/api/rewards/'+event['id']+'/simulate'
    assert owner.post(target,json={'outcome':'failed'}).json()['state']=='failed'
    event=owner.post(path,json={}).json()
    target='/api/rewards/'+event['id']+'/simulate'
    first=owner.post(target,json={'outcome':'success'}).json()
    second=owner.post(target,json={'outcome':'success'}).json()
    assert first['expires']==end+30*DAY and second['idempotent']
    assert owner.post(path,json={}).status_code==409
    assert app.state.db.one("SELECT COUNT(*) AS n FROM rewards WHERE state='success'")['n']==1


def test_concurrent_reward_and_capacity_and_free_claim(env):
    app, admin, owner, visitor, space, *_ = env
    expiry(app,space,int(time.time()))
    event=owner.post(f"/api/spaces/{space['code']}/renewal",json={}).json()
    with ThreadPoolExecutor(max_workers=4) as pool:
        result=list(pool.map(lambda _:owner.post('/api/rewards/'+event['id']+'/simulate',json={'outcome':'success'}),range(4)))
    assert all(r.status_code==200 for r in result)
    assert sum(not r.json()['idempotent'] for r in result)==1
    with app.state.db.transaction() as conn:
        conn.execute('UPDATE spaces SET quota=10 WHERE id=?',(space['id'],))
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(lambda _:owner.post(f"/api/spaces/{space['code']}/files",files={'file':('a.txt',b'123456','text/plain')}),range(2)))
    assert sorted(r.status_code for r in result)==[200,413]
    with ThreadPoolExecutor(max_workers=4) as pool:
        claims=list(pool.map(lambda _:owner.post('/api/spaces/claim/free',json={}).json()['code'],range(4)))
    assert len(set(claims))==1


def test_production_isolation_and_no_browser_rewards(tmp_path):
    local=create_app(tmp_path/'separate','local-test')
    with pytest.raises(Exception):create_app(tmp_path/'separate','production')
    prod=create_app(tmp_path/'production','production')
    with TestClient(prod,base_url='https://testserver') as client:
        authenticate(client,'生产管理员','setup')
        space=client.post('/api/spaces/claim/free',json={}).json()
        assert client.post(f"/api/spaces/{space['code']}/renewal",json={}).status_code==403
        assert client.post('/api/rewards/fake/simulate',json={'outcome':'success'}).status_code==403
        assert 'Secure' in client.post('/api/auth/login',json={'username':'生产管理员','password':PASSWORD,**captcha(client)}).headers['set-cookie']


def test_permanent_claim_activate_revoke_no_recycling(env):
    app, admin, owner, visitor, space, *_ = env
    code=next(n for n in range(23456,23480) if n!=space['code'])
    response=owner.post('/api/spaces/claim/permanent',json={'code':code,'password':PASSWORD})
    assert response.status_code==200 and response.json()['status']=='pending'
    assert visitor.get('/api/spaces/'+str(code)).status_code==404
    assert admin.post('/api/admin/spaces/'+str(code),json={'action':'activate','reason':'手动开通'}).status_code==200
    assert visitor.get('/api/spaces/'+str(code)).status_code==200
    admin.post('/api/admin/spaces/'+str(code),json={'action':'revoke','reason':'撤销使用权限'})
    assert owner.post('/api/spaces/claim/permanent',json={'code':code,'password':PASSWORD}).status_code==409
    assert app.state.db.one('SELECT owner_id FROM spaces WHERE code=?',(code,))['owner_id']==space['owner_id']


def test_admin_management_pause_freeze_renew_quota_disable_and_audit(env):
    app, admin, owner, visitor, space, a, u = env
    path='/api/admin/spaces/'+str(space['code'])
    assert admin.post(path,json={'action':'freeze','reason':'违规审核'}).status_code==200
    assert visitor.get('/api/spaces/'+str(space['code'])).status_code==423
    assert owner.get(f"/api/spaces/{space['code']}/export").status_code==200
    assert admin.post(path,json={'action':'restore','reason':'恢复车位'}).status_code==200
    old=space['expires']
    admin.post(path,json={'action':'renew','days':30,'reason':'广告不可用补偿'})
    assert app.state.db.one('SELECT expires FROM spaces WHERE id=?',(space['id'],))['expires']==old+30*DAY
    assert admin.post(path,json={'action':'quota','quota_mb':60,'reason':'容量调整'}).status_code==200
    assert admin.post('/api/admin/config',json={'budget_mb':20,'warning_percent':90,'uploads_paused':True}).status_code==200
    assert owner.post(f"/api/spaces/{space['code']}/resources",json={'kind':'text','title':'test','body':'test'}).status_code==503
    assert admin.post('/api/admin/users/'+u['id'],json={'disabled':True,'reason':'违规账号'}).status_code==200
    assert owner.get('/api/my/spaces').status_code==401
    assert visitor.get('/api/spaces/'+str(space['code'])).status_code==403
    assert admin.get('/api/admin/records/audit').json()['total']>=6
    assert admin.post('/api/admin/spaces/11111',json={'action':'freeze','reason':'尝试冻结'}).status_code==403


def test_admin_deletes_report_market_and_official_edit(env):
    app, admin, owner, visitor, space, *_ = env
    rid=file_resource(owner,space['code'])
    assert admin.post('/api/admin/resources/'+rid,json={'action':'reject','reason':'待进一步检查'}).status_code==200
    challenge=captcha(visitor)
    res=visitor.post(f"/api/spaces/{space['code']}/reports",json={'reason':'这个文件涉嫌违规','resource_id':rid,**challenge})
    assert res.status_code==200
    report=admin.get('/api/admin/records/reports').json()['items'][0]
    assert admin.post('/api/admin/review/reports/'+report['id'],json={'state':'resolved','reason':'已删除违规资源'}).status_code==200
    assert admin.post('/api/admin/resources/'+rid,json={'action':'delete','reason':'违规删除'}).status_code==200
    assert owner.get('/api/resources/'+rid+'/download').status_code==404
    assert owner.post('/api/market',json={'kind':'wanted','code':None,'body':'想求购一个漂亮号码','password':''}).status_code==200
    post=admin.get('/api/admin/records/market').json()['items'][0]
    assert visitor.get('/api/spaces/88888').json()['market']==[]
    admin.post('/api/admin/review/market/'+post['id'],json={'state':'approved','reason':'信息审核通过'})
    assert len(visitor.get('/api/spaces/88888').json()['market'])==1
    assert admin.put('/api/spaces/11111',json={'title':'最新公告','description':'真实公告内容'}).status_code==200
    assert visitor.get('/api/spaces/11111').json()['description']=='真实公告内容'


def test_rate_limits_and_security_events(env):
    app, admin, owner, visitor, space, *_ = env
    for _ in range(30):assert visitor.get('/api/spaces/10000').status_code==200
    assert visitor.get('/api/spaces/10000').status_code==429
    assert app.state.db.one('SELECT COUNT(*) AS n FROM security_events')['n']>=1


def test_xss_links_safe_and_headers(env):
    app, admin, owner, visitor, space, *_ = env
    script='<script>window.hacked=true</script>'
    rid=text_resource(owner,space['code'],script);approve(admin,rid)
    assert visitor.get('/api/spaces/'+str(space['code'])).json()['resources'][0]['body']==script
    res=owner.post(f"/api/spaces/{space['code']}/resources",json={'kind':'link','title':'XSS','url':'javascript:alert(1)'})
    assert res.status_code==400
    home=visitor.get('/')
    assert "script-src 'self'" in home.headers['content-security-policy']
    source=visitor.get('/static/app.js').text
    assert '.innerHTML' not in source


def test_persistence_and_restart(tmp_path):
    data=tmp_path/'persist'
    app=create_app(data)
    with TestClient(app) as client:
        authenticate(client,'持久化管理员','setup')
        s=client.post('/api/spaces/claim/free',json={}).json()
        file_resource(client,s['code'],b'persistent-data')
    restarted=create_app(data)
    assert restarted.state.db.one('SELECT code FROM spaces WHERE id=?',(s['id'],))['code']==s['code']
    assert restarted.state.db.one('SELECT COUNT(*) AS n FROM resources')['n']==1
    assert len(list((data/'uploads'/'objects').iterdir()))==1


def test_image_preview_requires_same_permissions(env):
    app, admin, owner, visitor, space, *_ = env
    payload=b'\xff\xd8\xff\xe0' + b'sample-image-header'
    rid=file_resource(owner,space['code'],payload,'image.jpg','image/jpeg')
    url='/api/resources/'+rid+'/preview'
    assert visitor.get(url).status_code==403
    approve(admin,rid)
    assert visitor.get(url).headers['content-type']=='image/jpeg'
    owner.put('/api/spaces/'+str(space['code']),json={'title':'私密图片','password':'image-secret'})
    assert visitor.get(url).status_code==401
    assert admin.get(url).status_code==200
    other=file_resource(owner,space['code'])
    assert owner.get('/api/resources/'+other+'/preview').status_code==403


def test_permanent_transfer_requires_source_consent_and_empty_space(env):
    app, admin, owner, visitor, space, *_ = env
    target=authenticate(visitor,'接收测试员')
    code=next(n for n in range(23456,23480) if n!=space['code'])
    owner.post('/api/spaces/claim/permanent',json={'code':code,'password':PASSWORD})
    admin.post('/api/admin/spaces/'+str(code),json={'action':'activate','reason':'手动开通'})
    change={'action':'owner','username':'接收测试员','password':PASSWORD,'reason':'双方核验后转让'}
    assert admin.post('/api/admin/spaces/'+str(code),json=change).status_code==403
    assert owner.post('/api/market',json={'kind':'transfer','code':code,'body':'申请转让给接收测试员','password':PASSWORD}).status_code==200
    market=admin.get('/api/admin/records/market').json()['items'][0]
    admin.post('/api/admin/review/market/'+market['id'],json={'state':'approved','reason':'核验账号归属'})
    rid=text_resource(owner,code)
    assert admin.post('/api/admin/spaces/'+str(code),json=change).status_code==400
    owner.delete('/api/resources/'+rid)
    assert admin.post('/api/admin/spaces/'+str(code),json=change).status_code==200
    assert app.state.db.one('SELECT owner_id FROM spaces WHERE code=?',(code,))['owner_id']==target['id']
    assert owner.put('/api/spaces/'+str(code),json={'title':'越权编辑'}).status_code==403


def test_host_body_limits_and_local_stop_guard(env):
    app, admin, owner, visitor, space, *_ = env
    assert visitor.get('/api/status',headers={'Host':'evil.example'}).status_code==400
    assert visitor.post('/api/local-stop',json={}).status_code==403
    assert visitor.post('/api/auth/register',content=b'a'*(300*1024)).status_code==413
    assert owner.post(f"/api/spaces/{space['code']}/files",content=b'a'*(12*MB)).status_code==413


def test_budget_warning_before_rejection_threshold(env):
    app, admin, owner, visitor, space, *_ = env
    rid=file_resource(owner,space['code'])
    with app.state.db.transaction() as conn:
        # 验证存储台账接近阈值时报警，无需生成巨大的测试文件。
        conn.execute('UPDATE resources SET size=? WHERE id=?',(920*MB,rid))
    data=admin.get('/api/admin/dashboard').json()
    assert data['storage_warning'] is True
    assert data['storage_bytes']==920*MB
