import time, sys, json
import httpx
base='http://localhost:8000/api'
email='tester2@example.com'
password='Passw0rd!'
print('Registering or logging in user...')
with httpx.Client() as c:
    r=c.post(base+'/auth/register', json={'email':email,'password':password,'full_name':'Tester'})
    if r.status_code==201:
        print('registered')
        token=r.json()['access_token']
    else:
        print('register failed, trying login', r.status_code, r.text)
        r2=c.post(base+'/auth/login', json={'email':email,'password':password})
        if r2.status_code!=200:
            print('login failed', r2.status_code, r2.text); sys.exit(1)
        token=r2.json()['access_token']
    headers={'Authorization':f'Bearer {token}'}
    # create project from direct MP4
    url='https://file-examples.com/wp-content/uploads/2018/04/file_example_MP4_480_1_5MG.mp4'
    print('Creating project from URL', url)
    r=c.post(base+'/projects/url', json={'source_url':url,'clip_count':1}, headers=headers)
    print('create status', r.status_code)
    print(r.text)
    if r.status_code!=202:
        print('Create failed', r.text); sys.exit(1)
    proj=r.json(); pid=proj['id']; print('project id', pid)
    # poll
    pj=None
    for i in range(180):
        time.sleep(2)
        r=c.get(base+f'/projects/{pid}', headers=headers)
        if r.status_code!=200:
            print('Could not fetch project', r.status_code, r.text); continue
        pj=r.json(); print(i, 'status', pj['status'], 'progress', pj.get('progress'))
        if pj['status'] in ('done','error'):
            break
    if pj is None:
        print('Failed to fetch project'); sys.exit(1)
    if pj['status']=='error':
        print('Processing failed:', pj.get('error_message'))
        sys.exit(2)
    clips=pj.get('clips') or []
    if not clips:
        print('No clips produced')
        sys.exit(3)
    clipid=clips[0]['id']
    print('First clip id', clipid, 'render_status', clips[0]['render_status'])
    # if render_status not done, wait until done
    for i in range(120):
        if clips[0]['render_status']=='done': break
        print('waiting for clip...', i)
        time.sleep(2)
        r=c.get(base+f'/projects/{pid}', headers=headers); pj=r.json(); clips=pj.get('clips')
    if clips[0]['render_status']!='done':
        print('Clip not ready, status=', clips[0]['render_status']); sys.exit(4)
    # download clip
    print('Downloading clip...')
    with c.stream('GET', base+f'/clips/{clipid}/download', headers=headers) as r2:
        r2.raise_for_status()
        with open('downloaded_clip.mp4','wb') as fh:
            for chunk in r2.iter_bytes():
                fh.write(chunk)
    print('Downloaded to downloaded_clip.mp4')
    # run ffprobe
import subprocess
try:
    out=subprocess.run(['ffprobe','-v','error','-show_entries','stream=index,codec_type,codec_name,width,height','-of','json','downloaded_clip.mp4'], capture_output=True, text=True, check=True)
    print('ffprobe output:', out.stdout)
except subprocess.CalledProcessError as e:
    print('ffprobe failed', e.stderr)
    sys.exit(5)
