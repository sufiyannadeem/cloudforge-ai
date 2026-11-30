import hashlib,os,sys,json
def m(root):
    h=hashlib.sha256();n=0
    for r,d,fs in os.walk(root):
        d.sort()
        for f in sorted(fs):
            p=os.path.join(r,f);rel=os.path.relpath(p,root)
            if os.path.islink(p): c='L:'+os.readlink(p)
            else:
                x=hashlib.sha256()
                with open(p,'rb') as fh:
                    for b in iter(lambda:fh.read(1<<20),b''):x.update(b)
                c='F:'+x.hexdigest()
            h.update((rel+'\0'+c+'\n').encode());n+=1
    return h.hexdigest(),n
a=m(sys.argv[1]);b=m(sys.argv[2]);print(json.dumps({'validation01':a,'validation03':b,'equal':a==b}))
