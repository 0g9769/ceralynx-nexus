from __future__ import annotations
import shutil
import subprocess
import tempfile
import unittest
import threading
import http.client
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from nexus_local_collector import read_local_head, SourceUnavailable
from nexus_gateway import Handler, ServiceContext, WorkspaceStore

@unittest.skipUnless(shutil.which('git'), 'Free local Git binary is required for the optional collector')
class GitSourceCollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.repo=Path(self.tmp.name)
        self._git('init','-q')
        self._git('config','user.email','collector-test@example.invalid')
        self._git('config','user.name','Collector Test')
        (self.repo/'README.md').write_text('local committed source\n')
        self._git('add','README.md')
        self._git('-c','commit.gpgsign=false','commit','-q','-m','local source commit')
    def tearDown(self):
        self.tmp.cleanup()
    def _git(self,*args):
        return subprocess.check_output(['git','-C',str(self.repo),*args],stderr=subprocess.DEVNULL).decode().strip()
    def test_exact_local_head_without_claimed_remote_acceptance(self):
        output=read_local_head(self.repo,'KERNEL+ test')
        self.assertEqual(output['head'],self._git('rev-parse','HEAD'))
        self.assertEqual(output['method'],'local-git-readonly')
        self.assertFalse(output['executionVerified'])
        self.assertFalse(output['sourceSignatureVerified'])
        self.assertFalse(output['currentRemoteMainVerified'])
        self.assertFalse(output['dispatchAuthorized'])
        self.assertNotIn(str(self.repo),str(output))
    def test_no_local_mutation(self):
        before=self._git('status','--porcelain=v1')
        read_local_head(self.repo)
        self.assertEqual(before,self._git('status','--porcelain=v1'))
    def test_unknown_path_fails_closed(self):
        with self.assertRaises(SourceUnavailable):read_local_head(self.repo/'absent')
    def test_non_git_directory_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SourceUnavailable):read_local_head(Path(tmp))
    def test_untrusted_alias_rejected(self):
        for alias in ['../../private','Bearer secret','a\nInjected header', 'a'*101]:
            with self.subTest(alias=alias):
                with self.assertRaises(ValueError):read_local_head(self.repo,alias)
    def test_timeout_contract(self):
        with self.assertRaises(ValueError):read_local_head(self.repo,timeout=45)
    def test_authenticated_local_source_http(self):
        ctx=ServiceContext(Path(__file__).resolve().parents[1],'P'*48,WorkspaceStore(self.repo/'nexus_test.sqlite3'),self.repo,'KERNEL+ test')
        class Bound(Handler):pass
        Bound.ctx=ctx
        srv=ThreadingHTTPServer(('127.0.0.1',0),Bound)
        thread=threading.Thread(target=srv.serve_forever,daemon=True)
        thread.start()
        try:
            conn=http.client.HTTPConnection('127.0.0.1',srv.server_port,timeout=30)
            conn.request('GET','/api/v1/source-head',headers={'Authorization':'Bearer '+'P'*48})
            response=conn.getresponse()
            claim=json.loads(response.read().decode())
            conn.close()
            self.assertEqual(response.status,200)
            self.assertEqual(claim['head'],self._git('rev-parse','HEAD'))
            self.assertFalse(claim['dispatchAuthorized'])
            self.assertNotIn(str(self.repo),json.dumps(claim))
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=5)
    def test_source_api_unauthorized(self):
        ctx=ServiceContext(Path(__file__).resolve().parents[1],'P'*48,WorkspaceStore(self.repo/'nexus_test.sqlite3'),self.repo,'KERNEL+ test')
        class Bound(Handler):pass
        Bound.ctx=ctx
        srv=ThreadingHTTPServer(('127.0.0.1',0),Bound)
        thread=threading.Thread(target=srv.serve_forever,daemon=True)
        thread.start()
        try:
            conn=http.client.HTTPConnection('127.0.0.1',srv.server_port,timeout=30)
            conn.request('GET','/api/v1/source-head',headers={'Authorization':'Bearer wrong'})
            response=conn.getresponse();response.read();conn.close()
            self.assertEqual(response.status,401)
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=5)
    def test_detached_head_still_never_dispatches(self):
        self._git('checkout','--detach','-q','HEAD')
        out=read_local_head(self.repo)
        self.assertEqual(out['branch'],'detached')
        self.assertFalse(out['dispatchAuthorized'])
if __name__=='__main__':unittest.main()
