"""Read the portable runtime-only rule bundle; full workspace tables stay intact."""
import gzip
import json


def load(data):
    path=data/'relic-runtime.json.gz'
    if not path.is_file():return None
    with gzip.open(path,'rt',encoding='utf8') as stream:bundle=json.load(stream)
    if bundle.get('format')!='nightreign-relic-runtime-v1':raise ValueError('便携遗物规则数据格式不正确')
    return bundle


def table(bundle,name):return bundle['contents'][bundle['current'][name]]


def histories(bundle):
    return [{'binderVersion':item['binderVersion'],'sha256':item['sha256'],
             'tables':{name:bundle['contents'][key] for name,key in item['tables'].items()}}
            for item in bundle['histories']]
