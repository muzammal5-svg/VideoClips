import time, sys, json
import httpx
base='http://localhost:8000/api'
email='tester+1@example.com'
password='Passw0rd!'
print('Registering user...')
with httpx.Client() as c:
    r=c.post(base+'/auth/register', json={'email':email,'password':password,'full_name':'Tester'})
    print('register status', r.status_code)
    print(r.text)
    if r.status_code not in (200,201):
        print('Register failed', r.text)
        sys.exit(1)
    token=r.json()['access_token']
    headers={'Authorization':f'Bearer {token}'}
    # create project from direct MP4
    url='https://sample-videos.com/video123/mp4/720/big_buck_bunny_720p_1mb.mp4'
    print('Creating project from URL', url)
    r=c.post(base+'/projects/url', json={'source_url':url,'clip_count':1}, headers=headers)
    print('create status', r.status_code)
    print(r.text)
    if r.status_code!=202:
        print('Create failed', r.text); sys.exit(1)
    proj=r.json(); pid=proj['id']; print('project id', pid)
    # poll
    for i in range(120):
        time.sleep(2)
        r=c.get(base+f'/projects/{pid}', headers=headers)
        if r.status_code!=200:
            print('Could not fetch project', r.status_code, r.text); continue
        pj=r.json(); print(i, 'status', pj['status'], 'progress', pj.get('progress'))
        if pj['status'] in ('done','error'):
            break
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
    for i in range(60):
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
