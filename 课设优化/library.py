"""Catalog of imported copies and persisted task snapshots."""
from audit import audit, changes, rank
from optimize import CATALOG, digest, inspect_lens, read, require
from zemax import DATA, atomic


def resolve_file(row):
    path = (DATA/row['file']).resolve()
    require(path.is_relative_to(DATA.resolve()) and path.suffix.lower()=='.zmx', '存档路径无效')
    require(digest(path)==row['sha256'], '存档已被修改，请重新导入')
    return path


def rebuild():
    rows = []
    seen = {}
    for index in sorted(DATA.glob('library/*/index.json')):
        records = read(index)
        for item in records:
            root = index.parent/item['id'].split('-')[-1]
            path = root/'lens.zmx'
            row = {k:v for k,v in item.items() if k!='error'}
            try:
                job = read(root/'job.json')
                require(digest(root/job['inputs'][0])==item['sourceHash'], '导入副本已修改')
                if 'sha256' in item:
                    require(item['sha256']==digest(path),'保存处方已修改')
                require((root/'lens.json').is_file(),item.get('error','缺少复核数据'))
                inspect_lens(path,True,True)
                raw = read(root/'lens.json')
                require(raw['sample']==job['auditSample'] and raw['tag']=='lens', '复核标记不匹配')
                row.update(audit(raw,job,path),file=path.relative_to(DATA).as_posix(),sha256=digest(path))
                row['catalogHashes'] = item.get('catalogHashes') or {
                    name:job.get('availableCatalogs',{}).get(name) or digest(CATALOG.with_name(name+'.AGF'))
                    for name in row['catalogs']}
                item['catalogHashes'] = row['catalogHashes']
                item.update(sha256=row['sha256'])
                item.pop('error',None)
                key = row['fingerprint']
                row['duplicate'] = seen.get(key)
                seen.setdefault(key,row['id'])
            except (OSError,ValueError,KeyError,IndexError) as exc:
                row.update(error=item.get('error',str(exc)),valid=False)
            rows.append(row)
        atomic(index,records)
    reference = next((r for r in rows if r['name']=='初始第二版4.zmx' and 'units' in r),None)
    for row in rows:
        if 'units' in row and reference:
            row['changes'] = changes(reference,row)
    best = representatives([r for r in rows if r['kind']!='诊断'])
    for row in rows:
        row['selected'] = row['id'] in best
    atomic(DATA/'library.json',rows)
    return rows


def representatives(rows):
    families = {}
    seen = set()
    for row in sorted((x for x in rows if x['valid']), key=rank):
        if row['fingerprint'] not in seen:
            families.setdefault(row['family'],row['id'])
            seen.add(row['fingerprint'])
    return list(families.values())


def catalog():
    path = DATA/'library.json'
    return read(path) if path.exists() else []


if __name__=='__main__':
    for r in rebuild():
        print(r['id'][-4:], r['name'], r.get('error',r.get('family')), r.get('changes'),
              r.get('duplicate') or '', '★' if r['selected'] else '')
