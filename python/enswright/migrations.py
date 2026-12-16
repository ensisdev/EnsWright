"""Config/data migration comparisons with explicit assertions and SQLite integrity checks."""
import json
from pathlib import Path
import sqlite3
from .testing import json_diff
from .fuzz import check_rule


def inspect_sqlite(path,max_rows=1000):
    from contextlib import closing
    if not 1<=max_rows<=10000:raise ValueError('Invalid SQL row budget')
    result={'tables':{}}
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        result['integrity']=db.execute('PRAGMA integrity_check').fetchall()
        names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for name in names:
            quoted='"'+name.replace('"','""')+'"'
            cursor=db.execute('SELECT * FROM '+quoted+' LIMIT ?', (max_rows+1,));rows=cursor.fetchall()
            result['tables'][name]={'columns':[d[0] for d in cursor.description], 'rows':rows[:max_rows],'truncated':len(rows)>max_rows,
                'count':db.execute('SELECT count(*) FROM '+quoted).fetchone()[0]}
    return result


def migration(before,after,*,rules=()):
    checks=[{'rule':rule,'passed':check_rule(rule,after,[])} for rule in rules]
    return {'schema':'enswright.migration/v1','differences':json_diff(before,after),'checks':checks,
            'passed':all(c['passed'] for c in checks) if checks else None,
            'limits':['Differences need explicit expected migration rules','Bounded SQL samples do not establish complete row equality']}
