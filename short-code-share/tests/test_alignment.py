import io
import json
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from app import create_app
from core.utils import hash_password
from database import DAY, MB
from test_v1 import env, authenticate, approve, file_resource, text_resource, expiry, PASSWORD


def test_p_home_link_and_legacy_link(env):
    app, admin, owner, visitor, space, *_=env
    code=space['code']
    assert visitor.get(f'/p/{code}').status_code==200
    assert visitor.get(f'/s/{code}').status_code==200
    data=visitor.get('/api/spaces/'+str(code)).json()
    assert data['share_path']==f'/p/{code}'
    assert data['page_theme']=='white'
    source=visitor.get('/static/app.js').text
    assert "'/p/'+code" in source


def test_profile_images_theme_persist_permission_and_export(env):
    app, admin, owner, visitor, space, *_=env
    picture=file_resource(owner,space['code'],b'\xff\xd8\xff\xe0sample','photo.jpg','image/jpeg')
    payload={'title':'五位个人主页','description':'这是我的介绍','avatar_resource_id':picture,
             'background_resource_id':picture,'page_theme':'wood','background_style':'tea'}
    assert owner.put('/api/spaces/'+str(space['code']),json=payload).status_code==200
    private=owner.get('/api/spaces/'+str(space['code'])).json()
    public=visitor.get('/api/spaces/'+str(space['code'])).json()
    assert private['avatar_url'].endswith('/preview') and public['avatar_url']==''
    assert public['background_url']==''
    approve(admin,picture)
    public=visitor.get('/api/spaces/'+str(space['code'])).json()
    assert public['page_theme']=='wood' and public['background_style']=='tea'
    assert public['avatar_url']==public['background_url']
    assert visitor.get(public['avatar_url']).status_code==200
    # 老客户端只提交名称时，保留已设置的头像、背景和主题。
    owner.put('/api/spaces/'+str(space['code']),json={'title':'改名后仍是原号码','description':'新介绍'})
    data=visitor.get('/api/spaces/'+str(space['code'])).json()
    assert data['code']==space['code'] and data['page_theme']=='wood'
    assert data['avatar_resource_id']==picture
    bundle=owner.get(f"/api/spaces/{space['code']}/export")
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        saved=json.loads(archive.read('车位资料.json'))
        assert saved['space']['avatar_resource_id']==picture
        assert saved['space']['background_style']=='tea'
    assert owner.delete('/api/resources/'+picture).status_code==200
    data=visitor.get('/api/spaces/'+str(space['code'])).json()
    assert data['avatar_url']=='' and data['background_url']==''
    assert data['avatar_resource_id'] is None


def test_private_profile_picture_checks_every_request(env):
    app, admin, owner, visitor, space, *_=env
    picture=file_resource(owner,space['code'],b'\xff\xd8\xff\xe0sample','photo.jpg','image/jpeg')
    approve(admin,picture)
    owner.put('/api/spaces/'+str(space['code']),json={'title':'密码保护主页','avatar_resource_id':picture,'password':'secret-photo'})
    url='/api/resources/'+picture+'/preview'
    assert visitor.get('/api/spaces/'+str(space['code'])).status_code==401
    assert visitor.get(url).status_code==401
    assert visitor.post(f"/api/spaces/{space['code']}/unlock",json={'password':'secret-photo'}).status_code==200
    assert visitor.get(url).status_code==200
    assert admin.get(url).status_code==200
    assert app.state.db.one("SELECT COUNT(*) AS n FROM audit WHERE action='下载原始资源审核'")['n']>=1


def test_avatar_cannot_bind_other_space_or_non_image_or_css(env):
    app, admin, owner, visitor, space, *_=env
    authenticate(visitor,'其他账号')
    other=visitor.post('/api/spaces/claim/free',json={}).json()
    image=file_resource(visitor,other['code'],b'\xff\xd8\xff\xe0sample','other.jpg','image/jpeg')
    path='/api/spaces/'+str(space['code'])
    assert owner.put(path,json={'title':'头像越权尝试','avatar_resource_id':image}).status_code==400
    text=file_resource(owner,space['code'])
    assert owner.put(path,json={'title':'错误图片类型','background_resource_id':text}).status_code==400
    assert owner.put(path,json={'title':'危险样式','background_style':"url(javascript:alert(1))"}).status_code==400
    assert owner.put(path,json={'title':'危险主题','page_theme':'<script>'}).status_code==400
    assert visitor.put(path,json={'title':'越权编辑'}).status_code==403


def test_order_persisted_no_duplicates_cross_space_and_export(env):
    app, admin, owner, visitor, space, *_=env
    first=text_resource(owner,space['code'],'第一份教程')
    second=text_resource(owner,space['code'],'第二份教程')
    third=file_resource(owner,space['code'])
    for rid in (first,second,third):approve(admin,rid)
    order=[first,third,second]
    path=f"/api/spaces/{space['code']}/resource-order"
    assert owner.put(path,json={'ids':order}).status_code==200
    data=visitor.get('/api/spaces/'+str(space['code'])).json()
    assert [r['id'] for r in data['resources']]==order
    assert visitor.put(path,json={'ids':order}).status_code==401
    assert owner.put(path,json={'ids':[first,first,second]}).status_code==400
    assert owner.put(path,json={'ids':[first,second,'outside-resource']}).status_code==409
    reopened=create_app(app.state.db.path.parent)
    with TestClient(reopened) as anonymous:
        assert [r['id'] for r in anonymous.get('/api/spaces/'+str(space['code'])).json()['resources']]==order
    archive=zipfile.ZipFile(io.BytesIO(owner.get(f"/api/spaces/{space['code']}/export").content))
    assert [r['id'] for r in json.loads(archive.read('车位资料.json'))['resources']]==order


def test_file_metadata_edit_keeps_original_bytes_and_rechecks_publication(env):
    app, admin, owner, visitor, space, *_=env
    rid=file_resource(owner,space['code'],b'original-file-bytes')
    approve(admin,rid)
    assert owner.put('/api/resources/'+rid,json={'kind':'file','title':'新文件名称','body':'文件说明'}).status_code==200
    assert visitor.get('/api/resources/'+rid+'/download').status_code==403
    approve(admin,rid)
    assert visitor.get('/api/resources/'+rid+'/download').content==b'original-file-bytes'
    assert visitor.get('/api/spaces/'+str(space['code'])).json()['resources'][0]['body']=='文件说明'


@pytest.mark.parametrize('code,category,kind,url,body',[
    (66666,'品牌','text','','品牌和联系方式说明'),
    (10000,'项目','link','https://github.com/vastsa/FileCodeBox','一个项目地址'),
])
def test_official_submission_approval_idempotence_and_withdraw(env,code,category,kind,url,body):
    app, admin, owner, visitor, space, *_=env
    payload={'kind':kind,'title':'候选资源','body':body,'url':url,'category':category}
    assert visitor.post(f'/api/official/{code}/submissions',json=payload).status_code==401
    response=owner.post(f'/api/official/{code}/submissions',json=payload)
    assert response.status_code==200,response.text
    sid=response.json()['id']
    assert visitor.get('/api/spaces/'+str(code)).json()['resources']==[]
    assert owner.get('/api/my/submissions').json()[0]['state']=='pending'
    endpoint='/api/admin/submissions/'+sid
    assert owner.post(endpoint,json={'state':'approved','reason':'尝试越权'}).status_code==403
    approved=admin.post(endpoint,json={'state':'approved','reason':'审核内容通过'}).json()
    duplicate=admin.post(endpoint,json={'state':'approved','reason':'重复确认通过'}).json()
    assert approved['resource_id']==duplicate['resource_id']
    data=visitor.get('/api/spaces/'+str(code)).json()
    assert len(data['resources'])==1 and data['resources'][0]['category']==category
    assert admin.get('/api/admin/records/official_submissions').json()['items'][0]['code']==code
    assert admin.post(endpoint,json={'state':'rejected','reason':'撤下信息复核'}).status_code==200
    assert visitor.get('/api/spaces/'+str(code)).json()['resources']==[]
    assert owner.get('/api/my/submissions').json()[0]['state']=='rejected'


def test_announcement_admin_only_and_tool_navigation_categories(env):
    app, admin, owner, visitor, space, *_=env
    body={'kind':'text','title':'新的官方公告','body':'由管理员发布的内容'}
    assert owner.post('/api/spaces/11111/resources',json=body).status_code==403
    assert admin.post('/api/spaces/11111/resources',json=body).status_code==200
    assert visitor.get('/api/spaces/11111').json()['resources'][0]['body']==body['body']
    assert owner.post('/api/official/11111/submissions',json=body).status_code==400
    nav=visitor.get('/api/spaces/10000').json()
    assert nav['navigation_categories']==['工具','教程','项目','网站','其他']
    row=admin.post('/api/spaces/10000/resources',json={'kind':'link','title':'网站导航','url':'https://example.com','category':'网站'})
    assert row.status_code==200
    assert visitor.get('/api/spaces/10000').json()['resources'][0]['category']=='网站'


@pytest.mark.parametrize('code',[9999,100000,11111,66666,88888,10000])
def test_market_rejects_out_of_range_and_official_codes(env,code):
    app, admin, owner, visitor, space, *_=env
    assert owner.post('/api/market',json={'kind':'wanted','code':code,'body':'求购指定号码的信息','password':''}).status_code in (400,422)


def test_blank_titles_malformed_urls_and_submission_limits(env):
    app, admin, owner, visitor, space, *_=env
    assert owner.put('/api/spaces/'+str(space['code']),json={'title':'   '}).status_code==422
    assert owner.post(f"/api/spaces/{space['code']}/resources",json={'kind':'text','title':'  ','body':'教程内容'}).status_code==422
    assert owner.post(f"/api/spaces/{space['code']}/resources",json={'kind':'link','title':'错误网址','url':'http://['}).status_code==400
    payload={'kind':'text','title':'合作内容','body':'说明和联系方式','category':'合作'}
    for _ in range(5):
        assert owner.post('/api/official/66666/submissions',json=payload).status_code==200
    assert owner.post('/api/official/66666/submissions',json=payload).status_code==429


def test_v1_migration_keeps_code_owner_file_expiry_and_is_repeatable(tmp_path):
    data=tmp_path/'migration'
    data.mkdir()
    (data/'environment.json').write_text(json.dumps({'mode':'local-test'}),encoding='utf-8')
    db_path=data/'xiaochaling.sqlite3'
    before=int(time.time())+17*DAY
    with sqlite3.connect(db_path) as old:
        old.executescript((Path(__file__).parent/'fixtures'/'v1.sql').read_text('utf-8'))
        old.execute('INSERT INTO users(id,username,password_hash,created) VALUES (?,?,?,?)',('legacy-owner','旧版账号',hash_password(PASSWORD),100))
        old.execute("INSERT INTO spaces(id,code,owner_id,kind,title,expires,created) VALUES ('legacy-space',52020,'legacy-owner','monthly','旧主页',?,101)",(before,))
        old.execute("INSERT INTO resources(id,space_id,kind,title,filename,size,blob,status,created) VALUES ('legacy-file','legacy-space','file','原文件','old.txt',8,'objects/legacy-blob','approved',102)")
    path=data/'uploads'/'objects'/'legacy-blob'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'original')
    app=create_app(data)
    for _ in range(2):
        again=create_app(data)
        saved=again.state.db.one("SELECT * FROM spaces WHERE code=52020")
        assert saved['id']=='legacy-space' and saved['owner_id']=='legacy-owner' and saved['expires']==before
        assert saved['quota']==50*MB and saved['page_theme']=='white'
    with TestClient(app) as client:
        assert client.get('/api/resources/legacy-file/download').content==b'original'
        authenticate(client,'旧版账号','login')
        assert client.get('/api/my/spaces').json()[0]['code']==52020
    with sqlite3.connect(db_path) as current:
        assert current.execute('PRAGMA user_version').fetchone()[0]==3
        assert current.execute('SELECT COUNT(*) FROM users').fetchone()[0]==1


def test_future_database_version_is_not_downgraded(tmp_path):
    data=tmp_path/'future'
    app=create_app(data)
    with sqlite3.connect(app.state.db.path) as conn:
        conn.execute('PRAGMA user_version=99')
    with pytest.raises(ValueError,match='较新版本'):
        create_app(data)
    with sqlite3.connect(app.state.db.path) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==99


def test_core_home_is_still_minimal(env):
    app, admin, owner, visitor, space, *_=env
    html=visitor.get('/').text
    home=html.split('<main id="home"')[1].split('</main>')[0]
    assert home.count('class="digit"')==5
    assert '小茶灵' in home and '上传资源' in home and '搜索暗号 / 提取资源' in home
    assert '<nav' not in home and '<table' not in home and '注册账号' not in home


def test_multiple_local_instances_do_not_overwrite_login_cookies(tmp_path):
    first_app=create_app(tmp_path/'first')
    second_app=create_app(tmp_path/'second')
    with TestClient(first_app) as first, TestClient(second_app) as second:
        authenticate(first,'第一个管理员','setup')
        authenticate(second,'第二个管理员','setup')
        first.cookies.update(second.cookies)
        second.cookies.update(first.cookies)
        assert first.get('/api/auth/me').json()['user']['username']=='第一个管理员'
        assert second.get('/api/auth/me').json()['user']['username']=='第二个管理员'
        assert first_app.state.session_cookie_name!=second_app.state.session_cookie_name


def test_legacy_login_cookie_migrates_without_account_reset(env):
    app, admin, owner, visitor, space, *_=env
    token=owner.cookies.get(app.state.session_cookie_name)
    owner.cookies.clear()
    owner.cookies.set('xct_session',token)
    response=owner.get('/api/auth/me')
    assert response.json()['user']['username']=='车位测试员'
    assert owner.cookies.get(app.state.session_cookie_name)==token
    assert owner.post('/api/auth/logout',json={}).status_code==200
    assert owner.get('/api/auth/me').json()['user'] is None


def test_admin_edit_does_not_publish_unreviewed_file(env):
    app, admin, owner, visitor, space, *_=env
    rid=file_resource(owner,space['code'])
    assert admin.put('/api/resources/'+rid,json={'kind':'file','title':'管理员更正名称','body':'仍需审核'}).status_code==200
    assert visitor.get('/api/resources/'+rid+'/download').status_code==403
    assert app.state.db.one('SELECT status FROM resources WHERE id=?',(rid,))['status']=='pending'
    approve(admin,rid)
    assert visitor.get('/api/resources/'+rid+'/download').status_code==200


def test_missing_environment_marker_cannot_reuse_existing_database(tmp_path):
    data=tmp_path/'mode-marker'
    app=create_app(data,'local-test')
    (data/'environment.json').unlink()
    with pytest.raises(ValueError,match='环境标记'):
        create_app(data,'production')
    assert not (data/'environment.json').exists()


def test_database_mode_blocks_relabelled_environment_marker(tmp_path):
    data=tmp_path/'relabel'
    app=create_app(data,'local-test')
    marker=data/'environment.json'
    saved=json.loads(marker.read_text('utf-8'))
    saved['mode']='production'
    marker.write_text(json.dumps(saved),encoding='utf-8')
    with pytest.raises(Exception,match='环境'):
        create_app(data,'production')
    assert app.state.db.one("SELECT value FROM config WHERE key='environment_mode'")['value']=='"local-test"'


def test_transfer_keeps_original_upload_history_private_and_withdraws_old_market(env):
    app, admin, owner, receiver, space, *_=env
    target=authenticate(receiver,'新主人')
    code=next(n for n in range(23456,23480) if n!=space['code'])
    assert owner.post('/api/spaces/claim/permanent',json={'code':code,'password':PASSWORD}).status_code==200
    assert admin.post('/api/admin/spaces/'+str(code),json={'action':'activate','reason':'核验开通'}).status_code==200
    old_resource=text_resource(owner,code,'旧主人的私人教程记录')
    assert owner.delete('/api/resources/'+old_resource).status_code==200
    assert owner.post('/api/market',json={'kind':'transfer','code':code,'body':'申请转让给新主人','password':PASSWORD}).status_code==200
    post=owner.get('/api/my/market').json()[0]
    endpoint='/api/admin/review/market/'+post['id']
    assert admin.post(endpoint,json={'state':'approved','reason':'核验同意转让'}).status_code==200
    assert admin.post('/api/admin/spaces/'+str(code),json={'action':'owner','username':'新主人','password':PASSWORD,'reason':'双方核验完成'}).status_code==200
    assert app.state.db.one('SELECT owner_id FROM spaces WHERE code=?',(code,))['owner_id']==target['id']
    assert old_resource in [r['id'] for r in owner.get('/api/my/uploads').json()]
    assert old_resource not in [r['id'] for r in receiver.get('/api/my/uploads').json()]
    new_resource=text_resource(receiver,code,'新主人的教程')
    assert new_resource in [r['id'] for r in receiver.get('/api/my/uploads').json()]
    assert new_resource not in [r['id'] for r in owner.get('/api/my/uploads').json()]
    assert receiver.get('/api/my/market').json()==[]
    own_post=owner.get('/api/my/market').json()[0]
    assert own_post['state']=='rejected' and '权属变更' in own_post['review_note']
    assert receiver.get('/api/spaces/88888').json()['market']==[]
    assert admin.post(endpoint,json={'state':'approved','reason':'尝试重新发布旧信息'}).status_code==409


def test_legacy_deleted_history_before_transfer_is_not_assigned_to_new_owner(tmp_path):
    data=tmp_path/'legacy-transfer'
    data.mkdir()
    (data/'environment.json').write_text(json.dumps({'mode':'local-test'}),encoding='utf-8')
    with sqlite3.connect(data/'xiaochaling.sqlite3') as old:
        old.executescript((Path(__file__).parent/'fixtures'/'v1.sql').read_text('utf-8'))
        old.execute('INSERT INTO users(id,username,password_hash,admin,created) VALUES (?,?,?,?,?)',('admin','旧管理员',hash_password(PASSWORD),1,1))
        old.execute('INSERT INTO users(id,username,password_hash,created) VALUES (?,?,?,?)',('new-owner','新主人',hash_password(PASSWORD),2))
        old.execute("INSERT INTO spaces(id,code,owner_id,kind,title,created) VALUES ('transferred',52020,'new-owner','permanent','转让后的号码',3)")
        old.execute("INSERT INTO resources(id,space_id,kind,title,body,status,created) VALUES ('old-deleted','transferred','text','旧记录','不能交给新主人','deleted',10)")
        old.execute("INSERT INTO audit(actor,action,target,detail,ip,created) VALUES ('admin','车位管理:owner','52020','历史转让','127.0.0.1',20)")
    app=create_app(data)
    assert app.state.db.one("SELECT created_owner_id FROM resources WHERE id='old-deleted'")['created_owner_id'] is None
    with TestClient(app) as receiver,TestClient(app) as admin:
        authenticate(receiver,'新主人','login')
        authenticate(admin,'旧管理员','login')
        assert receiver.get('/api/my/uploads').json()==[]
        records=admin.get('/api/admin/records/resources').json()['items']
        assert records[0]['id']=='old-deleted' and records[0]['body']=='不能交给新主人'
        assert records[0]['original_owner'] is None
