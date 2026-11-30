"""Independent mTLS monotonic CAS witness. Deploy under separate administration.

No reset/delete/rewind endpoint exists. Bootstrap is an explicit offline operator
step on a NEW database. Controller credentials must never administer this store,
its keys, backups or host. Restoring/rewinding the witness itself is prohibited
without independent recovery review; local SQLite cannot defeat its own admin.
"""
import hashlib
from contextlib import closing
import os
import stat
import http.server
import json
from pathlib import Path
import re
import sqlite3
from approval_service import Server,canonical


def confined_database(database, root):
    path = Path(database)
    boundary = Path(root)

    if (not path.is_absolute()
            or not boundary.is_absolute()
            or boundary == Path("/")
            or ".." in path.parts
            or ".." in boundary.parts
            or path.parent != boundary):
        raise ValueError("Database outside authorized storage root")

    if boundary.resolve(strict=True) != boundary:
        raise ValueError("Symlinked storage root denied")

    info = boundary.stat()
    if (not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022):
        raise ValueError("Unsafe storage root")

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", path.name):
        raise ValueError("Invalid database filename")

    return path


def protected_database(database, *, create=False):
    path = Path(database)

    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Absolute database path required')

    parent = path.parent
    if parent.resolve(strict=True) != parent:
        raise ValueError('Symlinked database directory denied')

    info = parent.stat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError('Database directory required')
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError('Unsafe database directory ownership or permissions')

    for suffix in ('-wal', '-shm', '-journal'):
        sidecar = Path(str(path) + suffix)
        try:
            info = sidecar.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1):
            raise ValueError('Unsafe database sidecar')

    if create:
        directory = os.open(
            parent,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        try:
            opened = os.fstat(directory)
            if (opened.st_uid != os.getuid()
                    or opened.st_mode & 0o022):
                raise ValueError('Unsafe database directory')
            # The file name is attacker-influenced config: accept only a plain, bounded basename.
            name = path.name
            if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', name)
                    or name in ('.', '..') or os.path.basename(name) != name):
                raise ValueError('Invalid database filename')
            fd = os.open(
                name,
                os.O_WRONLY | os.O_CREAT |
                os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory
            )
            os.close(fd)
        finally:
            os.close(directory)

    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise ValueError('Independent witness bootstrap required') from exc

    if (not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1):
        raise ValueError('Unsafe witness database')

    return path


class Store:
    def __init__(self,database,peer_names):
        self.database=str(protected_database(database));self.peer_names=set(peer_names)
        if not self.peer_names:
            raise ValueError('Independent witness bootstrap/enrollment required')
        self.read()

    @staticmethod
    def bootstrap(database):
        # Atomic exclusive creation with private permissions.
        path=protected_database(database,create=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE checkpoint (singleton INTEGER PRIMARY KEY CHECK(singleton=1), sequence INTEGER NOT NULL, digest TEXT NOT NULL)')
            db.execute('CREATE TABLE audit (sequence INTEGER PRIMARY KEY, previous TEXT NOT NULL, digest TEXT NOT NULL)')
            db.execute('INSERT INTO checkpoint VALUES (1,0,?)',('0'*64,))

    def read(self):
        with closing(sqlite3.connect(protected_database(self.database))) as db, db:
            row=db.execute('SELECT sequence,digest FROM checkpoint WHERE singleton=1').fetchone()
        if not row or type(row[0]) is not int or row[0]<0 or not re.fullmatch('[0-9a-f]{64}',row[1]):
            raise ValueError('Witness integrity failure')
        return row

    def compare_and_swap(self,previous,new):
        if (not isinstance(previous,(tuple,list)) or not isinstance(new,(tuple,list)) or len(previous)!=2 or len(new)!=2
                or type(previous[0]) is not int or previous[0]<0 or type(new[0]) is not int or new[0]!=previous[0]+1
                or any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in [previous[1],new[1]])):
            raise ValueError('Monotonic exact CAS required')
        with closing(sqlite3.connect(protected_database(self.database),timeout=5)) as db, db:
            db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
            changed=db.execute('UPDATE checkpoint SET sequence=?,digest=? WHERE singleton=1 AND sequence=? AND digest=?',(*new,*previous)).rowcount
            if changed!=1:raise ValueError('Witness conflict')
            db.execute('INSERT INTO audit VALUES (?,?,?)',(new[0],previous[1],new[1]))
        return tuple(new)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def respond(self,status,value):
        body=canonical(value);self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.send_header('Connection','close');self.end_headers();self.wfile.write(body)
    def authenticated(self):
        if self.path!='/v1/checkpoint':raise ValueError('Path')
        names={v for k,v in self.connection.getpeercert().get('subjectAltName',[]) if k=='DNS'}
        if len(names.intersection(self.server.boundary.peer_names))!=1:raise ValueError('Witness client identity')
    def do_GET(self):
        try:
            self.authenticated();sequence,digest=self.server.boundary.read();self.respond(200,{'sequence':sequence,'digest':digest})
        except (ValueError,OSError,sqlite3.Error):self.respond(403,{'error':'denied'})
    def do_POST(self):
        try:
            self.authenticated();lengths=self.headers.get_all('Content-Length',[])
            if self.headers.get_all('Transfer-Encoding') or len(lengths)!=1 or not lengths[0].isdigit() or not 0<int(lengths[0])<=512:raise ValueError('Bounded CAS request')
            request=json.loads(self.rfile.read(int(lengths[0])))
            if set(request)!={'previous','next'}:raise ValueError('Exact CAS request')
            sequence,digest=self.server.boundary.compare_and_swap(request['previous'],request['next']);self.respond(200,{'sequence':sequence,'digest':digest})
        except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):self.respond(409,{'error':'denied'})


if __name__=='__main__':
    import os
    os.umask(0o077)
    import argparse,ssl
    from workload_tls import Credentials
    from connect_proxy import load_config
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--bootstrap-new-store',action='store_true');p.add_argument("--config-root",required=True);p.add_argument("--storage-root",required=True);a=p.parse_args()
    config=load_config(a.config, root=a.config_root)
    database = confined_database(config['database'], a.storage_root)
    if a.bootstrap_new_store:Store.bootstrap(database)
    store=Store(database,config['controller_peer_names']);credentials=Credentials(config['credentials'])
    server=Server(('0.0.0.0',8443),store,credentials.context(server=True));server.RequestHandlerClass=Handler
    def select(sock,name,initial):
        try:sock.context=credentials.context(server=True)
        except (OSError,ssl.SSLError):return ssl.ALERT_DESCRIPTION_INTERNAL_ERROR
    server.context.sni_callback=select;server.serve_forever()
