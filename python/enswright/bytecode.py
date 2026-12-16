"""Bounded JVM class reader: method calls, strings and line tables, without execution."""
import struct
import zipfile
from .discovery import inspect_jar


class Reader:
    def __init__(self,data):self.data=memoryview(data);self.pos=0
    def take(self,n):
        if n<0 or self.pos+n>len(self.data):raise ValueError('Truncated class data')
        value=self.data[self.pos:self.pos+n];self.pos+=n;return bytes(value)
    def u1(self):return self.take(1)[0]
    def u2(self):return int.from_bytes(self.take(2),'big')
    def u4(self):return int.from_bytes(self.take(4),'big')


def instructions(code):
    sizes={**{o:2 for o in (16,18,21,22,23,24,25,54,55,56,57,58,169,188)},
           **{o:3 for o in (17,19,20,132,*range(153,169),178,179,180,181,182,183,184,187,189,192,193,198,199)},
           185:5,186:5,197:4,200:5,201:5}
    offset=0
    while offset<len(code):
        op=code[offset];size=sizes.get(op,1)
        if op in (170,171):
            base=(offset+4)&~3
            if base+8>len(code):raise ValueError('Truncated switch')
            if op==170:
                if base+12>len(code):raise ValueError('Truncated tableswitch')
                low,high=struct.unpack_from('>ii',code,base+4);count=high-low+1
                if not 0<=count<=65536:raise ValueError('Invalid switch range')
                size=base-offset+12+4*count
            else:
                count=struct.unpack_from('>i',code,base+4)[0]
                if not 0<=count<=65536:raise ValueError('Invalid lookup switch')
                size=base-offset+8+8*count
        elif op==196:
            if offset+1>=len(code):raise ValueError('Truncated wide')
            size=6 if code[offset+1]==132 else 4
        if offset+size>len(code):raise ValueError('Truncated instruction')
        yield offset,op,code[offset+1:offset+size]
        offset+=size


def read_class(data):
    r=Reader(data)
    if r.u4()!=0xcafebabe:raise ValueError('Invalid class magic')
    minor,major=r.u2(),r.u2();cp=[None]*r.u2();i=1
    while i<len(cp):
        tag=r.u1()
        if tag==1:cp[i]=(tag,r.take(r.u2()).decode('utf-8',errors='replace'))
        elif tag in (3,4):cp[i]=(tag,r.take(4))
        elif tag in (5,6):cp[i]=(tag,r.take(8));i+=1
        elif tag in (7,8,16,19,20):cp[i]=(tag,r.u2())
        elif tag in (9,10,11,12,17,18):cp[i]=(tag,r.u2(),r.u2())
        elif tag==15:cp[i]=(tag,r.u1(),r.u2())
        else:raise ValueError('Unknown constant pool tag')
        i+=1
    def utf(index):return cp[index][1]
    def cls(index):return utf(cp[index][1]).replace('/','.') if index else None
    def member(index):
        entry=cp[index]
        if entry[0] not in (9,10,11):return {'dynamic':True,'constant_pool_index':index}
        nt=cp[entry[2]]
        return {'class':cls(entry[1]),'name':utf(nt[1]),'descriptor':utf(nt[2])}
    flags,this,superclass=r.u2(),r.u2(),r.u2()
    interfaces=[cls(r.u2()) for _ in range(r.u2())]
    def attrs(reader):return [(utf(reader.u2()),reader.take(reader.u4())) for _ in range(reader.u2())]
    for _ in range(r.u2()):r.u2();r.u2();r.u2();attrs(r)
    methods=[]
    for _ in range(r.u2()):
        access,name,descriptor=r.u2(),utf(r.u2()),utf(r.u2());calls=[];lines=[]
        for attribute,body in attrs(r):
            if attribute!='Code':continue
            c=Reader(body);c.u2();c.u2();code=c.take(c.u4())
            for offset,op,operand in instructions(code):
                if op in (182,183,184,185,186):calls.append({'offset':offset,'opcode':op,**member(int.from_bytes(operand[:2],'big'))})
            c.take(8*c.u2())
            for key,raw in attrs(c):
                if key=='LineNumberTable':
                    table=Reader(raw);lines=[{'offset':table.u2(),'line':table.u2()} for _ in range(table.u2())]
        methods.append({'name':name,'descriptor':descriptor,'access':access,'calls':calls,'lines':lines})
    source=None
    for name,body in attrs(r):
        if name=='SourceFile':source=utf(int.from_bytes(body,'big'))
    return {'class':cls(this),'super':cls(superclass),'interfaces':interfaces,'major':major,'source_file':source,'methods':methods,
            'strings':[utf(e[1]) for e in cp if e and e[0]==8][:2000]}


def analyze_jar(path,package_prefix=None,max_classes=1000):
    if not 1<=max_classes<=10000:raise ValueError('Invalid class budget')
    info=inspect_jar(path);classes=[];total=0;errors=[];truncated=False
    with zipfile.ZipFile(path) as jar:
        for entry in jar.infolist():
            name=entry.filename[:-6].replace('/','.')
            if not entry.filename.endswith('.class') or package_prefix and not name.startswith(package_prefix):continue
            if len(classes)>=max_classes:truncated=True;break
            total+=entry.file_size
            if entry.file_size>8*1024*1024 or total>128*1024*1024:raise ValueError('Bytecode analysis byte budget exceeded')
            try:classes.append(read_class(jar.read(entry)))
            except (ValueError,IndexError,TypeError) as exc:errors.append({'class':name,'error':str(exc)})
    return {'schema':'enswright.bytecode/v1','sha256':info['sha256'],'descriptors':info['descriptors'],'classes':classes,'errors':errors,'truncated':truncated,
            'limits':['Static invoke sites; reflection, dynamic dispatch and invokedynamic targets need runtime evidence','Strings are hints, not proven commands or business rules']}
