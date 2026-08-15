import time, sys, json, os
import httpx
base='http://localhost:8000/api'
email='tester2@example.com'
password='Passw0rd!'
filepath=os.path.abspath('uploads/_demo_source.mp4')
print('File to upload:', filepath)
if not os.path.exists(filepath):
    print('File not found, aborting'); sys.exit(1)
with httpx.Client(timeout=60.0) as c:
    # login
    r=c.post(base+'/auth/login', json={'email':email,'password':password})
    if r.status_code!=200:
        print('Login failed', r.status_code, r.text); sys.exit(1)
    token=r.json()['access_token']; headers={'Authorization':f'Bearer {token}'}
    print('Uploading file...')
    with open(filepath,'rb') as fh:
        files={'file':('demo.mp4', fh, 'video/mp4')}
        data={'clip_count':1}
        r=c.post(base+'/projects/upload', files=files, data=data, headers=headers)
    print('upload status', r.status_code)
    print(r.text)
    if r.status_code!=202:
        print('Upload failed', r.text); sys.exit(1)
    proj=r.json(); pid=proj['id']; print('project id', pid)
    # poll project
    for i in range(60):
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
        print('No clips produced'); sys.exit(3)
    clipid=clips[0]['id']
    print('Clip', clipid, 'status', clips[0]['render_status'])
    for i in range(60):
        if clips[0]['render_status']=='done': break
        time.sleep(2)
        r=c.get(base+f'/projects/{pid}', headers=headers); pj=r.json(); clips=pj.get('clips')
    if clips[0]['render_status']!='done':
        print('Clip not ready, status=', clips[0]['render_status']); sys.exit(4)
    print('Downloading clip...')
    with c.stream('GET', base+f'/clips/{clipid}/download', headers=headers) as r2:
        r2.raise_for_status()
        with open('downloaded_clip.mp4','wb') as fh:
            for chunk in r2.iter_bytes():
                fh.write(chunk)
    print('Downloaded to downloaded_clip.mp4')
    import subprocess
    out=subprocess.run(['ffprobe','-v','error','-show_entries','stream=index,codec_type,codec_name,width,height','-of','json','downloaded_clip.mp4'], capture_output=True, text=True)
    print('ffprobe:', out.stdout)
