import pathlib
def edit(path, pairs):
    p=pathlib.Path(path); s=p.read_bytes().decode().replace("\r\n","\n")
    for a,b in pairs:
        assert s.count(a)==1,(path,a[:90],s.count(a)); s=s.replace(a,b)
    p.write_text(s,encoding="utf-8",newline="\n")
def between(path, start, end, new):
    p=pathlib.Path(path); s=p.read_bytes().decode().replace("\r\n","\n")
    assert s.count(start)==1 and s.index(end,s.index(start))>0,(path,start[:80])
    a=s.index(start); b=s.index(end,a); p.write_text(s[:a]+new+s[b:],encoding="utf-8",newline="\n")
