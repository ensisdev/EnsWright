"""Owned loopback TCP fault proxy. Packet boundaries are intentionally opaque."""
import socket
import threading
import time
from .errors import LabError


class FaultProxy:
    def __init__(self,port,*,delay_ms=0,bytes_per_second=None,disconnect_after_bytes=None,max_connections=128):
        if type(port)is not int or not 0<port<65536:raise ValueError('Invalid local upstream port')
        if not 0<=delay_ms<=60000 or bytes_per_second is not None and not 1<=bytes_per_second<=10**9:raise ValueError('Invalid proxy limits')
        if disconnect_after_bytes is not None and not 0<=disconnect_after_bytes<=10**9:raise ValueError('Invalid disconnect threshold')
        if not 1<=max_connections<=128:raise ValueError('Invalid connection budget')
        self.upstream=port;self.delay=delay_ms/1000;self.rate=bytes_per_second;self.cutoff=disconnect_after_bytes
        self.stop_event=threading.Event();self.connections=set();self.workers=[];self.lock=threading.Lock();self.max_connections=max_connections
        self.stats={'accepted':0,'upstream_bytes':0,'downstream_bytes':0,'fault_disconnects':0,'rejected':0}
        self.listener=socket.socket();self.listener.bind(('127.0.0.1',0));self.listener.listen(16);self.listener.settimeout(.2)
        self.port=self.listener.getsockname()[1];self.thread=threading.Thread(target=self._accept,daemon=True);self.thread.start()
    def _accept(self):
        while not self.stop_event.is_set():
            try:client,_=self.listener.accept()
            except socket.timeout:continue
            except OSError:break
            with self.lock:
                if self.stats['accepted']>=self.max_connections:self.stats['rejected']+=1;client.close();continue
                self.stats['accepted']+=1
            try:upstream=socket.create_connection(('127.0.0.1',self.upstream),timeout=5)
            except OSError:client.close();continue
            with self.lock:self.connections.update((client,upstream))
            pair={'remaining':2,'lock':threading.Lock()}
            for source,target,key in ((client,upstream,'upstream_bytes'),(upstream,client,'downstream_bytes')):
                worker=threading.Thread(target=self._copy,args=(source,target,key,pair),daemon=True);self.workers.append(worker);worker.start()
    def _copy(self,source,target,key,pair):
        normal_eof=False
        moved=0
        try:
            source.settimeout(.2)
            while not self.stop_event.is_set():
                try:data=source.recv(16384)
                except socket.timeout:continue
                if not data:
                    normal_eof=True
                    break
                if self.cutoff is not None:
                    data=data[:max(0,self.cutoff-moved)]
                    if not data:
                        with self.lock:self.stats['fault_disconnects']+=1
                        break
                if self.stop_event.wait(self.delay+(len(data)/self.rate if self.rate else 0)):break
                target.sendall(data);moved+=len(data)
                with self.lock:self.stats[key]+=len(data)
                if self.cutoff is not None and moved>=self.cutoff:
                    with self.lock:self.stats['fault_disconnects']+=1
                    break
        except OSError:pass
        finally:
            if normal_eof:
                try:target.shutdown(socket.SHUT_WR)
                except OSError:pass
            with pair['lock']:
                pair['remaining']-=1
                final=pair['remaining']==0
            if not normal_eof or final:
                for sock in (source,target):
                    try:sock.shutdown(socket.SHUT_RDWR)
                    except OSError:pass
                    sock.close()
                    with self.lock:self.connections.discard(sock)
    def close(self):
        self.stop_event.set();self.listener.close()
        with self.lock:
            for sock in list(self.connections):
                try:sock.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                sock.close()
        self.thread.join(timeout=2)
        for worker in self.workers:worker.join(timeout=2)
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
