"""Reclaim disposable quotes with SQLite. Never unlink a database or its journals."""
import os,sqlite3,shutil,time,tempfile,gzip,hashlib
from pathlib import Path
MIB=1024**2
CACHE=Path(tempfile.gettempdir())/'helix619-ngs'

def free(root):
    return shutil.disk_usage(root).free//MIB

def prepare(root,account):
    print('HELIX storage free_MiB',free(root),flush=True)
    # Only recognized, public Next Gen downloads are relocatable.
    CACHE.mkdir(exist_ok=True,mode=0o700)
    for kind in ('passing','rushing','receiving'):
        src=root/'nextgen'/(kind+'.csv.gz')
        if not src.is_file() or src.is_symlink():continue
        try:
            with gzip.open(src,'rb') as f:
                if b'player_display_name' not in f.readline(8192):continue
            dest=CACHE/src.name
            shutil.copy2(src,dest)
            if hashlib.sha256(src.read_bytes()).digest()==hashlib.sha256(dest.read_bytes()).digest():
                src.unlink()
        except OSError as exc:print('NGS cache relocation',exc.errno,flush=True)
    for p in (account,root/'helix-models.sqlite3',root/'intelligence.sqlite3'):
        if not p.is_file():continue
        db=None
        try:
            db=sqlite3.connect(p.as_uri()+'?mode=rw',uri=True,isolation_level=None,timeout=3)
            print('HELIX storage',p.name,'MiB',p.stat().st_size//MIB,'checkpoint',
                  db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone(),flush=True)
            if p.name!='helix-models.sqlite3' or free(root)<1:continue
            cols=[r[1] for r in db.execute('PRAGMA table_info(latest)')]
            if cols!=['ticker','side','seen','data']:continue
            # Bounded transactions reuse pages inside the same model database.
            db.execute('PRAGMA wal_autocheckpoint=32')
            db.execute('PRAGMA journal_size_limit=262144')
            end=time.monotonic()+12
            while time.monotonic()<end and free(root)>=1:
                n=db.execute('DELETE FROM latest WHERE rowid IN (SELECT rowid FROM latest LIMIT 64)').rowcount
                if not n:break
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            print('HELIX model reusable_MiB',db.execute('PRAGMA freelist_count').fetchone()[0]*
                  db.execute('PRAGMA page_size').fetchone()[0]//MIB,flush=True)
        except sqlite3.Error as exc:print('HELIX storage',p.name,getattr(exc,'sqlite_errorname','error'),flush=True)
        finally:
            if db is not None:db.close()
    print('HELIX storage after free_MiB',free(root),flush=True)
