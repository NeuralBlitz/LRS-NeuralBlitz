import asyncio
from contextlib import closing
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import verify_audit

def contender(path,sid,token,ready,start,results):
    try:
        store=SQLiteSessionStore(path)
        ready.put(True)
        if not start.wait(10):
            raise RuntimeError("start deadline")
        async def mutate():
            return await store.execute(sid,token,"/local.set --name=x --value=1",0,dict,owner="alpha")
        try:
            result=asyncio.run(mutate())
            results.put(("committed",result["version"]))
        except SessionFault as exc:
            results.put((exc.code,exc.status))
    except BaseException as exc:
        results.put(("worker_error",type(exc).__name__))

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class CrossProcessCASTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_spawned_workers_cannot_both_commit_version_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            lease=await store.create(owner="alpha")
            ctx=mp.get_context("spawn")
            ready,results=ctx.Queue(),ctx.Queue()
            start=ctx.Event()
            children=[ctx.Process(target=contender,args=(path,lease["session_id"],
                       lease["session_token"],ready,start,results)) for _ in range(2)]
            try:
                for child in children:
                    child.start()
                for _ in children:
                    self.assertTrue(await asyncio.to_thread(ready.get,True,10))
                start.set()
                values=[await asyncio.to_thread(results.get,True,10) for _ in children]
                self.assertCountEqual(values,[("committed",1),("session_version_conflict",409)])
                state=await store.inspect(lease["session_id"],lease["session_token"],owner="alpha")
                self.assertEqual((state["version"],state["registers"]),(1,{"x":1}))
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(verify_audit(db)["events"],2)
            finally:
                start.set()
                for child in children:
                    if child.pid is not None:
                        child.join(2)
                        if child.is_alive():
                            child.terminate()
                            child.join(2)
                        if child.is_alive():
                            child.kill()
                            child.join()
                        child.close()
                for queue in (ready,results):
                    queue.close()
                    queue.join_thread()
