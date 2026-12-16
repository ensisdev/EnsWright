"""Runnable dupe oracle demonstration; replace callbacks with real server adapters."""
from decimal import Decimal
from enswright.model import run_model


def fixture(duplicate=False):
    state = {'buyer':Decimal('10.00'),'merchant':Decimal('0.00'),'items':0,'stock':20}
    def snapshot():return dict(state)
    def purchase(_action):
        state['buyer']-=Decimal('0.10'); state['merchant']+=Decimal('0.10')
        state['items']+=2 if duplicate else 1; state['stock']-=1
    return snapshot,purchase


actions=[{'name':'purchase','delta':{'buyer':'-0.10','merchant':'0.10','items':1,'stock':-1}}]
if __name__=='__main__':
    import json
    for duplicate in (False,True):
        snapshot,purchase=fixture(duplicate)
        print(json.dumps(run_model(snapshot,purchase,actions,steps=10,seed=42),indent=2))
