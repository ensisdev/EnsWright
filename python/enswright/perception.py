"""Unified observations and bounded world queries via server-thread public APIs."""
from .errors import CapabilityError


def observe_world(session,world,minimum,maximum,*,max_blocks=4096,include_air=False):
    if len(minimum)!=3 or len(maximum)!=3 or any(type(v)is not int for v in (*minimum,*maximum)):raise ValueError('Integer XYZ bounds required')
    sizes=[b-a+1 for a,b in zip(minimum,maximum)]
    if any(s<=0 for s in sizes) or sizes[0]*sizes[1]*sizes[2]>max_blocks or not 1<=max_blocks<=4096:raise ValueError('World query exceeds block budget')
    root=session.object('world',world);blocks=[]
    try:
        for x in range(minimum[0],maximum[0]+1):
            for y in range(minimum[1],maximum[1]+1):
                for z in range(minimum[2],maximum[2]+1):
                    block=root.invoke('getBlockAt',['int','int','int'],[x,y,z]);material=None
                    try:
                        material=block.invoke('getType')
                        name=material.get('name') if isinstance(material,dict) else material
                        if include_air or name not in ('AIR','CAVE_AIR','VOID_AIR'):blocks.append({'x':x,'y':y,'z':z,'material':name})
                    finally:block.release()
    finally:root.release()
    return {'schema':'enswright.world-view/v1','world':world,'bounds':[minimum,maximum],'blocks':blocks,
            'limits':['Public API on owning server thread; current bridge is Paper, not Folia','Block queries may load chunks; use a disposable test world']}


def observe(session,*,players=(),include_discovery=True):
    capabilities=session.capabilities();operations=set(capabilities.get('operations',[]));result={'schema':'enswright.state/v1','backend':session.backend,'capabilities':capabilities,'players':{},'unavailable':[]}
    for method,key in (('metrics','metrics'),('events','events'),('discover','discovery')):
        if method=='discover' and not include_discovery:continue
        if method in operations:result[key]=session.call(method)
        else:result['unavailable'].append(method)
    for name in players:
        state={}
        for method,key in (('player.state','state'),('inventory.snapshot','inventory')):
            if method in operations:state[key]=session.call(method,player=name)
        result['players'][name]=state
    return result


class Console:
    def __init__(self,session,registry=None):self.session=session;self.registry=registry
    def execute(self,operation,**params):
        if self.registry and operation in self.registry.operations:return self.registry.call(operation,**params)
        return self.session.call(operation,**params)
    def describe(self):return {'runtime':self.session.capabilities(),'extensions':self.registry.describe() if self.registry else []}


def observe_entities(session,world,*,limit=100):
    if not 1<=limit<=1000:raise ValueError('Entity limit must be 1..1000')
    root=session.object('world',world);collection=None;rows=[]
    try:
        collection=root.invoke('getEntities')
        for entity in collection.elements(limit=limit):
            location=None
            try:
                location=entity.invoke('getLocation')
                rows.append({'entity_id':entity.invoke('getEntityId'),
                             'type':entity.invoke('getType'),'x':location.invoke('getX'),'y':location.invoke('getY'),'z':location.invoke('getZ')})
            finally:
                if location:location.release()
                entity.release()
    finally:
        if collection:collection.release()
        root.release()
    return {'schema':'enswright.entities/v1','world':world,'entities':rows,'limit':limit,'possibly_truncated':len(rows)==limit}


def targeted_block(session,player,*,distance=8):
    if not 1<=distance<=64:raise ValueError('Distance must be 1..64')
    actor=session.object('player',player);block=None
    try:
        block=actor.invoke('getTargetBlockExact',['int'],[distance])
        if block is None:return None
        return {'x':block.invoke('getX'),'y':block.invoke('getY'),'z':block.invoke('getZ'),'material':block.invoke('getType')}
    finally:
        if block:block.release()
        actor.release()
